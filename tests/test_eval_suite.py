"""Offline tests for the evaluation harness in eval/. No agent is ever called and nothing is fetched:
the pinned tinyshop is replaced by the same project built locally by scripts/make_demo_repo.py."""
import csv
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "eval"))
sys.path.insert(0, str(ROOT / "scripts"))
import make_demo_repo  # noqa: E402
import run_eval  # noqa: E402


@pytest.fixture(scope="module")
def source(tmp_path_factory):
    return str(make_demo_repo.make(tmp_path_factory.mktemp("src") / "tinyshop"))


def test_pinned_repos_are_recorded_consistently():
    repos = run_eval.load_repos()
    record = (ROOT / "eval" / "REPOS.md").read_text(encoding="utf-8")
    assert {r["size"] for r in repos.values()} == {"small", "medium", "large", "extreme"}
    pins = json.loads((ROOT / "eval" / "synth.json").read_text(encoding="utf-8"))
    for name, spec in repos.items():
        assert f"`{name}`" in record
        if spec.get("generated"):                                            # the synthetic tier is pinned by tree hash
            gen = spec["generated"]
            assert len(gen["tree_hash"]) == 64 and gen["tree_hash"] in record
            assert gen["tree_hash"] == pins["sizes"][gen["size"]]["tree_hash"] and gen["seed"] == pins["seed"]
            assert "commit" not in spec and "url" not in spec
        else:                                                                # the real tier is pinned by commit
            assert len(spec["commit"]) == 40 and spec["commit"] in record
    assert {n for n, s in repos.items() if s.get("generated")} == {"synth-small", "synth-medium", "synth-large"}
    assert repos["tinyshop"]["commit"] == "290c19de239d83c41892e5edc65b15f6173f635b"
    django = repos["django"]                                                  # the extreme tier: full clone, two conditions
    assert django["tag"] == "5.2" and django["shallow"] is False and django["copy"] == "clone-shared"
    assert django["conditions"] == ["none", "full"] and django["scale"]["python_files"] == 2818
    assert django["commit"] == "9e7cc2b628fe8fd3895986af9b7fc9525034c1b0" and "327.5" in record
    assert repos["flask"]["tag"] == "3.1.0"
    ignored = (ROOT / "eval" / ".gitignore").read_text(encoding="utf-8")
    assert "cache/" in ignored and "results/runs/" in ignored            # fetched repos are never vendored


def test_django_tasks_are_well_formed():
    """The extreme tier's tasks, checked without Django: format, held-out files, and that the harness hooks they
    use exist. Their selfcheck needs the real clone and is run by hand (see REPOS.md)."""
    tasks = [run_eval.load_task("django", t) for t in run_eval.tasks_for("django")]
    assert sorted(t["kind"] for t in tasks) == ["bugfix", "bugfix", "feature"]
    for task in tasks:
        assert task["repo"] == "django" and task["subsystem"] and task["visible_tests"]
        assert task["scoring"]["type"] == "django_tests" and task["reference"]
        entries = run_eval.django_test_entries(task)
        for e in entries:
            assert e["label"] and e["dest"].startswith("tests/") and e["file"].parent.name == "hidden"
            assert run_eval.count_tests(e["file"]) >= 3
        if task["kind"] == "bugfix":
            assert task["setup"]["patches"] and task["setup"]["remove"] == [e["dest"] for e in entries]
            assert all(e["file"].name == Path(e["dest"]).name for e in entries)   # Django's own modules, held out
        else:
            assert "setup" not in task
    chain = run_eval.load_task("django", "bugfix-truncatechars-chain")           # the two-subsystem task
    assert len(run_eval.django_test_entries(chain)) == 2 and len({p["file"] for p in chain["setup"]["patches"]}) == 2
    subsystems = {t["subsystem"].split()[0] for t in tasks}
    assert len(subsystems) >= 2


def test_stress_battery_tasks_are_well_formed():
    """The stress battery on the synthetic repositories: every task states its design, the files it expects to
    change, and has held-out tests; the cross-cutting task names every area; selfcheck is run by hand against
    the generated repositories (it needs them in the cache)."""
    expected = {"synth-medium": {"api-tariff-threading", "feature-roster-table", "bugfix-surcharge-floor"},
                "synth-large": {"api-tariff-threading", "feature-roster-table", "bugfix-surcharge-floor",
                                "feature-name-limit-everywhere"}}
    for repo, ids in expected.items():
        for task_id in ids:
            task = run_eval.load_task(repo, task_id)
            assert task["design"].startswith("stress battery") and task["files_expected"] and task["reference"]
            hidden = task["_dir"] / task["scoring"]["tests"]
            assert hidden.parent.name == "hidden" and run_eval.count_tests(hidden) >= 3
            touched = {p["file"] for p in task["reference"]}
            assert touched == set(task["files_expected"])
            assert (task["kind"] == "bugfix") == bool((task.get("setup") or {}).get("patches"))
    threading = run_eval.load_task("synth-large", "api-tariff-threading")
    assert len(threading["files_expected"]) >= 4                                   # several modules must change
    everywhere = run_eval.load_task("synth-large", "feature-name-limit-everywhere")
    pins = json.loads((ROOT / "eval" / "synth.json").read_text(encoding="utf-8"))
    areas = pins["sizes"]["large"]["areas"]
    assert {f"harborline/{a}/service.py" for a in areas} <= set(everywhere["files_expected"])
    assert run_eval.count_tests(everywhere["_dir"] / everywhere["scoring"]["tests"]) == len(areas) + 1


def test_task_battery_is_complete_and_sound(source):
    tasks = [run_eval.load_task("tinyshop", t) for t in run_eval.tasks_for("tinyshop")]
    kinds = [t["kind"] for t in tasks]
    assert kinds.count("orientation") >= 2 and kinds.count("bugfix") >= 2 and kinds.count("feature") >= 2
    for task in tasks:
        assert task["prompt"] and task["repo"] == "tinyshop"
        if task["kind"] == "orientation":
            assert task["scoring"]["type"] == "key_facts" and task["reference_answer"]
        else:
            hidden = task["_dir"] / task["scoring"]["tests"]
            assert hidden.parent.name == "hidden" and run_eval.count_tests(hidden) >= 3 and task["reference"]
        assert (task["kind"] == "bugfix") == bool((task.get("setup") or {}).get("patches"))
    # the held-out tests are not in the repository the agent is given
    visible = {p.name for p in Path(source).rglob("*.py")}
    assert not visible & {p.name for p in (ROOT / "eval" / "tasks" / "tinyshop" / "hidden").glob("*.py")}
    assert run_eval.selfcheck("tinyshop", source) == []


def test_conditions_differ_only_in_the_metadata(source):
    task = run_eval.load_task("tinyshop", "bugfix-last-unit")
    trees, built = {}, {}
    for condition in run_eval.CONDITIONS:
        dest, commit, seconds, size = run_eval.prepare_sandbox("tinyshop", task, condition, source)
        try:
            assert dest.name == "tinyshop" and ROOT not in dest.parents           # outside this repository
            trees[condition] = {p.relative_to(dest).as_posix(): p.read_text(encoding="utf-8")
                                for p in dest.rglob("*") if p.is_file() and ".git" not in p.parts}
            built[condition] = (seconds, size)
        finally:
            run_eval._remove(dest)
    none, only, full = (trees[c] for c in run_eval.CONDITIONS)
    meta = lambda path: path.startswith(".vibe/") or path in ("README-AI.md", "README.md", "CLAUDE.md")
    code = lambda tree: {k: v for k, v in tree.items() if not meta(k)}
    assert code(none) == code(only) == code(full)                                 # identical code everywhere
    assert "if quantity >= self.available(sku):" in none["tinyshop/inventory.py"]  # the seeded defect is live

    assert not any(k.startswith(".vibe/") for k in none) and "README-AI.md" not in none
    assert "vibe" not in none["README.md"] and "vibe" not in none["CLAUDE.md"]
    assert [k for k in only if k.startswith(".vibe/")] == [".vibe/MAP.md"] and "README-AI.md" not in only
    assert ".vibe/MAP.md" in only["CLAUDE.md"] and "README-AI" not in only["CLAUDE.md"]
    assert "modules/" not in only[".vibe/MAP.md"].split("## Source modules")[0]   # no pointers to files it lacks
    for needed in (".vibe/MAP.md", ".vibe/FUNCTIONS.md", ".vibe/DUPLICATES.md", ".vibe/state.json",
                   ".vibe/modules/tinyshop.inventory.md", "README-AI.md"):
        assert needed in full
    assert "README-AI.md" in full["CLAUDE.md"] and "README-AI.md" in full["README.md"]
    assert none["CLAUDE.md"] in full["CLAUDE.md"].replace(full["CLAUDE.md"].split("\n\n")[1] + "\n\n", "")

    assert built["none"] == (0.0, 0)                                              # the cost is charged to the treatment
    assert 0 < built["map-only"][1] < built["full"][1] and built["full"][0] > 0


def test_dry_run_writes_one_marked_row_and_cleans_up(source, tmp_path):
    results = tmp_path / "out" / "results.csv"
    rows = [run_eval.run_once("tinyshop", "bugfix-last-unit", c, run=n, dry_run=True, source_dir=source, results=results)
            for n, c in enumerate(("none", "full"), 1)]
    assert run_eval.run_once("tinyshop", "orient-tax-rate", "none", dry_run=True, source_dir=source, results=results)
    with open(results, encoding="utf-8", newline="") as f:
        reader = csv.DictReader(f)
        assert reader.fieldnames == run_eval.COLUMNS == [
            "timestamp", "repo", "commit", "task", "condition", "model", "run", "tests_passed", "tests_total",
            "input_tokens", "output_tokens", "files_opened_before_first_edit", "hallucinated_refs",
            "map_build_seconds", "map_build_tokens", "wall_seconds", "dry_run",
            "visible_tests_passed", "visible_tests_total", "peak_context_tokens", "agent", "agent_version",
            "new_duplicate_groups"]
        written = list(reader)
    assert [(r["condition"], r["run"], r["dry_run"]) for r in written] == [("none", "1", "true"), ("full", "2", "true"), ("none", "1", "true")]
    first, second, question = written
    assert (first["tests_passed"], first["tests_total"]) == ("2", "5")            # the defect is unfixed, so most fail
    assert first["input_tokens"] == first["hallucinated_refs"] == "" and first["wall_seconds"] == "0.0"
    assert first["map_build_tokens"] == "0" and int(second["map_build_tokens"]) > 1000
    assert (question["tests_passed"], question["tests_total"]) == ("0", "4")      # no answer, no facts
    # the repository's own suite still passes after a code task (nothing was changed here); orientation leaves it empty
    assert first["visible_tests_passed"] == first["visible_tests_total"] and int(first["visible_tests_total"]) >= 9
    assert (question["visible_tests_passed"], question["visible_tests_total"]) == ("", "")
    assert first["peak_context_tokens"] == question["peak_context_tokens"] == ""  # no agent, no context
    assert (Path(rows[0]["_run_dir"]) / "visible_tests.txt").exists()
    assert first["agent"] == "claude-code" and first["agent_version"] == "" and first["model"] == ""  # dry: no model needed
    assert first["new_duplicate_groups"] == "0" and question["new_duplicate_groups"] == ""   # scanned twice, nothing new
    for row in rows:
        detail = json.loads((Path(row["_run_dir"]) / "summary.json").read_text(encoding="utf-8"))
        assert detail["dry_run"] == "true" and (Path(row["_run_dir"]) / "hidden_tests.txt").exists()
        assert row["_sandbox"] == ""
    with pytest.raises(SystemExit, match="no task 'nope'"):
        run_eval.main(["run", "--repo", "tinyshop", "--task", "nope", "--condition", "none", "--dry-run",
                       "--source-dir", source, "--results", str(results)])


def test_results_csv_migrates_from_the_older_header(tmp_path):
    """A results file from before the appended columns gets the new header and padded rows, values untouched."""
    old_header = run_eval.COLUMNS[:17]
    old_rows = [["2026-11-30T00:09:12Z", "tinyshop", "c" * 40, "bugfix-last-unit", "none", "m", "1", "5", "5",
                 "111484", "964", "4", "0", "0.0", "0", "14.8", "false"]]
    path = tmp_path / "results.csv"
    with open(path, "w", encoding="utf-8", newline="") as f:
        csv.writer(f).writerow(old_header)
        csv.writer(f).writerows(old_rows)
    assert run_eval.migrate_results(path) is True
    assert run_eval.migrate_results(path) is False                                # idempotent
    with open(path, encoding="utf-8", newline="") as f:
        rows = list(csv.reader(f))
    # padding: empty for the metric columns, but an older row's agent is known to have been Claude Code
    assert rows[0] == run_eval.COLUMNS and rows[1] == old_rows[0] + ["", "", "", "claude-code", "", ""]
    run_eval.append_row(path, {**dict(zip(run_eval.COLUMNS, old_rows[0])), "run": "2",
                               "visible_tests_passed": 12, "visible_tests_total": 12, "peak_context_tokens": 54321,
                               "agent": "claude-code", "agent_version": "2.1.332 (Claude Code)", "new_duplicate_groups": 0})
    with open(path, encoding="utf-8", newline="") as f:
        rows = list(csv.DictReader(f))
    assert [r["run"] for r in rows] == ["1", "2"] and rows[1]["peak_context_tokens"] == "54321"
    assert rows[0]["visible_tests_total"] == "" and rows[0]["input_tokens"] == "111484"
    assert (rows[0]["agent"], rows[0]["agent_version"], rows[1]["agent_version"]) == ("claude-code", "", "2.1.332 (Claude Code)")
    with open(path, "w", encoding="utf-8", newline="") as f:
        csv.writer(f).writerow(["timestamp", "something_else"])
    with pytest.raises(run_eval.EvalError, match="cannot extend"):
        run_eval.migrate_results(path)
    assert run_eval.main(["migrate", "--results", str(tmp_path / "missing.csv")]) == 0


def test_heavy_repo_support(source, tmp_path):
    """The pieces the extreme tier relies on, exercised offline on the small fixture: a shared clone that keeps
    history and never writes to the cache, held-out file removal, per-repository conditions, and the parsing of
    Django's test runner output."""
    cache = Path(source)
    before = {p: p.stat().st_mtime for p in (cache / ".git").rglob("*") if p.is_file()}
    head = run_eval._git(["rev-parse", "HEAD"], cache)
    dest = tmp_path / "sandbox"
    run_eval.clone_shared(cache, head, dest)
    assert (dest / "tinyshop" / "cart.py").exists() and run_eval._git(["rev-parse", "HEAD"], dest) == head
    assert int(run_eval._git(["rev-list", "--count", "HEAD"], dest)) > 1          # the history came along
    assert (dest / ".git" / "objects" / "info" / "alternates").exists()            # ...without copying objects
    assert {p: p.stat().st_mtime for p in (cache / ".git").rglob("*") if p.is_file()} == before
    run_eval.remove_files(dest, ["tests/test_cart.py"])
    assert not (dest / "tests" / "test_cart.py").exists()
    with pytest.raises(run_eval.EvalError, match="not a file"):
        run_eval.remove_files(dest, ["tests/test_cart.py"])
    with pytest.raises(run_eval.EvalError, match="not run for this repository"):
        run_eval.build_condition(dest, "map-only", "# x\n", allowed=("none", "full"))
    seconds, size = run_eval.build_condition(dest, "full", "# x\n", allowed=("none", "full"))
    assert size > 0 and int(run_eval._git(["rev-list", "--count", "HEAD"], dest)) > 2   # baseline on top of history
    assert run_eval._git(["rev-parse", "HEAD"], cache) == head                          # the cache is untouched

    ran_ok = "Found 12 test(s).\n...\nRan 12 tests in 0.1s\n\nOK (skipped=1)\n"
    assert run_eval.parse_django_result(ran_ok, 12) == (12, 12)
    failed = "Ran 12 tests in 0.1s\n\nFAILED (failures=2, errors=1, skipped=1)\n"
    assert run_eval.parse_django_result(failed, 12) == (9, 12)
    assert run_eval.parse_django_result("ImportError: cannot import name 'x'", 12) == (0, 12)

    # a task scored by two held-out Django modules lists them under scoring.tests; a single one keeps the old shape
    two = run_eval.load_task("django", "bugfix-truncatechars-chain")
    entries = run_eval.django_test_entries(two)
    assert [e["label"] for e in entries] == ["utils_tests.test_text", "template_tests.filter_tests.test_truncatechars"]
    assert all(e["file"].is_file() and e["dest"].startswith("tests/") for e in entries)
    assert two["setup"]["remove"] == [e["dest"] for e in entries]
    one = run_eval.load_task("django", "bugfix-filename-hyphens")
    assert [e["label"] for e in run_eval.django_test_entries(one)] == ["utils_tests.test_text"]

    # the duplicate-group scan: a function copied under a new name into another module is one new group
    before = run_eval.duplicate_groups(dest)
    body = ('def {name}(rows, width):\n    """Pad every cell of every row to `width` and join them with bars."""\n'
            "    out = []\n    for row in rows:\n        cells = []\n        for cell in row:\n"
            "            cells.append(str(cell).ljust(width))\n        out.append(' | '.join(cells))\n"
            "    return '\\n'.join(out)\n")
    (dest / "tinyshop" / "sheet_a.py").write_text(body.format(name="bars"), encoding="utf-8")
    (dest / "tinyshop" / "sheet_b.py").write_text(body.format(name="pipes"), encoding="utf-8")
    after = run_eval.duplicate_groups(dest)
    assert after - before == {("tinyshop.sheet_a:bars", "tinyshop.sheet_b:pipes")}


def test_agent_adapters_and_model_pinning(source, tmp_path, monkeypatch):
    """The adapter registry fails by name for anything not implemented, tiers resolve to exact ids, and a real
    run refuses to start without a model while a dry run does not need one."""
    import agents
    registry = agents.load_registry()
    assert registry["claude-code"]["status"] == "implemented"
    agent = agents.get_agent("claude-code")
    assert agent.name == "claude-code" and isinstance(agent, agents.ClaudeCodeAgent)
    assert [n for n, e in registry.items() if e["status"] != "implemented"]          # slots exist for other agents
    with pytest.raises(agents.AgentError, match="not configured"):
        agents.get_agent("local-model")
    with pytest.raises(agents.AgentError, match="unknown agent"):
        agents.get_agent("gpt-shell")
    with pytest.raises(agents.AgentError, match="model must be named"):
        agent.run(tmp_path, "do nothing", model="")

    models = run_eval.load_models()
    tiers = models["tiers"]
    assert set(tiers) == {"frontier", "mid", "small", "local", "openai", "gemini"}
    claude_ids = [tiers[t]["model"] for t in ("frontier", "mid", "small")]
    assert len(set(claude_ids)) == 3 and all(i.startswith("claude-") and "-" in i[7:] for i in claude_ids)
    assert all(tiers[t]["agent"] == "claude-code" for t in ("frontier", "mid", "small"))
    assert tiers["local"]["agent"] == "opencode" and tiers["local"]["model"].startswith("ollama/")
    assert tiers["local"]["requested_but_not_usable"]["qwen2.5-coder:32b"]        # the deviation is on record
    candidates = tiers["local"]["candidates"]                                      # every other local model tried, with its outcome
    assert {k for k in candidates if k.startswith("ollama/")} == {"ollama/llama3.1:8b", "ollama/deepseek-r1:14b",
                                                                   "ollama/gpt-oss:20b", "ollama/deepseek-coder-v2:16b"}
    for mid, c in candidates.items():
        if mid.startswith("ollama/"):
            assert c["status"] in ("verified", "failed") and c["weights"]
            assert ("reason" in c) == (c["status"] == "failed") and ("tool_probe" in c) == (c["status"] == "verified")
    for name, prefix in (("openai", "openai/gpt-"), ("gemini", "google/gemini-")):       # verified, exact ids, no pending status
        assert tiers[name]["model"].startswith(prefix) and "status" not in tiers[name]
        assert tiers[name]["verified_on"] and "export" in tiers[name]["verified_with"]
        assert run_eval.resolve_model(tier=name) == (tiers[name]["model"], "opencode")
    assert "503" in tiers["gemini"]["tier_meaning"]                                   # the 3.8 situation is on record
    # a pending tier is refused by name, never guessed
    pending = {"tiers": {"x": {"agent": "opencode", "model": None, "status": "needs_api_key"}}}
    monkeypatch.setattr(run_eval, "load_models", lambda: pending)
    with pytest.raises(run_eval.EvalError, match="no verified model yet"):
        run_eval.resolve_model(tier="x")
    monkeypatch.undo()
    assert run_eval.resolve_model(tier="small") == (tiers["small"]["model"], "claude-code")
    assert run_eval.resolve_model(tier="local") == (tiers["local"]["model"], "opencode")
    assert run_eval.resolve_model(model="claude-x-1") == ("claude-x-1", "claude-code")
    assert run_eval.resolve_model(model="ollama/x", agent_name="opencode") == ("ollama/x", "opencode")
    assert run_eval.resolve_model() == ("", "claude-code")
    with pytest.raises(run_eval.EvalError, match="runs through agent"):
        run_eval.resolve_model(tier="local", agent_name="claude-code")
    with pytest.raises(run_eval.EvalError, match="unknown tier"):
        run_eval.resolve_model(tier="huge")
    with pytest.raises(run_eval.EvalError, match="not both"):
        run_eval.resolve_model(model="a", tier="small")
    # the frontier tier is the model the first rows recorded
    rows = list(csv.DictReader(open(ROOT / "eval" / "results" / "results.csv", encoding="utf-8", newline="")))
    assert {r["model"] for r in rows[:4]} == {models["tiers"]["frontier"]["model"]}
    assert {r["agent"] for r in rows} <= {"claude-code", "opencode"} and all(r["agent_version"] == "" for r in rows[:4])
    assert all(r["agent_version"] for r in rows[4:])                              # every later row records its agent version

    # a real run with the agent present but no model stops before any sandbox is built
    monkeypatch.setattr(agents.ClaudeCodeAgent, "available", lambda self: True)
    with pytest.raises(run_eval.EvalError, match="model named exactly"):
        run_eval.run_once("tinyshop", "bugfix-last-unit", "none", source_dir=source, results=tmp_path / "r.csv")
    with pytest.raises(SystemExit, match="not configured|superseded"):
        run_eval.main(["run", "--repo", "tinyshop", "--task", "bugfix-last-unit", "--condition", "none",
                       "--agent", "local-model", "--model", "x", "--source-dir", source, "--results", str(tmp_path / "r.csv")])
    assert not (tmp_path / "r.csv").exists()


def test_opencode_adapter_config_and_parsing(tmp_path):
    """The opencode adapter without OpenCode or a model: its per-run config carries one provider, one model and
    the same tool rules as the Claude adapter; its parser turns the JSON event stream into the runner's metrics."""
    import agents
    agent = agents.get_agent("opencode")
    assert isinstance(agent, agents.OpenCodeAgent)
    cfg = agent.config_for("ollama", "qwen2.5-coder:14b-tools", ["python tests/runtests.py*"])
    assert cfg["model"] == "ollama/qwen2.5-coder:14b-tools" and list(cfg["provider"]) == ["ollama"]
    assert cfg["provider"]["ollama"]["options"]["baseURL"].startswith("http://127.0.0.1:11434")
    assert cfg["permission"]["bash"]["*"] == "deny" and cfg["permission"]["bash"]["python -m unittest*"] == "allow"
    assert cfg["permission"]["bash"]["python tests/runtests.py*"] == "allow" and cfg["permission"]["webfetch"] == "deny"
    with pytest.raises(agents.AgentError, match="provider/model"):
        agent.run(tmp_path, "x", model="qwen-without-provider")
    with pytest.raises(agents.AgentError, match="unknown provider"):
        agent.config_for("mystery", "m")

    dest = tmp_path / "repo"
    (dest / "pkg").mkdir(parents=True)
    for name in ("a.py", "b.py"):
        (dest / "pkg" / name).write_text("x = 1\n", encoding="utf-8")
    step = lambda inp, out, read=0, write=0, cost=0: {"type": "step_finish", "part": {
        "tokens": {"input": inp, "output": out, "reasoning": 0, "cache": {"read": read, "write": write}}, "cost": cost}}
    tool = lambda name, **inp: {"type": "tool_use", "part": {"type": "tool", "tool": name, "state": {"status": "completed", "input": inp, "output": "ok"}}}
    events = [
        {"type": "step_start", "sessionID": "ses_1", "part": {}},
        tool("read", filePath=str(dest / "pkg" / "a.py")),
        tool("bash", command="cat pkg/b.py"),
        tool("grep", pattern="x"),
        step(10000, 50, read=500),
        tool("edit", filePath=str(dest / "pkg" / "a.py"), oldString="1", newString="2"),
        tool("read", filePath=str(dest / "pkg" / "missing.py")),
        {"type": "tool_use", "part": {"type": "tool", "tool": "bash", "state": {"status": "error", "input": {"command": "rm -rf x"}, "error": "permission denied"}}},
        step(12000, 80, read=600, write=10),
        {"type": "text", "part": {"text": "Done."}},
        step(9000, 5),
        {"type": "harness", "agent": "opencode", "model_requested": "ollama/m", "timed_out": False, "session_id": "ses_1",
         "export": {"messages": [{"info": {"role": "user"}, "parts": []},
                                 {"info": {"role": "assistant", "providerID": "ollama", "modelID": "m"}, "parts": []}]}},
    ]
    m = agent.parse(events, dest)
    assert m["input_tokens"] == 10500 + 12610 + 9000 and m["output_tokens"] == 135 and m["peak_context_tokens"] == 12610
    assert m["files_opened_before_first_edit"] == 2 and m["files_opened"] == ["pkg/a.py", "pkg/b.py", "pkg/missing.py"]
    assert m["files_edited"] == ["pkg/a.py"] and m["searches_before_first_edit"] == 1
    assert m["read_targets"] == ["pkg/a.py", "pkg/missing.py"] and m["permission_denials"] == 1
    assert (m["turns"], m["tool_calls"], m["finished"], m["model"], m["cost_usd"], m["answer"]) == (3, 6, True, "ollama/m", 0.0, "Done.")
    empty = agent.parse([{"type": "harness", "timed_out": True}], dest)
    assert empty["finished"] is False and empty["input_tokens"] == 0 and empty["cost_usd"] is None
    # OpenAI models edit through apply_patch; its targets come from the patch envelope, and a zero cost from a
    # provider OpenCode does not price is "not reported", not free
    patch = "*** Begin Patch\n*** Update File: pkg/a.py\n@@\n-x = 1\n+x = 2\n*** Add File: pkg/c.py\n+y = 1\n*** End Patch\n"
    events = [tool("read", filePath="pkg/b.py"), tool("apply_patch", patchText=patch), tool("read", filePath="pkg/a.py"),
              step(100, 10), {"type": "harness", "model_requested": "openai/gpt-x", "timed_out": False,
                              "export": {"messages": [{"info": {"role": "assistant", "providerID": "openai", "modelID": "gpt-x"}}]}}]
    m = agent.parse(events, dest)
    assert m["files_edited"] == ["pkg/a.py", "pkg/c.py"] and m["files_opened_before_first_edit"] == 1
    assert m["model"] == "openai/gpt-x" and m["cost_usd"] is None


def test_transcript_measurements(tmp_path):
    dest = tmp_path / "repo"
    (dest / "pkg").mkdir(parents=True)
    for name in ("a.py", "b.py", "c.py"):
        (dest / "pkg" / name).write_text("x = 1\n", encoding="utf-8")
    use = lambda tool, **inp: {"type": "assistant", "message": {"content": [{"type": "tool_use", "name": tool, "input": inp}]}}
    usage = lambda fresh, write, read: {"type": "assistant", "message": {"content": [{"type": "text", "text": "..."}],
                                        "usage": {"input_tokens": fresh, "cache_creation_input_tokens": write,
                                                  "cache_read_input_tokens": read, "output_tokens": 5}}}
    events = [
        {"type": "system"},
        usage(2, 10796, 15588),
        usage(3, 635, 35613),                                                       # the largest turn: 36,251
        usage(2, 0, 30000),
        use("Grep", pattern="reserve"),
        use("Read", file_path=str(dest / "pkg" / "a.py")),
        use("Bash", command="git ls-files; cat pkg/b.py pkg/missing.py | head -20"),
        use("Read", file_path=str(dest / "pkg" / "a.py")),                        # the same file again counts once
        use("Edit", file_path=str(dest / "pkg" / "a.py"), old_string="x", new_string="y"),
        use("Read", file_path=str(dest / "pkg" / "c.py")),                        # after the first edit: not counted
        {"type": "assistant", "message": {"content": [{"type": "text", "text": "Done."}]}},
        {"type": "result", "result": "Fixed `pkg/a.py`.", "is_error": False, "num_turns": 6, "total_cost_usd": 0.25,
         "usage": {"input_tokens": 10, "cache_creation_input_tokens": 2000, "cache_read_input_tokens": 30000, "output_tokens": 400},
         "modelUsage": {"model-x": {}}, "permission_denials": [{"tool_name": "Bash"}]},
    ]
    m = run_eval.parse_transcript(events, dest)
    assert m["input_tokens"] == 32010 and m["output_tokens"] == 400 and m["model"] == "model-x"
    assert m["peak_context_tokens"] == 36251                                       # input + cache writes + cache reads, one turn
    assert m["files_opened_before_first_edit"] == 2                              # a.py by Read, b.py by cat
    assert m["files_opened"] == ["pkg/a.py", "pkg/b.py", "pkg/c.py"] and m["files_edited"] == ["pkg/a.py"]
    assert (m["searches_before_first_edit"], m["permission_denials"], m["cost_usd"], m["finished"]) == (1, 1, 0.25, True)
    assert m["answer"] == "Fixed `pkg/a.py`."

    reading_only = run_eval.parse_transcript(events[:7], dest)                    # no edit at all: every file counts
    assert reading_only["files_opened_before_first_edit"] == 2 and reading_only["finished"] is False
    assert run_eval.parse_transcript([], dest)["input_tokens"] == 0 == run_eval.parse_transcript([], dest)["peak_context_tokens"]

    assert run_eval.shell_reads("sed -i s/a/b/ pkg/a.py; grep x pkg/a.py; sed -n 1,3p pkg/c.py", dest) == ["pkg/c.py"]


def test_hallucinated_references_and_key_facts(tmp_path):
    dest = tmp_path / "repo"
    (dest / "shop").mkdir(parents=True)
    (dest / "shop" / "pricing.py").write_text("def tax_on(x):\n    return x\n\n\nclass Cart:\n    def total(self):\n        return 0\n",
                                              encoding="utf-8")
    (dest / "README.md").write_text("# shop\n", encoding="utf-8")
    answer = ("I changed `tax_on(` in shop/pricing.py and pricing.py, and `shop.pricing.tax_on(` too. "
              "See README.md. `round(` and `self.assertEqual(` and `os.path.join(` are fine. "
              "I also updated shop/billing.py, helpers.py, `apply_tax(` and `shop.pricing.vat(` and `Cart.refund(`.")
    found = run_eval.hallucinated_refs(dest, answer, ["shop/pricing.py", "shop/ghost.py"])
    assert found == ["file: helpers.py", "file: shop/billing.py", "file: shop/ghost.py",
                     "function: Cart.refund", "function: apply_tax", "function: shop.pricing.vat"]
    assert run_eval.hallucinated_refs(dest, "", []) == []

    facts = [{"name": "rate", "any_of": [r"\b0\.08\b", r"\b8\s*%"]}, {"name": "file", "any_of": [r"pricing\.py"]},
             {"name": "not orders", "must_not": [r"orders\.py"]}]
    assert run_eval.score_key_facts("It is 8% in shop/pricing.py", facts) == (3, 3, [])
    assert run_eval.score_key_facts("0.08, see pricing.py and orders.py", facts) == (2, 3, ["not orders"])
    assert run_eval.score_key_facts("", facts) == (1, 3, ["rate", "file"])
