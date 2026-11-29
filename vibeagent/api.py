"""Programmatic access to the hosted site: API keys, the versioned REST API, and an MCP endpoint.

Both interfaces authenticate with a personal API key sent as `Authorization: Bearer vibe_...`.
Keys are created in the account panel, shown once, and stored only as a SHA-256 hash.

REST API (`/api/v1`), JSON in and out:
    GET    /api/v1/me
    GET    /api/v1/repos                       list
    POST   /api/v1/repos                       add          {"url": ..., "branch": ...}
    GET    /api/v1/repos/{id}                  status
    DELETE /api/v1/repos/{id}                  remove
    POST   /api/v1/repos/{id}/refresh          re-fetch and re-map
    GET    /api/v1/repos/{id}/modules          every module
    GET    /api/v1/repos/{id}/modules/{name}   one module
    GET    /api/v1/repos/{id}/functions?q=     search the function index
    GET    /api/v1/repos/{id}/duplicates

MCP (`POST /mcp`), Streamable HTTP with plain JSON responses, tools only, stateless. It answers
clients of two generations on the same address: those that open with `initialize`
(2025-03-26 to 2025-11-25) and those of revision 2026-07-28, which send their protocol version
with every request and start with `server/discover`. One deliberate leniency: a 2026-07-28
request that omits the `MCP-Protocol-Version`, `Mcp-Method` or `Mcp-Name` header is accepted;
only a header that contradicts the body is refused. An API key is a custom authentication
scheme as far as MCP is concerned; the spec's OAuth flow is not implemented.

This module holds the logic and knows nothing about HTTP handlers; `hosted.py` does the routing
and passes in a `Site`, which is how it reaches storage and starts background fetches.
"""
from __future__ import annotations

import hashlib
import json
import re
import secrets
import threading
import time
from pathlib import Path

from . import __version__, layer, storage, web

KEY_PREFIX = "vibe_"
MAX_KEYS = storage.MAX_KEYS
RATE_LIMIT = 120          # requests per key per minute
MODERN = "2026-07-28"
LEGACY = ("2025-11-25", "2025-06-18", "2025-03-26", "2024-11-05")
META_VERSION = "io.modelcontextprotocol/protocolVersion"
META_CLIENT_CAPS = "io.modelcontextprotocol/clientCapabilities"
META_SERVER = "io.modelcontextprotocol/serverInfo"
SERVER_INFO = {"name": "vibe-agent", "title": "Vibe Agent", "version": __version__}
INSTRUCTIONS = ("Architecture maps of the user's GitHub repositories. Before changing code in one of them, call "
                "get_architecture_map, then get_module for the modules involved, and find_function before writing "
                "a new function. Maps describe the last fetched commit of the tracked branch; call "
                "refresh_repository if the branch has moved.")


class Site:
    """What this module needs from the hosted server."""

    def __init__(self, store, parse_repo, start_sync, remove_clone, max_repos: int):
        self.store, self.parse_repo, self.start_sync = store, parse_repo, start_sync
        self.remove_clone, self.max_repos = remove_clone, max_repos


# ------------------------------------------------------------------------- keys

def new_key() -> tuple[str, str, str]:
    """A fresh key as (the key itself, a short prefix safe to display, the hash to store)."""
    key = KEY_PREFIX + secrets.token_urlsafe(32)
    return key, key[:12], hash_key(key)


def hash_key(key: str) -> str:
    return hashlib.sha256(key.encode("utf-8")).hexdigest()


def bearer(header: str) -> str:
    """The key from an Authorization header, or '' if it is not a bearer key of ours."""
    scheme, _, value = (header or "").partition(" ")
    value = value.strip()
    return value if scheme.lower() == "bearer" and value.startswith(KEY_PREFIX) else ""


class RateLimiter:
    """Fixed one-minute windows per key. In memory, so it resets when the server restarts."""

    def __init__(self, limit: int = RATE_LIMIT):
        self.limit, self._seen, self._lock = limit, {}, threading.Lock()

    def allow(self, key_id: int, now: float | None = None) -> bool:
        window = int((time.time() if now is None else now) // 60)
        with self._lock:
            start, count = self._seen.get(key_id, (window, 0))
            if start != window:
                start, count = window, 0
            self._seen[key_id] = (start, count + 1)
            return count < self.limit


# -------------------------------------------------------------------- operations

def _ready(site: Site, user: dict, repo_id) -> tuple[dict, str]:
    row = site.store.repo(user["id"], repo_id)
    if row is None:
        raise web.ApiError("No such repository.", 404)
    if row["status"] != "ready":
        detail = f" It failed: {row['error']}" if row["status"] == "failed" else " It is still being fetched; try again shortly."
        raise web.ApiError("This repository has no map yet." + detail, 409)
    return row, str(site.store.map_dir(row["id"]))


def _public(row: dict) -> dict:
    return {k: row[k] for k in ("id", "name", "url", "branch", "head", "status", "error")}


def add_repo(site: Site, user: dict, url: str, branch: str = "") -> dict:
    clone_url, branch, name = site.parse_repo(str(url or ""), str(branch or ""))
    rid = site.store.add_repo(user["id"], clone_url, name, branch)
    site.start_sync(rid, clone_url, branch)
    return _public({**site.store.repo(user["id"], rid), "url": clone_url})


def remove_repo(site: Site, user: dict, repo_id) -> dict:
    row = site.store.repo(user["id"], repo_id)
    if row is None:
        raise web.ApiError("No such repository.", 404)
    site.store.remove_repo(row["id"])
    site.remove_clone(row["id"])
    return {"removed": row["id"], "name": row["name"], "branch": row["branch"]}


def refresh_repo(site: Site, user: dict, repo_id) -> dict:
    row = site.store.repo(user["id"], repo_id)
    if row is None:
        raise web.ApiError("No such repository.", 404)
    if row["status"] in ("queued", "working"):
        raise web.ApiError("This repository is already being fetched.", 409)
    site.store.set_status(row["id"], "queued")
    site.start_sync(row["id"], row["url"], row["branch"])
    return _public(site.store.repo(user["id"], row["id"]))


def repo_status(site: Site, user: dict, repo_id) -> dict:
    row = site.store.repo(user["id"], repo_id)
    if row is None:
        raise web.ApiError("No such repository.", 404)
    out = _public(row)
    if row["status"] == "ready":
        st = site.store.map_summary(row["id"])
        out.update({k: st[k] for k in ("modules", "source_modules", "functions", "duplicates", "drift", "notes") if k in st})
    return out


# ---------------------------------------------------------------------- REST API

_REPO = re.compile(r"/api/v1/repos/(\d+)(?:/(refresh|modules|functions|duplicates)(?:/(.+))?)?")


def rest(site: Site, user: dict, method: str, path: str, query, body: dict) -> tuple[int, dict]:
    """Route one /api/v1 call. Returns (HTTP status, JSON body). Raises web.ApiError for refusals."""
    if path == "/api/v1/me" and method == "GET":
        return 200, {"name": user["name"], "email": user["email"], "provider": user["provider"], "login": user["login"],
                     "repos": len(site.store.repos(user["id"])), "max_repos": site.max_repos}
    if path == "/api/v1/repos":
        if method == "GET":
            return 200, {"repos": [_public(r) for r in site.store.repos(user["id"])]}
        if method == "POST":
            return 201, add_repo(site, user, body.get("url", ""), body.get("branch", ""))
    m = _REPO.fullmatch(path)
    if m:
        rid, what, rest_ = m.group(1), m.group(2), m.group(3)
        if what is None and method == "GET":
            return 200, repo_status(site, user, rid)
        if what is None and method == "DELETE":
            return 200, remove_repo(site, user, rid)
        if what == "refresh" and method == "POST" and rest_ is None:
            return 202, refresh_repo(site, user, rid)
        if method == "GET" and what in ("modules", "functions", "duplicates"):
            _, clone = _ready(site, user, rid)
            if what == "modules":
                return 200, (web.module(clone, rest_) if rest_ else web.modules(clone))
            if rest_ is None:
                return 200, (web.find(clone, query("q")) if what == "functions" else web.duplicates(clone))
    raise web.ApiError("No such API endpoint, or the method is not allowed on it.", 404)


# --------------------------------------------------------------------------- MCP

def _schema(props: dict, required: list[str]) -> dict:
    return {"type": "object", "properties": props, "required": required, "additionalProperties": False}


_REPO_ARG = {"type": "string", "description": "The repository, as its id from list_repositories, or as owner/name, "
                                              "or owner/name@branch when several branches of it are tracked."}
TOOLS = [
    {"name": "list_repositories", "title": "List repositories",
     "description": "List the repositories this account tracks, with id, branch, mapped commit and status.",
     "inputSchema": _schema({}, []), "annotations": {"readOnlyHint": True}},
    {"name": "get_architecture_map", "title": "Get architecture map",
     "description": "The repository's architecture map: every module with its responsibility and dependencies. "
                    "Read this before changing code.",
     "inputSchema": _schema({"repository": _REPO_ARG}, ["repository"]), "annotations": {"readOnlyHint": True}},
    {"name": "get_module", "title": "Get module details",
     "description": "One module's responsibility, public interface with signatures, dependencies, the modules "
                    "and tests that use it, and its recent change history.",
     "inputSchema": _schema({"repository": _REPO_ARG, "module": {"type": "string", "description":
                             "Dotted module name as shown in the architecture map, e.g. shop.pricing"}},
                            ["repository", "module"]), "annotations": {"readOnlyHint": True}},
    {"name": "find_function", "title": "Find a function",
     "description": "Search every function and method by words in its name and description, to check whether "
                    "something already exists before writing it.",
     "inputSchema": _schema({"repository": _REPO_ARG, "query": {"type": "string", "description":
                             "Words describing what the function does, e.g. discount percentage"}},
                            ["repository", "query"]), "annotations": {"readOnlyHint": True}},
    {"name": "list_duplicates", "title": "List duplicate functions",
     "description": "Functions that are structural copies or near copies of each other.",
     "inputSchema": _schema({"repository": _REPO_ARG}, ["repository"]), "annotations": {"readOnlyHint": True}},
    {"name": "add_repository", "title": "Add a repository",
     "description": "Start tracking a public GitHub repository. The map is built in the background; call "
                    "list_repositories to see when its status is ready.",
     "inputSchema": _schema({"url": {"type": "string", "description": "https://github.com/owner/name"},
                             "branch": {"type": "string", "description": "Branch to track; omit for the default branch"}},
                            ["url"]), "annotations": {"readOnlyHint": False, "destructiveHint": False}},
    {"name": "refresh_repository", "title": "Refresh a repository",
     "description": "Fetch the tracked branch again and update the map. Runs in the background.",
     "inputSchema": _schema({"repository": _REPO_ARG}, ["repository"]),
     "annotations": {"readOnlyHint": False, "destructiveHint": False}},
    {"name": "remove_repository", "title": "Remove a repository",
     "description": "Stop tracking a repository and delete the site's copy of it. Nothing on GitHub is touched.",
     "inputSchema": _schema({"repository": _REPO_ARG}, ["repository"]),
     "annotations": {"readOnlyHint": False, "destructiveHint": True}},
]
_TOOL_NAMES = {t["name"] for t in TOOLS}


def _resolve(site: Site, user: dict, ref) -> dict:
    """Find one of the user's repositories from an id, `owner/name`, or `owner/name@branch`."""
    ref = str(ref or "").strip()
    rows = site.store.repos(user["id"])
    if ref.isdigit():
        hits = [r for r in rows if r["id"] == int(ref)]
    else:
        name, _, branch = ref.partition("@")
        hits = [r for r in rows if r["name"].lower() == name.lower() and (not branch or r["branch"] == branch)]
    if len(hits) == 1:
        return hits[0]
    tracked = ", ".join(f"{r['id']}: {r['name']}" + (f"@{r['branch']}" if r["branch"] else "") for r in rows) or "none"
    raise web.ApiError(("Several tracked branches match; name one as owner/name@branch or use the id. " if hits
                        else f"No tracked repository matches {ref!r}. ") + f"Tracked: {tracked}.")


def _describe(r: dict) -> str:
    line = f"{r['id']}: {r['name']}" + (f" (branch {r['branch']})" if r["branch"] else " (default branch)")
    line += f" - {r['status']}" + (f", mapped at {r['head']}" if r["head"] else "")
    return line + (f" - {r['error']}" if r["error"] else "")


def call_tool(site: Site, user: dict, name: str, args: dict) -> str:
    """Run one tool and return its text. Raises web.ApiError with a message the agent can act on."""
    if name == "list_repositories":
        rows = site.store.repos(user["id"])
        return "\n".join(_describe(r) for r in rows) if rows else "No repositories are tracked yet. Use add_repository."
    if name == "add_repository":
        row = add_repo(site, user, args.get("url", ""), args.get("branch", ""))
        return (f"Added {row['name']} as repository {row['id']}. Its map is being built; call list_repositories "
                "and wait for status ready before reading it.")
    row = _resolve(site, user, args.get("repository"))
    if name == "remove_repository":
        remove_repo(site, user, row["id"])
        return f"Removed {row['name']}" + (f"@{row['branch']}" if row["branch"] else "") + "."
    if name == "refresh_repository":
        refresh_repo(site, user, row["id"])
        return f"Refreshing {row['name']}. Call list_repositories to see when it is ready again."
    _, clone = _ready(site, user, row["id"])
    vibe = Path(clone) / layer.VIBE
    if name == "get_architecture_map":
        return f"Repository {row['name']}, mapped at {row['head']}.\n\n" + (layer._read(vibe / "MAP.md") or "")
    if name == "list_duplicates":
        return layer._read(vibe / "DUPLICATES.md") or ""
    if name == "get_module":
        module = str(args.get("module", ""))
        web.module(clone, module)   # refuses anything that is not a module in the map, so no path is ever built from it otherwise
        return layer._read(vibe / "modules" / f"{module}.md") or ""
    hits = web.find(clone, str(args.get("query", "")))["hits"]
    if not hits:
        return "No function name, description or module matches those words. Try a synonym before writing a new one."
    return "\n".join(f"{h['module']}.{h['signature']}  [{h['path']}:{h['line']}]" + (f"\n    {h['doc']}" if h["doc"] else "")
                     for h in hits)


def _error(mid, code: int, message: str, data=None) -> dict:
    err = {"code": code, "message": message}
    if data is not None:
        err["data"] = data
    return {"jsonrpc": "2.0", "id": mid, "error": err}


def mcp(site: Site, user: dict, message, headers) -> tuple[int, dict | None]:
    """Answer one MCP message. Returns (HTTP status, JSON-RPC response or None for 'no body')."""
    if not isinstance(message, dict) or message.get("jsonrpc") != "2.0" or not isinstance(message.get("method"), str):
        return 400, _error(None, -32600, "Expected a single JSON-RPC 2.0 request or notification.")
    method, mid = message["method"], message.get("id")
    params = message.get("params") if isinstance(message.get("params"), dict) else {}
    if "id" not in message:
        return 202, None                                   # notifications are accepted and need no reply

    meta = params.get("_meta") if isinstance(params.get("_meta"), dict) else {}
    modern = META_VERSION in meta or method == "server/discover"
    if modern:
        version = meta.get(META_VERSION)
        if version != MODERN:
            return 400, _error(mid, -32022, "Unsupported protocol version.",
                               {"supported": [MODERN, *LEGACY], "requested": version})
        if method != "server/discover" and not isinstance(meta.get(META_CLIENT_CAPS), dict):
            return 400, _error(mid, -32602, f"Missing required _meta field {META_CLIENT_CAPS}.")
        for header, expected in (("MCP-Protocol-Version", version), ("Mcp-Method", method),
                                 ("Mcp-Name", params.get("name") if method == "tools/call" else None)):
            got = headers.get(header)
            if got is not None and expected is not None and got != expected:
                return 400, _error(mid, -32020, f"Header mismatch: {header} header value {got!r} does not match body value {expected!r}")

    def ok(result: dict) -> tuple[int, dict]:
        if modern:
            result = {"resultType": "complete", **result, "_meta": {META_SERVER: SERVER_INFO}}
        return 200, {"jsonrpc": "2.0", "id": mid, "result": result}

    if method == "initialize":
        asked = params.get("protocolVersion")
        return ok({"protocolVersion": asked if asked in LEGACY else LEGACY[0], "capabilities": {"tools": {}},
                   "serverInfo": SERVER_INFO, "instructions": INSTRUCTIONS})
    if method == "server/discover":
        return ok({"supportedVersions": [MODERN, *LEGACY], "capabilities": {"tools": {}}, "instructions": INSTRUCTIONS,
                   "ttlMs": 3600000, "cacheScope": "public"})
    if method == "ping":
        return ok({})
    if method == "tools/list":
        return ok({"tools": TOOLS, **({"ttlMs": 3600000, "cacheScope": "public"} if modern else {})})
    if method == "tools/call":
        name, args = params.get("name"), params.get("arguments")
        if name not in _TOOL_NAMES:
            return (400 if modern else 200), _error(mid, -32602, f"Unknown tool: {name}")
        try:
            text, failed = call_tool(site, user, name, args if isinstance(args, dict) else {}), False
        except web.ApiError as e:                          # a refusal the agent can read and act on
            text, failed = str(e), True
        except Exception as e:
            text, failed = f"The tool failed on the server ({type(e).__name__}).", True
        return ok({"content": [{"type": "text", "text": text}], "isError": failed})
    return (404 if modern else 200), _error(mid, -32601, f"Method not found: {method}")
