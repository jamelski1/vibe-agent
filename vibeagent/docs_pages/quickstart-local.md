# Quickstart: your own machine

Install the `vibe` command, map a local repository, and browse the result. This works on private and unpushed code, and nothing leaves your computer.

## Requirements

- Python 3.10 or newer.
- Git, for change history. Without it the map is still built, with an empty history.

## 1. Install

Vibe Agent is installed from its repository:

```bash
git clone https://github.com/jamelski1/vibe-agent
cd vibe-agent
git checkout metadata-layer
pip install -e .
```

That gives you the `vibe` command. It needs nothing beyond the Python standard library. Without installing, `python -m vibeagent` does the same from inside the clone.

## 2. Generate the map

```bash
vibe init path/to/your/repo
```

This writes three things into the repository:

- a `.vibe/` folder holding the map;
- `README-AI.md`, instructions for AI agents on using the map;
- a one-line pointer to `README-AI.md` under the title of `README.md`, and of `CLAUDE.md` and `AGENTS.md` if the repository already has them.

Nothing else is changed. Commit these files with the code so the map travels with the repository.

## 3. Look at it

Open `.vibe/MAP.md` in any editor, or browse it:

```bash
vibe web path/to/your/repo
```

That opens a page at `http://127.0.0.1:8765/` showing modules, function search, duplicates, and where the map disagrees with the code. The page is served from your machine and answers only on your machine.

## 4. After you change code

```bash
vibe update path/to/your/repo    # refresh only what changed
vibe check path/to/your/repo     # report any disagreement; exits 1 if there is one
```

`update` re-reads only the files that changed and prints what it found, including any function you just wrote that duplicates an existing one.

## Next steps

- [The architecture map](/docs/architecture-map): what each file and section means.
- [Keeping maps current](/docs/keeping-maps-current): do the update automatically.
- [Command reference](/docs/cli)
