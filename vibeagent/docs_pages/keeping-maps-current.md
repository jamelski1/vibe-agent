# Keeping maps current

A map is only useful while it is true. There are five ways to keep it that way, from fully manual to fully automatic. They are independent: use any, or several.

## Choosing

| Option | When the map is refreshed | Needs |
|---|---|---|
| `vibe update` | When you run it | Nothing |
| `vibe watch` | A few seconds after files change, while it runs | A terminal left open |
| Commit hook | On every `git commit`, into that same commit | Git |
| Background maintenance | Whenever files change, starting at login | Windows |
| GitHub Actions workflow | On every push, on GitHub | A GitHub repository |

On the hosted site none of this applies: the site refreshes tracked branches itself. See [Repositories and branches](/docs/repositories).

## Update by hand

```bash
vibe update path/to/repo
vibe check path/to/repo
```

`update` re-reads only the files that changed and reads only commits newer than the last update. `check` writes nothing; it lists each place the map and the code disagree and exits with status 1 if there are any, which makes it usable in scripts.

In the local web page, the **Maintenance** button runs the update and **Re-check** runs the check.

## Watch a repository

```bash
vibe watch path/to/repo
vibe watch repo-a repo-b --every 30
```

`watch` stays running. Every few seconds it compares each mapped file and the latest commit with what it last saw; once a change has been still for two seconds it runs the update and prints what it found. `--every 30` also runs it every 30 minutes regardless. It stops when you close it.

The local web page has the same thing as an **Auto-maintenance** switch, which works while that page's server is running.

## Refresh on every commit

```bash
vibe hook install path/to/repo
```

This installs a git `pre-commit` hook in that repository. Each commit refreshes the map and includes it, so the committed map never lags the committed code. The hook never blocks a commit, and it will not replace a pre-commit hook it did not write.

> **Note:** The hook maps the working tree, not only the staged files. With a partial commit, the map can describe changes you did not commit.

Remove it with `vibe hook remove path/to/repo`.

## Run in the background

```bash
vibe background add path/to/repo
vibe background on
```

A hidden process watches every repository on your watch list and starts when you log in. Turning it off (`vibe background off`) removes the start-up entry and stops the process within a few seconds. This is implemented for Windows only.

## Refresh on GitHub

```bash
vibe ci install path/to/repo
```

This writes a GitHub Actions workflow into the repository. After you commit and push that file, GitHub refreshes the map on every push and commits the result back to the branch.

Because the workflow adds a commit, pull before your next push. To avoid that, use check mode, which changes nothing and fails the run when the map is stale:

```bash
vibe ci install path/to/repo --mode check
```

## All of these from the page

In the local web page, **Settings** has switches for the commit hook, the GitHub workflow, background maintenance and its watch list.

## Next steps

- [Command reference](/docs/cli)
- [Agents working in a repository](/docs/agents-in-a-repo)
