"""Seed: naive retrieval. Shows the 4 corpus problems sharing the most words with the query."""
import re

K = 4


def words(s):
    return set(re.findall(r"[a-z0-9]+", s.lower()))


class Harness:
    def __init__(self, llm, corpus):
        self.llm = llm
        self.index = [(words(c["problem"]), c) for c in corpus]

    def solve(self, problem):
        q = words(problem)
        top = sorted(self.index, key=lambda e: -len(q & e[0]))[:K]
        shown = "\n\n".join(
            f"Problem: {c['problem']}\nSolution: {c['solution']}\nAnswer: {c['answer']}" for _, c in top
        )
        out = self.llm.complete(
            f"Here are some solved problems that may help.\n\n{shown}\n\n"
            f"Now solve this problem. End with a line of the form 'ANSWER: <final answer>'.\n\nProblem: {problem}"
        )
        m = re.findall(r"ANSWER:\s*(.+)", out)
        return (m[-1] if m else out).strip()
