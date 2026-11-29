# The architecture map

The map is a set of plain files in a `.vibe/` folder at the root of a repository. People can read them, agents can read them, and they are committed with the code.

## The files

| File | What it is |
|---|---|
| `.vibe/MAP.md` | The index. One row per module: path, responsibility, dependencies. Read this first. |
| `.vibe/modules/<module>.md` | One file per module, with the detail described below. |
| `.vibe/FUNCTIONS.md` | Every function and method in the repository, private ones included. |
| `.vibe/DUPLICATES.md` | Functions that are structural copies or near copies of each other. |
| `.vibe/state.json` | The same facts in structured form, plus a fingerprint of each source file. Tools use it to update only what changed and to detect drift. |
| `.vibe/config.json` | Optional. `{"exclude": ["some/path"]}` leaves folders out of the map. |
| `README-AI.md` | At the repository root. Tells an AI agent how to use and update the map. |

A module is one Python source file, named by its import path: `shop/pricing.py` is the module `shop.pricing`.

## Inside a module file

Every module file has the same sections.

| Section | Contents | Where it comes from |
|---|---|---|
| Path and kind | File path, whether it is source, a package or a test, and its length | The file |
| Responsibility | What the module is for | The module's docstring, unless someone has written it by hand |
| Public interface | Functions, classes with their methods, and constants, each with its signature and a one-line description | The syntax tree |
| Depends on | Other modules in the repository, with the names used from each, then external packages | Import statements |
| Used by | Modules that import this one, with the names they use | Everyone else's imports |
| Tested by | Test modules that import this one | Everyone else's imports |
| Change history | The most recent commits: date, what changed, and why | `git log` |
| Notes | Decisions, constraints and warnings that the code does not show | Written by a person or an agent |

"Public" means listed in the module's `__all__`, or not starting with an underscore.

## What you can edit

Two sections are yours: **Responsibility** and **Notes**. Whatever you write there is kept across every update. Every other section is regenerated from the code and overwritten, so an edit there is lost and is reported as a problem by `vibe check`.

A module with no docstring is marked "Not documented" until someone writes its Responsibility.

## How it stays in step with the code

`state.json` records a fingerprint of every source file. An update compares fingerprints, re-reads only files that changed, and rewrites only the map files that differ. A check re-reads everything and reports each disagreement precisely, for example:

```text
DRIFT  shop.pricing: interface: `tax_on(subtotal)` is now `tax_on(subtotal, rate)`
```

See [Keeping maps current](/docs/keeping-maps-current).

## What the map cannot see

- **Dynamic imports.** A module loaded by name at run time shows no users.
- **Calls through a command line.** A test that runs a program as a subprocess is not listed as testing it.
- **Anything that is not Python.**

Where one of these hides a real relationship, say so in the module's Notes.

## Next steps

- [Function index and duplicates](/docs/functions-and-duplicates)
- [Agents working in a repository](/docs/agents-in-a-repo)
