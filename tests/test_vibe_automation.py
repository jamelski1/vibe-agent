"""Offline tests for always-on maintenance: git hook, background watcher, and their settings API.

Nothing here touches the real start-up registry or the real per-user settings folder: the settings
folder is redirected to a temp directory, and the two functions that change the machine
(`_startup_set`, `_spawn`) are replaced with recorders.
"""
import json
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest

from vibeagent import automation, evalkit, layer, web

ROOT = Path(__file__).resolve().parent.parent
TASK_DIR = ROOT / "evals" / "tinyshop"
TASK = json.loads((TASK_DIR / "task.json").read_text(encoding="utf-8"))


@pytest.fixture(autouse=True)
def sandbox(tmp_path, monkeypatch):
    calls = {"startup": [], "spawn": 0}
    monkeypatch.setenv("VIBE_AGENT_HOME", str(tmp_path / "vibe-home"))
    monkeypatch.setattr(automation, "_startup_set", lambda cmd: calls["startup"].append(cmd))
    monkeypatch.setattr(automation, "_spawn", lambda: calls.__setitem__("spawn", calls["spawn"] + 1))
    monkeypatch.setattr(automation, "startup_registered", lambda: bool(calls["startup"] and calls["startup"][-1]))
    return calls


@pytest.fixture
def repo(tmp_path):
    r = evalkit.build_workspace(TASK_DIR, TASK, tmp_path / "repo")
    layer.build(r, incremental=False)
    return r


def git(repo, *args):
    return subprocess.run(["git", "-C", str(repo), *evalkit._GIT_ID, *args], capture_output=True, text=True)


def test_commit_hook_refreshes_and_commits_the_map(repo):
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "Add map")
    assert automation.hook_status(repo) == "absent"
    assert automation.set_hook(repo, True) == "installed"

    p = repo / "tinyshop" / "pricing.py"
    p.write_text(p.read_text(encoding="utf-8").replace("def tax_on(subtotal):", "def tax_on(subtotal, rate=TAX_RATE):"),
                 encoding="utf-8", newline="\n")
    out = git(repo, "commit", "-q", "-am", "Let callers pass a tax rate")
    assert out.returncode == 0, out.stderr

    committed = git(repo, "show", "--stat", "--format=", "HEAD").stdout
    assert "tinyshop/pricing.py" in committed and ".vibe/modules/tinyshop.pricing.md" in committed
    assert "`tax_on(subtotal, rate=TAX_RATE)`" in git(repo, "show", "HEAD:.vibe/modules/tinyshop.pricing.md").stdout
    assert layer.check(repo)["drift"] == [] and git(repo, "status", "--porcelain").stdout == ""

    assert automation.set_hook(repo, False) == "absent"


def test_hook_never_blocks_a_commit_or_replaces_someone_elses(repo, tmp_path):
    automation.set_hook(repo, True)
    (repo / ".vibe" / "state.json").write_text("not json", encoding="utf-8")   # make `vibe update` fail
    (repo / "NOTE.txt").write_text("x\n", encoding="utf-8")
    git(repo, "add", "NOTE.txt")
    out = git(repo, "commit", "-q", "-m", "Add note")
    assert out.returncode == 0 and "committing anyway" in out.stderr

    hook = automation._hooks_dir(repo) / "pre-commit"
    hook.write_text("#!/bin/sh\necho custom\n", encoding="utf-8")
    assert automation.hook_status(repo) == "foreign"
    for on in (True, False):
        with pytest.raises(RuntimeError, match="did not write"):
            automation.set_hook(repo, on)
    assert hook.read_text(encoding="utf-8") == "#!/bin/sh\necho custom\n"

    plain = tmp_path / "plain"
    plain.mkdir()
    assert automation.hook_status(plain) == "no-git"
    assert '"C:/a b/\\$x"' == automation._sh("C:\\a b\\$x")      # paths are safe inside the sh script


def test_background_switch_registers_startup_and_spawns_once(sandbox, repo):
    if not automation.startup_supported():
        with pytest.raises(RuntimeError, match="Windows"):
            automation.set_background(True)
        return
    automation.set_watched(repo, True)
    cfg = automation.set_background(True)
    assert cfg["background"] and cfg["watch"] == [str(repo.resolve())]
    cmd = sandbox["startup"][-1]
    launcher = automation.home() / "watch_launcher.pyw"
    assert cmd.endswith(f'"{launcher}"') and "automation.run_background()" in launcher.read_text(encoding="utf-8")
    assert sandbox["spawn"] == 1

    automation.set_background(False)
    assert sandbox["startup"][-1] is None and automation.load_config()["background"] is False


def test_background_process_follows_the_settings_file(repo):
    assert automation.run_background() == 0                 # switched off: exits at once
    assert automation.status() == {"running": False}

    cfg = automation.load_config()
    cfg.update(background=True, interval=1.0, watch=[str(repo.resolve()), str(repo / "gone")])
    automation.save_config(cfg)
    t = threading.Thread(target=automation.run_background, daemon=True)
    t.start()
    for _ in range(100):
        if automation.status()["running"]:
            break
        time.sleep(0.05)
    st = automation.status()
    assert st["running"] and st["last_runs"][str(repo.resolve())]["reason"] == "started"
    assert automation.run_background() == 0                 # a second instance refuses to start
    assert "started: map already up to date" in (automation.home() / "watch.log").read_text(encoding="utf-8")

    cfg["background"] = False                               # switching it off stops the process
    automation.save_config(cfg)
    t.join(timeout=5)
    assert not t.is_alive() and automation.status() == {"running": False}


def test_settings_api(sandbox, repo, tmp_path):
    st = web.settings(str(repo))
    assert st["repo"] == {"path": str(repo.resolve()), "name": "repo", "has_map": True, "watched": False, "hook": "absent", "ci": "absent"}
    assert st["background"]["enabled"] is False and st["background"]["repos"] == []

    st = web.change_settings({"repo": str(repo), "hook": {"repo": str(repo), "on": True},
                              "watch": {"repo": str(repo), "on": True}, "interval": "10", "every_minutes": 30})
    assert st["repo"]["hook"] == "installed" and st["repo"]["watched"]
    assert (st["background"]["interval"], st["background"]["every_minutes"]) == (10.0, 30.0)
    assert [r["path"] for r in st["background"]["repos"]] == [str(repo.resolve())]

    st = web.change_settings({"repo": str(repo), "hook": {"repo": str(repo), "on": False},
                              "watch": {"repo": str(repo), "on": False}})
    assert st["repo"]["hook"] == "absent" and st["background"]["repos"] == []

    unmapped = evalkit.build_workspace(TASK_DIR, TASK, tmp_path / "unmapped")
    for key in ("hook", "watch"):
        with pytest.raises(web.ApiError, match="no current map"):
            web.change_settings({key: {"repo": str(unmapped), "on": True}})
    with pytest.raises(web.ApiError, match="numbers"):
        web.change_settings({"interval": "soon"})
    assert automation.load_config()["interval"] == 10.0
    assert web.change_settings({"interval": 0.01})["background"]["interval"] == 1.0   # clamped

    if automation.startup_supported():
        assert web.change_settings({"background": True})["background"]["starts_at_login"] is True
        assert web.change_settings({"background": False})["background"]["enabled"] is False
    else:
        with pytest.raises(web.ApiError, match="Windows"):
            web.change_settings({"background": True})


def test_cli_hook_and_background_status(repo, tmp_path):
    env = {**__import__("os").environ, "VIBE_AGENT_HOME": str(tmp_path / "cli-home")}
    run = lambda *a: subprocess.run([sys.executable, "-m", "vibeagent", *map(str, a)], cwd=ROOT, capture_output=True, text=True, env=env)
    assert "installed" in run("hook", "install", repo).stdout
    assert run("hook", "status", repo).stdout.strip() == "installed"
    assert "removed" in run("hook", "remove", repo).stdout
    out = run("background", "add", repo).stdout
    assert "background maintenance: off (not running" in out and str(repo.resolve()) in out
    assert "(no repositories on the watch list)" in run("background", "remove", repo).stdout
