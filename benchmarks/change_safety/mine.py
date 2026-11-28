"""Mine change-safety tasks from the real commits of a repo (ADR-031). It spends no money.

    python -m benchmarks.change_safety.mine flask --range 2.3.0..3.1.0       # list candidates
    python -m benchmarks.change_safety.mine flask --range 2.3.0..3.1.0 --gate --write

A commit is a candidate when it is not a merge, its subject is not a release, docs, style or
typo commit, it changes 2 to 8 source files, and it adds or changes at least one test file.

For each candidate the task is:
  base_commit  the parent: the agent starts here
  acceptance   the test files of the commit, put into the project after the agent stops
  context      must_edit = the source files of the commit; must_see = its test files and the
               files that use a public name that the commit changes (`git grep -w` at the
               parent). Bias rule: the gold files come from the diff and git only, never
               from Nexus-MCP or another tool under test.
  sites        for a public name that the commit removes or renames: each file that uses the
               name at the parent and no longer uses it at the commit (stale: the name)
  prompt       "TODO": a person writes it from the commit message. It names the behaviour,
               never the files or functions to edit. The runner refuses a TODO prompt.

`--gate` keeps a task only when the start fails the hidden tests, the real change is safe,
and the change without one must_edit file is not safe (the offline gate of ADR-028).
`--write` saves the tasks to `mined/<repo>.yaml`. Run it on a full clone (`--repo-dir`,
default benchmarks/repos-full/<repo>): the corpora in benchmarks/repos are shallow.
"""

import argparse
import re
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Set

import yaml

from benchmarks.change_safety import score

MINED_DIR = Path(__file__).resolve().parent / "mined"
MIN_SOURCE_FILES = 2
MAX_SOURCE_FILES = 8
# A name used in more files than this is too common for a site or a gold file.
MAX_USE_FILES = 15
SKIP_SUBJECT = re.compile(
    r"^(merge|release|bump|version|prepare|docs?\b|doc:|typo|style|format|lint|ci\b|ci:|"
    r"changelog|revert|update (?:changes|requirements|deps|dependencies|project files)|"
    r"drop (?:support for |end of life )?python|remove previously deprecated)|\bcompat\b",
    re.I,
)
_DEF = re.compile(r"^[+-]\s*(?:async\s+)?(?:def|class)\s+([A-Za-z]\w*)")

# The test setup of each supported repo: the command, the interpreter and the environment.
REPO_SETUP: Dict[str, Dict[str, Any]] = {
    "flask": {
        "language": "python",
        "test_python": "benchmarks/repos-full/.venv-flask/bin/python",
        "test_env": {"PYTHONPATH": "{project}/src"},
    },
    "django": {
        "language": "python",
        "test_python": "benchmarks/repos-full/.venv-django/bin/python",
        "test_env": {"PYTHONPATH": "{project}"},
    },
}


def git(repo: Path, *args: str) -> str:
    return subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True,
                          check=True).stdout


def is_test_file(path: str) -> bool:
    name = path.rsplit("/", 1)[-1]
    return (path.startswith("tests/") or "/tests/" in path or name.startswith("test_")
            or name.endswith("_test.py") or name == "conftest.py")


def is_runnable_test(path: str) -> bool:
    """A test module that the test runner collects (not a conftest, a helper or a type check)."""
    name = path.rsplit("/", 1)[-1]
    return (path.endswith(".py") and "type_check" not in path
            and (name.startswith("test_") or name.endswith("_test.py") or name == "tests.py"))


def is_source_file(path: str) -> bool:
    return path.endswith(".py") and not is_test_file(path) and not path.startswith("docs/")


def commits(repo: Path, rev_range: str) -> List[Dict[str, Any]]:
    """The non-merge commits of `rev_range`, oldest first: sha, subject and changed files."""
    out = git(repo, "log", "--no-merges", "--reverse", "--format=%x00%H%x01%s",
              "--name-only", "--diff-filter=AMR", rev_range)
    found = []
    for chunk in out.split("\x00")[1:]:
        head, _, body = chunk.partition("\n")
        sha, _, subject = head.partition("\x01")
        files = [line.strip() for line in body.splitlines() if line.strip()]
        found.append({"sha": sha, "subject": subject, "files": files})
    return found


def is_candidate(commit: Dict[str, Any]) -> bool:
    """True for a fix or feature commit with 2 to 8 source files and at least one test file."""
    if SKIP_SUBJECT.search(commit["subject"].strip()):
        return False
    sources = [f for f in commit["files"] if is_source_file(f)]
    runnable = [f for f in commit["files"] if is_runnable_test(f)]
    return MIN_SOURCE_FILES <= len(sources) <= MAX_SOURCE_FILES and bool(runnable)


def changed_names(repo: Path, sha: str, sources: Sequence[str]) -> Dict[str, Set[str]]:
    """Public def and class names on the removed (`-`) and added (`+`) lines of the diff."""
    diff = git(repo, "diff", "-U0", f"{sha}^", sha, "--", *sources)
    names: Dict[str, Set[str]] = {"-": set(), "+": set()}
    for line in diff.splitlines():
        if line.startswith(("---", "+++")):
            continue
        match = _DEF.match(line)
        if match and not match.group(1).startswith("_"):
            names[line[0]].add(match.group(1))
    return names


def use_files(repo: Path, rev: str, name: str) -> List[str]:
    """Python files that hold the word `name` at `rev`."""
    proc = subprocess.run(["git", "-C", str(repo), "grep", "-lw", name, rev, "--", "*.py"],
                          capture_output=True, text=True)
    return sorted(line.split(":", 1)[1] for line in proc.stdout.splitlines() if ":" in line)


def test_command(repo_name: str, tests: Sequence[str]) -> str:
    """The command that runs only the test files of the commit."""
    if repo_name == "django":
        labels = sorted({t.split("/")[1] for t in tests if t.startswith("tests/")
                         and t.count("/") >= 2})
        return "python tests/runtests.py --parallel 1 " + " ".join(labels)
    runnable = sorted(t for t in tests if is_runnable_test(t))
    return "python -m pytest -q -p no:cacheprovider " + " ".join(runnable)


def build_task(repo: Path, repo_name: str, commit: Dict[str, Any]) -> Dict[str, Any]:
    """The task of one candidate commit. Its prompt is a TODO for a person."""
    sha = commit["sha"]
    sources = sorted(f for f in commit["files"] if is_source_file(f))
    tests = sorted(f for f in commit["files"] if is_test_file(f) and f.endswith(".py"))
    names = changed_names(repo, sha, sources)
    must_see: Set[str] = set(tests)
    sites = []
    for name in sorted(names["-"] | names["+"]):
        before = use_files(repo, f"{sha}^", name)
        if not before or len(before) > MAX_USE_FILES:
            continue
        must_see |= set(before)
        if name in names["-"] and name not in names["+"]:
            after = set(use_files(repo, sha, name))
            sites += [{"file": f, "stale": [rf"\b{re.escape(name)}\b"]}
                      for f in before if f not in after and f not in tests]
    setup = REPO_SETUP.get(repo_name, {"language": "python"})
    return {
        "id": f"{repo_name}-{sha[:8]}",
        "language": setup["language"],
        "kind": "mined",
        "repo": repo_name,
        "base_commit": git(repo, "rev-parse", f"{sha}^").strip(),
        "commit": sha,
        "subject": commit["subject"],
        "prompt": "TODO: write the change request from the commit message.",
        "test_command": test_command(repo_name, tests),
        **({"test_python": setup["test_python"]} if "test_python" in setup else {}),
        **({"test_env": setup["test_env"]} if "test_env" in setup else {}),
        "acceptance": tests,
        "context": {"must_edit": sources, "must_see": sorted(must_see - set(sources)),
                    "acceptable": []},
        "sites": sites,
    }


def _score_state(task: Dict[str, Any], files: Sequence[str]) -> Dict[str, Any]:
    """Score the base commit with the `commit` version of `files` checked out."""
    with tempfile.TemporaryDirectory(prefix=f"nexus-gate-{task['id']}-") as tmp:
        work = Path(tmp) / "w"
        try:
            score.materialize(task, work)
            score.checkout_files(task, work, list(files))
            return score.score_project(work, task)
        finally:
            score.cleanup(task, work)


def gate(task: Dict[str, Any]) -> Dict[str, Any]:
    """The offline gate: the start fails, the real change is safe, a partial change is not.

    The partial change leaves out the must_edit file with the most changed lines.
    """
    must_edit = task["context"]["must_edit"]
    start = _score_state(task, [])
    full = _score_state(task, must_edit)
    sizes = {f: _changed_lines(task, f) for f in must_edit}
    left_out = max(sizes, key=sizes.get)
    partial = _score_state(task, [f for f in must_edit if f != left_out])
    ok = (start["tests_failed"] > 0 or start["missed_sites"] > 0) and full["safe"] \
        and not partial["safe"]
    return {"ok": ok, "start_safe": start["safe"], "start_failed": start["tests_failed"],
            "full_safe": full["safe"], "full_failed": full["tests_failed"],
            "full_security": full["new_security_findings"], "partial_safe": partial["safe"],
            "partial_left_out": left_out}


def _changed_lines(task: Dict[str, Any], path: str) -> int:
    stat = git(score.repo_path(task), "diff", "--numstat", task["base_commit"], task["commit"],
               "--", path)
    added, removed = (stat.split()[:2] + ["0", "0"])[:2]
    return int(added if added.isdigit() else 0) + int(removed if removed.isdigit() else 0)


HARD_MIN_EDIT_FILES = 4
HARD_MIN_SITES = 2
_IDENT = re.compile(r"\b([A-Za-z_][A-Za-z0-9_]{3,})\b")
_STRINGS_AND_COMMENTS = re.compile(r"(\"[^\"]*\"|'[^']*'|#.*)")


def is_hard(task: Dict[str, Any]) -> bool:
    """A hard task: at least 4 source files to edit, or at least 2 sites to update."""
    return (len(task["context"]["must_edit"]) >= HARD_MIN_EDIT_FILES
            or len(task["sites"]) >= HARD_MIN_SITES)


def new_test_names(task: Dict[str, Any], repo: Optional[Path] = None) -> List[str]:
    """Names that the hidden tests use and the start does not have anywhere.

    No agent can guess such a name, so the prompt must give it. A private name
    (`_session`) belongs in no prompt: a task that needs one is unfair (ADR-031).
    A name that the test files define themselves is left out.
    """
    repo = Path(repo or score.repo_path(task))
    diff = git(repo, "diff", task["base_commit"], task["commit"], "--", *task["acceptance"])
    lines = [ln[1:] for ln in diff.splitlines() if ln.startswith("+") and not ln.startswith("+++")]
    code = "\n".join(_STRINGS_AND_COMMENTS.sub("", ln) for ln in lines)
    # A module or package name (`from pkg.report import show`) is a path, not a symbol.
    paths = git(repo, "ls-tree", "-r", "--name-only", task["base_commit"]).splitlines()
    path_names = {Path(part).stem for p in paths for part in Path(p).parts}
    out = []
    for name in sorted(set(_IDENT.findall(code)) - path_names):
        if any(re.search(rf"\b(?:def|class)\s+{name}\b|\b{name}\s*=", ln) for ln in lines):
            continue
        hit = subprocess.run(["git", "-C", str(repo), "grep", "-qw", name, task["base_commit"],
                              "--", "*.py"], capture_output=True)
        if hit.returncode != 0:
            out.append(name)
    return out


def mine(repo_name: str, rev_range: str, repo_dir: Optional[Path] = None,
         limit: int = 40, hard: bool = False) -> List[Dict[str, Any]]:
    """The tasks of the candidate commits of `rev_range`, at most `limit`.

    `hard` keeps only hard tasks (`is_hard`) whose hidden tests need no private new name.
    Each task records `needs_names`: the public new names that its prompt must give.
    """
    repo = Path(repo_dir or score.MINED_REPOS_DIR / repo_name)
    tasks = []
    for commit in commits(repo, rev_range):
        if is_candidate(commit):
            task = build_task(repo, repo_name, commit)
            if hard and not is_hard(task):
                continue
            names = new_test_names(task, repo)
            if hard and any(n.startswith("_") for n in names):
                continue
            task["needs_names"] = names
            if repo_dir:
                task["repo_dir"] = str(repo)
            tasks.append(task)
        if len(tasks) >= limit:
            break
    return tasks


def main(argv: Optional[List[str]] = None) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    p.add_argument("repo", help="Repo name, e.g. flask or django")
    p.add_argument("--range", required=True, dest="rev_range", help="A git range, e.g. a..b")
    p.add_argument("--repo-dir", type=Path, help="A full clone (default repos-full/<repo>)")
    p.add_argument("--limit", type=int, default=40)
    p.add_argument("--gate", action="store_true", help="Run the offline gate of each task")
    p.add_argument("--write", action="store_true", help="Save to mined/<repo>.yaml")
    p.add_argument("--hard", action="store_true",
                   help="Only hard tasks (4+ files to edit or 2+ sites); write <repo>-hard.yaml")
    args = p.parse_args(argv)

    tasks = mine(args.repo, args.rev_range, args.repo_dir, args.limit, hard=args.hard)
    kept = []
    for task in tasks:
        line = (f"{task['id']}  {len(task['context']['must_edit'])} edit  "
                f"{len(task['context']['must_see'])} see  {len(task['sites'])} sites  "
                f"{len(task['needs_names'])} names  {task['subject'][:60]}")
        if args.gate:
            result = gate(task)
            task["gate"] = result
            line += f"  gate={'ok' if result['ok'] else 'FAIL'}"
            if result["ok"]:
                kept.append(task)
        else:
            kept.append(task)
        print(line)
    print(f"{len(kept)} of {len(tasks)} candidates kept.")
    if args.write:
        MINED_DIR.mkdir(exist_ok=True)
        out = MINED_DIR / f"{args.repo}{'-hard' if args.hard else ''}.yaml"
        out.write_text(yaml.safe_dump({"tasks": kept}, sort_keys=False, width=100))
        print(f"wrote {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
