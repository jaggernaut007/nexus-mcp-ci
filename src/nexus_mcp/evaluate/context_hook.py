"""Edit context: what depends on the code that an agent is about to edit (ADR-032 step 2).

`nexus-mcp-ci context --hook` runs as a Claude Code `PreToolUse` hook on `Edit` and
`MultiEdit`. On the first edit of each source file in a session it finds the functions and
classes that hold the text to replace, and gives the agent a short note with the call:

- the callers in other files, by file;
- the overrides in subclasses, and the same method in the related classes (the farthest
  base class that defines it, and every subclass of that class);
- the test files that name the symbol.

The note goes to the model as `additionalContext`; the edit runs as before. It needs no
embedding model: only the stored graph and a text search. The agent did not call `graph`
before it edited on the hard tasks (ADR-032), so the answer comes to it instead.

Silent, exit 0, when: `NEXUS_HOOK=off`, the tool is not an edit, the file is new, a test
file or not a source file, there is no index, the text to replace is not in the file,
nothing depends on it, or the file already had a note in this session.
"""

import json
import logging
import os
from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Sequence, Set, Tuple

from nexus_mcp.core.graph_models import NodeType, UniversalNode, is_module_body
from nexus_mcp.core.keys import relative_path
from nexus_mcp.engines.fusion import is_test_path

logger = logging.getLogger(__name__)

MARKER = "nexus-mcp-ci context:"
EDIT_TOOLS = ("Edit", "MultiEdit")
MAX_SYMBOLS = 3
MAX_FILES = 8  # files listed for callers, and for the method family
MAX_NAMES_PER_FILE = 3
MAX_TEST_FILES = 3
MAX_COMMON_TEST_FILES = 10  # a name in more test files than this gets no test list
MAX_CHARS = 900
MIN_TEST_NAME = 4
SEEN_FILE = "context-hook-seen.json"


@dataclass
class SymbolContext:
    """What depends on one symbol that the edit touches."""

    label: str  # `Class.method` or `name`
    callers: Dict[str, List[str]] = field(default_factory=dict)  # file -> caller names
    family: Dict[str, int] = field(default_factory=dict)  # file -> methods of the family
    family_root: str = ""
    subclasses: Dict[str, List[str]] = field(default_factory=dict)  # file -> class names
    tests: List[str] = field(default_factory=list)

    def empty(self) -> bool:
        return not (self.callers or self.family or self.subclasses or self.tests)


# --- the graph ---------------------------------------------------------------------


def _file_nodes(graph: Any, abs_path: str) -> List[UniversalNode]:
    from nexus_mcp.evaluate.check import _file_nodes as nodes_of

    return nodes_of(graph, abs_path)


def edited_lines(text: str, old_strings: Iterable[str]) -> List[int]:
    """The 1-based lines of `text` that the first match of each `old_string` covers."""
    lines: List[int] = []
    for old in old_strings:
        if not old:
            continue
        at = text.find(old)
        if at < 0:
            continue
        first = text.count("\n", 0, at) + 1
        lines.extend(range(first, first + old.count("\n") + 1))
    return sorted(set(lines))


def touched_symbols(graph: Any, abs_path: str, lines: Sequence[int]) -> List[UniversalNode]:
    """The innermost function or class of each edited line, in line order, no module body."""
    from nexus_mcp.evaluate.check import innermost

    nodes = _file_nodes(graph, abs_path)
    found: Dict[str, UniversalNode] = {}
    for line in lines:
        node = innermost(nodes, line)
        if node is not None and not is_module_body(node):
            found.setdefault(node.id, node)
    return sorted(found.values(), key=lambda n: n.location.start_line)[:MAX_SYMBOLS]


def _class_index(graph: Any) -> Dict[str, List[UniversalNode]]:
    """Base class name -> the classes that name it as a base."""
    children: Dict[str, List[UniversalNode]] = defaultdict(list)
    for node in graph.nodes.values():
        if node.node_type == NodeType.CLASS:
            for base in node.metadata.get("bases", ()):
                children[base].append(node)
    return children


def _subclasses(children: Dict[str, List[UniversalNode]], name: str) -> List[UniversalNode]:
    out: List[UniversalNode] = []
    seen: Set[str] = {name}
    todo = [name]
    while todo:
        for child in children.get(todo.pop(), ()):
            if child.name not in seen:
                seen.add(child.name)
                out.append(child)
                todo.append(child.name)
    return out


def _by_file(nodes: Iterable[UniversalNode], root: str) -> Dict[str, List[str]]:
    grouped: Dict[str, List[str]] = defaultdict(list)
    for node in sorted(nodes, key=lambda n: (n.location.file_path, n.location.start_line)):
        rel = relative_path(node.location.file_path, root)
        label = node.metadata.get("parent_class")
        name = f"{label}.{node.name}" if label else node.name
        if name not in grouped[rel]:
            grouped[rel].append(name)
    return dict(grouped)


def symbol_context(
    graph: Any, node: UniversalNode, root: str,
    children: Optional[Dict[str, List[UniversalNode]]] = None,
) -> SymbolContext:
    """Callers in other files, the method family or the subclasses of one symbol."""
    from nexus_mcp.evaluate.check import _ancestors

    owner = node.metadata.get("parent_class")
    ctx = SymbolContext(label=f"{owner}.{node.name}" if owner else node.name)
    here = node.location.file_path
    callers = [
        c for c in graph.get_callers(node.id)
        if c.location.file_path != here and not is_test_path(c.location.file_path)
    ]
    ctx.callers = _by_file(callers, root)
    children = children if children is not None else _class_index(graph)
    if node.node_type == NodeType.CLASS:
        subs = [s for s in _subclasses(children, node.name)
                if not is_test_path(s.location.file_path)]
        ctx.subclasses = _by_file(subs, root)
    elif owner:
        same = [
            n for n in graph.find_nodes_by_name(node.name, exact=True)
            if n.id != node.id and n.node_type == NodeType.FUNCTION
            and n.metadata.get("parent_class") and not is_test_path(n.location.file_path)
        ]
        if same:
            owners = {n.metadata["parent_class"] for n in same}
            root_class = owner
            for base in _ancestors(graph, owner):
                if base in owners:
                    root_class = base
            related = {owner, root_class} | {c.name for c in _subclasses(children, root_class)}
            members = [n for n in same if n.metadata["parent_class"] in related]
            counts: Dict[str, int] = defaultdict(int)
            for n in members:
                counts[relative_path(n.location.file_path, root)] += 1
            ctx.family = dict(sorted(counts.items()))
            ctx.family_root = root_class
    return ctx


def test_files_naming(project: Path, name: str) -> List[str]:
    """Up to `MAX_TEST_FILES` test files that name `name` as a whole word."""
    from nexus_mcp.indexing.call_resolver import COMMON_METHOD_NAMES

    if len(name) < MIN_TEST_NAME or name in COMMON_METHOD_NAMES or name.startswith("__"):
        return []
    try:
        from nexus_mcp.engines.live_grep import LiveGrepEngine

        found = LiveGrepEngine(str(project)).references(name, max_lines=40) or {}
    except Exception:  # noqa: BLE001 - a test list is a bonus
        return []
    paths = [p[2:] if p.startswith("./") else p for p in (found.get("test_files") or {})]
    total = len(paths) + (found.get("test_files_not_listed") or {}).get("files", 0)
    if total > MAX_COMMON_TEST_FILES:
        return []  # a name in this many test files (`Flask`) says nothing about this edit
    return sorted(paths)[:MAX_TEST_FILES]


# --- the note ----------------------------------------------------------------------


def _files_text(files: Dict[str, Any], show_names: bool) -> str:
    items = list(files.items())
    parts = []
    for path, value in items[:MAX_FILES]:
        if show_names:
            names = value[:MAX_NAMES_PER_FILE]
            more = len(value) - len(names)
            parts.append(f"{path} ({', '.join(names)}{f' +{more}' if more > 0 else ''})")
        else:
            parts.append(f"{path} ({value})" if value > 1 else path)
    rest = len(items) - MAX_FILES
    return ", ".join(parts) + (f", and {rest} more files" if rest > 0 else "")


def render_note(rel_file: str, contexts: Sequence[SymbolContext]) -> Optional[str]:
    """The note for one file, or None when nothing depends on what the edit touches."""
    lines: List[str] = []
    for ctx in contexts:
        if ctx.empty():
            continue
        parts = []
        if ctx.callers:
            parts.append(f"called from {_files_text(ctx.callers, True)}")
        if ctx.family:
            parts.append(
                f"also defined in the classes related to `{ctx.family_root}`: "
                f"{_files_text(ctx.family, False)}"
            )
        if ctx.subclasses:
            parts.append(f"subclassed in {_files_text(ctx.subclasses, True)}")
        if ctx.tests:
            parts.append(f"named in the tests {', '.join(ctx.tests)}")
        lines.append(f"- `{ctx.label}`: " + "; ".join(parts))
    if not lines:
        return None
    head = f"{MARKER} code that depends on what you edit in {rel_file}:"
    tail = "Update the ones that your change needs. This note comes once for each file."
    text = "\n".join([head, *lines, tail])
    if len(text) > MAX_CHARS:
        keep = MAX_CHARS - len(tail) - 6
        text = text[:keep].rsplit("\n", 1)[0] + "\n- ...\n" + tail
    return text


# --- the hook ----------------------------------------------------------------------


def read_state(store: Path, session: Optional[str] = None) -> Dict[str, Any]:
    """The hook state next to the index: the files of the last session, and the notes given
    in it (`notes`: file and length). A new `session` starts an empty state.

    Claude Code does not write a hook's `additionalContext` to the stream-json, so the
    benchmark reads the notes from here."""
    try:
        data = json.loads((Path(store) / SEEN_FILE).read_text())
    except (OSError, ValueError):
        data = {}
    if not isinstance(data, dict) or (session is not None and data.get("session") != session):
        data = {"session": session, "files": [], "notes": []}
    data.setdefault("files", [])
    data.setdefault("notes", [])
    return data


def _write_state(store: Path, data: Dict[str, Any]) -> None:
    try:
        (store / SEEN_FILE).write_text(json.dumps(data))
    except OSError:
        logger.debug("context hook state not saved", exc_info=True)


def _seen(store: Path, session: str, rel_file: str) -> bool:
    """True when `rel_file` was already looked at in `session`; else records it.

    Only the last session is kept, so the file stays small."""
    data = read_state(store, session)
    if rel_file in data["files"]:
        return True
    data["files"].append(rel_file)
    _write_state(store, data)
    return False


def _record_note(store: Path, session: str, rel_file: str, note: str) -> None:
    data = read_state(store, session)
    data["notes"].append({"file": rel_file, "chars": len(note)})
    _write_state(store, data)


def _old_strings(tool: str, args: Dict[str, Any]) -> List[str]:
    if tool == "MultiEdit":
        return [e.get("old_string", "") for e in args.get("edits") or [] if isinstance(e, dict)]
    return [args.get("old_string", "")]


def context_note(project: Path, store: Path, payload: Dict[str, Any]) -> Optional[str]:
    """The note for one `PreToolUse` payload, or None for silence. Never raises."""
    try:
        return _context_note(Path(project).resolve(), Path(store), payload)
    except Exception:  # a hook must never break a session
        logger.debug("context hook failed", exc_info=True)
        return None


def _context_note(project: Path, store: Path, payload: Dict[str, Any]) -> Optional[str]:
    from nexus_mcp.evaluate.check import _supported

    if os.environ.get("NEXUS_HOOK", "").lower() == "off":
        return None
    tool = payload.get("tool_name")
    args = payload.get("tool_input") or {}
    if tool not in EDIT_TOOLS or not isinstance(args, dict):
        return None
    target = Path(str(args.get("file_path", "")))
    if not target.is_absolute():
        target = project / target
    target = target.resolve()
    if not target.is_file() or project not in target.parents:
        return None
    rel = relative_path(str(target), str(project))
    if is_test_path(rel) or not _supported(rel):
        return None
    graph_db = store / "graph.db"
    if not graph_db.is_file():
        return None
    lines = edited_lines(target.read_text(errors="replace"), _old_strings(tool, args))
    if not lines:
        return None
    session = str(payload.get("session_id") or "")
    if _seen(store, session, rel):
        return None

    from nexus_mcp.persistence.store import GraphPersistence

    graph = GraphPersistence(str(graph_db)).load()
    if graph is None or not graph.nodes:
        return None
    symbols = touched_symbols(graph, str(target), lines)
    if not symbols:
        return None
    children = _class_index(graph)
    contexts = []
    for node in symbols:
        ctx = symbol_context(graph, node, str(project), children)
        ctx.tests = test_files_naming(project, node.name)
        contexts.append(ctx)
    note = render_note(rel, contexts)
    if note:
        _record_note(store, session, rel, note)
    return note


def hook_output(note: Optional[str]) -> Optional[Dict[str, Any]]:
    """The JSON that the hook prints: the note as context, no permission decision."""
    if not note:
        return None
    return {"hookSpecificOutput": {"hookEventName": "PreToolUse", "additionalContext": note}}


def note_for_file(project: Path, store: Path, rel_file: str,
                  line_range: Tuple[int, int]) -> Optional[str]:
    """The note for a line range of a file, with no session state: for a person or a test."""
    from nexus_mcp.persistence.store import GraphPersistence

    project = Path(project).resolve()
    target = (project / rel_file).resolve()
    graph = GraphPersistence(str(Path(store) / "graph.db")).load()
    if graph is None or not graph.nodes:
        return None
    symbols = touched_symbols(graph, str(target), list(range(line_range[0], line_range[1] + 1)))
    children = _class_index(graph)
    contexts = []
    for node in symbols:
        ctx = symbol_context(graph, node, str(project), children)
        ctx.tests = test_files_naming(project, node.name)
        contexts.append(ctx)
    return render_note(relative_path(str(target), str(project)), contexts)
