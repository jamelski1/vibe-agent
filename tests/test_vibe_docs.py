"""Offline tests for the documentation section: the Markdown renderer, every page, and both servers."""
import re
import threading
import urllib.error
import urllib.request
from pathlib import Path

import pytest

from test_vibe_hosted import SECRET
from vibeagent import docs, hosted, web

SITE = "https://vibe.example.test"


def get(base, path, host=None):
    req = urllib.request.Request(base + path, headers={"Host": host} if host else {})
    try:
        r = urllib.request.urlopen(req, timeout=30)
    except urllib.error.HTTPError as e:
        r = e
    return r.status, r.headers.get("Content-Type", ""), r.read().decode("utf-8")


def test_renderer_handles_the_markdown_the_pages_use():
    md = ("# Title\n\nFirst *para* with `a < b` and **bold** and a [link](/docs/cli).\n\n## Section One\n\n"
          "- one\n- two with `code`\n  continued\n\n1. first\n2. second\n\n```bash\ncurl -H \"x\" <url> && echo `hi`\n```\n\n"
          "| A | B |\n|---|---|\n| `x` | y |\n\n> **Note:** careful.\n\n> **Warning:** really.\n\n### Sub\n\ntext\n")
    out, toc = docs.render_markdown(md)
    assert toc == [("section-one", "Section One")]                        # only second-level headings feed "on this page"
    assert "<h1>Title</h1>" in out and '<h2 id="section-one">Section One</h2>' in out and '<h3 id="sub">Sub</h3>' in out
    assert "<code>a &lt; b</code>" in out and "<strong>bold</strong>" in out and '<a href="/docs/cli">link</a>' in out
    assert "<ul><li>one</li><li>two with <code>code</code> continued</li></ul>" in out
    assert "<ol><li>first</li><li>second</li></ol>" in out
    assert '<span class="lang">bash</span><pre><code>curl -H &quot;x&quot; &lt;url&gt; &amp;&amp; echo `hi`</code></pre>' in out
    assert "<th>A</th><th>B</th>" in out and "<td><code>x</code></td><td>y</td>" in out
    assert '<div class="callout note"><strong>Note:</strong> careful.</div>' in out
    assert '<div class="callout warn"><strong>Warning:</strong> really.</div>' in out

    twice, toc = docs.render_markdown("\n\n".join(["## Same", "a", "## Same", "b"]))
    assert toc == [("same", "Same"), ("same-2", "Same")] and 'id="same-2"' in twice   # ids stay unique

    # page text can never inject markup, and only ordinary links become links
    out, _ = docs.render_markdown("<script>alert(1)</script> [x](javascript:alert(1)) [ok](https://example.com/a?b=1&c=2)\n\n"
                                  "`<b>` **<i>x</i>**\n")
    assert "<script>" not in out and "&lt;script&gt;" in out
    assert 'href="javascript' not in out and '<a href="https://example.com/a?b=1&amp;c=2">ok</a>' in out
    assert "<code>&lt;b&gt;</code>" in out and "<strong>&lt;i&gt;x&lt;/i&gt;</strong>" in out


def test_every_page_exists_renders_and_links_only_to_real_pages():
    files = {p.stem for p in docs.DIR.glob("*.md")}
    slugs = [p[0] for p in docs.PAGES]
    assert set(slugs) == files and len(slugs) == len(set(slugs)) == 15    # the list and the folder agree
    assert {slug for _, slug in docs.COMMON_TASKS} <= set(slugs)

    for slug, title, desc, group in docs.PAGES:
        md = docs.markdown(slug, SITE)
        assert md.startswith(f"# {title}\n"), slug                         # the page's own title matches the sidebar
        assert "{{" not in md, slug                                        # every placeholder was filled
        assert "## Next steps" in md, slug
        for target in re.findall(r"\]\((/docs/[^)#]*)", md):
            assert target[len("/docs/"):] in slugs, f"{slug} links to missing page {target}"
        page = docs.page(slug, SITE)
        assert "{{" not in page and f"<title>{title} · Vibe Agent docs</title>" in page
        ids = re.findall(r' id="([^"]+)"', page.split("<article>")[1].split("</article>")[0])
        assert len(ids) == len(set(ids)), f"{slug} has duplicate heading ids"
        assert f'<a class="nav-item on" href="/docs/{slug}"' in page and page.count('class="nav-item on"') == 1
        assert f'<div class="crumbs"><a href="/docs">Docs</a> / {group}</div>' in page
        assert f'href="/docs/{slug}.md"' in page and "On this page" in page

    first, last = docs.page(slugs[0], SITE), docs.page(slugs[-1], SITE)
    assert "<span>Previous</span>" not in first and "<span>Next</span>" in first
    assert "<span>Next</span>" not in last and "<span>Previous</span>" in last
    assert SITE + "/mcp" in docs.markdown("mcp-server", SITE) and SITE + "/api/v1" in docs.markdown("rest-api", SITE)

    landing = docs.page("", SITE)
    ids = re.findall(r' id="([^"]+)"', landing.split("<article>")[1].split("</article>")[0])
    assert len(ids) == len(set(ids))
    assert "Vibe Agent documentation" in landing and 'class="nav-top on"' in landing and "Common tasks" in landing
    for group, _, pages in docs.NAV:
        assert f">{group}</h2>" in landing and all(f'href="/docs/{s}"' in landing for s, _, _ in pages)
    listing = docs.llms_txt(SITE)
    assert listing.startswith("# Vibe Agent\n") and all(f"{SITE}/docs/{s}.md" in listing for s in slugs)


def test_what_the_pages_say_matches_the_product():
    """Spot checks that would catch the docs drifting from the code."""
    from vibeagent import api, cli, storage
    tools = docs.markdown("mcp-server", SITE)
    assert all(f"`{t['name']}`" in tools for t in api.TOOLS)
    rest = docs.markdown("rest-api", SITE)
    for path in ("/api/v1/me", "/api/v1/repos", "/api/v1/repos/{id}/refresh", "/api/v1/repos/{id}/modules/{name}",
                 "/api/v1/repos/{id}/functions?q=", "/api/v1/repos/{id}/duplicates"):
        assert path in rest
    limits = docs.markdown("limits", SITE)
    assert f"| Tracked repositories per account | {storage.MAX_REPOS_PER_USER} |" in limits
    assert f"| API keys per account | {storage.MAX_KEYS} |" in limits and f"| API requests per key | {api.RATE_LIMIT} a minute |" in limits
    assert f"| Repository size | {hosted.MAX_CLONE_BYTES // (1024 * 1024)} MB |" in limits
    hosting = docs.markdown("self-hosting", SITE)
    source = Path(hosted.__file__).read_text(encoding="utf-8")
    for var in re.findall(r"`((?:VIBE_HOSTED|GITHUB_CLIENT|GOOGLE_CLIENT)_[A-Z_]+|DATABASE_URL|PORT)`", hosting):
        assert f'"{var}"' in source, f"self-hosting documents {var}, which the server does not read"
    reference = docs.markdown("cli", SITE)
    commands = set(re.findall(r'sub\.add_parser\(\s*"([a-z]+)"', Path(cli.__file__).read_text(encoding="utf-8")))
    commands |= {"init", "update", "check"}                                 # those three are registered in a loop
    assert all(f"`vibe {c}" in reference for c in commands), commands


def test_docs_are_served_by_the_local_page(tmp_path):
    srv = web.make_server(0)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{srv.server_address[1]}"
    try:
        status, ctype, body = get(base, "/docs")
        assert status == 200 and ctype.startswith("text/html") and "Vibe Agent documentation" in body
        assert get(base, "/docs/")[0] == 200
        status, ctype, body = get(base, "/docs/architecture-map")
        assert status == 200 and "<h1>The architecture map</h1>" in body
        status, ctype, body = get(base, "/docs/architecture-map.md")
        assert status == 200 and ctype.startswith("text/markdown") and body.startswith("# The architecture map\n")
        assert get(base, "/docs.md")[2].startswith("# Vibe Agent documentation")
        assert get(base, "/llms.txt")[1].startswith("text/plain")
        for missing in ("/docs/nope", "/docs/..%2F..%2Fweb", "/docs/introduction/extra", "/docs/introduction.txt", "/docs/.md"):
            assert get(base, missing)[0] == 404, missing
        assert get(base, "/docs", host="evil.example")[0] == 403           # still only answers as localhost
        assert 'id="docs-link" href="/docs"' in get(base, "/")[2]           # and the app links to it
    finally:
        srv.shutdown()
        srv.server_close()


def test_docs_are_public_on_the_hosted_site(tmp_path):
    cfg = hosted.Config({"GOOGLE_CLIENT_ID": "a", "GOOGLE_CLIENT_SECRET": "b", "VIBE_HOSTED_URL": SITE,
                         "VIBE_HOSTED_SECRET": SECRET, "VIBE_HOSTED_DATA": str(tmp_path / "d"), "VIBE_HOSTED_REFRESH_MINUTES": "0"})
    srv = hosted.make_server(cfg, port=0)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{srv.server_address[1]}"
    try:
        assert get(base, "/api/repos")[0] == 401                           # the app needs sign-in...
        status, _, body = get(base, "/docs/mcp-server")                    # ...the documentation does not
        assert status == 200 and f"{SITE}/mcp" in body and "your-vibe-site.example" not in body
        assert f"{SITE}/api/v1" in get(base, "/docs/rest-api.md")[2]
        assert f"{SITE}/docs/introduction.md" in get(base, "/llms.txt")[2]
        assert get(base, "/docs/nope")[0] == 404
        assert "Read the docs" in get(base, "/")[2]
    finally:
        srv.shutdown()
        srv.server_close()
