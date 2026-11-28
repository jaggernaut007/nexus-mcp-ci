"""Recompute the context fields of change-safety records from their raw traces. No model, no tests.

    python -m benchmarks.change_safety.rescore <runs.jsonl> <tasks.yaml> [--raw-dir DIR]

The safe verdict comes from the hidden tests and does not change. Only the fields that the
trace parser gives are rewritten: seen_before_first_edit, edited_files, files_seen_total,
blind_edits and the context_scores block. Use it after a fix to the parser. The records are
rewritten in place; a record with no raw trace is left as it is.
"""

import argparse
import json
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional

from benchmarks import transcript as tx
from benchmarks.change_safety import run, score


def rescore_record(record: Dict[str, Any], task: Dict[str, Any], raw: Path) -> Dict[str, Any]:
    """The record with its context fields recomputed from the raw trace `raw`."""
    trace = tx.parse_lines(raw.read_text().splitlines())
    work = run.repo_work_dir(task)
    seen = score.relative(trace.seen_before_first_edit, work)
    edited = score.relative(trace.edited_files, work)
    out = dict(record)
    out.update(
        seen_before_first_edit=seen, edited_files=edited,
        files_seen_total=len(score.relative(trace.seen_files, work)),
        blind_edits=len(score.blind_edits(trace.file_events, work)),
        **score.context_scores(seen, edited, score.task_context(task)),
    )
    return out


def main(argv: Optional[List[str]] = None) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    p.add_argument("records", type=Path)
    p.add_argument("tasks", type=Path)
    p.add_argument("--raw-dir", type=Path, help="Default: results/raw/<records stem>")
    args = p.parse_args(argv)
    raw_dir = args.raw_dir or run.RESULTS_DIR / "raw" / args.records.stem
    tasks = {t["id"]: t for t in score.load_tasks(args.tasks)}
    rows = [json.loads(line) for line in args.records.read_text().splitlines() if line.strip()]
    done = 0
    for i, row in enumerate(rows):
        task = tasks.get(row["task_id"])
        raw = raw_dir / f"{row['task_id']}-{row['condition']}-{row['rep']}.jsonl"
        if task and score.is_repo_task(task) and raw.is_file():
            rows[i] = rescore_record(row, task, raw)
            done += 1
    args.records.write_text("".join(json.dumps(r) + "\n" for r in rows))
    print(f"rescored {done} of {len(rows)} records in {args.records}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
