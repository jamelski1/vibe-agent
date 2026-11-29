"""Hosted Vibe Agent: a multi-user website with Google sign-in, for public GitHub repositories.

`vibe serve` runs it. A signed-in developer adds a public GitHub repository by URL; the server
clones it, builds its architecture map, and shows it in the same viewer as `vibe web`. It is
read-only towards GitHub: nothing is pushed anywhere. Repository code is parsed, never run.

Configuration comes from the environment:
    GOOGLE_CLIENT_ID, GOOGLE_CLIENT_SECRET   OAuth client from the Google Cloud console
    VIBE_HOSTED_URL       public address of the site, e.g. https://vibe.example.com
                          (its /auth/callback must be an authorised redirect URI of the client)
    VIBE_HOSTED_SECRET    long random string; signs session cookies
    VIBE_HOSTED_DATA      folder for the database and the clones (default ./hosted-data)
    VIBE_HOSTED_ALLOWED_EMAILS   optional comma-separated list; if set, only these may sign in
    VIBE_HOSTED_REFRESH_MINUTES  how often to look for new commits on tracked branches
                                 (default 30; 0 turns automatic refresh off)
    PORT                  port to listen on (default 8080)

Sign-in is the OAuth authorisation-code flow. The server exchanges the code with Google directly
and reads the user's verified email from Google's userinfo endpoint over TLS, so no token
signature has to be checked here and nothing beyond the standard library is needed.
It expects to sit behind a proxy that terminates HTTPS, as hosting platforms provide.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import re
import secrets
import shutil
import sqlite3
import subprocess
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from http.cookies import SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from . import __version__, evalkit, layer, watch, web

GITHUB_URL = re.compile(r"https://github\.com/([A-Za-z0-9_.-]+)/([A-Za-z0-9_.-]+?)(?:\.git)?(?:/tree/(.+?))?/?")
BRANCH = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_./-]{0,199}")
SESSION_DAYS = 14
MAX_REPOS_PER_USER = 10
MAX_CLONE_BYTES = 300 * 1024 * 1024
CLONE_TIMEOUT = 180
MAX_BODY = 64 * 1024


class Config:
    def __init__(self, env=None):
        env = os.environ if env is None else env
        self.client_id = env.get("GOOGLE_CLIENT_ID", "")
        self.client_secret = env.get("GOOGLE_CLIENT_SECRET", "")
        self.base_url = env.get("VIBE_HOSTED_URL", "").rstrip("/")
        self.secret = env.get("VIBE_HOSTED_SECRET", "")
        self.data = Path(env.get("VIBE_HOSTED_DATA", "hosted-data")).resolve()
        self.allowed = {e.strip().lower() for e in env.get("VIBE_HOSTED_ALLOWED_EMAILS", "").split(",") if e.strip()}
        self.port = int(env.get("PORT", "8080"))
        try:
            self.refresh_minutes = max(0.0, float(env.get("VIBE_HOSTED_REFRESH_MINUTES", "30")))
        except ValueError:
            self.refresh_minutes = 30.0
        # Google's endpoints; overridable so tests can stand in for Google
        self.auth_url = env.get("VIBE_GOOGLE_AUTH_URL", "https://accounts.google.com/o/oauth2/v2/auth")
        self.token_url = env.get("VIBE_GOOGLE_TOKEN_URL", "https://oauth2.googleapis.com/token")
        self.userinfo_url = env.get("VIBE_GOOGLE_USERINFO_URL", "https://openidconnect.googleapis.com/v1/userinfo")
        self.allow_local_repos = env.get("VIBE_HOSTED_ALLOW_LOCAL_REPOS") == "1"  # tests only

    def problems(self) -> list[str]:
        out = [f"{name} is not set" for name, value in (
            ("GOOGLE_CLIENT_ID", self.client_id), ("GOOGLE_CLIENT_SECRET", self.client_secret),
            ("VIBE_HOSTED_URL", self.base_url), ("VIBE_HOSTED_SECRET", self.secret)) if not value]
        if self.secret and len(self.secret) < 32:
            out.append("VIBE_HOSTED_SECRET must be at least 32 characters")
        return out


# ------------------------------------------------------------------ signed values

def _sign(secret: str, payload: str) -> str:
    return hmac.new(secret.encode(), payload.encode(), hashlib.sha256).hexdigest()


def make_session(secret: str, user_id: int, now: float | None = None) -> str:
    body = base64.urlsafe_b64encode(json.dumps(
        {"uid": user_id, "exp": int((now or time.time()) + SESSION_DAYS * 86400)}).encode()).decode()
    return f"{body}.{_sign(secret, body)}"


def read_session(secret: str, cookie: str, now: float | None = None) -> int | None:
    """The user id in a session cookie, or None if it is forged, damaged or expired."""
    body, _, sig = (cookie or "").partition(".")
    if not body or not hmac.compare_digest(sig, _sign(secret, body)):
        return None
    try:
        data = json.loads(base64.urlsafe_b64decode(body.encode()))
        return int(data["uid"]) if data["exp"] > (now or time.time()) else None
    except (ValueError, KeyError, TypeError):
        return None


def csrf_token(secret: str, user_id: int) -> str:
    return _sign(secret, f"csrf:{user_id}")[:40]


# ----------------------------------------------------------------------- storage

class Store:
    """Users and their repositories, in one SQLite file. A connection per call keeps it thread-safe."""

    def __init__(self, data: Path):
        self.data = data
        data.mkdir(parents=True, exist_ok=True)
        with self._db() as db:
            db.executescript(
                "CREATE TABLE IF NOT EXISTS users (id INTEGER PRIMARY KEY, google_sub TEXT UNIQUE NOT NULL,"
                " email TEXT NOT NULL, name TEXT NOT NULL, created REAL NOT NULL);"
                "CREATE TABLE IF NOT EXISTS repos (id INTEGER PRIMARY KEY, user_id INTEGER NOT NULL,"
                " url TEXT NOT NULL, name TEXT NOT NULL, status TEXT NOT NULL, error TEXT NOT NULL DEFAULT '',"
                " updated REAL NOT NULL, branch TEXT NOT NULL DEFAULT '', head TEXT NOT NULL DEFAULT '',"
                " UNIQUE(user_id, url, branch));")
            if "branch" not in {r["name"] for r in db.execute("PRAGMA table_info(repos)")}:
                # database from before branches existed: rebuild the table with the new columns and key
                db.executescript(
                    "ALTER TABLE repos RENAME TO repos_old;"
                    "CREATE TABLE repos (id INTEGER PRIMARY KEY, user_id INTEGER NOT NULL, url TEXT NOT NULL,"
                    " name TEXT NOT NULL, status TEXT NOT NULL, error TEXT NOT NULL DEFAULT '', updated REAL NOT NULL,"
                    " branch TEXT NOT NULL DEFAULT '', head TEXT NOT NULL DEFAULT '', UNIQUE(user_id, url, branch));"
                    "INSERT INTO repos (id, user_id, url, name, status, error, updated)"
                    " SELECT id, user_id, url, name, status, error, updated FROM repos_old;"
                    "DROP TABLE repos_old;")

    def _db(self) -> sqlite3.Connection:
        db = sqlite3.connect(self.data / "vibe.sqlite3", timeout=30)
        db.row_factory = sqlite3.Row
        return db

    def upsert_user(self, sub: str, email: str, name: str) -> int:
        with self._db() as db:
            db.execute("INSERT INTO users (google_sub, email, name, created) VALUES (?, ?, ?, ?) "
                       "ON CONFLICT(google_sub) DO UPDATE SET email = excluded.email, name = excluded.name",
                       (sub, email, name, time.time()))
            return db.execute("SELECT id FROM users WHERE google_sub = ?", (sub,)).fetchone()["id"]

    def user(self, user_id: int) -> dict | None:
        with self._db() as db:
            row = db.execute("SELECT id, email, name FROM users WHERE id = ?", (user_id,)).fetchone()
        return dict(row) if row else None

    def repos(self, user_id: int) -> list[dict]:
        with self._db() as db:
            rows = db.execute("SELECT id, url, name, branch, head, status, error, updated FROM repos "
                              "WHERE user_id = ? ORDER BY name, branch", (user_id,)).fetchall()
        return [dict(r) for r in rows]

    def repo(self, user_id: int, repo_id) -> dict | None:
        """One repository, only if it belongs to this user."""
        try:
            rid = int(repo_id)
        except (TypeError, ValueError):
            return None
        with self._db() as db:
            row = db.execute("SELECT id, url, name, branch, head, status, error FROM repos WHERE id = ? AND user_id = ?",
                             (rid, user_id)).fetchone()
        return dict(row) if row else None

    def ready(self) -> list[dict]:
        """Every repository that currently has a map, across all users (for the refresh timer)."""
        with self._db() as db:
            return [dict(r) for r in db.execute("SELECT id, url, branch FROM repos WHERE status = 'ready'")]

    def set_head(self, repo_id: int, head: str) -> None:
        with self._db() as db:
            db.execute("UPDATE repos SET head = ? WHERE id = ?", (head, repo_id))

    def add_repo(self, user_id: int, url: str, name: str, branch: str = "") -> int:
        with self._db() as db:
            if db.execute("SELECT COUNT(*) FROM repos WHERE user_id = ?", (user_id,)).fetchone()[0] >= MAX_REPOS_PER_USER:
                raise web.ApiError(f"You can add up to {MAX_REPOS_PER_USER} repositories. Remove one first.")
            try:
                cur = db.execute("INSERT INTO repos (user_id, url, name, branch, status, updated) "
                                 "VALUES (?, ?, ?, ?, 'queued', ?)", (user_id, url, name, branch, time.time()))
            except sqlite3.IntegrityError:
                raise web.ApiError("You have already added that repository" + (" and branch." if branch else ".")) from None
            return cur.lastrowid

    def set_status(self, repo_id: int, status: str, error: str = "") -> None:
        with self._db() as db:
            db.execute("UPDATE repos SET status = ?, error = ?, updated = ? WHERE id = ?",
                       (status, error[:500], time.time(), repo_id))

    def remove_repo(self, repo_id: int) -> None:
        with self._db() as db:
            db.execute("DELETE FROM repos WHERE id = ?", (repo_id,))

    def clone_dir(self, repo_id: int) -> Path:
        return self.data / "repos" / str(int(repo_id))


# ------------------------------------------------------------------ repositories

def parse_repo(cfg: Config, url: str, branch: str = "") -> tuple[str, str, str]:
    """Validate what the user typed. Returns (clone address, branch, display name).

    Accepts https://github.com/owner/name and GitHub's own branch address
    https://github.com/owner/name/tree/branch. An explicit `branch` wins over one in the address.
    An empty branch means the repository's default branch. Only public GitHub is accepted.
    """
    url, branch = (url or "").strip(), (branch or "").strip()
    m = GITHUB_URL.fullmatch(url)
    if m:
        clone, name, branch = f"https://github.com/{m.group(1)}/{m.group(2)}", f"{m.group(1)}/{m.group(2)}", branch or m.group(3) or ""
    elif cfg.allow_local_repos and url and Path(url).is_absolute() and Path(url).is_dir():
        clone, name = url, Path(url).name
    else:
        raise web.ApiError("Enter a public GitHub repository address, like https://github.com/owner/name.")
    if branch and (not BRANCH.fullmatch(branch) or ".." in branch or "//" in branch
                   or branch.endswith(("/", ".", ".lock"))):
        raise web.ApiError("That is not a valid branch name.")
    return clone, branch, name


def _git(args: list[str], cwd: Path | None = None) -> tuple[bool, str]:
    env = {**os.environ, "GIT_TERMINAL_PROMPT": "0"}  # a private repo fails at once instead of asking
    try:
        p = subprocess.run(["git", "-c", "core.symlinks=false", *args], cwd=str(cwd) if cwd else None, env=env,
                           capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=CLONE_TIMEOUT)
    except subprocess.TimeoutExpired:
        return False, f"git took longer than {CLONE_TIMEOUT} seconds"
    return p.returncode == 0, ((p.stdout if p.returncode == 0 else p.stderr or p.stdout).strip()[-300:])


def _rmtree(path: Path) -> None:
    """Delete a clone, including the read-only files git creates on Windows."""
    if path.exists():
        shutil.rmtree(path, onerror=evalkit._force_remove)


def _size(path: Path) -> int:
    return sum(f.stat().st_size for f in path.rglob("*") if f.is_file())


_syncing: set[int] = set()
_syncing_lock = threading.Lock()


def sync_repo(store: Store, repo_id: int, url: str, branch: str = "") -> None:
    """Clone (or re-fetch) one repository branch and build its map. Runs in a background thread."""
    with _syncing_lock:
        if repo_id in _syncing:
            return  # a fetch of this repository is already under way
        _syncing.add(repo_id)
    dest = store.clone_dir(repo_id)
    store.set_status(repo_id, "working")
    try:
        if (dest / ".git").exists():
            ok, msg = _git(["fetch", "--quiet", "--no-tags", "origin", *([branch] if branch else [])], dest)
            ok = ok and _git(["reset", "--quiet", "--hard", "FETCH_HEAD"], dest)[0]
        else:
            _rmtree(dest)
            dest.parent.mkdir(parents=True, exist_ok=True)
            ok, msg = _git(["clone", "--quiet", "--no-tags", "--single-branch",
                            *(["--branch", branch] if branch else []), "--", url, str(dest)])
        if not ok:
            hint = f" Check that the branch '{branch}' exists." if branch else ""
            raise RuntimeError("Could not fetch the repository. Check the address, and that it is public." + hint + " " + msg)
        if _size(dest) > MAX_CLONE_BYTES:
            _rmtree(dest)
            raise RuntimeError(f"The repository is larger than {MAX_CLONE_BYTES // (1024 * 1024)} MB.")
        state = layer.load_state(dest)
        with watch.LOCK:
            layer.build(dest, incremental=state is not None and state.get("schema") == layer.SCHEMA)
        on = branch or _git(["rev-parse", "--abbrev-ref", "HEAD"], dest)[1] or "default branch"
        store.set_head(repo_id, f"{on} @ {_git(['rev-parse', '--short', 'HEAD'], dest)[1]}")
        store.set_status(repo_id, "ready")
    except Exception as e:  # recorded for the user; one bad repository must not take the server down
        store.set_status(repo_id, "failed", str(e) if isinstance(e, RuntimeError) else f"{type(e).__name__}: {e}")
    finally:
        with _syncing_lock:
            _syncing.discard(repo_id)


def refresh_changed(store: Store) -> list[int]:
    """Re-fetch every ready repository whose tracked branch has new commits. Returns the ids refreshed.

    One cheap `git ls-remote` per repository decides whether anything needs doing.
    """
    refreshed = []
    for row in store.ready():
        dest = store.clone_dir(row["id"])
        ok, remote = _git(["ls-remote", "origin", row["branch"] or "HEAD"], dest)
        local = _git(["rev-parse", "HEAD"], dest)[1]
        if ok and remote and local and remote.split()[0] != local:
            sync_repo(store, row["id"], row["url"], row["branch"])
            refreshed.append(row["id"])
    return refreshed


# ----------------------------------------------------------------- Google sign-in

def google_login_url(cfg: Config, state: str) -> str:
    return cfg.auth_url + "?" + urllib.parse.urlencode({
        "client_id": cfg.client_id, "redirect_uri": cfg.base_url + "/auth/callback", "response_type": "code",
        "scope": "openid email profile", "state": state, "prompt": "select_account"})


def google_identity(cfg: Config, code: str) -> dict:
    """Exchange an authorisation code for the signed-in person's Google identity."""
    form = urllib.parse.urlencode({"code": code, "client_id": cfg.client_id, "client_secret": cfg.client_secret,
                                   "redirect_uri": cfg.base_url + "/auth/callback",
                                   "grant_type": "authorization_code"}).encode()
    try:
        with urllib.request.urlopen(urllib.request.Request(cfg.token_url, data=form), timeout=20) as r:
            token = json.loads(r.read())["access_token"]
        req = urllib.request.Request(cfg.userinfo_url, headers={"Authorization": f"Bearer {token}"})
        with urllib.request.urlopen(req, timeout=20) as r:
            info = json.loads(r.read())
    except (urllib.error.URLError, ValueError, KeyError, TimeoutError):
        raise web.ApiError("Google sign-in did not complete. Please try again.", 502) from None
    if not info.get("sub") or not info.get("email") or info.get("email_verified") not in (True, "true"):
        raise web.ApiError("Google did not confirm a verified email address for this account.", 403)
    if cfg.allowed and info["email"].lower() not in cfg.allowed:
        raise web.ApiError("This account has not been given access to this site.", 403)
    return {"sub": str(info["sub"]), "email": info["email"], "name": info.get("name") or info["email"]}


# ------------------------------------------------------------------------ server

VIEWS = {"/api/status": lambda p, q: web.status(p), "/api/modules": lambda p, q: web.modules(p),
         "/api/module": lambda p, q: web.module(p, q("name")), "/api/find": lambda p, q: web.find(p, q("q")),
         "/api/duplicates": lambda p, q: web.duplicates(p)}


def make_server(cfg: Config, port: int | None = None) -> ThreadingHTTPServer:
    store = Store(cfg.data)
    secure = cfg.base_url.startswith("https://")

    def cookie(name: str, value: str, max_age: int) -> str:
        return (f"{name}={value}; Path=/; HttpOnly; SameSite=Lax; Max-Age={max_age}" + ("; Secure" if secure else ""))

    class Handler(BaseHTTPRequestHandler):
        server_version = f"vibe-hosted/{__version__}"

        def log_message(self, *args) -> None:
            pass

        def _send(self, status: int, body: bytes, ctype: str, headers: list[tuple[str, str]] = ()) -> None:
            self.send_response(status)
            cache = [] if any(k == "Cache-Control" for k, _ in headers) else [("Cache-Control", "no-store")]
            for k, v in [("Content-Type", ctype), ("Content-Length", str(len(body))), *cache,
                         ("X-Content-Type-Options", "nosniff"), ("X-Frame-Options", "DENY"),
                         ("Referrer-Policy", "no-referrer"), *headers]:
                self.send_header(k, v)
            self.end_headers()
            self.wfile.write(body)

        def _json(self, status: int, obj) -> None:
            self._send(status, json.dumps(obj).encode("utf-8"), "application/json; charset=utf-8")

        def _redirect(self, to: str, headers: list[tuple[str, str]] = ()) -> None:
            self._send(302, b"", "text/plain", [("Location", to), *headers])

        def _cookies(self) -> dict[str, str]:
            try:
                return {k: m.value for k, m in SimpleCookie(self.headers.get("Cookie", "")).items()}
            except Exception:
                return {}

        def _user(self) -> dict | None:
            uid = read_session(cfg.secret, self._cookies().get("vibe_session", ""))
            return store.user(uid) if uid is not None else None

        def _api_user(self) -> dict | None:
            """The signed-in user for an API call, which must also carry that session's CSRF token."""
            user = self._user()
            if user is None:
                self._json(401, {"error": "Please sign in."})
            elif not hmac.compare_digest(self.headers.get("X-Vibe-Token", ""), csrf_token(cfg.secret, user["id"])):
                self._json(403, {"error": "Missing or wrong page token. Reload the page."})
            else:
                return user
            return None

        def _clone(self, user: dict, repo_id) -> tuple[dict, Path]:
            row = store.repo(user["id"], repo_id)
            if row is None:
                raise web.ApiError("No such repository.", 404)
            if row["status"] != "ready":
                raise web.ApiError("This repository is not ready yet.", 409)
            return row, store.clone_dir(row["id"])

        def _run(self, fn) -> None:
            try:
                self._json(200, fn())
            except web.ApiError as e:
                self._json(e.status, {"error": str(e)})
            except Exception as e:
                self._json(500, {"error": f"{type(e).__name__}: something went wrong on the server."})

        def do_GET(self) -> None:
            url = urllib.parse.urlparse(self.path)
            qs = urllib.parse.parse_qs(url.query)
            q = lambda key: qs.get(key, [""])[0]
            if url.path == "/healthz":
                self._send(200, b"ok", "text/plain")
            elif url.path == "/background.webp":
                self._send(200, web.BACKGROUND.read_bytes(), "image/webp", [("Cache-Control", "public, max-age=86400")])
            elif url.path == "/":
                user = self._user()
                page = (web.PAGE.read_text(encoding="utf-8")
                        .replace("{{TOKEN}}", csrf_token(cfg.secret, user["id"]) if user else "")
                        .replace("{{VERSION}}", __version__).replace("{{MODE}}", "hosted")
                        .replace("{{USER}}", json.dumps(user["email"] if user else "").replace("<", "\\u003c")))
                self._send(200, page.encode("utf-8"), "text/html; charset=utf-8")
            elif url.path == "/login":
                state = secrets.token_urlsafe(24)
                self._redirect(google_login_url(cfg, state), [("Set-Cookie", cookie("vibe_oauth", state, 600))])
            elif url.path == "/auth/callback":
                expected = self._cookies().get("vibe_oauth", "")
                if not expected or not hmac.compare_digest(q("state"), expected) or not q("code"):
                    self._send(400, b"Sign-in could not be verified. Go back and try again.", "text/plain")
                    return
                try:
                    who = google_identity(cfg, q("code"))
                except web.ApiError as e:
                    self._send(e.status, str(e).encode("utf-8"), "text/plain; charset=utf-8",
                               [("Set-Cookie", cookie("vibe_oauth", "", 0))])
                    return
                uid = store.upsert_user(who["sub"], who["email"], who["name"])
                self._redirect("/", [("Set-Cookie", cookie("vibe_session", make_session(cfg.secret, uid), SESSION_DAYS * 86400)),
                                     ("Set-Cookie", cookie("vibe_oauth", "", 0))])
            elif url.path == "/api/repos":
                user = self._api_user()
                if user:
                    self._json(200, {"repos": store.repos(user["id"])})
            elif url.path in VIEWS:
                user = self._api_user()
                if user:
                    def view():
                        row, path = self._clone(user, q("repo"))
                        out = VIEWS[url.path](str(path), q)
                        if url.path == "/api/status":  # never tell the browser where clones live on the server
                            out.update(repo=str(row["id"]), name=row["name"], head=row["head"], watching=False, runs=[])
                        return out
                    self._run(view)
            else:
                self._json(404, {"error": "Not found."})

        def do_POST(self) -> None:
            path = urllib.parse.urlparse(self.path).path
            if path not in ("/logout", "/api/repos", "/api/repos/refresh", "/api/repos/remove"):
                self._json(404, {"error": "Not found."})
                return
            user = self._api_user()
            if not user:
                return
            try:
                length = int(self.headers.get("Content-Length") or 0)
                if length > MAX_BODY:
                    raise ValueError
                body = json.loads(self.rfile.read(length) or b"{}")
                if not isinstance(body, dict):
                    raise ValueError
            except ValueError:
                self._json(400, {"error": "Request body must be a small JSON object."})
                return
            if path == "/logout":
                self._send(200, b"{}", "application/json", [("Set-Cookie", cookie("vibe_session", "", 0))])
                return

            def act():
                if path == "/api/repos":
                    url, branch, name = parse_repo(cfg, str(body.get("url", "")), str(body.get("branch", "")))
                    rid = store.add_repo(user["id"], url, name, branch)
                else:
                    row = store.repo(user["id"], body.get("id"))
                    if row is None:
                        raise web.ApiError("No such repository.", 404)
                    rid, url, branch = row["id"], row["url"], row["branch"]
                    if path == "/api/repos/remove":
                        store.remove_repo(rid)
                        _rmtree(store.clone_dir(rid))
                        return {"repos": store.repos(user["id"])}
                    if row["status"] in ("queued", "working"):
                        raise web.ApiError("This repository is already being fetched.", 409)
                    store.set_status(rid, "queued")
                threading.Thread(target=sync_repo, args=(store, rid, url, branch), daemon=True).start()
                return {"repos": store.repos(user["id"])}
            self._run(act)

    server = ThreadingHTTPServer(("0.0.0.0", cfg.port if port is None else port), Handler)
    server.store = store
    server.stop_refresh = threading.Event()
    if cfg.refresh_minutes:
        def timer() -> None:
            while not server.stop_refresh.wait(cfg.refresh_minutes * 60):
                try:
                    refresh_changed(store)
                except Exception:
                    pass  # try again on the next round
        threading.Thread(target=timer, daemon=True).start()
    return server


def main() -> int:
    cfg = Config()
    problems = cfg.problems()
    if problems:
        raise SystemExit("vibe serve is not configured:\n  " + "\n  ".join(problems)
                         + "\nSee the 'Hosted version' section of README.md.")
    server = make_server(cfg)
    print(f"vibe hosted is listening on port {server.server_address[1]} for {cfg.base_url}")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.stop_refresh.set()
        server.server_close()
    return 0
