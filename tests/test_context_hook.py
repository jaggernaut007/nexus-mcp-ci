"""The edit-context hook (ADR-032 step 2): a note before the first edit of a file.

A real git repository, a graph from the real parsers, and the real hook. Only the stdin of
the CLI is replaced.
"""

import io
import json

from nexus_mcp.evaluate import cli, context_hook
from tests.test_check import PY_BASE, _commit_and_index, _write, repo  # noqa: F401

FAMILY = {
    "base.py": (
        "class Ops:\n    def where_ok(self, e):\n        return True\n\n"
        "    def other(self):\n        return 1\n"
    ),
    "mysql.py": (
        "from base import Ops\n\n\nclass MysqlOps(Ops):\n"
        "    def where_ok(self, e):\n        return False\n"
    ),
    "oracle.py": (
        "from base import Ops\n\n\nclass OracleOps(Ops):\n"
        "    def where_ok(self, e):\n        return e\n"
    ),
}


def _payload(project, rel, old, tool="Edit", session="s1"):
    path = str(project / rel)
    args = {"file_path": path, "old_string": old, "new_string": old + " "}
    if tool == "MultiEdit":
        args = {"file_path": path, "edits": [{"old_string": old, "new_string": "x"}]}
    return {"tool_name": tool, "tool_input": args, "session_id": session, "cwd": str(project)}


def test_edited_lines_covers_each_old_string_and_skips_a_missing_one():
    text = "a\nb\nc\nd\n"
    assert context_hook.edited_lines(text, ["b\nc", "zzz", ""]) == [2, 3]


def test_context_note_lists_callers_in_other_files_only(repo):  # noqa: F811
    store = _commit_and_index(repo, {
        **PY_BASE,
        "lib.py": "def total(a, b):\n    return a + b\n\n\ndef twice(a):\n    return total(a, a)\n",
    })
    note = context_hook.context_note(repo, store, _payload(repo, "lib.py", "return a + b"))
    assert note.startswith(context_hook.MARKER)
    assert "app.py (run)" in note and "other.py (side)" in note
    assert "twice" not in note  # a caller in the same file is not news


def test_context_note_names_the_method_family(repo):  # noqa: F811
    # django-4bbc27c8: the Oracle override was the site that every agent missed.
    store = _commit_and_index(repo, FAMILY)
    note = context_hook.context_note(repo, store, _payload(repo, "base.py", "return True"))
    assert "`Ops.where_ok`" in note
    assert "related to `Ops`: mysql.py, oracle.py" in note


def test_context_note_from_an_override_names_the_base_and_the_siblings(repo):  # noqa: F811
    store = _commit_and_index(repo, FAMILY)
    note = context_hook.context_note(repo, store, _payload(repo, "mysql.py", "return False"))
    assert "base.py" in note and "oracle.py" in note


def test_context_note_lists_subclasses_of_an_edited_class(repo):  # noqa: F811
    store = _commit_and_index(repo, FAMILY)
    note = context_hook.context_note(repo, store, _payload(repo, "base.py", "class Ops:"))
    assert "subclassed in" in note and "MysqlOps" in note and "OracleOps" in note


def test_context_note_names_test_files_that_name_the_symbol(repo):  # noqa: F811
    store = _commit_and_index(repo, {
        **PY_BASE, "tests/test_lib.py": "from lib import total\n\n\ndef test_t():\n"
        "    assert total(1, 2) == 3\n",
    })
    note = context_hook.context_note(repo, store, _payload(repo, "lib.py", "return a + b"))
    assert "named in the tests tests/test_lib.py" in note


def test_test_files_naming_skips_a_name_that_every_test_uses(repo):  # noqa: F811
    tests = {
        f"tests/test_{i}.py": f"from lib import total\n\n\ndef test_{i}():\n    assert total\n"
        for i in range(context_hook.MAX_COMMON_TEST_FILES + 1)
    }
    _write(repo, {**PY_BASE, **tests})
    assert context_hook.test_files_naming(repo, "total") == []
    _write(repo, {"tests/test_once.py": "def test_x():\n    rare_helper_name()\n"})
    assert context_hook.test_files_naming(repo, "rare_helper_name") == ["tests/test_once.py"]


def test_context_note_comes_once_for_each_file_in_a_session(repo):  # noqa: F811
    store = _commit_and_index(repo, PY_BASE)
    payload = _payload(repo, "lib.py", "return a + b")
    note = context_hook.context_note(repo, store, payload)
    assert note is not None
    assert context_hook.context_note(repo, store, payload) is None
    state = context_hook.read_state(store)
    assert state["files"] == ["lib.py"]
    assert state["notes"] == [{"file": "lib.py", "chars": len(note)}]
    assert context_hook.context_note(repo, store, {**payload, "session_id": "s2"}) is not None
    assert len(context_hook.read_state(store, "s2")["notes"]) == 1


def test_context_note_multiedit_is_read_like_an_edit(repo):  # noqa: F811
    store = _commit_and_index(repo, PY_BASE)
    note = context_hook.context_note(
        repo, store, _payload(repo, "lib.py", "return a + b", tool="MultiEdit")
    )
    assert "app.py" in note


def test_context_note_is_silent_where_it_has_nothing_to_add(repo, monkeypatch):  # noqa: F811
    store = _commit_and_index(repo, PY_BASE)
    _write(repo, {"fresh.py": "def brand_new():\n    return 1\n"})
    silent = [
        {**_payload(repo, "lib.py", "return a + b"), "tool_name": "Write"},
        _payload(repo, "lib.py", "not in the file"),
        _payload(repo, "tests/test_app.py", "assert run()"),
        _payload(repo, "missing.py", "x"),
        _payload(repo, "fresh.py", "return 1"),  # no node in the index, nothing depends on it
        _payload(repo, "app.py", "return total(1, 2)", session="other"),  # no caller of run
    ]
    for payload in silent:
        assert context_hook.context_note(repo, store, payload) is None, payload
    assert context_hook.context_note(repo, repo / "no-index", _payload(repo, "lib.py", "a")) is None
    monkeypatch.setenv("NEXUS_HOOK", "off")
    assert context_hook.context_note(repo, store, _payload(repo, "lib.py", "return a + b",
                                                           session="new")) is None


def test_context_note_never_raises(repo):  # noqa: F811
    assert context_hook.context_note(repo, repo / ".nexus", {"tool_input": "not a dict"}) is None


def test_render_note_is_capped():
    ctx = context_hook.SymbolContext(
        label="f", callers={f"pkg/module_{i}.py": ["caller_" + "x" * 40] for i in range(40)},
    )
    many = [ctx] * context_hook.MAX_SYMBOLS
    note = context_hook.render_note("lib.py", many)
    assert len(note) <= context_hook.MAX_CHARS
    assert note.endswith("This note comes once for each file.")
    assert "and 32 more files" in note


def test_hook_output_is_context_with_no_decision():
    out = context_hook.hook_output("note")
    assert out == {"hookSpecificOutput": {"hookEventName": "PreToolUse",
                                          "additionalContext": "note"}}
    assert context_hook.hook_output(None) is None


def test_run_context_hook_prints_one_json_line_and_exits_zero(repo, monkeypatch, capsys):  # noqa: F811
    _commit_and_index(repo, PY_BASE)
    payload = _payload(repo, "lib.py", "return a + b")
    monkeypatch.setattr("sys.stdin", io.StringIO(json.dumps(payload)))
    monkeypatch.delenv("NEXUS_STORAGE_DIR", raising=False)
    assert cli.run_context(["--hook"]) == 0
    out = json.loads(capsys.readouterr().out)
    assert "app.py" in out["hookSpecificOutput"]["additionalContext"]


def test_run_context_for_a_file_range(repo, monkeypatch, capsys):  # noqa: F811
    _commit_and_index(repo, PY_BASE)
    monkeypatch.delenv("NEXUS_STORAGE_DIR", raising=False)
    assert cli.run_context(["lib.py:1-2", "--project", str(repo)]) == 0
    assert "app.py (run)" in capsys.readouterr().out


def test_run_context_without_an_index_exits_3(tmp_path, monkeypatch, capsys):
    monkeypatch.delenv("NEXUS_STORAGE_DIR", raising=False)
    assert cli.run_context(["a.py", "--project", str(tmp_path)]) == 3
    assert cli.run_context(["--project", str(tmp_path)]) == 2
