"""Offline tests for the hosted site. A small local server stands in for Google's OAuth endpoints,
and local git repositories stand in for GitHub (allowed only by a test-only setting)."""
import json
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

from vibeagent import evalkit, hosted, web

ROOT = Path(__file__).resolve().parent.parent
TASK_DIR = ROOT / "evals" / "tinyshop"
TASK = json.loads((TASK_DIR / "task.json").read_text(encoding="utf-8"))
SECRET = "s" * 40
PEOPLE = {"code-ada": {"sub": "1001", "email": "ada@example.com", "email_verified": True, "name": "Ada"},
          "code-bob": {"sub": "1002", "email": "bob@example.com", "email_verified": True, "name": "Bob"},
          "code-unverified": {"sub": "1003", "email": "eve@example.com", "email_verified": False}}


class FakeGoogle(BaseHTTPRequestHandler):
    """NOT Google: answers the token and userinfo calls the way the real endpoints are documented to."""
    seen = []

    def log_message(self, *a):
        pass

    def _json(self, status, obj):
        body = json.dumps(obj).encode()
        self.send_response(status)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self):
        form = urllib.parse.parse_qs(self.rfile.read(int(self.headers["Content-Length"])).decode())
        FakeGoogle.seen.append(form)
        code = form["code"][0]
        ok = code in PEOPLE and form["client_secret"] == ["test-secret"] and form["grant_type"] == ["authorization_code"]
        self._json(200, {"access_token": "tok-" + code}) if ok else self._json(400, {"error": "invalid_grant"})

    def do_GET(self):
        code = self.headers.get("Authorization", "").removeprefix("Bearer tok-")
        self._json(200, PEOPLE[code]) if code in PEOPLE else self._json(401, {})


GH_PEOPLE = {"gh-ada": {"id": 501, "login": "ada-dev", "name": "Ada Dev",
                        "emails": [{"email": "old@example.com", "primary": False, "verified": True},
                                   {"email": "ada@example.com", "primary": True, "verified": True}]},
             "gh-noemail": {"id": 502, "login": "ghost", "name": None,
                            "emails": [{"email": "x@example.com", "primary": True, "verified": False}]}}
GH_REPOS = [{"full_name": "ada-dev/shop", "default_branch": "main", "private": False},
            {"full_name": "ada-dev/secret", "default_branch": "main", "private": True},
            {"full_name": "ada-dev/tools", "default_branch": "trunk", "private": False}]


class FakeGitHub(BaseHTTPRequestHandler):
    """NOT GitHub: answers the OAuth token call and the few REST calls the site makes."""
    seen = []

    def log_message(self, *a):
        pass

    def _json(self, status, obj):
        body = json.dumps(obj).encode()
        self.send_response(status)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self):
        form = urllib.parse.parse_qs(self.rfile.read(int(self.headers["Content-Length"])).decode())
        FakeGitHub.seen.append(form)
        code = form["code"][0]
        ok = code in GH_PEOPLE and form["client_secret"] == ["gh-secret"]
        self._json(200, {"access_token": "ght-" + code} if ok else {"error": "bad_verification_code"})

    def do_GET(self):
        FakeGitHub.seen.append(self.path)
        code = self.headers.get("Authorization", "").removeprefix("Bearer ght-")
        person = GH_PEOPLE.get(code)
        path = self.path.split("?")[0]
        if path == "/user" and person:
            self._json(200, {k: person[k] for k in ("id", "login", "name")})
        elif path == "/user/emails" and person:
            self._json(200, person["emails"])
        elif path == "/user/repos" and person:
            self._json(200, GH_REPOS)
        elif path == "/users/ada-dev/repos":
            self._json(200, [r for r in GH_REPOS if not r["private"]])
        elif path == "/repos/ada-dev/shop/branches":
            self._json(200, [{"name": "feature/x"}, {"name": "main"}])
        else:
            self._json(404, {"message": "Not Found"})


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k):
        return None


class Browser:
    """Keeps cookies between requests like a browser, and never follows redirects on its own."""

    def __init__(self, base):
        self.base, self.cookies, self.token = base, {}, ""
        self.opener = urllib.request.build_opener(NoRedirect)

    def go(self, path, body=None, token=True, **params):
        url = self.base + path + ("?" + urllib.parse.urlencode(params) if params else "")
        headers = {"Cookie": "; ".join(f"{k}={v}" for k, v in self.cookies.items())}
        if token and self.token:
            headers["X-Vibe-Token"] = self.token
        data = json.dumps(body).encode() if body is not None else None
        try:
            r = self.opener.open(urllib.request.Request(url, data=data, headers=headers), timeout=30)
        except urllib.error.HTTPError as e:
            r = e
        for raw in r.headers.get_all("Set-Cookie") or []:
            name, _, value = raw.split(";")[0].partition("=")
            self.cookies.pop(name, None) if "Max-Age=0" in raw else self.cookies.__setitem__(name, value)
        text = r.read().decode("utf-8")
        return r.status, r.headers, (json.loads(text) if path.startswith("/api") and text else text)

    def sign_in(self, code, provider="google"):
        _, headers, _ = self.go("/login/" + provider)
        state = urllib.parse.parse_qs(urllib.parse.urlparse(headers["Location"]).query)["state"][0]
        callback = "/auth/github/callback" if provider == "github" else "/auth/callback"
        status, headers, text = self.go(callback, code=code, state=state)
        if status == 302:
            page = self.go("/")[2]
            self.token = page.split('const TOKEN = "')[1].split('"')[0]
        return status, text


@pytest.fixture
def site(tmp_path):
    google = ThreadingHTTPServer(("127.0.0.1", 0), FakeGoogle)
    threading.Thread(target=google.serve_forever, daemon=True).start()
    g = f"http://127.0.0.1:{google.server_address[1]}"
    github = ThreadingHTTPServer(("127.0.0.1", 0), FakeGitHub)
    threading.Thread(target=github.serve_forever, daemon=True).start()
    gh = f"http://127.0.0.1:{github.server_address[1]}"
    FakeGitHub.seen.clear()
    cfg = hosted.Config({"GOOGLE_CLIENT_ID": "test-client", "GOOGLE_CLIENT_SECRET": "test-secret",
                         "GITHUB_CLIENT_ID": "gh-client", "GITHUB_CLIENT_SECRET": "gh-secret",
                         "VIBE_GITHUB_AUTH_URL": gh + "/authorize", "VIBE_GITHUB_TOKEN_URL": gh + "/token",
                         "VIBE_GITHUB_API_URL": gh,
                         "VIBE_HOSTED_URL": "http://vibe.test", "VIBE_HOSTED_SECRET": SECRET,
                         "VIBE_HOSTED_DATA": str(tmp_path / "data"), "VIBE_HOSTED_ALLOW_LOCAL_REPOS": "1",
                         "VIBE_GOOGLE_AUTH_URL": g + "/auth", "VIBE_GOOGLE_TOKEN_URL": g + "/token",
                         "VIBE_GOOGLE_USERINFO_URL": g + "/userinfo"})
    srv = hosted.make_server(cfg, port=0)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    FakeGoogle.seen.clear()
    yield f"http://127.0.0.1:{srv.server_address[1]}", cfg
    for s in (srv, google, github):
        s.shutdown()
        s.server_close()


def wait_ready(browser, timeout=60):
    for _ in range(timeout * 10):
        repos = browser.go("/api/repos")[2]["repos"]
        if all(r["status"] in ("ready", "failed") for r in repos):
            return repos
        time.sleep(0.1)
    raise AssertionError("repository never finished syncing")


def test_sign_in_with_google(site):
    base, cfg = site
    b = Browser(base)
    status, _, page = b.go("/")
    assert status == 200 and 'const MODE = "hosted"' in page and 'const USER = "";' in page   # signed out
    assert b.go("/api/repos")[0] == 401

    status, headers, _ = b.go("/login")
    sent = urllib.parse.parse_qs(urllib.parse.urlparse(headers["Location"]).query)
    assert status == 302 and headers["Location"].startswith(cfg.auth_url + "?")
    assert sent["client_id"] == ["test-client"] and sent["redirect_uri"] == ["http://vibe.test/auth/callback"]
    assert sent["scope"] == ["openid email profile"] and "client_secret" not in headers["Location"]
    assert "HttpOnly" in headers["Set-Cookie"] and "SameSite=Lax" in headers["Set-Cookie"]

    assert b.go("/auth/callback", code="code-ada", state="forged")[0] == 400      # state must match the cookie
    assert Browser(base).go("/auth/callback", code="code-ada", state=sent["state"][0])[0] == 400   # and the browser
    assert not FakeGoogle.seen                                                    # Google was never even asked

    assert b.sign_in("code-ada")[0] == 302
    assert FakeGoogle.seen[-1]["redirect_uri"] == ["http://vibe.test/auth/callback"]
    assert 'const USER = "ada@example.com";' in b.go("/")[2] and "vibe_oauth" not in b.cookies
    assert b.go("/api/repos")[2] == {"repos": []}

    assert b.go("/api/repos", token=False)[0] == 403                              # page token is required too
    assert b.go("/logout", body={})[0] == 200 and "vibe_session" not in b.cookies
    assert b.go("/api/repos")[0] == 401

    status, text = Browser(base).sign_in("code-unverified")
    assert status == 403 and "verified email" in text
    assert Browser(base).sign_in("code-nobody")[0] == 502


def test_sessions_cannot_be_forged_and_expire():
    cookie = hosted.make_session(SECRET, 7, now=1000.0)
    assert hosted.read_session(SECRET, cookie, now=2000.0) == 7
    assert hosted.read_session(SECRET, cookie, now=1000.0 + hosted.SESSION_DAYS * 86400 + 1) is None
    assert hosted.read_session("other-secret" * 4, cookie, now=2000.0) is None
    body, sig = cookie.split(".")
    forged = hosted.base64.urlsafe_b64encode(json.dumps({"uid": 1, "exp": 9e9}).encode()).decode()
    assert hosted.read_session(SECRET, f"{forged}.{sig}", now=2000.0) is None
    assert hosted.read_session(SECRET, "", now=2000.0) is None and hosted.read_session(SECRET, "junk", now=1.0) is None
    assert hosted.csrf_token(SECRET, 1) != hosted.csrf_token(SECRET, 2)


def test_add_a_repository_and_browse_its_map(site, tmp_path):
    base, cfg = site
    origin = evalkit.build_workspace(TASK_DIR, TASK, tmp_path / "shop")
    ada = Browser(base)
    ada.sign_in("code-ada")

    for bad in ("", "https://gitlab.com/a/b", "https://github.com/a", "http://github.com/a/b",
                "https://github.com/a/b/../../etc", "file:///etc/passwd", "--upload-pack=x"):
        status, _, out = ada.go("/api/repos", body={"url": bad})
        assert status == 400 and "public GitHub repository" in out["error"], bad
    assert hosted.parse_repo(cfg, "https://github.com/jamelski1/vibe-agent.git") == \
        ("https://github.com/jamelski1/vibe-agent", "", "jamelski1/vibe-agent")

    status, _, out = ada.go("/api/repos", body={"url": str(origin)})
    assert status == 200 and out["repos"][0]["status"] in ("queued", "working", "ready")
    rid = out["repos"][0]["id"]
    assert wait_ready(ada)[0]["status"] == "ready"
    assert ada.go("/api/repos", body={"url": str(origin)})[2]["error"] == "You have already added that repository."

    _, _, st = ada.go("/api/status", repo=rid)
    assert st["repo"] == str(rid) and st["name"] == "shop" and st["has_map"] and st["modules"] == 12
    assert str(tmp_path) not in json.dumps(st)                                    # no server paths leak
    _, _, m = ada.go("/api/module", repo=rid, name="tinyshop.cart")
    assert [t["module"] for t in m["tested_by"]] == ["tests.test_cart", "tests.test_orders"]
    assert ada.go("/api/find", repo=rid, q="discount")[2]["hits"][0]["signature"] == "apply_discount(amount, percent)"
    assert not (origin / ".vibe").exists()                                        # the user's repo is untouched

    # another signed-in user cannot see or touch it
    bob = Browser(base)
    bob.sign_in("code-bob")
    assert bob.go("/api/repos")[2] == {"repos": []}
    for path, body in (("/api/status", None), ("/api/modules", None)):
        assert bob.go(path, repo=rid)[0] == 404
    assert bob.go("/api/repos/remove", body={"id": rid})[0] == 404
    assert bob.go("/api/repos/refresh", body={"id": rid})[0] == 404
    assert ada.go("/api/status", repo="1 OR 1=1")[0] == 404

    # the code changes upstream; a refresh picks it up
    p = origin / "tinyshop" / "pricing.py"
    p.write_text(p.read_text(encoding="utf-8").replace("def tax_on(subtotal):", "def tax_on(subtotal, rate=TAX_RATE):"),
                 encoding="utf-8", newline="\n")
    import subprocess
    subprocess.run(["git", "-C", str(origin), *evalkit._GIT_ID, "commit", "-q", "-am", "Pass the rate"], check=True)
    assert ada.go("/api/repos/refresh", body={"id": rid})[0] == 200
    wait_ready(ada)
    sigs = [i["signature"] for i in ada.go("/api/module", repo=rid, name="tinyshop.pricing")[2]["interface"]]
    assert "tax_on(subtotal, rate=TAX_RATE)" in sigs

    clone = cfg.data / "repos" / str(rid)
    assert clone.is_dir() and ada.go("/api/repos/remove", body={"id": rid})[2] == {"repos": []}
    assert not clone.exists() and ada.go("/api/status", repo=rid)[0] == 404


def test_failed_fetch_allowlist_and_configuration(site, tmp_path):
    base, cfg = site
    b = Browser(base)
    b.sign_in("code-ada")
    empty = tmp_path / "not-a-repo"
    empty.mkdir()
    b.go("/api/repos", body={"url": str(empty)})
    row = wait_ready(b)[0]
    assert row["status"] == "failed" and "Could not fetch the repository" in row["error"]
    assert b.go("/api/status", repo=row["id"])[0] == 409

    cfg.allowed = {"bob@example.com"}
    status, text = Browser(base).sign_in("code-ada")
    assert status == 403 and "not been given access" in text
    assert Browser(base).sign_in("code-bob")[0] == 302

    assert hosted.Config({}).problems()[0] == "VIBE_HOSTED_URL is not set"
    assert "no sign-in provider is configured" in hosted.Config({}).problems()[-1]
    assert "GITHUB_CLIENT_ID and GITHUB_CLIENT_SECRET must be set together" in hosted.Config({"GITHUB_CLIENT_ID": "x"}).problems()
    only_github = hosted.Config({"GITHUB_CLIENT_ID": "a", "GITHUB_CLIENT_SECRET": "b", "VIBE_HOSTED_URL": "https://x",
                                 "VIBE_HOSTED_SECRET": SECRET})
    assert only_github.problems() == [] and only_github.providers() == ["github"]
    assert "at least 32 characters" in hosted.Config({"VIBE_HOSTED_SECRET": "short"}).problems()[-1]
    assert cfg.problems() == []
    with pytest.raises(web.ApiError):
        hosted.parse_repo(hosted.Config({}), str(empty))        # local paths are refused outside tests


def test_track_a_specific_branch_and_refresh_on_new_commits(site, tmp_path):
    import subprocess
    base, cfg = site
    git = lambda *a: subprocess.run(["git", "-C", str(origin), *evalkit._GIT_ID, *a], check=True, capture_output=True, text=True)
    origin = evalkit.build_workspace(TASK_DIR, TASK, tmp_path / "shop")
    git("checkout", "-q", "-b", "feature/coupons")
    (origin / "tinyshop" / "coupons.py").write_text('"""Coupon codes."""\n\n\ndef redeem(code):\n    return 10\n', encoding="utf-8")
    git("add", "-A")
    git("commit", "-q", "-m", "Add coupons")
    git("checkout", "-q", "main")

    # GitHub's own branch address is understood; an explicit branch wins; bad names are refused
    P = lambda url, branch="": hosted.parse_repo(cfg, url, branch)
    assert P("https://github.com/acme/shop/tree/feature/coupons") == ("https://github.com/acme/shop", "feature/coupons", "acme/shop")
    assert P("https://github.com/acme/shop/tree/dev/", "release-1.2")[1] == "release-1.2"
    for bad in ("--upload-pack=x", "a..b", "x y", "a//b", "ends/", "name.lock", "-n"):
        with pytest.raises(web.ApiError, match="valid branch"):
            P("https://github.com/acme/shop", bad)

    b = Browser(base)
    b.sign_in("code-ada")
    b.go("/api/repos", body={"url": str(origin)})                                  # default branch
    b.go("/api/repos", body={"url": str(origin), "branch": "feature/coupons"})     # same repo, another branch
    assert b.go("/api/repos", body={"url": str(origin), "branch": "feature/coupons"})[2]["error"] \
        == "You have already added that repository and branch."
    main_row, feat_row = sorted(wait_ready(b), key=lambda r: r["branch"])
    assert main_row["head"].startswith("main @ ") and feat_row["head"].startswith("feature/coupons @ ")
    names = lambda rid: {m["name"] for m in b.go("/api/modules", repo=rid)[2]["modules"]}
    assert "tinyshop.coupons" in names(feat_row["id"]) and "tinyshop.coupons" not in names(main_row["id"])
    assert b.go("/api/status", repo=feat_row["id"])[2]["head"] == feat_row["head"]

    b.go("/api/repos", body={"url": str(origin), "branch": "no-such-branch"})
    failed = [r for r in wait_ready(b) if r["status"] == "failed"]
    assert len(failed) == 1 and "branch 'no-such-branch' exists" in failed[0]["error"]

    # the refresh timer's work: nothing new means nothing happens; a new commit on one branch refreshes only it
    store = hosted.Store(cfg.data)
    assert hosted.refresh_changed(store) == []
    git("checkout", "-q", "feature/coupons")
    (origin / "tinyshop" / "coupons.py").write_text('"""Coupon codes."""\n\n\ndef redeem(code, amount):\n    return amount\n', encoding="utf-8")
    git("commit", "-q", "-am", "Redeem against an amount")
    git("checkout", "-q", "main")
    assert hosted.refresh_changed(store) == [feat_row["id"]]
    sigs = [i["signature"] for i in b.go("/api/module", repo=feat_row["id"], name="tinyshop.coupons")[2]["interface"]]
    assert sigs == ["redeem(code, amount)"] and hosted.refresh_changed(store) == []
    assert hosted.Config({"VIBE_HOSTED_REFRESH_MINUTES": "0"}).refresh_minutes == 0
    assert hosted.Config({"VIBE_HOSTED_REFRESH_MINUTES": "x"}).refresh_minutes == 30


def test_database_from_before_branches_is_upgraded(tmp_path):
    import sqlite3
    data = tmp_path / "data"
    data.mkdir()
    db = sqlite3.connect(data / "vibe.sqlite3")
    db.executescript("CREATE TABLE repos (id INTEGER PRIMARY KEY, user_id INTEGER NOT NULL, url TEXT NOT NULL,"
                     " name TEXT NOT NULL, status TEXT NOT NULL, error TEXT NOT NULL DEFAULT '', updated REAL NOT NULL,"
                     " UNIQUE(user_id, url));"
                     "INSERT INTO repos (user_id, url, name, status, updated) VALUES (1, 'https://github.com/a/b', 'a/b', 'ready', 1);")
    db.commit()
    db.close()
    store = hosted.Store(data)
    assert store.repos(1) == [{"id": 1, "url": "https://github.com/a/b", "name": "a/b", "branch": "", "head": "",
                               "status": "ready", "error": "", "updated": 1.0}]
    assert store.add_repo(1, "https://github.com/a/b", "a/b", "dev") == 2      # same repo, new branch, now allowed


def test_sign_in_with_github_and_pick_repositories(site, tmp_path):
    base, cfg = site
    b = Browser(base)
    page = b.go("/")[2]
    assert 'const PROVIDERS = ["google", "github"];' in page
    assert 'id="signin-github"' in page and "Sign in with GitHub" in page and 'id="signin-google"' in page

    status, headers, _ = b.go("/login/github")
    sent = urllib.parse.parse_qs(urllib.parse.urlparse(headers["Location"]).query)
    assert status == 302 and headers["Location"].startswith(cfg.gh_auth_url + "?")
    assert sent["client_id"] == ["gh-client"] and sent["redirect_uri"] == ["http://vibe.test/auth/github/callback"]
    assert sent["scope"] == ["read:user user:email"]                     # identity only: no repo scope
    assert b.go("/auth/github/callback", code="gh-ada", state="forged")[0] == 400
    assert b.go("/auth/callback", code="gh-ada", state=sent["state"][0])[0] == 502   # a GitHub code is no use at Google's door

    assert b.sign_in("gh-ada", "github")[0] == 302
    assert 'const USER = "ada@example.com";' in b.go("/")[2]              # the primary verified address
    me = b.go("/api/me")[2]
    assert (me["name"], me["email"], me["provider"], me["login"]) == ("Ada Dev", "ada@example.com", "github", "ada-dev")
    assert me["repos"] == 0 and me["max_repos"] == hosted.MAX_REPOS_PER_USER

    repos = b.go("/api/github/repos")[2]["repos"]
    assert repos == [{"full_name": "ada-dev/shop", "default_branch": "main"},
                     {"full_name": "ada-dev/tools", "default_branch": "trunk"}]   # the private one is never offered
    assert b.go("/api/github/branches", repo="ada-dev/shop")[2] == {"branches": ["feature/x", "main"]}
    assert b.go("/api/github/branches", repo="../../user")[0] == 400
    assert b.go("/api/github/branches", repo="ada-dev/missing")[0] == 502

    # a Google account is a separate account, with no GitHub picker
    g = Browser(base)
    g.sign_in("code-ada")
    assert g.go("/api/me")[2]["provider"] == "google"
    status, _, out = g.go("/api/github/repos")
    assert status == 409 and "Connect your GitHub account" in out["error"]

    status, text = Browser(base).sign_in("gh-noemail", "github")
    assert status == 403 and "verified primary email" in text
    assert Browser(base).sign_in("gh-nobody", "github")[0] == 502
    cfg.allowed = {"someone-else@example.com"}
    assert Browser(base).sign_in("gh-ada", "github")[0] == 403


def test_delete_account_removes_everything(site, tmp_path):
    base, cfg = site
    origin = evalkit.build_workspace(TASK_DIR, TASK, tmp_path / "shop")
    b = Browser(base)
    b.sign_in("gh-ada", "github")
    b.go("/api/repos", body={"url": str(origin)})
    rid = wait_ready(b)[0]["id"]
    clone = cfg.data / "repos" / str(rid)
    assert clone.is_dir() and b.go("/api/me")[2]["repos"] == 1

    assert b.go("/api/account/delete", body={}, token=False)[0] == 403    # needs the page token like any change
    assert b.go("/api/account/delete", body={})[0] == 200
    assert "vibe_session" not in b.cookies and not clone.exists()
    store = hosted.Store(cfg.data)
    assert store.repos(1) == [] and store.user(1) is None

    assert b.sign_in("gh-ada", "github")[0] == 302                        # signing in again starts a fresh, empty account
    assert b.go("/api/repos")[2] == {"repos": []}


def test_only_configured_providers_are_offered(tmp_path):
    cfg = hosted.Config({"GOOGLE_CLIENT_ID": "a", "GOOGLE_CLIENT_SECRET": "b", "VIBE_HOSTED_URL": "http://vibe.test",
                         "VIBE_HOSTED_SECRET": SECRET, "VIBE_HOSTED_DATA": str(tmp_path / "d"), "VIBE_HOSTED_REFRESH_MINUTES": "0"})
    srv = hosted.make_server(cfg, port=0)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        b = Browser(f"http://127.0.0.1:{srv.server_address[1]}")
        assert 'const PROVIDERS = ["google"];' in b.go("/")[2]
        assert b.go("/login/github")[0] == 404 and b.go("/login/google")[0] == 302 and b.go("/login")[0] == 302
        assert b.go("/auth/github/callback", code="x", state="y")[0] == 400
    finally:
        srv.shutdown()
        srv.server_close()


def test_github_login_allowlist(site):
    base, cfg = site
    parse = lambda value: hosted.Config({"VIBE_HOSTED_ALLOWED_GITHUB_LOGINS": value}).allowed_logins
    assert parse("") == set() and parse(" Jamelski1 , ada-dev,, ") == {"jamelski1", "ada-dev"}
    assert cfg.allowed_logins == set()

    # with a login list, the list alone decides: the email list is not consulted for GitHub
    cfg.allowed_logins, cfg.allowed = {"someone-else"}, {"ada@example.com"}
    status, text = Browser(base).sign_in("gh-ada", "github")
    assert status == 403 and "not been given access" in text
    cfg.allowed_logins, cfg.allowed = {"ada-dev"}, {"nobody@example.com"}
    assert Browser(base).sign_in("gh-ada", "github")[0] == 302
    cfg.allowed_logins = {"ADA-DEV".lower()}                              # logins compare without regard to case
    assert Browser(base).sign_in("gh-ada", "github")[0] == 302

    # the login list says nothing about Google, which keeps its own email rule
    assert Browser(base).sign_in("code-ada")[0] == 403
    cfg.allowed = {"ada@example.com"}
    assert Browser(base).sign_in("code-ada")[0] == 302

    # no login list: GitHub falls back to the email rule, using the verified primary address
    cfg.allowed_logins, cfg.allowed = set(), {"ada@example.com"}
    assert Browser(base).sign_in("gh-ada", "github")[0] == 302
    cfg.allowed = {"old@example.com"}                                     # verified but not primary: not the account's address
    assert Browser(base).sign_in("gh-ada", "github")[0] == 403
    cfg.allowed = set()                                                   # neither list: open, as with Google
    assert Browser(base).sign_in("gh-ada", "github")[0] == 302

    # an allow-listed login still needs a verified primary email to get an account
    cfg.allowed_logins = {"ghost"}
    assert Browser(base).sign_in("gh-noemail", "github")[0] == 403


def test_github_and_google_accounts_stay_separate(site, tmp_path):
    base, cfg = site
    local = tmp_path / "local-repo"
    local.mkdir()
    gh, go = Browser(base), Browser(base)
    gh.sign_in("gh-ada", "github")
    go.sign_in("code-ada")                                                # same email address, other provider
    assert gh.go("/api/me")[2]["email"] == go.go("/api/me")[2]["email"] == "ada@example.com"
    import sqlite3
    db = sqlite3.connect(cfg.data / "vibe.sqlite3")
    rows = db.execute("SELECT google_sub, provider, login FROM users ORDER BY id").fetchall()
    db.close()
    assert rows == [("github:501", "github", "ada-dev"), ("1001", "google", "")]
    gh.go("/api/repos", body={"url": str(local)})          # a local folder: no test reaches the network
    assert len(gh.go("/api/repos")[2]["repos"]) == 1 and go.go("/api/repos")[2] == {"repos": []}
    again = Browser(base)                                                 # signing in again reuses the same account
    again.sign_in("gh-ada", "github")
    assert len(again.go("/api/repos")[2]["repos"]) == 1


def test_google_account_can_connect_github_for_the_pickers(site):
    base, cfg = site
    b = Browser(base)
    assert b.go("/connect/github")[0] == 302 and b.go("/connect/github")[1]["Location"] == "/"   # not signed in: back to the start
    b.sign_in("code-ada")
    me = b.go("/api/me")[2]
    assert (me["provider"], me["login"], me["can_connect_github"]) == ("google", "", True)
    assert b.go("/api/github/repos")[0] == 409

    # the site's access lists do not apply to connecting: this person is already in
    cfg.allowed_logins = {"someone-else"}
    status, headers, _ = b.go("/connect/github")
    sent = urllib.parse.parse_qs(urllib.parse.urlparse(headers["Location"]).query)
    assert status == 302 and headers["Location"].startswith(cfg.gh_auth_url + "?")
    assert sent["redirect_uri"] == ["http://vibe.test/auth/github/callback"] and sent["scope"] == ["read:user user:email"]
    assert b.cookies["vibe_intent"] == "connect"
    assert b.go("/auth/github/callback", code="gh-ada", state="forged")[0] == 400
    status, headers, _ = b.go("/auth/github/callback", code="gh-ada", state=sent["state"][0])
    assert status == 302 and headers["Location"] == "/" and "vibe_intent" not in b.cookies and "vibe_oauth" not in b.cookies

    me = b.go("/api/me")[2]
    assert (me["provider"], me["email"], me["login"]) == ("google", "ada@example.com", "ada-dev")   # same account, now linked
    assert [r["full_name"] for r in b.go("/api/github/repos")[2]["repos"]] == ["ada-dev/shop", "ada-dev/tools"]
    assert b.go("/api/github/branches", repo="ada-dev/shop")[2] == {"branches": ["feature/x", "main"]}

    import sqlite3
    db = sqlite3.connect(cfg.data / "vibe.sqlite3")
    rows = db.execute("SELECT google_sub, provider, login FROM users").fetchall()
    db.close()
    assert rows == [("1001", "google", "ada-dev")]                          # one account; no GitHub account was created

    # signing in with Google again keeps the link; a restart falls back to GitHub's public listing
    again = Browser(base)
    again.sign_in("code-ada")
    assert again.go("/api/me")[2]["login"] == "ada-dev"
    assert any(p == "/user/repos?per_page=100&sort=pushed&visibility=public" for p in FakeGitHub.seen if isinstance(p, str))

    # a GitHub account with no verified email can still be connected; it could not sign in
    bob = Browser(base)
    bob.sign_in("code-bob")
    state = urllib.parse.parse_qs(urllib.parse.urlparse(bob.go("/connect/github")[1]["Location"]).query)["state"][0]
    assert bob.go("/auth/github/callback", code="gh-noemail", state=state)[0] == 302
    assert bob.go("/api/me")[2]["login"] == "ghost"

    # an intent cookie without a session connects nothing
    stray = Browser(base)
    stray.go("/login/github")
    stray.cookies["vibe_intent"] = "connect"
    assert stray.go("/auth/github/callback", code="gh-ada", state=stray.cookies["vibe_oauth"])[0] == 400

    # disconnect
    assert b.go("/api/github/disconnect", body={}, token=False)[0] == 403
    assert b.go("/api/github/disconnect", body={})[2] == {"login": ""}
    assert b.go("/api/me")[2]["login"] == "" and b.go("/api/github/repos")[0] == 409
    cfg.allowed_logins = set()
    gh = Browser(base)
    gh.sign_in("gh-ada", "github")
    me = gh.go("/api/me")[2]
    assert me["can_connect_github"] is False and gh.go("/api/github/disconnect", body={})[0] == 400
    assert gh.go("/api/me")[2]["login"] == "ada-dev"


def test_connected_login_lists_public_repositories_after_a_restart(site):
    """With no token in memory, the pickers use GitHub's public listing for the stored login."""
    base, cfg = site
    store = hosted.Store(cfg.data)
    uid = store.upsert_user("1001", "ada@example.com", "Ada")
    store.set_login(uid, "ada-dev")
    b = Browser(base)
    b.sign_in("code-ada")                                                   # Google sign-in: no GitHub token is held
    FakeGitHub.seen.clear()
    assert [r["full_name"] for r in b.go("/api/github/repos")[2]["repos"]] == ["ada-dev/shop", "ada-dev/tools"]
    assert FakeGitHub.seen == ["/users/ada-dev/repos?per_page=100&sort=pushed"]
