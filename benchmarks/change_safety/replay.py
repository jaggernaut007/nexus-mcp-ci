"""Replay the agent edits of change-safety runs offline and run `nexus-mcp-ci check` on them.

A change to the severities of `check` (ADR-025) changes what the `Stop` hook says. A live
run costs about $0.20; a replay costs nothing. For each recorded run the replay makes the
work tree of the task at its base commit, copies the cached index, applies the `Edit`,
`MultiEdit` and `Write` calls of the raw trace in order, and runs `check`. For a run where
the hook spoke, the edits stop at the first hook message: that is the state that the hook
judged. Edits made with Bash are not replayed; the output counts them.

usage: python -m benchmarks.change_safety.replay OUT.json SET=TASKS.yaml [...] [--task ID]

`SET` is the part of a result file name after `change-safety-mined-`
(`django-hard-stophook` for `benchmarks/results/change-safety-mined-django-hard-stophook.jsonl`).
To compare two versions of `check`, run it twice with a copy of the old `src/` first on
`PYTHONPATH`, then compare the two JSON files. The raw traces stay on the machine that ran
the benchmark (`benchmarks/results/raw/`), so the replay runs only there.
"""

import argparse
import json
import subprocess
import sys
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Tuple

from benchmarks.change_safety import run, score

HOOK_MARK = run.HOOK_MARKER
RESULTS = Path("benchmarks/results")
EDIT_TOOLS = ("Edit", "MultiEdit", "Write")
BASH_WRITES = ("sed -i", "> ", "write_text", "open(")

EditCall = Tuple[str, Dict[str, Any]]


def _content(event: Dict[str, Any]) -> Optional[List[Dict[str, Any]]]:
    message = event.get("message")
    content = message.get("content") if isinstance(message, dict) else None
    return content if isinstance(content, list) else None


def edits_of(
    events: Iterable[Dict[str, Any]], spoke: bool,
) -> Tuple[Optional[str], List[EditCall], int]:
    """(the work dir of the run, its file edits in order, the Bash calls that may write).

    A tool call whose result is an error made no change, so it is left out. When the hook
    spoke, the edits stop at the first user event that holds its text.
    """
    events = list(events)
    errors = {
        part.get("tool_use_id")
        for event in events for part in (_content(event) or ())
        if part.get("type") == "tool_result" and part.get("is_error")
    }
    cwd = next((e.get("cwd") for e in events if e.get("cwd")), None)
    calls: List[EditCall] = []
    bash_writes = 0
    for event in events:
        if spoke and event.get("type") == "user" and HOOK_MARK in json.dumps(event):
            break
        if event.get("type") != "assistant":
            continue
        for part in _content(event) or ():
            if part.get("type") != "tool_use":
                continue
            name, args = part.get("name"), part.get("input") or {}
            if name in EDIT_TOOLS and part.get("id") not in errors:
                calls.append((name, args))
            elif name == "Bash" and any(w in args.get("command", "") for w in BASH_WRITES):
                bash_writes += 1
    return cwd, calls, bash_writes


def apply_edits(work: Path, cwd: Optional[str], calls: List[EditCall]) -> int:
    """Apply the edits to `work`, with paths moved from `cwd`. Returns the edits that did
    not apply (an `old_string` that is not in the file, or a file that is not there)."""
    failed = 0
    for name, args in calls:
        path = Path(args["file_path"])
        if cwd and str(path).startswith(cwd):
            path = work / str(path)[len(cwd):].lstrip("/")
        if name == "Write":
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(args.get("content", ""))
            continue
        try:
            text = path.read_text()
        except OSError:
            failed += 1
            continue
        for edit in (args.get("edits") or []) if name == "MultiEdit" else [args]:
            old, new = edit.get("old_string", ""), edit.get("new_string", "")
            if not old or old not in text:
                failed += 1
                continue
            text = text.replace(old, new) if edit.get("replace_all") else text.replace(old, new, 1)
        path.write_text(text)
    return failed


def check_findings(work: Path) -> Dict[str, Any]:
    """The `medium` and `high` findings of `check` on the work tree, or its error."""
    nexus = Path(sys.executable).with_name("nexus-mcp-ci")
    out = subprocess.run(
        [str(nexus), "check", ".", "--base", "HEAD", "--format", "json", "--fail-on", "never"],
        cwd=work, capture_output=True, text=True, timeout=300,
    )
    try:
        report = json.loads(out.stdout)
    except json.JSONDecodeError:
        return {"findings": [], "error": out.stderr[-400:]}
    keep = ("severity", "kind", "name", "file", "line", "reason")
    return {
        "findings": [{k: f[k] for k in keep} for f in report["findings"] if f["severity"] != "low"],
        "error": None,
    }


def replay_set(name: str, tasks_file: Path, results: Dict[str, Any], out: Path,
               only: Optional[set] = None) -> None:
    tasks = {t["id"]: t for t in score.load_tasks(tasks_file)}
    records = [json.loads(x) for x in open(RESULTS / f"change-safety-mined-{name}.jsonl")]
    by_task: Dict[str, List[Dict[str, Any]]] = {}
    for record in records:
        by_task.setdefault(record["task_id"], []).append(record)
    for task_id, runs in by_task.items():
        if only and task_id not in only:
            continue
        task = tasks[task_id]
        work = run.repo_work_dir(task)
        score.cleanup(task, work)
        try:
            score.materialize(task, work)
            run.pin_mtimes(work)
            run.cached_index(task, work)
            for record in runs:
                subprocess.run(["git", "-C", str(work), "checkout", "--", "."], check=True)
                subprocess.run(["git", "-C", str(work), "clean", "-fdq", "-e", ".nexus"],
                               check=True)
                run.pin_mtimes(work)  # the checkout gives new mtimes; the index needs the old
                raw = (RESULTS / "raw" / f"change-safety-mined-{name}"
                       / f"{task_id}-{record['condition']}-{record['rep']}.jsonl")
                spoke = bool(record.get("stop_hook_spoke"))
                events = [json.loads(x) for x in raw.read_text().splitlines() if x.strip()]
                cwd, calls, bash_writes = edits_of(events, spoke)
                failed = apply_edits(work, cwd, calls)
                label = f"{name}/{task_id}/{record['condition']}/{record['rep']}"
                results[label] = {
                    "spoke": spoke, "safe": record["safe"],
                    "missed_sites": record["missed_sites"],
                    "missed_files": record.get("missed_files", []),
                    "tests_failed": record["tests_failed"], "edits": len(calls),
                    "edits_failed": failed, "bash_writes": bash_writes, **check_findings(work),
                }
                high = sum(f["severity"] == "high" for f in results[label]["findings"])
                print(f"{label}: safe={record['safe']} spoke={spoke} edits={len(calls)} "
                      f"failed={failed} bash={bash_writes} high={high}", flush=True)
                out.write_text(json.dumps(results, indent=1))
        finally:
            score.cleanup(task, work)


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("out", type=Path)
    parser.add_argument("sets", nargs="+", help="SET=TASKS.yaml")
    parser.add_argument("--task", action="append", default=[])
    args = parser.parse_args(argv)
    results = json.loads(args.out.read_text()) if args.out.exists() else {}
    for item in args.sets:
        name, _, tasks_file = item.partition("=")
        replay_set(name, Path(tasks_file), results, args.out, set(args.task) or None)
    return 0


if __name__ == "__main__":
    sys.exit(main())
