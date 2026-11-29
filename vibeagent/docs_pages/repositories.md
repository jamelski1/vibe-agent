# Repositories and branches

On the hosted site you track repositories. Each tracked repository is one branch of one public GitHub repository, with its own map.

## Add a repository

**From the dropdowns.** If your account has a GitHub username (you signed in with GitHub, or connected it), choose a repository, then a branch, and press **Add repository**. The default branch is marked. The lists show your public repositories, most recently pushed first.

**By address.** Paste `https://github.com/owner/name`. This works for any public repository, including ones you do not own.

## Track a specific branch

Leave the Branch box empty to track the repository's default branch. To track another:

- type its name in the Branch box, or
- paste GitHub's own address for the branch: `https://github.com/owner/name/tree/branch-name`.

You can add the same repository more than once, on different branches. Each appears as its own entry and gets its own map.

> **Note:** A pasted address is read literally: everything after `/tree/` is taken as the branch name. If the address also points into a folder, use the Branch box instead.

## What an entry shows

| Shown | Meaning |
|---|---|
| `owner/name` | The repository |
| `branch @ 1a2b3c4` | The tracked branch and the commit the map was built from |
| **fetching…** | The site is cloning the repository and building the map |
| **ready** | The map can be opened |
| **failed** | Something went wrong; the reason is shown under the entry |

Common reasons for a failure: the address is wrong, the repository is private, the branch does not exist, or the repository is larger than the 300 MB limit.

## Refresh

The site checks each tracked branch for new commits on a timer, every 30 minutes unless the site's owner changed it, and rebuilds the map when the branch has moved. **Refresh** does it at once.

The map always describes one specific commit, the one shown next to the branch name. Commits you have not pushed are not on GitHub, so the site cannot see them.

## Remove

**Remove** asks for a second click, then stops tracking the repository and deletes the site's copy of it. Nothing on GitHub changes.

## Limits

- 10 tracked repositories per account.
- Public repositories only.
- 300 MB per repository, and three minutes to fetch it.
- Python code only.

## Next steps

- [MCP server](/docs/mcp-server): let an agent add, refresh and read repositories.
- [REST API](/docs/rest-api)
