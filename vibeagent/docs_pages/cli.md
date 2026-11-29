# Command reference

Every `vibe` command. Where the command is not installed, `python -m vibeagent` takes the same arguments. A repository argument that is left out means the current folder.

## Map commands

| Command | What it does |
|---|---|
| `vibe init [repo]` | Scan the repository and write the full map to `.vibe/`, plus `README-AI.md` and the pointers to it |
| `vibe update [repo]` | Refresh the map after changes, re-reading only what changed |
| `vibe check [repo]` | Report where the map disagrees with the code. Writes nothing. Exits 1 if there is drift |
| `vibe find <repo> <words...>` | Search the function index |

```bash
vibe init .
vibe update .
vibe check .
vibe find . reserve stock
```

## Staying current

| Command | What it does |
|---|---|
| `vibe watch <repo...>` | Stay running and refresh the map when files change |
| `vibe hook install [repo]` | Install a git pre-commit hook that refreshes and stages the map |
| `vibe hook remove [repo]` | Remove that hook |
| `vibe hook status [repo]` | Print `installed`, `absent`, `foreign` or `no-git` |
| `vibe background on` | Watch the watch list in the background, starting at login (Windows) |
| `vibe background off` | Stop it and remove the start-up entry |
| `vibe background status` | Show whether it is on and what it watches |
| `vibe background add <repo>` | Put a repository on the watch list |
| `vibe background remove <repo>` | Take it off |
| `vibe ci install [repo]` | Write a GitHub Actions workflow that refreshes the map on every push |
| `vibe ci remove [repo]` | Remove that workflow file |
| `vibe ci status [repo]` | Print `commit`, `check`, `absent` or `foreign` |

Options for `vibe watch`:

| Option | Meaning |
|---|---|
| `--interval SECONDS` | How often to look for changes. Default 5 |
| `--every MINUTES` | Also run on a timer, whether or not a change was seen |

Options for `vibe ci install`:

| Option | Meaning |
|---|---|
| `--mode commit` | Refresh the map and commit it. The default |
| `--mode check` | Change nothing; fail the run when the map is stale |
| `--source owner/name` | The GitHub repository the workflow fetches Vibe Agent from |
| `--ref BRANCH` | Branch or tag of that repository |
| `--token-secret NAME` | Only when the source repository is private: the secret holding a token that can read it |

## Interfaces

| Command | What it does |
|---|---|
| `vibe web [repo]` | Open the local web page, on this computer only |
| `vibe serve` | Run the hosted, multi-user site. Configured by environment variables; see [Self-hosting](/docs/self-hosting) |

Options for `vibe web`:

| Option | Meaning |
|---|---|
| `--port PORT` | Port to use. Default 8765 |
| `--no-open` | Do not open a browser window |

## Evaluation

| Command | What it does |
|---|---|
| `vibe eval <task dir>` | Run one modification task twice, with and without the map, and record tokens read, whether the task succeeded and whether tests pass |

The bundled task uses a scripted stand-in for an agent, so its numbers show that the measurement works and say nothing about a real agent. `--agent-cmd` runs a real one.

## Files a command writes

| Command | Writes |
|---|---|
| `init` | `.vibe/`, `README-AI.md`, pointer lines in `README.md`, `CLAUDE.md`, `AGENTS.md` where those exist |
| `update` | `.vibe/` and `README-AI.md` |
| `hook install` | `.git/hooks/pre-commit` |
| `ci install` | `.github/workflows/vibe-map.yml` |
| `background on`, `add` | Settings in `~/.vibe-agent`, and a start-up entry for your account |
| `check`, `find` | Nothing |

## Next steps

- [Keeping maps current](/docs/keeping-maps-current)
- [Self-hosting](/docs/self-hosting)
