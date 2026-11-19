"""Filesystem store D, evaluator, proposer invocation and the outer search loop."""
from __future__ import annotations

import ast
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

from . import domains

PKG = Path(__file__).parent
DEFAULT_CONFIG = {
    "domain": "textclf",
    "data": "",
    "backend": "anthropic",
    "model": "claude-opus-5-5",
    "effort": "low",
    "workers": 8,
    "eval_timeout_s": 3600,
    "proposer_cmd": "",  # empty = Claude Code headless; else a shell command reading the prompt on stdin
    "proposer_model": "",
    "proposer_timeout_s": 3600,
}
PROPOSER_TOOLS = "Read,Grep,Glob,Write,Edit"


def _read_json(p: Path, default=None):
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def _write_json(p: Path, obj) -> None:
    p.write_text(json.dumps(obj, indent=2), encoding="utf-8")


class Run:
    def __init__(self, path):
        self.dir = Path(path).resolve()
        self.cands = self.dir / "candidates"
        self.staging = self.dir / "staging"
        self.logs = self.dir / "proposer_logs"
        self.heldout = self.dir.with_name(self.dir.name + ".heldout")  # outside the proposer's cwd

    @property
    def config(self) -> dict:
        return {**DEFAULT_CONFIG, **(_read_json(self.dir / "config.json") or {})}

    @property
    def state(self) -> dict:
        return _read_json(self.dir / "state.json") or {"iteration": 0}

    def set_state(self, **kw) -> None:
        _write_json(self.dir / "state.json", {**self.state, **kw})

    def candidates(self) -> list[dict]:
        out = []
        for d in sorted(self.cands.iterdir()) if self.cands.exists() else []:
            meta = _read_json(d / "meta.json")
            if meta:
                meta["scores"] = _read_json(d / "scores.json") or {}
                meta["dir"] = d
                out.append(meta)
        return out

    def frontier(self) -> list[dict]:
        """Pareto frontier: maximize accuracy, minimize context tokens per prediction."""
        ok = [c for c in self.candidates() if c["status"] == "ok"]
        key = lambda c: (c["scores"]["accuracy"], c["scores"]["avg_context_tokens"])
        front = []
        for c in ok:
            a, t = key(c)
            if not any(
                (a2 >= a and t2 <= t) and (a2 > a or t2 < t) for a2, t2 in map(key, ok)
            ):
                front.append(c)
        return sorted(front, key=lambda c: -c["scores"]["accuracy"])

    def write_index(self) -> None:
        front = {c["id"] for c in self.frontier()}
        lines = ["id\titeration\tstatus\taccuracy\tavg_context_tokens\tfrontier\thypothesis"]
        for c in self.candidates():
            s = c["scores"]
            lines.append("\t".join(str(x) for x in (
                c["id"], c["iteration"], c["status"], s.get("accuracy", ""),
                s.get("avg_context_tokens", ""), "yes" if c["id"] in front else "", c.get("hypothesis", ""),
            )))
        (self.dir / "index.tsv").write_text("\n".join(lines) + "\n", encoding="utf-8")
        _write_json(self.dir / "frontier.json", [
            {"id": c["id"], "accuracy": c["scores"]["accuracy"],
             "avg_context_tokens": c["scores"]["avg_context_tokens"]} for c in self.frontier()
        ])


# ---------------------------------------------------------------- evaluation

def _worker(harness: Path, out: Path, cfg: dict, split: str, timeout: int, **over) -> tuple[bool, str]:
    c = {**cfg, **over}
    cmd = [sys.executable, "-m", "metaharness.worker", "--harness", str(harness), "--out", str(out),
           "--data", str(c["data"]), "--split", split, "--domain", c["domain"], "--backend", c["backend"],
           "--model", c["model"], "--effort", c["effort"] or "", "--workers", str(c["workers"]),
           "--limit-support", str(c.get("limit_support", 0)), "--limit-eval", str(c.get("limit_eval", 0))]
    env = {**os.environ, "PYTHONPATH": os.pathsep.join([str(PKG.parent), os.environ.get("PYTHONPATH", "")]),
           "PYTHONIOENCODING": "utf-8"}
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace",
                           timeout=timeout, env=env, cwd=str(out))
    except subprocess.TimeoutExpired:
        return False, f"timed out after {timeout}s"
    if p.returncode != 0:
        return False, (p.stderr or p.stdout)[-4000:]
    return True, ""


def validate(harness: Path, cfg: dict) -> tuple[bool, str]:
    """Interface validation: static shape check, then a tiny smoke run on the mock backend."""
    try:
        tree = ast.parse(harness.read_text(encoding="utf-8"))
    except (OSError, SyntaxError) as e:
        return False, f"cannot parse harness.py: {e}"
    cls = next((n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == "Harness"), None)
    if cls is None:
        return False, "no top-level `class Harness`"
    methods = {n.name for n in cls.body if isinstance(n, ast.FunctionDef)}
    missing = domains.load(cfg["domain"]).METHODS - methods
    if missing:
        return False, f"Harness is missing methods: {sorted(missing)}"
    with tempfile.TemporaryDirectory() as tmp:
        ok, msg = _worker(harness, Path(tmp), cfg, "search", 120,
                          backend="mock", workers=2, limit_support=24, limit_eval=4)
        if not ok:
            return False, "smoke test crashed:\n" + msg
        results = [json.loads(l) for l in (Path(tmp) / "results.jsonl").read_text(encoding="utf-8").splitlines()]
        errs = [r["error"] for r in results if "error" in r]
        if errs:
            return False, "smoke test: the harness raised:\n" + errs[0]
    return True, ""


def add_candidate(run: Run, harness_src: Path, name: str, iteration: int, notes: str = "") -> dict:
    """Validate + evaluate a harness on the search split and file it in D."""
    cfg = run.config
    n = len(list(run.cands.iterdir())) if run.cands.exists() else 0
    cid = f"{n:03d}_{''.join(ch if ch.isalnum() or ch in '-_' else '_' for ch in name)[:40]}"
    d = run.cands / cid
    d.mkdir(parents=True)
    shutil.copyfile(harness_src, d / "harness.py")
    if notes:
        (d / "notes.md").write_text(notes, encoding="utf-8")
    hypothesis = next((l.strip("# ").strip() for l in notes.splitlines() if l.strip()), "")[:160]
    meta = {"id": cid, "iteration": iteration, "status": "ok", "hypothesis": hypothesis.replace("\t", " "),
            "created": time.strftime("%Y-%m-%dT%H:%M:%S")}
    ok, msg = validate(d / "harness.py", cfg)
    if not ok:
        meta["status"] = "invalid"
    else:
        ok, msg = _worker(d / "harness.py", d, cfg, "search", cfg["eval_timeout_s"])
        if not ok:
            meta["status"] = "failed"
    if not ok:
        (d / "error.txt").write_text(msg, encoding="utf-8")
    _write_json(d / "meta.json", meta)
    run.write_index()
    meta["scores"] = _read_json(d / "scores.json") or {}
    return meta


# ------------------------------------------------------------------ proposer

def propose(run: Run, iteration: int, k: int) -> Path:
    """Ask the proposer agent to write k new harnesses into staging/iter_NNN/."""
    cfg = run.config
    stage = run.staging / f"iter_{iteration:03d}"
    stage.mkdir(parents=True, exist_ok=True)
    run.logs.mkdir(exist_ok=True)
    rel = stage.relative_to(run.dir).as_posix()
    prompt = (
        f"You are the proposer in a Meta-Harness search. Read SKILL.md in the current directory and "
        f"follow it. This is iteration {iteration}. Write exactly {k} new candidate harness(es), each "
        f"as {rel}/<short_name>/harness.py with a {rel}/<short_name>/notes.md beside it."
    )
    env = {**os.environ, "MH_ITERATION": str(iteration), "MH_K": str(k), "MH_STAGING": str(stage)}
    if cfg["proposer_cmd"]:
        cmd, shell = cfg["proposer_cmd"], True
    else:
        exe = shutil.which("claude")
        if not exe:
            raise RuntimeError("`claude` CLI not found on PATH; install Claude Code or set proposer_cmd in config.json")
        cmd, shell = [exe, "-p", "--allowedTools", PROPOSER_TOOLS, "--permission-mode", "acceptEdits"], False
        if cfg["proposer_model"]:
            cmd += ["--model", cfg["proposer_model"]]
    try:
        p = subprocess.run(cmd, shell=shell, input=prompt, capture_output=True, text=True, encoding="utf-8",
                           errors="replace", cwd=str(run.dir), env=env, timeout=cfg["proposer_timeout_s"])
        log = f"exit={p.returncode}\n--- stdout ---\n{p.stdout}\n--- stderr ---\n{p.stderr}"
    except subprocess.TimeoutExpired:
        log = f"proposer timed out after {cfg['proposer_timeout_s']}s"
    (run.logs / f"iter_{iteration:03d}.txt").write_text(log, encoding="utf-8")
    return stage


def step(run: Run, k: int, say=print) -> list[dict]:
    """One iteration of Algorithm 1: propose k harnesses, validate, evaluate, store."""
    it = run.state["iteration"] + 1
    say(f"[iter {it}] proposer is reading the archive and writing {k} candidate(s)...")
    stage = propose(run, it, k)
    added = []
    for d in sorted(p for p in stage.iterdir() if (p / "harness.py").is_file()):
        notes = (d / "notes.md").read_text(encoding="utf-8", errors="replace") if (d / "notes.md").exists() else ""
        say(f"[iter {it}] evaluating {d.name}...")
        meta = add_candidate(run, d / "harness.py", d.name, it, notes)
        s = meta["scores"]
        say(f"[iter {it}]   {meta['id']}: {meta['status']}"
            + (f"  acc={s['accuracy']:.3f}  ctx={s['avg_context_tokens']:.0f} tok" if s else ""))
        added.append(meta)
    if not added:
        say(f"[iter {it}] proposer produced no harness.py; see {run.logs / f'iter_{it:03d}.txt'}")
    run.set_state(iteration=it)
    return added


def init_run(path, data: str, seeds: list[Path], overrides: dict, say=print) -> Run:
    run = Run(path)
    domain = overrides.get("domain", DEFAULT_CONFIG["domain"])
    domains.load(domain)
    if (run.dir / "config.json").exists():
        raise SystemExit(f"{run.dir} is already a run")
    data_path = Path(data).resolve()
    if not data_path.is_file():
        raise SystemExit(f"data file not found: {data_path}")
    run.cands.mkdir(parents=True)
    _write_json(run.dir / "config.json", {**DEFAULT_CONFIG, **overrides, "data": str(data_path)})
    skill = (PKG / "SKILL.md").read_text(encoding="utf-8")
    section = (PKG / "domains" / f"{domain}.md").read_text(encoding="utf-8").strip()
    (run.dir / "SKILL.md").write_text(skill.replace("{{DOMAIN}}", section), encoding="utf-8")
    run.set_state(iteration=0)
    for s in seeds:
        say(f"[seed] evaluating {s.stem}...")
        meta = add_candidate(run, s, s.stem, 0, f"Seed harness: {s.stem}")
        sc = meta["scores"]
        say(f"[seed]   {meta['id']}: {meta['status']}"
            + (f"  acc={sc['accuracy']:.3f}  ctx={sc['avg_context_tokens']:.0f} tok" if sc else ""))
    return run


def heldout_eval(run: Run, say=print) -> list[dict]:
    """Score the Pareto frontier on the test split. Results live outside the run dir so the
    proposer never sees them."""
    cfg, rows = run.config, []
    for c in run.frontier():
        out = run.heldout / c["id"]
        if not (out / "scores.json").exists():
            say(f"[test] evaluating {c['id']}...")
            out.mkdir(parents=True, exist_ok=True)
            ok, msg = _worker(c["dir"] / "harness.py", out, cfg, "test", cfg["eval_timeout_s"])
            if not ok:
                (out / "error.txt").write_text(msg, encoding="utf-8")
        t = _read_json(out / "scores.json") or {}
        rows.append({"id": c["id"], "search": c["scores"], "test": t})
    return rows
