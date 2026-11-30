# Vibe Agent evaluation suite

Does giving a coding agent an architecture map make it better at real tasks, and what does it cost?
This folder holds the harness, the tasks and the results for answering that. **This is the setup
phase**: the harness works end to end and has been smoke-tested on one task. The experiment itself
has not been run, and nothing here is a finding yet.

(The older `evals/` folder is a different thing: a scripted stand-in for an agent, used to test the
map tooling offline. This suite runs a real agent.)

## Design

A factorial experiment. Each cell is run several times, because one agent run is noisy.

| Factor | Levels |
|---|---|
| Condition | `none`, `map-only`, `full` |
| Repository size | small, medium, large, in two tiers: real (`tinyshop`, `photo-albums-app`, `flask`) and synthetic (`synth-small`, `synth-medium`, `synth-large`) |
| Model tier | whatever tiers are being compared, passed with `--model` |
| Task | the task battery for that repository |
| Runs per cell | 5 or more for the real experiment |

The synthetic tier exists so that the controlled claim about size can rest on repositories that
differ *only* in size: the same invented package generated at three sizes with the same style, the
same shared core and the same planted mess, each with a manifest that is exact ground truth. The real
tier keeps the experiment honest about repositories nobody designed for it. See
[Synthetic repositories](#synthetic-repositories) below and `SYNTH.md`.

### Conditions

All three start from the same pinned commit with every trace of the metadata layer stripped, and the
same seeded defect where the task has one. The only difference is the metadata delivered as files:

| Condition | What the agent finds in the repository |
|---|---|
| `none` | The plain code. No `.vibe/`, no `MAP.md`, no `README-AI.md`, no pointers. |
| `map-only` | `.vibe/MAP.md` only, with a one-line pointer to it. |
| `full` | The complete layer exactly as `vibe init` writes it: `.vibe/` (index, one file per module, function index, duplicates), `README-AI.md`, and the pointers. |

**Delivery assumption.** Every condition gets the same short `CLAUDE.md` (a line about the project
and how to run its tests). In the two treatment conditions that file also carries the pointer that
`vibe init` adds. Claude Code loads `CLAUDE.md` on its own but not `README.md`, so without this the
agent would often never learn the map exists and the treatment would not be delivered. The claim
being tested is therefore "a repository set up for an agent, with the map", against the same
repository without it.

### Fresh context

One run is one headless `claude -p` call in a new temporary sandbox outside this repository, with
no saved session and no MCP servers. Nothing carries over between runs.

### Metrics, and why each

| Column | Meaning | Why |
|---|---|---|
| `tests_passed`, `tests_total` | Held-out tests passed, or key facts stated for orientation questions | The outcome: did the agent do the task |
| `input_tokens` | Everything the model read over the whole run: fresh input plus cache writes plus cache reads | The cost of orientation. Includes the agent's own system prompt, so compare conditions, do not read it as an absolute |
| `output_tokens` | Everything the model wrote | Effort spent |
| `files_opened_before_first_edit` | Distinct files displayed before the first edit, through the Read tool or shell readers such as `cat`. For orientation tasks, all files displayed | How much exploring was needed. Searches (`grep`, `glob`) are not counted here; they are in the per-run detail |
| `hallucinated_refs` | Files or functions the agent referred to that do not exist | Whether a shared picture reduces invented structure |
| `map_build_seconds`, `map_build_tokens` | Time to generate the layer, and its size at `len(text) // 4` | The treatment's own cost, charged to that condition. Building the map uses no model, so the token figure is the size of what is delivered, not a model bill |
| `wall_seconds` | Duration of the agent call | Latency |
| `dry_run` | `true` when the agent was not called | So such rows can never be mistaken for results |

Per-run detail (transcript, the diff the agent made, held-out test output, files opened and edited,
refused commands, cost in dollars) is written to `results/runs/`, which is not committed.

### Task kinds

| Kind | Scored by | Setup |
|---|---|---|
| Orientation | Key facts in the answer, including facts that must not be there | None |
| Bug fix | Held-out tests | A seeded defect, applied only inside the sandbox |
| Feature | Held-out tests | None |

Held-out tests live in `tasks/<repo>/hidden/` and are never copied into the sandbox; they are run
from outside it after the agent finishes. The repository keeps its own tests. Seeded defects are
chosen so the repository's own tests do not catch them.

## Running

Requirements: Python, git, and the `claude` command for real runs.

```bash
python eval/run_eval.py list                      # pinned repos, tasks, and whether an agent is available
python eval/run_eval.py selfcheck tinyshop        # are the tasks themselves sound?
python eval/run_eval.py prepare flask             # fetch and verify a pinned repository
```

One run:

```bash
python eval/run_eval.py run --repo tinyshop --task bugfix-last-unit --condition full --run 1
python eval/run_eval.py run --repo tinyshop --task bugfix-last-unit --condition full --run 1 --model claude-haiku-5-5
```

One cell (five runs of one task under one condition):

```bash
for i in 1 2 3 4 5; do
  python eval/run_eval.py run --repo tinyshop --task bugfix-last-unit --condition none --run $i
done
```

Each run appends one row to `results/results.csv`. Add `--dry-run` to do everything except call the
agent; the same happens automatically when no `claude` command is found.

**Cost.** In the smoke run each run cost roughly $0.30 to $0.40 on the default model. The tinyshop
battery is 6 tasks x 3 conditions x 5 runs = 90 runs, so expect on the order of $30 per model tier
at that rate. Larger repositories will cost more per run.

## Tasks for tinyshop

| Task | Kind | What it asks |
|---|---|---|
| `orient-tax-callers` | Orientation | Which files call `total_with_tax`, and which test file imports its module |
| `orient-tax-rate` | Orientation | The tax rate, the constant holding it, where it is defined, and what reads it |
| `bugfix-last-unit` | Bug fix | Checkout fails when buying exactly the remaining stock |
| `bugfix-threshold` | Bug fix | Threshold reports drop orders exactly at the threshold; the defect is seeded in three copies of the same logic across two modules |
| `feature-fixed-coupon` | Feature | A fixed-amount coupon code |
| `feature-gift-wrap` | Feature | Optional gift wrap on checkout, shown on the receipt |

## Synthetic repositories

`gen_synth.py` generates **Harborline**, the back office of a fictional small marina and port, as a
Python package with no dependencies: a shared core (money, ISO dates, record ids, validation, text
tables, an in-memory registry), one frozen data class per area of work (berths, moorings, vessels,
crew, fuel, tides, ...), and per area a rules module, a service class, reports and, at larger sizes,
exports, alerts, history and an audit. Call chains run five or six modules deep
(`cli.main` -> `render_<x>_sheet` -> `<x>_summary` -> `Service.charge_for` -> `quote_<x>` ->
`<x>_base_charge` -> `money.multiply` -> `money.round_money` -> `money._quantise`), and every area
after the first prices part of its charge from the area before it. Each repository ships with its own
passing unittest suite.

Everything comes from one seed and is byte-identical on regeneration, so the repositories are pinned
by a hash of their tree rather than a commit. The three sizes share the same first areas: `synth-small`
is the first two areas with three modules each, `synth-medium` nine areas with five, `synth-large`
twenty-four with seven. Counts, hashes and the planted mess are recorded in `SYNTH.md` and
`synth.json`.

| | `synth-small` | `synth-medium` | `synth-large` |
|---|---|---|---|
| Source modules (excluding `__init__.py`) | 16 | 62 | 200 |
| Functions + methods | 63 + 29 | 197 + 106 | 527 + 367 |
| Call edges | 120 | 570 | 1,739 |
| Code tokens (`len(text) // 4`, source only) | 7,174 | 26,980 | 87,365 |
| Generated tests | 77 | 333 | 963 |

**Planted mess**, recorded in each repository's manifest and checked against the code on every
generation: three duplicated core helpers copied into other modules under new names (two exact,
one lightly edited: exactly the three groups `vibe` reports, and no others, at every size), dead code
that nothing calls or imports (three core functions, one whole core module, and a legacy quote in
every fourth area), and one area whose functions and methods are camelCase in a snake_case package.

**Ground truth.** The manifest (`eval/cache/synth-<size>.manifest.json`, next to the repository and
never inside it) records every module, every function and method with its file, line and the project
functions it calls, every reference, and the planted items. It is built from the generator's own
specification and then verified against an independent static resolver that walks the generated
AST: module and function sets, call sets per function, reference sets per module, that the dead
code is unreferenced and everything else is referenced, that the copies really are copies, and that
the naming pocket really is the only camelCase. A manifest that disagrees with the code is an error,
so the orientation tasks derived from it and any hallucination scoring against it rest on facts.

```bash
python eval/gen_synth.py generate --size medium --out /tmp/synth-medium   # one repository and its manifest
python eval/gen_synth.py verify                                            # regenerate every size; fail on a hash change
python eval/gen_synth.py record                                            # re-pin after a deliberate generator change
python eval/gen_synth.py tasks                                             # re-derive the orientation tasks
python eval/run_eval.py prepare synth-medium                               # what a run does: generate, verify, commit
```

## Tasks for the synthetic repositories

Six orientation tasks per size are derived from the manifest by `gen_synth.py tasks` (a test checks
the committed files match a fresh derivation):

| Task | What it asks |
|---|---|
| `orient-quote-callers` | Which source files call one area's `quote_<x>` function |
| `orient-rate-constant` | The value of one area's rate constant, where it is defined, which function reads it |
| `orient-service-interface` | Every function and method defined in one area's `service.py` |
| `orient-duplicate-table` | Which function is the structural copy of `render_table`, and where |
| `orient-dead-code` | Which functions nothing calls or references, tests included |
| `orient-naming-pocket` | Which subpackage breaks the naming convention, and how |

Two hand-written code tasks for `synth-medium`, with held-out tests in `tasks/synth-medium/hidden/`:

| Task | Kind | What it asks |
|---|---|---|
| `bugfix-long-stay-boundary` | Bug fix | A stay of exactly the long-stay threshold gets no discount and no overdue alert; the defect is seeded in two modules of the berths area |
| `feature-fleet-quote` | Feature | A fleet quote over several berths with a 5% discount from three chargeable berths |

### Adding a task

A task is a JSON file in `tasks/<repo>/`; the runner reads it and needs no code change.

```json
{
  "id": "bugfix-example",
  "repo": "tinyshop",
  "kind": "bugfix",
  "prompt": "What the agent is told.",
  "setup": {"patches": [{"file": "pkg/mod.py", "old": "exact text", "new": "replacement"}]},
  "scoring": {"type": "hidden_tests", "tests": "hidden/test_bugfix_example.py"},
  "reference": [{"file": "pkg/mod.py", "old": "replacement", "new": "exact text"}]
}
```

- `setup.patches` seeds the defect. A patch whose text is not found stops the run.
- `reference` is a known-good solution. It is used only by `selfcheck`, never shown to the agent.
- Orientation tasks use `"scoring": {"type": "key_facts", "facts": [...]}` with a
  `reference_answer`; each fact has `any_of` (patterns, any of which must appear) or `must_not`.

Run `python eval/run_eval.py selfcheck <repo>` after adding one. It checks that the held-out tests
fail before any fix, pass with the reference solution, that the reference solution keeps the
repository's own tests passing, and that a seeded defect is not caught by those tests.

## Smoke run

One bug-fix task, `bugfix-last-unit`, on tinyshop, one run each under `none` and `full`, with the
CLI's default model, which reported itself as `claude-fable-5-2`. Rows as recorded in
`results/results.csv`:

| Condition | Tests | Input tokens | Output tokens | Files opened before first edit | Hallucinated refs | Map build | Wall |
|---|---|---|---|---|---|---|---|
| `none` | 5 / 5 | 111,484 | 964 | 4 | 0 | none | 14.8 s |
| `full` | 5 / 5 | 184,865 | 1,662 | 7 | 0 | 0.152 s, 5,994 tokens | 22.0 s |

This shows the pipeline works. It is one run per condition on an eleven-module repository and
supports no conclusion about the map. For what it is worth, both runs fixed the bug, and the run
with the map read more and took longer.

Two earlier attempts are kept in `results/discarded/` because they exposed harness faults that
would have biased the comparison, both now fixed:

1. The sandbox refused `vibe update`, which `README-AI.md` tells the agent to run, so the `full`
   condition was charged for four refused commands. The vibe commands are now allowed and work in
   the sandbox, in every condition.
2. "Files opened" counted only the Read tool, but the agent in the `none` condition read files with
   `cat`, so its count was zero. Shell readers are now counted.

## Known limits of the harness

- **Hallucination counting is a narrow heuristic.** It counts files the agent tried to read that do
  not exist, file paths in its final answer that match nothing, and backticked calls to names that
  are not defined. It is built to under-count. The list for each run is in its `summary.json`.
- **Edits made through the shell are not treated as the "first edit".** Only the editing tools are.
- **One refused command per run still occurs sometimes**, when the agent writes a compound shell
  command the permission rules do not recognise. It affects both conditions.
- **The user's own Claude Code settings apply to every run.** Global instructions or hooks on this
  machine are not isolated away. They apply equally to all conditions, so they add no bias between
  conditions, but results from another machine may differ.
- **The agent can read its sandbox only.** The held-out tests, reference solutions and this
  repository are outside it.
- **Orientation scoring is pattern matching** on the answer text against recorded facts.

## Phase 2 slots

- **Medium and large tasks.** `photo-albums-app` and `flask` are pinned and fetchable but have no
  tasks. Each needs its own battery and held-out tests; see `REPOS.md`.
- **The full experiment.** 5 or more runs per cell across conditions, repositories and model tiers,
  and the analysis of `results.csv`. No analysis script exists yet.
- **Local model tier.** A slot for a model running on the laptop when it arrives. `run_agent` in
  `run_eval.py` is the one place that calls an agent; a second backend goes there.
- **MCP-delivered treatment.** Delivering the map through the site's MCP server instead of as files
  in the repository is a different claim with a different cost profile, and should be a separate
  condition, reported separately.
