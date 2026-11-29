"""Offline tests for the function index, the search over it, and structural duplicate detection."""
import ast
import json
import subprocess
import sys
from pathlib import Path

import pytest

from vibeagent import evalkit, functions, layer

ROOT = Path(__file__).resolve().parent.parent
TASK_DIR = ROOT / "evals" / "tinyshop"
TASK = json.loads((TASK_DIR / "task.json").read_text(encoding="utf-8"))

ORIGINAL = '''
def summarise(orders, minimum):
    """Total and count of the orders at or above a minimum."""
    total = 0
    count = 0
    for order in orders:
        if order["amount"] >= minimum:
            total += order["amount"]
            count += 1
    return {"total": round(total, 2), "count": count}
'''
# same code, every local name changed and the docstring rewritten
RENAMED = '''
def tally(rows, floor):
    """Something else entirely."""
    acc = 0
    n = 0
    for row in rows:
        if row["amount"] >= floor:
            acc += row["amount"]
            n += 1
    return {"total": round(acc, 2), "count": n}
'''
EDITED = RENAMED.replace("round(acc, 2)", "round(acc, 3)").replace("tally", "tally3")
OTHER_CALL = RENAMED.replace("round(acc, 2)", "pow(acc, 2)").replace("tally", "tally_pow")
UNRELATED = '''
def parse(line):
    key, _, value = line.partition("=")
    if not key.strip():
        raise ValueError("missing key")
    return key.strip().lower(), [part.strip() for part in value.split(",") if part.strip()]
'''


def fp(src):
    f = functions.collect(ast.parse(src))[0]
    return f, functions._sketch(f["sketch"])


def test_fingerprints_ignore_names_but_not_behaviour():
    (a, ka), (b, kb), (c, kc), (d, _), (e, ke) = map(fp, (ORIGINAL, RENAMED, EDITED, OTHER_CALL, UNRELATED))
    assert a["size"] >= functions.MIN_SIZE
    assert a["shape"] == b["shape"]                 # renamed copy: identical
    assert a["shape"] != c["shape"]                 # a literal changed: not identical...
    assert functions.similarity(ka, kc) >= functions.NEAR   # ...but still reported as similar
    assert a["shape"] != d["shape"]                 # calls a different function: not the same code
    assert functions.similarity(ka, ke) < 0.3


@pytest.fixture
def repo(tmp_path):
    r = evalkit.build_workspace(TASK_DIR, TASK, tmp_path / "repo")
    layer.build(r, incremental=False)
    return r


def vibe(*args):
    return subprocess.run([sys.executable, "-m", "vibeagent", *map(str, args)], cwd=ROOT, capture_output=True, text=True)


def test_function_index_lists_everything_and_is_searchable(repo):
    index = (repo / ".vibe" / "FUNCTIONS.md").read_text(encoding="utf-8")
    assert "- `apply_discount(amount, percent)` (line 11) — Reduce an amount by a percentage between 0 and 100." in index
    assert "- `Cart.subtotal(self)`" in index and "- `Inventory.reserve(self, sku, quantity)`" in index
    assert "test_line_total" not in index            # test modules are left out

    out = vibe("find", repo, "discount", "percentage").stdout.splitlines()
    assert out[0].startswith("tinyshop.pricing.apply_discount(amount, percent)  [tinyshop/pricing.py:11]")
    assert vibe("find", repo, "reserving", "stock").stdout.startswith("tinyshop.inventory.Inventory.reserve(")
    assert "no function name" in vibe("find", repo, "kubernetes").stdout


def test_private_functions_are_tracked(repo):
    p = repo / "tinyshop" / "pricing.py"
    p.write_text(p.read_text(encoding="utf-8") + "\n\ndef _cents(amount):\n    return int(round(amount * 100))\n",
                 encoding="utf-8", newline="\n")
    assert ("tinyshop.pricing", "internal function added: `_cents(amount)`") in layer.check(repo)["drift"]
    layer.build(repo, incremental=True)
    assert "- `_cents(amount)`" in (repo / ".vibe" / "FUNCTIONS.md").read_text(encoding="utf-8")
    assert "_cents" not in layer._sections((repo / ".vibe/modules/tinyshop.pricing.md").read_text(encoding="utf-8"))["Public interface"]
    assert layer.check(repo)["drift"] == []


def test_update_reports_a_new_duplicate(repo):
    assert layer.load_state(repo)["duplicates"] == {"identical": [], "similar": []}
    (repo / "tinyshop" / "reports.py").write_text('"""Sales reports."""\n' + ORIGINAL, encoding="utf-8", newline="\n")
    layer.build(repo, incremental=True)

    (repo / "tinyshop" / "stats.py").write_text('"""Order statistics."""\n' + RENAMED + EDITED, encoding="utf-8", newline="\n")
    out = vibe("update", repo).stdout
    assert "NEW DUPLICATE: `tinyshop.reports:summarise` and `tinyshop.stats:tally` have identical structure" in out
    assert "NEW DUPLICATE: `tinyshop.reports:summarise` and `tinyshop.stats:tally3` are" in out

    dups = (repo / ".vibe" / "DUPLICATES.md").read_text(encoding="utf-8")
    assert "- `tinyshop.reports.summarise` (`tinyshop/reports.py:3`)\n  - same as `tinyshop.stats.tally` (`tinyshop/stats.py:3`)" in dups
    assert "`tinyshop.stats.tally3`" in dups.split("## Similar")[1]

    assert "NEW DUPLICATE" not in vibe("update", repo).stdout     # reported once, when introduced
    res = vibe("check", repo)                                     # existing duplicates do not fail the check
    assert res.returncode == 0 and "duplicate function group(s) in the code" in res.stdout

    (repo / "tinyshop" / "stats.py").unlink()
    layer.build(repo, incremental=True)
    assert layer.load_state(repo)["duplicates"] == {"identical": [], "similar": []}


def test_map_from_an_older_version_asks_for_init(repo):
    p = repo / ".vibe" / "state.json"
    state = json.loads(p.read_text(encoding="utf-8"))
    state["schema"] = 1
    p.write_text(json.dumps(state), encoding="utf-8")
    assert "older version" in layer.check(repo)["drift"][0][1]
    rep = layer.build(repo, incremental=True)      # update re-analyses everything rather than trusting it
    assert rep["reused"] == 0 and layer.check(repo) == {"drift": [], "notes": []}


def test_demo_repo_script_builds_a_repo_worth_mapping(tmp_path):
    sys.path.insert(0, str(ROOT / "scripts"))
    import make_demo_repo

    demo = make_demo_repo.make(tmp_path / "demo")
    with pytest.raises(SystemExit):
        make_demo_repo.make(demo)                       # never overwrites an existing folder
    assert evalkit._run(TASK["test_cmd"], demo)[0]      # its own unit tests pass
    assert not (demo / ".vibe").exists()                # the map is left for the user to generate

    rep = layer.build(demo, incremental=False)
    state = layer.load_state(demo)
    assert rep["modules"] == 16 and rep["new_commits"] == 7
    assert state["modules"]["tinyshop.reports"]["responsibility_source"] == "none"
    assert state["duplicates"]["identical"] == [["tinyshop.analytics:big_spenders", "tinyshop.reports:summarise"]]
    assert len(state["duplicates"]["similar"]) == 2
    assert layer.POINTER in (demo / "README.md").read_text(encoding="utf-8")
