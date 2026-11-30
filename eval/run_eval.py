"""Vibe Agent evaluation runner. Standard library only.

One invocation is one run: a fresh sandbox, one condition, one headless agent call with a fresh
context, one row appended to the results file.

    python eval/run_eval.py run --repo tinyshop --task bugfix-last-unit --condition full --run 1 --tier small
    python eval/run_eval.py selfcheck tinyshop     # are the tasks themselves sound?
    python eval/run_eval.py prepare flask          # fetch and verify a pinned repository
    python eval/run_eval.py list

Conditions differ only in the metadata delivered as files in the repository:
    none      no map: any .vibe folder, MAP.md, README-AI.md and pointers to them are removed
    map-only  only .vibe/MAP.md, with a one-line pointer to it
    full      the complete layer exactly as `vibe init` writes it

Without the `claude` command (or with --dry-run) everything except the agent call still happens and
the row is marked dry_run. See README.md in this folder for the design and what each column means.
"""
from __future__ import annotations

import argparse
import ast
import builtins
import csv
import datetime
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
import time
from pathlib import Path

EVAL = Path(__file__).resolve().parent
ROOT = EVAL.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(EVAL))
import agents  # noqa: E402
import gen_synth  # noqa: E402
from vibeagent import functions, layer  # noqa: E402

CONDITIONS = ("none", "map-only", "full")
COLUMNS = ["timestamp", "repo", "commit", "task", "condition", "model", "run", "tests_passed", "tests_total",
           "input_tokens", "output_tokens", "files_opened_before_first_edit", "hallucinated_refs",
           "map_build_seconds", "map_build_tokens", "wall_seconds", "dry_run",
           # appended later; older rows carry empty values for them (see append_row)
           "visible_tests_passed", "visible_tests_total", "peak_context_tokens",
           # provenance: the agent harness and its version; `model` holds the exact model id
           "agent", "agent_version",
           # structural duplicate groups (vibe's detector) present after the run that were not present before it
           "new_duplicate_groups"]
# what an older row gets for a column that did not exist when it was written, where "" would be wrong
COLUMN_DEFAULTS = {"agent": "claude-code"}      # every run before the column existed was a Claude Code run
MAP_ONLY_POINTER = ("> **AI agents:** an architecture map of this repository is at `.vibe/MAP.md`. "
                    "Read it before changing code.")
_GIT_ID = ["-c", "user.name=vibe-eval", "-c", "user.email=vibe-eval@example.invalid", "-c", "core.autocrlf=false"]


class EvalError(Exception):
    """Something about the set-up is wrong; the message says what."""


def _git(args: list[str], cwd: Path | None = None, binary: bool = False, timeout: int = 600):
    p = subprocess.run(["git", *args], cwd=str(cwd) if cwd else None, capture_output=True, timeout=timeout)
    if p.returncode != 0:
        raise EvalError(f"git {' '.join(args[:3])} failed: {p.stderr.decode('utf-8', 'replace').strip()[-300:]}")
    return p.stdout if binary else p.stdout.decode("utf-8", "replace").strip()


# ------------------------------------------------------------------ pinned repos

def load_repos() -> dict:
    return json.loads((EVAL / "repos.json").read_text(encoding="utf-8"))


def ensure_repo(name: str, source_dir: str = "") -> tuple[Path, str]:
    """A local git checkout that contains the pinned commit, and that commit's id.

    `source_dir` replaces the pin with the HEAD of a local repository; it exists so the harness can
    be tested offline, and the commit it records is that repository's, not the pinned one."""
    if source_dir:
        return Path(source_dir), _git(["rev-parse", "HEAD"], Path(source_dir))
    repos = load_repos()
    if name not in repos:
        raise EvalError(f"unknown repo {name!r}; known: {', '.join(repos)}")
    spec = repos[name]
    if spec.get("status") == "todo":
        raise EvalError(f"repo {name!r} is not pinned yet: {spec.get('note', '')}")
    if spec.get("generated"):                               # a synthetic repository: generate, verify its hash, commit it
        try:
            path = gen_synth.ensure(name, spec, EVAL / "cache")
        except gen_synth.SynthError as e:
            raise EvalError(str(e)) from None
        if not (path / ".git").exists():
            _git(["init", "-q", "-b", "main"], path)
            _git(["add", "-A"], path)
            env = {**os.environ, "GIT_AUTHOR_DATE": "2026-01-01T00:00:00Z", "GIT_COMMITTER_DATE": "2026-01-01T00:00:00Z"}
            p = subprocess.run(["git", *_GIT_ID, "commit", "-q", "-m", f"Generated {name} (seed {spec['generated']['seed']})"],
                               cwd=str(path), capture_output=True, env=env)
            if p.returncode != 0:
                raise EvalError(f"{name}: could not commit the generated repository: {p.stderr.decode('utf-8', 'replace')[-300:]}")
        return path, _git(["rev-parse", "HEAD"], path)
    if spec.get("path"):                                    # a repository already on this machine
        path = Path(spec["path"])
        if not (path / ".git").exists():
            raise EvalError(f"{name}: {path} is not a git repository on this machine")
    else:                                                   # fetched once into the cache, never committed here
        path = EVAL / "cache" / name
        if not (path / ".git").exists():
            path.parent.mkdir(parents=True, exist_ok=True)
            if spec.get("tag") and spec.get("shallow", True):
                _git(["clone", "--quiet", "--depth", "1", "--branch", spec["tag"], spec["url"], str(path)])
            else:                                           # a full clone, so the map gets the real history
                _git(["clone", "--quiet", spec["url"], str(path)], timeout=3600)
    try:
        found = _git(["rev-parse", "--verify", spec["commit"] + "^{commit}"], path)
    except EvalError:
        raise EvalError(f"{name}: pinned commit {spec['commit']} is not in {path}") from None
    return path, found


def export(repo: Path, commit: str, dest: Path) -> None:
    """Write the tree of `commit` into `dest`, with no .git folder and nothing uncommitted."""
    dest.mkdir(parents=True)
    with tarfile.open(fileobj=io.BytesIO(_git(["archive", "--format=tar", commit], repo, binary=True))) as tar:
        for member in tar.getmembers():
            target = (dest / member.name).resolve()
            if dest.resolve() not in target.parents and target != dest.resolve():
                raise EvalError(f"refusing to extract {member.name!r} outside the sandbox")
        tar.extractall(dest)


def clone_shared(repo: Path, commit: str, dest: Path) -> None:
    """A sandbox for a heavy repository: a clone that borrows the cache's object store (`--shared`, no object
    copying) and checks out `commit` detached, so the map sees the real history. The cache is never written to:
    the sandbox has its own index, working tree and refs, and only reads objects from the cache."""
    _git(["clone", "--quiet", "--shared", "--no-checkout", str(repo), str(dest)])
    _git([*_GIT_ID, "checkout", "--quiet", "--detach", commit], dest)
    _git(["clean", "-fdxq"], dest)


def remove_files(dest: Path, paths: list[str]) -> None:
    """Remove held-out files from the sandbox; a missing one is an error, never a silent skip."""
    for rel in paths:
        path = dest / rel
        if not path.is_file():
            raise EvalError(f"cannot hold out {rel}: not a file in the sandbox")
        path.unlink()


# -------------------------------------------------------------------- conditions

def _strip_pointer(path: Path, replacement: str = "") -> None:
    if not path.is_file():
        return
    text = path.read_text(encoding="utf-8").replace("\r\n", "\n")
    a, b = text.find(layer.POINTER_OPEN), text.find(layer.POINTER_CLOSE)
    if a < 0 or b < 0:
        return
    b += len(layer.POINTER_CLOSE)
    new = text[:a] + replacement + text[b:]
    if not replacement:
        new = re.sub(r"\n{3,}", "\n\n", new)
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write(new)


def strip_layer(dest: Path) -> None:
    """Remove every trace of the metadata layer, so all conditions start from the same plain repo."""
    shutil.rmtree(dest / layer.VIBE, ignore_errors=True)
    for name in (layer.AI_README, "MAP.md"):
        (dest / name).unlink(missing_ok=True)
    for name in layer.POINTER_FILES:
        _strip_pointer(dest / name)


def apply_patches(dest: Path, patches: list[dict]) -> None:
    """Apply exact-text replacements. A patch whose text is not found is an error, never a silent skip."""
    for patch in patches:
        path = dest / patch["file"]
        if "content" in patch:                              # a whole new file
            path.parent.mkdir(parents=True, exist_ok=True)
            with open(path, "w", encoding="utf-8", newline="\n") as f:
                f.write(patch["content"])
            continue
        text = path.read_text(encoding="utf-8").replace("\r\n", "\n")
        found = text.count(patch["old"])
        want = patch.get("count", 1)
        if found == 0 or (want != "all" and found != want):
            raise EvalError(f"patch for {patch['file']} expected its text {want} time(s), found {found}")
        with open(path, "w", encoding="utf-8", newline="\n") as f:
            f.write(text.replace(patch["old"], patch["new"]))


def layer_tokens(dest: Path) -> int:
    """Size of the delivered metadata, at len(text) // 4: the .vibe Markdown files and README-AI.md."""
    files = [p for p in (dest / layer.VIBE).rglob("*.md")] if (dest / layer.VIBE).exists() else []
    files += [dest / layer.AI_README] if (dest / layer.AI_README).is_file() else []
    return sum(len(p.read_text(encoding="utf-8")) // 4 for p in files)


def build_condition(dest: Path, condition: str, agent_notes: str, allowed: tuple = CONDITIONS) -> tuple[float, int]:
    """Turn a plain sandbox into one condition. Returns (seconds to build the layer, its size in tokens)."""
    if condition not in CONDITIONS:
        raise EvalError(f"unknown condition {condition!r}; choose from {', '.join(CONDITIONS)}")
    if condition not in allowed:
        raise EvalError(f"condition {condition!r} is not run for this repository; it has {', '.join(allowed)}")
    # The same agent notes file in every condition; `vibe init` adds its pointer to it, as it would in a
    # repository already set up for an agent. Without it a Claude Code agent has no reason to find the map.
    with open(dest / "CLAUDE.md", "w", encoding="utf-8", newline="\n") as f:
        f.write(agent_notes)
    seconds, size = 0.0, 0
    if condition != "none":
        start = time.perf_counter()
        layer.build(dest, incremental=False)
        seconds = round(time.perf_counter() - start, 3)
        if condition == "map-only":
            vibe = dest / layer.VIBE
            for p in sorted(vibe.iterdir()):
                if p.name != "MAP.md":
                    shutil.rmtree(p) if p.is_dir() else p.unlink()
            (dest / layer.AI_README).unlink(missing_ok=True)
            for name in layer.POINTER_FILES:
                _strip_pointer(dest / name, MAP_ONLY_POINTER)
            index = (vibe / "MAP.md").read_text(encoding="utf-8")
            # the index's own preamble points at files this condition does not have
            index = re.sub(r"(\d+ source module\(s\), \d+ test module\(s\)\.) Each module has.*", r"\1", index)
            with open(vibe / "MAP.md", "w", encoding="utf-8", newline="\n") as f:
                f.write(index)
        size = layer_tokens(dest)
    if not (dest / ".git").exists():                       # a shared clone keeps its history; the baseline goes on top
        _git(["init", "-q", "-b", "main"], dest)
    _git(["add", "-A"], dest)
    _git([*_GIT_ID, "commit", "-q", "--allow-empty", "-m", "Evaluation baseline"], dest)
    return seconds, size


# ------------------------------------------------------------------------- tasks

def load_task(repo: str, task: str) -> dict:
    path = EVAL / "tasks" / repo / f"{task}.json"
    if not path.is_file():
        raise EvalError(f"no task {task!r} for {repo}; see `run_eval.py list`")
    data = json.loads(path.read_text(encoding="utf-8"))
    data["_dir"] = path.parent
    return data


def tasks_for(repo: str) -> list[str]:
    return sorted(p.stem for p in (EVAL / "tasks" / repo).glob("*.json"))


_RUNNER = r"""
import importlib.util, json, sys, unittest
spec = importlib.util.spec_from_file_location("hidden_tests", sys.argv[1])
mod = importlib.util.module_from_spec(spec)
try:
    spec.loader.exec_module(mod)
    suite = unittest.defaultTestLoader.loadTestsFromModule(mod)
except BaseException as e:                      # the code under test does not even import
    print("@@RESULT " + json.dumps({"passed": 0, "total": int(sys.argv[2]), "error": repr(e)}))
    raise SystemExit(0)
result = unittest.TextTestRunner(stream=sys.stderr, verbosity=2).run(suite)
bad = len(result.failures) + len(result.errors)
print("@@RESULT " + json.dumps({"passed": result.testsRun - bad, "total": result.testsRun}))
"""


def count_tests(test_file: Path) -> int:
    return len(re.findall(r"^\s+def test_", test_file.read_text(encoding="utf-8"), re.M))


def run_tests(dest: Path, test_file: Path, timeout: int = 300) -> tuple[int, int, str]:
    """Run a unittest file against the sandbox. Returns (passed, total, output). The file is read from
    where it lives, outside the sandbox, and never copied in."""
    total = count_tests(test_file)
    env = {**os.environ, "PYTHONPATH": str(dest), "PYTHONDONTWRITEBYTECODE": "1"}
    try:
        p = subprocess.run([sys.executable, "-c", _RUNNER, str(test_file), str(total)], cwd=str(dest), env=env,
                           capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=timeout)
    except subprocess.TimeoutExpired:
        return 0, total, f"timed out after {timeout}s"
    m = re.search(r"@@RESULT (\{.*\})", p.stdout)
    if not m:
        return 0, total, (p.stdout + p.stderr)[-3000:]
    res = json.loads(m.group(1))
    return res["passed"], res["total"], (p.stderr + ("\n" + res["error"] if res.get("error") else ""))[-3000:]


_DJANGO_RAN = re.compile(r"^Ran (\d+) tests?", re.M)
_DJANGO_BAD = re.compile(r"^FAILED \((.*)\)", re.M)


def parse_django_result(output: str, expected: int) -> tuple[int, int]:
    """(passed, total) from a unittest-style run (`python -m unittest`, Django's `runtests.py`). Failures and
    errors count against; skips do not. When the suite did not even run (import error, no "Ran N tests" line)
    every expected test counts as failed."""
    m = _DJANGO_RAN.search(output)
    if not m:
        return 0, expected
    total = int(m.group(1))
    bad = 0
    failed = _DJANGO_BAD.search(output)
    if failed:
        for part in failed.group(1).split(","):
            key, _, value = part.strip().partition("=")
            if key in ("failures", "errors"):
                bad += int(value)
    return max(total - bad, 0), total


def django_test_entries(task: dict) -> list[dict]:
    """The held-out Django modules a task is scored by: one, or a list under `scoring.tests`."""
    scoring = task["scoring"]
    entries = scoring["tests"] if isinstance(scoring["tests"], list) else [scoring]
    return [{"file": task["_dir"] / e.get("file", e.get("tests")), "dest": e["dest"], "label": e["label"]} for e in entries]


def run_django_tests(dest: Path, entries: list[dict], timeout: int = 1800) -> tuple[int, int, str]:
    """Score with Django test modules held out of the sandbox: copy each in at its Django path only now, run its
    label with Django's own `tests/runtests.py` on the agent's edited code, then take it out again. With more
    than one module (a change spanning subsystems) the counts are summed."""
    passed = total = 0
    outputs = []
    env = {**os.environ, "PYTHONPATH": str(dest), "PYTHONDONTWRITEBYTECODE": "1"}
    for entry in entries:
        target = dest / entry["dest"]
        if target.exists():
            raise EvalError(f"{entry['dest']} is present in the sandbox; it should have been held out")
        expected = count_tests(entry["file"])
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(entry["file"], target)
        cmd = [sys.executable, "tests/runtests.py", entry["label"], "--parallel=1", "--noinput"]
        try:
            p = subprocess.run(cmd, cwd=str(dest), env=env, capture_output=True, text=True, encoding="utf-8",
                               errors="replace", timeout=timeout)
            output = p.stdout + p.stderr
        except subprocess.TimeoutExpired:
            output = f"timed out after {timeout}s"
        finally:
            target.unlink(missing_ok=True)
        got, want = parse_django_result(output, expected)
        passed, total = passed + got, total + want
        outputs.append(f"### {entry['label']}\n{output[-1500:]}")
    return passed, total, "\n".join(outputs)[-6000:]


def duplicate_groups(dest: Path) -> set[tuple]:
    """vibe's structural duplicate groups in the sandbox's code right now, as a set of hashable groups
    (identical groups and similar pairs alike), computed from a fresh scan without writing any map file."""
    modules, _ = layer._scan(dest, None)
    dups = functions.duplicates(modules)
    return {tuple(g) for g in dups["identical"]} | {tuple(p[:2]) for p in dups["similar"]}


def visible_test_cmd(spec: dict, task: dict) -> list[str]:
    """The repository's own test suite: its `test_cmd`, or for a repository whose whole suite is too large
    the labels the task names (`visible_tests`, run with Django's `tests/runtests.py`). Empty when neither."""
    if task.get("visible_tests"):
        return [sys.executable, "tests/runtests.py", *task["visible_tests"], "--parallel=1", "--noinput"]
    return [sys.executable if c == "python" else c for c in spec.get("test_cmd", [])]


def run_visible_tests(dest: Path, spec: dict, task: dict, timeout: int = 1800) -> tuple[int | str, int | str, str]:
    """Run the repository's own tests in the sandbox after the agent is done: (passed, total, output). This is
    the regression check: the same suite passes in the fresh sandbox. Empty values when the repository has no
    visible suite the harness knows how to run."""
    cmd = visible_test_cmd(spec, task)
    if not cmd:
        return "", "", ""
    env = {**os.environ, "PYTHONPATH": str(dest), "PYTHONDONTWRITEBYTECODE": "1"}
    try:
        p = subprocess.run(cmd, cwd=str(dest), env=env, capture_output=True, text=True, encoding="utf-8",
                           errors="replace", timeout=timeout)
        output = p.stdout + p.stderr
    except subprocess.TimeoutExpired:
        output = f"timed out after {timeout}s"
    passed, total = parse_django_result(output, 0)
    return passed, total, output[-3000:]


def score_tests(dest: Path, task: dict) -> tuple[int, int, str]:
    """Run a task's held-out tests against the sandbox, whichever kind they are."""
    scoring = task["scoring"]
    if scoring["type"] == "django_tests":
        return run_django_tests(dest, django_test_entries(task))
    return run_tests(dest, task["_dir"] / scoring["tests"])


def score_key_facts(answer: str, facts: list[dict]) -> tuple[int, int, list[str]]:
    """How many recorded key facts the answer states. A fact is met when any of its `any_of` patterns
    matches (case-insensitive regular expressions); a `must_not` fact is met when none matches."""
    missed = []
    for fact in facts:
        hit = any(re.search(p, answer, re.I) for p in fact.get("any_of", fact.get("must_not", [])))
        if hit == ("must_not" in fact):
            missed.append(fact["name"])
    return len(facts) - len(missed), len(facts), missed


# ------------------------------------------------------------------------- agent

def find_agent(name: str = "claude-code") -> str | None:
    """The agent's command on this machine, or None; kept for the dry-run decision and `list`."""
    try:
        agent = agents.get_agent(name)
    except agents.AgentError:
        return None
    return shutil.which(agent.command) if agent.available() else None


def parse_transcript(events: list[dict], dest: Path) -> dict:
    """The claude-code adapter's transcript parser (the adapters live in agents.py)."""
    return agents.ClaudeCodeAgent().parse(events, dest)


shell_reads = agents.shell_reads
AGENT_TOOLS, AGENT_BLOCKED, AGENT_TIMEOUT = agents.AGENT_TOOLS, agents.AGENT_BLOCKED, agents.AGENT_TIMEOUT


# ---------------------------------------------------------------- hallucinations

_FILE_REF = re.compile(r"(?<![\w/.-])((?:[\w.-]+/)*[\w-]+\.(?:py|md|json|toml|txt|cfg|ini|ya?ml))(?![\w/-])")
_CALL_REF = re.compile(r"`([A-Za-z_][\w.]*)\(")


def _defined_names(dest: Path) -> tuple[set[str], set[str]]:
    """Every function, method and class name defined in the sandbox, and the names of its modules."""
    names, modules = set(), set()
    for path in dest.rglob("*.py"):
        if ".git" in path.parts:
            continue
        modules.update(path.relative_to(dest).with_suffix("").parts)
        try:
            tree = ast.parse(path.read_text(encoding="utf-8", errors="replace"))
        except SyntaxError:
            continue
        for node in ast.walk(tree):
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                names.add(node.name)
    return names, modules


def hallucinated_refs(dest: Path, answer: str, read_targets: list[str], held_out: list[str] = ()) -> list[str]:
    """Files and functions the agent referred to that do not exist in the sandbox after the run.

    A heuristic, kept deliberately narrow so it under-counts and never invents a failure:
      - a file the agent tried to Read that is not there, unless it is a file the task held out
        (a real file of the repository, removed for scoring; naming it is not an invention);
      - a file path in its final answer that matches no file (by full relative path, or by name alone
        when the answer gave no folder);
      - a called name in backticks, like `foo(` or `module.foo(`, where the bare name is neither
        defined in the repository nor a Python builtin, or where the dotted name starts with one of the
        repository's own modules or classes and ends in something that is not defined."""
    files = {p.relative_to(dest).as_posix() for p in dest.rglob("*") if p.is_file() and ".git" not in p.parts}
    files |= {h.replace("\\", "/") for h in held_out}
    basenames = {f.rsplit("/", 1)[-1] for f in files}
    names, modules = _defined_names(dest)
    out: list[str] = []
    for target in read_targets:
        if target not in files and not target.startswith(".."):
            out.append(f"file: {target}")
    for ref in _FILE_REF.findall(answer or ""):
        ref = ref.lstrip("./")
        ok = (ref in files or any(f.endswith("/" + ref) for f in files)) if "/" in ref else ref in basenames
        if not ok:
            out.append(f"file: {ref}")
    for ref in _CALL_REF.findall(answer or ""):
        parts = ref.split(".")
        if len(parts) == 1:
            ok = parts[0] in names or hasattr(builtins, parts[0])
        elif parts[0] in modules or parts[0] in names:
            ok = parts[-1] in names
        else:
            ok = True                                        # self.x(), os.path.join(): not this repository's business
        if not ok:
            out.append(f"function: {ref}")
    return sorted(set(out))


# --------------------------------------------------------------------------- run

def prepare_sandbox(repo: str, task: dict, condition: str, source_dir: str = "") -> tuple[Path, str, float, int]:
    path, commit = ensure_repo(repo, source_dir)
    spec = load_repos().get(repo, {})
    dest = Path(tempfile.mkdtemp(prefix="vibe-eval-")) / spec.get("sandbox_name", repo)
    if spec.get("copy") == "clone-shared":                  # heavy repositories keep their history, see REPOS.md
        clone_shared(path, commit, dest)
    else:
        export(path, commit, dest)
    strip_layer(dest)
    setup = task.get("setup") or {}
    apply_patches(dest, setup.get("patches", []))
    remove_files(dest, setup.get("remove", []))
    seconds, size = build_condition(dest, condition, spec.get("agent_notes", f"# {repo}\n"),
                                    tuple(spec.get("conditions", CONDITIONS)))
    return dest, commit, seconds, size


def _remove(dest: Path) -> None:
    def force(func, path, _exc):
        os.chmod(path, 0o700)
        func(path)
    shutil.rmtree(dest.parent, onerror=force)


def load_models() -> dict:
    return json.loads((EVAL / "models.json").read_text(encoding="utf-8"))


def resolve_model(model: str = "", tier: str = "", agent_name: str = "") -> tuple[str, str]:
    """(exact model id, agent) for a run: `model` as given, or what a tier in models.json names. A tier that
    belongs to another agent (the `local` tier runs through opencode) selects that agent; naming a different
    one explicitly is an error, never a silent switch. A tier whose key is still pending cannot be run."""
    if model and tier:
        raise EvalError("give --model or --tier, not both")
    if not tier:
        return model, agent_name or "claude-code"
    tiers = load_models()["tiers"]
    if tier not in tiers:
        raise EvalError(f"unknown tier {tier!r}; models.json has: {', '.join(tiers)}")
    entry = tiers[tier]
    if entry.get("status") == "needs_api_key" or not entry.get("model"):
        raise EvalError(f"tier {tier!r} has no verified model yet ({entry.get('status', 'no model')}); "
                        "see README.md, 'Pending providers'")
    tier_agent = entry.get("agent", "claude-code")
    if agent_name and agent_name != tier_agent:
        raise EvalError(f"tier {tier!r} runs through agent {tier_agent!r}, not {agent_name!r}")
    return entry["model"], tier_agent


def run_once(repo: str, task_id: str, condition: str, model: str = "", run: int = 1, dry_run: bool = False,
             source_dir: str = "", results: Path | None = None, keep: bool = False, agent_name: str = "",
             tier: str = "") -> dict:
    model, agent_name = resolve_model(model, tier, agent_name)
    agent = agents.get_agent(agent_name) if not dry_run else None   # an unconfigured agent fails here, by name
    dry = dry_run or not agent.available()
    if not dry and not model:
        raise EvalError("an agent run needs the model named exactly: pass --model <id> or --tier <frontier|mid|small> "
                        "(dry runs are exempt)")
    agent_version = agent.version() if not dry else ""
    task = load_task(repo, task_id)
    spec = load_repos().get(repo, {})
    dest, commit, build_seconds, build_tokens = prepare_sandbox(repo, task, condition, source_dir)
    stamp = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    run_dir = (results or EVAL / "results" / "results.csv").parent / "runs" / \
        f"{stamp.replace(':', '')}-{repo}-{task_id}-{condition}-{run}"
    run_dir.mkdir(parents=True, exist_ok=True)
    try:
        parsed = {"answer": "", "input_tokens": "", "output_tokens": "", "model": model or "", "read_targets": [],
                  "files_opened_before_first_edit": "", "peak_context_tokens": ""}
        wall = 0.0
        # duplicate groups before the agent touches anything, for code tasks on repositories small enough to scan twice
        code_task = task["scoring"]["type"] in ("hidden_tests", "django_tests")
        dups_before = duplicate_groups(dest) if code_task and not spec.get("skip_duplicate_scoring") else None
        if not dry:
            events, wall = agent.run(dest, task["prompt"], model, extra_tools=spec.get("agent_tools_extra", []))
            with open(run_dir / "transcript.jsonl", "w", encoding="utf-8") as f:
                f.writelines(json.dumps(e) + "\n" for e in events)
            for ev in events:                                   # an adapter's own log lives with the sandbox; keep it
                if ev.get("type") == "harness" and ev.get("log_path") and Path(ev["log_path"]).is_file():
                    shutil.copyfile(ev["log_path"], run_dir / "agent.log")
            parsed = agent.parse(events, dest)
            # the model column is what the agent reports having used; a mismatch with the pin is recorded, not hidden
            if parsed["model"] and parsed["model"] != model:
                print(f"warning: asked for model {model!r}, transcript reports {parsed['model']!r}", file=sys.stderr)
            parsed["model"] = parsed["model"] or model
        scoring = task["scoring"]
        visible: tuple = ("", "", "")
        if scoring["type"] in ("hidden_tests", "django_tests"):
            passed, total, output = score_tests(dest, task)
            (run_dir / "hidden_tests.txt").write_text(output, encoding="utf-8")
            missed: list[str] = []
            visible = run_visible_tests(dest, spec, task)        # did the change break the repository's own tests?
            if visible[2]:
                (run_dir / "visible_tests.txt").write_text(visible[2], encoding="utf-8")
        else:
            passed, total, missed = score_key_facts(parsed["answer"], scoring["facts"])
        refs = [] if dry else hallucinated_refs(dest, parsed["answer"], parsed["read_targets"],
                                                (task.get("setup") or {}).get("remove", []))
        new_dups: list = []
        new_dup_count: int | str = ""
        if dups_before is not None:
            new_dups = sorted(duplicate_groups(dest) - dups_before)
            new_dup_count = len(new_dups)
        _git(["add", "-A"], dest)
        (run_dir / "changes.diff").write_text(_git(["diff", "--cached", "--", ".", ":!.vibe"], dest), encoding="utf-8")
        row = {"timestamp": stamp, "repo": repo, "commit": commit, "task": task_id, "condition": condition,
               "model": parsed["model"] if not dry else (model or ""), "run": run,
               "tests_passed": passed, "tests_total": total,
               "input_tokens": parsed["input_tokens"], "output_tokens": parsed["output_tokens"],
               "files_opened_before_first_edit": parsed["files_opened_before_first_edit"],
               "hallucinated_refs": "" if dry else len(refs),
               "map_build_seconds": build_seconds, "map_build_tokens": build_tokens,
               "wall_seconds": wall, "dry_run": "true" if dry else "false",
               "agent": agent_name, "agent_version": agent_version,
               "visible_tests_passed": visible[0], "visible_tests_total": visible[1],
               "peak_context_tokens": parsed["peak_context_tokens"] if not dry else "",
               "new_duplicate_groups": new_dup_count}
        detail = {**row, "kind": task["kind"], "missed_facts": missed, "hallucinated": refs,
                  "model_requested": model, "tier": tier, "new_duplicates": [list(g) for g in new_dups],
                  **{k: parsed.get(k) for k in ("files_opened", "files_edited", "tool_calls", "searches_before_first_edit",
                                         "permission_denials", "cost_usd", "turns", "finished", "answer")}}
        (run_dir / "summary.json").write_text(json.dumps(detail, indent=2), encoding="utf-8")
        append_row(results or EVAL / "results" / "results.csv", row)
        return {**row, "_run_dir": str(run_dir), "_sandbox": str(dest) if keep else ""}
    finally:
        if not keep:
            _remove(dest)


def migrate_results(path: Path) -> bool:
    """Bring a results file written with an older, shorter header up to COLUMNS: rewrite the header and pad
    every existing row with empty values for the new columns. Existing values are not touched. Returns
    whether anything changed. The older header must be a prefix of COLUMNS; anything else is an error."""
    if not path.exists() or path.stat().st_size == 0:
        return False
    with open(path, encoding="utf-8", newline="") as f:
        reader = csv.reader(f)
        header = next(reader, [])
        rows = list(reader)
    if header == COLUMNS:
        return False
    if header != COLUMNS[:len(header)]:
        raise EvalError(f"{path} has columns {header}, which this version of the runner cannot extend")
    with open(path, "w", encoding="utf-8", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(COLUMNS)
        for row in rows:
            writer.writerow(row + [COLUMN_DEFAULTS.get(c, "") for c in COLUMNS[len(row):]])
    return True


def append_row(path: Path, row: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    migrate_results(path)
    new = not path.exists() or path.stat().st_size == 0
    with open(path, "a", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=COLUMNS)
        if new:
            writer.writeheader()
        writer.writerow({k: row[k] for k in COLUMNS})


# --------------------------------------------------------------------- selfcheck

def selfcheck(repo: str, source_dir: str = "") -> list[str]:
    """Check the tasks, not an agent. For every code task: on the untouched sandbox the held-out tests
    must fail (the defect is live, or the feature is missing), and with the task's reference solution
    applied they must all pass and the repository's own tests must still pass. Returns the problems."""
    problems = []
    spec = load_repos().get(repo, {})
    for task_id in tasks_for(repo):
        task = load_task(repo, task_id)
        scoring = task["scoring"]
        if scoring["type"] == "key_facts":
            ok, total, missed = score_key_facts(task["reference_answer"], scoring["facts"])
            if ok != total:
                problems.append(f"{task_id}: its own reference answer misses {missed}")
            if score_key_facts("I do not know.", scoring["facts"])[0] == total:
                problems.append(f"{task_id}: an empty answer scores full marks")
            continue
        hidden_files = ([e["file"] for e in django_test_entries(task)] if scoring["type"] == "django_tests"
                        else [task["_dir"] / scoring["tests"]])
        dest, *_ = prepare_sandbox(repo, task, "none", source_dir)
        # the repository's own tests: the whole suite where that is feasible, otherwise the labels the task names
        visible_cmd = visible_test_cmd(spec, task)
        env = {**os.environ, "PYTHONPATH": str(dest), "PYTHONDONTWRITEBYTECODE": "1"}
        try:
            passed, total, _ = score_tests(dest, task)
            if total == 0:
                problems.append(f"{task_id}: no held-out tests found")
            if passed == total:
                problems.append(f"{task_id}: held-out tests already pass before any fix ({passed}/{total})")
            if visible_cmd:
                visible = subprocess.run(visible_cmd, cwd=str(dest), capture_output=True, text=True, env=env)
                if task["kind"] == "bugfix" and visible.returncode != 0:
                    problems.append(f"{task_id}: the seeded defect is caught by the repository's own tests")
            apply_patches(dest, task["reference"])
            passed, total, output = score_tests(dest, task)
            if passed != total:
                problems.append(f"{task_id}: reference solution passes only {passed}/{total} held-out tests\n{output[-600:]}")
            if visible_cmd:
                visible = subprocess.run(visible_cmd, cwd=str(dest), capture_output=True, text=True, env=env)
                if visible.returncode != 0:
                    problems.append(f"{task_id}: reference solution breaks the repository's own tests")
            hidden_texts = {h.read_text(encoding="utf-8") for h in hidden_files}
            if any(p.name.startswith("test_") and p.read_text(encoding="utf-8") in hidden_texts
                   for p in dest.rglob("test_*.py")):
                problems.append(f"{task_id}: the held-out tests are present in the sandbox")
        finally:
            _remove(dest)
    return problems


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("run", help="one run: one repo, task, condition, model and run index")
    p.add_argument("--repo", required=True)
    p.add_argument("--task", required=True)
    p.add_argument("--condition", required=True, choices=CONDITIONS)
    p.add_argument("--model", default="", help="exact model id for the agent (required for a real run unless --tier)")
    p.add_argument("--tier", default="", help="a tier from models.json instead of --model (frontier, mid, small, local, ...)")
    p.add_argument("--agent", default="", help="an agent listed in agents.json (default claude-code, or the tier's agent)")
    p.add_argument("--run", type=int, default=1)
    p.add_argument("--dry-run", action="store_true", help="do everything except call the agent")
    p.add_argument("--source-dir", default="", help="use this local repository's HEAD instead of the pin (testing only)")
    p.add_argument("--results", default="", help="results CSV to append to (default eval/results/results.csv)")
    p.add_argument("--keep-sandbox", action="store_true")
    for name, help_ in (("selfcheck", "validate a repo's tasks against their reference solutions"),
                        ("prepare", "fetch a pinned repo into the cache and verify its commit")):
        p = sub.add_parser(name, help=help_)
        p.add_argument("repo")
        p.add_argument("--source-dir", default="")
    sub.add_parser("list", help="show pinned repos, their tasks and whether an agent is available")
    p = sub.add_parser("migrate", help="bring a results CSV written by an older runner up to the current columns")
    p.add_argument("--results", default="")
    a = ap.parse_args(argv)
    try:
        if a.cmd == "migrate":
            path = Path(a.results) if a.results else EVAL / "results" / "results.csv"
            print(f"{path}: " + ("header rewritten and rows padded" if migrate_results(path) else "already current"))
            return 0
        if a.cmd == "run":
            row = run_once(a.repo, a.task, a.condition, a.model, a.run, a.dry_run, a.source_dir,
                           Path(a.results) if a.results else None, a.keep_sandbox, a.agent, a.tier)
            print(",".join(COLUMNS))
            print(",".join(str(row[c]) for c in COLUMNS))
            if row["dry_run"] == "true":
                print("DRY RUN: the agent was not called" + ("" if a.dry_run else " (no `claude` command found)")
                      + "; token, file and hallucination columns are empty.")
            print(f"details: {row['_run_dir']}" + (f"\nsandbox kept: {row['_sandbox']}" if row["_sandbox"] else ""))
        elif a.cmd == "selfcheck":
            problems = selfcheck(a.repo, a.source_dir)
            print("\n".join(problems) if problems else f"{a.repo}: all {len(tasks_for(a.repo))} tasks are sound.")
            return 1 if problems else 0
        elif a.cmd == "prepare":
            path, commit = ensure_repo(a.repo, a.source_dir)
            spec = load_repos().get(a.repo, {})
            if spec.get("generated"):
                print(f"{a.repo}: generated and verified against tree hash {spec['generated']['tree_hash']}; "
                      f"committed as {commit} at {path}")
            else:
                print(f"{a.repo}: {commit} is available at {path}")
        else:
            for name, spec in load_repos().items():
                tasks = tasks_for(name) if (EVAL / "tasks" / name).is_dir() else []
                pin = spec.get("commit") or (f"tree {spec['generated']['tree_hash'][:12]}... (generated)"
                                             if spec.get("generated") else "not pinned")
                print(f"{name} [{spec.get('size', '?')}{', synthetic' if spec.get('generated') else ''}] {pin}: "
                      + (", ".join(tasks) if tasks else "no tasks yet"))
            print("agent: " + (find_agent() or "no `claude` command found; runs will be dry runs"))
            for name, entry in agents.load_registry().items():
                print(f"  {name}: {entry['status']}")
            print("model tiers (models.json): " + ", ".join(
                f"{t} = {v['model'] or '(' + v.get('status', 'pending') + ')'}" + (f" via {v['agent']}" if v.get("agent") else "")
                for t, v in load_models()["tiers"].items()))
    except (EvalError, agents.AgentError) as e:
        raise SystemExit(f"error: {e}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
