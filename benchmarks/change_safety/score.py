"""Score a change: which call sites did the agent leave behind, and which tests fail?

A task (see `tasks.yaml`) is a tiny project, a change request, hidden acceptance tests, and a
list of call sites. After the agent edits a copy of the project, this module adds the hidden
tests, runs the test command, and checks each site for text that the change had to remove.

The result has three numbers that no agent can argue with:
  missed_sites           sites whose file still holds the old form (a regex that must be gone)
  tests_failed           tests that fail with the acceptance tests in place
  new_security_findings  `ruff --select S` findings in the changed Python files that the
                         starting files do not have (None for a language with no scanner)
A change is `safe` when the three are zero and at least one test passed (ADR-031).

`context_scores` measures the context of the change: the share of the gold files (the files
the change must edit or must see) that the agent saw before its first edit. The gold files
come from the task, never from a tool. Pure functions and subprocess calls; no LLM.
"""

import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
from collections import Counter
from pathlib import Path
from typing import Any, Dict, Iterable, List, Mapping, Optional, Sequence

import yaml

TASKS_FILE = Path(__file__).resolve().parent / "tasks.yaml"
# Full clones for the mined tasks (mine.py). The corpora in benchmarks/repos are shallow.
MINED_REPOS_DIR = Path(__file__).resolve().parent.parent / "repos-full"
TEST_TIMEOUT_S = 120
# Bandit rules of ruff. S101 (assert) is left out: every pytest test uses assert.
SECURITY_SELECT = "S"
SECURITY_IGNORE = "S101"


INLINE_TASK_KEYS = ("id", "language", "kind", "prompt", "test_command", "files", "acceptance",
                    "reference", "partial", "sites")
REPO_TASK_KEYS = ("id", "language", "kind", "prompt", "test_command", "repo", "base_commit",
                  "commit", "acceptance", "context", "sites")


def load_tasks(path: Path = TASKS_FILE) -> List[Dict[str, Any]]:
    """The tasks of a file. Raises ValueError on a task that cannot be scored."""
    tasks = yaml.safe_load(Path(path).read_text())["tasks"]
    seen = set()
    for task in tasks:
        keys = REPO_TASK_KEYS if is_repo_task(task) else INLINE_TASK_KEYS
        for key in keys:
            if key not in task:
                raise ValueError(f"{task.get('id', '?')}: missing {key}")
        if task["id"] in seen:
            raise ValueError(f"duplicate task id {task['id']}")
        seen.add(task["id"])
    return tasks


def write_files(dest: Path, files: Mapping[str, str]) -> None:
    for rel, text in files.items():
        path = Path(dest) / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)


def is_repo_task(task: Mapping[str, Any]) -> bool:
    """True for a task mined from a real commit (`repo`, `base_commit`, `commit`)."""
    return "repo" in task


def repo_path(task: Mapping[str, Any]) -> Path:
    """The full clone that a repo task starts from."""
    return Path(task.get("repo_dir") or MINED_REPOS_DIR / task["repo"])


def materialize(task: Mapping[str, Any], dest: Path) -> Path:
    """Write the starting project of a task into `dest`. The acceptance tests are not in it.

    A repo task gets a detached git work tree of `base_commit`. Call `cleanup` after it.
    """
    dest = Path(dest)
    if is_repo_task(task):
        if dest.is_dir() and not any(dest.iterdir()):
            dest.rmdir()
        _git(repo_path(task), "worktree", "add", "--detach", "--force", str(dest),
             task["base_commit"])
        return dest
    dest.mkdir(parents=True, exist_ok=True)
    write_files(dest, task["files"])
    return dest


def cleanup(task: Mapping[str, Any], dest: Path) -> None:
    """Remove the project of a task. A repo task also removes its git work tree entry."""
    if is_repo_task(task):
        _git(repo_path(task), "worktree", "remove", "--force", str(dest), check=False)
    shutil.rmtree(dest, ignore_errors=True)


def checkout_files(task: Mapping[str, Any], project: Path, paths: Sequence[str]) -> None:
    """Put the `commit` version of `paths` into the work tree of a repo task."""
    if paths:
        _git(project, "checkout", task["commit"], "--", *paths)


def acceptance_paths(task: Mapping[str, Any]) -> List[str]:
    """The files of the hidden tests: a path list in a repo task, the keys of a dict otherwise."""
    return list(task["acceptance"])


def add_acceptance(project: Path, task: Mapping[str, Any]) -> None:
    """Put the hidden tests into the project, after the agent has stopped."""
    if is_repo_task(task):
        checkout_files(task, Path(project), task["acceptance"])
    else:
        write_files(Path(project), task["acceptance"])


def parse_test_output(text: str, returncode: int) -> Dict[str, int]:
    """Failed and passed counts from pytest (`2 failed, 3 passed`) or node:test (`# fail 2`).

    A run that fails with no count (an import error before collection, a crash) has an
    unknown number of failures, so it counts as one: a broken project is never safe.
    """
    failed = passed = None
    node_fail = re.search(r"^(?:#|ℹ) fail (\d+)", text, re.M)  # TAP or the spec reporter
    node_pass = re.search(r"^(?:#|ℹ) pass (\d+)", text, re.M)
    unit_ran = re.search(r"^Ran (\d+) tests? in ", text, re.M)  # unittest (Django runtests)
    if node_fail and node_pass:
        failed, passed = int(node_fail.group(1)), int(node_pass.group(1))
    elif unit_ran:
        bad = re.search(r"^FAILED \(([^)]*)\)", text, re.M)
        failed = sum(int(n) for k, n in re.findall(r"(\w+)=(\d+)", bad.group(1))
                     if k in ("failures", "errors", "unexpected_successes")) if bad else 0
        skipped = re.search(r"skipped=(\d+)", text)
        passed = int(unit_ran.group(1)) - failed - (int(skipped.group(1)) if skipped else 0)
    else:
        for count, word in re.findall(r"(\d+) (failed|passed|error|errors)\b", text):
            if word == "passed":
                passed = (passed or 0) + int(count)
            else:
                failed = (failed or 0) + int(count)
    failed, passed = failed or 0, passed or 0
    if returncode != 0 and failed == 0:
        failed = 1
    return {"failed": failed, "passed": passed}


def run_tests(
    project: Path, command: str, timeout_s: int = TEST_TIMEOUT_S,
    python: Optional[str] = None, extra_env: Optional[Mapping[str, str]] = None,
) -> Dict[str, Any]:
    """Run the test command of a task in `project`.

    `python` in the command means `python` (a task's `test_python`), else this interpreter.
    `extra_env` values may name `{project}`, the folder of the project.
    """
    argv = shlex.split(command)
    if argv[0] in ("python", "python3"):
        argv[0] = str(resolve_python(python))
    env = _test_env()
    for key, value in (extra_env or {}).items():
        env[key] = str(value).replace("{project}", str(project))
    try:
        proc = subprocess.run(
            argv, cwd=str(project), capture_output=True, text=True, timeout=timeout_s,
            env=env,
        )
        output, code = proc.stdout + "\n" + proc.stderr, proc.returncode
    except subprocess.TimeoutExpired as exc:
        output, code = f"timeout after {timeout_s}s\n{exc.stdout or ''}", 124
    counts = parse_test_output(output, code)
    return {**counts, "returncode": code, "output_tail": output[-1500:]}


def resolve_python(python: Optional[str]) -> Path:
    """The interpreter of a task: a path from the repo root, or this interpreter."""
    if not python:
        return Path(sys.executable)
    path = Path(python)
    return path if path.is_absolute() else Path(__file__).resolve().parents[2] / path


def _test_env() -> Dict[str, str]:
    env = {k: v for k, v in os.environ.items() if k not in ("NEXUS_STORAGE_DIR", "PYTHONPATH")}
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    return env


def site_missed(project: Path, site: Mapping[str, Any]) -> bool:
    """True when the file of `site` still matches a `stale` regex, or is gone."""
    path = Path(project) / site["file"]
    if not path.is_file():
        return True
    text = path.read_text(errors="replace")
    return any(re.search(pattern, text) for pattern in site["stale"])


def task_context(task: Mapping[str, Any]) -> Dict[str, List[str]]:
    """The gold context of a task: `must_edit`, `must_see` and `acceptable` file lists.

    A task with no `context` block gets it from its facts: the `reference` files must be
    edited, and the files of the sites must be seen.
    """
    ctx = task.get("context") or {}
    must_edit = list(ctx.get("must_edit") or sorted(task.get("reference") or {}))
    sites = [s["file"] for s in task.get("sites", [])]
    must_see = list(ctx.get("must_see") or sorted(set(sites) - set(must_edit)))
    return {"must_edit": must_edit, "must_see": must_see,
            "acceptable": list(ctx.get("acceptable") or [])}


def relative(paths: Iterable[str], root: Path) -> List[str]:
    """`paths` relative to `root`, in order, without repeats. A path outside `root` is dropped.

    A relative path stays as it is (a Nexus result names files from the project root).
    """
    roots = {str(Path(root)), str(Path(root).resolve())}
    roots |= {r.removeprefix("/private") for r in list(roots)}
    out = []
    for raw in paths:
        path = raw.removeprefix("./")
        if os.path.isabs(path):
            rel = next((path[len(r) + 1:] for r in roots if path.startswith(r + os.sep)), None)
            if rel is None:
                continue
            path = rel
        out.append(path)
    return list(dict.fromkeys(out))


def blind_edits(file_events: Sequence[Sequence[str]], root: Path) -> List[str]:
    """Files edited before the run saw them at all: no Read, Grep hit or Nexus-MCP hit first.

    `file_events` is `RunTrace.file_events`. Paths are made relative to `root` first, so an
    absolute Read path and a relative Nexus-MCP path name the same file.
    """
    seen: set = set()
    blind: List[str] = []
    for kind, raw in file_events:
        rel = relative([raw], root)
        if not rel:
            continue
        if kind == "seen":
            seen.add(rel[0])
        elif rel[0] not in seen:
            blind.append(rel[0])
    return list(dict.fromkeys(blind))


def context_scores(
    seen: Sequence[str], edited: Sequence[str], context: Mapping[str, Sequence[str]]
) -> Dict[str, Any]:
    """How much of the gold context the agent saw before its first edit, and what it edited.

    context_recall     share of the gold files (must_edit + must_see) in `seen`
    context_precision  share of `seen` that is gold or acceptable
    edit_recall        share of must_edit in `edited`
    extra_edits        edited files that are not gold and not acceptable
    missing_context    gold files not in `seen`
    """
    must_edit = set(context.get("must_edit", []))
    gold = must_edit | set(context.get("must_see", []))
    allowed = gold | set(context.get("acceptable", []))
    seen_set, edited_set = set(seen), set(edited)
    return {
        "context_recall": round(len(gold & seen_set) / len(gold), 3) if gold else None,
        "context_precision": (
            round(len(seen_set & allowed) / len(seen_set), 3) if seen_set else None
        ),
        "edit_recall": (
            round(len(must_edit & edited_set) / len(must_edit), 3) if must_edit else None
        ),
        "extra_edits": sorted(edited_set - allowed),
        "missing_context": sorted(gold - seen_set),
    }


def _git(project: Path, *args: str, check: bool = True) -> subprocess.CompletedProcess:
    return subprocess.run(["git", "-C", str(project), *args], capture_output=True, text=True,
                          check=check)


def _is_git(project: Path) -> bool:
    return (Path(project) / ".git").exists()


_IGNORED_PARTS = (".git", ".nexus", "__pycache__", "node_modules", ".pytest_cache")


def _ignored(rel: str) -> bool:
    return any(part in _IGNORED_PARTS for part in rel.split("/"))


def changed_files(
    project: Path, base_files: Optional[Mapping[str, str]], exclude: Iterable[str] = ()
) -> List[str]:
    """Files of `project` that differ from the start: changed, new or deleted.

    A git work tree (a repo task) asks git. Else the files are compared with `base_files`.
    """
    skip = set(exclude)
    project = Path(project)
    if _is_git(project):
        out = _git(project, "status", "--porcelain", "--untracked-files=all").stdout
        paths = [line[3:].split(" -> ")[-1].strip('"') for line in out.splitlines()]
    else:
        base = base_files or {}
        paths = [
            rel for rel in base if not (project / rel).is_file()
            or (project / rel).read_text(errors="replace") != base[rel]
        ]
        for path in sorted(project.rglob("*")):
            rel = path.relative_to(project).as_posix()
            if path.is_file() and rel not in base:
                paths.append(rel)
    return sorted(p for p in set(paths) if p not in skip and not _ignored(p))


def base_text(project: Path, rel: str, base_files: Optional[Mapping[str, str]]) -> Optional[str]:
    """The starting text of `rel`, or None when the file is new."""
    if _is_git(project):
        proc = _git(project, "show", f"HEAD:{rel}", check=False)
        return proc.stdout if proc.returncode == 0 else None
    return (base_files or {}).get(rel)


def ruff_findings(root: Path, files: Sequence[str]) -> Counter:
    """(rule, line text) of each `ruff --select S` finding in `files` under `root`."""
    if not files:
        return Counter()
    proc = subprocess.run(
        [sys.executable, "-m", "ruff", "check", "--isolated", "--no-cache", "--exit-zero",
         "--select", SECURITY_SELECT, "--ignore", SECURITY_IGNORE, "--output-format", "json",
         *files],
        cwd=str(root), capture_output=True, text=True, timeout=TEST_TIMEOUT_S,
    )
    out: Counter = Counter()
    for item in json.loads(proc.stdout or "[]"):
        path = Path(root) / item["filename"]
        lines = path.read_text(errors="replace").splitlines() if path.is_file() else []
        row = (item.get("location") or {}).get("row", 0)
        text = lines[row - 1] if 0 < row <= len(lines) else ""
        out[(item.get("code"), " ".join(text.split()))] += 1
    return out


def security_findings(
    project: Path, changed: Sequence[str], base_files: Optional[Mapping[str, str]]
) -> Dict[str, Any]:
    """New `ruff --select S` findings in the changed Python files.

    Both versions of each changed file are scanned. A finding counts as new when the starting
    file does not have the same rule on the same line text, so moved code is not new.
    """
    py = [rel for rel in changed if rel.endswith(".py") and (Path(project) / rel).is_file()]
    if not py:
        return {"new_security_findings": 0, "security_rules": []}
    with tempfile.TemporaryDirectory(prefix="nexus-sec-base-") as base_dir:
        base_py = []
        for rel in py:
            text = base_text(project, rel, base_files)
            if text is not None:
                write_files(Path(base_dir), {rel: text})
                base_py.append(rel)
        before = ruff_findings(Path(base_dir), base_py)
    new = ruff_findings(Path(project), py) - before
    return {"new_security_findings": sum(new.values()),
            "security_rules": sorted({rule for rule, _ in new})}


def score_project(
    project: Path, task: Mapping[str, Any], seen: Optional[Sequence[str]] = None,
    edited: Optional[Sequence[str]] = None,
) -> Dict[str, Any]:
    """Scan the change, add the acceptance tests to `project`, run the tests, check the sites.

    `seen` and `edited` are the files of the agent run (see `context_scores`). Without them
    there are no context fields: a reference change has no run.
    """
    base_files = None if _is_git(project) else task.get("files")
    changed = changed_files(project, base_files, exclude=acceptance_paths(task))
    if task["language"] == "python":
        security = security_findings(project, changed, base_files)
    else:
        security = {"new_security_findings": None, "security_rules": []}
    add_acceptance(project, task)
    tests = run_tests(project, task["test_command"], python=task.get("test_python"),
                      extra_env=task.get("test_env"))
    missed = [s["file"] for s in task["sites"] if site_missed(project, s)]
    unseen = {s["file"] for s in task["sites"] if s.get("unseen")}
    context = {}
    if seen is not None:
        context = context_scores(relative(seen, project), relative(edited or [], project),
                                 task_context(task))
    safe = (not missed and tests["failed"] == 0 and tests["passed"] > 0
            and not security["new_security_findings"])
    return {
        "task_id": task["id"],
        "sites_total": len(task["sites"]),
        "missed_sites": len(missed),
        "missed_files": missed,
        "missed_unseen": sorted(set(missed) & unseen),
        "tests_failed": tests["failed"],
        "tests_passed": tests["passed"],
        **security,
        "changed_files": changed,
        **context,
        "safe": safe,
        "test_output_tail": tests["output_tail"] if tests["failed"] else "",
    }


def summarize(rows: List[Mapping[str, Any]]) -> Dict[str, Any]:
    """Totals over scored runs: the share that is safe, and the sites and tests left behind."""
    n = len(rows)
    sites = sum(r["sites_total"] for r in rows)
    return {
        "runs": n,
        "safe_rate": sum(1 for r in rows if r["safe"]) / n if n else None,
        "missed_site_rate": sum(r["missed_sites"] for r in rows) / sites if sites else None,
        "tests_failed": sum(r["tests_failed"] for r in rows),
    }

