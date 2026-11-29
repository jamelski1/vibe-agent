"""Offline tests for programmatic access to the hosted site: API keys, /api/v1 and the MCP endpoint.

Reuses the hosted tests' stand-ins: a local fake Google and GitHub, and local git repositories."""
import json
import subprocess
import time
import urllib.error
import urllib.request

import pytest

from test_vibe_hosted import TASK, TASK_DIR, Browser, site, wait_ready  # noqa: F401  (site is a fixture)
from vibeagent import api, evalkit, hosted

M = "io.modelcontextprotocol/"
MODERN_META = {M + "protocolVersion": "2026-07-28", M + "clientCapabilities": {}, M + "clientInfo": {"name": "t", "version": "1"}}


def call(base, method, path, key=None, body=None, headers=None):
    h = dict(headers or {})
    if key:
        h["Authorization"] = "Bearer " + key
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(base + path, data=data, headers=h, method=method)
    try:
        r = urllib.request.urlopen(req, timeout=30)
    except urllib.error.HTTPError as e:
        r = e
    raw = r.read().decode("utf-8")
    return r.status, r.headers, (json.loads(raw) if raw else None)


def make_key(base, code="code-ada", provider="google", name="test key"):
    b = Browser(base)
    b.sign_in(code, provider)
    status, _, out = b.go("/api/keys", body={"name": name})
    assert status == 200
    return b, out["key"], out["keys"][-1]["id"]


def wait_api(base, key, timeout=60):
    for _ in range(timeout * 10):
        repos = call(base, "GET", "/api/v1/repos", key)[2]["repos"]
        if all(r["status"] in ("ready", "failed") for r in repos):
            return repos
        time.sleep(0.1)
    raise AssertionError("repository never finished syncing")


def test_api_keys_are_shown_once_hashed_and_revocable(site):
    base, cfg = site
    b, key, kid = make_key(base, name="  laptop agent  ")
    assert key.startswith("vibe_") and len(key) > 40
    listed = b.go("/api/keys")[2]
    assert listed["max_keys"] == api.MAX_KEYS
    assert [(k["name"], k["prefix"], k["last_used"]) for k in listed["keys"]] == [("laptop agent", key[:12], 0)]
    assert key not in json.dumps(listed)                                  # never sent again

    import sqlite3
    db = sqlite3.connect(cfg.data / "vibe.sqlite3")
    stored = db.execute("SELECT hash FROM api_keys").fetchall()
    db.close()
    assert stored == [(api.hash_key(key),)] and key not in stored[0][0]   # only the hash is kept

    assert call(base, "GET", "/api/v1/me", key)[2]["email"] == "ada@example.com"
    assert b.go("/api/keys")[2]["keys"][0]["last_used"] > 0

    for bad in (None, "vibe_wrong", "not-a-key", key + "x"):
        status, headers, out = call(base, "GET", "/api/v1/me", bad)
        assert status == 401 and headers["WWW-Authenticate"].startswith("Bearer") and "API key" in out["error"]
    assert b.go("/api/v1/me")[0] == 401                                   # a browser session is not an API key
    assert b.go("/api/keys", body={"name": "x"}, token=False)[0] == 403   # creating a key needs the page token

    for n in range(api.MAX_KEYS - 1):
        assert b.go("/api/keys", body={})[0] == 200
    status, _, out = b.go("/api/keys", body={})
    assert status == 400 and f"up to {api.MAX_KEYS} API keys" in out["error"]

    other, other_key, _ = make_key(base, "code-bob")
    assert other.go("/api/keys/revoke", body={"id": kid})[0] == 404       # someone else's key
    assert b.go("/api/keys/revoke", body={"id": kid})[0] == 200
    assert call(base, "GET", "/api/v1/me", key)[0] == 401                 # revoked: dead at once
    assert call(base, "GET", "/api/v1/me", other_key)[0] == 200

    b.go("/api/account/delete", body={})                                  # deleting the account kills its keys
    assert hosted.Store(cfg.data).keys(1) == []


def test_rest_api_manages_and_reads_repositories(site, tmp_path):
    base, cfg = site
    origin = evalkit.build_workspace(TASK_DIR, TASK, tmp_path / "shop")
    _, key, _ = make_key(base)

    assert call(base, "GET", "/api/v1/repos", key)[2] == {"repos": []}
    status, _, out = call(base, "POST", "/api/v1/repos", key, {"url": "https://gitlab.com/a/b"})
    assert status == 400 and "public GitHub repository" in out["error"]
    status, _, added = call(base, "POST", "/api/v1/repos", key, {"url": str(origin)})
    assert status == 201 and added["name"] == "shop" and added["status"] in ("queued", "working", "ready")
    rid = added["id"]
    assert call(base, "POST", "/api/v1/repos", key, {"url": str(origin)})[0] == 400       # already added
    assert wait_api(base, key)[0]["status"] == "ready"

    st = call(base, "GET", f"/api/v1/repos/{rid}", key)[2]
    assert st["status"] == "ready" and st["modules"] == 12 and st["drift"] == [] and st["head"].startswith("main @ ")
    assert str(tmp_path) not in json.dumps({**st, "url": ""})                              # no server paths
    mods = call(base, "GET", f"/api/v1/repos/{rid}/modules", key)[2]["modules"]
    assert "tinyshop.pricing" in [m["name"] for m in mods]
    cart = call(base, "GET", f"/api/v1/repos/{rid}/modules/tinyshop.cart", key)[2]
    assert [t["module"] for t in cart["tested_by"]] == ["tests.test_cart", "tests.test_orders"]
    assert call(base, "GET", f"/api/v1/repos/{rid}/modules/..%2F..%2Fstate", key)[0] == 404
    hits = call(base, "GET", f"/api/v1/repos/{rid}/functions?q=discount+percentage", key)[2]["hits"]
    assert hits[0]["signature"] == "apply_discount(amount, percent)"
    assert call(base, "GET", f"/api/v1/repos/{rid}/duplicates", key)[2] == {"identical": [], "similar": []}

    # another account's key sees none of it
    _, bob, _ = make_key(base, "code-bob")
    assert call(base, "GET", "/api/v1/repos", bob)[2] == {"repos": []}
    for method, path in (("GET", f"/api/v1/repos/{rid}"), ("GET", f"/api/v1/repos/{rid}/modules"),
                         ("DELETE", f"/api/v1/repos/{rid}"), ("POST", f"/api/v1/repos/{rid}/refresh")):
        assert call(base, method, path, bob, {} if method == "POST" else None)[0] == 404

    # upstream changes; a refresh through the API picks it up
    p = origin / "tinyshop" / "pricing.py"
    p.write_text(p.read_text(encoding="utf-8").replace("def tax_on(subtotal):", "def tax_on(subtotal, rate=TAX_RATE):"),
                 encoding="utf-8", newline="\n")
    subprocess.run(["git", "-C", str(origin), *evalkit._GIT_ID, "commit", "-q", "-am", "Pass the rate"], check=True)
    assert call(base, "POST", f"/api/v1/repos/{rid}/refresh", key, {})[0] == 202
    wait_api(base, key)
    pricing = call(base, "GET", f"/api/v1/repos/{rid}/modules/tinyshop.pricing", key)[2]
    assert "tax_on(subtotal, rate=TAX_RATE)" in [i["signature"] for i in pricing["interface"]]

    assert call(base, "GET", "/api/v1/nothing", key)[0] == 404
    assert call(base, "DELETE", "/api/v1/repos", key)[0] == 404
    clone = cfg.data / "repos" / str(rid)
    assert clone.is_dir() and call(base, "DELETE", f"/api/v1/repos/{rid}", key)[2]["removed"] == rid
    assert not clone.exists() and call(base, "GET", f"/api/v1/repos/{rid}", key)[0] == 404


def test_rate_limit_is_per_key():
    limiter = api.RateLimiter(limit=3)
    assert [limiter.allow(1, now=100.0) for _ in range(4)] == [True, True, True, False]
    assert limiter.allow(2, now=100.0)                                    # another key is unaffected
    assert limiter.allow(1, now=161.0)                                    # the next minute starts fresh


def test_rate_limit_answers_429(site):
    base, _ = site
    _, key, _ = make_key(base)
    statuses = [call(base, "GET", "/api/v1/me", key)[0] for _ in range(api.RATE_LIMIT + 1)]
    assert statuses[-1] == 429 and set(statuses[:-1]) == {200}
    assert call(base, "GET", "/api/v1/me", key)[1]["Retry-After"] == "60"


def rpc(base, key, method, params=None, mid=1, headers=None, raw=None):
    msg = raw if raw is not None else {"jsonrpc": "2.0", "id": mid, "method": method, **({"params": params} if params is not None else {})}
    return call(base, "POST", "/mcp", key, msg, {"Content-Type": "application/json", "Accept": "application/json, text/event-stream",
                                                 **(headers or {})})


def tool(base, key, name, args=None, **kw):
    status, _, out = rpc(base, key, "tools/call", {"name": name, "arguments": args or {}}, **kw)
    assert status == 200, out
    return out["result"]["isError"], out["result"]["content"][0]["text"]


def test_mcp_handshake_clients_can_use_every_tool(site, tmp_path):
    base, cfg = site
    origin = evalkit.build_workspace(TASK_DIR, TASK, tmp_path / "shop")
    _, key, _ = make_key(base)

    assert rpc(base, None, "initialize", {})[0] == 401
    assert call(base, "GET", "/mcp", key)[0] == 405 and call(base, "DELETE", "/mcp", key)[0] == 405
    assert rpc(base, key, "initialize", {}, headers={"Origin": "https://evil.example"})[0] == 403
    assert rpc(base, key, "initialize", {}, headers={"Origin": "http://vibe.test"})[0] == 200

    status, _, out = rpc(base, key, "initialize", {"protocolVersion": "2025-06-18", "capabilities": {},
                                                    "clientInfo": {"name": "t", "version": "1"}})
    res = out["result"]
    assert status == 200 and res["protocolVersion"] == "2025-06-18" and res["capabilities"] == {"tools": {}}
    assert res["serverInfo"]["name"] == "vibe-agent" and "get_architecture_map" in res["instructions"]
    assert "resultType" not in res                                         # older clients get the older shape
    assert rpc(base, key, "initialize", {"protocolVersion": "1999-01-01"})[2]["result"]["protocolVersion"] == "2025-11-25"

    status, _, out = rpc(base, key, None, raw={"jsonrpc": "2.0", "method": "notifications/initialized"})
    assert status == 202 and out is None
    assert rpc(base, key, "ping")[2] == {"jsonrpc": "2.0", "id": 1, "result": {}}

    tools = rpc(base, key, "tools/list")[2]["result"]["tools"]
    assert {t["name"] for t in tools} == {"list_repositories", "get_architecture_map", "get_module", "find_function",
                                          "list_duplicates", "add_repository", "refresh_repository", "remove_repository"}
    assert all(t["inputSchema"]["type"] == "object" and t["description"] for t in tools)
    assert next(t for t in tools if t["name"] == "remove_repository")["annotations"]["destructiveHint"] is True

    assert tool(base, key, "list_repositories") == (False, "No repositories are tracked yet. Use add_repository.")
    failed, text = tool(base, key, "add_repository", {"url": "ftp://nope"})
    assert failed and "public GitHub repository" in text
    failed, text = tool(base, key, "add_repository", {"url": str(origin)})
    assert not failed and "Added shop as repository 1" in text
    wait_api(base, key)
    assert "1: shop (default branch) - ready, mapped at main @ " in tool(base, key, "list_repositories")[1]

    failed, text = tool(base, key, "get_architecture_map", {"repository": "shop"})
    assert not failed and "# Architecture map" in text and "| `tinyshop.pricing` |" in text
    failed, text = tool(base, key, "get_module", {"repository": "1", "module": "tinyshop.pricing"})
    assert not failed and "## Public interface" in text and "`apply_discount(amount, percent)`" in text and "## Used by" in text
    failed, text = tool(base, key, "get_module", {"repository": "shop", "module": "../../state"})
    assert failed and "No module named" in text
    assert tool(base, key, "find_function", {"repository": "shop", "query": "reserve stock"})[1].startswith("tinyshop.inventory.Inventory.reserve(")
    assert "Try a synonym" in tool(base, key, "find_function", {"repository": "shop", "query": "kubernetes"})[1]
    assert "# Duplicate functions" in tool(base, key, "list_duplicates", {"repository": "shop"})[1]
    failed, text = tool(base, key, "get_architecture_map", {"repository": "nope/none"})
    assert failed and "No tracked repository matches 'nope/none'" in text and "1: shop" in text

    assert "Refreshing shop" in tool(base, key, "refresh_repository", {"repository": "shop"})[1]
    wait_api(base, key)
    clone = cfg.data / "repos" / "1"
    assert tool(base, key, "remove_repository", {"repository": "shop"}) == (False, "Removed shop.")
    assert not clone.exists()

    status, _, out = rpc(base, key, "tools/call", {"name": "format_disk", "arguments": {}})
    assert status == 200 and out["error"]["code"] == -32602 and "Unknown tool" in out["error"]["message"]
    assert rpc(base, key, "resources/list")[2]["error"]["code"] == -32601
    assert rpc(base, key, None, raw=[{"jsonrpc": "2.0", "id": 1, "method": "ping"}])[0] == 400     # no batches
    assert rpc(base, key, None, raw={"id": 1, "method": "ping"})[2]["error"]["code"] == -32600


def test_mcp_stateless_2026_clients(site):
    base, _ = site
    _, key, _ = make_key(base)
    meta = {"_meta": MODERN_META}

    status, _, out = rpc(base, key, "server/discover", meta, mid="discover-1")
    res = out["result"]
    assert status == 200 and out["id"] == "discover-1" and res["resultType"] == "complete"
    assert res["supportedVersions"][0] == "2026-07-28" and res["capabilities"] == {"tools": {}}
    assert res["ttlMs"] > 0 and res["cacheScope"] == "public" and res["_meta"][M + "serverInfo"]["name"] == "vibe-agent"

    res = rpc(base, key, "tools/list", meta)[2]["result"]                  # no initialize needed first
    assert res["resultType"] == "complete" and len(res["tools"]) == 8 and res["cacheScope"] == "public"
    res = rpc(base, key, "tools/call", {"name": "list_repositories", "arguments": {}, **meta},
              headers={"MCP-Protocol-Version": "2026-07-28", "Mcp-Method": "tools/call", "Mcp-Name": "list_repositories"})[2]["result"]
    assert res["resultType"] == "complete" and res["isError"] is False and res["content"][0]["type"] == "text"

    status, _, out = rpc(base, key, "tools/list", {"_meta": {**MODERN_META, M + "protocolVersion": "2030-01-01"}})
    assert status == 400 and out["error"]["code"] == -32022 and out["error"]["data"]["requested"] == "2030-01-01"
    assert "2026-07-28" in out["error"]["data"]["supported"]
    status, _, out = rpc(base, key, "tools/list", {"_meta": {M + "protocolVersion": "2026-07-28"}})
    assert status == 400 and out["error"]["code"] == -32602                # client capabilities are required
    status, _, out = rpc(base, key, "tools/call", {"name": "list_repositories", "arguments": {}, **meta},
                         headers={"Mcp-Name": "remove_repository"})
    assert status == 400 and out["error"]["code"] == -32020 and "does not match" in out["error"]["message"]
    assert rpc(base, key, "tools/list", meta, headers={"MCP-Protocol-Version": "2025-06-18"})[2]["error"]["code"] == -32020
    assert rpc(base, key, "nope/nothing", meta)[0] == 404
    status, _, out = rpc(base, key, "tools/call", {"name": "format_disk", "arguments": {}, **meta})
    assert status == 400 and out["error"]["code"] == -32602
