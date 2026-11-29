"""Offline tests for the local web interface: a real server on a loopback port, driven with urllib."""
import json
import threading
import urllib.error
import urllib.request
from pathlib import Path

import pytest

from vibeagent import evalkit, web

ROOT = Path(__file__).resolve().parent.parent
TASK_DIR = ROOT / "evals" / "tinyshop"
TASK = json.loads((TASK_DIR / "task.json").read_text(encoding="utf-8"))


@pytest.fixture
def server():
    srv = web.make_server(0)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield srv
    srv.shutdown()
    srv.server_close()


def call(srv, route, body=None, token=True, host=None, **params):
    url = f"http://127.0.0.1:{srv.server_address[1]}{route}"
    if params:
        url += "?" + urllib.parse.urlencode(params)
    headers = {"X-Vibe-Token": srv.token} if token else {}
    if host:
        headers["Host"] = host
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(url, data=data, headers=headers, method="POST" if data is not None else "GET")
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            raw, status = r.read(), r.status
    except urllib.error.HTTPError as e:
        raw, status = e.read(), e.code
    return status, (json.loads(raw) if route.startswith("/api") else raw.decode("latin-1" if route.endswith(".webp") else "utf-8"))


def test_page_and_access_rules(server, tmp_path):
    status, page = call(server, "/", token=False)
    assert status == 200 and "<title>Vibe Agent</title>" in page
    assert 'id="update-btn"' in page and ">Maintenance</button>" in page
    assert 'id="mod-tree"' in page and 'id="view-list"' in page
    assert 'id="theme-btn"' in page and ':root[data-theme="dark"]' in page and "prefers-color-scheme: dark" in page
    status, image = call(server, "/background.webp", token=False)
    assert status == 200 and image[:4] == "RIFF" and call(server, "/background.webp", token=False, host="evil.example")[0] == 403
    assert server.token in page and "{{TOKEN}}" not in page

    assert call(server, "/api/status", token=False, repo=str(tmp_path))[0] == 403        # no token
    assert call(server, "/api/init", body={"repo": str(tmp_path)}, token=False)[0] == 403
    assert not (tmp_path / ".vibe").exists()
    assert call(server, "/api/status", host="evil.example", repo=str(tmp_path))[0] == 403   # DNS rebinding
    assert call(server, "/", token=False, host="evil.example")[0] == 403
    assert call(server, "/api/nope")[0] == 404

    status, body = call(server, "/api/status", repo=str(tmp_path / "missing"))
    assert status == 400 and "Not a folder" in body["error"]
    assert call(server, "/api/status", repo="")[1]["error"] == "Enter the path of a repository."


def test_point_at_a_repo_generate_and_browse(server, tmp_path):
    repo = evalkit.build_workspace(TASK_DIR, TASK, tmp_path / "shop")

    _, st = call(server, "/api/status", repo=str(repo))
    assert st == {"repo": str(repo.resolve()), "name": "shop", "git": True, "python_files": 12,
                  "has_map": False, "outdated_map": False, "watching": False, "runs": []}
    assert call(server, "/api/modules", repo=str(repo))[0] == 409      # nothing to show before a map exists
    assert call(server, "/api/update", body={"repo": str(repo)})[0] == 409

    status, rep = call(server, "/api/init", body={"repo": str(repo)})
    assert status == 200 and rep["modules"] == 12 and (repo / ".vibe" / "MAP.md").exists()

    _, st = call(server, "/api/status", repo=str(repo))
    assert st["has_map"] and st["modules"] == 12 and st["source_modules"] == 8 and st["functions"] == 19
    assert st["drift"] == [] and st["duplicates"] == 0

    _, mods = call(server, "/api/modules", repo=str(repo))
    pricing = next(m for m in mods["modules"] if m["name"] == "tinyshop.pricing")
    assert pricing["responsibility"].startswith("Money arithmetic") and "tinyshop.cart" in pricing["used_by"]

    _, m = call(server, "/api/module", repo=str(repo), name="tinyshop.cart")
    assert {"module": "tinyshop.pricing", "names": ["apply_discount", "line_total", "total_with_tax"]} in m["depends_on"]
    assert [t["module"] for t in m["tested_by"]] == ["tests.test_cart", "tests.test_orders"]
    assert "Cart.subtotal(self)" in [f["signature"] for f in m["functions"]]
    assert m["history"]["recent"][0]["what"] == "Add cart and inventory" and m["notes"] == ""
    assert call(server, "/api/module", repo=str(repo), name="../../etc/passwd")[0] == 404

    _, found = call(server, "/api/find", repo=str(repo), q="discount percentage")
    assert found["hits"][0]["signature"] == "apply_discount(amount, percent)"
    assert call(server, "/api/duplicates", repo=str(repo))[1] == {"identical": [], "similar": []}


def test_update_and_drift_through_the_api(server, tmp_path):
    repo = evalkit.build_workspace(TASK_DIR, TASK, tmp_path / "shop")
    call(server, "/api/init", body={"repo": str(repo)})
    p = repo / "tinyshop" / "pricing.py"
    p.write_text(p.read_text(encoding="utf-8").replace("def tax_on(subtotal):", "def tax_on(subtotal, rate=TAX_RATE):"),
                 encoding="utf-8", newline="\n")

    _, st = call(server, "/api/status", repo=str(repo))
    assert st["drift"] == [{"module": "tinyshop.pricing",
                            "message": "interface: `tax_on(subtotal)` is now `tax_on(subtotal, rate=TAX_RATE)`"}]
    _, rep = call(server, "/api/update", body={"repo": str(repo)})
    assert rep["reanalysed"] == ["tinyshop.pricing"] and "tinyshop.pricing" in rep["changes"]
    assert call(server, "/api/status", repo=str(repo))[1]["drift"] == []


def test_browse_marks_repositories(server, tmp_path):
    repo = evalkit.build_workspace(TASK_DIR, TASK, tmp_path / "shop")
    (tmp_path / "plain").mkdir()
    (tmp_path / ".hidden").mkdir()
    call(server, "/api/init", body={"repo": str(repo)})
    _, b = call(server, "/api/browse", path=str(tmp_path))
    assert b["parent"] == str(tmp_path.resolve().parent)
    assert [(d["name"], d["git"], d["mapped"]) for d in b["dirs"]] == [("plain", False, False), ("shop", True, True)]
    assert call(server, "/api/browse", path="")[1]["path"] == str(Path.home())
