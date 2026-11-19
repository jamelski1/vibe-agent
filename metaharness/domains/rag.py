"""Retrieval-augmented problem solving: the harness owns a corpus of solved problems and
decides what (if anything) to retrieve and show the model for each new problem.

Rows: {"id", "problem", "answer", "split": corpus | search | test,
       "solution" (corpus rows), "topic" (optional; "a+b" when a problem needs several)}
"""
from __future__ import annotations

from collections import defaultdict

METHODS = {"__init__", "solve"}
SUPPORT_SPLIT = "corpus"


def _norm(s: str) -> str:
    s = str(s).strip().lower().replace(",", "").replace(" ", "").rstrip(".")
    try:
        f = float(s)
        return str(int(f)) if f == int(f) else str(f)
    except (ValueError, OverflowError):
        return s


class _Mock:
    """Deterministic offline test double, NOT a language model.

    An oracle gated on retrieval quality: it returns the gold answer only when the
    prompt contains at least two corpus problems for every topic the question needs,
    and on-topic corpus problems are not outnumbered by off-topic ones. Needs `topic`.
    """

    def __init__(self, support, evalrows):
        self.support, self.evalrows = support, evalrows

    def complete(self, prompt, system, max_tokens):
        full = (system or "") + "\n" + prompt
        hits = [(full.rfind(r["problem"]), r) for r in self.evalrows]
        pos, q = max(hits, key=lambda h: h[0], default=(-1, None))
        out = "unknown"
        if q is not None and pos >= 0:
            need = set(str(q.get("topic", "")).split("+"))
            got = [r.get("topic") for r in self.support if r["problem"] in full]
            on = sum(t in need for t in got)
            if all(got.count(t) >= 2 for t in need) and on >= len(got) - on:
                out = str(q["answer"])
        return out, len(full) // 4, 4


def mock_backend(support, evalrows):
    return _Mock(support, evalrows)


def build(Harness, llm, support):
    corpus = [{"problem": r["problem"], "solution": r.get("solution", ""), "answer": str(r["answer"])}
              for r in support]
    return Harness(llm, corpus)


def answer(harness, row):
    return harness.solve(row["problem"])


def grade(pred, row, support):
    out = {"problem": row["problem"], "gold": str(row["answer"]), "pred": pred,
           "correct": _norm(pred) == _norm(row["answer"])}
    if "topic" in row:
        out["topic"] = row["topic"]
    return out


def summarize(results):
    per = defaultdict(lambda: [0, 0])
    for r in results:
        if "topic" in r:
            per[r["topic"]][1] += 1
            per[r["topic"]][0] += r["correct"]
    return {"per_topic_accuracy": {k: round(c / t, 3) for k, (c, t) in sorted(per.items())}} if per else {}
