"""Offline tests for automatic maintenance. Time is passed in, so nothing here sleeps for real."""
import json
import os
import subprocess
import threading
import time
from pathlib import Path

import pytest

from vibeagent import evalkit, layer, watch, web

ROOT = Path(__file__).resolve().parent.parent
TASK_DIR = ROOT / "evals" / "tinyshop"
TASK = json.loads((TASK_DIR / "task.json").read_text(encoding="utf-8"))


@pytest.fixture
def repo(tmp_path):
    r = evalkit.build_workspace(TASK_DIR, TASK, tmp_path / "repo")
    layer.build(r, incremental=False)
    return r


def touch_edit(repo, rel, old, new):
    p = repo / rel
    p.write_text(p.read_text(encoding="utf-8").replace(old, new), encoding="utf-8", newline="\n")
    st = p.stat()
    os.utime(p, ns=(st.st_atime_ns, st.st_mtime_ns + 2_000_000_000))  # make the change visible on coarse clocks


def test_runs_once_at_start_then_only_after_a_change_settles(repo):
    log = []
    w = watch.Watcher(repo, settle=2.0, say=log.append)
    first = w.tick(now=0.0)
    assert first["reason"] == "started" and first["ok"] and first["written"] == 0
    assert "map already up to date" in log[0]
    assert w.tick(now=5.0) is None                       # nothing changed: nothing runs

    touch_edit(repo, "tinyshop/pricing.py", "def tax_on(subtotal):", "def tax_on(subtotal, rate=TAX_RATE):")
    assert w.tick(now=10.0) is None                      # seen, but waiting for the file to settle
    assert layer.check(repo)["drift"]                    # the map is stale at this point
    touch_edit(repo, "tinyshop/pricing.py", "rate=TAX_RATE", "rate=0.08")
    assert w.tick(now=11.0) is None                      # changed again: the wait starts over
    assert w.tick(now=12.5) is None
    run = w.tick(now=13.5)
    assert run["reason"] == "change detected" and run["reanalysed"] == 1 and run["drift"] == 0
    assert run["changes"] == ["tinyshop.pricing: interface: `tax_on(subtotal)` is now `tax_on(subtotal, rate=0.08)`"]
    assert "tinyshop.pricing: interface:" in log[-1] and layer.check(repo)["drift"] == []
    assert w.tick(now=20.0) is None and len(w.runs) == 2  # its own writes to .vibe/ do not retrigger it


def test_a_new_commit_counts_as_a_change(repo):
    w = watch.Watcher(repo, settle=0.0)
    w.tick(now=0.0)
    (repo / "NOTES.txt").write_text("not python\n", encoding="utf-8")
    assert w.tick(now=1.0) is None                       # non-Python, uncommitted: not the map's business
    subprocess.run(["git", "-C", str(repo), "add", "-A"], check=True, capture_output=True)
    subprocess.run(["git", "-C", str(repo), *evalkit._GIT_ID, "commit", "-q", "-m", "Add notes"], check=True, capture_output=True)
    run = w.tick(now=2.0)
    assert run["reason"] == "change detected" and run["written"] == 0   # the commit touched no mapped file
    assert layer.check(repo) == {"drift": [], "notes": []}


def test_scheduled_runs_and_failures_do_not_stop_the_watcher(repo, tmp_path):
    w = watch.Watcher(repo, every=600)
    w.tick(now=0.0)
    w._last_run = 0.0
    assert w.tick(now=599.0) is None
    assert w.tick(now=601.0)["reason"] == "scheduled"

    bare = tmp_path / "unmapped"
    bare.mkdir()
    log = []
    w2 = watch.Watcher(bare, say=log.append)
    run = w2.tick(now=0.0)
    assert run["ok"] is False and "vibe init" in run["error"] and "FAILED" in log[0]
    assert w2.tick(now=5.0) is None                      # still alive, still polling


def test_auto_maintenance_through_the_web_api(repo, tmp_path):
    try:
        assert web.status(str(repo))["watching"] is False
        with pytest.raises(web.ApiError):
            web.set_watching(str(tmp_path), True)        # no map there: refused
        assert web.set_watching(str(repo), True) == {"watching": True}
        w = web._watchers[str(repo)][0]
        w.interval = w.settle = 0.05
        for _ in range(100):                              # the background thread's first run
            if w.runs:
                break
            time.sleep(0.05)
        st = web.status(str(repo))
        assert st["watching"] and st["runs"][0]["reason"] == "started"
        assert web.set_watching(str(repo), False) == {"watching": False}
        assert web.status(str(repo))["runs"] == []
    finally:
        web.stop_watchers()
    assert not web._watchers and threading.active_count() >= 1
