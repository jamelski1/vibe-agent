"""Runs ONE harness on ONE split in its own process and writes scores + traces.

Invoked by the evaluator as `python -m metaharness.worker ...` so that a crashing,
hanging or misbehaving candidate cannot take the search loop down with it.
"""
from __future__ import annotations

import argparse
import importlib.util
import json
import sys
import traceback
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from . import domains
from .llm import AnthropicBackend, TracedLLM


def load_rows(path: str) -> list[dict]:
    with open(path, encoding="utf-8") as f:
        return [json.loads(line) for line in f if line.strip()]


def load_harness(path: str):
    spec = importlib.util.spec_from_file_location("candidate_harness", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod.Harness


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--harness", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--data", required=True)
    ap.add_argument("--split", required=True)
    ap.add_argument("--domain", default="textclf")
    ap.add_argument("--backend", default="mock")
    ap.add_argument("--model", default="")
    ap.add_argument("--effort", default="")
    ap.add_argument("--workers", type=int, default=1)
    ap.add_argument("--limit-support", type=int, default=0)
    ap.add_argument("--limit-eval", type=int, default=0)
    a = ap.parse_args(argv)

    dom = domains.load(a.domain)
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    rows = load_rows(a.data)
    support = [r for r in rows if r["split"] == dom.SUPPORT_SPLIT]
    evalrows = [r for r in rows if r["split"] == a.split]
    if a.limit_support:
        support = support[: a.limit_support]
    if a.limit_eval:
        evalrows = evalrows[: a.limit_eval]
    if not support or not evalrows:
        raise SystemExit(f"data has {len(support)} '{dom.SUPPORT_SPLIT}' rows and {len(evalrows)} '{a.split}' rows; "
                         f"both must be non-empty for domain {a.domain}")

    backend = (dom.mock_backend(support, evalrows) if a.backend == "mock"
               else AnthropicBackend(a.model, a.effort or None))
    llm = TracedLLM(backend, out / "traces")

    with llm.task("_update") as upd:
        harness = dom.build(load_harness(a.harness), llm, support)

    def one(r: dict) -> dict:
        with llm.task(r["id"]) as t:
            err = None
            try:
                pred = dom.answer(harness, r)
                if not isinstance(pred, str):
                    raise TypeError(f"harness returned {type(pred).__name__}, expected str")
            except Exception:
                pred, err = "", traceback.format_exc(limit=6)
            res = {"id": r["id"], **dom.grade(pred, r, support), "llm_calls": t["calls"],
                   "input_tokens": t["input_tokens"], "output_tokens": t["output_tokens"]}
            if err:
                res["error"] = err
            llm.log({"event": "result", **res})
            return res

    with ThreadPoolExecutor(max_workers=max(1, a.workers)) as ex:
        results = list(ex.map(one, evalrows))

    with open(out / "results.jsonl", "w", encoding="utf-8") as f:
        for res in results:
            f.write(json.dumps(res, ensure_ascii=False) + "\n")

    n = len(results)
    scores = {
        "domain": a.domain,
        "split": a.split,
        "n": n,
        "accuracy": round(sum(r["correct"] for r in results) / n, 4),
        "avg_context_tokens": round(sum(r["input_tokens"] for r in results) / n, 1),
        "avg_llm_calls": round(sum(r["llm_calls"] for r in results) / n, 2),
        "errors": sum("error" in r for r in results),
        "update_phase": {k: upd[k] for k in ("calls", "input_tokens", "output_tokens")},
        "total_input_tokens": upd["input_tokens"] + sum(r["input_tokens"] for r in results),
        "total_output_tokens": upd["output_tokens"] + sum(r["output_tokens"] for r in results),
        **dom.summarize(results),
        "backend": a.backend,
        "model": a.model,
    }
    (out / "scores.json").write_text(json.dumps(scores, indent=2), encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
