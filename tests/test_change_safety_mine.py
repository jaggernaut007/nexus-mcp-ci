"""The commit miner of the change-safety benchmark (ADR-031), on a small local git repo.

The repo has a base commit and a commit that renames a public function, updates its one
caller and changes the test. The miner must find the commit, take the gold files from the
diff and `git grep`, mark the stale caller as a site, and pass the offline gate.
"""

import subprocess

import pytest

from benchmarks.change_safety import mine, score

BASE = {
    "conftest.py": "",
    "pkg/__init__.py": "",
    "pkg/core.py": "def old_total(xs):\n    return sum(xs)\n",
    "pkg/report.py": "from pkg.core import old_total\n\n\ndef show(xs):\n"
                     "    return f'total={old_total(xs)}'\n",
    "pkg/other.py": "def untouched():\n    return 1\n",
    "tests/test_core.py": "from pkg.core import old_total\n\n\ndef test_total():\n"
                          "    assert old_total([1, 2]) == 3\n",
}
CHANGE = {
    "pkg/core.py": "def new_total(xs):\n    return sum(xs)\n",
    "pkg/report.py": "from pkg.core import new_total\n\n\ndef show(xs):\n"
                     "    return f'total={new_total(xs)}'\n",
    "tests/test_core.py": "from pkg.core import new_total\nfrom pkg.report import show\n\n\n"
                          "def test_total():\n    assert new_total([1, 2]) == 3\n\n\n"
                          "def test_show():\n    assert show([1]) == 'total=1'\n",
}


def _commit(repo, files, message):
    score.write_files(repo, files)
    subprocess.run(["git", "-C", str(repo), "add", "."], check=True)
    subprocess.run(["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@t",
                    "commit", "-qm", message], check=True)


@pytest.fixture
def toy_repo(tmp_path):
    repo = tmp_path / "toy"
    repo.mkdir()
    subprocess.run(["git", "init", "-q", str(repo)], check=True)
    _commit(repo, BASE, "Initial")
    _commit(repo, {"README": "docs\n"}, "docs: readme")
    _commit(repo, CHANGE, "Rename old_total to new_total")
    return repo


def test_is_candidate_skips_docs_and_one_file_commits():
    assert not mine.is_candidate({"subject": "docs: x", "files": ["a.py", "b.py", "tests/t.py"]})
    assert not mine.is_candidate({"subject": "Fix", "files": ["a.py", "tests/test_a.py"]})
    assert not mine.is_candidate({"subject": "Fix", "files": ["a.py", "b.py"]})
    assert mine.is_candidate({"subject": "Fix", "files": ["a.py", "b.py", "tests/test_a.py"]})


def test_is_test_file_knows_the_usual_layouts():
    assert mine.is_test_file("tests/foo.py")
    assert mine.is_test_file("src/pkg/test_x.py")
    assert not mine.is_test_file("src/pkg/testing.py")


def test_test_command_gives_django_labels_and_pytest_files():
    assert mine.test_command("django", ["tests/admin_views/tests.py"]).endswith(" admin_views")
    flask = mine.test_command(
        "flask", ["tests/test_b.py", "tests/test_a.py", "tests/conftest.py",
                  "tests/type_check/typing_route.py"])
    assert flask.endswith("pytest -q -p no:cacheprovider tests/test_a.py tests/test_b.py")


def test_mine_finds_the_rename_and_takes_gold_files_from_git(toy_repo):
    tasks = mine.mine("toy", "HEAD~2..HEAD", repo_dir=toy_repo)
    assert len(tasks) == 1
    task = tasks[0]
    assert task["subject"] == "Rename old_total to new_total"
    assert task["context"]["must_edit"] == ["pkg/core.py", "pkg/report.py"]
    assert task["context"]["must_see"] == ["tests/test_core.py"]
    assert "pkg/other.py" not in task["context"]["must_see"]
    assert task["acceptance"] == ["tests/test_core.py"]
    assert {s["file"] for s in task["sites"]} == {"pkg/core.py", "pkg/report.py"}
    assert task["prompt"].startswith("TODO")


def test_gate_passes_for_a_real_rename(toy_repo):
    task = mine.mine("toy", "HEAD~2..HEAD", repo_dir=toy_repo)[0]
    result = mine.gate(task)
    assert result["ok"], result
    assert result["start_safe"] is False and result["full_safe"] is True
    assert result["partial_safe"] is False


def test_gate_leaves_no_work_tree_behind(toy_repo):
    task = mine.mine("toy", "HEAD~2..HEAD", repo_dir=toy_repo)[0]
    mine.gate(task)
    listing = subprocess.run(["git", "-C", str(toy_repo), "worktree", "list"],
                             capture_output=True, text=True, check=True).stdout
    assert len(listing.strip().splitlines()) == 1


def test_mined_task_loads_and_scores_with_run_context(toy_repo, tmp_path):
    path = tmp_path / "mined.yaml"
    task = mine.mine("toy", "HEAD~2..HEAD", repo_dir=toy_repo)[0]
    import yaml

    path.write_text(yaml.safe_dump({"tasks": [task]}))
    loaded = score.load_tasks(path)[0]
    work = tmp_path / "w"
    try:
        score.materialize(loaded, work)
        score.checkout_files(loaded, work, loaded["context"]["must_edit"])
        out = score.score_project(work, loaded, seen=["pkg/core.py"], edited=["pkg/core.py"])
    finally:
        score.cleanup(loaded, work)
    assert out["safe"] is True
    assert out["changed_files"] == ["pkg/core.py", "pkg/report.py"]
    assert out["context_recall"] == pytest.approx(1 / 3, abs=1e-3)
    assert out["edit_recall"] == 0.5


def test_main_refuses_a_todo_prompt_with_go(tmp_path, toy_repo):
    import yaml

    from benchmarks.change_safety import run

    path = tmp_path / "mined.yaml"
    path.write_text(yaml.safe_dump({"tasks": mine.mine("toy", "HEAD~2..HEAD", repo_dir=toy_repo)}))
    with pytest.raises(SystemExit, match="Write the prompt"):
        run.main(["--tasks-file", str(path), "--go", "--out", str(tmp_path / "o.jsonl")])


def test_main_refuses_an_unreviewed_prompt_with_go(tmp_path, toy_repo):
    import yaml

    from benchmarks.change_safety import run

    tasks = mine.mine("toy", "HEAD~2..HEAD", repo_dir=toy_repo)
    tasks[0].update(prompt="Rename the total function.", prompt_reviewed=False)
    path = tmp_path / "mined.yaml"
    path.write_text(yaml.safe_dump({"tasks": tasks}))
    with pytest.raises(SystemExit, match="prompt_reviewed"):
        run.main(["--tasks-file", str(path), "--go", "--out", str(tmp_path / "o.jsonl")])


def test_agent_env_puts_the_task_venv_first_on_path_and_fills_the_project():
    from benchmarks.change_safety import run

    task = {"test_python": "benchmarks/repos-full/.venv-flask/bin/python",
            "test_env": {"PYTHONPATH": "{project}/src"}}
    env = run.agent_env(task, {"PATH": "/usr/bin"}, "/tmp/w")
    assert env["PATH"].split(":")[0].endswith("benchmarks/repos-full/.venv-flask/bin")
    assert env["PATH"].endswith(":/usr/bin")
    assert env["PYTHONPATH"] == "/tmp/w/src"


def test_agent_env_leaves_a_pilot_task_alone():
    from benchmarks.change_safety import run

    env = {"PATH": "/usr/bin"}
    assert run.agent_env({"id": "p"}, env, "/tmp/w") is env


def test_pin_mtimes_sets_one_time_and_skips_git_and_the_index(tmp_path):
    import os

    from benchmarks.change_safety import run

    for rel in ("a.py", "pkg/b.py", ".git/HEAD", ".nexus/meta.json"):
        (tmp_path / rel).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / rel).write_text("x")
    run.pin_mtimes(tmp_path, stamp=1000.0)
    assert os.stat(tmp_path / "a.py").st_mtime == 1000.0
    assert os.stat(tmp_path / "pkg/b.py").st_mtime == 1000.0
    assert os.stat(tmp_path / ".git/HEAD").st_mtime != 1000.0
    assert os.stat(tmp_path / ".nexus/meta.json").st_mtime != 1000.0


def test_cached_index_builds_once_then_copies(tmp_path, monkeypatch):
    from benchmarks.change_safety import run

    calls = []

    def fake_index(work):
        calls.append(work)
        (work / ".nexus").mkdir()
        (work / ".nexus" / "meta.json").write_text("{}")

    monkeypatch.setattr(run, "INDEX_CACHE_DIR", tmp_path / "cache")
    monkeypatch.setattr(run, "index_copy", fake_index)
    for name in ("w1", "w2"):
        (tmp_path / name).mkdir()
        run.cached_index({"id": "t"}, tmp_path / name)
    assert len(calls) == 1
    assert (tmp_path / "w2" / ".nexus" / "meta.json").read_text() == "{}"


def test_is_hard_needs_four_edit_files_or_two_sites():
    def task(edits, sites):
        return {"context": {"must_edit": [f"f{i}.py" for i in range(edits)]},
                "sites": [{}] * sites}
    assert not mine.is_hard(task(3, 1))
    assert mine.is_hard(task(4, 0))
    assert mine.is_hard(task(1, 2))


def test_new_test_names_lists_only_names_the_start_lacks(toy_repo):
    task = mine.mine("toy", "HEAD~2..HEAD", repo_dir=toy_repo)[0]
    # `show` exists at the start; `test_show` is defined by the test itself.
    assert mine.new_test_names(task, toy_repo) == ["new_total"]
    assert task["needs_names"] == ["new_total"]


def test_mine_hard_keeps_a_public_new_name_and_drops_a_private_one(tmp_path):
    def repo_with(new_name):
        repo = tmp_path / f"repo{new_name}"
        repo.mkdir()
        subprocess.run(["git", "init", "-q", str(repo)], check=True)
        _commit(repo, BASE, "Initial")
        _commit(repo, {k: v.replace("new_total", new_name) for k, v in CHANGE.items()},
                "Rename old_total")
        return repo

    public = mine.mine("toy", "HEAD~1..HEAD", repo_dir=repo_with("new_total"), hard=True)
    assert [t["needs_names"] for t in public] == [["new_total"]]
    assert mine.mine("toy", "HEAD~1..HEAD", repo_dir=repo_with("_new_total"), hard=True) == []
