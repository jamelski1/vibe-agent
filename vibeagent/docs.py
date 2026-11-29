"""The documentation section served at /docs by both `vibe web` and `vibe serve`.

Pages are Markdown files in `vibeagent/docs_pages/`, listed in NAV below, and rendered by a small renderer
written for exactly the Markdown they use: headings, paragraphs, fenced code, lists, tables, and
`> **Note:**` style callouts, with `code`, **bold** and [links](url) inline. Everything else is
escaped, so page text can never inject markup.

Each page is also available as plain Markdown at /docs/<slug>.md, and /llms.txt lists them all, so
AI agents can read the documentation without parsing HTML.
"""
from __future__ import annotations

import html
import re
from pathlib import Path

from . import __version__

DIR = Path(__file__).with_name("docs_pages")
TEMPLATE = Path(__file__).with_name("docs.html")

# (group, one-line description, [(slug, title, description)])
NAV = [
    ("Get started", "What Vibe Agent is and the two ways to use it.", [
        ("introduction", "Introduction", "What an architecture map is and why agents need one."),
        ("quickstart-hosted", "Quickstart: hosted site", "Sign in, add a repository, read its map."),
        ("quickstart-local", "Quickstart: your own machine", "Install the vibe command and map a local repository."),
    ]),
    ("Concepts", "What gets written, and how it stays true.", [
        ("architecture-map", "The architecture map", "The files in .vibe/ and what each section means."),
        ("functions-and-duplicates", "Function index and duplicates", "Find existing code and spot copies."),
        ("keeping-maps-current", "Keeping maps current", "Maintenance, watching, commit hooks and CI."),
    ]),
    ("Hosted site", "Using the website.", [
        ("accounts", "Accounts and sign-in", "Google, GitHub, connecting the two, and deleting your account."),
        ("repositories", "Repositories and branches", "Adding, tracking a branch, refreshing and removing."),
    ]),
    ("Agents and programs", "Give an AI agent or a script access to your maps.", [
        ("api-keys", "API keys", "Create, use and revoke keys."),
        ("rest-api", "REST API", "Every endpoint under /api/v1, with examples."),
        ("mcp-server", "MCP server", "Connect an AI agent and the tools it gets."),
        ("agents-in-a-repo", "Agents working in a repository", "README-AI.md and how an agent uses a local map."),
    ]),
    ("Reference", "Look things up.", [
        ("cli", "Command reference", "Every vibe command."),
        ("self-hosting", "Self-hosting", "Run the site yourself: configuration, database, deployment."),
        ("limits", "Limits and known gaps", "What Vibe Agent does not do yet."),
    ]),
]
PAGES = [(slug, title, desc, group) for group, _, pages in NAV for slug, title, desc in pages]
BY_SLUG = {p[0]: p for p in PAGES}
COMMON_TASKS = [
    ("Map my first repository on the site", "quickstart-hosted"),
    ("Install the vibe command", "quickstart-local"),
    ("Track a specific branch", "repositories"),
    ("Connect Claude Code to my maps", "mcp-server"),
    ("Create an API key", "api-keys"),
    ("Check whether a function already exists", "functions-and-duplicates"),
    ("Refresh the map on every commit", "keeping-maps-current"),
    ("Connect GitHub to a Google sign-in", "accounts"),
    ("Keep data across restarts", "self-hosting"),
]


# ---------------------------------------------------------------------- Markdown

def _inline(text: str) -> str:
    """Escape, then apply the three inline forms. Code spans are set aside so nothing inside them changes."""
    spans: list[str] = []

    def stash(m: re.Match) -> str:
        spans.append(f"<code>{html.escape(m.group(1))}</code>")
        return f"\x00{len(spans) - 1}\x00"

    text = html.escape(re.sub(r"`([^`]+)`", stash, text), quote=True)
    text = re.sub(r"\*\*([^*]+)\*\*", r"<strong>\1</strong>", text)
    text = re.sub(r"\[([^\]]+)\]\(((?:https?://|/|#)[^)\s]*)\)", r'<a href="\2">\1</a>', text)
    return re.sub(r"\x00(\d+)\x00", lambda m: spans[int(m.group(1))], text)


def _slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-") or "section"


def render_markdown(md: str) -> tuple[str, list[tuple[str, str]]]:
    """HTML for a page, and its second-level headings as (id, text) for the "on this page" list."""
    out: list[str] = []
    toc: list[tuple[str, str]] = []
    used: set[str] = set()
    lines = md.replace("\r\n", "\n").split("\n")
    i = 0
    while i < len(lines):
        line = lines[i]
        if not line.strip():
            i += 1
        elif line.startswith("```"):
            lang, body = line[3:].strip(), []
            i += 1
            while i < len(lines) and not lines[i].startswith("```"):
                body.append(lines[i])
                i += 1
            i += 1
            label = f'<span class="lang">{html.escape(lang)}</span>' if lang else ""
            out.append(f'<div class="code">{label}<pre><code>{html.escape(chr(10).join(body))}</code></pre></div>')
        elif m := re.match(r"(#{1,3}) (.+)", line):
            level, text = len(m.group(1)), m.group(2).strip()
            anchor = base = _slug(text)
            n = 2
            while anchor in used:               # two headings with the same words still get distinct ids
                anchor, n = f"{base}-{n}", n + 1
            used.add(anchor)
            if level == 2:
                toc.append((anchor, text))
            out.append(f'<h{level} id="{anchor}">{_inline(text)}</h{level}>' if level > 1 else f"<h1>{_inline(text)}</h1>")
            i += 1
        elif line.startswith("> "):
            body = []
            while i < len(lines) and lines[i].startswith(">"):
                body.append(lines[i][1:].strip())
                i += 1
            text = " ".join(body)
            kind = "warn" if text.startswith(("**Warning", "**Important")) else "note"
            out.append(f'<div class="callout {kind}">{_inline(text)}</div>')
        elif line.startswith("|") and i + 1 < len(lines) and re.match(r"\|[\s:|-]+\|\s*$", lines[i + 1]):
            cells = lambda row: [c.strip() for c in row.strip().strip("|").split("|")]
            head = cells(line)
            i += 2
            rows = []
            while i < len(lines) and lines[i].startswith("|"):
                rows.append(cells(lines[i]))
                i += 1
            out.append('<div class="table"><table><thead><tr>' + "".join(f"<th>{_inline(c)}</th>" for c in head)
                       + "</tr></thead><tbody>"
                       + "".join("<tr>" + "".join(f"<td>{_inline(c)}</td>" for c in r) + "</tr>" for r in rows)
                       + "</tbody></table></div>")
        elif m := re.match(r"(- |\d+\. )", line):
            ordered = m.group(1)[0].isdigit()
            marker = r"\d+\. " if ordered else r"- "
            items: list[str] = []
            while i < len(lines) and (re.match(marker, lines[i]) or (lines[i].startswith("  ") and items)):
                if re.match(marker, lines[i]):
                    items.append(re.sub("^" + marker, "", lines[i]))
                else:
                    items[-1] += " " + lines[i].strip()
                i += 1
            tag = "ol" if ordered else "ul"
            out.append(f"<{tag}>" + "".join(f"<li>{_inline(x)}</li>" for x in items) + f"</{tag}>")
        else:
            para = []
            while i < len(lines) and lines[i].strip() and not re.match(r"(```|#{1,3} |> |\||- |\d+\. )", lines[i]):
                para.append(lines[i].strip())
                i += 1
            out.append(f"<p>{_inline(' '.join(para))}</p>")
    return "\n".join(out), toc


# ------------------------------------------------------------------------- pages

def source(slug: str, site: str) -> str | None:
    """A page's Markdown with the site address filled in, or None if there is no such page."""
    if slug not in BY_SLUG:
        return None
    return (DIR / f"{slug}.md").read_text(encoding="utf-8").replace("\r\n", "\n").replace("{{SITE}}", site)


def _landing(site: str) -> str:
    L = ["# Vibe Agent documentation", "",
         "Vibe Agent builds an architecture map of a repository and keeps it current, so AI coding agents start "
         "from one shared picture of the code instead of rebuilding it every session.", "",
         "## Start here", "",
         f"The quickest way is the hosted site: [sign in]({site}/), add a public GitHub repository, and read its map. "
         "To map code on your own machine instead, install the command:", "",
         "```bash", "git clone https://github.com/jamelski1/vibe-agent", "cd vibe-agent && git checkout metadata-layer",
         "pip install -e .", "vibe init path/to/your/repo", "```", "",
         "> **Note:** Every page here is also available as Markdown: add `.md` to its address. "
         "[/llms.txt](/llms.txt) lists them all for AI agents.", "",
         "## Common tasks", ""]
    L += [f"- [{label}](/docs/{slug})" for label, slug in COMMON_TASKS]
    for group, blurb, pages in NAV:
        L += ["", f"## {group}", "", blurb, ""]
        L += [f"- [{title}](/docs/{slug}): {desc}" for slug, title, desc in pages]
    return "\n".join(L) + "\n"


def markdown(slug: str, site: str) -> str | None:
    return _landing(site) if slug == "" else source(slug, site)


def llms_txt(site: str) -> str:
    L = ["# Vibe Agent", "",
         "> Builds and maintains a machine-readable architecture map of a software repository for AI coding agents.",
         "", "Each page below is Markdown.", ""]
    for group, _, pages in NAV:
        L += [f"## {group}", ""] + [f"- [{title}]({site}/docs/{slug}.md): {desc}" for slug, title, desc in pages] + [""]
    return "\n".join(L)


def page(slug: str, site: str) -> str | None:
    """The full HTML page for a slug ('' is the landing page), or None."""
    md = markdown(slug, site)
    if md is None:
        return None
    body, toc = render_markdown(md)
    title = "Documentation" if slug == "" else BY_SLUG[slug][1]
    nav = ['<a class="nav-top{}" href="/docs">Overview</a>'.format(" on" if slug == "" else "")]
    for group, _, pages in NAV:
        nav.append(f'<div class="nav-group">{html.escape(group)}</div>')
        nav += [f'<a class="nav-item{" on" if s == slug else ""}" href="/docs/{s}" data-find="{html.escape((t + " " + d).lower(), quote=True)}">'
                f"{html.escape(t)}</a>" for s, t, d in pages]
    order = [p[0] for p in PAGES]
    foot = ""
    if slug in order:
        n = order.index(slug)
        prev = f'<a class="pager" href="/docs/{order[n - 1]}"><span>Previous</span>{html.escape(BY_SLUG[order[n - 1]][1])}</a>' if n else "<span></span>"
        nxt = (f'<a class="pager next" href="/docs/{order[n + 1]}"><span>Next</span>{html.escape(BY_SLUG[order[n + 1]][1])}</a>'
               if n + 1 < len(order) else "<span></span>")
        foot = f'<div class="pagers">{prev}{nxt}</div>'
    crumbs = "" if slug == "" else f'<div class="crumbs"><a href="/docs">Docs</a> / {html.escape(BY_SLUG[slug][3])}</div>'
    onpage = "".join(f'<a href="#{a}">{html.escape(t)}</a>' for a, t in toc)
    return (TEMPLATE.read_text(encoding="utf-8")
            .replace("{{TITLE}}", html.escape(title)).replace("{{NAV}}", "\n".join(nav)).replace("{{CRUMBS}}", crumbs)
            .replace("{{BODY}}", body).replace("{{PAGERS}}", foot).replace("{{TOC}}", onpage)
            .replace("{{MD}}", "/docs.md" if slug == "" else f"/docs/{slug}.md").replace("{{VERSION}}", __version__))


def respond(path: str, site: str) -> tuple[int, str, str] | None:
    """Answer a GET for a documentation address: (status, content type, body), or None if it is not ours."""
    if path == "/llms.txt":
        return 200, "text/plain; charset=utf-8", llms_txt(site)
    if path not in ("/docs", "/docs/", "/docs.md") and not path.startswith("/docs/"):
        return None
    slug = "" if path in ("/docs", "/docs/", "/docs.md") else path[len("/docs/"):].rstrip("/")
    as_md = path.endswith(".md")
    if as_md and slug:
        slug = slug[:-3] or "?"            # "/docs/.md" names no page
    if slug and slug not in BY_SLUG:        # only names from NAV are ever looked up on disk
        return 404, "text/plain; charset=utf-8", "No such documentation page. See /docs."
    if as_md:
        return 200, "text/markdown; charset=utf-8", markdown(slug, site)
    return 200, "text/html; charset=utf-8", page(slug, site)
