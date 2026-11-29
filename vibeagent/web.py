"""Local web interface: point vibe at a repository, build its map, and browse the result.

`vibe web` serves one page on 127.0.0.1. The page talks to a small JSON API in this module, and
every API function is a thin wrapper over `layer`, `functions` and `scan`.

The server can write into any directory the user names, so it is locked down to the local user:
it binds to loopback only, rejects requests whose Host header is not a loopback name (DNS
rebinding), and requires a random per-run token on every API call (cross-site requests).
"""
from __future__ import annotations

import json
import secrets
import threading
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from . import __version__, automation, ci, docs, functions, history, layer, scan, watch

PAGE = Path(__file__).with_name("web.html")
BACKGROUND = Path(__file__).with_name("background.webp")  # photo credit: see README
LOOPBACK = {"127.0.0.1", "localhost", "[::1]"}
_watchers: dict[str, tuple[watch.Watcher, threading.Event]] = {}  # repo path -> background watcher


class ApiError(Exception):
    """A problem to show the user, with the HTTP status to send."""

    def __init__(self, message: str, status: int = 400):
        super().__init__(message)
        self.status = status


def _repo(path: str) -> Path:
    if not path or not path.strip():
        raise ApiError("Enter the path of a repository.")
    p = Path(path.strip().strip('"')).expanduser()
    if not p.is_dir():
        raise ApiError(f"Not a folder on this computer: {p}")
    return p.resolve()


def _state(repo: Path) -> dict:
    state = layer.load_state(repo)
    if state is None or state.get("schema") != layer.SCHEMA:
        raise ApiError("This repository has no current map. Generate one first.", 409)
    return state


# ---------------------------------------------------------------- API functions

def status(path: str) -> dict:
    """What the page needs to describe a repository: is it mapped, and does the map still hold."""
    repo = _repo(path)
    state = layer.load_state(repo)
    out = {"repo": str(repo), "name": repo.name, "git": history.head(repo) is not None,
           "python_files": len(scan.list_sources(repo, layer._exclude(repo))),
           "has_map": False, "outdated_map": state is not None and state.get("schema") != layer.SCHEMA}
    w = _watchers.get(str(repo))
    out["watching"] = w is not None
    out["runs"] = w[0].runs[-5:] if w else []
    if state is None or out["outdated_map"]:
        return out
    res = layer.check(repo)
    mods = state["modules"]
    dups = state.get("duplicates", {"identical": [], "similar": []})
    out.update(has_map=True, modules=len(mods),
               source_modules=sum(1 for r in mods.values() if r["kind"] != "test"),
               functions=sum(len(r.get("functions", [])) for r in mods.values() if r["kind"] != "test"),
               duplicates=len(dups["identical"]) + len(dups["similar"]),
               drift=[{"module": m, "message": t} for m, t in res["drift"]],
               notes=[{"module": m, "message": t} for m, t in res["notes"]])
    return out


def build(path: str, incremental: bool) -> dict:
    """Generate (or update) the map and return the build report."""
    repo = _repo(path)
    with watch.LOCK:
        try:
            rep = layer.build(repo, incremental=incremental)
        except SystemExit as e:  # layer reports "no map yet" this way for the CLI
            raise ApiError(str(e), 409) from None
    return rep


def set_watching(path: str, on: bool) -> dict:
    """Switch background auto-maintenance for a repository on or off."""
    repo = _repo(path)
    key = str(repo)
    if on and key not in _watchers:
        _state(repo)  # refuse to watch a repository that has no map yet
        stop = threading.Event()
        w = watch.Watcher(repo)
        threading.Thread(target=w.run, args=(stop,), daemon=True).start()
        _watchers[key] = (w, stop)
    elif not on and key in _watchers:
        _watchers.pop(key)[1].set()
    return {"watching": key in _watchers}


def stop_watchers() -> None:
    for key in list(_watchers):
        _watchers.pop(key)[1].set()


def settings(path: str = "") -> dict:
    """Always-on maintenance settings: the background watcher, and the open repository's options."""
    cfg, st = automation.load_config(), automation.status()
    runs = st.get("last_runs", {})
    out = {"startup_supported": automation.startup_supported(),
           "background": {"enabled": cfg["background"], "running": st["running"],
                          "starts_at_login": automation.startup_registered(),
                          "interval": cfg["interval"], "every_minutes": cfg["every_minutes"],
                          "repos": [{"path": p, "exists": Path(p).is_dir(), "last_run": runs.get(p)} for p in cfg["watch"]],
                          "log": str(automation.home() / "watch.log")},
           "repo": None}
    if path.strip():
        repo = _repo(path)
        state = layer.load_state(repo)
        out["repo"] = {"path": str(repo), "name": repo.name,
                       "has_map": state is not None and state.get("schema") == layer.SCHEMA,
                       "watched": str(repo) in cfg["watch"], "hook": automation.hook_status(repo),
                       "ci": ci.status(repo)}
    return out


def change_settings(body: dict) -> dict:
    """Apply any of: background (bool), interval, every_minutes, watch {repo, on}, hook {repo, on}."""
    try:
        if "interval" in body or "every_minutes" in body:
            cfg = automation.load_config()
            for key in ("interval", "every_minutes"):
                if key in body:
                    cfg[key] = float(body[key])
            automation.save_config(cfg)
        for key, apply in (("watch", automation.set_watched), ("hook", automation.set_hook)):
            if isinstance(body.get(key), dict):
                repo = _repo(str(body[key].get("repo", "")))
                if body[key].get("on"):
                    _state(repo)  # both options need a map to maintain
                apply(repo, bool(body[key].get("on")))
        notes = []
        if isinstance(body.get("ci"), dict):
            repo = _repo(str(body["ci"].get("repo", "")))
            if body["ci"].get("on"):
                notes = ci.install(repo, mode=str(body["ci"].get("mode") or "commit"))["todo"]
            else:
                ci.remove(repo)
                notes = [f"Commit and push the removal of {ci.WORKFLOW} to stop the runs on GitHub."]
        if "background" in body:
            automation.set_background(bool(body["background"]))
    except (RuntimeError, OSError) as e:
        raise ApiError(str(e)) from None
    except (TypeError, ValueError):
        raise ApiError("Intervals must be numbers.") from None
    out = settings(str(body.get("repo", "")))
    out["ci_notes"] = notes
    return out


def modules(path: str) -> dict:
    repo = _repo(path)
    mods = _state(repo)["modules"]
    used = layer.cross_refs(mods)
    rows = [{"name": n, "path": r["path"], "kind": r["kind"], "lines": r["lines"],
             "responsibility": "" if r["responsibility"] == layer.NO_DOC else r["responsibility"],
             "depends_on": list(r["depends_on"]), "used_by": sorted(used[n]),
             "functions": len(r.get("functions", [])), "commits": r["provenance"]["commits"]}
            for n, r in sorted(mods.items())]
    return {"modules": rows}


def module(path: str, name: str) -> dict:
    repo = _repo(path)
    mods = _state(repo)["modules"]
    if name not in mods:  # also keeps `name` from ever being used as a path it should not be
        raise ApiError(f"No module named {name} in the map.", 404)
    rec, used = mods[name], layer.cross_refs(mods)[name]
    notes = layer._sections(layer._read(repo / layer.VIBE / "modules" / f"{name}.md")).get("Notes", "")
    return {"name": name, "path": rec["path"], "kind": rec["kind"], "lines": rec["lines"],
            "responsibility": "" if rec["responsibility"] == layer.NO_DOC else rec["responsibility"],
            "responsibility_source": rec.get("responsibility_source", ""),
            "parse_error": rec.get("parse_error", ""),
            "interface": rec["interface"], "functions": [
                {"name": f["name"], "signature": functions.qualified(f), "line": f["line"], "doc": f["doc"]}
                for f in rec.get("functions", [])],
            "depends_on": [{"module": m, "names": n} for m, n in rec["depends_on"].items()],
            "external": rec["external"],
            "used_by": [{"module": m, "names": n} for m, n in sorted(used.items()) if mods[m]["kind"] != "test"],
            "tested_by": [{"module": m, "names": n} for m, n in sorted(used.items()) if mods[m]["kind"] == "test"],
            "history": rec["provenance"],
            "notes": "" if notes == layer.NOTES_PLACEHOLDER else notes}


def find(path: str, query: str) -> dict:
    mods = _state(_repo(path))["modules"]
    hits = functions.find(mods, query.split(), limit=40)
    return {"hits": [{"module": h["module"], "signature": functions.qualified(h), "path": h["path"],
                      "line": h["line"], "doc": h["doc"], "matched": h["matched"]} for h in hits]}


def duplicates(path: str) -> dict:
    state = _state(_repo(path))
    mods, dups = state["modules"], state.get("duplicates", {"identical": [], "similar": []})

    def where(fid: str) -> dict:
        mod, fn = fid.split(":", 1)
        f = next((f for f in mods[mod].get("functions", []) if f["name"] == fn), {})
        return {"module": mod, "function": fn, "path": mods[mod]["path"], "line": f.get("line", 0)}

    return {"identical": [[where(f) for f in group] for group in dups["identical"]],
            "similar": [{"a": where(a), "b": where(b), "score": s} for a, b, s in dups["similar"]]}


def browse(path: str) -> dict:
    """Sub-folders of `path` (the home folder when empty), marking git repos and mapped repos."""
    here = _repo(path) if path.strip() else Path.home()
    dirs = []
    try:
        entries = sorted(here.iterdir(), key=lambda p: p.name.lower())
    except OSError as e:
        raise ApiError(f"Cannot read {here}: {e.strerror or e}") from None
    for p in entries:
        try:
            if not p.is_dir() or p.name.startswith((".", "$")) or p.name in scan.SKIP_DIRS:
                continue
            dirs.append({"name": p.name, "path": str(p), "git": (p / ".git").exists(),
                         "mapped": (p / layer.VIBE / "state.json").is_file()})
        except OSError:
            continue  # unreadable entry
    return {"path": str(here), "parent": str(here.parent) if here.parent != here else "",
            "git": (here / ".git").exists(), "dirs": dirs}


GET = {"/api/status": lambda q: status(q("repo")),
       "/api/modules": lambda q: modules(q("repo")),
       "/api/module": lambda q: module(q("repo"), q("name")),
       "/api/find": lambda q: find(q("repo"), q("q")),
       "/api/duplicates": lambda q: duplicates(q("repo")),
       "/api/browse": lambda q: browse(q("path")),
       "/api/settings": lambda q: settings(q("repo"))}
POST = {"/api/init": lambda b: build(b.get("repo", ""), incremental=False),
        "/api/update": lambda b: build(b.get("repo", ""), incremental=True),
        "/api/watch": lambda b: set_watching(b.get("repo", ""), bool(b.get("on"))),
        "/api/settings": change_settings}


# ----------------------------------------------------------------------- server

def make_server(port: int = 0, token: str | None = None) -> ThreadingHTTPServer:
    token = token or secrets.token_urlsafe(24)

    class Handler(BaseHTTPRequestHandler):
        server_version = f"vibe/{__version__}"

        def log_message(self, *args) -> None:  # keep the terminal quiet
            pass

        def _send(self, status: int, body: bytes, ctype: str) -> None:
            self.send_response(status)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.end_headers()
            self.wfile.write(body)

        def _json(self, status: int, obj) -> None:
            self._send(status, json.dumps(obj).encode("utf-8"), "application/json; charset=utf-8")

        def _allowed(self, api: bool) -> bool:
            host = (self.headers.get("Host") or "").rsplit(":", 1)[0]
            if host not in LOOPBACK:
                self._json(403, {"error": "This server only answers on localhost."})
                return False
            if api and not secrets.compare_digest(self.headers.get("X-Vibe-Token", ""), token):
                self._json(403, {"error": "Missing or wrong session token. Reload the page."})
                return False
            return True

        def _run(self, fn, arg) -> None:
            try:
                self._json(200, fn(arg))
            except ApiError as e:
                self._json(e.status, {"error": str(e)})
            except Exception as e:  # show the user what went wrong instead of dropping the connection
                self._json(500, {"error": f"{type(e).__name__}: {e}"})

        def do_GET(self) -> None:
            url = urlparse(self.path)
            if url.path == "/":
                if self._allowed(api=False):
                    page = PAGE.read_text(encoding="utf-8").replace("{{TOKEN}}", token).replace("{{VERSION}}", __version__)
                    page = page.replace("{{MODE}}", "local").replace("{{USER}}", '""').replace("{{PROVIDERS}}", "[]")
                    self._send(200, page.encode("utf-8"), "text/html; charset=utf-8")
            elif docs.respond(url.path, "") is not None:   # the documentation; no token needed, like the page itself
                if self._allowed(api=False):
                    status, ctype, body = docs.respond(url.path, "https://your-vibe-site.example")
                    self._send(status, body.encode("utf-8"), ctype)
            elif url.path == "/background.webp":
                if self._allowed(api=False):
                    self._send(200, BACKGROUND.read_bytes(), "image/webp")
            elif url.path in GET:
                if self._allowed(api=True):
                    qs = parse_qs(url.query)
                    self._run(GET[url.path], lambda key: qs.get(key, [""])[0])
            else:
                self._json(404, {"error": "Not found."})

        def do_POST(self) -> None:
            url = urlparse(self.path)
            if url.path not in POST:
                self._json(404, {"error": "Not found."})
            elif self._allowed(api=True):
                try:
                    body = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"{}")
                    if not isinstance(body, dict):
                        raise ValueError
                except ValueError:
                    self._json(400, {"error": "Request body must be a JSON object."})
                    return
                self._run(POST[url.path], body)

    server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    server.token = token
    return server


def main(repo: str = "", port: int = 8765, open_browser: bool = True) -> int:
    try:
        server = make_server(port)
    except OSError as e:
        raise SystemExit(f"cannot start on port {port}: {e.strerror or e}. Try `vibe web --port <other>`.")
    url = f"http://127.0.0.1:{server.server_address[1]}/"
    if repo:
        url += "#" + str(Path(repo).expanduser().resolve())
    print(f"vibe web is running at {url}\nIt only answers on this computer. Press Ctrl+C to stop.")
    if open_browser:
        webbrowser.open(url)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nstopped.")
    finally:
        stop_watchers()
        server.server_close()
    return 0
