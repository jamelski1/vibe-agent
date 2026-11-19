"""Seed: no retrieval. The model answers from the problem alone."""
import re


class Harness:
    def __init__(self, llm, corpus):
        self.llm = llm

    def solve(self, problem):
        out = self.llm.complete(
            f"Solve the problem. End with a line of the form 'ANSWER: <final answer>'.\n\nProblem: {problem}"
        )
        m = re.findall(r"ANSWER:\s*(.+)", out)
        return (m[-1] if m else out).strip()
