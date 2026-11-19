"""mh — command line for the Meta-Harness search loop."""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

from . import domains, engine
from .engine import Run


def _table(run: Run) -> str:
    front = {c["id"] for c in run.frontier()}
    out = [f"{'candidate':<46}{'iter':>4}  {'status':<8}{'acc':>7}{'ctx tok':>9}  frontier"]
    for c in run.candidates():
        s = c["scores"]
        acc = f"{s['accuracy']:.3f}" if s else "-"
        ctx = f"{s['avg_context_tokens']:.0f}" if s else "-"
        out.append(f"{c['id']:<46}{c['iteration']:>4}  {c['status']:<8}{acc:>7}{ctx:>9}  {'*' if c['id'] in front else ''}")
    return "\n".join(out)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="mh", description=__doc__)
    sub = ap.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("init", help="create a run and evaluate the seed harnesses")
    p.add_argument("run")
    p.add_argument("--domain", choices=domains.NAMES, default="textclf")
    p.add_argument("--data", required=True, help="JSONL dataset; see README for each domain's fields")
    p.add_argument("--seeds", help="directory of seed harness .py files (default: the domain's built-in seeds)")
    p.add_argument("--backend", choices=["anthropic", "mock"])
    p.add_argument("--model")
    p.add_argument("--effort")
    p.add_argument("--workers", type=int)
    p.add_argument("--proposer-cmd", help="shell command used as proposer instead of Claude Code (prompt on stdin)")
    p.add_argument("--proposer-model")

    p = sub.add_parser("run", help="run search iterations (resumes where the run left off)")
    p.add_argument("run")
    p.add_argument("-n", "--iterations", type=int, default=5)
    p.add_argument("-k", "--candidates", type=int, default=2, help="harnesses proposed per iteration")
    p.add_argument("--max-evals", type=int, default=0, help="stop once this many candidates exist in total")

    p = sub.add_parser("eval", help="evaluate a hand-written harness and add it to the archive")
    p.add_argument("run")
    p.add_argument("harness")

    p = sub.add_parser("status", help="show all candidates and the Pareto frontier")
    p.add_argument("run")

    p = sub.add_parser("test", help="score the Pareto frontier on the held-out test split")
    p.add_argument("run")

    a = ap.parse_args(argv)
    run = Run(a.run)

    if a.cmd == "init":
        seed_dir = Path(a.seeds) if a.seeds else engine.PKG / "seeds" / a.domain
        seeds = sorted(p for p in seed_dir.glob("*.py") if not p.name.startswith("_"))
        if not seeds:
            raise SystemExit(f"no seed harnesses in {seed_dir}")
        over = {k: v for k, v in dict(domain=a.domain, backend=a.backend, model=a.model, effort=a.effort, workers=a.workers,
                                      proposer_cmd=a.proposer_cmd, proposer_model=a.proposer_model).items()
                if v is not None}
        run = engine.init_run(a.run, a.data, seeds, over)
        print(_table(run))
        return 0

    if not (run.dir / "config.json").exists():
        raise SystemExit(f"{run.dir} is not a run (use `mh init`)")

    if a.cmd == "run":
        for _ in range(a.iterations):
            if a.max_evals and len(run.candidates()) >= a.max_evals:
                print(f"reached --max-evals {a.max_evals}")
                break
            engine.step(run, a.candidates)
        print(_table(run))
    elif a.cmd == "eval":
        src = Path(a.harness)
        meta = engine.add_candidate(run, src, src.stem, run.state["iteration"], f"Manually added: {src.name}")
        print(_table(run))
        return 0 if meta["status"] == "ok" else 1
    elif a.cmd == "status":
        print(_table(run))
    elif a.cmd == "test":
        rows = engine.heldout_eval(run)
        print(f"{'frontier candidate':<46}{'search acc':>11}{'test acc':>10}{'test ctx tok':>14}")
        for r in rows:
            t = r["test"]
            print(f"{r['id']:<46}{r['search']['accuracy']:>11.3f}"
                  + (f"{t['accuracy']:>10.3f}{t['avg_context_tokens']:>14.0f}" if t else f"{'failed':>10}"))
        print(f"(held-out results stored in {run.heldout})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
