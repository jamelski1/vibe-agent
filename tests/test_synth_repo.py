"""Offline tests for the synthetic seed repositories in eval/gen_synth.py: determinism, the pinned hashes,
the manifest against the code, the planted mess against vibe's own detector, and the derived tasks."""
import json
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "eval"))
import gen_synth  # noqa: E402
import run_eval  # noqa: E402
from vibeagent import functions, layer  # noqa: E402

PINS = json.loads((ROOT / "eval" / "synth.json").read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def generated(tmp_path_factory):
    """Every size generated once, with its manifest."""
    out = {}
    for size in gen_synth.SIZES:
        path = tmp_path_factory.mktemp("synth") / f"synth-{size}"
        manifest = gen_synth.generate(size, path, PINS["seed"])
        out[size] = (path, manifest)
    return out


def test_generation_is_deterministic(tmp_path):
    a = gen_synth.generate("small", tmp_path / "a", PINS["seed"])
    b = gen_synth.generate("small", tmp_path / "b", PINS["seed"])
    assert a["tree_hash"] == b["tree_hash"] == gen_synth.tree_hash(tmp_path / "a") == gen_synth.tree_hash(tmp_path / "b")
    files_a = {p.relative_to(tmp_path / "a"): p.read_bytes() for p in (tmp_path / "a").rglob("*") if p.is_file()}
    files_b = {p.relative_to(tmp_path / "b"): p.read_bytes() for p in (tmp_path / "b").rglob("*") if p.is_file()}
    assert files_a == files_b
    # a different seed is a different repository; the same seed at another size shares its first areas
    assert gen_synth.generate("small", tmp_path / "c", PINS["seed"] + 1)["tree_hash"] != a["tree_hash"]
    assert gen_synth.build(PINS["seed"], "medium").areas[0].name == a["areas"][0]


def test_pinned_hashes_match_regeneration(generated):
    for size, (path, manifest) in generated.items():
        pin = PINS["sizes"][size]
        assert manifest["tree_hash"] == pin["tree_hash"], f"synth-{size} no longer regenerates to its pinned hash"
        assert manifest["counts"] == pin["counts"] and manifest["areas"] == pin["areas"]
    assert gen_synth.verify(["small"]) == []
    record = (ROOT / "eval" / "SYNTH.md").read_text(encoding="utf-8")
    for size, pin in PINS["sizes"].items():
        assert pin["tree_hash"] in record and f"`synth-{size}`" in record


def test_sizes_scale_as_designed(generated):
    counts = {size: m["counts"] for size, (_, m) in generated.items()}
    assert 14 <= counts["small"]["source_modules"] <= 18
    assert 55 <= counts["medium"]["source_modules"] <= 66
    assert 190 <= counts["large"]["source_modules"] <= 210
    assert counts["small"]["code_tokens"] < counts["medium"]["code_tokens"] < counts["large"]["code_tokens"]
    for size, (path, manifest) in generated.items():
        assert manifest["package"] == "harborline" and manifest["test_cmd"] == gen_synth.TEST_CMD
        assert len(manifest["planted"]["duplicates"]) == 3
        assert len(manifest["planted"]["dead_code"]["functions"]) >= 5 and manifest["planted"]["dead_code"]["modules"]
        assert manifest["planted"]["naming_pocket"]["functions"]


def test_generated_suites_pass_at_every_size(generated):
    for size, (path, manifest) in generated.items():
        cmd = [sys.executable if c == "python" else c for c in manifest["test_cmd"]]
        p = subprocess.run(cmd, cwd=str(path), capture_output=True, text=True)
        assert p.returncode == 0, f"synth-{size}: {p.stderr[-1500:]}"
        assert "OK" in p.stderr


def test_manifest_matches_an_independent_ast_walk(generated):
    for size, (path, manifest) in generated.items():
        assert gen_synth.verify_manifest(path, manifest) == []
        # every call edge is a real function and every planted item points at code that exists
        for caller, callee in manifest["call_edges"]:
            assert caller in manifest["functions"] and callee in manifest["functions"]
        for dup in manifest["planted"]["duplicates"]:
            assert all(f in manifest["functions"] for f in dup["functions"])
    # the check has teeth: a manifest with one call removed, or one dead function dropped, fails
    path, manifest = generated["small"]
    broken = json.loads(json.dumps(manifest))
    fid = next(f for f, r in broken["functions"].items() if r.get("calls"))
    broken["functions"][fid]["calls"] = broken["functions"][fid]["calls"][1:]
    assert any(fid in p for p in gen_synth.verify_manifest(path, broken))
    broken = json.loads(json.dumps(manifest))
    broken["planted"]["dead_code"]["functions"].pop()
    assert gen_synth.verify_manifest(path, broken)
    broken = json.loads(json.dumps(manifest))
    broken["planted"]["naming_pocket"]["modules"] = broken["planted"]["naming_pocket"]["modules"][:-1]
    assert gen_synth.verify_manifest(path, broken)


def test_vibe_finds_exactly_the_planted_duplicates_and_maps_every_module(generated):
    for size, (path, manifest) in generated.items():
        rep = layer.build(path, incremental=False)
        counts = manifest["counts"]
        assert rep["modules"] == counts["source_modules"] + counts["package_modules"] + counts["test_modules"]
        state = json.loads((path / ".vibe" / "state.json").read_text(encoding="utf-8"))
        found_identical = {tuple(sorted(g)) for g in state["duplicates"]["identical"]}
        found_similar = {tuple(sorted(p[:2])) for p in state["duplicates"]["similar"]}
        planted = manifest["planted"]["duplicates"]
        assert found_identical == {tuple(sorted(d["functions"])) for d in planted if d["kind"] == "identical"}
        assert found_similar == {tuple(sorted(d["functions"])) for d in planted if d["kind"] == "similar"}
        if size == "medium":
            assert (path / ".vibe" / "modules" / "harborline.core.money.md").exists()
            assert "render_table" in (path / ".vibe" / "DUPLICATES.md").read_text(encoding="utf-8")


def test_derived_tasks_are_committed_and_sound(generated):
    for size, (path, manifest) in generated.items():
        name = f"synth-{size}"
        committed = {p.stem: json.loads(p.read_text(encoding="utf-8")) for p in (ROOT / "eval" / "tasks" / name).glob("orient-*.json")}
        derived = {t["id"]: t for t in gen_synth.derive_tasks(manifest, name)}
        assert committed == derived, f"{name}: run `python eval/gen_synth.py tasks` to refresh the orientation tasks"
        assert len(derived) >= 4
        for task in derived.values():
            assert task["kind"] == "orientation" and task["repo"] == name
            ok, total, missed = run_eval.score_key_facts(task["reference_answer"], task["scoring"]["facts"])
            assert ok == total, (task["id"], missed)
            assert run_eval.score_key_facts("I do not know.", task["scoring"]["facts"])[0] < total


def test_eval_harness_prepares_synthetic_repos(generated, tmp_path):
    repos = run_eval.load_repos()
    for size in gen_synth.SIZES:
        spec = repos[f"synth-{size}"]
        assert spec["generated"]["tree_hash"] == PINS["sizes"][size]["tree_hash"] and spec["generated"]["seed"] == PINS["seed"]
        assert spec["size"] == size and spec["test_cmd"] == gen_synth.TEST_CMD and "harborline" in spec["agent_notes"]
    # ensure() regenerates a cache copy whose tree has drifted, and refuses one whose pin is wrong
    cache = tmp_path / "cache"
    spec = repos["synth-small"]
    path = gen_synth.ensure("synth-small", spec, cache)
    assert gen_synth.tree_hash(path) == spec["generated"]["tree_hash"]
    (path / "harborline" / "core" / "money.py").write_text("# drifted\n", encoding="utf-8")
    assert gen_synth.ensure("synth-small", spec, cache) == path and "drifted" not in (path / "harborline" / "core" / "money.py").read_text()
    wrong = json.loads(json.dumps(spec))
    wrong["generated"]["tree_hash"] = "0" * 64
    with pytest.raises(gen_synth.SynthError):
        gen_synth.ensure("synth-wrong", wrong, cache)
    assert not (cache / "synth-wrong").exists()
    # a sandbox built from a generated repository is the plain code plus the condition's metadata, and the
    # bug-fix task's seeded defect and reference solution apply to it
    subprocess.run(["git", "init", "-q", "-b", "main", str(path)], check=True)
    subprocess.run(["git", "-C", str(path), "add", "-A"], check=True)
    subprocess.run(["git", "-C", str(path), *run_eval._GIT_ID, "commit", "-q", "-m", "fixture"], check=True)
    task = run_eval.load_task("synth-small", "orient-dead-code")
    dest, commit, seconds, size = run_eval.prepare_sandbox("synth-small", task, "full", str(path))
    try:
        assert dest.name == "harborline" and (dest / ".vibe" / "MAP.md").exists()
        assert (dest / "harborline" / "core" / "money.py").exists() and (dest / "tests" / "test_core_money.py").exists()
        assert "harborline" in (dest / "CLAUDE.md").read_text(encoding="utf-8") and size > 1000
    finally:
        run_eval._remove(dest)
