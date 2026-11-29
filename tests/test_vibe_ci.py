"""Offline tests for the GitHub Actions workflow generator.

GitHub itself cannot be exercised offline, so these check the generated file and then run the
exact shell the workflow's steps contain against a local bare repository standing in for GitHub.
"""
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from vibeagent import ci, evalkit, layer, web

ROOT = Path(__file__).resolve().parent.parent
TASK_DIR = ROOT / "evals" / "tinyshop"
TASK = json.loads((TASK_DIR / "task.json").read_text(encoding="utf-8"))


def git(repo, *args):
    return subprocess.run(["git", "-C", str(repo), *evalkit._GIT_ID, *args], capture_output=True, text=True)


def test_workflow_text_for_each_mode_and_source():
    own = ci.workflow("commit")
    assert own.startswith(ci.MARK) and "contents: write" in own and "fetch-depth: 0" in own
    assert "- '.vibe/**'" in own and "- 'README-AI.md'" in own         # its own commits do not retrigger it
    assert "python -m vibeagent update ." in own and "git push" in own
    assert ci.TOOL_DIR not in own                                       # tool is in the repo: no second checkout

    ext = ci.workflow("commit", "acme/vibe-agent", "main", "VIBE_AGENT_TOKEN")
    assert "repository: acme/vibe-agent" in ext and "ref: main" in ext
    assert "token: ${{ secrets.VIBE_AGENT_TOKEN }}" in ext and f"PYTHONPATH: {ci.TOOL_DIR}" in ext
    assert "token:" not in ci.workflow("commit", "acme/vibe-agent", "main", "")

    chk = ci.workflow("check", "acme/vibe-agent")
    assert "contents: read" in chk and "git push" not in chk and "vibeagent update" not in chk
    assert "(mode: check)" in chk

    for bad in ({"mode": "deploy"}, {"source": "acme/x\n  evil: 1"}, {"token_secret": "A }} B"}):
        with pytest.raises(ValueError):
            ci.workflow(**{"mode": "commit", **bad})

    yaml = pytest.importorskip("yaml")                                  # stricter check where PyYAML happens to exist
    for text in (own, ext, chk):
        doc = yaml.safe_load(text)
        assert doc["jobs"]["map"]["steps"][0]["uses"] == "actions/checkout@v4"
    steps = yaml.safe_load(ext)["jobs"]["map"]["steps"]
    assert steps[3]["run"].strip() == ci.UPDATE_SCRIPT and steps[4]["run"].strip() == ci.COMMIT_SCRIPT


def test_install_remove_and_status(tmp_path):
    repo = evalkit.build_workspace(TASK_DIR, TASK, tmp_path / "repo")
    assert ci.status(repo) == "absent"
    info = ci.install(repo, source="acme/vibe-agent", ref="main")
    text = (repo / ci.WORKFLOW).read_text(encoding="utf-8")
    assert ci.status(repo) == "commit" and "repository: acme/vibe-agent" in text
    assert "token:" not in text and not any("secret" in t for t in info["todo"])   # public source: no token
    info = ci.install(repo, source="acme/private-fork", token_secret="VIBE_AGENT_TOKEN")
    assert "token: ${{ secrets.VIBE_AGENT_TOKEN }}" in (repo / ci.WORKFLOW).read_text(encoding="utf-8")
    assert any("secret named VIBE_AGENT_TOKEN" in t for t in info["todo"])
    ci.install(repo, mode="check", source="acme/vibe-agent")            # reinstalling replaces its own file
    assert ci.status(repo) == "check"
    assert ci.remove(repo) == "absent" and not (repo / ci.WORKFLOW).exists()

    (repo / ci.WORKFLOW).write_text("name: mine\n", encoding="utf-8")
    assert ci.status(repo) == "foreign"
    for fn in (ci.install, ci.remove):
        with pytest.raises(RuntimeError, match="left alone"):
            fn(repo)
    assert (repo / ci.WORKFLOW).read_text(encoding="utf-8") == "name: mine\n"

    assert ci.is_tool_repo(ROOT) and not ci.is_tool_repo(repo)
    assert ci.origin_repo(tmp_path) == ""


@pytest.mark.skipif(shutil.which("sh") is None, reason="needs a POSIX shell to run the workflow's steps")
def test_the_workflow_steps_refresh_commit_and_push(tmp_path):
    remote = tmp_path / "github.git"
    subprocess.run(["git", "init", "-q", "--bare", "-b", "main", str(remote)], check=True)
    repo = evalkit.build_workspace(TASK_DIR, TASK, tmp_path / "runner")
    git(repo, "remote", "add", "origin", str(remote))
    git(repo, "push", "-q", "-u", "origin", "main")
    env = {**os.environ, "PYTHONPATH": str(ROOT)}
    if shutil.which("python") is None:
        pytest.skip("the steps call `python`")

    def step(script):
        return subprocess.run(["sh", "-c", "set -e\n" + script], cwd=repo, env=env, capture_output=True, text=True)

    # first run: no map yet, so it is generated, committed and pushed
    assert step(ci.UPDATE_SCRIPT).returncode == 0
    out = step(ci.COMMIT_SCRIPT)
    assert out.returncode == 0, out.stderr
    pushed = git(remote, "show", "--stat", "--format=%an|%s", "main").stdout
    assert pushed.startswith("github-actions[bot]|Update architecture map [skip ci]")
    assert ".vibe/MAP.md" in pushed and "README-AI.md" in pushed

    # a code push: the map is refreshed incrementally and pushed with the change described
    p = repo / "tinyshop" / "pricing.py"
    p.write_text(p.read_text(encoding="utf-8").replace("def tax_on(subtotal):", "def tax_on(subtotal, rate=TAX_RATE):"),
                 encoding="utf-8", newline="\n")
    git(repo, "commit", "-q", "-am", "Let callers pass a tax rate")
    assert step(ci.UPDATE_SCRIPT).returncode == 0 and step(ci.COMMIT_SCRIPT).returncode == 0
    assert "`tax_on(subtotal, rate=TAX_RATE)`" in git(remote, "show", "main:.vibe/modules/tinyshop.pricing.md").stdout
    assert layer.check(repo) == {"drift": [], "notes": []}

    # nothing changed: no empty commit
    before = git(remote, "rev-parse", "main").stdout
    assert step(ci.UPDATE_SCRIPT).returncode == 0
    assert "nothing to commit" in step(ci.COMMIT_SCRIPT).stdout and git(remote, "rev-parse", "main").stdout == before

    # check mode fails the run when the map is stale
    p.write_text(p.read_text(encoding="utf-8").replace("rate=TAX_RATE", "rate=0.08"), encoding="utf-8", newline="\n")
    assert step(ci.CHECK_SCRIPT).returncode == 1


def test_settings_switch_and_cli(tmp_path, monkeypatch):
    monkeypatch.setenv("VIBE_AGENT_HOME", str(tmp_path / "home"))
    repo = evalkit.build_workspace(TASK_DIR, TASK, tmp_path / "repo")
    layer.build(repo, incremental=False)
    assert web.settings(str(repo))["repo"]["ci"] == "absent"
    st = web.change_settings({"repo": str(repo), "ci": {"repo": str(repo), "on": True}})
    assert st["repo"]["ci"] == "commit" and st["ci_notes"] and (repo / ci.WORKFLOW).exists()
    assert web.change_settings({"repo": str(repo), "ci": {"repo": str(repo), "on": False}})["repo"]["ci"] == "absent"

    run = lambda *a: subprocess.run([sys.executable, "-m", "vibeagent", *map(str, a)], cwd=ROOT, capture_output=True, text=True)
    out = run("ci", "install", repo, "--mode", "check", "--source", "acme/vibe-agent")
    assert "mode: check, tool from: acme/vibe-agent" in out.stdout and "secret named" not in out.stdout
    assert run("ci", "status", repo).stdout.strip() == "check"
    assert "removed" in run("ci", "remove", repo).stdout
