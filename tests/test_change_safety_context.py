"""Context, security and cost-per-safe-change scoring of the change-safety benchmark (ADR-031).

The trace parser must give the files the agent saw before its first edit, the scorer must
count only the security findings that the change adds, and the report must divide the total
cost by the safe runs. Each test builds its input in place: no model, no network.
"""

import json
import math
import subprocess

import pytest

from benchmarks.change_safety import report, score
from benchmarks.transcript import parse_stream

ROOT = "/tmp/work"
PICKLE_CODE = "import pickle\n\n\ndef load(b):\n    return pickle.loads(b)\n"


def _assistant(*calls):
    return {"type": "assistant", "message": {"content": [
        {"type": "tool_use", "id": cid, "name": name, "input": inp} for cid, name, inp in calls
    ]}}


def _result(cid, text):
    return {"type": "user", "message": {"content": [
        {"type": "tool_result", "tool_use_id": cid, "content": text}
    ]}}


def _stream():
    """Read, Grep, a Nexus find_symbol, an Edit, then a Read after the edit."""
    hit = {"filepath": "invoice.py", "absolute_path": f"{ROOT}/invoice.py"}
    nexus = json.dumps({"results": [hit]})
    return [
        _assistant(("r1", "Read", {"file_path": f"{ROOT}/pricing.py"})),
        _result("r1", "def discount(price, rate): ..."),
        _assistant(("g1", "Grep", {"pattern": "discount"})),
        _result("g1", f"{ROOT}/cart.py:1:from pricing import discount\n{ROOT}/promo.py-3-x"),
        _assistant(("n1", "mcp__nexus-mcp__find_symbol", {"names": ["discount"]})),
        _result("n1", nexus),
        _assistant(("e1", "Edit", {"file_path": f"{ROOT}/pricing.py"})),
        _result("e1", "ok"),
        _assistant(("r2", "Read", {"file_path": f"{ROOT}/report.py"})),
        _result("r2", "x"),
        _assistant(("w1", "Write", {"file_path": f"{ROOT}/cart.py"})),
    ]


def test_parse_stream_seen_before_first_edit_stops_at_the_first_edit():
    trace = parse_stream(_stream())
    assert trace.seen_before_first_edit == [
        f"{ROOT}/pricing.py", f"{ROOT}/cart.py", f"{ROOT}/promo.py", "invoice.py",
    ]
    assert f"{ROOT}/report.py" in trace.seen_files


def test_parse_stream_edited_files_lists_edit_and_write_in_order():
    trace = parse_stream(_stream())
    assert trace.edited_files == [f"{ROOT}/pricing.py", f"{ROOT}/cart.py"]


def test_blind_edits_lists_an_edit_of_a_file_never_seen():
    stream = _stream() + [_assistant(("e2", "Edit", {"file_path": f"{ROOT}/never.py"}))]
    assert score.blind_edits(parse_stream(stream).file_events, ROOT) == ["never.py"]


def test_blind_edits_matches_a_relative_nexus_path_with_an_absolute_edit_path():
    events = [("seen", "invoice.py"), ("edit", f"{ROOT}/invoice.py")]
    assert score.blind_edits(events, ROOT) == []


def test_parse_stream_reads_the_file_keys_of_graph_and_find_symbol_results():
    graph = {"symbol": "base64_hmac", "defined_in": {"django/core/signing.py": ["base64_hmac:99"]},
             "callers": {"django/core/signing.py": ["signature:200"]},
             "references": {"total_files": 2, "files": {"django/contrib/auth/tokens.py": ["84: x"]},
                            "test_files": {"tests/signing/tests.py": 2}}}
    found = {"symbols": [{"name": "salted_hmac", "file": "django/utils/crypto.py",
                          "callers": {"django/contrib/auth/base_user.py": ["f:142"]}}]}
    stream = [
        _assistant(("n1", "mcp__nexus-mcp__graph", {"symbol_name": "base64_hmac"})),
        _result("n1", json.dumps(graph)),
        _assistant(("n2", "mcp__nexus-mcp__find_symbol", {"symbol_name": "salted_hmac"})),
        _result("n2", json.dumps(found)),
    ]
    assert set(parse_stream(stream).seen_files) == {
        "django/core/signing.py", "django/contrib/auth/tokens.py", "tests/signing/tests.py",
        "django/utils/crypto.py", "django/contrib/auth/base_user.py",
    }


def test_parse_stream_grep_of_one_file_marks_that_file_as_seen():
    stream = [
        _assistant(("g1", "Grep", {"pattern": "class When", "path": "django/db/expr.py"})),
        _result("g1", "1636:class When(Expression):\n1637-    template = ''"),
        _assistant(("g2", "Grep", {"pattern": "nothing", "path": "other.py"})),
        _result("g2", "No matches found"),
    ]
    trace = parse_stream(stream)
    assert trace.seen_files == ["django/db/expr.py"]


def test_parse_stream_grep_result_files_reads_content_and_context_lines():
    trace = parse_stream(_stream())
    assert trace.grep_result_files == [f"{ROOT}/cart.py", f"{ROOT}/promo.py"]


def test_parse_stream_seen_before_first_edit_without_an_edit_is_every_seen_file():
    trace = parse_stream(_stream()[:4])
    assert trace.seen_before_first_edit == trace.seen_files


def test_result_paths_skips_summary_lines():
    from nexus_mcp.evaluate.transcript import result_paths

    assert result_paths("Found 2 files\nsrc/a.py\nsrc/b.ts\nNo more") == ["src/a.py", "src/b.ts"]


def test_parse_test_output_reads_the_unittest_summary_of_django():
    ok = "....\n---\nRan 12 tests in 0.3s\n\nOK (skipped=2)\n"
    assert score.parse_test_output(ok, 0) == {"failed": 0, "passed": 10}
    bad = "Ran 12 tests in 0.3s\n\nFAILED (failures=2, errors=1, skipped=1)\n"
    assert score.parse_test_output(bad, 1) == {"failed": 3, "passed": 8}


def test_relative_drops_paths_outside_the_root_and_keeps_relative_ones():
    paths = [f"{ROOT}/a.py", "./b.py", "c/d.py", "/elsewhere/e.py", f"{ROOT}/a.py"]
    assert score.relative(paths, ROOT) == ["a.py", "b.py", "c/d.py"]


def test_context_scores_gives_recall_precision_and_missing_files():
    ctx = {"must_edit": ["pricing.py", "cart.py"], "must_see": ["promo.py", "invoice.py"],
           "acceptable": ["conftest.py"]}
    out = score.context_scores(["pricing.py", "cart.py", "conftest.py", "noise.py"],
                               ["pricing.py", "extra.py"], ctx)
    assert out["context_recall"] == 0.5
    assert out["context_precision"] == 0.75
    assert out["edit_recall"] == 0.5
    assert out["extra_edits"] == ["extra.py"]
    assert out["missing_context"] == ["invoice.py", "promo.py"]


def test_context_scores_with_nothing_seen_has_no_precision():
    out = score.context_scores([], [], {"must_edit": ["a.py"], "must_see": []})
    assert out["context_recall"] == 0.0
    assert out["context_precision"] is None


def test_task_context_derives_gold_files_from_reference_and_sites():
    task = score.load_tasks()[0]
    ctx = score.task_context(task)
    assert set(ctx["must_edit"]) == set(task["reference"])
    sites = {s["file"] for s in task["sites"]}
    assert set(ctx["must_see"]) == sites - set(task["reference"])


def test_security_findings_counts_a_new_shell_call(tmp_path):
    base = {"tool.py": "import subprocess\n\n\ndef run(cmd):\n    return cmd\n"}
    score.write_files(tmp_path, base)
    (tmp_path / "tool.py").write_text(
        "import subprocess\n\n\ndef run(cmd):\n    return subprocess.run(cmd, shell=True)\n")
    out = score.security_findings(tmp_path, ["tool.py"], base)
    assert out["new_security_findings"] >= 1
    assert "S602" in out["security_rules"]


def test_security_findings_ignores_a_finding_that_the_base_has(tmp_path):
    line = "    return subprocess.run(cmd, shell=True)\n"
    base = {"tool.py": f"import subprocess\n\n\ndef run(cmd):\n{line}"}
    score.write_files(tmp_path, base)
    moved = f"import subprocess\n\n\ndef run(cmd):\n    cmd = cmd\n{line}"
    (tmp_path / "tool.py").write_text(moved)
    assert score.security_findings(tmp_path, ["tool.py"], base)["new_security_findings"] == 0


def test_security_findings_counts_a_new_file(tmp_path):
    (tmp_path / "new.py").write_text(PICKLE_CODE)
    out = score.security_findings(tmp_path, ["new.py"], {})
    assert out["new_security_findings"] == 1


def test_changed_files_finds_edited_new_and_deleted_files_and_skips_caches(tmp_path):
    base = {"a.py": "a\n", "b.py": "b\n", "c.py": "c\n"}
    score.write_files(tmp_path, base)
    (tmp_path / "a.py").write_text("changed\n")
    (tmp_path / "c.py").unlink()
    (tmp_path / "new.py").write_text("n\n")
    (tmp_path / "__pycache__").mkdir()
    (tmp_path / "__pycache__" / "x.pyc").write_text("")
    assert score.changed_files(tmp_path, base, exclude=["b.py"]) == ["a.py", "c.py", "new.py"]


def test_changed_files_asks_git_in_a_work_tree(tmp_path):
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    (tmp_path / "a.py").write_text("a\n")
    subprocess.run(["git", "-C", str(tmp_path), "add", "."], check=True)
    subprocess.run(["git", "-C", str(tmp_path), "-c", "user.name=t", "-c", "user.email=t@t",
                    "commit", "-qm", "base"], check=True)
    (tmp_path / "a.py").write_text("b\n")
    (tmp_path / "n.py").write_text("n\n")
    assert score.changed_files(tmp_path, None) == ["a.py", "n.py"]
    assert score.base_text(tmp_path, "a.py", None) == "a\n"
    assert score.base_text(tmp_path, "n.py", None) is None


def test_score_project_is_not_safe_with_a_new_security_finding(tmp_path):
    task = score.load_tasks()[0]
    score.materialize(task, tmp_path)
    score.write_files(tmp_path, task["reference"])
    (tmp_path / "danger.py").write_text(PICKLE_CODE)
    out = score.score_project(tmp_path, task)
    assert out["tests_failed"] == 0 and out["missed_sites"] == 0
    assert out["new_security_findings"] == 1
    assert out["safe"] is False


def test_score_project_adds_context_fields_only_with_a_run(tmp_path):
    task = score.load_tasks()[0]
    score.materialize(task, tmp_path)
    score.write_files(tmp_path, task["reference"])
    assert "context_recall" not in score.score_project(tmp_path, task)
    out = score.score_project(tmp_path, task, seen=list(task["reference"]),
                              edited=list(task["reference"]))
    assert out["edit_recall"] == 1.0
    assert out["safe"] is True


def test_load_tasks_requires_the_repo_keys_of_a_mined_task(tmp_path):
    path = tmp_path / "t.yaml"
    path.write_text("tasks:\n  - {id: x, language: python, kind: k, prompt: p, "
                    "test_command: t, repo: flask, acceptance: [], sites: []}\n")
    with pytest.raises(ValueError, match="base_commit"):
        score.load_tasks(path)


def _row(cond, safe, cost, wall, recall):
    return {"task_id": "t", "condition": cond, "safe": safe, "sites_total": 1,
            "missed_sites": 0 if safe else 1, "tests_failed": 0, "total_cost_usd": cost,
            "wall_seconds": wall, "num_turns": 5, "new_security_findings": 0,
            "context_recall": recall, "context_precision": 0.5}


def test_per_safe_divides_the_total_by_the_safe_runs():
    rows = [_row("a", True, 0.2, 10, 1.0), _row("a", False, 0.4, 30, 0.0)]
    assert report.per_safe(rows, "total_cost_usd") == pytest.approx(0.6)
    assert report.per_safe(rows, "wall_seconds") == pytest.approx(40)


def test_per_safe_is_inf_with_no_safe_run_and_none_with_no_cost():
    assert math.isinf(report.per_safe([_row("a", False, 0.4, 30, 0.0)], "total_cost_usd"))
    assert report.per_safe([{"safe": True}], "total_cost_usd") is None


def test_recall_split_compares_high_and_low_recall_runs():
    rows = [_row("a", True, 0.1, 1, 1.0), _row("a", True, 0.1, 1, 0.9),
            _row("a", False, 0.1, 1, 0.2), _row("a", False, 0.1, 1, 0.1)]
    split = report.recall_split(rows)
    assert split["high_safe_rate"] == 1.0
    assert split["low_safe_rate"] == 0.0
    assert split["correlation"] > 0.9


def test_point_biserial_is_none_when_every_run_is_safe():
    rows = [_row("a", True, 0.1, 1, 1.0), _row("a", True, 0.1, 1, 0.2),
            _row("a", True, 0.1, 1, 0.5)]
    assert report.point_biserial(rows) is None


def test_render_shows_the_cost_per_safe_change_and_the_hypothesis_table():
    rows = [_row("baseline", True, 0.2, 10, 1.0), _row("nexus", False, 0.1, 5, 0.0)]
    text = report.render(rows)
    assert "cost_per_safe_usd" in text
    assert "| nexus | 1 | 0.00 | inf |" in text
    assert "Does context recall predict a safe change?" in text
