## The task being optimized

Retrieval-augmented problem solving. A harness is given a corpus of previously solved problems and
must answer new problems. It decides everything about retrieval: whether to retrieve, how to index
and query the corpus, how many items to show, how to format or truncate them, and how to turn the
model's output into a final answer.

Each `results.jsonl` line has: `id`, `problem`, `gold`, `pred`, `correct`, token counts, and
`topic` when the dataset provides one. `scores.json` then adds per-topic accuracy.

## Harness interface

```python
class Harness:
    def __init__(self, llm, corpus: list[dict]): ...   # each item: {"problem", "solution", "answer"}
    def solve(self, problem: str) -> str: ...          # return the final answer only
```

- The answer is graded by exact match after light normalization (case, spaces, commas, a trailing
  period; numbers compare numerically). Returning reasoning text along with the answer is wrong.
- Build any index in `__init__`. `solve` is called from several threads: treat state as read-only.
- Corpus items carry no topic labels; any routing must be derived from the text.
- Everything the harness knows about the task must come from `corpus`.
