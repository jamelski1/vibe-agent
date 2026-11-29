"""Repo-wide function index and structural duplicate detection, from the same AST the map uses.

Each function gets two fingerprints:
    shape   hash of its body with docstring removed and local names replaced by placeholders;
            equal shapes mean the same code even when the function and its variables are renamed
    sketch  a small sample of hashed 5-node windows over a looser form of the body (literal
            values ignored); the overlap of two sketches estimates how similar two functions are

This finds copies and lightly edited copies. It cannot tell that two differently written
functions do the same thing.
"""
from __future__ import annotations

import ast
import hashlib
import re
import zlib

MIN_SIZE = 25      # AST nodes; smaller functions are too generic to call duplicates
NEAR = 0.80        # estimated similarity at or above which two functions are reported
SKETCH = 32        # hashed windows kept per function
WINDOW = 5


def first_line(doc: str | None) -> str:
    """First paragraph of a docstring as one line."""
    if not doc:
        return ""
    return " ".join(line.strip() for line in doc.strip().split("\n\n")[0].splitlines()).strip()


def signature(fn) -> str:
    """`name(args) -> returns` for a function node."""
    sig = f"{fn.name}({ast.unparse(fn.args)})"
    if fn.returns is not None:
        sig += f" -> {ast.unparse(fn.returns)}"
    return ("async " if isinstance(fn, ast.AsyncFunctionDef) else "") + sig


def _locals(fn) -> set[str]:
    names = {a.arg for a in ast.walk(fn.args) if isinstance(a, ast.arg)}
    for node in ast.walk(fn):
        if isinstance(node, ast.Name) and isinstance(node.ctx, (ast.Store, ast.Del)):
            names.add(node.id)
    return names


def _tokens(fn, exact: bool) -> list[str]:
    """The function as a flat sequence of node labels in source order."""
    local, order, out = _locals(fn), {}, []

    def name(n: str) -> str:
        if n not in local:
            return n  # globals, builtins and called functions keep their identity
        return f"L{order.setdefault(n, len(order))}" if exact else "L"

    def visit(node) -> None:
        if isinstance(node, (ast.Load, ast.Store, ast.Del)):
            return
        label = type(node).__name__
        if isinstance(node, ast.Name):
            label = name(node.id)
        elif isinstance(node, ast.arg):
            label = name(node.arg)
        elif isinstance(node, ast.Attribute):
            label = "." + node.attr
        elif isinstance(node, ast.keyword):
            label = f"kw:{node.arg}"
        elif isinstance(node, ast.Constant):
            label = repr(node.value) if exact else type(node.value).__name__
        out.append(label)
        for child in ast.iter_child_nodes(node):
            if isinstance(node, ast.arg):
                continue  # annotations do not change behaviour
            visit(child)

    visit(fn.args)
    body = fn.body
    if body and isinstance(body[0], ast.Expr) and isinstance(getattr(body[0], "value", None), ast.Constant) \
            and isinstance(body[0].value.value, str):
        body = body[1:]
    for stmt in body:
        visit(stmt)
    return out


def fingerprint(fn) -> dict:
    exact, loose = _tokens(fn, True), _tokens(fn, False)
    windows = {zlib.crc32(" ".join(loose[i:i + WINDOW]).encode()) for i in range(max(1, len(loose) - WINDOW + 1))}
    return {"size": len(exact),
            "shape": hashlib.sha1(" ".join(exact).encode()).hexdigest()[:16],
            "sketch": "".join(f"{h:08x}" for h in sorted(windows)[:SKETCH])}


def collect(tree: ast.Module) -> list[dict]:
    """Every top-level function and every method, public or private, with its fingerprints."""
    out = []

    def add(fn, prefix: str = "") -> None:
        out.append({"name": prefix + fn.name, "signature": signature(fn), "line": fn.lineno,
                    "doc": first_line(ast.get_docstring(fn)), **fingerprint(fn)})

    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            add(node)
        elif isinstance(node, ast.ClassDef):
            for m in node.body:
                if isinstance(m, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    add(m, node.name + ".")
    return out


# ------------------------------------------------------------------- duplicates

def _sketch(s: str) -> set[int]:
    return {int(s[i:i + 8], 16) for i in range(0, len(s), 8)}


def similarity(a: set[int], b: set[int]) -> float:
    """Estimated Jaccard similarity of two functions from their sketches."""
    union = sorted(a | b)[:SKETCH]
    return sum(1 for x in union if x in a and x in b) / len(union) if union else 0.0


def duplicates(modules: dict) -> dict:
    """{"identical": [[id, ...]], "similar": [[id, id, score]]} over non-test modules.

    An id is "module:qualified_name". Functions below MIN_SIZE are ignored.
    """
    funcs = [(f"{name}:{f['name']}", f) for name, rec in sorted(modules.items()) if rec["kind"] != "test"
             for f in rec.get("functions", []) if f["size"] >= MIN_SIZE]
    by_shape: dict[str, list[str]] = {}
    for fid, f in funcs:
        by_shape.setdefault(f["shape"], []).append(fid)
    identical = sorted(sorted(g) for g in by_shape.values() if len(g) > 1)
    sketches = [(fid, f["shape"], f["size"], _sketch(f["sketch"])) for fid, f in funcs]
    similar = []
    for i, (a, sa, na, ka) in enumerate(sketches):
        for b, sb, nb, kb in sketches[i + 1:]:
            if sa == sb or min(na, nb) / max(na, nb) < NEAR:
                continue
            score = similarity(ka, kb)
            if score >= NEAR:
                similar.append([a, b, round(score, 2)])
    return {"identical": identical, "similar": sorted(similar, key=lambda p: (-p[2], p[0], p[1]))}


def new_duplicates(old: dict, new: dict) -> list[str]:
    """Readable lines for duplicates present in `new` but not in `old`."""
    seen = {tuple(g) for g in old.get("identical", [])} | {(a, b) for a, b, _ in old.get("similar", [])}
    out = [" and ".join(f"`{m}`" for m in g) + " have identical structure"
           for g in new["identical"] if tuple(g) not in seen]
    out += [f"`{a}` and `{b}` are {int(s * 100)}% similar" for a, b, s in new["similar"] if (a, b) not in seen]
    return out


# -------------------------------------------------------------------- rendering

def qualified(f: dict, module: str = "") -> str:
    """A function's signature with its class (and optionally module) in front of the name."""
    short = f["name"].split(".")[-1]
    return f["signature"].replace(short, ".".join(x for x in (module, f["name"]) if x), 1)


def _where(modules: dict, fid: str) -> str:
    mod, fn = fid.split(":", 1)
    line = next((f["line"] for f in modules[mod]["functions"] if f["name"] == fn), 0)
    return f"`{mod}.{fn}` (`{modules[mod]['path']}:{line}`)"


def render_functions(modules: dict) -> str:
    src = {n: r for n, r in sorted(modules.items()) if r["kind"] != "test" and r.get("functions")}
    L = ["# Function index", "",
         "<!-- Generated by vibe; do not edit. Run `vibe update` after changing code. -->", "",
         f"{sum(len(r['functions']) for r in src.values())} function(s) and method(s) in {len(src)} source "
         "module(s), private ones included. Search this file, or run `vibe find . <words>`, before "
         "writing a new function. Structural duplicates are listed in `.vibe/DUPLICATES.md`."]
    for name, rec in src.items():
        L += ["", f"## {name}", "", f"`{rec['path']}`", ""]
        for f in rec["functions"]:
            L.append(f"- `{qualified(f)}` (line {f['line']})" + (f" — {f['doc']}" if f["doc"] else ""))
    return "\n".join(L) + "\n"


def render_duplicates(modules: dict, dups: dict) -> str:
    L = ["# Duplicate functions", "",
         "<!-- Generated by vibe; do not edit. Run `vibe update` after changing code. -->", "",
         f"Functions in source modules whose bodies have the same structure once local names are "
         f"ignored, or are at least {int(NEAR * 100)}% similar. Functions under {MIN_SIZE} syntax nodes "
         "are skipped. This catches copies and edited copies; it does not catch two different "
         "implementations of the same behaviour.", "", "## Identical structure", ""]
    for group in dups["identical"]:
        L += [f"- {_where(modules, group[0])}"] + [f"  - same as {_where(modules, fid)}" for fid in group[1:]]
    if not dups["identical"]:
        L.append("_None found._")
    L += ["", "## Similar", ""]
    L += [f"- {int(s * 100)}%: {_where(modules, a)} and {_where(modules, b)}" for a, b, s in dups["similar"]]
    if not dups["similar"]:
        L.append("_None found._")
    return "\n".join(L) + "\n"


# ----------------------------------------------------------------------- search

def _words(text: str) -> set[str]:
    parts = re.findall(r"[A-Za-z][a-z0-9]*|[0-9]+", text.replace("_", " "))
    return {p.lower() for p in parts if len(p) > 1}


def _match(want: set[str], have: set[str]) -> set[str]:
    """Query words found in `have`, allowing one to be a prefix of the other (discount/discounts)."""
    return {q for q in want for w in have
            if q == w or (len(q) >= 4 and w.startswith(q)) or (len(w) >= 4 and q.startswith(w))}


def find(modules: dict, query: list[str], limit: int = 15) -> list[dict]:
    """Functions ranked by how many query words appear in their name, description or module."""
    want = set().union(*(_words(q) for q in query)) if query else set()
    hits = []
    for mod, rec in sorted(modules.items()):
        if rec["kind"] == "test":
            continue
        for f in rec.get("functions", []):
            in_name = _match(want, _words(f["name"]))
            matched = in_name | _match(want, _words(f["doc"]) | _words(mod))
            if matched:
                hits.append({"score": 2 * len(in_name) + len(matched), "module": mod, "path": rec["path"], **f,
                             "matched": sorted(matched)})
    return sorted(hits, key=lambda h: (-h["score"], h["module"], h["line"]))[:limit]
