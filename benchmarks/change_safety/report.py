"""Report of recorded change-safety runs: python -m benchmarks.change_safety.report <runs.jsonl>

The headline is the cost per safe change (ADR-031): the total cost of all the runs of a
condition, divided by the number of runs that were safe. A condition with no safe run has no
finite cost per safe change ("inf"). The wall time per safe change follows the same rule.

Next to it, the context of the change: the mean share of the gold files that the agent saw
before its first edit (`context_recall`), the share of the files it saw that were gold
(`context_precision`), and the new security findings. A second table gives the same for each
task, so a task where Nexus-MCP does not help shows. A third table tests the hypothesis of the
benchmark: do runs with a high context recall make more safe changes? Nothing is dropped.
"""

import json
import math
import statistics
import sys
from collections import defaultdict
from pathlib import Path
from typing import Any, Dict, List, Optional

from benchmarks.change_safety import score

COLUMNS = ("runs", "safe_rate", "cost_per_safe_usd", "wall_per_safe_s", "missed_site_rate",
           "tests_failed", "security_findings", "blind_edits", "context_recall",
           "context_precision", "median_cost_usd", "median_wall_s", "median_turns")


def load(path: Path) -> List[Dict[str, Any]]:
    rows = []
    for line in Path(path).read_text().splitlines():
        if line.strip():
            rows.append(json.loads(line))
    return rows


def _values(rows: List[Dict[str, Any]], key: str) -> List[float]:
    return [r[key] for r in rows if r.get(key) is not None]


def _median(rows: List[Dict[str, Any]], key: str):
    values = _values(rows, key)
    return statistics.median(values) if values else None


def _mean(rows: List[Dict[str, Any]], key: str):
    values = _values(rows, key)
    return statistics.mean(values) if values else None


def per_safe(rows: List[Dict[str, Any]], key: str) -> Optional[float]:
    """Sum of `key` over all runs / the number of safe runs. inf with no safe run.

    None when no run recorded `key` (a dry record, an old log).
    """
    values = _values(rows, key)
    if not values:
        return None
    safe = sum(1 for r in rows if r.get("safe"))
    return sum(values) / safe if safe else math.inf


def group_stats(rows: List[Dict[str, Any]]) -> Dict[str, Any]:
    stats = score.summarize(rows)
    stats["cost_per_safe_usd"] = per_safe(rows, "total_cost_usd")
    stats["wall_per_safe_s"] = per_safe(rows, "wall_seconds")
    sec = _values(rows, "new_security_findings")
    stats["security_findings"] = sum(sec) if sec else None
    blind = _values(rows, "blind_edits")
    stats["blind_edits"] = sum(blind) if blind else None
    stats["context_recall"] = _mean(rows, "context_recall")
    stats["context_precision"] = _mean(rows, "context_precision")
    stats["median_cost_usd"] = _median(rows, "total_cost_usd")
    stats["median_wall_s"] = _median(rows, "wall_seconds")
    stats["median_turns"] = _median(rows, "num_turns")
    return stats


def point_biserial(rows: List[Dict[str, Any]]) -> Optional[float]:
    """Correlation of `context_recall` with `safe` (1 or 0). None when it is not defined."""
    pairs = [(r["context_recall"], 1.0 if r.get("safe") else 0.0)
             for r in rows if r.get("context_recall") is not None]
    if len(pairs) < 3:
        return None
    xs, ys = zip(*pairs)
    if len(set(xs)) < 2 or len(set(ys)) < 2:
        return None
    return statistics.correlation(xs, ys)


def recall_split(rows: List[Dict[str, Any]]) -> Dict[str, Any]:
    """Safe rate of the runs at or above the median context recall, and of those below it."""
    scored = [r for r in rows if r.get("context_recall") is not None]
    if not scored:
        return {"median_recall": None, "high_runs": 0, "high_safe_rate": None,
                "low_runs": 0, "low_safe_rate": None, "correlation": None}
    cut = statistics.median(r["context_recall"] for r in scored)
    high = [r for r in scored if r["context_recall"] >= cut]
    low = [r for r in scored if r["context_recall"] < cut]

    def rate(group):
        return sum(1 for r in group if r.get("safe")) / len(group) if group else None

    return {"median_recall": cut, "high_runs": len(high), "high_safe_rate": rate(high),
            "low_runs": len(low), "low_safe_rate": rate(low),
            "correlation": point_biserial(scored)}


def _cell(value: Any) -> str:
    if value is None:
        return "-"
    if isinstance(value, float):
        return "inf" if math.isinf(value) else f"{value:.2f}"
    return str(value)


def _table(title: str, groups: Dict[str, List[Dict[str, Any]]]) -> List[str]:
    out = [f"## {title}", "", "| Group | " + " | ".join(COLUMNS) + " |",
           "|---|" + "---|" * len(COLUMNS)]
    for name in sorted(groups):
        stats = group_stats(groups[name])
        out.append(f"| {name} | " + " | ".join(_cell(stats[c]) for c in COLUMNS) + " |")
    return out + [""]


def render(rows: List[Dict[str, Any]]) -> str:
    by_condition: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
    by_task: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
    for row in rows:
        by_condition[row["condition"]].append(row)
        by_task[f"{row['task_id']} / {row['condition']}"].append(row)
    out = ["# Change-safety benchmark", ""]
    out += _table("By condition", by_condition)
    out += _table("By task and condition", by_task)
    split_cols = ("median_recall", "high_runs", "high_safe_rate", "low_runs", "low_safe_rate",
                  "correlation")
    out += ["## Does context recall predict a safe change?", "",
            "| Group | " + " | ".join(split_cols) + " |", "|---|" + "---|" * len(split_cols)]
    for name, group in [("all runs", rows)] + sorted(by_condition.items()):
        split = recall_split(group)
        out.append(f"| {name} | " + " | ".join(_cell(split[c]) for c in split_cols) + " |")
    out.append("")
    return "\n".join(out)


def main(argv: List[str]) -> int:
    if len(argv) != 1:
        print("Usage: python -m benchmarks.change_safety.report <runs.jsonl>", file=sys.stderr)
        return 2
    print(render(load(Path(argv[0]))))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
