"""Pure parser: `claude -p --output-format stream-json` event stream -> RunTrace.

No I/O here — runner.py feeds this an iterator of parsed JSON dicts (one per
stdout line). Tolerant of unknown/missing fields since the CLI's stream-json
schema is not a hard public contract; unknown event types are ignored rather
than raising, and malformed tool_result payloads degrade to "no files found"
instead of crashing the run.
"""

import json
import re
from dataclasses import dataclass, field
from typing import Any, Dict, Iterable, List, Optional, Set, Tuple

CHARS_PER_TOKEN = 4  # matches nexus_mcp.formatting.token_budget.TokenBudget

READ_TOOL = "Read"
SEARCH_TOOLS = ("Grep", "Glob")
EDIT_TOOLS = ("Edit", "Write", "MultiEdit")
MCP_TOOL_PREFIX = "mcp__"

# Keys whose value names a file. `search` gives filepath and absolute_path for one file (one
# is taken); `find_symbol` and `graph` give `file`.
_FILEPATH_KEYS = ("filepath", "file", "file_path", "absolute_path")
# One path at the start of a Grep or Glob result line: `path`, `path:12:text` or `path-12-text`.
_NO_MATCH = re.compile(r"^(no matches|no files found|found 0 )", re.I)
_RESULT_PATH = re.compile(
    r"^((?:/|\./)?[\w.@+\-]+(?:/[\w.@+\-]+)*\.[A-Za-z0-9]+)(?=$|:\d+[:-]|-\d+-)"
)


@dataclass
class ToolCall:
    id: str
    name: str
    input: Dict[str, Any] = field(default_factory=dict)


@dataclass
class RunTrace:
    tool_calls: List[ToolCall] = field(default_factory=list)
    read_files: List[str] = field(default_factory=list)
    nexus_result_files: List[str] = field(default_factory=list)
    # Paths in the results of Grep and Glob.
    grep_result_files: List[str] = field(default_factory=list)
    # ("seen" | "edit", path) in stream order. A Read path, a file in a Nexus result or in a
    # Grep or Glob result is "seen"; the `file_path` of Edit, Write or MultiEdit is "edit".
    file_events: List[Tuple[str, str]] = field(default_factory=list)
    # tool_use_id -> the one file that a Grep searched (`path` names a file, not a folder).
    # Its result lines carry no path, so a hit there marks that file as seen.
    grep_file_targets: Dict[str, str] = field(default_factory=dict)
    search_call_count: int = 0
    retrieval_tokens_est: int = 0
    # Estimated tokens of tool results, per tool name: which output costs the most.
    result_tokens_by_tool: Dict[str, int] = field(default_factory=dict)
    usage: Dict[str, int] = field(default_factory=dict)
    total_cost_usd: Optional[float] = None
    num_turns: Optional[int] = None
    duration_ms: Optional[int] = None
    final_answer: str = ""
    is_error: bool = False
    result_subtype: Optional[str] = None
    has_result_event: bool = False
    mcp_servers: List[Dict[str, Any]] = field(default_factory=list)
    init_event: Dict[str, Any] = field(default_factory=dict)
    permission_denials: List[Any] = field(default_factory=list)
    parse_errors: int = 0

    @property
    def tool_call_counts(self) -> Dict[str, int]:
        counts: Dict[str, int] = {}
        for call in self.tool_calls:
            counts[call.name] = counts.get(call.name, 0) + 1
        return counts

    @property
    def files_read_baseline(self) -> List[str]:
        """Distinct files read via the built-in Read tool."""
        return sorted(set(self.read_files))

    @property
    def files_surfaced_nexus(self) -> List[str]:
        """Distinct files surfaced to the model: Read + content-bearing nexus results."""
        return sorted(set(self.read_files) | set(self.nexus_result_files))

    @property
    def edited_files(self) -> List[str]:
        """Distinct files that Edit, Write or MultiEdit changed, in first-edit order."""
        return list(dict.fromkeys(p for kind, p in self.file_events if kind == "edit"))

    @property
    def seen_files(self) -> List[str]:
        """Distinct files the model saw in the whole run, in first-seen order."""
        return list(dict.fromkeys(p for kind, p in self.file_events if kind == "seen"))

    @property
    def seen_before_first_edit(self) -> List[str]:
        """Distinct files seen before the first edit: the context of the change.

        A run with no edit gives every seen file.
        """
        out: List[str] = []
        for kind, path in self.file_events:
            if kind == "edit":
                break
            out.append(path)
        return list(dict.fromkeys(out))

    @property
    def total_tokens(self) -> Optional[int]:
        """Cumulative tokens-to-answer, or None if the run had no result event.

        The final `result` event is the only event carrying *cumulative* usage;
        assistant-event usage is per-turn. On a crashed or timed-out run there is
        no result event, so a total computed from the last assistant turn would
        silently undercount. Return None in that case rather than a wrong number
        — the report's median() drops None, keeping incomplete runs out of the
        published token figures.
        """
        if not self.has_result_event:
            return None
        return (
            self.usage.get("input_tokens", 0)
            + self.usage.get("cache_creation_input_tokens", 0)
            + self.usage.get("cache_read_input_tokens", 0)
            + self.usage.get("output_tokens", 0)
        )

    @property
    def fresh_tokens(self) -> Optional[int]:
        """Tokens excluding cache reads, or None if the run had no result event.

        See total_tokens for why an absent result event yields None.
        """
        if not self.has_result_event:
            return None
        return (
            self.usage.get("input_tokens", 0)
            + self.usage.get("cache_creation_input_tokens", 0)
            + self.usage.get("output_tokens", 0)
        )


def _extract_filepaths(obj: Any, out: Set[str]) -> None:
    """Recursively collect one path per dict that names a file.

    Nexus result entries carry both `filepath` (relative) and
    `absolute_path` (absolute) for the *same* file — only one is taken per
    dict (filepath preferred) so the same file isn't double-counted as two
    distinct "surfaced files".
    """
    if isinstance(obj, dict):
        for key in _FILEPATH_KEYS:
            value = obj.get(key)
            if isinstance(value, str) and value and _RESULT_PATH.match(value):
                out.add(value)
                break
        for key, value in obj.items():
            # `graph` and `find_symbol` key their caller, callee, reference and test maps by
            # file path: {"django/core/signing.py": ["base64_hmac:99"]}.
            if isinstance(key, str) and "/" in key and _RESULT_PATH.fullmatch(key):
                out.add(key)
            _extract_filepaths(value, out)
    elif isinstance(obj, list):
        for item in obj:
            _extract_filepaths(item, out)


def _tool_result_text(content: Any) -> str:
    """Normalize a tool_result's `content` field (str or content-block list) to text."""
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts = []
        for block in content:
            if isinstance(block, dict) and block.get("type") == "text":
                parts.append(block.get("text", ""))
        return "\n".join(parts)
    return ""


def result_paths(text: str) -> List[str]:
    """Distinct paths at the start of the lines of a Grep or Glob result, in order."""
    out = []
    for line in text.splitlines():
        match = _RESULT_PATH.match(line.strip())
        if match:
            out.append(match.group(1))
    return list(dict.fromkeys(out))


def _handle_tool_result(text: str, tool_name: Optional[str], trace: RunTrace) -> None:
    tokens = len(text) // CHARS_PER_TOKEN
    trace.retrieval_tokens_est += tokens
    key = tool_name or "unknown"
    trace.result_tokens_by_tool[key] = trace.result_tokens_by_tool.get(key, 0) + tokens
    if tool_name in SEARCH_TOOLS:
        found = result_paths(text)
        trace.grep_result_files.extend(found)
        trace.file_events.extend(("seen", p) for p in found)
        return
    if not tool_name or not tool_name.startswith(MCP_TOOL_PREFIX):
        return
    try:
        parsed = json.loads(text)
    except (json.JSONDecodeError, TypeError):
        return
    paths: Set[str] = set()
    _extract_filepaths(parsed, paths)
    trace.nexus_result_files.extend(paths)
    trace.file_events.extend(("seen", p) for p in sorted(paths))


def _handle_assistant_event(
    event: Dict[str, Any], trace: RunTrace, pending: Dict[str, str]
) -> None:
    message = event.get("message", {})
    usage = message.get("usage")
    if isinstance(usage, dict):
        trace.usage = usage

    for block in message.get("content", []) or []:
        if not isinstance(block, dict) or block.get("type") != "tool_use":
            continue
        name = block.get("name", "")
        call_id = block.get("id", "")
        tool_input = block.get("input", {}) or {}
        trace.tool_calls.append(ToolCall(id=call_id, name=name, input=tool_input))
        if call_id:
            pending[call_id] = name

        if name == READ_TOOL:
            path = tool_input.get("file_path")
            if isinstance(path, str) and path:
                trace.read_files.append(path)
                trace.file_events.append(("seen", path))
        elif name in SEARCH_TOOLS:
            trace.search_call_count += 1
            target = tool_input.get("path")
            if name == "Grep" and isinstance(target, str) and _RESULT_PATH.match(target):
                trace.grep_file_targets[call_id] = target
        elif name in EDIT_TOOLS:
            path = tool_input.get("file_path")
            if isinstance(path, str) and path:
                trace.file_events.append(("edit", path))


def _handle_user_event(event: Dict[str, Any], trace: RunTrace, pending: Dict[str, str]) -> None:
    message = event.get("message", {})
    for block in message.get("content", []) or []:
        if not isinstance(block, dict) or block.get("type") != "tool_result":
            continue
        tool_use_id = block.get("tool_use_id", "")
        tool_name = pending.get(tool_use_id)
        text = _tool_result_text(block.get("content"))
        _handle_tool_result(text, tool_name, trace)
        target = trace.grep_file_targets.get(tool_use_id)
        if target and text.strip() and not _NO_MATCH.match(text.strip()):
            trace.grep_result_files.append(target)
            trace.file_events.append(("seen", target))


def _handle_result_event(event: Dict[str, Any], trace: RunTrace) -> None:
    trace.has_result_event = True
    trace.result_subtype = event.get("subtype")
    trace.is_error = bool(event.get("is_error", False))
    trace.num_turns = event.get("num_turns")
    trace.duration_ms = event.get("duration_ms")
    trace.total_cost_usd = event.get("total_cost_usd")
    trace.final_answer = event.get("result", "") or ""
    denials = event.get("permission_denials")
    if isinstance(denials, list):
        trace.permission_denials = denials
    usage = event.get("usage")
    if isinstance(usage, dict):
        trace.usage = usage


def _handle_system_event(event: Dict[str, Any], trace: RunTrace) -> None:
    if event.get("subtype") == "init":
        trace.init_event = event
        servers = event.get("mcp_servers")
        if isinstance(servers, list):
            trace.mcp_servers = servers


def parse_stream(events: Iterable[Dict[str, Any]]) -> RunTrace:
    """Parse a sequence of stream-json events into a RunTrace.

    `events` must already be JSON-decoded dicts (see parse_lines for raw text).
    """
    trace = RunTrace()
    pending: Dict[str, str] = {}  # tool_use_id -> tool name

    for event in events:
        if not isinstance(event, dict):
            trace.parse_errors += 1
            continue
        event_type = event.get("type")
        try:
            if event_type == "assistant":
                _handle_assistant_event(event, trace, pending)
            elif event_type == "user":
                _handle_user_event(event, trace, pending)
            elif event_type == "result":
                _handle_result_event(event, trace)
            elif event_type == "system":
                _handle_system_event(event, trace)
            # unknown event types are ignored, not an error
        except (KeyError, TypeError, AttributeError):
            trace.parse_errors += 1

    return trace


def parse_lines(lines: Iterable[str]) -> RunTrace:
    """Parse raw stdout lines (one JSON object per line) into a RunTrace.

    Blank lines are skipped silently. Lines that fail to JSON-decode are
    counted in `parse_errors` rather than raising — a single malformed line
    should not lose the rest of a run's data.
    """
    events: List[Dict[str, Any]] = []
    decode_errors = 0
    for line in lines:
        stripped = line.strip()
        if not stripped:
            continue
        try:
            events.append(json.loads(stripped))
        except json.JSONDecodeError:
            decode_errors += 1

    trace = parse_stream(events)
    trace.parse_errors += decode_errors
    return trace
