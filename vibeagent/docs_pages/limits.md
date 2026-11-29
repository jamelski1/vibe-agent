# Limits and known gaps

What Vibe Agent does not do yet, so you know before you rely on it.

## What gets mapped

- **Python only.** Files in other languages, and non-code files, are not in the map. A repository with no Python produces an empty map.
- **Static analysis only.** The map is built by reading code, not running it. Modules loaded by name at run time, plugin registries and calls made through a command line are invisible to it.
- **One file is one module.** There is no grouping into larger components or layers.
- **Responsibility comes from the docstring.** A module without one is marked "Not documented" until a person or an agent writes the line. Nothing drafts it for you.
- **Renames are not followed.** A moved file starts a fresh change history.

## Finding existing code

- **Search sees names and docstrings only.** An undocumented function with a vague name is hard to find.
- **Duplicates are structural.** Copies and edited copies are found. Two different implementations of the same behaviour are not.

## The hosted site

- **Public GitHub repositories only.** The site has no access to private repositories.
- **Read-only towards GitHub.** It cannot commit a map into your repository. Use the commit hook or the GitHub Actions workflow for that; see [Keeping maps current](/docs/keeping-maps-current).
- **Pushed code only.** The site sees what is on GitHub, as of the last refresh.
- **One map per repository.** A refresh replaces the previous map. There is no history of maps and no comparison between commits.
- **Refresh by timer.** Branches are checked on a timer, not at the moment of a push. On a host that sleeps when idle, the timer does not run while it sleeps.

| Limit | Value |
|---|---|
| Tracked repositories per account | 10 |
| Repository size | 300 MB |
| Time to fetch a repository | 3 minutes |
| Repositories and branches listed in the dropdowns | The first 100 |
| API keys per account | 5 |
| API requests per key | 120 a minute |

## Accounts

- **GitHub and Google accounts are separate** and cannot be merged. A Google account can connect a GitHub username for the dropdowns, and that is all the connection does.
- **API keys are all-or-nothing.** A key can do everything you can do on the site. There are no read-only keys.

## Agents

- **The MCP server uses API keys.** Clients that can only connect through MCP's own sign-in flow cannot use it.
- **An agent can skip the update.** `README-AI.md` asks agents to update the map after a change, but nothing forces them to. The commit hook closes that gap.

## Does the map save an agent work?

That has not been measured with a real agent. The repository includes an evaluation that runs the same task with and without the map, but so far it has only been run with a scripted stand-in on a very small project, where reading the map cost more than searching the source directly. Whether a map pays for itself on a larger codebase is an open question.

## Next steps

- [Introduction](/docs/introduction)
- [Self-hosting](/docs/self-hosting)
