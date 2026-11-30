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

`python -m pytest -q` runs 75 tests offline (2 of them skipped unless a test Postgres is supplied): the 2 existing
Meta-Harness tests and 73 new ones
(7 for the map, 6 for the function index, duplicates and demo repo, 4 for the web interface, 4 for
automatic maintenance, 6 for the commit hook, background watcher and settings, 4 for the GitHub workflow, 13 for the hosted site, 6 for its API and MCP endpoint, 9 for storage and restarts, 5 for the documentation, 6 for the evaluation suite's harness, 8 for the synthetic seed repositories, 3 for the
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

## Always-on maintenance and Settings

Two further options, both switched from the web page's **Settings** panel or the command line:

- **Commit hook** (`vibe hook install|remove|status <repo>`): a git `pre-commit` hook in one
  repository that runs `vibe update` and stages `.vibe/` and `README-AI.md`, so the map is
  committed with the code it describes. It never blocks a commit and never replaces a
  pre-commit hook it did not write.
- **Background maintenance** (`vibe background on|off|status|add <repo>|remove <repo>`): a hidden
  process that watches every repository on a per-user watch list and starts at login. It is
  registered under the current user's start-up programs (no administrator rights), and it follows
  the settings file in `~/.vibe-agent`: switching it off removes the start-up entry and the
  process exits by itself on its next cycle. Runs are logged to `~/.vibe-agent/watch.log`.

Settings also holds the check interval, the optional timer, and the watch list.

## Maintenance on GitHub

`vibe ci install <repo>` writes `.github/workflows/vibe-map.yml` into a repository. Once that file
is pushed, GitHub Actions refreshes the map on every push and commits it back to the branch
(`--mode commit`, the default), or only fails the run when the map is stale (`--mode check`).
The workflow ignores pushes that touch only the map, so its own commits do not retrigger it. The
web page's Settings panel has the same switch. This repository has the workflow installed.

## Hosted version

`vibe serve` (`vibeagent/hosted.py`) is a multi-user website: sign in with GitHub or Google, add
public GitHub repositories (from dropdowns of your own repositories and branches when signed in
with GitHub, or by address), browse their maps. An account panel shows the profile, preferences
and a delete-account control. Users and repositories are kept in SQLite,
clones on disk, sessions in signed cookies; every data call also needs a per-session page token.
It reuses the local page in a hosted mode and adds no dependency. Configuration and the Google
set-up steps are in `README.md`; a `Dockerfile` is included.

State of it:

- **Sign-in is tested against stand-ins.** Tests use local stand-ins for Google's and GitHub's
  OAuth and API endpoints, and local git repositories in place of GitHub. The site is deployed on
  Render and its public endpoints respond correctly, but a complete real sign-in with either
  provider has not been confirmed, and GitHub sign-in has never touched the real GitHub.
- **GitHub access is identity only.** The site asks for `read:user user:email`: no private
  repositories, no writing. The GitHub token is held in memory, so after a restart the dropdowns
  fall back to GitHub's public listing, which is rate-limited. Lists show the first 100 entries.
- **Accounts are per provider.** The same person signing in with GitHub and with Google gets two
  accounts, which are never merged. A Google account can connect a GitHub login for the
  repository and branch dropdowns; that link is stored on the Google account only.
- **A connected GitHub login is taken on trust for listing only.** It decides whose public
  repositories the dropdowns show and grants nothing else.
- **Public repositories only, read-only.** Google sign-in gives no GitHub access, so private
  repositories and committing a map back are out of scope until a GitHub connection is added.
- **Refresh is by timer, not by push.** Each tracked branch is checked for new commits every
  `VIBE_HOSTED_REFRESH_MINUTES` (default 30) and re-mapped if it moved; there are no webhooks. On a
  host that sleeps when idle, such as Render's free plan, the timer does not run while asleep.
- **A pasted branch address is read literally.** Everything after `/tree/` is taken as the branch
  name, so an address that also points into a folder needs the Branch box instead.
- **No abuse controls beyond basics.** Ten repositories per user, a 300 MB clone limit and a
  three-minute fetch limit, but no rate limiting, and parsing a hostile repository can still use
  a lot of CPU. An email allow-list is available and worth using at first.
- **One server.** Clones are local and background work runs in the server process, so it does not
  scale across machines even with Postgres.

## API and MCP server

`vibeagent/api.py` adds programmatic access to the hosted site, authenticated with personal API
keys (created in the account panel, shown once, stored as a hash, revocable, rate-limited):

- **REST API under `/api/v1`:** list, add, refresh and remove repositories; repository status;
  modules; one module; function search; duplicates.
- **MCP endpoint at `/mcp`:** eight tools covering the same ground, for AI agents. It is stateless,
  answers with plain JSON, and serves both clients that open with `initialize` and clients of the
  2026-07-28 revision that send their version with every request.

State of it:

- **No real MCP client has connected to it.** The endpoint is written from the published
  specification, read second-hand for this work, and tested with hand-built JSON-RPC messages.
  The first connection from a real client is the real test.
- **Lenient on one 2026-07-28 rule.** That revision says requests missing certain headers must be
  refused; this server accepts them and refuses only headers that contradict the body.
- **API keys, not the MCP OAuth flow.** A client must be able to send a custom `Authorization`
  header. Clients that only support MCP's own OAuth sign-in cannot connect.
- **A key has the owner's full powers.** There are no read-only keys or per-repository scopes.
- **Keys survive restarts only with a database.** Set `DATABASE_URL`; see Persistence below.

## Persistence (Phase 1)

`vibeagent/storage.py` is the hosted site's storage layer: one `Store` with every query, over a
SQLite backend (the default, standard library only) or a Postgres backend chosen by setting
`DATABASE_URL` (needs `psycopg`, installed by the Docker image and the `hosted` extra only).
Tables: `users`, `repos`, `api_keys`, `maps`. Sessions are signed cookies and preferences live in
the browser, so neither has a table.

`maps` holds, per repository, the `.vibe/` files of its finished map, the commit they were built
from, and a status summary. When a clone is missing, the files are written back to disk from the
database and served from there, so after a restart on an empty disk a repository is still listed
as ready and still answers in the page, the REST API and MCP. A refresh re-clones and replaces
the stored map. Fetches interrupted by a restart are put back to their stored map, or marked
failed if they never had one.

Verified: the store's tests and the restart scenario pass on SQLite, on a stand-in for the
Postgres driver, and on a real Postgres 16 server run locally for the purpose. Not verified: a
managed Postgres such as Render's, and behaviour over a TLS connection.

Left for Phase 2:

- **GitHub tokens are still memory only.** After a restart the repository and branch dropdowns
  use GitHub's public, rate-limited listing until the person signs in again.
- **One map per repository.** The latest map replaces the previous one; maps are not kept per
  commit, so there is no history or comparison between commits.
- **One database connection, no pool.** Queries are serialised through a single connection that
  is re-opened if it drops. Fine for a few users, a bottleneck beyond that.
- **No migration tooling.** Tables are created if missing; changing an existing Postgres table
  later will need a migration step that does not exist yet. There is also no tool to copy a
  SQLite database into Postgres.
- **Maps are stored as plain text**, uncompressed, up to 30 MB each.
- **Rate limits and sync bookkeeping are in memory**, so they reset on restart and are per process.
- **Clones are not kept**, by design: the first refresh after a restart is a full clone.

## Documentation section

`/docs` on both the local page and the hosted site: fifteen pages in five groups, with a sidebar
and page filter, an "on this page" list, previous and next links, copy buttons on code, and the
same light and dark themes as the app. Pages are Markdown in `vibeagent/docs_pages/`, rendered by a
small renderer in `vibeagent/docs.py` that escapes everything it does not recognise. Each page is
also available as Markdown, and `/llms.txt` indexes them. On the hosted site the documentation is
public; no sign-in is needed.

Tests check that every listed page exists and renders, that internal links resolve, and that the
pages agree with the code on tool names, endpoints, limits, environment variables and commands.
The prose itself is only as accurate as its author: behaviour described in words is not tested.
The layout was checked in desktop screenshots in both themes and at one narrow width.

## Evaluation suite (setup phase)

`eval/` is the harness for the real question: does the map help an agent, and at what cost. It
builds three conditions from one pinned commit (`none`, `map-only`, `full`), runs a real agent
headlessly with a fresh context per run, scores code tasks with held-out tests and orientation
questions against recorded facts, and appends one row per run to `eval/results/results.csv`.
Two tiers of repository. The real tier pins three public repositories by commit (tinyshop,
photo-albums-app, flask 3.1.0); only tinyshop has tasks, six of them. The synthetic tier is
Harborline, a fictional marina back office that `eval/gen_synth.py` generates deterministically from
one seed at three sizes (16, 62 and 200 source modules), pinned by tree hash in `eval/SYNTH.md`, with
planted duplicates, dead code and a camelCase pocket, and a manifest of every module, function and
call edge that is verified against an AST walk of the output. Six orientation tasks per size are
derived from that manifest, and synth-medium has a hand-written bug fix and feature task.
`python eval/run_eval.py selfcheck <repo>` validates a battery against its reference solutions.
An extreme-scale tier pins Django 5.2 as a full clone (2,818 Python files, about 4.5 million code
tokens, 33,380 commits) with two subsystem-scoped tasks scored by Django's own test runner; it asks
what happens past any context window rather than measuring a clean size effect, and the README
states the training-data caveat. `vibe init` maps Django in about 90 s into a 2.1 million-token
layer; `vibe update` after one change takes about 30 s.

A smoke run of one bug-fix task under `none` and `full` completed with a real agent. It is one
run per condition and supports no conclusion. The experiment (5 or more runs per cell, across
repositories and model tiers) and its analysis have not been done. Details, known limits of the
harness and the Phase 2 slots are in `eval/README.md`.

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
- **Start at login is Windows only.** On other systems the background switch is refused; use
  `vibe watch` or the commit hook there. The start-up entry and the detached start have not been
  exercised for real: tests replace both, so the first real use is the first real test.
- **The commit hook maps the working tree, not the staged files.** With a partial commit, the map
  can describe changes that were not committed. It also embeds the path of the Python and of this
  checkout that installed it, so moving either means reinstalling the hook.
- **CI in other repositories is unproven.** There the workflow fetches the vibe tool from this
  GitHub repository, which is public, so no token is needed. That path is generated and tested as
  text only; it has not been run on GitHub from a second repository.
- **CI commits follow your pushes.** In commit mode the workflow adds a commit when the map
  changed, so the next local push needs a pull first.
- **Watching is by polling.** Changes are picked up a few seconds late, and every poll lists and
  stats the repo's Python files, which is untested on very large repositories.
