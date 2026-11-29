# Function index and duplicates

Two parts of the map exist to stop the same code being written twice: an index of every function, and a report of functions that are already copies of each other.

## The function index

`.vibe/FUNCTIONS.md` lists every function and method in the repository, grouped by module, with its signature, its line number and the first line of its docstring. Private helpers are included, because those are the ones most often rewritten by someone who did not know they existed.

## Searching it

Before writing a new function, search for one that already does the job.

On your machine:

```bash
vibe find path/to/repo discount percentage
```

```text
shop.pricing.apply_discount(amount, percent)  [shop/pricing.py:11]
    Reduce an amount by a percentage between 0 and 100.
```

On the hosted site, use the **Find a function** tab. From an agent, use the `find_function` tool, or `GET /api/v1/repos/{id}/functions?q=` from a script.

The search matches words in function names, descriptions and module names. Names are split at underscores and capital letters, and close forms match each other, so `discounts` finds `discount`.

> **Note:** Search only sees names and docstrings. A function with a vague name and no docstring will not be found, so try a synonym or two before concluding nothing exists.

## Duplicates

`.vibe/DUPLICATES.md` lists two kinds of match between functions in source modules.

| Kind | Meaning |
|---|---|
| Identical structure | The same code once the docstring is dropped and local variable names are ignored. Renaming a copied function and its variables does not hide it. |
| Similar | At least 80% alike by structure, ignoring literal values. Catches a copy that was lightly edited. |

Functions that are very short are skipped, since trivial functions resemble each other by chance. Test modules are left out.

## When a change adds a duplicate

`vibe update` reports a duplicate at the moment it appears:

```text
NEW DUPLICATE: `shop.reports:summarise` and `shop.stats:tally` have identical structure.
Reuse the existing function unless the copy is intended.
```

`vibe check` mentions existing duplicates without failing on them.

## What it does not catch

Duplicate detection compares structure, not behaviour. Two functions that do the same thing in different ways, such as two hand-written sorting routines, look unrelated and are not reported.

## Next steps

- [Keeping maps current](/docs/keeping-maps-current)
- [MCP server](/docs/mcp-server): the `find_function` and `list_duplicates` tools.
