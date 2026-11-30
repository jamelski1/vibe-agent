"""Agent adapters for the evaluation runner. Standard library only.

The runner does not call an agent directly. It asks `get_agent(name)` for an adapter listed in
`agents.json`, and the adapter does three things the measurements depend on:

    available()  whether the agent's command is on this machine
    version()    the agent's own version string, recorded with every run (provenance)
    run(dest, prompt, model, extra_tools, timeout)
                 one fresh-context invocation in the sandbox `dest`, with the model named exactly
                 (never the agent's default), returning its raw transcript events and wall time
    parse(events, dest)
                 the measurements the runner records, from that transcript (see Agent.parse)

`claude-code` is the only implemented adapter. An adapter listed with any other status fails loudly
from `get_agent`; nothing ever falls back to another agent.
"""
from __future__ import annotations

import json
import os
import re
import shlex
import shutil
import subprocess
import time
from pathlib import Path

EVAL = Path(__file__).resolve().parent
ROOT = EVAL.parent
REGISTRY = EVAL / "agents.json"
AGENT_TIMEOUT = 900


class AgentError(Exception):
    """The agent cannot be used as asked; the message says why."""


class Agent:
    """What every adapter provides. `parse` must return a dict with at least these keys:

        answer                          the agent's final text
        input_tokens                    everything the model read over the run (fresh input plus cache
                                        reads plus cache writes, summed over turns)
        output_tokens                   everything it wrote
        peak_context_tokens             the largest single turn (input plus cache reads plus writes)
        model                           the exact model id the agent reports having used
        files_opened                    sandbox-relative paths displayed by any means (file tool or shell)
        files_edited                    sandbox-relative paths the agent changed through its editing tools
        files_opened_before_first_edit  distinct files displayed before the first edit (all, if no edit)
        tool_calls, searches_before_first_edit, permission_denials, turns, cost_usd, finished
        read_targets                    every path the file-reading tool was pointed at, existing or not
    """

    name = ""

    def available(self) -> bool:
        raise NotImplementedError

    def version(self) -> str:
        raise NotImplementedError

    def run(self, dest: Path, prompt: str, model: str, extra_tools: list[str] = (),
            timeout: int = AGENT_TIMEOUT) -> tuple[list[dict], float]:
        raise NotImplementedError

    def parse(self, events: list[dict], dest: Path) -> dict:
        raise NotImplementedError


# ------------------------------------------------------------------- claude-code

# The same permissions in every condition. The vibe commands are allowed because README-AI.md tells the agent to
# run them after a change; refusing them would charge the treatment for the harness's own obstruction.
AGENT_TOOLS = ["Read", "Edit", "Write", "Grep", "Glob", "Bash(python -m unittest:*)",
               "Bash(python -m vibeagent:*)", "Bash(vibe:*)",
               # on Windows the agent may reach for its PowerShell tool instead of Bash; same commands, same rules
               "PowerShell(python -m unittest:*)", "PowerShell(python -m vibeagent:*)", "PowerShell(vibe:*)"]
AGENT_BLOCKED = ["Task", "Agent", "WebSearch", "WebFetch"]
EDIT_TOOLS = {"Edit", "Write", "MultiEdit", "NotebookEdit"}
SHELL_READERS = {"cat", "head", "tail", "less", "more", "nl", "sed", "awk", "bat", "type"}


def shell_reads(command: str, dest: Path) -> list[str]:
    """Files a shell command displays: arguments of cat, head, sed -n and the like that are files in the sandbox.
    Agents often read with the shell instead of the Read tool, and those reads must count too."""
    out = []
    for part in re.split(r"[;&|\n]+", command or ""):
        try:
            words = shlex.split(part)
        except ValueError:
            words = part.split()
        if not words or Path(words[0]).name not in SHELL_READERS or (words[0] == "sed" and "-i" in words):
            continue
        for word in words[1:]:
            if not word.startswith("-") and (dest / word).is_file():
                out.append((dest / word).resolve().relative_to(dest.resolve()).as_posix())
    return out


class ClaudeCodeAgent(Agent):
    """Headless Claude Code: `claude -p` with a stream-json transcript, no session persistence, no MCP."""

    name = "claude-code"
    command = "claude"

    def available(self) -> bool:
        return shutil.which(self.command) is not None

    def version(self) -> str:
        p = subprocess.run([self.command, "--version"], capture_output=True, text=True, encoding="utf-8",
                           errors="replace", timeout=60)
        if p.returncode != 0:
            raise AgentError(f"`{self.command} --version` failed: {p.stderr.strip()[-200:]}")
        return p.stdout.strip().splitlines()[0]          # e.g. "2.1.332 (Claude Code)"

    def run(self, dest: Path, prompt: str, model: str, extra_tools: list[str] = (),
            timeout: int = AGENT_TIMEOUT) -> tuple[list[dict], float]:
        """One invocation in the sandbox with a fresh context. Returns its transcript events and wall time."""
        if not model:
            raise AgentError("a model must be named for every agent run; the CLI's default is never used")
        cmd = [shutil.which(self.command) or self.command, "-p", "--output-format", "stream-json", "--verbose",
               "--permission-mode", "acceptEdits", "--strict-mcp-config", "--no-session-persistence",
               "--model", model, "--allowedTools", *AGENT_TOOLS, *extra_tools, "--disallowedTools", *AGENT_BLOCKED]
        # `vibe` and `python -m vibeagent` must work inside the sandbox, as README-AI.md assumes: this checkout goes
        # on the module path, and a small `vibe` launcher on PATH. Both live outside the repository the agent sees.
        # The sandbox itself is on the module path too, so a repository's own test runner (Django's
        # `python tests/runtests.py`) finds the package without an install step, in every condition alike.
        bin_dir = dest.parent / "bin"
        bin_dir.mkdir(exist_ok=True)
        (bin_dir / "vibe").write_bytes(b'#!/bin/sh\nexec python -m vibeagent "$@"\n')
        (bin_dir / "vibe").chmod(0o755)
        (bin_dir / "vibe.cmd").write_bytes(b"@python -m vibeagent %*\r\n")
        env = {**os.environ,
               "PYTHONPATH": os.pathsep.join(x for x in (str(dest), str(ROOT), os.environ.get("PYTHONPATH", "")) if x),
               "PATH": str(bin_dir) + os.pathsep + os.environ.get("PATH", "")}
        start = time.perf_counter()
        try:
            p = subprocess.run(cmd, input=prompt, cwd=str(dest), capture_output=True, text=True, encoding="utf-8",
                               errors="replace", timeout=timeout, env=env)
            out = p.stdout
        except subprocess.TimeoutExpired as e:
            out = (e.stdout or b"").decode("utf-8", "replace") if isinstance(e.stdout, bytes) else (e.stdout or "")
        wall = round(time.perf_counter() - start, 1)
        events = []
        for line in out.splitlines():
            try:
                events.append(json.loads(line))
            except ValueError:
                continue
        return events, wall

    def parse(self, events: list[dict], dest: Path) -> dict:
        """Pull the measurements out of a stream-json transcript."""
        calls, texts, result, peak = [], [], {}, 0
        for ev in events:
            if ev.get("type") == "assistant":
                # one turn's context is everything the model read for it: fresh input plus cache reads and writes
                u = (ev.get("message") or {}).get("usage") or {}
                peak = max(peak, sum(int(u.get(k) or 0) for k in
                                     ("input_tokens", "cache_creation_input_tokens", "cache_read_input_tokens")))
                for block in (ev.get("message") or {}).get("content") or []:
                    if block.get("type") == "tool_use":
                        calls.append({"tool": block.get("name", ""), "input": block.get("input") or {}})
                    elif block.get("type") == "text":
                        texts.append(block.get("text", ""))
            elif ev.get("type") == "result":
                result = ev

        def rel(path: str) -> str:
            try:
                return Path(path).resolve().relative_to(dest.resolve()).as_posix()
            except (ValueError, OSError):
                return str(path).replace("\\", "/")

        opened, edited, first_edit = [], [], None
        for n, call in enumerate(calls):
            target = call["input"].get("file_path") or call["input"].get("notebook_path") or ""
            if call["tool"] in EDIT_TOOLS:
                first_edit = n if first_edit is None else first_edit
                if target and rel(target) not in edited:
                    edited.append(rel(target))
            elif call["tool"] == "Read" and target:
                opened.append((n, rel(target)))
            elif call["tool"] in ("Bash", "PowerShell"):
                opened += [(n, path) for path in shell_reads(call["input"].get("command", ""), dest)]
        before = {path for n, path in opened if first_edit is None or n < first_edit}
        searches = sum(1 for n, c in enumerate(calls) if c["tool"] in ("Grep", "Glob") and (first_edit is None or n < first_edit))
        usage = result.get("usage") or {}
        models = sorted((result.get("modelUsage") or {}).keys())
        return {
            "answer": result.get("result") or "\n".join(texts),
            "input_tokens": sum(int(usage.get(k) or 0) for k in
                                ("input_tokens", "cache_creation_input_tokens", "cache_read_input_tokens")),
            "output_tokens": int(usage.get("output_tokens") or 0),
            "peak_context_tokens": peak,
            "model": ", ".join(models),
            "files_opened": sorted({path for _, path in opened}),
            "files_edited": edited,
            "files_opened_before_first_edit": len(before),
            "tool_calls": len(calls),
            "searches_before_first_edit": searches,
            "cost_usd": result.get("total_cost_usd"),
            "permission_denials": len(result.get("permission_denials") or []),
            "turns": result.get("num_turns"),
            "finished": bool(result) and not result.get("is_error"),
            "read_targets": [rel(c["input"]["file_path"]) for c in calls if c["tool"] == "Read" and c["input"].get("file_path")],
        }


ADAPTERS = {"ClaudeCodeAgent": ClaudeCodeAgent}


def load_registry(path: Path = REGISTRY) -> dict:
    return json.loads(Path(path).read_text(encoding="utf-8"))


def get_agent(name: str, registry: dict | None = None) -> Agent:
    """The adapter for an agent listed in agents.json. Anything not implemented fails here, by name."""
    registry = load_registry() if registry is None else registry
    if name not in registry:
        raise AgentError(f"unknown agent {name!r}; agents.json lists: {', '.join(sorted(registry))}")
    entry = registry[name]
    if entry.get("status") != "implemented":
        raise AgentError(f"agent {name!r} is not configured ({entry.get('status', 'no status')}): "
                         f"{entry.get('notes', 'no adapter has been written for it')}. "
                         "It will not fall back to another agent; see README.md, 'Adding an agent adapter'.")
    cls = ADAPTERS.get(entry.get("adapter", ""))
    if cls is None:
        raise AgentError(f"agent {name!r} names adapter {entry.get('adapter')!r}, which agents.py does not define")
    agent = cls()
    agent.name = name
    return agent
