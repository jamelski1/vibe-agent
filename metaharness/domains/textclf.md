## The task being optimized

Online text classification. A harness is shown a stream of labeled training examples through
`update(text, label)`, then must `predict(text)` for unseen examples.

Each `results.jsonl` line has: `id`, `text`, `gold`, `pred`, `correct`, `valid_label`, token counts.
`scores.json` adds per-label accuracy and the most common confusions.

## Harness interface

```python
class Harness:
    def __init__(self, llm, labels: list[str]): ...
    def update(self, text: str, label: str) -> None: ...   # called once per training example, in order
    def predict(self, text: str) -> str: ...               # must return one of `labels`
```

- `predict` is called from several threads after all updates have finished: treat state as
  read-only there.
- Everything the harness knows about the task must arrive through `update`.
