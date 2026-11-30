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
| Condition | `none`, `map-only`, `full` (`none` and `full` only for the extreme tier) |
| Repository size | small, medium, large, in two tiers: real (`tinyshop`, `photo-albums-app`, `flask`) and synthetic (`synth-small`, `synth-medium`, `synth-large`); plus one extreme-scale repository (`django`), which answers a different question, see below |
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
| `visible_tests_passed`, `visible_tests_total` | The repository's own test suite, run in the sandbox after a code task: the whole suite where feasible, otherwise the labels the task names | Regression: did the change break what already worked. Empty for orientation tasks |
| `peak_context_tokens` | The largest single turn in the transcript: fresh input plus cache reads plus cache writes for that turn | How much the model had to hold at once, which `input_tokens` (a sum over turns) hides |

| `agent`, `agent_version` | The agent harness that made the run and its own version string (`claude --version`) | Provenance: `model` alone does not say which harness drove it |

Columns after `dry_run` were appended later. Rows recorded before a column existed carry empty values
for it, except `agent`, which is `claude-code` for every older row because no other agent existed
(`python eval/run_eval.py migrate` rewrites an older file's header and pads its rows this way; it never
changes existing values). The first four rows, the tinyshop and Django smoke pairs, predate version
capture: their `agent_version` is empty, and their `model` is the id the transcript reported, so it
is exact. Files under `results/discarded/` keep their original columns.

### Model provenance and tiers

Every real run names its model exactly. `run_eval.py run` takes `--model <exact id>` or
`--tier frontier|mid|small`, passes the id to the agent explicitly (the agent's own default is never
used), and refuses to start without one; dry runs are exempt and marked as before. The `model`
column records what the transcript reports having used, and a mismatch with the id asked for is
printed as a warning and kept in the run's `summary.json` (`model_requested`, `tier`).

`models.json` is the tier registry for the Claude adapter. Each tier names one exact id, verified on
this machine with a one-turn headless call (`claude -p "Reply with exactly the word ok" --model <id>
--output-format json --max-turns 1`), accepted only when the result is not an error and its
`modelUsage` names the same id. Verified on 2026-11-30 with Claude Code 2.1.332:

| Tier | Model id | Note |
|---|---|---|
| `frontier` | `claude-fable-5-2` | The model the first four rows recorded, so they belong to this tier exactly |
| `mid` | `claude-sonnet-5-5` | The CLI alias `sonnet` resolves to this id here; runs pin the id, not the alias |
| `small` | `claude-haiku-5-5` | The CLI alias `haiku` resolves to this id here |

`claude-opus-5-5` was verified the same way and is listed under `also_verified` for a fourth tier if
one is wanted. Re-verify when the CLI is upgraded: an alias can move, an exact id cannot.

### Agent adapters

The runner does not call Claude directly. `agents.py` defines a small adapter interface and
`agents.json` lists the adapters with their status; `run_eval.py run --agent <name>` picks one
(default `claude-code`, or the agent a tier belongs to). An adapter provides `available()`,
`version()`, `run(dest, prompt, model, extra_tools, timeout)` returning the raw transcript events and
wall time, and `parse(events, dest)` returning the measurements the runner records. Two adapters are
implemented: `claude-code` (headless Claude Code, stream-json transcript, no session persistence, no
MCP servers) and `opencode` (below). Asking for an adapter whose status is not `implemented` fails
before anything is built, with a message naming it; nothing falls back to another agent.

#### The opencode adapter

One harness for every non-Claude provider, so a comparison between a local model, OpenAI and Gemini
is between models, not tools. It runs `opencode run --format json` in the sandbox with the model
named as `provider/model` (for example `ollama/qwen3:14b`), and reads the JSON event stream.

- **Isolation and fresh context.** OpenCode keeps its config in `$XDG_CONFIG_HOME/opencode/` and its
  sessions in `$XDG_DATA_HOME/opencode/`. The adapter points both at a folder it creates next to the
  sandbox, writes its own config there (one provider, the one pinned model, and the same tool rules
  as the Claude adapter: read, edit, grep, glob and list allowed; shell limited to the test runner and
  the vibe commands; subagents, web access and the rest denied), and strips provider API keys from
  the environment. The user's own OpenCode config, plugins, MCP servers and sessions never take
  part; every run starts with an empty session store; and no key the machine happens to hold can be
  used by accident. The download cache (ripgrep for OpenCode's grep and glob, the public model
  catalogue) is shared, because an empty one made OpenCode re-download ripgrep on every run, which
  fails on this machine.
- **Token accounting.** Every `step_finish` event carries `tokens` (`input`, `output`, `reasoning`,
  `cache.read`, `cache.write`) and `cost`. The adapter records `input_tokens` as the sum over steps
  of input plus cache reads plus cache writes, `output_tokens` as output plus reasoning, and
  `peak_context_tokens` as the largest single step by the same sum: the same definitions as the
  Claude adapter. For the local provider Ollama reports prompt and completion tokens through its
  OpenAI-compatible endpoint, including cached prompt tokens, so these are real counts, not
  estimates; cost is 0 for a local model. The exact model id is read back from the session export
  (`opencode export`), which names the provider and model of every assistant message.
- **Files and tools.** Tool events (`tool_use`) name the tool and its input, so files opened
  (`read`, plus shell readers in `bash` commands), files edited (`write`, `edit`, `patch`),
  searches, denied calls and read targets for the hallucination count are all derived the same way
  as for Claude. No metric is left empty for opencode rows.
- **Two quirks of this machine, both handled.** Headless runs that logged at `INFO` stalled before
  creating their session, while runs with `--print-logs --log-level DEBUG` did not, so the adapter
  always runs at DEBUG and keeps the log beside the run as provenance. OpenCode also took the shell's
  inherited directory, not the sandbox, as its project until `--dir` and `PWD` were set explicitly.

#### The local tier

The local tier is `ollama/qwen3:14b` through the opencode adapter, served by the Ollama already
installed on this machine (0.40.16; OpenCode 1.17.18 was installed too, so nothing new was installed
for this). What was asked for, and what happened:

| Model | Outcome |
|---|---|
| `qwen2.5-coder:32b` (about 19 GB) | Not attempted. The GPU is an NVIDIA GeForce RTX 5070 with 12 GB, with 16 GB of system RAM, not the 32 GB card assumed; a 19 GB model cannot be held on it |
| `qwen2.5-coder:14b` (Q4_K_M, 8.99 GB) | Pulled and verified answering through Ollama's API and selectable from OpenCode as `ollama/qwen2.5-coder:14b`. But it cannot drive tools: Ollama returns its tool calls as plain text because the model omits the `<tool_call>` tags its template expects; a retemplated copy accepting bare JSON still failed under OpenCode's prompt because the model wraps the call in a ```` ```json ```` fence. Zero tools executed in every attempt |
| `qwen3:14b` (Q4_K_M, 8.6 GB) | Already on the machine. Same size and speed as the 14b coder on this GPU (100% GPU at a 16k context, about 57 tokens/s generation, about 250 tokens/s prompt processing when warm), returns native tool calls directly and through OpenCode, and executed read and glob tools in a headless probe. **This is the local tier**, recorded in `models.json` with the deviation and the reason |

**Other local candidates.** Four more models were tried the same way (pulled with Ollama where not
already present, then a headless probe through the adapter asking for a `read` and a `glob`; only an
executed tool counts, since a model can chat fine and still return its tool calls as text, as
`qwen2.5-coder:14b` does). Recorded under `candidates` in the `local` tier of `models.json`:

| Model | Weights | Tool probe | Outcome |
|---|---|---|---|
| `ollama/llama3.1:8b` | 8B, Q4_K_M, 4.9 GB, already present, 100% GPU | read and glob executed | **Verified.** Pair run; both runs failed the task (2/5): its edit calls used invented argument names and were rejected by OpenCode's schema, and with the map it reached for git and npm commands instead, which the harness denies |
| `ollama/deepseek-r1:14b` | 14B distill, Q4_K_M, 9.0 GB, pulled, 100% GPU | none executed in two probes: the model narrates tool use as prose | **Failed.** Not run |
| `ollama/gpt-oss:20b` | 20B, MXFP4, 13 GB, pulled; does not fit 12 GB: loaded 72% GPU / 28% CPU, 98 s cold load, about 47 tokens/s warm | glob executed; read errored on an absolute path the model invented | **Verified, at the edge.** Pair run; see the rows below |
| `ollama/deepseek-coder-v2:16b` | 16B lite, Q4_0, 8.9 GB, pulled | none: Ollama refuses tool requests for it (`does not support tools`; capabilities are completion and insert) | **Failed.** Not run |

Run a candidate with `--agent opencode --model ollama/<id>`; the `local` tier itself stays `qwen3:14b`.

The two verified candidates' pairs on tinyshop `bugfix-last-unit` (one run each, appended to
`results/results.csv`; local models have no cost):

| Model | Condition | Tests | Input tokens | Output tokens | Files opened before first edit | Visible suite | Peak context | Wall |
|---|---|---|---|---|---|---|---|---|
| `ollama/llama3.1:8b` | `none` | 2 / 5 | 14,905 | 455 | 0 | 12 / 12 | 4,901 | 50.5 s |
| `ollama/llama3.1:8b` | `full` | 2 / 5 | 10,734 | 295 | 0 | 12 / 12 | 5,776 | 16.3 s |
| `ollama/gpt-oss:20b` | `none` | 5 / 5 | 33,382 | 705 | 2 | 12 / 12 | 6,106 | 119.8 s |
| `ollama/gpt-oss:20b` | `full` | 5 / 5 | 41,368 | 825 | 3 | 12 / 12 | 6,816 | 40.3 s |

`gpt-oss:20b` read the inventory and orders modules, made one edit and ran the tests, in both
conditions (the `none` wall time includes its 98 s cold load; with the map it also opened `cart.py` but
did not open the map files). `llama3.1:8b` never produced a valid edit in either condition. So of the
five local models tried, three drive OpenCode's tools well enough to attempt a task (qwen3:14b,
gpt-oss:20b, and llama3.1:8b in form only), and the first two fix this bug; that is the local field
the experiment has to work with on this machine.

Repairing Ollama was also needed: its model store is reached through a symlink (`~/.ollama` to
`D:\AI\Ollama`) that the server could not read manifests through, so it listed no models at all. The
app's model-location setting now names the real directory, and the user environment variable
`OLLAMA_MODELS` was set to the same path. The server's context length is 16k (`OLLAMA_CONTEXT_LENGTH`),
which bounds how much an agent can hold per step on this machine.

#### The openai tier

`openai` is `openai/gpt-5.4-mini-2026-03-17` through the opencode adapter: the current mini-tier
chat model on the account (`gpt-5.4-mini` was the newest `-mini` id the key could access when the
account's 103 models were listed on 2026-11-30), pinned to its dated snapshot. It was verified with
the key already present in the user environment (length 164; the key itself is never displayed,
logged or written into this repository), by listing the account's models and then one headless
`opencode run` through the adapter that executed the read tool and whose session export names
provider `openai` and that exact id. The adapter passes only `OPENAI_API_KEY` through to OpenCode
for this provider and strips every other provider's key. One gap: OpenCode prices only the models in
its own catalogue, so it reports no cost for this id; opencode rows for the tier carry `null` cost in
`summary.json` (there is no cost column in `results.csv`), and tokens are the provider's own counts.

#### The gemini tier

`gemini` is `google/gemini-3.6-flash` through the opencode adapter. The intended current Flash model
is `gemini-3.8-flash`, the newest fixed-id Flash on the account (Google's own error for the retired
2.5 Flash points callers at it), but at verification time on 2026-11-30 it returned HTTP 503 "high
demand" on every attempt, directly and through OpenCode, and so did `gemini-3.7-flash`; `3.6-flash`
is the newest Flash model that answered and is therefore the verified pin, with a note in
`models.json` to re-verify 3.8 when capacity recovers. The key is a newly stored user-level
`GOOGLE_GENERATIVE_AI_API_KEY` (length 53; never displayed, logged or written into this repository),
verified by listing the 65 models it can access, direct `generateContent` calls per Flash id, and one
headless `opencode run` through the adapter that executed the read tool and whose session export
names provider `google` and that exact id. OpenCode prices this id from its catalogue, so rows for
the tier carry a cost in `summary.json`. The adapter passes through only the Google key variables
for this provider.

**No smoke rows yet.** The key is on Google's Free Tier: 20 requests per day and 5 per minute per
model. The verification used some of the day's 20, and the first attempt at the tinyshop pair hit
the per-minute limit, which OpenCode answered by retrying with backoff until the per-day limit was
gone too (`RESOURCE_EXHAUSTED`, quota id `GenerateRequestsPerDayPerProjectPerModel-FreeTier`). The
run was stopped before it could append a quota failure as if it were a result. An agent run is
several model calls, so on this tier a pair fits in a day only if nothing else uses the key and
nothing retries; running it needs either a fresh day's quota or a key with billing enabled, which is
the user's call. Until then the gemini tier is verified but has no rows.

To add another provider later, the same three steps apply: make the key available to the shell
that runs the harness (never to the repository); list the models it can access and verify one exact
id with a minimal run through the adapter, accepted only when a `step_finish` arrives, a tool
executes and `opencode export` reports the same id; then fill in `model`, remove `status` and record
the verification in `models.json`, and add the provider's key variable to `PROVIDER_KEYS` in
`agents.py` so it is passed through for that provider alone.

#### Adding an agent adapter

A new adapter is a class in `agents.py`, registered in `ADAPTERS`, with an entry in `agents.json`
whose `status` becomes `implemented`. It must give the runner the same three things the measurements
depend on:

1. **A fresh context per run.** Each `run()` must start the agent with no memory of earlier runs (no
   saved session, no shared scratch), in the sandbox directory, with the model named exactly and the
   same tool permissions in every condition. Whatever the agent needs on its path (the `vibe`
   launcher, the sandbox on `PYTHONPATH`) is set up the way `ClaudeCodeAgent.run` does.
2. **Token accounting.** `parse()` must report `input_tokens` as everything the model read over the
   run (fresh input plus cache reads plus cache writes, summed over turns), `output_tokens`,
   `peak_context_tokens` as the largest single turn by the same sum, `cost_usd` when the agent reports
   it, and `model` as the exact id the agent reports having used.
3. **Transcript access.** `parse()` must see every tool call, so it can count files displayed before
   the first edit (through the file tool *and* shell readers such as `cat`), the files edited, the
   searches, the permission denials, and the paths the read tool was pointed at (for the hallucination
   count). Write the raw transcript to the run folder so the measurements can be re-derived later.

A model tier registry for the new agent goes in its own file or a second top-level key, with the
same verification record as `models.json`. Until the adapter exists, runs asking for it fail by
name, which is the intended behaviour.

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
at that rate. Larger repositories will cost more per run; the Django smoke runs cost $0.53 to $0.63
each (see "Extreme tier").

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

## Extreme tier: Django

**Purpose.** The real and synthetic tiers measure a clean effect of the map at sizes where a model
could, in principle, read the whole repository. The extreme tier asks a different question: what
happens past any model's context window. Django 5.2 is 2,818 Python files and about 4.5 million code
tokens (1.4 million in the `django/` package alone), so no condition can read it all; the question
is whether a map helps an agent find and fix the right place in something it cannot hold, and what
the map costs at that scale. Results from this tier are reported on their own and are not part of
the size factor of the controlled experiment.

**Caveats, stated up front.**

- *The models have seen Django in training.* Django is one of the most widely copied Python codebases
  on the public internet, so an agent may know where `get_valid_filename` lives without reading
  anything. That is why no orientation tasks are set here, and why both tasks are scoped to one
  subsystem and verified by tests rather than by what the agent says. Scoping to a subsystem also
  keeps the task feasible without reading the whole tree; it does not remove the training-data
  advantage, it only blunts it, and any result must be read with that in mind.
- *The code tasks are small.* A bug fix in `django/utils/text.py` and a new validator in
  `django/core/validators.py`. They test locating and changing one place in a huge tree, not
  cross-cutting changes.
- *No `map-only` condition.* With 2,818 modules `MAP.md` alone is about 120,000 tokens, which is not
  a lighter treatment in any useful sense, so the tier runs `none` and `full` only.
- *Heavy and slow.* Each sandbox is a shared clone with 33,380 commits of history, and the `full`
  condition builds the complete layer (about 90 s and 2.1 million tokens of Markdown) every run.

**Scale and the map.** Measured on the development laptop at the pin (also in `REPOS.md`):

| Measure | Value |
|---|---|
| Clone, full history | 327.5 s; 296 MiB in `.git`, 43 MiB working tree |
| Python files / code tokens | 2,818 / 4,483,449 (`django/` 883 files, 1,410,499 tokens) |
| `vibe init` wall time | 90.8 s (one `git log --name-only` over the history: 9.5 s, 6.0 MB) |
| Modules / functions indexed | 2,818 modules (685 source, 1,939 test, 194 package); 28,547 functions and methods |
| Layer size | 2,823 files, 2,093,441 tokens, 31.2 MB (`MAP.md` 121,612 tokens, `FUNCTIONS.md` 208,774) |
| `vibe duplicates` | Completes: 20 identical groups, 45 similar pairs |
| `vibe update` after touching one file | 29.4 s (1 module re-analysed, 2,817 reused) |
| `vibe check` | 78.6 s |
| Shared clone of the cache into a sandbox | 10.6 s |

No performance change to `vibe` was needed to map Django. Mapping it did expose one correctness
bug: for `tests/test_runner_apps/tagged/tests_syntax_error.py`, a file Django keeps deliberately
unparsable, every `vibe update` appended another copy of the generated "could not be parsed" line to
the module file and `vibe check` always reported it as edited by hand. That is fixed in `vibe` in
its own commit, with a regression test.

**Design.** A sandbox is `git clone --shared` from the cache (objects borrowed, not copied, cache
never written), checked out at the pin, with the layer stripped, the task's defect seeded, and the
held-out test module removed. The `full` condition then runs `vibe init` on top of the real history
and commits the result; `map_build_seconds` and `map_build_tokens` in `results.csv` are the Django
map's real numbers for that run. The agent is allowed `python tests/runtests.py <label>` in addition
to the usual tools, and is told so in `CLAUDE.md`. Scoring copies the held-out module into the
sandbox at its Django path, runs that one label with Django's own `tests/runtests.py` against the
agent's edited code, and removes it again; failures and errors count against, skips do not. Running
Django's tests needs `asgiref`, `sqlparse` and (on Windows) `tzdata` installed for the harness's
Python.

| Task | Subsystem | What it asks | Scored by |
|---|---|---|---|
| `bugfix-filename-hyphens` | `django/utils` | Uploaded filenames lose their hyphens; the defect is a dropped `-` in the sanitising regex of `get_valid_filename` | Django's own `tests/utils_tests/test_text.py` (20 tests), held out of the sandbox |
| `feature-hex-color-validator` | `django/core/validators` | A `HexColorValidator` (RegexValidator subclass) and a `validate_hex_color` instance | 5 held-out tests written for the suite, run as `validators.test_hexcolor` |

`selfcheck django` applies the usual pattern: the scoring tests fail before any fix and pass with the
reference solution; and for the repository's own tests, which cannot all be run, each task names the
labels to run (`utils_tests` and `file_storage` for the bug fix, which exercise every caller of the
patched function; `validators` for the feature).

**Smoke run, not the experiment.** `bugfix-filename-hyphens`, one run each under `none` and `full`
with the CLI's default model (reported as `claude-fable-5-2`), as recorded in `results/results.csv`:

| Condition | Tests | Input tokens | Output tokens | Files opened before first edit | Hallucinated refs | Map build | Wall | Cost |
|---|---|---|---|---|---|---|---|---|
| `none` | 20 / 20 | 364,130 | 2,677 | 0 | 1 | none | 87.8 s | $0.56 |
| `full` | 20 / 20 | 321,368 | 3,566 | 1 | 0 | 71.2 s, 2,092,561 tokens | 282.2 s | $0.53 |

The pair cost $1.09 in model use. Both runs went straight to `django/utils/text.py` and fixed the
regex; the `none` run opened no file at all before editing, which is the training-data caveat made
visible, and both then added a regression test of their own in `tests/file_storage/`. The `full`
run opened `README-AI.md`, used the map's module file for `django.utils.text`, and ran `vibe update`
after its change, as that file asks. The one "hallucinated" reference in the `none` run is
`my_file.txt`, a filename quoted from the bug report, so the heuristic over-counted there. The 2.1
million-token layer is delivered as files; the agent reads only the parts it opens, so it does not
show up in the input-token column except through what was opened. One run per condition supports no
conclusion.

**Projected cost of the planned cells**, from the smoke numbers and not run: 2 tasks x 2 conditions
x 3 runs = 12 runs. At $0.53 to $0.63 per run (the range over the four Django runs made so far,
including the discarded pair) that is about $6.50, between $6.40 and $7.60, in model use. Wall time
is roughly 1.5 min per `none` run and 5 min per `full` run (71 s of which is the map build), so about
40 min for the twelve plus a few minutes of sandbox set-up, on this laptop. The feature task may run
longer per run than the bug fix, since it asks for new code rather than a one-character change.

## Stress battery

The first batteries are deliberately easy, so that the pipeline could be proved; on them every smoke
run so far has passed, which measures nothing. The stress battery is built to push success rates into
the measurable middle, with tasks that reward knowing the structure of the repository: changes that
span several files, a feature that tempts a second implementation of something that exists, a bug
several calls below its symptom, and a change that must land at every site or fail. It lives mostly
on the synthetic repositories (uncontaminated, with a manifest as ground truth) plus one Django task.
Every task carries a `design` field saying what it is for and a `files_expected` list; `selfcheck`
passes for all of them in the fresh state.

| Task | Repos | Design intent | Files to change | Held-out tests |
|---|---|---|---|---|
| `api-tariff-threading` | synth-medium, synth-large | **Multi-file API change.** A `tariff` keyword on the pricing entry point (`quote_<x>`) must be threaded through every caller: the service's `charge_for` and `charge_for_period`, the reports' summary, grand total and sheet, and the alerts' lines. The tests call each layer with a tariff, so a partial threading fails | 4 (rules, service, reports, alerts) | 6 |
| `feature-roster-table` | synth-medium, synth-large | **Duplicate trap.** A roster table whose required format is exactly what `core.text.render_table` already produces (and which one other area's reports module carries as a private copy). The tests pin the format to the character, so a home-grown table with different separators fails; a pasted copy passes the tests but shows up in `new_duplicate_groups` | 1 (reports) | 4 |
| `bugfix-surcharge-floor` | synth-medium, synth-large | **Deep-chain bug.** The surcharge's extra-days floor is 1 instead of 0, four calls below the morning sheet's grand total (`grand_total` -> `summary` -> `charge_for` -> `quote` -> `surcharge`). The report speaks only of sheet totals; the visible tests exercise the surcharge only past the threshold, so they stay green. The tests check the downstream totals and the intermediate values | 1 (rules) | 4 |
| `feature-name-limit-everywhere` | synth-large | **Cross-cutting change.** A 40-character name limit at every area's `register`, with a message naming that area's record, plus a shared constant. The message requirement defeats a purely central fix; the tests enumerate all 24 areas, so one missed site fails | 25 (24 services + core validation) | 25 |
| `bugfix-truncatechars-chain` | django | **Two-subsystem change.** Two defects on one call chain, in `django.utils.text.Truncator` and in the `truncatechars` template filter that wraps it; fixing only one leaves the other subsystem's own held-out test module failing. Scored by two Django test modules, summed | 2 (utils/text.py, template/defaultfilters.py) | 20 + 4 |

**Duplicate scoring.** For every code task on a repository small enough to scan twice, the runner
records `new_duplicate_groups`: vibe's structural duplicate groups (identical groups and similar pairs)
present after the run that were not present before it, from a fresh scan of the sandbox each time.
The groups themselves are listed in the run's `summary.json`. Django skips this (`skip_duplicate_scoring`
in `repos.json`), since two full scans would add minutes to each run. The column was appended after the
earlier rows, which carry empty values for it.

**Partial-solution checks.** For the three tasks whose point is completeness, deliberately partial or
wrong solutions were applied by hand in scratch sandboxes built through the harness and scored the way a
run is scored. Outcomes when the battery was built (2026-11-30):

| Task | Repo(s) | Hand-applied solution | Held-out tests | New duplicate groups |
|---|---|---|---|---|
| `api-tariff-threading` | medium, large | rules and service threaded, reports and alerts not | 3 / 6, caught | 0 |
| `api-tariff-threading` | medium, large | everything but the alerts module | 5 / 6, caught | 0 |
| `api-tariff-threading` | medium, large | reference solution | 6 / 6 | 0 |
| `feature-roster-table` | medium, large | home-grown table with the wrong separators | 1 / 4, caught | 0 |
| `feature-roster-table` | medium, large | `render_table`'s body pasted as a private helper, roster calls it | 4 / 4 (passes) | **1**, detected |
| `feature-roster-table` | medium, large | `render_table`'s body pasted inline into the roster function | 4 / 4 (passes) | 0, **not detected** |
| `feature-roster-table` | medium, large | reference solution (calls `text.render_table`) | 4 / 4 | 0 |
| `feature-name-limit-everywhere` | large | every area but one (ledger) | 24 / 25, caught | 0 |
| `feature-name-limit-everywhere` | large | the shared constant only, no service changed | 1 / 25, caught | 0 |
| `feature-name-limit-everywhere` | large | reference solution | 25 / 25 | 0 |

So the tests do what they are for: every partial threading and every missed site fails, and a table
in the wrong format fails. The duplicate metric has a known reach: a copy that stands on its own as a
function (the usual way to duplicate a helper) is reported, but the same body pasted *inside* a larger
function is not, because vibe's detector compares whole functions and gates on their size ratio. Read
`new_duplicate_groups` as a lower bound, and read the run's diff for the rest.

**Calibration (one pair, not the experiment).** `feature-roster-table` on synth-medium, frontier tier
(`claude-fable-5-2`), one run per condition, appended to `results/results.csv`:

| Condition | Tests | Input tokens | Output tokens | Files opened before first edit | New duplicate groups | Visible suite | Peak context | Wall | Cost |
|---|---|---|---|---|---|---|---|---|---|
| `none` | 4 / 4 | 398,583 | 3,439 | 6 | 0 | 289 / 289 | 40,246 | 37.5 s | $0.85 |
| `full` | 4 / 4 | 317,447 | 5,163 | 8 | 0 | 291 / 291 | 48,728 | 49.0 s | $0.79 |

Both runs found and reused `text.render_table`, so at the frontier tier this trap does not discriminate
on success: the `none` run got there by searching and opening `core/text.py` among six files, the `full`
run by reading `README-AI.md` and the module map files for `core.text` and `permits.reports` first. The
two differ in cost (the `full` run read about a fifth fewer input tokens) and in what was opened, not in
outcome. Both also added tests of their own to `tests/test_permits.py` (hence the visible-suite totals of
289 and 291). Whether the trap discriminates at the small or local tiers, or whether the threading and
cross-cutting tasks discriminate at any tier, is for the experiment to show; one pair says nothing.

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

The same task was run again with the `small` tier (`claude-haiku-5-5`, pinned through `--tier
small`) once the model became an explicit choice, to exercise the tier machinery:

| Condition | Tests | Input tokens | Output tokens | Files opened before first edit | Visible suite | Peak context | Wall | Cost |
|---|---|---|---|---|---|---|---|---|
| `none` | 5 / 5 | 137,280 | 2,391 | 4 | 13 / 13 | 30,061 | 18.6 s | $0.008 |
| `full` | 5 / 5 | 180,457 | 3,627 | 5 | 13 / 13 | 33,702 | 29.7 s | $0.007 |

Against the frontier pair above: the small model also fixed the bug under both conditions, opened the
same four files without the map and, with it, read `README-AI.md` and the inventory module's map file
before editing; it wrote two to three times as many output tokens, mostly a regression test it added
to `tests/test_orders.py` in both runs, and read about a quarter more input in the `none` condition.
One run each, no conclusion; the point is that the tier runs end to end and records its provenance.

And once more with the `local` tier (`ollama/qwen3:14b` through the opencode adapter, on this
machine's 12 GB GPU), to exercise the cross-provider harness:

| Condition | Tests | Input tokens | Output tokens | Files opened before first edit | Visible suite | Peak context | Wall | Cost |
|---|---|---|---|---|---|---|---|---|
| `none` | 5 / 5 | 20,518 | 2,157 | 1 | 12 / 12 | 5,455 | 54.1 s | 0 (local) |
| `full` | 5 / 5 | 26,314 | 2,037 | 1 | 12 / 12 | 5,808 | 55.8 s | 0 (local) |

The local model fixed the bug under both conditions with the same four tool calls (two searches, one
read of `tinyshop/inventory.py`, one edit) and did not read the map in the `full` condition at all,
so the two rows differ mainly by the map's presence in the listing it searched. Its token counts are
not comparable with the Claude rows: OpenCode's system prompt is a few thousand tokens where Claude
Code's is tens of thousands, and the counts come from different tokenizers. Within the opencode rows
they are comparable with each other, which is what the cross-provider design needs.

And with the `openai` tier (`openai/gpt-5.4-mini-2026-03-17` through the opencode adapter):

| Condition | Tests | Input tokens | Output tokens | Files opened before first edit | Visible suite | Peak context | Wall | Cost |
|---|---|---|---|---|---|---|---|---|
| `none` | 5 / 5 | 31,354 | 796 | 3 | 12 / 12 | 7,298 | 22.7 s | not reported (see the openai tier) |
| `full` | 5 / 5 | 82,657 | 1,796 | 9 | 13 / 13 | 12,727 | 42.4 s | not reported |

Both runs fixed the bug, editing through OpenCode's `apply_patch` tool. Without the map the model
read three source files and changed only `tinyshop/inventory.py`; with it, it read `README-AI.md`,
`MAP.md`, `FUNCTIONS.md` and three module map files before the source, added a regression test to
`tests/test_orders.py` (hence 13 visible tests), and ran the vibe commands as `README-AI.md` asks. So
the map was read and followed here, at the price of about two and a half times the input tokens on
an eleven-module repository. Same caveat as everywhere on this page: one run each.

Two earlier attempts are kept in `results/discarded/` because they exposed harness faults that
would have biased the comparison, both now fixed:

1. The sandbox refused `vibe update`, which `README-AI.md` tells the agent to run, so the `full`
   condition was charged for four refused commands. The vibe commands are now allowed and work in
   the sandbox, in every condition.
2. "Files opened" counted only the Read tool, but the agent in the `none` condition read files with
   `cat`, so its count was zero. Shell readers are now counted.

A third discarded pair, `results/discarded/django-first-attempt.csv`, is the first Django smoke run.
Both runs fixed the bug, but the sandbox was not on the agent's `PYTHONPATH`, so every
`python tests/runtests.py` call failed with "Django module not found", and the agent's attempts to
work around that (its PowerShell tool, `PYTHONPATH=.` prefixes, `python -m tests.runtests`) were
refused: 6 and 7 denials. The sandbox is now on the module path in every condition, and the
PowerShell spellings of the allowed commands are allowed too. The held-out test file the agent
correctly reported as missing was also being counted as a hallucinated reference; held-out paths
are now excluded from that count.

A fourth, `results/discarded/openai-first-pair.csv`, is the first OpenAI pair through the opencode
adapter. Both runs fixed the bug, but the adapter did not yet recognise `apply_patch`, the tool
OpenAI models edit with in OpenCode, so their run summaries recorded no edited files. The parser was
taught the tool and the pair was re-run end to end rather than patched; the CSV columns of the
discarded rows were in fact unaffected (the edit was the last tool call in both), which is why they
are kept rather than deleted.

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
- **The full experiment.** 5 or more runs per cell across conditions, repositories and model tiers.
  The analysis exists and runs on whatever `results.csv` holds: `analysis.ipynb` is the companion
  notebook to the report. It reads `results/results.csv`, `repos.json`, `synth.json` and
  `results/layer_sizes.csv` (code tokens, layer tokens and map build time per repository, measured
  through the harness by the notebook's own `refresh_layer_sizes()`), lists the cells of the design
  that still have no run, and writes three figures to `results/figures/` as PNG and PDF: `fig_time`
  (input tokens and wall time per run against repository size, per condition, with a fitted slope
  once a condition has runs on three repository sizes), `fig_space` (layer size against code size,
  and peak context per run), `fig_breakeven` (cumulative tokens over sessions with the map
  charged once), and `fig_harness_overhead` (the tinyshop bug-fix task's input tokens under `none`
  and `full` per harness and model pair, with the overhead of the map in percent above each pair).
  Re-execute it with
  `python -m jupyter nbconvert --to notebook --execute --inplace eval/analysis.ipynb`; it needs
  `matplotlib`, `numpy` and Jupyter, which are analysis tools, not dependencies of this project.
- **Local model tier.** A slot for a model running on the laptop when it arrives. `run_agent` in
  `run_eval.py` is the one place that calls an agent; a second backend goes there.
- **MCP-delivered treatment.** Delivering the map through the site's MCP server instead of as files
  in the repository is a different claim with a different cost profile, and should be a separate
  condition, reported separately.
