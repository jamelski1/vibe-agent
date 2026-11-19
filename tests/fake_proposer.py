"""Scripted stand-in for the proposer agent, used only by the offline test.

Writes one retrieval harness (should validate and score) and one broken harness
(should be recorded as invalid), into $MH_STAGING.
"""
import os
import sys
from pathlib import Path

sys.stdin.read()
stage = Path(os.environ["MH_STAGING"])

RETRIEVAL = '''
import re

K = 6


def words(s):
    return {w for w in re.findall(r"[a-z0-9$]+", s.lower()) if len(w) > 3}


class Harness:
    def __init__(self, llm, labels):
        self.llm, self.labels, self.memory = llm, labels, []

    def update(self, text, label):
        self.memory.append((words(text), text, label))

    def predict(self, text):
        q = words(text)
        near = sorted(self.memory, key=lambda m: -len(q & m[0]))[:K]
        shots = "\\n\\n".join(f"Input: {t}\\nLabel: {l}" for _, t, l in reversed(near))
        out = self.llm.complete(f"Examples:\\n\\n{shots}\\n\\nAnswer with the label only.\\n\\nInput: {text}")
        for label in self.labels:
            if label in out:
                return label
        return out.strip()
'''

for name, code, note in [
    ("retrieval_knn", RETRIEVAL, "Retrieving the most similar training examples beats fixed shots."),
    ("broken", "class Harness:\n    def predict(self, text):\n        return 1\n", "Deliberately invalid."),
]:
    d = stage / name
    d.mkdir(parents=True, exist_ok=True)
    (d / "harness.py").write_text(code, encoding="utf-8")
    (d / "notes.md").write_text(note + "\n", encoding="utf-8")
print("wrote 2 candidates")
