# Working in this repository

This repository keeps an architecture map of itself in `.vibe/`. Before changing code, read
`.vibe/AGENTS.md` and follow it: consult `.vibe/MAP.md` and the relevant module files first, and run
`python -m vibeagent update .` then `python -m vibeagent check .` after your change.

- `vibeagent/` is the architecture metadata layer (the `vibe` command). This is the project's focus.
- `metaharness/` is an earlier Meta-Harness search loop (the `mh` command). Keep it working; do not
  delete it.
- Run the tests with `python -m pytest -q`. They are offline and must stay that way: no API keys,
  no model calls. Model-shaped steps use clearly labelled scripted stand-ins.
- Standard library only. Ask before adding a dependency.
