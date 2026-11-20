# Plan: architecture metadata layer (`metadata-layer` branch)

Vibe Agent's intent on this branch: generate and maintain a machine-readable architecture map
inside a repository, so coding agents consult one persistent picture of the codebase instead of
rebuilding it from source every session.

The Meta-Harness code (`metaharness/`, its tests, data and scripts) stays in place and unchanged
apart from packaging metadata. The new work is a second package, `vibeagent/`, with its own CLI
`vibe`. Standard library only; no new dependencies; no model calls.

## What the map looks like

Written into the target repo under `.vibe/`:

| File | Purpose |
|---|---|
| `.vibe/MAP.md` | Index: one row per module with path, responsibility and dependencies. Read first. |
| `.vibe/modules/<dotted.name>.md` | One file per module: responsibility, public interface, depends on, used by, change history, notes. |
| `README-AI.md` (repo root) | Instructions for a coding agent: consult before a change, update after. Originally planned as `.vibe/AGENTS.md`. |
| `.vibe/state.json` | Machine record behind the Markdown (content hashes, structured facts) used to update incrementally and detect drift. |

A module is one Python source file, named by its dotted import path. Derived sections are
regenerated from code and git; the `Responsibility` and `Notes` sections may be edited by a
person or an agent and are preserved across updates.

## Piece 1: metadata generator

| File | Role |
|---|---|
| `vibeagent/scan.py` | Find source files (via `git ls-files`, so `.gitignore` is respected) and analyse each with `ast`: docstring, public interface with signatures, internal imports and which names are used from them. |
| `vibeagent/history.py` | Provenance from `git log`: per file, what changed, when, and why (commit subject and body). |
| `vibeagent/layer.py` | Cross-references (used by, tested by), Markdown rendering, reading back authored sections, writing `.vibe/`. |
| `vibeagent/cli.py` | `vibe init <repo>` writes the full map. |

## Piece 2: maintenance

In `vibeagent/layer.py`, exposed as two commands:

- `vibe update <repo>`: re-analyses only files whose content hash changed, were added or removed,
  and fetches git history only for commits since the last update. Rewrites only the map files
  whose content changed. Reports what it found.
- `vibe check <repo>`: writes nothing. Reports every disagreement between map and code (missing
  or orphaned modules, interface changes, dependency changes, hand-edited derived sections) and
  exits non-zero if any exist. History that is merely behind is reported as a note, not a failure.

## Piece 3: agent-facing instructions

`vibeagent/README-AI.md` is the template, copied to `README-AI.md` at the target's root by `vibe init`,
which also adds a pointer to it in the target's `README.md`. This repo is
also mapped with its own tool (`.vibe/` committed) and gets a root `CLAUDE.md` that points to it.

## Piece 4: evaluation scaffold

| File | Role |
|---|---|
| `vibeagent/evalkit.py` | Builds two identical workspaces from a fixture repo, one with the map and one without, runs the same task in each through an agent, and records context tokens, task success, and whether the repo's tests pass. Exposed as `vibe eval <task dir>`. |
| `evals/tinyshop/repo/` | Small fixture project with its own unit tests, committed into a temporary git repo with a multi-commit history at run time. |
| `evals/tinyshop/task.json`, `acceptance.py` | The modification task, its edits, and the check that decides whether it succeeded. |

The agent is a **scripted stand-in**, not a model: it follows a fixed keyword-search-then-read
policy, applies the task's edits only to files it has actually read, and is charged
`len(text) // 4` tokens for everything it reads. An external agent command can be plugged in
instead (prompt on stdin, run in the workspace).

Stub for now: the fixture is written for this project, not a real open-source repository, because
the scaffold must run offline. `vibe eval` takes any task directory, so a vendored real repo can be
added later without code changes.

## Relation to the existing `metaharness` package

Reused as patterns, not as imports, so the two packages stay independent:

- Plain-file store with an index plus one directory entry per item (`engine.Run`, `index.tsv`).
- A clearly labelled deterministic test double in place of a model, and the `len(text) // 4`
  token convention (`domains/*.py` mocks).
- A pluggable external agent command that reads its prompt on stdin (`proposer_cmd`).
- An instruction template copied into the working directory (`SKILL.md`).
- Per-action JSONL traces written beside the scores (`llm.TracedLLM`).
- Offline end-to-end tests driven through the CLI in a temp directory (`tests/test_e2e.py`).

Different:

- No search loop, no candidate harnesses, no model backend. The output is a description of a
  codebase, not an optimized program.
- The store lives inside the *target* repository and is meant to be committed with it.
- Evaluation compares two conditions on one task, not many candidates on one dataset.

## Other changes

- `pyproject.toml`: add the `vibeagent` package and `vibe` script; pin pytest to `tests/` so the
  fixture's own tests are not collected.
- `tests/test_vibe_map.py`, `tests/test_vibe_eval.py`: new tests. `tests/test_e2e.py` untouched.
- `README.md`: describe both tools; final summary of what was built, what is a stub, and how to
  run the evaluation.
