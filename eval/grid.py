"""Run a grid of evaluation cells unattended. Standard library only.

    python eval/grid.py --repeats 3 --claude-budget 30 \
        --cell synth-medium:api-tariff-threading --cell synth-medium:feature-roster-table \
        --cell synth-medium:bugfix-surcharge-floor --cell synth-large:feature-name-limit-everywhere \
        --tier frontier --tier small --tier local --condition none --condition full

A cell is one task under one tier and one condition. Runs are interleaved by repetition: every cell's
first run, then every cell's second, and so on, so that if the night ends early every cell still has
balanced partial data. Each run appends its row to results.csv as it completes (run_eval does that),
and after every completed round the results file is committed and pushed.

Guardrails:
  --claude-budget      running dollar cost of Claude-tier runs, from each run's own cost report; once the
                       next Claude run would take the total past the budget, no further Claude runs are
                       launched (runs in flight finish, other agents' runs continue)
  --slow-local-minutes a local-agent run on a repository that takes longer than this caps that cell at
                       one run per cell for the rest of the grid

The grid keeps its state in results/runs/grid-<stamp>.json and can be resumed with --resume <stamp>:
runs already recorded are skipped. The log goes to results/runs/grid-<stamp>.log.
"""
from __future__ import annotations

import argparse
import datetime
import json
import subprocess
import sys
import time
from pathlib import Path

EVAL = Path(__file__).resolve().parent
sys.path.insert(0, str(EVAL))
import run_eval  # noqa: E402


def stamp_now() -> str:
    return datetime.datetime.now(datetime.timezone.utc).strftime("%Y%m%dT%H%M%SZ")


class Grid:
    def __init__(self, args, stamp: str):
        self.args = args
        self.stamp = stamp
        self.runs_dir = EVAL / "results" / "runs"
        self.runs_dir.mkdir(parents=True, exist_ok=True)
        self.state_path = self.runs_dir / f"grid-{stamp}.json"
        self.log_path = self.runs_dir / f"grid-{stamp}.log"
        self.models = run_eval.load_models()["tiers"]
        self.cells = [(repo, task, tier, cond) for repo, task in (c.split(":", 1) for c in args.cell)
                      for tier in args.tier for cond in args.condition]
        if self.state_path.exists():
            self.state = json.loads(self.state_path.read_text(encoding="utf-8"))
        else:
            self.state = {"stamp": stamp, "started": stamp_now(), "done": [], "claude_spend": 0.0, "capped": [],
                          "claude_stopped": False, "errors": [], "rounds_committed": 0}
        self.save()

    def log(self, msg: str) -> None:
        line = f"{datetime.datetime.now().strftime('%H:%M:%S')} {msg}"
        print(line, flush=True)
        with open(self.log_path, "a", encoding="utf-8") as f:
            f.write(line + "\n")

    def save(self) -> None:
        self.state_path.write_text(json.dumps(self.state, indent=1), encoding="utf-8")

    def key(self, cell, rep) -> str:
        return ":".join(cell) + f"#{rep}"

    def is_claude(self, tier: str) -> bool:
        return self.models[tier].get("agent", "claude-code") == "claude-code"

    def run_one(self, cell, rep) -> None:
        repo, task, tier, cond = cell
        key = self.key(cell, rep)
        if key in self.state["done"]:
            return
        cell_id = ":".join(cell)
        if cell_id in self.state["capped"] and rep > 1:
            self.log(f"skip {key}: cell capped at one run (slow local run)")
            return
        claude = self.is_claude(tier)
        if claude:
            if self.state["claude_stopped"]:
                self.log(f"skip {key}: Claude budget reached")
                return
            # the cost the next run is likely to have: the most expensive run of this cell so far, or of this tier
            est = max([e["cost"] for e in self.state.get("costs", []) if e["cell"] == cell_id] or
                      [e["cost"] for e in self.state.get("costs", []) if e["tier"] == tier] or [1.0])
            if self.state["claude_spend"] + est > self.args.claude_budget:
                self.state["claude_stopped"] = True
                self.save()
                self.log(f"stop launching Claude runs: spend ${self.state['claude_spend']:.2f} + next ~${est:.2f} "
                         f"would pass ${self.args.claude_budget:.2f}; skipping {key}")
                return
        self.log(f"start {key}")
        t0 = time.perf_counter()
        try:
            row = run_eval.run_once(repo, task, cond, run=rep, tier=tier)
        except Exception as e:  # one failed run must not end the night
            self.state["errors"].append({"run": key, "error": repr(e)[:500], "at": stamp_now()})
            self.save()
            self.log(f"ERROR {key}: {e!r}")
            return
        wall = time.perf_counter() - t0
        detail = json.loads((Path(row["_run_dir"]) / "summary.json").read_text(encoding="utf-8"))
        cost = float(detail.get("cost_usd") or 0.0)
        self.state["done"].append(key)
        self.state.setdefault("costs", []).append({"cell": cell_id, "tier": tier, "cost": cost, "wall": round(wall, 1)})
        if claude:
            self.state["claude_spend"] = round(self.state["claude_spend"] + cost, 4)
        if not claude and wall > self.args.slow_local_minutes * 60 and cell_id not in self.state["capped"]:
            self.state["capped"].append(cell_id)
            self.log(f"cap {cell_id}: local run took {wall / 60:.1f} min")
        self.save()
        self.log(f"done {key}: tests {row['tests_passed']}/{row['tests_total']} input {row['input_tokens']} "
                 f"wall {wall:.0f}s cost ${cost:.3f} claude_spend ${self.state['claude_spend']:.2f}")

    def commit_round(self, rep: int) -> None:
        root = EVAL.parent
        msg = (f"Stress grid {self.stamp}: results after repetition {rep}\n\n"
               f"{len(self.state['done'])} runs recorded, Claude spend ${self.state['claude_spend']:.2f}.\n\n"
               "Co-Authored-By: Claude Fable 5.1 <noreply@anthropic.com>")
        try:
            subprocess.run(["git", "add", "eval/results/results.csv"], cwd=root, check=True, capture_output=True)
            diff = subprocess.run(["git", "diff", "--cached", "--quiet"], cwd=root)
            if diff.returncode == 0:
                self.log(f"round {rep}: nothing new to commit")
                return
            subprocess.run(["git", "commit", "-q", "-m", msg], cwd=root, check=True, capture_output=True)
            for attempt in range(4):
                subprocess.run(["git", "fetch", "-q", "origin"], cwd=root, capture_output=True)
                subprocess.run(["git", "rebase", "-q", "origin/metadata-layer"], cwd=root, capture_output=True)
                p = subprocess.run(["git", "push", "-q", "origin", "metadata-layer"], cwd=root, capture_output=True)
                if p.returncode == 0:
                    self.state["rounds_committed"] = rep
                    self.save()
                    self.log(f"round {rep}: committed and pushed")
                    return
                time.sleep(10 * (attempt + 1))
            self.log(f"round {rep}: committed, push failed after retries")
        except subprocess.CalledProcessError as e:
            self.log(f"round {rep}: git failed: {e.stderr.decode('utf-8', 'replace')[-300:]}")

    def run(self) -> None:
        self.log(f"grid {self.stamp}: {len(self.cells)} cells x {self.args.repeats} repetitions = "
                 f"{len(self.cells) * self.args.repeats} runs; Claude budget ${self.args.claude_budget:.2f}")
        for rep in range(1, self.args.repeats + 1):
            self.log(f"--- repetition {rep}")
            for cell in self.cells:
                self.run_one(cell, rep)
            self.commit_round(rep)
        self.state["finished"] = stamp_now()
        self.save()
        self.log(f"grid finished: {len(self.state['done'])} runs, Claude spend ${self.state['claude_spend']:.2f}, "
                 f"{len(self.state['errors'])} errors, capped cells {self.state['capped']}")
        (self.runs_dir / f"grid-{self.stamp}.done").write_text("done\n", encoding="utf-8")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--cell", action="append", required=True, help="repo:task, repeatable")
    ap.add_argument("--tier", action="append", required=True)
    ap.add_argument("--condition", action="append", default=None)
    ap.add_argument("--repeats", type=int, default=3)
    ap.add_argument("--claude-budget", type=float, default=30.0)
    ap.add_argument("--slow-local-minutes", type=float, default=30.0)
    ap.add_argument("--resume", default="", help="stamp of a grid to continue")
    a = ap.parse_args(argv)
    a.condition = a.condition or ["none", "full"]
    Grid(a, a.resume or stamp_now()).run()
    return 0


if __name__ == "__main__":
    sys.exit(main())
