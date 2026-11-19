"""Test fixture: retrieves two corpus problems per function-like name found in the query."""
import re


def names(s):
    return re.findall(r"([a-z]+)\(", s)


class Harness:
    def __init__(self, llm, corpus):
        self.llm, self.by = llm, {}
        for c in corpus:
            for n in set(names(c["problem"])):
                self.by.setdefault(n, []).append(c)

    def solve(self, problem):
        shown = [c for n in dict.fromkeys(names(problem)) for c in self.by.get(n, [])[:2]]
        ctx = "\n\n".join(f"Problem: {c['problem']}\nSolution: {c['solution']}" for c in shown)
        out = self.llm.complete(f"{ctx}\n\nEnd with 'ANSWER: <n>'.\n\nProblem: {problem}")
        m = re.findall(r"ANSWER:\s*(.+)", out)
        return (m[-1] if m else out).strip()
