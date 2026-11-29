"""vibe — generate, maintain and evaluate a repository's architecture map."""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

from . import functions, layer


def _report_build(rep: dict, verb: str) -> None:
    print(f"{verb} map for {rep['modules']} module(s): "
          f"{len(rep['reanalysed'])} analysed, {rep['reused']} unchanged and reused, "
          f"{rep['new_commits']} commit(s) read from git.")
    if not rep["git"]:
        print("note: not a git repository (or no commits); change history is empty.")
    for name, msgs in rep["changes"].items():
        for m in msgs:
            print(f"  {name}: {m}")
    for line in rep["new_duplicates"]:
        print(f"  NEW DUPLICATE: {line}. Reuse the existing function unless the copy is intended.")
    if rep["duplicates"]:
        print(f"{rep['duplicates']} duplicate function group(s) in total; see .vibe/DUPLICATES.md.")
    if rep["written"]:
        print(f"wrote {len(rep['written'])} file(s) in .vibe/: " + ", ".join(rep["written"][:12])
              + (" ..." if len(rep["written"]) > 12 else ""))
    else:
        print("map already up to date; nothing written.")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="vibe", description=__doc__)
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name, help_ in (("init", "scan the repository and write the full map to .vibe/"),
                        ("update", "refresh the map incrementally after files change"),
                        ("check", "report where the map disagrees with the code (exit 1 on drift)")):
        p = sub.add_parser(name, help=help_)
        p.add_argument("repo", nargs="?", default=".")
    p = sub.add_parser("find", help="search the function index for existing code")
    p.add_argument("repo")
    p.add_argument("words", nargs="+", help="words describing what the function does")
    p = sub.add_parser("watch", help="keep the map current: run maintenance when files change")
    p.add_argument("repos", nargs="+", help="one or more repositories that already have a map")
    p.add_argument("--interval", type=float, default=5.0, help="seconds between checks for changes (default 5)")
    p.add_argument("--every", type=float, default=0.0, metavar="MINUTES",
                   help="also run maintenance this often even if no change was seen")
    p = sub.add_parser("hook", help="git pre-commit hook that refreshes and stages the map on every commit")
    p.add_argument("action", choices=["install", "remove", "status"])
    p.add_argument("repo", nargs="?", default=".")
    p = sub.add_parser("background", help="background maintenance that starts at login (Windows)")
    p.add_argument("action", choices=["on", "off", "status", "add", "remove", "run"],
                   help="on/off: switch it; add/remove: change the watch list; run: what the login entry runs")
    p.add_argument("repo", nargs="?", default="")
    p = sub.add_parser("ci", help="GitHub Actions workflow that refreshes the map on every push")
    p.add_argument("action", choices=["install", "remove", "status"])
    p.add_argument("repo", nargs="?", default=".")
    p.add_argument("--mode", choices=["commit", "check"], default="commit",
                   help="commit: refresh and commit the map; check: fail the run when the map is stale")
    p.add_argument("--source", default=None, help="owner/name of the GitHub repo CI fetches vibe from")
    p.add_argument("--ref", default="", help="branch or tag of that repo")
    p.add_argument("--token-secret", default="",
                   help="only for a private source repo: name of the secret holding a token that can read it")
    sub.add_parser("serve", help="run the hosted, multi-user site with Google sign-in (configured by environment)")
    p = sub.add_parser("web", help="open the local web interface")
    p.add_argument("repo", nargs="?", default="", help="repository to open straight away")
    p.add_argument("--port", type=int, default=8765)
    p.add_argument("--no-open", action="store_true", help="do not open a browser window")
    p = sub.add_parser("eval", help="run a task with and without the map and compare")
    p.add_argument("task_dir", help="directory holding task.json and the fixture repo/")
    p.add_argument("--out", default="", help="where to keep workspaces and results (default: a temp dir)")
    p.add_argument("--agent-cmd", default="", help="shell command to use as the agent instead of the scripted stand-in")
    a = ap.parse_args(argv)

    if a.cmd == "serve":
        from . import hosted
        return hosted.main()
    if a.cmd == "ci":
        from . import ci
        return ci.main(a)
    if a.cmd in ("hook", "background"):
        from . import automation
        return automation.main(a)
    if a.cmd == "watch":
        from . import watch
        return watch.main(a.repos, a.interval, a.every)
    if a.cmd == "web":
        from . import web
        return web.main(a.repo, a.port, not a.no_open)
    if a.cmd == "eval":
        from . import evalkit
        return evalkit.main(Path(a.task_dir), a.out, a.agent_cmd)

    repo = Path(a.repo).resolve()
    if not repo.is_dir():
        raise SystemExit(f"not a directory: {repo}")
    if a.cmd == "find":
        state = layer.load_state(repo)
        if state is None or state.get("schema") != layer.SCHEMA:
            raise SystemExit(f"no current map in {repo / layer.VIBE}; run `vibe init` first")
        hits = functions.find(state["modules"], a.words)
        for h in hits:
            print(f"{functions.qualified(h, h['module'])}  [{h['path']}:{h['line']}]" + (f"\n    {h['doc']}" if h["doc"] else ""))
        if not hits:
            print("no function name, description or module matches those words.")
        return 0
    if a.cmd == "init":
        _report_build(layer.build(repo, incremental=False), "generated")
    elif a.cmd == "update":
        _report_build(layer.build(repo, incremental=True), "updated")
    else:
        res = layer.check(repo)
        for name, msg in res["drift"]:
            print(f"DRIFT  {name}: {msg}")
        for name, msg in res["notes"]:
            print(f"note   {name}: {msg}")
        if res["drift"]:
            print(f"{len(res['drift'])} disagreement(s) between map and code. Run `vibe update` to refresh.")
            return 1
        print("map agrees with the code." + (" Run `vibe update` to refresh the noted items." if res["notes"] else ""))
    return 0


if __name__ == "__main__":
    sys.exit(main())
