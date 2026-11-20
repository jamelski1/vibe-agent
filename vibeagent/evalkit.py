"""Evaluation scaffold: run one modification task twice, with and without the architecture map.

For each arm it builds a fresh git workspace from a fixture repository, lets an agent attempt the
task, then records:
    context_tokens   everything the agent read, at len(text) // 4
    task_succeeded   the task's acceptance script exits 0
    tests_pass       the repository's own test command exits 0
    map_in_sync      (map arm) `vibe check` reports no drift after the agent finished

The default agent is ScriptedAgent, a deterministic stand-in and NOT a language model. Its numbers
describe a fixed search-then-read policy on a fixture; they are for exercising the scaffold, not
evidence about how a real coding agent behaves.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from . import layer
from .scan import git

ARMS = ("without_map", "with_map")
_GIT_ID = ["-c", "user.name=vibe-eval", "-c", "user.email=vibe-eval@example.invalid", "-c", "core.autocrlf=false"]


def tokens(text: str) -> int:
    return len(text) // 4


# -------------------------------------------------------------------- workspace

def build_workspace(task_dir: Path, task: dict, dest: Path) -> Path:
    """Copy the fixture into `dest` and commit it with the history described by the task."""
    if dest.exists():
        shutil.rmtree(dest, onerror=_force_remove)
    shutil.copytree(task_dir / "repo", dest, ignore=shutil.ignore_patterns("__pycache__", ".vibe", ".git"))
    git(dest, "init", "-q", "-b", "main")
    steps = task.get("history") or [{"message": "Import fixture", "paths": ["."]}]
    for step in steps:
        date = step.get("date", "2026-01-01T00:00:00")
        env = {**os.environ, "GIT_AUTHOR_DATE": date, "GIT_COMMITTER_DATE": date}
        subprocess.run(["git", "-C", str(dest), "add", "--", *step["paths"]], check=True, capture_output=True)
        msg = ["-m", step["message"]] + (["-m", step["body"]] if step.get("body") else [])
        subprocess.run(["git", "-C", str(dest), *_GIT_ID, "commit", "-q", *msg],
                       check=True, capture_output=True, env=env)
    return dest


def _force_remove(func, path, _exc):
    os.chmod(path, 0o700)  # git marks objects read-only on Windows
    func(path)


def _run(cmd: list[str], cwd: Path, timeout: int = 300) -> tuple[bool, str]:
    cmd = [sys.executable if c == "python" else c for c in cmd]
    env = {**os.environ, "PYTHONDONTWRITEBYTECODE": "1"}
    try:
        p = subprocess.run(cmd, cwd=str(cwd), capture_output=True, text=True, encoding="utf-8",
                           errors="replace", timeout=timeout, env=env)
    except subprocess.TimeoutExpired:
        return False, f"timed out after {timeout}s"
    return p.returncode == 0, (p.stdout + p.stderr)[-2000:]


# ----------------------------------------------------------------------- agents

class Trace:
    """Every action an agent takes, with the tokens it was charged for what it read."""

    def __init__(self, path: Path):
        self.path, self.total, self.read_files = path, 0, []
        path.write_text("", encoding="utf-8")

    def log(self, action: str, target: str, text: str = "", **extra) -> None:
        cost = tokens(text)
        self.total += cost
        with open(self.path, "a", encoding="utf-8") as f:
            f.write(json.dumps({"action": action, "target": target, "tokens": cost, **extra}) + "\n")


class ScriptedAgent:
    """Deterministic stand-in for a coding agent. NOT a language model.

    Both arms follow the same policy: search for the task's keywords, read whatever matches,
    then read what refers to the symbols being changed. The only difference is where the search
    starts: source files (without map) or the map (with map). It applies each of the task's
    edits only if it has read that file, so missing a caller makes the task fail.
    """

    def __init__(self, repo: Path, task: dict, trace: Trace):
        self.repo, self.task, self.trace, self.seen = repo, task, trace, set()

    # -- primitive actions, each charged to the trace
    def read(self, rel: str) -> str:
        text = (self.repo / rel).read_text(encoding="utf-8", errors="replace")
        if rel not in self.seen:
            self.seen.add(rel)
            self.trace.read_files.append(rel)
        self.trace.log("read", rel, text)
        return text

    def grep(self, words: list[str], files: list[str], whole_word: bool = False) -> list[str]:
        pat = re.compile("|".join((rf"\b{re.escape(w)}\b" if whole_word else re.escape(w)) for w in words), re.I)
        hits, out = [], []
        for rel in files:
            lines = (self.repo / rel).read_text(encoding="utf-8", errors="replace").splitlines()
            matched = [f"{rel}:{i}: {line.strip()}" for i, line in enumerate(lines, 1) if pat.search(line)]
            if matched:
                hits.append(rel)
                out += matched
        self.trace.log("grep", " ".join(words), "\n".join(out), files_matched=len(hits))
        return hits

    def source_files(self) -> list[str]:
        out = git(self.repo, "ls-files") or ""
        files = [f for f in out.splitlines() if f and not f.startswith(".vibe/")]
        self.trace.log("list", "tracked files", "\n".join(files))
        return files

    # -- the two policies
    def explore_without_map(self) -> None:
        files = self.source_files()
        for rel in self.grep(self.task["keywords"], files):
            self.read(rel)
        for rel in self.grep(self.task["symbols"], files, whole_word=True):
            if rel not in self.seen:
                self.read(rel)

    def explore_with_map(self) -> None:
        self.read(layer.AI_README)
        index = self.read(".vibe/MAP.md")
        path_of = dict(re.findall(r"^\| `([^`]+)` \| `([^`]+)` \|", index, re.M))
        # As README-AI.md instructs: pick modules from the index rows, then read their detail files.
        rows = [line for line in index.splitlines() if line.startswith("| `")]
        picked = [re.match(r"\| `([^`]+)`", r).group(1) for r in rows
                  if any(k.lower() in r.lower() for k in self.task["keywords"])]
        symbols, wanted = set(self.task["symbols"]), set()
        for rel in (f".vibe/modules/{m}.md" for m in picked):
            sec = layer._sections(self.read(rel))
            defined = set(re.findall(r"`(?:class )?(\w+)", sec.get("Public interface", "")))
            if not symbols & defined:
                continue
            wanted.add(Path(rel).stem)  # the module that defines a symbol being changed
            for block in ("Used by", "Tested by"):
                for line in sec.get(block, "").splitlines():
                    m = re.match(r"- `([^`]+)`(.*)", line)
                    if m and symbols & set(re.findall(r"`(\w+)`", m.group(2))):
                        wanted.add(m.group(1))
        for mod in sorted(wanted):
            if mod in path_of:
                self.read(path_of[mod])

    def run(self, with_map: bool) -> None:
        self.explore_with_map() if with_map else self.explore_without_map()
        for edit in self.task["edits"]:
            rel = edit["file"]
            if rel not in self.seen:
                self.trace.log("skip_edit", rel, reason="file was never read")
                continue
            p = self.repo / rel
            text = p.read_text(encoding="utf-8").replace("\r\n", "\n")
            if edit["old"] not in text:
                self.trace.log("skip_edit", rel, reason="expected text not found")
                continue
            with open(p, "w", encoding="utf-8", newline="\n") as f:
                f.write(text.replace(edit["old"], edit["new"], 1))
            self.trace.log("edit", rel)
        if with_map:
            rep = layer.build(self.repo, incremental=True)
            self.trace.log("vibe_update", ".", changes=rep["changes"])


def run_command_agent(cmd: str, repo: Path, task: dict, with_map: bool, trace: Trace) -> None:
    """Use an external agent: prompt on stdin, run in the workspace.

    The command may report its own usage by writing {"context_tokens": N} to $VIBE_EVAL_USAGE;
    otherwise context tokens are recorded as unknown.
    """
    prompt = task["prompt"]
    if with_map:
        prompt += "\n\nThis repository has an architecture map. Read README-AI.md first and follow it."
    usage = trace.path.with_name("usage.json")
    env = {**os.environ, "VIBE_EVAL_ARM": "with_map" if with_map else "without_map", "VIBE_EVAL_USAGE": str(usage)}
    p = subprocess.run(cmd, shell=True, input=prompt, capture_output=True, text=True, encoding="utf-8",
                       errors="replace", cwd=str(repo), env=env, timeout=3600)
    trace.log("agent_cmd", cmd, exit=p.returncode, output=(p.stdout + p.stderr)[-2000:])
    try:
        trace.total = int(json.loads(usage.read_text(encoding="utf-8"))["context_tokens"])
    except (OSError, ValueError, KeyError, TypeError):
        trace.total = None


# ----------------------------------------------------------------------- runner

def run_arm(task_dir: Path, task: dict, out: Path, arm: str, agent_cmd: str = "") -> dict:
    with_map = arm == "with_map"
    arm_dir = out / arm
    arm_dir.mkdir(parents=True, exist_ok=True)
    repo = build_workspace(task_dir, task, arm_dir / "repo")
    before, _ = _run(task["test_cmd"], repo)
    map_tokens = 0
    if with_map:
        layer.build(repo, incremental=False)
        map_tokens = sum(tokens(p.read_text(encoding="utf-8"))
                         for p in [repo / layer.AI_README, *(repo / ".vibe").rglob("*.md")])
    trace = Trace(arm_dir / "trace.jsonl")
    if agent_cmd:
        run_command_agent(agent_cmd, repo, task, with_map, trace)
    else:
        ScriptedAgent(repo, task, trace).run(with_map)
    ok, acc_out = _run(["python", str((task_dir / task["acceptance"]).resolve())], repo)
    tests, test_out = _run(task["test_cmd"], repo)
    (arm_dir / "acceptance.txt").write_text(acc_out, encoding="utf-8")
    (arm_dir / "tests.txt").write_text(test_out, encoding="utf-8")
    res = {"arm": arm, "context_tokens": trace.total, "files_read": len(trace.read_files),
           "task_succeeded": ok, "tests_pass": tests, "tests_passed_before": before,
           "map_in_sync": None, "map_size_tokens": map_tokens}
    if with_map:
        res["map_in_sync"] = not layer.check(repo)["drift"]
    return res


def evaluate(task_dir: Path, out: Path, agent_cmd: str = "") -> dict:
    task_dir = Path(task_dir).resolve()
    task = json.loads((task_dir / "task.json").read_text(encoding="utf-8"))
    out.mkdir(parents=True, exist_ok=True)
    result = {"task": task["id"], "agent": agent_cmd or "scripted stand-in (not a model)",
              "arms": [run_arm(task_dir, task, out, arm, agent_cmd) for arm in ARMS]}
    (out / "results.json").write_text(json.dumps(result, indent=2), encoding="utf-8")
    return result


def main(task_dir: Path, out: str = "", agent_cmd: str = "") -> int:
    out_dir = Path(out).resolve() if out else Path(tempfile.mkdtemp(prefix="vibe-eval-"))
    res = evaluate(task_dir, out_dir, agent_cmd)
    print(f"task:  {res['task']}\nagent: {res['agent']}\n")
    print(f"{'arm':<13}{'context tokens':>15}{'files read':>12}{'task succeeded':>16}{'tests pass':>12}{'map in sync':>13}")
    for a in res["arms"]:
        show = lambda v: "-" if v is None else ("yes" if v is True else "no" if v is False else str(v))
        print(f"{a['arm']:<13}{show(a['context_tokens']):>15}{a['files_read']:>12}"
              f"{show(a['task_succeeded']):>16}{show(a['tests_pass']):>12}{show(a['map_in_sync']):>13}")
    print(f"\nresults, traces and workspaces: {out_dir}")
    return 0
