"""Offline end-to-end test: mock model + scripted proposer. Run: python -m pytest tests -q"""
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def mh(*args):
    p = subprocess.run([sys.executable, "-m", "metaharness.cli", *map(str, args)],
                       cwd=ROOT, capture_output=True, text=True)
    assert p.returncode == 0, p.stdout + p.stderr
    return p.stdout


def test_search_loop(tmp_path):
    run = tmp_path / "run"
    fake = f'"{sys.executable}" "{ROOT / "tests" / "fake_proposer.py"}"'
    mh("init", run, "--data", ROOT / "data" / "toy_tickets.jsonl", "--backend", "mock",
       "--workers", 4, "--proposer-cmd", fake)
    mh("run", run, "-n", 1, "-k", 2)

    cands = {p.name: json.loads((p / "meta.json").read_text()) for p in (run / "candidates").iterdir()}
    assert [c["status"] for _, c in sorted(cands.items())] == ["ok", "ok", "invalid", "ok"]
    assert (run / "candidates" / "002_broken" / "error.txt").exists()

    knn = run / "candidates" / "003_retrieval_knn"
    scores = json.loads((knn / "scores.json").read_text())
    few = json.loads((run / "candidates" / "000_few_shot" / "scores.json").read_text())
    assert scores["n"] == 60 and scores["accuracy"] > few["accuracy"]

    # every evaluated example has a trace with the full prompt and a result line
    traces = sorted((knn / "traces").glob("ex*.jsonl"))
    assert len(traces) == 60
    lines = [json.loads(l) for l in traces[0].read_text(encoding="utf-8").splitlines()]
    assert lines[0]["event"] == "llm_call" and "prompt" in lines[0] and lines[-1]["event"] == "result"

    frontier = json.loads((run / "frontier.json").read_text())
    assert "003_retrieval_knn" in [c["id"] for c in frontier]
    assert "yes" in (run / "index.tsv").read_text()

    # held-out results land outside the proposer-visible run directory
    out = mh("test", run)
    assert "003_retrieval_knn" in out
    assert (tmp_path / "run.heldout" / "003_retrieval_knn" / "scores.json").exists()
    assert not list(run.rglob("*heldout*"))


def test_rag_domain(tmp_path):
    run = tmp_path / "rag"
    mh("init", run, "--domain", "rag", "--data", ROOT / "data" / "toy_ops.jsonl", "--backend", "mock", "--workers", 4)
    assert "class Harness" in (run / "SKILL.md").read_text() and "{{DOMAIN}}" not in (run / "SKILL.md").read_text()
    mh("eval", run, ROOT / "tests" / "rag_by_opname.py")
    score = lambda c: json.loads((run / "candidates" / c / "scores.json").read_text())
    assert score("000_no_retrieval")["accuracy"] == 0
    good = score("002_rag_by_opname")
    assert good["n"] == 42 and good["accuracy"] > score("001_overlap_top4")["accuracy"]
    assert "zarn" in good["per_topic_accuracy"]
    # a classification harness is rejected by the rag domain's interface check
    p = subprocess.run([sys.executable, "-m", "metaharness.cli", "eval", str(run),
                        str(ROOT / "metaharness" / "seeds" / "textclf" / "zero_shot.py")],
                       cwd=ROOT, capture_output=True, text=True)
    assert p.returncode == 1 and "invalid" in p.stdout
