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


# --------------------------------------------------------------------- opencode

OPENCODE_EDIT_TOOLS = {"write", "edit", "patch", "multiedit", "apply_patch"}
OPENCODE_SEARCH_TOOLS = {"grep", "glob", "list"}
_PATCH_FILE = re.compile(r"^\*\*\* (?:Update|Add|Delete) File: (.+?)\s*$", re.M)   # apply_patch's envelope format


def patch_targets(patch_text: str) -> list[str]:
    """The files an `apply_patch` call touches, from the `*** Update File:` lines of its patch text."""
    return _PATCH_FILE.findall(patch_text or "")
# Keys that could point OpenCode at a paid provider. They are removed from its environment, except the one(s)
# the provider named for the run needs, so the only model it can reach is the one named explicitly.
PROVIDER_KEY_ENV = ("OPENAI_API_KEY", "ANTHROPIC_API_KEY", "GEMINI_API_KEY", "GOOGLE_API_KEY",
                    "GOOGLE_GENERATIVE_AI_API_KEY", "OPENROUTER_API_KEY", "GROQ_API_KEY", "MISTRAL_API_KEY",
                    "XAI_API_KEY", "DEEPSEEK_API_KEY", "TOGETHER_API_KEY", "FIREWORKS_API_KEY", "AZURE_OPENAI_API_KEY")
PROVIDER_KEYS = {"openai": ("OPENAI_API_KEY",), "google": ("GEMINI_API_KEY", "GOOGLE_GENERATIVE_AI_API_KEY"),
                 "gemini": ("GEMINI_API_KEY", "GOOGLE_GENERATIVE_AI_API_KEY"), "ollama": ()}


def _run_with_tree_kill(cmd: list[str], cwd: Path, env: dict, timeout: int) -> tuple[str, str, bool]:
    """Run a command, and on timeout kill its whole process tree. `opencode` on the path is an npm shim that
    starts the real `opencode.exe`; killing only the shim left the real process running and the pipes open,
    so a timed-out run never returned. Returns (stdout, stderr, timed_out)."""
    proc = subprocess.Popen(cmd, cwd=str(cwd), env=env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                            stderr=subprocess.PIPE, text=True, encoding="utf-8", errors="replace")
    try:
        out, err = proc.communicate(timeout=timeout)
        return out, err, False
    except subprocess.TimeoutExpired:
        if os.name == "nt":
            subprocess.run(["taskkill", "/F", "/T", "/PID", str(proc.pid)], capture_output=True)
        else:
            proc.kill()
        try:
            out, err = proc.communicate(timeout=30)
        except subprocess.TimeoutExpired:
            out, err = "", ""
        return out or "", err or "", True


class OpenCodeAgent(Agent):
    """Headless OpenCode (`opencode run --format json`): one harness for every non-Claude provider, so a
    comparison between a local model, OpenAI and Gemini is between models, not tools.

    Isolation. OpenCode reads its config from `$XDG_CONFIG_HOME/opencode/` and keeps sessions in
    `$XDG_DATA_HOME/opencode/`. The adapter points both at folders it creates next to the sandbox, writes a
    config of its own there (the provider and the one pinned model, the same tool permissions as the Claude
    adapter's allow-list), and strips provider API keys from the environment. So the user's own OpenCode
    config, plugins, MCP servers and sessions never take part, every run starts from an empty session store
    (a fresh context), and no key the machine happens to hold can be used by accident.

    Models are named `provider/model`, e.g. `ollama/qwen2.5-coder:14b`. The `ollama` provider is served by
    the local Ollama's OpenAI-compatible endpoint; `openai` and `gemini` need a key and are configured in
    models.json only when one exists (see README.md).
    """

    name = "opencode"
    command = "opencode"
    OLLAMA_URL = "http://127.0.0.1:11434/v1"
    PERMISSION = {
        "read": "allow", "edit": "allow", "glob": "allow", "grep": "allow", "list": "allow",
        "bash": {"*": "deny", "python -m unittest*": "allow", "python -m vibeagent*": "allow", "vibe *": "allow"},
        "task": "deny", "webfetch": "deny", "websearch": "deny", "todowrite": "deny", "question": "deny",
        "external_directory": "deny", "lsp": "deny", "skill": "deny",
    }

    def available(self) -> bool:
        return shutil.which(self.command) is not None

    def version(self) -> str:
        p = subprocess.run([shutil.which(self.command) or self.command, "--version"], capture_output=True, text=True,
                           encoding="utf-8", errors="replace", timeout=60)
        if p.returncode != 0:
            raise AgentError(f"`{self.command} --version` failed: {p.stderr.strip()[-200:]}")
        return "opencode " + p.stdout.strip().splitlines()[-1]        # e.g. "opencode 1.17.18"

    def config_for(self, provider: str, model: str, extra_bash: list[str] = ()) -> dict:
        """The OpenCode config written for one run: one provider, one model, fixed permissions."""
        if provider == "ollama":
            prov = {"npm": "@ai-sdk/openai-compatible", "name": "Ollama (eval harness)",
                    "options": {"baseURL": self.OLLAMA_URL},
                    "models": {model: {"name": model, "tools": True, "limit": {"context": 16384, "output": 4096}}}}
        elif provider in ("openai", "google", "gemini"):
            prov = {"models": {model: {"name": model}}}         # built-in providers; the key comes from the environment
        else:
            raise AgentError(f"opencode adapter: unknown provider {provider!r} in model {provider}/{model}")
        bash = dict(self.PERMISSION["bash"])
        for pattern in extra_bash:
            bash[pattern] = "allow"
        return {"$schema": "https://opencode.ai/config.json", "provider": {provider: prov}, "model": f"{provider}/{model}",
                "permission": {**self.PERMISSION, "bash": bash}, "autoupdate": False, "share": "disabled"}

    def run(self, dest: Path, prompt: str, model: str, extra_tools: list[str] = (),
            timeout: int = AGENT_TIMEOUT) -> tuple[list[dict], float]:
        if not model or "/" not in model:
            raise AgentError("opencode needs the model as provider/model, e.g. ollama/qwen2.5-coder:14b")
        provider, model_id = model.split("/", 1)
        home = dest.parent / "opencode-home"                 # outside the repository the agent sees
        for sub in ("config/opencode", "data", "state"):
            (home / sub).mkdir(parents=True, exist_ok=True)
        # the same shell allowances as the Claude adapter's Bash(...) rules, expressed as OpenCode bash patterns
        extra_bash = [t[len("Bash("):-len(":*)")] + "*" for t in extra_tools if t.startswith("Bash(") and t.endswith(":*)")]
        config = self.config_for(provider, model_id, extra_bash)
        with open(home / "config" / "opencode" / "opencode.json", "w", encoding="utf-8", newline="\n") as f:
            json.dump(config, f, indent=1)
        bin_dir = dest.parent / "bin"
        bin_dir.mkdir(exist_ok=True)
        (bin_dir / "vibe").write_bytes(b'#!/bin/sh\nexec python -m vibeagent "$@"\n')
        (bin_dir / "vibe").chmod(0o755)
        (bin_dir / "vibe.cmd").write_bytes(b"@python -m vibeagent %*\r\n")
        # Config, sessions and state are isolated per run. The cache is not: it holds only OpenCode's downloaded
        # helpers (ripgrep for its grep/glob tools) and the public model catalogue, and an empty cache made it
        # re-download ripgrep on every run, which fails on this machine. PWD is set too, because OpenCode
        # otherwise took the inherited shell directory, not the sandbox, as the project.
        keep = set(PROVIDER_KEYS.get(provider, ()))
        env = {k: v for k, v in os.environ.items() if k not in PROVIDER_KEY_ENV or k in keep}
        env.update({
            "XDG_CONFIG_HOME": str(home / "config"), "XDG_DATA_HOME": str(home / "data"),
            "XDG_STATE_HOME": str(home / "state"), "PWD": str(dest),
            "PYTHONPATH": os.pathsep.join(x for x in (str(dest), str(ROOT), os.environ.get("PYTHONPATH", "")) if x),
            "PATH": str(bin_dir) + os.pathsep + os.environ.get("PATH", ""),
        })
        # --print-logs at DEBUG: the log is kept as provenance, and on this machine headless runs that logged at
        # INFO stalled before creating their session while DEBUG runs did not (see README.md, adapter notes)
        cmd = [shutil.which(self.command) or self.command, "run", "--format", "json", "--print-logs", "--log-level", "DEBUG",
               "--dir", str(dest), "--model", model, "--title", "vibe-eval", prompt]
        start = time.perf_counter()
        out, err, timed_out = _run_with_tree_kill(cmd, dest, env, timeout)
        wall = round(time.perf_counter() - start, 1)
        (home / "opencode.log").write_text(err, encoding="utf-8")
        events = []
        for line in out.splitlines():
            try:
                events.append(json.loads(line))
            except ValueError:
                continue
        session_id = next((e.get("sessionID") for e in events if e.get("sessionID")), None)
        exported = self._export(session_id, env, dest) if session_id else None
        events.append({"type": "harness", "agent": self.name, "model_requested": model, "timed_out": timed_out,
                       "session_id": session_id, "export": exported, "log_path": str(home / "opencode.log")})
        return events, wall

    def _export(self, session_id: str, env: dict, dest: Path) -> dict | None:
        """The session as OpenCode stores it, for the model id it reports and per-message token counts."""
        try:
            p = subprocess.run([shutil.which(self.command) or self.command, "export", session_id], cwd=str(dest), env=env,
                               capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120,
                               stdin=subprocess.DEVNULL)
            text = p.stdout[p.stdout.index("{"):] if "{" in p.stdout else ""
            return json.loads(text) if text else None
        except (OSError, ValueError, subprocess.TimeoutExpired):
            return None

    def parse(self, events: list[dict], dest: Path) -> dict:
        def rel(path: str) -> str:
            p = Path(path)
            if not p.is_absolute():                        # OpenCode tools accept paths relative to the project
                p = dest / p
            try:
                return p.resolve().relative_to(dest.resolve()).as_posix()
            except (ValueError, OSError):
                return str(path).replace("\\", "/")

        harness = next((e for e in events if e.get("type") == "harness"), {})
        calls, texts = [], []
        input_tokens = output_tokens = peak = steps = 0
        cost = 0.0
        for ev in events:
            part = ev.get("part") or {}
            kind = ev.get("type")
            if kind == "text":
                texts.append(part.get("text", ""))
            elif kind in ("tool_use", "tool") or part.get("type") == "tool":
                state = part.get("state") or {}
                calls.append({"tool": part.get("tool", ""), "input": state.get("input") or {},
                              "status": state.get("status", ""),
                              "output": str(state.get("output") or state.get("error") or "")[:500]})
            elif kind == "step_finish":
                t = part.get("tokens") or {}
                cache = t.get("cache") or {}
                turn = int(t.get("input") or 0) + int(cache.get("read") or 0) + int(cache.get("write") or 0)
                input_tokens += turn
                output_tokens += int(t.get("output") or 0) + int(t.get("reasoning") or 0)
                peak = max(peak, turn)
                cost += float(part.get("cost") or 0)
                steps += 1
        opened, edited, first_edit = [], [], None
        for n, call in enumerate(calls):
            target = call["input"].get("filePath") or call["input"].get("path") or ""
            if call["tool"] in OPENCODE_EDIT_TOOLS:
                first_edit = n if first_edit is None else first_edit
                targets = patch_targets(call["input"].get("patchText", "")) if call["tool"] == "apply_patch" else [target]
                for t in targets:
                    if t and rel(t) not in edited:
                        edited.append(rel(t))
            elif call["tool"] == "read" and target:
                opened.append((n, rel(target)))
            elif call["tool"] == "bash":
                opened += [(n, path) for path in shell_reads(call["input"].get("command", ""), dest)]
        before = {path for n, path in opened if first_edit is None or n < first_edit}
        searches = sum(1 for n, c in enumerate(calls) if c["tool"] in OPENCODE_SEARCH_TOOLS and (first_edit is None or n < first_edit))
        denied = sum(1 for c in calls if c["status"] == "error"
                     and ("permission" in c["output"].lower() or "denied" in c["output"].lower()))
        export = harness.get("export") or {}
        infos = [m.get("info", m) for m in export.get("messages", []) or [] if isinstance(m, dict)]
        models = sorted({f"{i.get('providerID')}/{i.get('modelID')}" for i in infos
                         if i.get("role") == "assistant" and i.get("modelID")})
        # OpenCode prices only models in its own catalogue. A local model really costs 0; for any other provider a
        # zero means "not priced", recorded as None rather than as a free run.
        requested = harness.get("model_requested", "") or (models[0] if models else "")
        cost_value = (cost if steps else None) if requested.startswith("ollama/") else (cost if steps and cost > 0 else None)
        return {
            "answer": "\n".join(t for t in texts if t),
            "input_tokens": input_tokens, "output_tokens": output_tokens, "peak_context_tokens": peak,
            "model": ", ".join(models) if models else "",
            "files_opened": sorted({path for _, path in opened}), "files_edited": edited,
            "files_opened_before_first_edit": len(before),
            "tool_calls": len(calls), "searches_before_first_edit": searches,
            "cost_usd": cost_value,
            "permission_denials": denied, "turns": steps,
            "finished": steps > 0 and not harness.get("timed_out", False),
            "read_targets": [rel(c["input"]["filePath"]) for c in calls if c["tool"] == "read" and c["input"].get("filePath")],
        }


ADAPTERS = {"ClaudeCodeAgent": ClaudeCodeAgent, "OpenCodeAgent": OpenCodeAgent}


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
