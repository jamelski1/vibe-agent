# Vibe Agent

<!-- vibe:ai-pointer -->
> **AI agents:** read [`README-AI.md`](README-AI.md) before changing code in this repository. It explains how to use and update the architecture map in `.vibe/`.
<!-- /vibe:ai-pointer -->

Vibe Agent generates and maintains a machine-readable **architecture map** inside a software
repository. For every module the map records its responsibility, its public interface, what it
depends on, what depends on it, which tests cover it, and the provenance of past changes (what
changed, when, and why, as far as git history tells). Coding agents consult the map before acting,
so they share one persistent picture of the codebase across sessions instead of rebuilding it from
source each time.

```bash
pip install -e .
vibe init  path/to/repo     # scan the repo and write the map to path/to/repo/.vibe/
vibe update path/to/repo    # after code changes: refresh only what changed
vibe check path/to/repo     # report where map and code disagree (exit 1 on drift)
vibe find  path/to/repo discount percent   # is there already a function for this?
vibe watch path/to/repo    # stay running and refresh the map whenever the code changes
vibe web                   # the same things in a browser, on this computer only
vibe eval  evals/tinyshop   # run one task with and without the map and compare
```

Without installing, use `python -m vibeagent` in place of `vibe`.

## Automatic maintenance

`vibe watch path/to/repo` keeps running and refreshes the map when Python files or commits change
(checked every 5 seconds; `--interval` changes that, and `--every 30` also runs it every 30 minutes
regardless). Several repositories can be given at once. It works by polling, needs a map to exist
already, and stops when you close it; it is not installed as a system service. The web page has
the same thing as an Auto-maintenance switch.

### Always on

```bash
vibe hook install path/to/repo     # refresh and commit the map on every git commit
vibe background add path/to/repo   # put a repo on the background watch list
vibe background on                 # watch that list in the background, starting at login (Windows)
vibe background off
```

`vibe ci install path/to/repo` adds a GitHub Actions workflow that does the refresh on GitHub on
every push and commits the result (`--mode check` only fails the run when the map is stale).

The same switches are in the web page under **Settings**. The hook never blocks a commit and
leaves an existing pre-commit hook alone. Background maintenance adds one entry to your account's
start-up programs and keeps its settings and log in `~/.vibe-agent`; turning it off removes the
entry and stops the process.

## Web interface

`vibe web` starts a local page at `http://127.0.0.1:8765/` and opens it. Type or browse to a
repository, generate its map, refresh it with the Maintenance button, and inspect the result: a folder tree of modules, each with its interface,
dependencies, users, tests and change history; a search over every function; structural
duplicates; and where the map disagrees with the code. `vibe web path/to/repo` opens that
repository directly; `--port` changes the port.

The server can write into any folder you name, so it answers only on this computer: it binds to
the loopback address, refuses requests addressed to any other host name, and requires a random
token, generated at start-up and embedded in the page, on every call.

| File in the target repo | Purpose |
|---|---|
| `README-AI.md` | The README for AI agents: how to consult and update the map. `README.md` stays the one for people. |
| `.vibe/MAP.md` | Index: every module with its responsibility and dependencies. |
| `.vibe/FUNCTIONS.md` | Every function and method, private ones included, with signature, location and description. |
| `.vibe/DUPLICATES.md` | Functions that are structural copies or near copies of each other. |
| `.vibe/modules/<module>.md` | One file per module. |
| `.vibe/state.json` | Structured record behind the Markdown; drives `update` and `check`. |
| `.vibe/config.json` | Optional: `{"exclude": ["path/prefix"]}`. |

`vibe init` also adds a one-line pointer to `README-AI.md` under the title of `README.md`, and of
`CLAUDE.md` and `AGENTS.md` where the repo already has them, so an agent that opens any of those is
sent to it. Coding agents do not all load the same file on their own, which is why the pointer goes
in each. Re-running `vibe init` refreshes the pointer in place.

## Hosted version

`vibe serve` runs Vibe Agent as a website for several people. A developer signs in with GitHub or
Google, adds a public GitHub repository, and browses its map in the same viewer as `vibe web`.
Someone signed in with GitHub picks the repository and branch from dropdowns of their own public
repositories; anyone can paste an address instead. An account panel shows who is signed in, holds
display preferences, and can delete the account with everything the site holds for it. The server clones the repository, reads its Python files without running them, and
never writes to GitHub. Each person sees only the repositories they added.

To track a particular branch, fill in the Branch box or paste GitHub's branch address
(`https://github.com/owner/name/tree/branch`); leave it empty for the default branch. The same
repository can be added once per branch. Tracked branches are checked for new commits on a timer
and re-mapped when they move, and the owner can press Refresh at any time.

Sign-in only identifies the person. GitHub sign-in asks for identity and email only
(`read:user user:email`), so this version is limited to public repositories and cannot commit a
map back; use `vibe ci install` for that. A GitHub account and a Google account with the same
email are separate accounts.

Someone who signs in with Google can connect a GitHub account from the account panel ("Connect
GitHub") to get the same repository and branch dropdowns. That records their GitHub login on the
Google account and nothing else: they still sign in with Google, the two accounts are not merged,
and it can be disconnected at any time. It needs the GitHub OAuth App to be configured.

Configure at least one sign-in provider. For GitHub, create an OAuth App under Settings >
Developer settings > OAuth Apps, with `<your site address>/auth/github/callback` as its
authorization callback URL. For Google you need an OAuth client:

1. In the Google Cloud console, create a project and configure the OAuth consent screen.
2. Under Credentials, create an OAuth client ID of type *Web application*.
3. Add `<your site address>/auth/callback` as an authorised redirect URI
   (`http://localhost:8080/auth/callback` works for trying it on your own machine).

Then set these and start it:

| Variable | Meaning |
|---|---|
| `GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET` | From the Google OAuth client. Keep the secret out of the repository. |
| `GITHUB_CLIENT_ID`, `GITHUB_CLIENT_SECRET` | From the GitHub OAuth App. Same care with the secret. |
| `VIBE_HOSTED_URL` | The site's public address, e.g. `https://vibe.example.com`. |
| `VIBE_HOSTED_SECRET` | A random string of at least 32 characters; signs session cookies. |
| `DATABASE_URL` | Optional Postgres connection string. When set, accounts, repositories, API keys and maps are stored in Postgres and survive restarts. When unset, a SQLite file in the data folder is used. Never printed. |
| `VIBE_HOSTED_DATA` | Folder for clones, and for the SQLite file when `DATABASE_URL` is unset (default `./hosted-data`). |
| `VIBE_HOSTED_ALLOWED_EMAILS` | Optional comma-separated list; if set, only these accounts may sign in. |
| `VIBE_HOSTED_ALLOWED_GITHUB_LOGINS` | Optional comma-separated GitHub logins. If set, only these may sign in with GitHub; if empty, GitHub sign-in uses the allowed-emails rule with the account's verified email. |
| `VIBE_HOSTED_REFRESH_MINUTES` | How often to look for new commits on tracked branches (default 30; 0 = never). |
| `PORT` | Port to listen on (default 8080). |

```bash
python -m vibeagent serve        # or: docker build -t vibe . && docker run -p 8080:8080 --env-file .env -v vibe-data:/data vibe
```

#### Keeping data across restarts

On a host with no persistent disk (Render's free plan, for one), set `DATABASE_URL` to a Postgres
database. Everything the site needs to remember then lives there: accounts, tracked repositories,
API keys, and each repository's finished map. Clones are still throwaway. After a restart a
tracked repository is listed as ready straight away and its map is served from the database; the
repository is cloned again only when it is next refreshed. The Docker image installs the Postgres
driver (`psycopg`); for a manual install use `pip install ".[hosted]"`. At start-up the server
prints `storage backend: postgres` or `storage backend: sqlite`.

It serves plain HTTP and expects the host to put HTTPS in front of it, as hosting platforms do.
`render.yaml` describes the service for Render's free plan (Docker, a health check at `/healthz`).
The free plan has no persistent disk, so set `DATABASE_URL` there to keep accounts, repositories,
keys and maps across restarts; without it they are lost whenever the service restarts.
Session cookies are marked Secure when `VIBE_HOSTED_URL` starts with `https://`.

### API and MCP server

Programs and AI agents use the hosted site with a personal API key. Create one in the account
panel (click your name, then "Create API key"); it is shown once. A key acts as its owner: it can
read that person's maps and add, refresh and remove their repositories. Up to 5 keys per account,
120 requests a minute per key.

REST, under `/api/v1`:

```bash
KEY=vibe_...   SITE=https://your-site.example
curl -H "Authorization: Bearer $KEY" $SITE/api/v1/repos
curl -H "Authorization: Bearer $KEY" -d '{"url":"https://github.com/owner/name","branch":"main"}' $SITE/api/v1/repos
curl -H "Authorization: Bearer $KEY" $SITE/api/v1/repos/1/modules
curl -H "Authorization: Bearer $KEY" "$SITE/api/v1/repos/1/functions?q=discount+percentage"
curl -H "Authorization: Bearer $KEY" -X POST $SITE/api/v1/repos/1/refresh
curl -H "Authorization: Bearer $KEY" -X DELETE $SITE/api/v1/repos/1
```

The full list of endpoints is at the top of `vibeagent/api.py`.

MCP, at `/mcp` (Streamable HTTP, tools only). With Claude Code:

```bash
claude mcp add --transport http vibe-agent $SITE/mcp --header "Authorization: Bearer $KEY"
```

Tools: `list_repositories`, `get_architecture_map`, `get_module`, `find_function`,
`list_duplicates`, `add_repository`, `refresh_repository`, `remove_repository`. Read tools return
the same Markdown that `vibe` writes into a repository's `.vibe/` folder.

## Evaluation

`eval/` holds the suite for measuring whether the map helps a real coding agent: three conditions
(no map, map index only, full layer), three pinned repositories of different sizes, a task battery
with held-out tests, and a runner that calls Claude Code headlessly and records one row per run.
It is set up and smoke-tested; the experiment itself has not been run. See `eval/README.md`.
(`evals/` is the older scripted scaffold used to test the tooling offline.)

## Documentation

Both `vibe web` and the hosted site serve the user documentation at `/docs`: quickstarts, the map
format, keeping maps current, accounts, the REST API, the MCP server, a command reference,
self-hosting and known limits. The pages are Markdown files in `vibeagent/docs_pages/`; add a page
by writing the file and listing it in `NAV` in `vibeagent/docs.py`. Each page is also served as
Markdown at `/docs/<page>.md`, and `/llms.txt` lists them for AI agents.

`SUMMARY.md` describes what is built, what is still a stub, and how to run the evaluation.
`PLAN.md` is the design. This repository is mapped with its own tool; see `.vibe/`.

Python standard library only, with one exception: the hosted site needs `psycopg` when it is
pointed at Postgres. The `vibe` command and the local web page never need it. Python modules only,
for now.

Licensed under the MIT License; see `LICENSE`. The web page's background photo
(`vibeagent/background.webp`) is by Mike Wilson, from Unsplash
(https://unsplash.com/photos/rM7B4DheQc0), and is used under the Unsplash licence, not MIT.

---

# metaharness (earlier work, kept)

The repository also contains the first thing built here, which is separate from the map above.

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
