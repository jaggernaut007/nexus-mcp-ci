"""Live runner of the change-safety benchmark. It costs money, so it is a dry run by default.

    python -m benchmarks.change_safety.run                       # prints the plan, spends nothing
    python -m benchmarks.change_safety.run --smoke --go          # 1 task x 1 rep, both conditions
    python -m benchmarks.change_safety.run --reps 3 --go         # the full pilot set

Each run: a fresh copy of the project, the agent edits it (Read, Grep, Glob, Edit, Write, and
Bash for the test command only), then `score.score_project` adds the hidden tests, runs them
and checks the sites. Conditions are those of `benchmarks/conditions.py`; the `nexus` condition
gets an index of the copy before the run, outside the measured time. Records go to a JSONL
file; a finished run is skipped when the same command runs again.
"""

import argparse
import json
import os
import shlex
import shutil
import signal
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Any, Dict, List, Optional

from benchmarks import conditions as cond
from benchmarks import runner
from benchmarks import transcript as tx
from benchmarks.change_safety import score

RESULTS_DIR = Path(__file__).resolve().parent.parent / "results"
DEFAULT_OUT = RESULTS_DIR / "change-safety.jsonl"
INDEX_CACHE_DIR = RESULTS_DIR / "index-cache"
PINNED_MTIME = 1_700_000_000.0  # any fixed time: the same in the index and the work tree
CHANGE_TOOLS = "Read,Grep,Glob,Edit,Write,Bash"
CHANGE_DISALLOWED = "NotebookEdit,WebFetch,WebSearch,Task"
DEFAULT_BUDGET_USD = 1.50
DEFAULT_TIMEOUT_S = 600
SMOKE_TASKS = 1
INDEX_TIMEOUT_S = 3600  # a Django work tree takes many minutes on the CPU ONNX model


def bash_pattern(test_command: str) -> str:
    """The `--allowedTools` rule that lets the agent run its test command and nothing else."""
    words = shlex.split(test_command)
    head = words[:3] if words[:2] in (["python", "-m"], ["python3", "-m"]) else words[:2]
    return f"Bash({' '.join(head)}:*)"


def allowed_tools(task: Dict[str, Any]) -> str:
    return ",".join([
        "Read", "Grep", "Glob", "Edit", "Write", "ToolSearch", bash_pattern(task["test_command"]),
        "mcp__nexus-mcp__*", "mcp__plugin_nexus-mcp_nexus-mcp__*",
    ])


def task_prompt(task: Dict[str, Any]) -> str:
    """The task prompt and the run rules. The Bash rule (`bash_pattern`) allows only commands that
    start with the test command: a script, heredoc or pipe is refused, so the prompt says so."""
    return (
        task["prompt"].strip()
        + "\n\nMake the change with the file edit tools in the current folder. Run "
        + f"`{task['test_command']}` before you finish. Bash runs only commands that start with "
        + "that command; you can add test names to it, but a script, a heredoc or a pipe is "
        + "refused. End with one sentence that says what you changed."
    )


# The first words of the hook's block text (`check.hook_reason`): a count of them in the
# stream says how often the hook spoke to the agent.
HOOK_MARKER = "nexus-mcp-ci check: your change leaves"
# The first words of the edit-context note (`context_hook.MARKER`, ADR-032 step 2).
EDIT_HOOK_MARKER = "nexus-mcp-ci context:"


def hook_settings(nexus_bin: Path, stop: bool = True, edit: bool = False) -> str:
    """The `--settings` JSON that gives a run the `Stop` hook (ADR-027) and, with `edit`, the
    `PreToolUse` edit-context hook (ADR-032 step 2).

    The `Stop` command is the one of `plugin/hooks/hooks.json`, with the `nexus-mcp-ci` of this
    checkout in place of the pinned `uvx` release, so the measured hook is the code under test.
    """
    exe = shlex.quote(str(nexus_bin))
    hooks: Dict[str, Any] = {}
    if stop:
        command = f"{exe} check --hook 2>/dev/null || true"
        hooks["Stop"] = [{"hooks": [{"type": "command", "command": command, "timeout": 60}]}]
    if edit:
        command = f"{exe} context --hook 2>/dev/null || true"
        hooks["PreToolUse"] = [{
            "matcher": "Edit|MultiEdit",
            "hooks": [{"type": "command", "command": command, "timeout": 30}],
        }]
    return json.dumps({"hooks": hooks})


def edit_hook_notes(work: Path, on: bool) -> Dict[str, Any]:
    """The notes that the edit-context hook gave in a run, from its state next to the index.

    Claude Code does not write `additionalContext` to the stream, so the state file is the
    record. Empty for a run without the hook."""
    if not on:
        return {}
    from nexus_mcp.evaluate import context_hook

    notes = context_hook.read_state(work / ".nexus")["notes"]
    return {
        "edit_hook_spoke": len(notes),
        "edit_hook_chars": sum(n.get("chars", 0) for n in notes),
        "edit_hook_files": [n.get("file") for n in notes],
    }


def stop_hook_settings(nexus_bin: Path) -> str:
    """The `--settings` JSON with the `Stop` hook only."""
    return hook_settings(nexus_bin, stop=True)


def build_command(
    task: Dict[str, Any], condition: str, model: str, config_dir: Path,
    effort: Optional[str] = None, budget: float = DEFAULT_BUDGET_USD,
    stop_hook: bool = False, edit_hook: bool = False,
) -> Dict[str, Any]:
    """The (argv, env, isolation_mode) of one run. Pure: nothing is started.

    `stop_hook` adds the plugin's `Stop` hook and `edit_hook` the edit-context hook to a
    `nexus` run; a `baseline` run never has them.
    """
    built = cond.build_run(
        condition, task_prompt(task), model, budget, config_dir,
        builtin_tools=CHANGE_TOOLS, effort=effort,
        allowed_tools=allowed_tools(task), disallowed_tools=CHANGE_DISALLOWED,
    )
    if (stop_hook or edit_hook) and cond.split_condition(condition)[0] == "nexus":
        argv = built["argv"]
        at = argv.index("--")  # the prompt follows `--`
        nexus_bin = Path(sys.executable).with_name("nexus-mcp-ci")
        settings = hook_settings(nexus_bin, stop=stop_hook, edit=edit_hook)
        built["argv"] = argv[:at] + ["--settings", settings] + argv[at:]
    return built


def agent_env(task: Dict[str, Any], env: Dict[str, str], project: Path) -> Dict[str, str]:
    """The environment of the agent: its `python` is the interpreter of the task tests.

    A mined task tests with its own venv (`test_python`) and `test_env`, so the agent runs
    the same tests as the scorer. A pilot task changes nothing.
    """
    if not task.get("test_python") and not task.get("test_env"):
        return env
    env = dict(env)
    if task.get("test_python"):
        bin_dir = score.resolve_python(task["test_python"]).parent
        env["PATH"] = f"{bin_dir}{os.pathsep}{env.get('PATH', os.environ.get('PATH', ''))}"
    for key, value in (task.get("test_env") or {}).items():
        env[key] = str(value).replace("{project}", str(project))
    return env


def index_copy(project: Path) -> None:
    """Index the copy before a `nexus` run, so the agent does not pay for it."""
    env = {**os.environ, "NEXUS_EMBEDDING_DEVICE": cond.BENCH_EMBEDDING_DEVICE,
           "NEXUS_AUTO_WATCH": "false"}
    env.pop("NEXUS_STORAGE_DIR", None)
    subprocess.run(
        [sys.executable, "-c", "from nexus_mcp.server import main; main()", "index", str(project)],
        env=env, check=True, capture_output=True, timeout=INDEX_TIMEOUT_S,
    )


def repo_work_dir(task: Dict[str, Any]) -> Path:
    """The fixed folder of a repo task. The index stores absolute paths, so a cached index
    fits only the same folder."""
    return Path(tempfile.gettempdir()) / f"nexus-change-{task['id']}"


def pin_mtimes(project: Path, stamp: float = PINNED_MTIME) -> None:
    """Give every file of the work tree the same mtime.

    The index finds changed files by mtime. A new checkout gets new mtimes, so without this
    a cached index would see every file as changed and reindex all of it in the background.
    """
    for path in project.rglob("*"):
        if path.is_file() and not path.is_symlink() and ".git" not in path.parts \
                and ".nexus" not in path.parts:
            os.utime(path, (stamp, stamp))


def cached_index(task: Dict[str, Any], work: Path) -> None:
    """Copy the cached index of a repo task into `work`, or build it and cache it.

    A Django work tree takes about 23 minutes to index on the CPU, so each task is indexed
    once. The cache key is the task id: one base commit, one folder, pinned mtimes.
    """
    cache = INDEX_CACHE_DIR / task["id"] / ".nexus"
    if cache.is_dir():
        shutil.copytree(cache, work / ".nexus")
        return
    index_copy(work)
    shutil.copytree(work / ".nexus", cache)


def run_once(
    task: Dict[str, Any], condition: str, rep: int, model: str, config_dir: Path,
    effort: Optional[str], budget: float, timeout_s: int, version: str,
    raw_dir: Optional[Path] = None, stop_hook: bool = False, edit_hook: bool = False,
) -> Dict[str, Any]:
    """One agent run on a fresh copy of the project, scored. Raises on a usage limit.

    `raw_dir`, when given, receives the raw stream-json of the run (as `runner.run_task`).
    """
    base = cond.split_condition(condition)[0]
    if score.is_repo_task(task):
        work = repo_work_dir(task)
        score.cleanup(task, work)
    else:
        work = Path(tempfile.mkdtemp(prefix=f"nexus-change-{task['id']}-"))
    try:
        score.materialize(task, work)
        if score.is_repo_task(task):
            pin_mtimes(work)
        if base != "baseline":
            if score.is_repo_task(task):
                cached_index(task, work)
            else:
                index_copy(work)
        built = build_command(
            task, condition, model, config_dir, effort, budget, stop_hook, edit_hook
        )
        built["env"] = agent_env(task, built["env"], work)
        started = time.time()
        proc = subprocess.Popen(
            built["argv"], cwd=str(work), env=built["env"], stdout=subprocess.PIPE,
            stderr=subprocess.PIPE, text=True, start_new_session=True,
        )
        try:
            stdout, _ = proc.communicate(timeout=timeout_s)
            timed_out = False
        except subprocess.TimeoutExpired:
            timed_out = True
            try:
                os.killpg(os.getpgid(proc.pid), signal.SIGKILL)
            except ProcessLookupError:
                pass
            stdout, _ = proc.communicate()
        wall_s = time.time() - started
        if raw_dir is not None:
            raw_dir.mkdir(parents=True, exist_ok=True)
            (raw_dir / f"{task['id']}-{condition}-{rep}.jsonl").write_text(stdout)
        failed = runner.failed_mcp_servers(stdout.splitlines()) if base != "baseline" else []
        if failed:
            raise runner.McpServerFailed(
                f"MCP server {', '.join(failed)} did not start for {condition}. "
                "Put the nexus-mcp-ci of this checkout on PATH."
            )
        trace = tx.parse_lines(stdout.splitlines())
        if trace.is_error and any(
            m in (trace.final_answer or "").lower() for m in runner.USAGE_LIMIT_MARKERS
        ):
            raise runner.UsageLimitReached(trace.final_answer)
        notes = edit_hook_notes(work, edit_hook and base == "nexus")  # before the index goes
        shutil.rmtree(work / ".nexus", ignore_errors=True)
        seen = score.relative(trace.seen_before_first_edit, work)
        edited = score.relative(trace.edited_files, work)
        result = score.score_project(work, task, seen=seen, edited=edited)
    finally:
        score.cleanup(task, work)
    return {
        "seen_before_first_edit": seen, "edited_files": edited,
        "files_seen_total": len(score.relative(trace.seen_files, work)),
        "blind_edits": len(score.blind_edits(trace.file_events, work)),
        **result,
        "kind": task["kind"], "language": task["language"], "condition": condition,
        "rep": rep, "model": model, "effort": effort, "claude_version": version,
        "isolation_mode": built["isolation_mode"], "timed_out": timed_out,
        "stop_hook": stop_hook and base == "nexus",
        "stop_hook_spoke": stdout.count(HOOK_MARKER),
        "edit_hook": edit_hook and base == "nexus",
        **notes,
        "wall_seconds": round(wall_s, 2), "tool_call_counts": trace.tool_call_counts,
        "total_tokens": trace.total_tokens, "fresh_tokens": trace.fresh_tokens,
        "total_cost_usd": trace.total_cost_usd, "num_turns": trace.num_turns,
        "is_error": trace.is_error, "final_answer": trace.final_answer,
    }


def plan(tasks: List[Dict[str, Any]], conditions: List[str], reps: int) -> List[tuple]:
    return runner.run_order(tasks, conditions, reps)


def main(argv: Optional[List[str]] = None) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    p.add_argument("--tasks", help="Comma-separated task ids (default: all)")
    p.add_argument("--tasks-file", type=Path, default=score.TASKS_FILE,
                   help="A task file: tasks.yaml (the pilot) or a mined file (mine.py)")
    p.add_argument("--conditions", default="baseline,nexus")
    p.add_argument("--reps", type=int, default=3)
    p.add_argument("--model", default=runner.DEFAULT_MODEL)
    p.add_argument("--effort", default=cond.DEFAULT_EFFORT)
    p.add_argument("--budget", type=float, default=DEFAULT_BUDGET_USD, help="Max USD per run")
    p.add_argument("--timeout", type=int, default=DEFAULT_TIMEOUT_S)
    p.add_argument("--out", type=Path, default=DEFAULT_OUT)
    p.add_argument("--smoke", action="store_true", help="One task, one rep")
    p.add_argument("--go", action="store_true", help="Spend money: really run the plan")
    p.add_argument("--save-raw", action="store_true",
                   help="Keep the raw stream-json of each run under results/raw/<out stem>/")
    p.add_argument("--stop-hook", action="store_true",
                   help="Give the nexus condition the plugin's Stop hook (ADR-032 step 1)")
    p.add_argument("--edit-hook", action="store_true",
                   help="Give the nexus condition the edit-context hook (ADR-032 step 2)")
    p.add_argument("--max-total-usd", type=float, default=None,
                   help="Stop before a run when the recorded cost of this command reaches this")
    args = p.parse_args(argv)

    tasks = score.load_tasks(args.tasks_file)
    todo_prompts = [t["id"] for t in tasks if str(t["prompt"]).strip().startswith("TODO")]
    if todo_prompts and args.go:
        raise SystemExit(f"Write the prompt of these tasks first: {', '.join(todo_prompts)}")
    unreviewed = [t["id"] for t in tasks if t.get("prompt_reviewed") is False]
    if unreviewed and args.go:
        raise SystemExit("A person must review these prompts and set prompt_reviewed: true: "
                         + ", ".join(unreviewed))
    if args.tasks:
        wanted = set(args.tasks.split(","))
        tasks = [t for t in tasks if t["id"] in wanted]
    if args.smoke:
        tasks, args.reps = tasks[:SMOKE_TASKS], 1
    conditions = args.conditions.split(",")
    for name in conditions:
        if cond.split_condition(name)[0] not in cond.KNOWN_CONDITIONS:
            raise SystemExit(f"Unknown condition {name!r}")
    runs = plan(tasks, conditions, args.reps)
    done = runner.done_keys(args.out, args.model, args.effort)
    todo = [(t, c, r) for t, c, r in runs if (t["id"], c, r) not in done]
    print(f"{len(todo)} runs to do ({len(runs) - len(todo)} already done), "
          f"at most ${len(todo) * args.budget:.2f} (budget {args.budget} each).")
    for task, name, rep in todo:
        print(f"  {task['id']:28} {name:10} rep {rep}")
    if not args.go:
        print("Dry run. Add --go to spend money.")
        return 0

    config_dir = runner.BENCH_DIR / ".claude-bench"
    runner.require_login(config_dir)
    version = runner.claude_version()
    raw_dir = RESULTS_DIR / "raw" / args.out.stem if args.save_raw else None
    spent = 0.0
    for task, name, rep in todo:
        if args.max_total_usd is not None and spent >= args.max_total_usd:
            print(f"Cost cap reached: ${spent:.2f} of ${args.max_total_usd:.2f}.", file=sys.stderr)
            return 5
        try:
            record = run_once(
                task, name, rep, args.model, config_dir, args.effort, args.budget,
                args.timeout, version, raw_dir=raw_dir, stop_hook=args.stop_hook,
                edit_hook=args.edit_hook,
            )
        except runner.UsageLimitReached:
            print("Usage limit reached. Run the same command later.", file=sys.stderr)
            return 3
        except runner.McpServerFailed as exc:
            print(str(exc), file=sys.stderr)
            return 4
        runner.write_record(record, args.out)
        spent += record.get("total_cost_usd") or 0.0
        print(f"{task['id']} {name} rep {rep}: safe={record['safe']} "
              f"missed={record['missed_sites']}/{record['sites_total']} "
              f"failed={record['tests_failed']} sec={record['new_security_findings']} "
              f"recall={record.get('context_recall')} ${record['total_cost_usd']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
