"""Server-side maintenance: a GitHub Actions workflow that keeps a repository's map current.

`vibe ci install <repo>` writes `.github/workflows/vibe-map.yml` into the target repository. Once
that file is pushed, GitHub runs it on every push. Two modes:

    commit   refresh the map and commit it back to the branch (the default)
    check    change nothing; fail the run when the map disagrees with the code

The workflow needs the vibe tool itself. When the target repository is this project, the tool is
already in the checkout. Otherwise the workflow checks this project out beside the code, from the
GitHub repository and branch given as `source` and `ref`; if that repository is private, the
target needs a secret holding a token that can read it.
"""
from __future__ import annotations

import re
from pathlib import Path

from . import layer, scan

WORKFLOW = ".github/workflows/vibe-map.yml"
MARK = "# vibe-agent: generated workflow"
TOOL_DIR = ".vibe-agent-tool"
PYTHON_VERSION = "3.11"

# The shell each step runs. Kept as constants so the tests can execute exactly what CI will.
UPDATE_SCRIPT = ("if [ -f .vibe/state.json ]; then python -m vibeagent update .; "
                 "else python -m vibeagent init .; fi\n"
                 "python -m vibeagent check .")
CHECK_SCRIPT = "python -m vibeagent check ."
COMMIT_SCRIPT = ('git config user.name "github-actions[bot]"\n'
                 'git config user.email "41898282+github-actions[bot]@users.noreply.github.com"\n'
                 f"git add -- {layer.VIBE} {layer.AI_README}\n"
                 "if git diff --cached --quiet; then\n"
                 '  echo "The map is already current; nothing to commit."\n'
                 "else\n"
                 '  git commit -m "Update architecture map [skip ci]"\n'
                 "  git push\n"
                 "fi")


def _indent(script: str, by: int) -> str:
    return "\n".join(" " * by + line for line in script.splitlines())


def origin_repo(repo: Path) -> str:
    """`owner/name` of a checkout's GitHub origin, or '' if it has none."""
    url = (scan.git(repo, "remote", "get-url", "origin") or "").strip()
    m = re.search(r"github\.com[:/]([^/\s]+/[^/\s]+?)(?:\.git)?/?$", url)
    return m.group(1) if m else ""


def is_tool_repo(repo: Path) -> bool:
    """True when the target already contains the vibe tool, so CI needs no second checkout."""
    return (Path(repo) / "vibeagent" / "__main__.py").is_file()


def workflow(mode: str = "commit", source: str = "", ref: str = "", token_secret: str = "") -> str:
    """The workflow file's text. `source` empty means the tool is in the target repository."""
    if mode not in ("commit", "check"):
        raise ValueError("mode must be 'commit' or 'check'")
    for value, what in ((source, "source"), (ref, "ref"), (token_secret, "token secret")):
        if value and not re.fullmatch(r"[A-Za-z0-9_.\-/]+", value):
            raise ValueError(f"{what} contains characters that are not allowed: {value!r}")
    env = f"\n        env:\n          PYTHONPATH: {TOOL_DIR}" if source else ""
    L = [MARK,
         f"# Written by `vibe ci install` (mode: {mode}). Remove with `vibe ci remove`.",
         "name: Vibe map",
         "on:",
         "  push:",
         "    paths-ignore:",
         f"      - '{layer.VIBE}/**'",
         f"      - '{layer.AI_README}'",
         "  workflow_dispatch:",
         "permissions:",
         f"  contents: {'write' if mode == 'commit' else 'read'}",
         "concurrency:",
         "  group: vibe-map-${{ github.ref }}",
         "  cancel-in-progress: true",
         "jobs:",
         "  map:",
         "    runs-on: ubuntu-latest",
         "    steps:",
         "      - uses: actions/checkout@v4",
         "        with:",
         "          fetch-depth: 0  # full history, for each module's change history",
         "      - uses: actions/setup-python@v5",
         "        with:",
         f"          python-version: '{PYTHON_VERSION}'"]
    if source:
        L += ["      - name: Get the vibe tool",
              "        uses: actions/checkout@v4",
              "        with:",
              f"          repository: {source}",
              f"          path: {TOOL_DIR}"]
        if ref:
            L.append(f"          ref: {ref}")
        if token_secret:
            L.append(f"          token: ${{{{ secrets.{token_secret} }}}}")
    if mode == "commit":
        L += [f"      - name: Refresh the map{env}", "        run: |", _indent(UPDATE_SCRIPT, 10),
              "      - name: Commit the map if it changed", "        run: |", _indent(COMMIT_SCRIPT, 10)]
    else:
        L += [f"      - name: Check the map against the code{env}", "        run: |", _indent(CHECK_SCRIPT, 10)]
    return "\n".join(L) + "\n"


def status(repo: Path) -> str:
    """'absent', 'commit', 'check', or 'foreign' (a file of that name vibe did not write)."""
    try:
        text = (Path(repo) / WORKFLOW).read_text(encoding="utf-8", errors="replace")
    except OSError:
        return "absent"
    if MARK not in text:
        return "foreign"
    return "check" if "(mode: check)" in text else "commit"


def install(repo: Path, mode: str = "commit", source: str | None = None, ref: str = "",
            token_secret: str = "VIBE_AGENT_TOKEN") -> dict:
    """Write the workflow into `repo`. Returns what was written and what the user still has to do."""
    repo = Path(repo).resolve()
    if status(repo) == "foreign":
        raise RuntimeError(f"{WORKFLOW} already exists and was not written by vibe; it was left alone.")
    if is_tool_repo(repo):
        source, ref, token_secret = "", "", ""
    else:
        here = Path(__file__).resolve().parent.parent
        source = source if source is not None else origin_repo(here)
        ref = ref or (scan.git(here, "branch", "--show-current") or "").strip()
        if not source:
            raise RuntimeError("Cannot tell where CI should fetch the vibe tool from: this checkout has no GitHub "
                               "origin. Pass --source owner/name.")
    path = repo / WORKFLOW
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write(workflow(mode, source, ref, token_secret))
    todo = [f"Commit and push {WORKFLOW}; GitHub runs it on every push from then on."]
    if source and token_secret:
        todo.append(f"If {source} is private, add a repository secret named {token_secret} holding a token "
                    f"that can read it (Settings > Secrets and variables > Actions). If it is public, "
                    f"reinstall with --token-secret \"\" instead.")
    if mode == "commit":
        todo.append("Each push is followed by a commit from the workflow when the map changed, so pull "
                    "before your next push.")
    return {"path": str(path), "mode": mode, "source": source or "(this repository)", "ref": ref, "todo": todo}


def remove(repo: Path) -> str:
    repo = Path(repo).resolve()
    state = status(repo)
    if state == "foreign":
        raise RuntimeError(f"{WORKFLOW} was not written by vibe; it was left alone.")
    if state != "absent":
        (repo / WORKFLOW).unlink()
    return status(repo)


def main(args) -> int:
    repo = Path(args.repo).resolve()
    try:
        if args.action == "status":
            print(status(repo))
        elif args.action == "remove":
            remove(repo)
            print(f"removed {WORKFLOW}. Commit and push the removal to stop the runs.")
        else:
            info = install(repo, args.mode, args.source, args.ref, args.token_secret)
            print(f"wrote {info['path']} (mode: {info['mode']}, tool from: {info['source']}"
                  + (f" @ {info['ref']}" if info["ref"] else "") + ")")
            for n, step in enumerate(info["todo"], 1):
                print(f"  {n}. {step}")
    except (RuntimeError, ValueError) as e:
        raise SystemExit(str(e))
    return 0
