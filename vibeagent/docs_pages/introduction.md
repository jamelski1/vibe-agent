# Introduction

Vibe Agent writes down the architecture of a codebase in a form AI coding agents can read, and keeps that description true as the code changes.

## The problem it solves

An AI coding agent starts every session knowing nothing about your repository. Before it can change anything safely it has to work out which module does what, who calls whom, and which tests cover what, by opening source files one after another. It does that again next session, and so does every other agent you use. Each of them may reach a slightly different picture.

Vibe Agent replaces that repeated exploration with one persistent description that all of them consult first: the **architecture map**.

## What the map contains

For every module in the repository, the map records:

- **Responsibility**: one or two sentences on what the module is for.
- **Public interface**: its functions, classes and constants, with signatures.
- **Dependencies**: the modules it imports, and which names it uses from each.
- **Used by** and **tested by**: the reverse of that, so the callers of a function are known before it is changed.
- **Change history**: recent commits to the module, with what changed, when, and why.

It also lists every function in the repository in one searchable index, and flags functions that are copies of each other. See [The architecture map](/docs/architecture-map).

## How it is built

Vibe Agent reads the repository; it never runs it. Three sources go in:

1. The file layout.
2. Each Python file's syntax tree, for interfaces and imports.
3. Git history, for what changed and why.

No language model is involved in building the map, so the same code always produces the same map.

## Two ways to use it

| | Hosted site | Your own machine |
|---|---|---|
| What you do | Sign in and add a public GitHub repository | Install the `vibe` command and point it at a folder |
| Where the map lives | On the site, read in the browser, through the API or by an AI agent over MCP | In a `.vibe/` folder inside the repository, committed with the code |
| Works with | Public GitHub repositories | Any local repository, including private and unpushed code |
| Start here | [Quickstart: hosted site](/docs/quickstart-hosted) | [Quickstart: your own machine](/docs/quickstart-local) |

The two can be combined: a repository that already carries a committed `.vibe/` folder is read by the site as it is.

> **Note:** Vibe Agent maps Python code only for now. Other languages in a repository are ignored. See [Limits and known gaps](/docs/limits).

## Next steps

- [Quickstart: hosted site](/docs/quickstart-hosted)
- [Quickstart: your own machine](/docs/quickstart-local)
- [Connect an AI agent over MCP](/docs/mcp-server)
