# metaharness

An operational implementation of **Meta-Harness** (Lee et al., [arXiv:2603.28052](https://arxiv.org/abs/2603.28052)):
an outer loop that searches over *harness code* — the program that decides what a fixed LLM sees —
using a coding agent as the proposer. The proposer is given filesystem access to the source, scores
and raw execution traces of every prior candidate, rather than a compressed summary.

```
            ┌──────────── run directory (the paper's filesystem D) ───────────┐
 proposer ──┤ candidates/<id>/harness.py, notes.md, scores.json,              │
 (Claude    │                 results.jsonl, traces/<example>.jsonl           │
  Code)     │ index.tsv, frontier.json, SKILL.md, staging/iter_NNN/           │
     │      └──────────────────────────────────────────────────────────────────┘
     └─ writes staging/iter_NNN/<name>/harness.py ─► validate ─► evaluate ─► archive
```

## Quick start

```bash
pip install -e ".[anthropic]"
python scripts/make_toy_data.py                      # writes data/toy_tickets.jsonl

mh init runs/tickets --data data/toy_tickets.jsonl   # evaluates the seed harnesses
mh run  runs/tickets -n 10 -k 2                      # 10 iterations, 2 candidates each
mh status runs/tickets                               # all candidates + Pareto frontier
mh test runs/tickets                                 # frontier on the held-out test split
```

Requirements: the `claude` CLI on PATH (the proposer) and Anthropic API credentials (the model
under the harness). To try the loop with no API access, add `--backend mock` to `mh init`; the mock
is a lexical-overlap test double, so its scores say nothing about a real model.

`mh run` resumes: it continues from the run's last iteration. `mh eval <run> my_harness.py` adds a
hand-written harness to the archive.

## Domains

Pick one with `mh init --domain <name>`. In both, a harness is a single Python file, and candidates
are compared on accuracy (maximize) and input tokens per evaluated example (minimize); the result
of a run is the Pareto frontier over both. Every dataset is JSONL with a `split` field: one support
split handed to the harness, `search` (what the proposer optimizes and can inspect) and `test`
(held out).

### `textclf` — online text classification (default)

```python
class Harness:
    def __init__(self, llm, labels): ...
    def update(self, text, label): ...   # sees the labeled training stream
    def predict(self, text) -> str: ...  # classifies unseen examples
```

Rows: `id`, `text`, `label`, `split` in `train | search | test`. Toy data: `scripts/make_toy_data.py`.

### `rag` — retrieval-augmented problem solving

```python
class Harness:
    def __init__(self, llm, corpus): ...   # corpus items: {"problem", "solution", "answer"}
    def solve(self, problem) -> str: ...   # final answer only; graded by normalized exact match
```

The harness owns retrieval end to end: indexing, querying, how much to show, and answer extraction.
Rows: `id`, `problem`, `answer`, `split` in `corpus | search | test`, plus `solution` on corpus rows
and an optional `topic` (used for per-topic score breakdowns and required by the mock backend).
Toy data: `scripts/make_toy_rag_data.py` writes `data/toy_ops.jsonl`, problems about invented
operations that cannot be answered without worked examples from the corpus.

```bash
mh init runs/ops --domain rag --data data/toy_ops.jsonl
```

### Adding a domain

Add `metaharness/domains/<name>.py` (the functions listed in `domains/__init__.py`), a
`<name>.md` describing the task and interface to the proposer, seed harnesses under
`seeds/<name>/`, and the name to `domains.NAMES`.

## What this adds beyond the paper's loop

- **Held-out discipline.** `mh test` writes to a sibling `<run>.heldout/` directory outside the
  proposer's working directory; the proposer only ever sees search-split traces.
- **Failure is data.** Candidates that fail validation or crash are archived with `error.txt`, so
  later iterations can learn from them.
- **Isolation.** Each candidate is smoke-tested, then evaluated in its own subprocess with a
  timeout. The proposer runs with only Read/Grep/Glob/Write/Edit — no shell.
- **Grep-friendly traces.** Every model call is logged per example with the full prompt, raw
  output and token counts; harnesses can add their own records with `llm.log({...})`.
- **Pluggable proposer.** `--proposer-cmd` swaps in any command that reads the prompt on stdin
  and writes into `$MH_STAGING`.

## Configuration

`mh init` flags are stored in `<run>/config.json` and can be edited between iterations.

| key | default | meaning |
|---|---|---|
| `backend` | `anthropic` | `anthropic` or `mock` |
| `model` | `claude-opus-5-5` | the frozen model under the harness |
| `effort` | `low` | `output_config.effort` for that model (empty to omit) |
| `workers` | `8` | concurrent `predict` calls |
| `proposer_model` | (Claude Code default) | model for the proposer |
| `proposer_cmd` | (Claude Code headless) | custom proposer command |

Steering the search is done by editing `<run>/SKILL.md`, the proposer's instructions.

## Caveats

- Candidate harnesses are LLM-written code executed with your user's privileges. The skill forbids
  file, network and subprocess use, but nothing enforces it; run in a container or VM if that matters.
- One evaluation costs roughly (train-stream calls + search-set size) model calls per candidate.
  Size the search set so ~50 full evaluations is affordable.
- The bundled toy dataset is synthetic and templated. It exercises the pipeline; it is not a benchmark.

## Tests

```bash
python -m pytest tests -q    # offline: mock model + scripted proposer
```
