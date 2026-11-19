"""Online text classification: update() on a labeled stream, then predict() unseen examples.

Rows: {"id", "text", "label", "split": train | search | test}
"""
from __future__ import annotations

import hashlib
import re
from collections import Counter, defaultdict

METHODS = {"__init__", "update", "predict"}
SUPPORT_SPLIT = "train"


def _labels(support):
    return sorted({r["label"] for r in support})


class _Mock:
    """Deterministic offline test double, NOT a language model.

    Answers with the label whose in-prompt demonstration shares the most words with
    the end of the prompt, or a hash-chosen label when nothing overlaps.
    """

    def __init__(self, labels):
        self.labels = labels

    @staticmethod
    def _words(s):
        return {w for w in re.findall(r"[a-z0-9$]+", s.lower()) if len(w) > 3}

    def complete(self, prompt, system, max_tokens):
        full = (system or "") + "\n" + prompt
        query = self._words(full[-400:])
        body = full[:-400]
        best, best_score = None, 0
        for label in self.labels:
            for m in re.finditer(re.escape(label), body):
                score = len(query & self._words(body[max(0, m.start() - 300) : m.start()]))
                if score > best_score:
                    best, best_score = label, score
        if best is None:
            h = int(hashlib.sha256(full[-400:].encode()).hexdigest(), 16)
            best = self.labels[h % len(self.labels)]
        return best, len(full) // 4, 4


def mock_backend(support, evalrows):
    return _Mock(_labels(support))


def build(Harness, llm, support):
    h = Harness(llm, _labels(support))
    for r in support:
        h.update(r["text"], r["label"])
    return h


def answer(harness, row):
    return harness.predict(row["text"])


def grade(pred, row, support):
    return {"text": row["text"], "gold": row["label"], "pred": pred,
            "correct": pred == row["label"], "valid_label": pred in set(_labels(support))}


def summarize(results):
    per, conf = defaultdict(lambda: [0, 0]), Counter()
    for r in results:
        per[r["gold"]][1] += 1
        per[r["gold"]][0] += r["correct"]
        if not r["correct"]:
            conf[f'{r["gold"]} -> {r["pred"] or "<error/empty>"}'] += 1
    return {
        "invalid_label_outputs": sum(not r["valid_label"] for r in results),
        "per_label_accuracy": {k: round(c / t, 3) for k, (c, t) in sorted(per.items())},
        "top_confusions": dict(conf.most_common(15)),
    }
