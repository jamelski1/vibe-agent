# Working in this repository

<!-- vibe:ai-pointer -->
> **AI agents:** read [`README-AI.md`](README-AI.md) before changing code in this repository. It explains how to use and update the architecture map in `.vibe/`.
<!-- /vibe:ai-pointer -->

This repository keeps an architecture map of itself in `.vibe/`. `README-AI.md` explains how to use
it; here the commands are `python -m vibeagent update .` and `python -m vibeagent check .`.

- `vibeagent/` is the architecture metadata layer (the `vibe` command). This is the project's focus.
- `metaharness/` is an earlier Meta-Harness search loop (the `mh` command). Keep it working; do not
  delete it.
- Run the tests with `python -m pytest -q`. They are offline and must stay that way: no API keys,
  no model calls. Model-shaped steps use clearly labelled scripted stand-ins.
- Standard library only. Ask before adding a dependency.
