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

`python -m pytest -q` runs 12 tests offline: the 2 existing Meta-Harness tests and 10 new ones
(7 for the map, 3 for the evaluation scaffold). No API keys, no model calls, no new dependencies.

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
| with map | 2248 | 7 | yes | yes |

Read this as a check that the scaffold works, not as a finding. The agent is a scripted stand-in
that follows one fixed search-then-read policy, and the fixture has eight small source files.
On a repo that size, reading the instructions and index (about 1,100 tokens) costs more than
searching the source directly. Whether a map pays for itself on a larger codebase with a real
agent is the open question this scaffold exists to answer.

To use a real agent instead, pass `--agent-cmd "<command>"`. The command runs in the workspace
with the task prompt on stdin, and may write `{"context_tokens": N}` to the path in
`$VIBE_EVAL_USAGE`; without that, tokens are recorded as unknown.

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
- **Nothing enforces freshness.** `vibe check` exists, but no pre-commit hook or CI job runs it.
