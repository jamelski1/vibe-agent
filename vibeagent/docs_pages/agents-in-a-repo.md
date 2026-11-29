# Agents working in a repository

When the map lives inside a repository, an AI coding agent working on a checkout reads it straight from disk. No site, key or connection is involved, and it works on private and unpushed code.

## How an agent finds the map

`vibe init` writes `README-AI.md` at the root of the repository. It is the README for AI agents, alongside `README.md` for people, and it tells an agent how to consult the map before a change and how to update it afterwards.

Agents do not all open the same file on their own, so `vibe init` also adds a one-line pointer to `README-AI.md`:

- under the title of `README.md`;
- in `CLAUDE.md` and `AGENTS.md`, if the repository already has them. It never creates those files.

Running `vibe init` again refreshes the pointer in place. If you delete a pointer on purpose, `vibe update` leaves it deleted.

## What the agent is told to do

**Before changing anything**

1. Read `.vibe/MAP.md` for the list of modules.
2. Read the module files for the modules the task touches.
3. Use them to decide which source files to open: the interface often makes opening a module unnecessary, "Used by" names the callers to update, and "Tested by" names the tests to run.
4. Open only the source files it now knows it needs.

**Before writing a new function**

Search `.vibe/FUNCTIONS.md`, or run `vibe find`, for one that already does the job.

**After changing code**

1. Run `vibe update .` and read what it reports. An interface or dependency change that was not intended is a sign the edit went further than planned, and a `NEW DUPLICATE` line means an existing function should have been reused.
2. Record anything the code does not say under **Notes** in the module's map file.
3. Run `vibe check .` and make sure it reports no drift.
4. Commit the `.vibe/` changes with the code change.

## Making it reliable

An instruction file is advice; an agent can skip the last step. To make sure the map is updated anyway, add one of the automatic options from [Keeping maps current](/docs/keeping-maps-current). The commit hook is the simplest: every commit carries a current map whether or not the agent ran the update.

## Local map or hosted site?

| | Local `.vibe/` folder | Hosted site over MCP |
|---|---|---|
| Sees unpushed changes | Yes | No |
| Private repositories | Yes | No |
| Needs a key or connection | No | Yes |
| Agent reads | Files in the checkout | Tools on the site |
| Best for | An agent editing code in a checkout | An agent that has no checkout, or works across several repositories |

## Next steps

- [The architecture map](/docs/architecture-map)
- [MCP server](/docs/mcp-server)
