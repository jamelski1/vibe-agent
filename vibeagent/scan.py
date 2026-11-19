"""Find a repository's Python modules and extract architecture facts from each with `ast`.

Nothing here runs or imports the target code.
"""
from __future__ import annotations

import ast
import hashlib
import subprocess
from pathlib import Path

SKIP_DIRS = {".git", ".vibe", "__pycache__", "node_modules", ".venv", "venv", "build", "dist", ".tox"}
SOURCE_ROOTS = ("src",)  # leading directories that are not part of the import path


def git(repo: Path, *args: str) -> str | None:
    """Run git in `repo`; None if git fails or the directory is not a repository."""
    try:
        p = subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True,
                           encoding="utf-8", errors="replace", timeout=120)
    except (OSError, subprocess.TimeoutExpired):
        return None
    return p.stdout if p.returncode == 0 else None


def list_sources(repo: Path, exclude: list[str]) -> list[str]:
    """Repo-relative posix paths of Python files, honouring .gitignore when git is available."""
    out = git(repo, "ls-files", "--cached", "--others", "--exclude-standard", "-z")
    if out is not None:
        paths = [p for p in out.split("\0") if p]
    else:
        paths = [p.relative_to(repo).as_posix() for p in repo.rglob("*.py")]
    keep = []
    for p in paths:
        parts = p.split("/")
        if not p.endswith(".py") or SKIP_DIRS & set(parts[:-1]):
            continue
        if any(p == e or p.startswith(e.rstrip("/") + "/") for e in exclude):
            continue
        if (repo / p).is_file():
            keep.append(p)
    return sorted(set(keep))


def module_name(path: str) -> str:
    parts = path[:-3].split("/")
    if len(parts) > 1 and parts[0] in SOURCE_ROOTS:
        parts = parts[1:]
    if parts[-1] == "__init__" and len(parts) > 1:
        parts = parts[:-1]
    return ".".join(parts)


def kind_of(path: str) -> str:
    parts = path.split("/")
    name = parts[-1]
    if name.startswith("test_") or name.endswith("_test.py") or name == "conftest.py" \
            or any(d in ("tests", "test") for d in parts[:-1]):
        return "test"
    return "package" if name == "__init__.py" else "source"


def content_hash(text: str) -> str:
    """Hash with line endings normalised, so a CRLF checkout is not reported as a change."""
    return hashlib.sha1(text.replace("\r\n", "\n").encode("utf-8")).hexdigest()[:16]


def _first_line(doc: str | None) -> str:
    if not doc:
        return ""
    para = doc.strip().split("\n\n")[0]
    return " ".join(line.strip() for line in para.splitlines()).strip()


def _signature(fn: ast.AST) -> str:
    sig = f"{fn.name}({ast.unparse(fn.args)})"
    if fn.returns is not None:
        sig += f" -> {ast.unparse(fn.returns)}"
    return ("async " if isinstance(fn, ast.AsyncFunctionDef) else "") + sig


def _interface(tree: ast.Module) -> list[dict]:
    exported = None
    for node in tree.body:
        if isinstance(node, ast.Assign) and any(isinstance(t, ast.Name) and t.id == "__all__" for t in node.targets):
            try:
                exported = set(ast.literal_eval(node.value))
            except (ValueError, TypeError):
                pass

    def public(name: str) -> bool:
        return name in exported if exported is not None else not name.startswith("_")

    items = []
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and public(node.name):
            items.append({"name": node.name, "kind": "function", "signature": _signature(node),
                          "doc": _first_line(ast.get_docstring(node))})
        elif isinstance(node, ast.ClassDef) and public(node.name):
            bases = ", ".join(ast.unparse(b) for b in node.bases)
            methods = [
                {"name": m.name, "signature": _signature(m), "doc": _first_line(ast.get_docstring(m))}
                for m in node.body
                if isinstance(m, (ast.FunctionDef, ast.AsyncFunctionDef))
                and (not m.name.startswith("_") or m.name == "__init__")
            ]
            items.append({"name": node.name, "kind": "class",
                          "signature": f"class {node.name}" + (f"({bases})" if bases else ""),
                          "doc": _first_line(ast.get_docstring(node)), "methods": methods})
        elif isinstance(node, (ast.Assign, ast.AnnAssign)):
            targets = node.targets if isinstance(node, ast.Assign) else [node.target]
            for t in targets:
                if isinstance(t, ast.Name) and t.id.isupper() and public(t.id):
                    items.append({"name": t.id, "kind": "constant", "signature": t.id, "doc": ""})
    return items


def _dotted(node: ast.AST) -> str | None:
    parts = []
    while isinstance(node, ast.Attribute):
        parts.append(node.attr)
        node = node.value
    if isinstance(node, ast.Name):
        return ".".join([node.id, *reversed(parts)])
    return None


def _imports(tree: ast.Module, name: str, is_package: bool, known: set[str]) -> tuple[dict, list[str]]:
    """Internal dependencies as {module: [names used]} and external top-level packages."""
    internal: dict[str, set[str]] = {}
    external: set[str] = set()
    aliases: dict[str, str] = {}  # local dotted prefix -> internal module it refers to
    pkg = name.split(".") if is_package else name.split(".")[:-1]

    def longest_known(dotted: str) -> str | None:
        parts = dotted.split(".")
        for i in range(len(parts), 0, -1):
            if ".".join(parts[:i]) in known:
                return ".".join(parts[:i])
        return None

    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for a in node.names:
                mod = longest_known(a.name)
                if mod is None:
                    external.add(a.name.split(".")[0])
                    continue
                internal.setdefault(mod, set())
                aliases[a.asname or a.name] = a.name
        elif isinstance(node, ast.ImportFrom):
            if node.level:
                base = pkg[: len(pkg) - (node.level - 1)] if node.level > 1 else pkg
                target = ".".join([*base, *(node.module.split(".") if node.module else [])])
            else:
                target = node.module or ""
            if longest_known(target) is None and not any(f"{target}.{a.name}" in known for a in node.names):
                if not node.level and target:
                    external.add(target.split(".")[0])
                continue
            for a in node.names:
                sub = f"{target}.{a.name}" if target else a.name
                if sub in known:  # `from pkg import module`
                    internal.setdefault(sub, set())
                    aliases[a.asname or a.name] = sub
                else:
                    mod = longest_known(target)
                    if mod:
                        internal.setdefault(mod, set()).add(a.name)

    # Names reached through a module alias, e.g. `pricing.total_with_tax` after `from shop import pricing`.
    for node in ast.walk(tree):
        if isinstance(node, ast.Attribute):
            d = _dotted(node)
            if not d:
                continue
            for local, target in aliases.items():
                if d.startswith(local + "."):
                    full = target + d[len(local):]
                    mod = longest_known(full)
                    if mod and mod in internal and len(full) > len(mod):
                        internal[mod].add(full[len(mod) + 1:].split(".")[0])
    internal.pop(name, None)
    return {m: sorted(v) for m, v in sorted(internal.items())}, sorted(external)


def analyse(repo: Path, path: str, known: set[str]) -> dict:
    """The derived facts for one module. `known` is the set of all module names in the repo."""
    text = (repo / path).read_text(encoding="utf-8", errors="replace")
    name = module_name(path)
    rec = {"name": name, "path": path, "kind": kind_of(path), "sha": content_hash(text),
           "lines": text.count("\n") + (1 if text and not text.endswith("\n") else 0),
           "summary": "", "interface": [], "depends_on": {}, "external": []}
    try:
        tree = ast.parse(text)
    except SyntaxError as e:
        rec["parse_error"] = f"line {e.lineno}: {e.msg}"
        return rec
    rec["summary"] = _first_line(ast.get_docstring(tree))
    rec["interface"] = _interface(tree)
    rec["depends_on"], rec["external"] = _imports(tree, name, path.endswith("__init__.py"), known)
    return rec
