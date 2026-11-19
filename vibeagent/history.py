"""Provenance from git: for each file, what changed, when, and why."""
from __future__ import annotations

from pathlib import Path

from .scan import git

RECENT = 8  # commits kept per module
_REC, _FLD = "\x1e", "\x1f"


def head(repo: Path) -> str | None:
    out = git(repo, "rev-parse", "HEAD")
    return out.strip() if out else None


def is_ancestor(repo: Path, old: str) -> bool:
    return git(repo, "merge-base", "--is-ancestor", old, "HEAD") is not None


def log(repo: Path, since: str | None = None) -> dict[str, list[dict]]:
    """{path: [commit, ...]} newest first. With `since`, only commits after that revision."""
    args = ["log", "--name-only", "--date=short", f"--format={_REC}%h{_FLD}%ad{_FLD}%s{_FLD}%b{_FLD}"]
    if since:
        args.append(f"{since}..HEAD")
    out = git(repo, *args)
    by_path: dict[str, list[dict]] = {}
    for chunk in (out or "").split(_REC)[1:]:
        fields = chunk.split(_FLD)
        if len(fields) < 5:
            continue
        h, date, subject, body, files = fields[:5]
        why = " ".join(body.strip().split("\n\n")[0].split())
        why = "" if why.lower().startswith("co-authored-by") else why[:300]
        commit = {"hash": h, "date": date, "what": subject.strip(), "why": why}
        for f in files.strip().splitlines():
            if f.strip():
                by_path.setdefault(f.strip(), []).append(commit)
    return by_path


def provenance(commits: list[dict], previous: dict | None = None) -> dict:
    """Merge newly seen commits (newest first) in front of a module's stored history."""
    prev = previous or {"commits": 0, "first": "", "recent": []}
    seen = {c["hash"] for c in prev["recent"]}
    new = [c for c in commits if c["hash"] not in seen]
    recent = new + prev["recent"]
    return {
        "commits": prev["commits"] + len(new),
        "first": prev["first"] or (commits[-1]["date"] if commits else ""),
        "recent": recent[:RECENT],
    }
