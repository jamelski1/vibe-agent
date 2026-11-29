"""Hosted Vibe Agent: a multi-user website with Google or GitHub sign-in, for public GitHub repositories.

`vibe serve` runs it. A signed-in developer adds a public GitHub repository by URL; the server
clones it, builds its architecture map, and shows it in the same viewer as `vibe web`. It is
read-only towards GitHub: nothing is pushed anywhere. Repository code is parsed, never run.

Configuration comes from the environment:
    GOOGLE_CLIENT_ID, GOOGLE_CLIENT_SECRET   OAuth client from the Google Cloud console
    GITHUB_CLIENT_ID, GITHUB_CLIENT_SECRET   OAuth App from GitHub's developer settings
                          (at least one of the two providers must be configured; the GitHub
                          app's callback is <site>/auth/github/callback)
    VIBE_HOSTED_URL       public address of the site, e.g. https://vibe.example.com
                          (its /auth/callback must be an authorised redirect URI of the client)
    VIBE_HOSTED_SECRET    long random string; signs session cookies
    VIBE_HOSTED_DATA      folder for the database and the clones (default ./hosted-data)
    VIBE_HOSTED_ALLOWED_EMAILS   optional comma-separated list; if set, only these may sign in
    VIBE_HOSTED_ALLOWED_GITHUB_LOGINS   optional comma-separated GitHub logins. If set, it alone
                          decides who may sign in with GitHub; if empty, GitHub sign-in falls
                          back to the allowed-emails rule, using the account's verified email
    VIBE_HOSTED_REFRESH_MINUTES  how often to look for new commits on tracked branches
                                 (default 30; 0 turns automatic refresh off)
    PORT                  port to listen on (default 8080)

Sign-in is the OAuth authorisation-code flow. The server exchanges the code with Google directly
and reads the user's verified email from Google's userinfo endpoint over TLS, so no token
signature has to be checked here and nothing beyond the standard library is needed.
GitHub sign-in works the same way and asks only for the person's identity and email
(`read:user user:email`): no access to private repositories and no write access. The GitHub token
is kept in memory only, to list that person's public repositories and branches for the pickers.
It expects to sit behind a proxy that terminates HTTPS, as hosting platforms provide.

Programs and AI agents use the site through `/api/v1` and `/mcp`, authenticated with a personal API
key created in the account panel; see `api.py`.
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

from . import __version__, api, evalkit, layer, watch, web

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
        self.gh_client_id = env.get("GITHUB_CLIENT_ID", "")
        self.gh_client_secret = env.get("GITHUB_CLIENT_SECRET", "")
        self.base_url = env.get("VIBE_HOSTED_URL", "").rstrip("/")
        self.secret = env.get("VIBE_HOSTED_SECRET", "")
        self.data = Path(env.get("VIBE_HOSTED_DATA", "hosted-data")).resolve()
        self.allowed = {e.strip().lower() for e in env.get("VIBE_HOSTED_ALLOWED_EMAILS", "").split(",") if e.strip()}
        self.allowed_logins = {x.strip().lower() for x in env.get("VIBE_HOSTED_ALLOWED_GITHUB_LOGINS", "").split(",")
                               if x.strip()}
        self.port = int(env.get("PORT", "8080"))
        try:
            self.refresh_minutes = max(0.0, float(env.get("VIBE_HOSTED_REFRESH_MINUTES", "30")))
        except ValueError:
            self.refresh_minutes = 30.0
        # Google's endpoints; overridable so tests can stand in for Google
        self.auth_url = env.get("VIBE_GOOGLE_AUTH_URL", "https://accounts.google.com/o/oauth2/v2/auth")
        self.token_url = env.get("VIBE_GOOGLE_TOKEN_URL", "https://oauth2.googleapis.com/token")
        self.userinfo_url = env.get("VIBE_GOOGLE_USERINFO_URL", "https://openidconnect.googleapis.com/v1/userinfo")
        self.gh_auth_url = env.get("VIBE_GITHUB_AUTH_URL", "https://github.com/login/oauth/authorize")
        self.gh_token_url = env.get("VIBE_GITHUB_TOKEN_URL", "https://github.com/login/oauth/access_token")
        self.gh_api_url = env.get("VIBE_GITHUB_API_URL", "https://api.github.com").rstrip("/")
        self.allow_local_repos = env.get("VIBE_HOSTED_ALLOW_LOCAL_REPOS") == "1"  # tests only

    def providers(self) -> list[str]:
        """Sign-in providers that are fully configured."""
        return [name for name, a, b in (("google", self.client_id, self.client_secret),
                                        ("github", self.gh_client_id, self.gh_client_secret)) if a and b]

    def problems(self) -> list[str]:
        out = [f"{name} is not set" for name, value in (
            ("VIBE_HOSTED_URL", self.base_url), ("VIBE_HOSTED_SECRET", self.secret)) if not value]
        for a, b, av, bv in (("GOOGLE_CLIENT_ID", "GOOGLE_CLIENT_SECRET", self.client_id, self.client_secret),
                             ("GITHUB_CLIENT_ID", "GITHUB_CLIENT_SECRET", self.gh_client_id, self.gh_client_secret)):
            if bool(av) != bool(bv):
                out.append(f"{a} and {b} must be set together")
        if not self.providers():
            out.append("no sign-in provider is configured: set GOOGLE_CLIENT_ID and GOOGLE_CLIENT_SECRET, "
                       "or GITHUB_CLIENT_ID and GITHUB_CLIENT_SECRET")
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
            db.execute("CREATE TABLE IF NOT EXISTS api_keys (id INTEGER PRIMARY KEY, user_id INTEGER NOT NULL,"
                       " name TEXT NOT NULL, prefix TEXT NOT NULL, hash TEXT UNIQUE NOT NULL, created REAL NOT NULL,"
                       " last_used REAL NOT NULL DEFAULT 0)")
            have = {r["name"] for r in db.execute("PRAGMA table_info(users)")}
            for col in ("provider TEXT NOT NULL DEFAULT 'google'", "login TEXT NOT NULL DEFAULT ''"):
                if col.split()[0] not in have:  # database from before GitHub sign-in existed
                    db.execute(f"ALTER TABLE users ADD COLUMN {col}")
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

    def upsert_user(self, sub: str, email: str, name: str, provider: str = "google", login: str = "") -> int:
        """Create or refresh an account. `sub` is the provider's stable id for the person (the column is
        named for Google, the first provider; GitHub accounts are stored as "github:<id>")."""
        with self._db() as db:
            db.execute("INSERT INTO users (google_sub, email, name, created, provider, login) VALUES (?, ?, ?, ?, ?, ?) "
                       "ON CONFLICT(google_sub) DO UPDATE SET email = excluded.email, name = excluded.name, "
                       "login = excluded.login", (sub, email, name, time.time(), provider, login))
            return db.execute("SELECT id FROM users WHERE google_sub = ?", (sub,)).fetchone()["id"]

    def user(self, user_id: int) -> dict | None:
        with self._db() as db:
            row = db.execute("SELECT id, email, name, provider, login, created FROM users WHERE id = ?",
                             (user_id,)).fetchone()
        return dict(row) if row else None

    def delete_user(self, user_id: int) -> list[int]:
        """Remove an account and its repository records. Returns the repository ids, so clones can go too."""
        with self._db() as db:
            ids = [r["id"] for r in db.execute("SELECT id FROM repos WHERE user_id = ?", (user_id,))]
            db.execute("DELETE FROM repos WHERE user_id = ?", (user_id,))
            db.execute("DELETE FROM api_keys WHERE user_id = ?", (user_id,))
            db.execute("DELETE FROM users WHERE id = ?", (user_id,))
        return ids

    def keys(self, user_id: int) -> list[dict]:
        """A user's API keys, without anything that could be used to authenticate."""
        with self._db() as db:
            return [dict(r) for r in db.execute("SELECT id, name, prefix, created, last_used FROM api_keys "
                                                "WHERE user_id = ? ORDER BY id", (user_id,))]

    def create_key(self, user_id: int, name: str, prefix: str, digest: str) -> int:
        with self._db() as db:
            if db.execute("SELECT COUNT(*) FROM api_keys WHERE user_id = ?", (user_id,)).fetchone()[0] >= api.MAX_KEYS:
                raise web.ApiError(f"You can have up to {api.MAX_KEYS} API keys. Revoke one first.")
            return db.execute("INSERT INTO api_keys (user_id, name, prefix, hash, created) VALUES (?, ?, ?, ?, ?)",
                              (user_id, name, prefix, digest, time.time())).lastrowid

    def revoke_key(self, user_id: int, key_id) -> None:
        try:
            kid = int(key_id)
        except (TypeError, ValueError):
            raise web.ApiError("No such API key.", 404) from None
        with self._db() as db:
            if not db.execute("DELETE FROM api_keys WHERE id = ? AND user_id = ?", (kid, user_id)).rowcount:
                raise web.ApiError("No such API key.", 404)

    def key_owner(self, digest: str) -> tuple[int, dict] | None:
        """(key id, user) for the hash of a presented key, recording that it was used."""
        with self._db() as db:
            row = db.execute("SELECT id, user_id FROM api_keys WHERE hash = ?", (digest,)).fetchone()
            if row is None:
                return None
            db.execute("UPDATE api_keys SET last_used = ? WHERE id = ?", (time.time(), row["id"]))
        user = self.user(row["user_id"])
        return (row["id"], user) if user else None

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


# ----------------------------------------------------------------- GitHub sign-in

GITHUB_SCOPE = "read:user user:email"   # identity only: no private repositories, no write access
FULL_NAME = re.compile(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+")


def github_login_url(cfg: Config, state: str) -> str:
    return cfg.gh_auth_url + "?" + urllib.parse.urlencode({
        "client_id": cfg.gh_client_id, "redirect_uri": cfg.base_url + "/auth/github/callback",
        "scope": GITHUB_SCOPE, "state": state})


def _github_get(cfg: Config, path: str, token: str = ""):
    headers = {"Accept": "application/vnd.github+json", "User-Agent": "vibe-agent"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    with urllib.request.urlopen(urllib.request.Request(cfg.gh_api_url + path, headers=headers), timeout=20) as r:
        return json.loads(r.read())


def github_identity(cfg: Config, code: str) -> dict:
    """Exchange an authorisation code for the signed-in person's GitHub identity and access token."""
    form = urllib.parse.urlencode({"client_id": cfg.gh_client_id, "client_secret": cfg.gh_client_secret, "code": code,
                                   "redirect_uri": cfg.base_url + "/auth/github/callback"}).encode()
    try:
        req = urllib.request.Request(cfg.gh_token_url, data=form, headers={"Accept": "application/json"})
        with urllib.request.urlopen(req, timeout=20) as r:
            token = json.loads(r.read())["access_token"]   # GitHub reports a bad code as 200 with no token
        user = _github_get(cfg, "/user", token)
        emails = _github_get(cfg, "/user/emails", token)
        email = next((e["email"] for e in emails if e.get("primary") and e.get("verified")), "")
        uid, login = user["id"], user["login"]
    except (urllib.error.URLError, ValueError, KeyError, TypeError, TimeoutError):
        raise web.ApiError("GitHub sign-in did not complete. Please try again.", 502) from None
    if not email:
        raise web.ApiError("GitHub did not confirm a verified primary email address for this account.", 403)
    # Who may use the site: the login list when there is one, otherwise the same email rule as Google.
    allowed = (str(login).lower() in cfg.allowed_logins if cfg.allowed_logins
               else not cfg.allowed or email.lower() in cfg.allowed)
    if not allowed:
        raise web.ApiError("This account has not been given access to this site.", 403)
    return {"sub": f"github:{uid}", "email": email, "name": user.get("name") or login, "login": login, "token": token}


def github_repos(cfg: Config, login: str, token: str = "") -> list[dict]:
    """The person's public repositories, most recently pushed first (the first 100)."""
    path = ("/user/repos?per_page=100&sort=pushed&visibility=public" if token
            else f"/users/{urllib.parse.quote(login)}/repos?per_page=100&sort=pushed")
    try:
        rows = _github_get(cfg, path, token)
        return [{"full_name": r["full_name"], "default_branch": r.get("default_branch") or ""}
                for r in rows if not r.get("private") and FULL_NAME.fullmatch(r.get("full_name", ""))]
    except (urllib.error.URLError, ValueError, KeyError, TypeError, TimeoutError):
        raise web.ApiError("Could not read your repositories from GitHub. Paste an address instead.", 502) from None


def github_branches(cfg: Config, full_name: str, token: str = "") -> list[str]:
    """Branch names of one public repository (the first 100)."""
    if not FULL_NAME.fullmatch(full_name or ""):
        raise web.ApiError("That is not a repository name.")
    try:
        rows = _github_get(cfg, f"/repos/{full_name}/branches?per_page=100", token)
        return [r["name"] for r in rows if BRANCH.fullmatch(r.get("name", ""))]
    except (urllib.error.URLError, ValueError, KeyError, TypeError, TimeoutError):
        raise web.ApiError("Could not read that repository's branches from GitHub.", 502) from None


# ------------------------------------------------------------------------ server

VIEWS = {"/api/status": lambda p, q: web.status(p), "/api/modules": lambda p, q: web.modules(p),
         "/api/module": lambda p, q: web.module(p, q("name")), "/api/find": lambda p, q: web.find(p, q("q")),
         "/api/duplicates": lambda p, q: web.duplicates(p)}


def make_server(cfg: Config, port: int | None = None) -> ThreadingHTTPServer:
    store = Store(cfg.data)
    secure = cfg.base_url.startswith("https://")
    gh_tokens: dict[int, str] = {}   # user id -> GitHub token; memory only, gone on restart
    limiter = api.RateLimiter()
    site = api.Site(store, lambda url, branch: parse_repo(cfg, url, branch),
                    lambda rid, url, branch: threading.Thread(target=sync_repo, args=(store, rid, url, branch), daemon=True).start(),
                    lambda rid: _rmtree(store.clone_dir(rid)), MAX_REPOS_PER_USER)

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

        def _key_user(self) -> dict | None:
            """The owner of the API key on this request. Sends the refusal itself when there is none."""
            key = api.bearer(self.headers.get("Authorization", ""))
            found = store.key_owner(api.hash_key(key)) if key else None
            if found is None:
                self._send(401, json.dumps({"error": "Send a valid API key as 'Authorization: Bearer vibe_...'. "
                                                     "Create one in the account panel of the site."}).encode(),
                           "application/json; charset=utf-8", [("WWW-Authenticate", 'Bearer realm="vibe-agent"')])
                return None
            if not limiter.allow(found[0]):
                self._send(429, json.dumps({"error": f"Rate limit reached ({api.RATE_LIMIT} requests a minute per key)."}).encode(),
                           "application/json; charset=utf-8", [("Retry-After", "60")])
                return None
            return found[1]

        def _body(self):
            """The request's JSON body, or None after answering 400. An empty body is {}."""
            try:
                length = int(self.headers.get("Content-Length") or 0)
                if length > MAX_BODY:
                    raise ValueError
                return json.loads(self.rfile.read(length) or b"{}")
            except ValueError:
                self._json(400, {"error": "Request body must be JSON, and small."})
                return None

        def _v1(self, method: str) -> None:
            url = urllib.parse.urlparse(self.path)
            user = self._key_user()
            if not user:
                return
            body = self._body() if method == "POST" else {}
            if body is None:
                return
            qs = urllib.parse.parse_qs(url.query)
            try:
                status, out = api.rest(site, user, method, urllib.parse.unquote(url.path),
                                       lambda key: qs.get(key, [""])[0], body if isinstance(body, dict) else {})
                self._json(status, out)
            except web.ApiError as e:
                self._json(e.status, {"error": str(e)})
            except Exception as e:
                self._json(500, {"error": f"{type(e).__name__}: something went wrong on the server."})

        def _mcp(self) -> None:
            origin = self.headers.get("Origin")
            if origin and origin.rstrip("/") != cfg.base_url:   # browsers on other sites may not drive this endpoint
                self._json(403, {"error": "Requests from this origin are not allowed."})
                return
            user = self._key_user()
            if not user:
                return
            message = self._body()
            if message is None:
                return
            status, out = api.mcp(site, user, message, self.headers)
            if out is None:
                self._send(status, b"", "application/json")
            else:
                self._json(status, out)

        def do_DELETE(self) -> None:
            path = urllib.parse.urlparse(self.path).path
            if path.startswith("/api/v1/"):
                self._v1("DELETE")
            elif path == "/mcp":
                self._send(405, b"", "text/plain", [("Allow", "POST")])
            else:
                self._json(404, {"error": "Not found."})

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
                        .replace("{{USER}}", json.dumps(user["email"] if user else "").replace("<", "\\u003c"))
                        .replace("{{PROVIDERS}}", json.dumps(cfg.providers())))
                self._send(200, page.encode("utf-8"), "text/html; charset=utf-8")
            elif url.path in ("/login", "/login/google", "/login/github"):
                provider = "github" if url.path.endswith("github") else "google"
                if provider not in cfg.providers():
                    self._send(404, b"That sign-in method is not set up on this site.", "text/plain")
                    return
                state = secrets.token_urlsafe(24)
                to = github_login_url(cfg, state) if provider == "github" else google_login_url(cfg, state)
                self._redirect(to, [("Set-Cookie", cookie("vibe_oauth", state, 600))])
            elif url.path in ("/auth/callback", "/auth/github/callback"):
                provider = "github" if "github" in url.path else "google"
                expected = self._cookies().get("vibe_oauth", "")
                if provider not in cfg.providers() or not expected or not hmac.compare_digest(q("state"), expected) \
                        or not q("code"):
                    self._send(400, b"Sign-in could not be verified. Go back and try again.", "text/plain")
                    return
                try:
                    who = github_identity(cfg, q("code")) if provider == "github" else google_identity(cfg, q("code"))
                except web.ApiError as e:
                    self._send(e.status, str(e).encode("utf-8"), "text/plain; charset=utf-8",
                               [("Set-Cookie", cookie("vibe_oauth", "", 0))])
                    return
                uid = store.upsert_user(who["sub"], who["email"], who["name"], provider, who.get("login", ""))
                if who.get("token"):
                    gh_tokens[uid] = who["token"]
                self._redirect("/", [("Set-Cookie", cookie("vibe_session", make_session(cfg.secret, uid), SESSION_DAYS * 86400)),
                                     ("Set-Cookie", cookie("vibe_oauth", "", 0))])
            elif url.path == "/api/me":
                user = self._api_user()
                if user:
                    self._json(200, {"name": user["name"], "email": user["email"], "provider": user["provider"],
                                     "login": user["login"], "created": user["created"],
                                     "repos": len(store.repos(user["id"])), "max_repos": MAX_REPOS_PER_USER})
            elif url.path in ("/api/github/repos", "/api/github/branches"):
                user = self._api_user()
                if user:
                    def pick():
                        if user["provider"] != "github":
                            raise web.ApiError("Sign in with GitHub to pick from your repositories.", 409)
                        token = gh_tokens.get(user["id"], "")
                        if url.path.endswith("repos"):
                            return {"repos": github_repos(cfg, user["login"], token)}
                        return {"branches": github_branches(cfg, q("repo"), token)}
                    self._run(pick)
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
            elif url.path == "/api/keys":
                user = self._api_user()
                if user:
                    self._json(200, {"keys": store.keys(user["id"]), "max_keys": api.MAX_KEYS})
            elif url.path.startswith("/api/v1/"):
                self._v1("GET")
            elif url.path == "/mcp":   # this server offers no event stream
                self._send(405, b"", "text/plain", [("Allow", "POST")])
            else:
                self._json(404, {"error": "Not found."})

        def do_POST(self) -> None:
            path = urllib.parse.urlparse(self.path).path
            if path.startswith("/api/v1/"):
                self._v1("POST")
                return
            if path == "/mcp":
                self._mcp()
                return
            if path not in ("/logout", "/api/repos", "/api/repos/refresh", "/api/repos/remove", "/api/account/delete",
                            "/api/keys", "/api/keys/revoke"):
                self._json(404, {"error": "Not found."})
                return
            user = self._api_user()
            if not user:
                return
            body = self._body()
            if body is None:
                return
            if not isinstance(body, dict):
                self._json(400, {"error": "Request body must be a JSON object."})
                return
            if path in ("/api/keys", "/api/keys/revoke"):
                def keys():
                    out = {}
                    if path == "/api/keys":
                        key, prefix, digest = api.new_key()
                        store.create_key(user["id"], (str(body.get("name") or "").strip() or "API key")[:60], prefix, digest)
                        out["key"] = key   # the only time the key itself is ever sent
                    else:
                        store.revoke_key(user["id"], body.get("id"))
                    return {**out, "keys": store.keys(user["id"]), "max_keys": api.MAX_KEYS}
                self._run(keys)
                return
            if path in ("/logout", "/api/account/delete"):
                gh_tokens.pop(user["id"], None)
                if path == "/api/account/delete":   # the account, its repository list and every clone
                    for rid in store.delete_user(user["id"]):
                        _rmtree(store.clone_dir(rid))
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
