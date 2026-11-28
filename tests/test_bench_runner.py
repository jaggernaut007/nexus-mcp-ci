"""Tests for benchmarks.runner orchestration (no live claude subprocess).

Batch bookkeeping (incremental writes, per-run error capture) is exercised by
monkeypatching run_once. run_once itself is exercised directly by
monkeypatching subprocess.Popen with a fake that never spawns a real process.
"""

import json
import subprocess
from pathlib import Path

import pytest

from benchmarks import runner

FIXTURES = Path(__file__).parent / "fixtures" / "bench"


def _suite():
    return {
        "repo": {"name": "django", "pin": "abc123"},
        "defaults": {"max_budget_usd": 1.0, "timeout_s": 600},
        "tasks": [
            {"id": "t1", "category": "conceptual", "prompt": "q1", "ground_truth": {}},
            {"id": "t2", "category": "impact", "prompt": "q2", "ground_truth": {}},
        ],
    }


@pytest.fixture(autouse=True)
def _no_real_login_check(request, monkeypatch):
    """main() checks the login with `claude auth status`; tests must not start the CLI."""
    if "login" not in request.node.name:
        monkeypatch.setattr(runner, "require_login", lambda *a, **k: None)


class _FakePopen:
    """Stand-in for subprocess.Popen that never spawns a real process.

    `raise_timeout_on_first_call` simulates a run that hangs past its
    timeout: the first communicate() raises TimeoutExpired (as real Popen
    does when the child is still running), matching run_once's expectation
    that it must kill the process group and call communicate() again to
    drain whatever partial output exists.
    """

    def __init__(self, stdout_text="", raise_timeout_on_first_call=False):
        self.pid = 999999
        self._stdout = stdout_text
        self._raise_timeout_on_first_call = raise_timeout_on_first_call
        self._called = False

    def communicate(self, timeout=None):
        if self._raise_timeout_on_first_call and not self._called:
            self._called = True
            raise subprocess.TimeoutExpired(cmd=["claude"], timeout=timeout)
        return (self._stdout, "")


def _task(**overrides):
    base = {
        "id": "t1",
        "prompt": "Where is the signal dispatch logic?",
        "ground_truth": {
            "relevant_files": ["django/dispatch/dispatcher.py"],
            "must_mention_files": ["django/dispatch/dispatcher.py"],
            "facts": [{"any_of": ["_live_receivers"]}],
        },
        "max_budget_usd": 1.0,
        "timeout_s": 5,
    }
    base.update(overrides)
    return base


def _repo():
    return {"name": "django", "pin": "sha1"}


class TestRunOnce:
    def test_run_once_baseline_selects_read_files(self, tmp_path, monkeypatch):
        stdout_text = (FIXTURES / "baseline_run.jsonl").read_text()
        monkeypatch.setattr(
            runner.subprocess, "Popen", lambda *a, **kw: _FakePopen(stdout_text)
        )
        record = runner.run_once(
            _task(), "baseline", _repo(), tmp_path, "claude-sonnet-5", tmp_path
        )

        assert record["task_id"] == "t1"
        assert record["condition"] == "baseline"
        assert record["timed_out"] is False
        assert sorted(record["files_touched"]) == sorted(
            ["django/dispatch/dispatcher.py", "django/dispatch/__init__.py"]
        )
        assert record["mechanical_correct"] is True

    def test_run_once_nexus_selects_surfaced_files(self, tmp_path, monkeypatch):
        stdout_text = (FIXTURES / "nexus_run.jsonl").read_text()
        monkeypatch.setattr(
            runner.subprocess, "Popen", lambda *a, **kw: _FakePopen(stdout_text)
        )
        record = runner.run_once(_task(), "nexus", _repo(), tmp_path, "claude-sonnet-5", tmp_path)

        # nexus_run.jsonl never opens dispatcher.py via Read — it's only
        # surfaced through a search result. Baseline's Read-only selection
        # would miss it entirely; the nexus condition must not.
        assert "django/dispatch/dispatcher.py" in record["files_touched"]

    def test_run_once_timeout_kills_process_group_and_scores_partial_output(
        self, tmp_path, monkeypatch
    ):
        partial_stdout = (
            '{"type": "assistant", "message": {"content": '
            '[{"type": "tool_use", "id": "c1", "name": "Grep", "input": {"pattern": "as_sql"}}], '
            '"usage": {"input_tokens": 100, "output_tokens": 10}}}\n'
        )
        fake_proc = _FakePopen(partial_stdout, raise_timeout_on_first_call=True)
        monkeypatch.setattr(runner.subprocess, "Popen", lambda *a, **kw: fake_proc)

        killed = {}

        def fake_getpgid(pid):
            return pid

        def fake_killpg(pgid, sig):
            killed["pgid"] = pgid
            killed["sig"] = sig

        monkeypatch.setattr(runner.os, "getpgid", fake_getpgid)
        monkeypatch.setattr(runner.os, "killpg", fake_killpg)

        record = runner.run_once(
            _task(timeout_s=1), "baseline", _repo(), tmp_path, "claude-sonnet-5", tmp_path
        )

        assert record["timed_out"] is True
        assert killed["pgid"] == fake_proc.pid
        # Partial output (the Grep call) was still parsed and scored, not discarded.
        assert record["search_call_count"] == 1
        assert record["total_tokens"] is None  # no result event in a killed run

    def test_run_once_timeout_process_already_gone_does_not_raise(self, tmp_path, monkeypatch):
        fake_proc = _FakePopen("", raise_timeout_on_first_call=True)
        monkeypatch.setattr(runner.subprocess, "Popen", lambda *a, **kw: fake_proc)
        monkeypatch.setattr(runner.os, "getpgid", lambda pid: pid)

        def raise_lookup_error(pgid, sig):
            raise ProcessLookupError()

        monkeypatch.setattr(runner.os, "killpg", raise_lookup_error)

        record = runner.run_once(
            _task(timeout_s=1), "baseline", _repo(), tmp_path, "claude-sonnet-5", tmp_path
        )
        assert record["timed_out"] is True


def test_write_record_appends_jsonl(tmp_path):
    out = tmp_path / "runs.jsonl"
    runner.write_record({"task_id": "t1"}, out)
    runner.write_record({"task_id": "t2"}, out)
    lines = out.read_text().strip().splitlines()
    assert len(lines) == 2
    assert json.loads(lines[0])["task_id"] == "t1"


def test_write_record_creates_parent_dir(tmp_path):
    out = tmp_path / "nested" / "runs.jsonl"
    runner.write_record({"x": 1}, out)
    assert out.exists()


def test_run_suite_writes_each_record_incrementally(tmp_path, monkeypatch):
    monkeypatch.setattr(runner, "repo_dir_for", lambda suite: tmp_path)

    def fake_run_once(task, condition, repo, repo_dir, model, config_dir, **kwargs):
        return {"task_id": task["id"], "condition": condition, "ok": True}

    monkeypatch.setattr(runner, "run_once", fake_run_once)
    out = tmp_path / "runs.jsonl"
    records = runner.run_suite(
        _suite(), ["baseline"], 1, "claude-sonnet-5", tmp_path, out
    )
    assert len(records) == 2
    # Written incrementally, so the file has every record even though we only
    # inspect it after the call.
    assert len(out.read_text().strip().splitlines()) == 2


def test_run_suite_captures_run_error_and_continues(tmp_path, monkeypatch):
    monkeypatch.setattr(runner, "repo_dir_for", lambda suite: tmp_path)

    def flaky_run_once(task, condition, repo, repo_dir, model, config_dir, **kwargs):
        if task["id"] == "t1":
            raise RuntimeError("claude blew up")
        return {"task_id": task["id"], "condition": condition, "ok": True}

    monkeypatch.setattr(runner, "run_once", flaky_run_once)
    out = tmp_path / "runs.jsonl"
    records = runner.run_suite(
        _suite(), ["baseline"], 1, "claude-sonnet-5", tmp_path, out
    )

    # The failing run must not lose the successful one.
    assert len(records) == 2
    by_id = {r["task_id"]: r for r in records}
    assert by_id["t1"]["is_error"] is True
    assert "claude blew up" in by_id["t1"]["run_error"]
    assert by_id["t2"]["ok"] is True
    # Both were persisted, including the error record.
    assert len(out.read_text().strip().splitlines()) == 2


def test_run_suite_missing_repo_raises_systemexit(tmp_path, monkeypatch):
    missing = tmp_path / "nope"
    monkeypatch.setattr(runner, "repo_dir_for", lambda suite: missing)
    with pytest.raises(SystemExit):
        runner.run_suite(_suite(), ["baseline"], 1, "m", tmp_path, tmp_path / "o.jsonl")


def test_load_task_suite_parses_yaml(tmp_path):
    suite_path = tmp_path / "suite.yaml"
    suite_path.write_text(
        "repo:\n  name: django\n  pin: abc\ntasks:\n  - id: t1\n    prompt: q\n"
    )
    suite = runner.load_task_suite(suite_path)
    assert suite["repo"]["name"] == "django"
    assert suite["tasks"][0]["id"] == "t1"


def test_repo_dir_for_joins_repo_name():
    suite = {"repo": {"name": "home-assistant-core"}}
    assert runner.repo_dir_for(suite) == runner.REPOS_DIR / "home-assistant-core"


def test_run_suite_skips_runs_that_already_have_a_record(tmp_path, monkeypatch):
    monkeypatch.setattr(runner, "repo_dir_for", lambda suite: tmp_path)
    monkeypatch.setattr(runner, "claude_version", lambda: "test")
    out = tmp_path / "runs.jsonl"
    runner.write_record({"task_id": "t1", "condition": "baseline", "rep": 0, "model": "m"}, out)
    seen = []

    def fake_run_once(task, condition, repo, repo_dir, model, config_dir, **kwargs):
        seen.append(task["id"])
        return {"task_id": task["id"], "condition": condition}

    monkeypatch.setattr(runner, "run_once", fake_run_once)
    runner.run_suite(_suite(), ["baseline"], 1, "m", tmp_path, out)
    assert seen == ["t2"]


def test_run_suite_does_not_skip_runs_recorded_for_another_model(tmp_path, monkeypatch):
    monkeypatch.setattr(runner, "repo_dir_for", lambda suite: tmp_path)
    monkeypatch.setattr(runner, "claude_version", lambda: "test")
    out = tmp_path / "runs.jsonl"
    runner.write_record(
        {"task_id": "t1", "condition": "baseline", "rep": 0, "model": "sonnet"}, out
    )
    seen = []

    def fake_run_once(task, condition, repo, repo_dir, model, config_dir, **kwargs):
        seen.append(task["id"])
        return {"task_id": task["id"], "condition": condition, "model": model}

    monkeypatch.setattr(runner, "run_once", fake_run_once)
    runner.run_suite(_suite(), ["baseline"], 1, "opus", tmp_path, out)
    assert seen == ["t1", "t2"]


def test_a_plain_api_rate_limit_error_is_a_failed_run_not_a_usage_limit(tmp_path, monkeypatch):
    line = json.dumps({"type": "result", "subtype": "error", "is_error": True,
                       "result": "API error 429: rate limit exceeded, retry later"})
    monkeypatch.setattr(subprocess, "Popen", lambda *a, **k: _FakePopen(line + "\n"))
    record = runner.run_once(_task(), "baseline", _repo(), tmp_path, "sonnet", tmp_path)
    assert record["is_error"] is True


def test_run_suite_retries_a_run_whose_record_was_an_error(tmp_path, monkeypatch):
    monkeypatch.setattr(runner, "repo_dir_for", lambda suite: tmp_path)
    monkeypatch.setattr(runner, "claude_version", lambda: "test")
    out = tmp_path / "runs.jsonl"
    runner.write_record(
        {"task_id": "t1", "condition": "baseline", "rep": 0, "run_error": "boom"}, out
    )
    seen = []

    def fake_run_once(task, condition, repo, repo_dir, model, config_dir, **kwargs):
        seen.append(task["id"])
        return {"task_id": task["id"], "condition": condition}

    monkeypatch.setattr(runner, "run_once", fake_run_once)
    runner.run_suite(_suite(), ["baseline"], 1, "m", tmp_path, out)
    assert seen == ["t1", "t2"]


def test_run_suite_usage_limit_stops_the_batch_and_keeps_earlier_records(tmp_path, monkeypatch):
    monkeypatch.setattr(runner, "repo_dir_for", lambda suite: tmp_path)
    monkeypatch.setattr(runner, "claude_version", lambda: "test")

    def fake_run_once(task, condition, repo, repo_dir, model, config_dir, **kwargs):
        if task["id"] == "t2":
            raise runner.UsageLimitReached("limit")
        return {"task_id": task["id"], "condition": condition}

    monkeypatch.setattr(runner, "run_once", fake_run_once)
    out = tmp_path / "runs.jsonl"
    with pytest.raises(runner.UsageLimitReached):
        runner.run_suite(_suite(), ["baseline"], 1, "m", tmp_path, out)
    assert len(out.read_text().strip().splitlines()) == 1


def test_run_once_stamps_version_and_saves_raw_output(tmp_path, monkeypatch):
    stdout = (FIXTURES / "baseline_run.jsonl").read_text()
    monkeypatch.setattr(subprocess, "Popen", lambda *a, **k: _FakePopen(stdout))
    raw = tmp_path / "raw"
    record = runner.run_once(
        _task(), "baseline", _repo(), tmp_path, "sonnet", tmp_path,
        version="2.1.280", raw_dir=raw, rep=2,
    )
    assert record["claude_version"] == "2.1.280"
    assert (raw / "t1-baseline-2.jsonl").read_text() == stdout


def test_run_once_raises_usage_limit_when_the_cli_reports_it(tmp_path, monkeypatch):
    line = json.dumps({"type": "result", "subtype": "error", "is_error": True,
                       "result": "Claude usage limit reached"})
    monkeypatch.setattr(subprocess, "Popen", lambda *a, **k: _FakePopen(line + "\n"))
    with pytest.raises(runner.UsageLimitReached):
        runner.run_once(_task(), "baseline", _repo(), tmp_path, "sonnet", tmp_path)


def _init_line(status):
    return json.dumps({"type": "system", "subtype": "init", "tools": ["Glob", "Grep", "Read"],
                       "mcp_servers": [{"name": "nexus-mcp", "status": status}]})


def test_run_once_raises_when_the_nexus_server_failed_to_start(tmp_path, monkeypatch):
    stdout = _init_line("failed") + "\n" + (FIXTURES / "baseline_run.jsonl").read_text()
    monkeypatch.setattr(subprocess, "Popen", lambda *a, **k: _FakePopen(stdout))
    with pytest.raises(runner.McpServerFailed, match="nexus-mcp"):
        runner.run_once(_task(), "nexus", _repo(), tmp_path, "sonnet", tmp_path)


def test_run_once_accepts_a_connected_nexus_server(tmp_path, monkeypatch):
    stdout = _init_line("connected") + "\n" + (FIXTURES / "baseline_run.jsonl").read_text()
    monkeypatch.setattr(subprocess, "Popen", lambda *a, **k: _FakePopen(stdout))
    record = runner.run_once(_task(), "nexus", _repo(), tmp_path, "sonnet", tmp_path)
    assert record["condition"] == "nexus"


def test_run_suite_a_failed_nexus_server_stops_the_batch(tmp_path, monkeypatch):
    monkeypatch.setattr(runner, "repo_dir_for", lambda suite: tmp_path)
    monkeypatch.setattr(runner, "claude_version", lambda: "test")

    def fake_run_once(task, condition, repo, repo_dir, model, config_dir, **kwargs):
        raise runner.McpServerFailed("nexus-mcp")

    monkeypatch.setattr(runner, "run_once", fake_run_once)
    out = tmp_path / "runs.jsonl"
    with pytest.raises(runner.McpServerFailed):
        runner.run_suite(_suite(), ["baseline"], 1, "m", tmp_path, out)
    assert not out.exists()


def test_main_returns_4_when_the_nexus_server_failed(tmp_path, monkeypatch):
    suite_path = tmp_path / "suite.yaml"
    suite_path.write_text("repo:\n  name: django\n  pin: abc\ntasks:\n  - id: t1\n    prompt: a\n")

    def fake_run_suite(*args, **kwargs):
        raise runner.McpServerFailed("nexus-mcp")

    monkeypatch.setattr(runner, "run_suite", fake_run_suite)
    assert runner.main(["--tasks", str(suite_path)]) == 4


def test_main_returns_3_when_the_usage_limit_stops_the_run(tmp_path, monkeypatch):
    suite_path = tmp_path / "suite.yaml"
    suite_path.write_text("repo:\n  name: django\n  pin: abc\ntasks:\n  - id: t1\n    prompt: a\n")

    def fake_run_suite(*args, **kwargs):
        raise runner.UsageLimitReached("limit")

    monkeypatch.setattr(runner, "run_suite", fake_run_suite)
    assert runner.main(["--tasks", str(suite_path)]) == 3


class TestMain:
    def test_main_smoke_limits_tasks_and_reps(self, tmp_path, monkeypatch):
        suite_path = tmp_path / "suite.yaml"
        suite_path.write_text(
            "repo:\n  name: django\n  pin: abc\n"
            "tasks:\n  - id: t1\n    prompt: a\n  - id: t2\n    prompt: b\n"
            "  - id: t3\n    prompt: c\n"
        )
        captured = {}

        def fake_run_suite(suite, condition_names, reps, model, config_dir, out_path, task_ids,
                           **kw):
            captured["reps"] = reps
            captured["task_ids"] = task_ids
            captured["condition_names"] = condition_names
            return []

        monkeypatch.setattr(runner, "run_suite", fake_run_suite)
        rc = runner.main(["--tasks", str(suite_path), "--smoke"])

        assert rc == 0
        assert captured["reps"] == 1
        assert captured["task_ids"] == ["t1", "t2"]

    def test_main_parses_comma_separated_conditions(self, tmp_path, monkeypatch):
        suite_path = tmp_path / "suite.yaml"
        suite_path.write_text(
            "repo:\n  name: django\n  pin: abc\ntasks:\n  - id: t1\n    prompt: a\n"
        )
        captured = {}

        def fake_run_suite(suite, condition_names, reps, model, config_dir, out_path, task_ids,
                           **kw):
            captured["condition_names"] = condition_names
            return []

        monkeypatch.setattr(runner, "run_suite", fake_run_suite)
        runner.main(["--tasks", str(suite_path), "--conditions", "baseline, nexus"])

        assert captured["condition_names"] == ["baseline", "nexus"]

    def test_main_writes_to_explicit_out_path(self, tmp_path, monkeypatch):
        suite_path = tmp_path / "suite.yaml"
        suite_path.write_text(
            "repo:\n  name: django\n  pin: abc\ntasks:\n  - id: t1\n    prompt: a\n"
        )
        out_path = tmp_path / "custom.jsonl"

        def fake_run_suite(suite, condition_names, reps, model, config_dir, out, task_ids, **kw):
            assert out == out_path
            return [{"task_id": "t1"}]

        monkeypatch.setattr(runner, "run_suite", fake_run_suite)
        rc = runner.main(["--tasks", str(suite_path), "--out", str(out_path)])
        assert rc == 0


class TestRequireLogin:
    def _run(self, monkeypatch, stdout):
        calls = []

        def fake_run(argv, **kwargs):
            calls.append((argv, kwargs["env"]["CLAUDE_CONFIG_DIR"]))
            return subprocess.CompletedProcess(argv, 0, stdout=stdout, stderr="")

        monkeypatch.setattr(subprocess, "run", fake_run)
        return calls

    def test_login_check_passes_when_logged_in(self, monkeypatch, tmp_path):
        calls = self._run(monkeypatch, '{"loggedIn": true}')
        runner.require_login(tmp_path)
        assert calls == [(["claude", "auth", "status"], str(tmp_path))]

    def test_login_check_exits_with_instructions_when_logged_out(self, monkeypatch, tmp_path):
        self._run(monkeypatch, '{"loggedIn": false}')
        with pytest.raises(SystemExit) as exc:
            runner.require_login(tmp_path)
        assert "CLAUDE_CODE_OAUTH_TOKEN" in str(exc.value)

    def test_login_check_does_not_block_when_the_status_is_unreadable(self, monkeypatch, tmp_path):
        self._run(monkeypatch, "not json")
        runner.require_login(tmp_path)  # no exception: the first run will report it


def _fake_runs(monkeypatch, tmp_path):
    """run_once and warm_up that only record their calls, in order."""
    calls = []
    monkeypatch.setattr(runner, "repo_dir_for", lambda suite: tmp_path)
    monkeypatch.setattr(
        runner, "run_once",
        lambda task, condition, *a, **k: calls.append(("run", condition))
        or {"task_id": task["id"], "condition": condition},
    )
    monkeypatch.setattr(
        runner, "warm_up", lambda condition, *a, **k: calls.append(("warm", condition))
    )
    return calls


def test_run_suite_warms_each_condition_once_while_its_cache_is_warm(tmp_path, monkeypatch):
    calls = _fake_runs(monkeypatch, tmp_path)
    records = runner.run_suite(
        _suite(), ["baseline", "nexus"], 2, "sonnet", tmp_path, tmp_path / "o.jsonl", warm=True
    )
    assert calls[:2] == [("warm", "baseline"), ("run", "baseline")]
    assert calls.count(("warm", "baseline")) == 1
    assert calls.count(("warm", "nexus")) == 1
    assert calls.index(("warm", "nexus")) < calls.index(("run", "nexus"))
    assert all(r["warm_cache"] is True for r in records)


def test_run_suite_warms_a_condition_again_after_the_cache_lifetime(tmp_path, monkeypatch):
    calls = _fake_runs(monkeypatch, tmp_path)
    clock = iter(range(10**6, 2 * 10**6, runner.WARM_UP_TTL_S + 1))
    monkeypatch.setattr(runner.time, "time", lambda: next(clock))
    runner.run_suite(_suite(), ["baseline"], 1, "sonnet", tmp_path, tmp_path / "o.jsonl", warm=True)
    assert calls == [("warm", "baseline"), ("run", "baseline")] * 2


def test_run_suite_does_not_warm_by_default(tmp_path, monkeypatch):
    calls = _fake_runs(monkeypatch, tmp_path)
    records = runner.run_suite(_suite(), ["baseline"], 1, "sonnet", tmp_path, tmp_path / "o.jsonl")
    assert ("warm", "baseline") not in calls
    assert all(r["warm_cache"] is False for r in records)


def test_warm_up_sends_one_small_prompt_and_waits(tmp_path, monkeypatch):
    seen = {}

    class _Proc:
        pid = 1

        def wait(self, timeout=None):
            seen["timeout"] = timeout
            return 0

    def fake_popen(argv, **kwargs):
        seen["argv"] = argv
        seen["cwd"] = kwargs["cwd"]
        return _Proc()

    monkeypatch.setattr(runner.subprocess, "Popen", fake_popen)
    runner.warm_up("baseline", tmp_path, "sonnet", tmp_path)
    assert runner.WARM_UP_PROMPT in seen["argv"]
    assert seen["cwd"] == str(tmp_path)
    assert seen["timeout"] == runner.WARM_UP_TIMEOUT_S


def test_run_order_turns_the_condition_order_round_each_task_and_rep():
    tasks = [{"id": "t1"}, {"id": "t2"}]
    order = [(t["id"], c, r) for t, c, r in runner.run_order(tasks, ["baseline", "nexus"], 2)]
    assert order == [
        ("t1", "baseline", 0), ("t1", "nexus", 0),
        ("t2", "nexus", 0), ("t2", "baseline", 0),
        ("t1", "nexus", 1), ("t1", "baseline", 1),
        ("t2", "baseline", 1), ("t2", "nexus", 1),
    ]


def test_run_order_each_condition_goes_first_equally_often():
    tasks = [{"id": f"t{i}"} for i in range(6)]
    order = runner.run_order(tasks, ["baseline", "nexus"], 3)
    firsts = [order[i][1] for i in range(0, len(order), 2)]
    assert firsts.count("baseline") == firsts.count("nexus")


def test_done_keys_with_effort_ignores_runs_at_another_effort(tmp_path):
    out = tmp_path / "runs.jsonl"
    runner.write_record(
        {"task_id": "t1", "condition": "baseline", "rep": 0, "model": "m", "effort": "high"}, out
    )
    assert runner.done_keys(out, "m", "medium") == set()
    assert runner.done_keys(out, "m", "high") == {("t1", "baseline", 0)}


def test_run_once_records_effort_and_the_pinned_version(tmp_path, monkeypatch):
    stdout = (FIXTURES / "baseline_run.jsonl").read_text()
    seen = {}

    def fake_popen(argv, **kwargs):
        seen["argv"] = argv
        return _FakePopen(stdout)

    monkeypatch.setattr(subprocess, "Popen", fake_popen)
    monkeypatch.setattr(runner, "RESULTS_DIR", tmp_path / "results")
    pinned = runner.PinnedNexus(venv=tmp_path / ".venv-v2.2.2", version="2.2.2", ref="0430f01")
    record = runner.run_once(
        _task(), "nexus", _repo(), tmp_path, "sonnet", tmp_path, effort="medium", pinned=pinned
    )
    assert record["effort"] == "medium"
    assert (record["nexus_version"], record["nexus_ref"]) == ("2.2.2", "0430f01")
    config = json.loads(Path(seen["argv"][seen["argv"].index("--mcp-config") + 1]).read_text())
    assert config["mcpServers"]["nexus-mcp"]["command"] == str(pinned.bin)


def test_pinned_index_dir_is_outside_the_corpus(tmp_path):
    pinned = runner.PinnedNexus(venv=tmp_path / ".venv-x", version="1", ref="r")
    repo_dir = tmp_path / "repos" / "flask"
    assert repo_dir not in runner.pinned_index_dir(pinned, repo_dir).parents


def test_run_suite_rejects_a_pinned_install_with_embedding_models(tmp_path, monkeypatch):
    monkeypatch.setattr(runner, "repo_dir_for", lambda suite: tmp_path)
    pinned = runner.PinnedNexus(venv=tmp_path / ".venv-x", version="1", ref="r")
    with pytest.raises(SystemExit):
        runner.run_suite(
            _suite(), ["nexus@bge-small-en"], 1, "m", tmp_path, tmp_path / "o.jsonl",
            pinned=pinned,
        )


def test_load_pinned_without_an_install_exits(tmp_path):
    with pytest.raises(SystemExit):
        runner.load_pinned(tmp_path / ".venv-missing")


def test_main_passes_medium_effort_by_default(tmp_path, monkeypatch):
    suite_path = tmp_path / "suite.yaml"
    suite_path.write_text("repo:\n  name: django\n  pin: abc\ntasks:\n  - id: t1\n    prompt: a\n")
    captured = {}

    def fake_run_suite(*args, **kwargs):
        captured.update(kwargs)
        return []

    monkeypatch.setattr(runner, "run_suite", fake_run_suite)
    assert runner.main(["--tasks", str(suite_path)]) == 0
    assert captured["effort"] == "medium"
    assert captured["pinned"] is None


def test_main_task_ids_runs_only_those_tasks(tmp_path, monkeypatch):
    suite_path = tmp_path / "suite.yaml"
    suite_path.write_text(
        "repo:\n  name: django\n  pin: abc\n"
        "tasks:\n  - id: t1\n    prompt: a\n  - id: t2\n    prompt: b\n  - id: t3\n    prompt: c\n"
    )
    captured = {}

    def fake_run_suite(suite, *args, **kwargs):
        captured["ids"] = [t["id"] for t in suite["tasks"]]
        return []

    monkeypatch.setattr(runner, "run_suite", fake_run_suite)
    assert runner.main(["--tasks", str(suite_path), "--task-ids", "t3,t1"]) == 0
    assert captured["ids"] == ["t1", "t3"]


def test_main_task_ids_not_in_the_suite_is_an_error(tmp_path):
    suite_path = tmp_path / "suite.yaml"
    suite_path.write_text("repo:\n  name: django\n  pin: abc\ntasks:\n  - id: t1\n    prompt: a\n")
    with pytest.raises(SystemExit):
        runner.main(["--tasks", str(suite_path), "--task-ids", "nope"])


class TestConditionRepoDir:
    def test_condition_repo_dir_plain_condition_uses_shared_repo(self, tmp_path):
        from benchmarks.runner import condition_repo_dir

        assert condition_repo_dir("baseline", tmp_path, tmp_path) == tmp_path

    def test_condition_repo_dir_ext_without_marker_uses_shared_repo(self, tmp_path):
        from benchmarks.runner import condition_repo_dir

        (tmp_path / "tools" / "tool").mkdir(parents=True)
        assert condition_repo_dir("ext:tool", tmp_path, tmp_path / "tools") == tmp_path

    def test_condition_repo_dir_ext_with_marker_uses_own_copy(self, tmp_path):
        from benchmarks.runner import condition_repo_dir

        copy = tmp_path / "copy"
        copy.mkdir()
        tool = tmp_path / "tools" / "tool"
        tool.mkdir(parents=True)
        (tool / "corpus").write_text(f"{copy}\n")
        assert condition_repo_dir("ext:tool", tmp_path, tmp_path / "tools") == copy

    def test_condition_repo_dir_missing_copy_raises(self, tmp_path):
        import pytest

        from benchmarks.runner import condition_repo_dir

        tool = tmp_path / "tools" / "tool"
        tool.mkdir(parents=True)
        (tool / "corpus").write_text(str(tmp_path / "nope"))
        with pytest.raises(SystemExit):
            condition_repo_dir("ext:tool", tmp_path, tmp_path / "tools")
