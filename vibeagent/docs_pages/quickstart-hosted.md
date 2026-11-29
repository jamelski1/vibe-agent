# Quickstart: hosted site

Map a public GitHub repository in the browser in about a minute. Nothing to install.

## 1. Sign in

Open [the site]({{SITE}}/) and choose **Sign in with GitHub** or **Sign in with Google**.

Signing in only identifies you. The site gets no access to private repositories, cannot write to GitHub, and sees nothing of your Google data. Which buttons appear depends on how the site was set up. See [Accounts and sign-in](/docs/accounts).

## 2. Add a repository

Under **Your repositories** there are two ways to add one:

- **Pick from a list.** If you signed in with GitHub, or connected GitHub to a Google sign-in, choose a repository and then a branch from the two dropdowns and press **Add repository**.
- **Paste an address.** Type `https://github.com/owner/name` into the address box. To track a branch other than the default, fill in the Branch box or paste the branch address, `https://github.com/owner/name/tree/branch-name`.

The entry shows **fetching…** while the site clones the repository and builds the map, then **ready**. Small repositories take a few seconds.

> **Note:** Only public GitHub repositories can be added. The site reads Python files; it never runs them.

## 3. Read the map

Press **Open** on a ready repository. You get:

- **Summary tiles**: modules mapped, functions indexed, duplicates found.
- **Modules**: a folder tree. Select a file to see its responsibility, interface, dependencies, what uses it, what tests it, and its change history.
- **Find a function**: search every function by words in its name or description.
- **Duplicates**: functions that are copies or near copies of each other.

## 4. Keep it current

The site checks each tracked branch for new commits on a timer and rebuilds the map when the branch has moved. Press **Refresh** on a repository to do it immediately.

## Next steps

- [Repositories and branches](/docs/repositories): tracking several branches, refreshing, removing.
- [Connect an AI agent over MCP](/docs/mcp-server): let Claude Code or another agent read your maps.
- [REST API](/docs/rest-api): read the same data from a script.
