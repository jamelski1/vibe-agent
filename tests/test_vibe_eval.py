"""Offline tests for the with-map / without-map evaluation scaffold."""
import json
import shutil
import subprocess
import sys
from pathlib import Path

from vibeagent import evalkit

ROOT = Path(__file__).resolve().parent.parent
TASK_DIR = ROOT / "evals" / "tinyshop"


def test_scripted_run_records_both_arms(tmp_path):
    p = subprocess.run([sys.executable, "-m", "vibeagent", "eval", str(TASK_DIR), "--out", str(tmp_path / "out")],
                       cwd=ROOT, capture_output=True, text=True)
    assert p.returncode == 0, p.stdout + p.stderr
    assert "not a model" in p.stdout
    res = json.loads((tmp_path / "out" / "results.json").read_text(encoding="utf-8"))
    without, with_map = res["arms"]
    assert (without["arm"], with_map["arm"]) == ("without_map", "with_map")
    for arm in res["arms"]:
        assert arm["tests_passed_before"] and arm["task_succeeded"] and arm["tests_pass"]
        assert isinstance(arm["context_tokens"], int) and arm["context_tokens"] > 0
    assert without["map_in_sync"] is None and with_map["map_in_sync"] is True
    assert not (tmp_path / "out" / "without_map" / "repo" / ".vibe").exists()

    # the trace accounts for every token charged, and the map arm started from the map
    trace = [json.loads(l) for l in (tmp_path / "out" / "with_map" / "trace.jsonl").read_text().splitlines()]
    assert sum(t["tokens"] for t in trace) == with_map["context_tokens"]
    assert [t["target"] for t in trace[:2]] == [".vibe/AGENTS.md", ".vibe/MAP.md"]
    assert trace[-1]["action"] == "vibe_update" and "tinyshop.pricing" in trace[-1]["changes"]


def test_success_depends_on_what_the_agent_found(tmp_path):
    """An agent that never locates the code cannot edit it, and the task is recorded as failed."""
    task_dir = tmp_path / "task"
    shutil.copytree(TASK_DIR, task_dir, ignore=shutil.ignore_patterns("__pycache__"))
    task = json.loads((task_dir / "task.json").read_text(encoding="utf-8"))
    task["keywords"], task["symbols"] = ["zzz-no-match"], ["zzz_no_match"]
    (task_dir / "task.json").write_text(json.dumps(task), encoding="utf-8")
    res = evalkit.evaluate(task_dir, tmp_path / "out")
    for arm in res["arms"]:
        assert arm["task_succeeded"] is False and arm["tests_pass"] is True


def test_external_agent_command(tmp_path):
    cmd = f'"{sys.executable}" "{ROOT / "tests" / "fake_eval_agent.py"}"'
    res = evalkit.evaluate(TASK_DIR, tmp_path / "out", agent_cmd=cmd)
    without, with_map = res["arms"]
    assert (without["context_tokens"], with_map["context_tokens"]) == (1000, 1500)
    assert not without["task_succeeded"] and without["tests_pass"]
