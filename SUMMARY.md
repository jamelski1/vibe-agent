# `metadata-layer` branch: summary

Vibe Agent on this branch generates and maintains an architecture map inside a repository, for
coding agents to consult before they act. The plan this followed is in `PLAN.md`.

## What was built

| Piece | Where | State |
|---|---|---|
| Metadata generator | `vibeagent/scan.py`, `history.py`, `layer.py`; `vibe init` | Working |
| Incremental maintenance and drift report | `vibeagent/layer.py`; `vibe update`, `vibe check` | Working |
| Agent-facing instructions | `vibeagent/README-AI.md`, copied to `README-AI.md` at the target's root, with a pointer added to its `README.md` (and `CLAUDE.md` / `AGENTS.md` if present) | Written |
| Evaluation scaffold | `vibeagent/evalkit.py`, `evals/tinyshop/`; `vibe eval` | Working with a scripted agent |
| Function index, search and duplicate detection | `vibeagent/functions.py`; `.vibe/FUNCTIONS.md`, `.vibe/DUPLICATES.md`; `vibe find` | Working |
| Local web interface | `vibeagent/web.py`, `web.html`; `vibe web` | Working |
| This repo mapped with its own tool | `.vibe/`, `CLAUDE.md` | Done |

The map is plain Markdown under `.vibe/`: `MAP.md` (index), `modules/<name>.md` (one per module:
responsibility, public interface, depends on, used by, tested by, change history, notes) and
`state.json` (the structured record that makes incremental update and drift detection possible).
Sources are the repo's file structure, Python imports parsed with `ast`, and `git log`.

- `vibe init <repo>` writes the full map.
- `vibe update <repo>` re-analyses only files whose content changed, reads only git commits newer
  than the last update, and rewrites only the map files that differ.
- `vibe check <repo>` writes nothing, lists each disagreement between map and code, and exits 1
  if there are any.

`Responsibility` and `Notes` in a module file can be hand-written and are kept across updates.

The Meta-Harness code (`metaharness/`, `mh`) is untouched apart from `pyproject.toml`, which now
also registers the `vibeagent` package and pins pytest to `tests/`.

## Tests

`python -m pytest -q` runs 26 tests offline: the 2 existing Meta-Harness tests and 24 new ones
(7 for the map, 6 for the function index, duplicates and demo repo, 4 for the web interface, 4 for
automatic maintenance, 3 for the
evaluation scaffold). No API keys, no model calls, no new dependencies.

## Running the evaluation scaffold

```bash
python -m vibeagent eval evals/tinyshop --out runs/vibe-eval
```

This builds two identical git workspaces from the `tinyshop` fixture, generates the map in one of
them, runs the same task in both (make the sales-tax rate caller-supplied, which touches three
source files and one test), and prints and saves:

- context tokens the agent consumed (everything it read, at `len(text) // 4`)
- whether the task succeeded (`evals/tinyshop/acceptance.py`)
- whether the fixture's own unit tests still pass
- for the map arm, whether the map still agrees with the code afterwards

Results go to `<out>/results.json`, with a per-action trace and the finished workspace for each arm.

Current output with the scripted agent:

| Arm | Context tokens | Files read | Task succeeded | Tests pass |
|---|---|---|---|---|
| without map | 1351 | 4 | yes | yes |
| with map | 2483 | 7 | yes | yes |

Read this as a check that the scaffold works, not as a finding. The agent is a scripted stand-in
that follows one fixed search-then-read policy, and the fixture has eight small source files.
On a repo that size, reading the instructions and index (about 1,300 tokens) costs more than
searching the source directly. Whether a map pays for itself on a larger codebase with a real
agent is the open question this scaffold exists to answer.

To use a real agent instead, pass `--agent-cmd "<command>"`. The command runs in the workspace
with the task prompt on stdin, and may write `{"context_tokens": N}` to the path in
`$VIBE_EVAL_USAGE`; without that, tokens are recorded as unknown.

## Function index and duplicates

The same syntax tree that gives the map its interfaces is also used to list every function and
method in the repository, private ones included, in `.vibe/FUNCTIONS.md`. `vibe find <repo> <words>`
searches that list by words in names and descriptions, so an agent can check for existing code
before writing more.

Each function also gets a structural fingerprint: its body with the docstring removed and local
names replaced by placeholders. Two functions with the same fingerprint are the same code under
different names. A second, looser fingerprint estimates similarity, so lightly edited copies are
found too (reported at 80% or more). Results go to `.vibe/DUPLICATES.md`; `vibe update` prints a
`NEW DUPLICATE` line when a change introduces one, and `vibe check` mentions existing ones without
failing. Functions under 25 syntax nodes are ignored as too generic.

Limits: it finds copies, not equivalents. Two different implementations of the same behaviour are
not detected, and search only sees names and docstrings, so an undocumented function with a vague
name stays hard to find. Similar-pair detection compares every pair of functions, which is fine for
thousands of functions and untested beyond that. The two thresholds (25 nodes, 80%) are first
guesses, checked only against this repository and the fixture.

## Web interface

`python -m vibeagent web` serves one page on `127.0.0.1:8765`. From it a developer picks a
repository by typing or browsing to its folder, generates the map, refreshes it on demand with the Maintenance button, and reads it:
a folder tree of modules with interface, dependencies, users, tests and history; function search;
duplicates; and the map-versus-code report. It is a front end to the same code the commands use and adds no
dependency. It answers only on the local machine (loopback address, host-name check, per-run
token), because it writes into whatever folder it is pointed at.

Not in it yet: editing a module's Responsibility or Notes from the page, running the evaluation,
and anything that outlives the server (auto-maintenance stops when `vibe web` stops).

## Automatic maintenance

`vibe watch <repo> [<repo> ...]` stays running and keeps each map current. Every few seconds
(`--interval`, default 5) it compares the name, size and modification time of each mapped file
and the git HEAD with what it saw last. When something changed and has then been still for two
seconds, it runs the same incremental update as `vibe update` and prints what it found.
`--every MINUTES` also runs it on a timer whether or not a change was seen. It runs once at
start, skips repositories that have no map, and keeps going if a run fails.

The web page has the same thing as an **Auto-maintenance** switch per repository, which runs in
the background while `vibe web` is running and shows the last automatic run.

## What is still a stub

- **The agent in the evaluation is scripted, not a model.** No run with a real coding agent has
  been made. The `--agent-cmd` path is tested only with a fake command that edits nothing.
- **The fixture is not a real open-source repository.** `tinyshop` was written for this project so
  the scaffold runs offline. A vendored open-source repo and task can be dropped in as another
  directory under `evals/` without code changes, but none has been added.
- **One task, one fixture.** There is no task suite and no repetition, so there is nothing to
  average over.
- **Python only.** Other languages and non-code files are not mapped.
- **Imports are resolved statically.** Dynamic imports, plugin registries and string-based lookups
  are invisible (in this repo, `metaharness.domains` loading its submodules by name is an example).
- **Responsibility comes from the module docstring.** A module without one is marked "not
  documented" until a person or agent writes the line. Nothing drafts it automatically.
- **Renames are not followed.** A moved file starts a fresh change history.
- **A module is one file.** There is no grouping into higher-level components or layers.
- **Automatic maintenance needs a running process.** `vibe watch` and the web page's
  auto-maintenance keep the map current only while they are running. Nothing starts them at
  login, and there is no git hook or CI job that runs `vibe check`.
- **Watching is by polling.** Changes are picked up a few seconds late, and every poll lists and
  stats the repo's Python files, which is untested on very large repositories.
