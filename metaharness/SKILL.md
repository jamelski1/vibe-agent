# Meta-Harness proposer skill

You are improving a **harness**: the code that decides what a fixed language model sees when it
works on a task. The model's weights do not change; only the harness does. Your job each iteration
is to study everything tried so far and write new harnesses that should score better.

Candidates are compared on two objectives: **accuracy** (higher is better) and
**avg_context_tokens**, the input tokens spent per evaluated example (lower is better). The run
keeps a Pareto frontier over both.

{{DOMAIN}}

Common to every harness:

- `llm.complete(prompt: str, system: str | None = None, max_tokens: int = 2048) -> str` is the only
  way to call the model. It may be called any number of times (including zero); every call is
  traced and its input tokens are counted.
- `llm.log(dict)` appends your own JSON record to the current example's trace, if you want your
  harness's internal decisions (retrieved items, routes taken) visible to future iterations.
- Python standard library only. No network, no file or subprocess access, no reading the dataset
  from disk.
- Each candidate is smoke-tested before evaluation; one that fails to import or raises is recorded
  as `invalid` and wastes a slot.

## What is on disk (your working directory)

- `index.tsv` — one row per candidate: status, accuracy, context tokens, frontier membership.
- `frontier.json` — the current Pareto frontier.
- `candidates/<id>/harness.py` — the candidate's full source.
- `candidates/<id>/notes.md` — the hypothesis its author wrote down.
- `candidates/<id>/scores.json` — aggregate scores and breakdowns.
- `candidates/<id>/results.jsonl` — one line per evaluated example.
- `candidates/<id>/traces/<example_id>.jsonl` — every model call made for that example (full
  prompt, raw output, token counts), ending with a `"event": "result"` line.
  `traces/_update.jsonl` holds calls made while the harness was being set up.
- `candidates/<id>/error.txt` — present when a candidate was `invalid` or `failed`; says why.
- `proposer_logs/` — your predecessors' final messages.

Everything is JSON lines, so Grep works well: e.g. search `"correct": false` in a candidate's
`results.jsonl`, then open the matching trace files to see exactly what the model was shown.

## How to work

Diagnose before you write. Scores tell you which candidates are better; the traces tell you why.
Read the source of strong and weak candidates, open traces of failures, and form a concrete causal
hypothesis about what the model lacked or was misled by. How you investigate is up to you. Any
prior candidate may be your starting point — not only the best one — and changes that failed before
are worth understanding so you do not repeat them.

## What to produce

The prompt tells you the iteration's staging directory and how many candidates to write. For each:

- `<staging>/<short_name>/harness.py` — a complete, self-contained, single-file harness.
- `<staging>/<short_name>/notes.md` — first line: a one-sentence hypothesis. Then: which
  candidates and traces informed it, and what you changed.

When several candidates are requested, make them meaningfully different bets.

## Rules

- Write only inside this iteration's staging directory. Never modify `candidates/`, `index.tsv`,
  `frontier.json`, `config.json` or this file.
- Do not hard-code evaluation examples or their answers into a harness. Search-set examples are
  visible in traces so you can diagnose failures; a harness must generalize to held-out examples
  you cannot see.
- Finish by stating, in a few lines, what you wrote and why.
