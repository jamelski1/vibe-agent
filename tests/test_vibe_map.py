"""Offline tests for the architecture map: generate, update incrementally, detect drift."""
import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from vibeagent import evalkit, layer

ROOT = Path(__file__).resolve().parent.parent
TASK_DIR = ROOT / "evals" / "tinyshop"
TASK = json.loads((TASK_DIR / "task.json").read_text(encoding="utf-8"))


def vibe(*args):
    return subprocess.run([sys.executable, "-m", "vibeagent", *map(str, args)],
                          cwd=ROOT, capture_output=True, text=True)


def commit(repo, message, body=""):
    subprocess.run(["git", "-C", str(repo), "add", "-A"], check=True, capture_output=True)
    msg = ["-m", message] + (["-m", body] if body else [])
    subprocess.run(["git", "-C", str(repo), *evalkit._GIT_ID, "commit", "-q", *msg], check=True, capture_output=True)


def edit(repo, rel, old, new):
    p = repo / rel
    text = p.read_text(encoding="utf-8")
    assert old in text
    p.write_text(text.replace(old, new), encoding="utf-8", newline="\n")


@pytest.fixture
def repo(tmp_path):
    r = evalkit.build_workspace(TASK_DIR, TASK, tmp_path / "repo")
    layer.build(r, incremental=False)
    return r


def module_md(repo, name):
    return (repo / ".vibe" / "modules" / f"{name}.md").read_text(encoding="utf-8")


def test_init_writes_map_from_structure_imports_and_git(repo):
    index = (repo / ".vibe" / "MAP.md").read_text(encoding="utf-8")
    assert "| `tinyshop.pricing` | `tinyshop/pricing.py` | Money arithmetic" in index
    assert (repo / "README-AI.md").read_text(encoding="utf-8").startswith("# README for AI agents")
    assert not (repo / ".vibe" / "AGENTS.md").exists()
    assert len(list((repo / ".vibe" / "modules").glob("*.md"))) == 12

    sec = layer._sections(module_md(repo, "tinyshop.pricing"))
    assert "`total_with_tax(subtotal)` (function) — Subtotal plus sales tax." in sec["Public interface"]
    assert "`TAX_RATE` (constant)" in sec["Public interface"]
    # callers reached through `from tinyshop import pricing` and through `from ... import name`
    assert "- `tinyshop.cart` — uses `apply_discount`, `line_total`, `total_with_tax`" in sec["Used by"]
    assert "`tinyshop.receipts`" in sec["Used by"] and "tests" not in sec["Used by"]
    assert "`tests.test_pricing`" in sec["Tested by"]
    assert "Add catalog and pricing — All money arithmetic lives in pricing" in sec["Change history"]

    cart = layer._sections(module_md(repo, "tinyshop.cart"))
    assert "`class Cart`" in cart["Public interface"] and "`add(self, sku, quantity=1)`" in cart["Public interface"]
    assert "`tinyshop.catalog` — uses `get_product`, `unit_price`" in cart["Depends on"]
    orders = layer._sections(module_md(repo, "tinyshop.orders"))
    assert "external: `dataclasses`" in orders["Depends on"]

    res = layer.check(repo)
    assert res == {"drift": [], "notes": []}
    assert vibe("check", repo).returncode == 0


def test_check_reports_disagreement_and_update_is_incremental(repo):
    edit(repo, "tinyshop/pricing.py", "def tax_on(subtotal):", "def tax_on(subtotal, rate=TAX_RATE):")
    edit(repo, "tinyshop/cart.py", "from tinyshop import catalog, pricing",
         "from tinyshop import catalog, inventory, pricing")
    before = {p.name: p.read_text(encoding="utf-8") for p in (repo / ".vibe" / "modules").glob("*.md")}

    out = vibe("check", repo)
    assert out.returncode == 1
    assert "DRIFT  tinyshop.pricing: interface: `tax_on(subtotal)` is now `tax_on(subtotal, rate=TAX_RATE)`" in out.stdout
    assert "DRIFT  tinyshop.cart: dependency added: `tinyshop.inventory`" in out.stdout
    assert before == {p.name: p.read_text(encoding="utf-8") for p in (repo / ".vibe" / "modules").glob("*.md")}

    rep = layer.build(repo, incremental=True)
    assert rep["reanalysed"] == ["tinyshop.cart", "tinyshop.pricing"] and rep["reused"] == 10
    assert "interface: `tax_on(subtotal)` is now `tax_on(subtotal, rate=TAX_RATE)`" in rep["changes"]["tinyshop.pricing"]
    # only the two changed modules and the module that gained a user are rewritten
    assert sorted(w for w in rep["written"] if w.startswith("modules/")) == [
        "modules/tinyshop.cart.md", "modules/tinyshop.inventory.md", "modules/tinyshop.pricing.md"]
    assert "`tinyshop.cart`" in layer._sections(module_md(repo, "tinyshop.inventory"))["Used by"]
    assert layer.check(repo)["drift"] == []
    assert layer.build(repo, incremental=True)["written"] == []


def test_added_and_removed_modules(repo):
    (repo / "tinyshop" / "coupons.py").write_text(
        '"""Coupon codes and the discount each one grants."""\nfrom tinyshop.pricing import apply_discount\n\n\n'
        "def redeem(code, amount):\n    return apply_discount(amount, 10)\n", encoding="utf-8")
    (repo / "tinyshop" / "cli.py").unlink()
    msgs = [m for _, m in layer.check(repo)["drift"]]
    assert "`tinyshop/coupons.py` exists but has no map entry" in msgs
    assert "map entry exists but `tinyshop/cli.py` is gone" in msgs

    rep = layer.build(repo, incremental=True)
    assert rep["changes"]["tinyshop.coupons"] == ["new module"]
    assert rep["changes"]["tinyshop.cli"] == ["module removed"]
    assert not (repo / ".vibe" / "modules" / "tinyshop.cli.md").exists()
    assert "`tinyshop.coupons` — uses `apply_discount`" in module_md(repo, "tinyshop.pricing")
    assert "tinyshop.cli" not in (repo / ".vibe" / "MAP.md").read_text(encoding="utf-8")
    assert layer.check(repo)["drift"] == []


def test_authored_sections_survive_and_generated_edits_are_flagged(repo):
    p = repo / ".vibe" / "modules" / "tinyshop.inventory.md"
    text = p.read_text(encoding="utf-8")
    text = text.replace(layer.NOTES_PLACEHOLDER, "Stock is in-memory only; nothing persists between runs.")
    text = text.replace("Stock levels: how many units of each SKU are on hand.", "Owns stock counts and reservations.")
    p.write_text(text, encoding="utf-8", newline="\n")
    assert layer.check(repo)["drift"] == []  # authored edits are not drift

    edit(repo, "tinyshop/inventory.py", "def restock(self, sku, quantity):", "def restock(self, sku, quantity=1):")
    layer.build(repo, incremental=True)
    for _ in range(2):  # survives an update and a full regeneration
        md = module_md(repo, "tinyshop.inventory")
        assert "Stock is in-memory only" in md and "Owns stock counts and reservations." in md
        assert "`restock(self, sku, quantity=1)`" in md
        layer.build(repo, incremental=False)
    assert "Owns stock counts and reservations." in (repo / ".vibe" / "MAP.md").read_text(encoding="utf-8")

    p.write_text(module_md(repo, "tinyshop.inventory").replace("`available(self, sku)`", "`available(self)`"),
                 encoding="utf-8", newline="\n")
    assert ("tinyshop.inventory", "a generated section of the map file was edited by hand") in layer.check(repo)["drift"]


def test_unparsable_module_stays_stable_across_updates(repo):
    """A file with a syntax error gets a parse-error line in its map file. That line is generated, so it must
    not be read back as authored text (which doubled it on every update) and `check` must not call it drift."""
    (repo / "tinyshop" / "broken.py").write_text("def ok():\n    pass\n\n1broken  # NOQA\n", encoding="utf-8")
    commit(repo, "Add a module that does not parse")
    layer.build(repo, incremental=True)
    md = module_md(repo, "tinyshop.broken")
    assert md.count(layer.PARSE_ERROR_MARK) == 1 and "invalid decimal literal" in md
    assert layer.check(repo)["drift"] == []
    layer.build(repo, incremental=True)
    layer.build(repo, incremental=False)
    assert module_md(repo, "tinyshop.broken").count(layer.PARSE_ERROR_MARK) == 1
    assert layer.check(repo)["drift"] == []
    # an authored responsibility on such a module survives too
    p = repo / ".vibe" / "modules" / "tinyshop.broken.md"
    p.write_text(p.read_text(encoding="utf-8").replace(layer.NO_DOC, "Deliberately broken fixture."), encoding="utf-8", newline="\n")
    layer.build(repo, incremental=True)
    md = module_md(repo, "tinyshop.broken")
    assert "Deliberately broken fixture." in md and md.count(layer.PARSE_ERROR_MARK) == 1
    assert layer.check(repo)["drift"] == []


def test_new_commits_extend_history_without_counting_as_drift(repo):
    edit(repo, "tinyshop/catalog.py", '"pen": {"name": "Ballpoint pen", "price": 1.20},',
         '"pen": {"name": "Ballpoint pen", "price": 1.20},\n    "bag": {"name": "Tote bag", "price": 6.00},')
    layer.build(repo, incremental=True)
    commit(repo, "Add tote bag to the catalog", "Requested by the events team for the spring fair.")
    res = layer.check(repo)
    assert res["drift"] == []
    assert ("tinyshop.catalog", "1 newer commit(s) not yet in its change history") in res["notes"]

    rep = layer.build(repo, incremental=True)
    assert rep["new_commits"] == 1 and rep["reanalysed"] == []
    hist = layer._sections(module_md(repo, "tinyshop.catalog"))["Change history"]
    assert hist.startswith("2 commit(s) since 2026-01-05")
    assert "Add tote bag to the catalog — Requested by the events team for the spring fair." in hist
    assert layer.check(repo) == {"drift": [], "notes": []}


def test_line_endings_and_plain_directories(repo, tmp_path):
    p = repo / "tinyshop" / "pricing.py"
    p.write_bytes(p.read_bytes().replace(b"\r\n", b"\n").replace(b"\n", b"\r\n"))
    assert layer.check(repo) == {"drift": [], "notes": []}

    plain = tmp_path / "plain"
    shutil.copytree(TASK_DIR / "repo", plain, ignore=shutil.ignore_patterns("__pycache__"))
    rep = layer.build(plain, incremental=False)
    assert rep["git"] is False and rep["modules"] == 12
    assert "_No committed history for this file._" in module_md(plain, "tinyshop.pricing")
    assert vibe("update", tmp_path / "nowhere").returncode != 0


def test_init_points_readers_at_readme_ai(tmp_path):
    r = evalkit.build_workspace(TASK_DIR, TASK, tmp_path / "repo")
    (r / "README.md").write_text("# tinyshop\n\nA small shop.\n", encoding="utf-8")
    (r / "CLAUDE.md").write_text("Use tabs.\n", encoding="utf-8")
    rep = layer.build(r, incremental=False)
    assert "../README.md (pointer)" in rep["written"] and "../CLAUDE.md (pointer)" in rep["written"]

    readme = (r / "README.md").read_text(encoding="utf-8")
    assert readme.startswith("# tinyshop\n\n" + layer.POINTER + "\n\nA small shop.")  # under the title, text kept
    assert (r / "CLAUDE.md").read_text(encoding="utf-8").startswith(layer.POINTER + "\n\nUse tabs.")
    assert not (r / "AGENTS.md").exists()  # never created, only edited where present

    layer.build(r, incremental=False)  # idempotent
    assert (r / "README.md").read_text(encoding="utf-8") == readme
    assert layer.check(r) == {"drift": [], "notes": []}

    # update leaves a removed pointer alone; check mentions it; a missing README-AI is drift
    (r / "README.md").write_text("# tinyshop\n", encoding="utf-8")
    (r / "README-AI.md").unlink()
    res = layer.check(r)
    assert ("(map)", "`README.md` has no pointer to `README-AI.md`; `vibe init` adds one") in res["notes"]
    assert any("`README-AI.md` is missing" in m for _, m in res["drift"])
    layer.build(r, incremental=True)
    assert (r / "README.md").read_text(encoding="utf-8") == "# tinyshop\n" and (r / "README-AI.md").exists()
