"""``nexus-mcp-ci setup``: add the Nexus-MCP server and its skill to an MCP client.

One command, for a person or for an agent. It writes only two kinds of file:

- the MCP server entry of a client, and
- the skill text (a skill file, a rules file, or a marked block in ``AGENTS.md`` /
  ``GEMINI.md``).

Every change is shown first. Without ``--yes`` the command asks before each client.
``--dry-run`` writes nothing. ``--uninstall`` removes what ``setup`` wrote.
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Dict, List, Optional

SERVER_NAME = "nexus-mcp"
PACKAGE = "nexus-mcp-ci"
# uvx does not apply the package's `requires-python` when it picks the interpreter for a
# tool. On a machine whose default Python is 3.13 or newer, the install then fails:
# tree-sitter-languages has wheels only up to 3.12. uv downloads 3.12 if it is missing.
PYTHON_PIN = "3.12"
BEGIN = "<!-- nexus-mcp:begin -->"
END = "<!-- nexus-mcp:end -->"
TOML_BEGIN = "# nexus-mcp:begin"
TOML_END = "# nexus-mcp:end"
RELOAD_LINE = "Reload your client (or start a new session) to see the nexus tools."
# Printed once, after a successful install only. It is not in any MCP tool output (no token cost).
STAR_LINE = (
    "If Nexus-MCP helps you, a star helps other developers find it: "
    "https://github.com/jaggernaut007/nexus-mcp-ci"
)

# Each client: where its MCP config lives and how its skill text is installed.
# `skill` is one of: "skill-dir" (a SKILL.md folder), "rules-mdc" (Cursor rules file),
# "block:<FILE>" (a marked block in a project file), or "" (no skill support).
CLIENTS = (
    "claude-code",
    "claude-desktop",
    "cursor",
    "vscode",
    "windsurf",
    "gemini",
    "codex",
    "cline",
)


class SetupError(Exception):
    """A change that cannot be made safely (for example, a config file that is not valid JSON)."""


@dataclass
class Change:
    """One planned file change."""

    client: str
    path: Path
    what: str
    apply: Callable[[], None]
    undo: Callable[[], None]
    present: Callable[[], bool]


@dataclass
class Plan:
    client: str
    changes: List[Change] = field(default_factory=list)
    notes: List[str] = field(default_factory=list)


def package_version() -> Optional[str]:
    """The installed version, or None for a source or editable install (it may not be on PyPI)."""
    try:
        from importlib.metadata import distribution

        dist = distribution(PACKAGE)
        if dist.read_text("direct_url.json"):  # pip and uv write it for local and VCS installs
            return None
        return dist.version
    except Exception:
        return None


def launch_spec(pin: bool = True) -> Dict[str, object]:
    """The `uvx` launch for the server: Python `PYTHON_PIN`, and the installed version when
    it is known."""
    ver = package_version() if pin else None
    return {
        "command": "uvx",
        "args": ["--python", PYTHON_PIN, f"{PACKAGE}=={ver}" if ver else PACKAGE],
    }


def skill_text() -> str:
    """The full skill file (with its front matter), from the wheel or from a checkout."""
    here = Path(__file__).resolve()
    for path in (
        here.parent / "evaluate" / "data" / "SKILL.md",
        here.parents[2] / "plugin" / "skills" / "nexus-mcp" / "SKILL.md",
    ):
        if path.is_file():
            return path.read_text()
    raise SetupError("The skill file was not found in this install.")


INSTALL_MARKER = "<!-- nexus-install -->"


def skill_body(text: str) -> str:
    """The skill text without front matter and without the install section.

    The install section is for a client that has no nexus tools. A rules file, an ``AGENTS.md``
    block, the eval and the benchmark all have them, so none of them carries it. This is the one
    place that cuts it: ``evaluate/runners.py`` and ``benchmarks/conditions.py`` call it.
    """
    if INSTALL_MARKER in text:
        text = text.split(INSTALL_MARKER)[0].rstrip() + "\n"
    if text.startswith("---"):
        end = text.find("\n---", 3)
        if end != -1:
            return text[end + 4 :].lstrip("\n")
    return text


# --- file helpers -----------------------------------------------------------------


def _backup(path: Path) -> None:
    """Keep one copy of a file before the first change (`<name>.nexus-bak`)."""
    bak = path.with_name(path.name + ".nexus-bak")
    if path.exists() and not bak.exists():
        shutil.copy2(path, bak)


def _write_atomic(path: Path, text: str) -> None:
    """Replace a file in one step. Keep its mode (a config can be 0600) and follow a symlink."""
    target = path.resolve() if path.is_symlink() else path
    target.parent.mkdir(parents=True, exist_ok=True)
    mode = target.stat().st_mode & 0o777 if target.exists() else None
    tmp = target.with_name(target.name + ".nexus-tmp")
    tmp.write_text(text)
    if mode is not None:
        os.chmod(tmp, mode)
    os.replace(tmp, target)


def _read_json(path: Path) -> dict:
    if not path.exists():
        return {}
    raw = path.read_text().strip()
    if not raw:
        return {}
    try:
        data = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise SetupError(f"{path} is not valid JSON ({exc.msg}). Fix it or remove it, then retry.")
    if not isinstance(data, dict):
        raise SetupError(f"{path} does not hold a JSON object.")
    return data


def _launch_text(entry: object) -> str:
    """The command line of a server entry, for a message (`uvx --python 3.12 nexus-mcp-ci`)."""
    if not isinstance(entry, dict):
        return "?"
    if isinstance(entry.get("transport"), dict):  # the Cline CLI file nests the launch
        entry = entry["transport"]
    args = entry.get("args") if isinstance(entry.get("args"), list) else []
    return " ".join([str(entry.get("command", "?")), *map(str, args)])


def _existing_entry(path: Path, key: str) -> Optional[dict]:
    """The current `nexus-mcp` entry in a JSON config, or None (no file, no entry, bad JSON)."""
    try:
        servers = _read_json(path).get(key)
    except (SetupError, OSError):
        return None
    if isinstance(servers, dict) and isinstance(servers.get(SERVER_NAME), dict):
        return servers[SERVER_NAME]
    return None


def _entry_message(path: Path, existing: Optional[dict], entry: dict) -> str:
    """Say what a write does: add a new entry, replace an old one, or keep a current one."""
    if existing is None:
        return f"add MCP server '{SERVER_NAME}' to {path}"
    old = _launch_text(existing)
    if old == _launch_text(entry):
        if existing == entry:
            return f"keep MCP server '{SERVER_NAME}' in {path} (already `{old}`)"
        return f"update MCP server '{SERVER_NAME}' in {path} (same launch `{old}`, other fields)"
    return f"replace MCP server '{SERVER_NAME}' in {path} (was `{old}`)"


def _json_entry(path: Path, key: str, entry: dict) -> Change:
    """Add `entry` under `key` ("mcpServers" or "servers") and keep every other server.

    An existing `nexus-mcp` entry is replaced, so `setup` also updates an older install.
    """

    def apply() -> None:
        data = _read_json(path)
        servers = data.setdefault(key, {})
        if not isinstance(servers, dict):
            raise SetupError(f"{path}: '{key}' is not an object.")
        servers[SERVER_NAME] = entry
        _backup(path)
        _write_atomic(path, json.dumps(data, indent=2) + "\n")

    def undo() -> None:
        if not path.exists():
            return
        data = _read_json(path)
        servers = data.get(key)
        if isinstance(servers, dict) and SERVER_NAME in servers:
            del servers[SERVER_NAME]
            _write_atomic(path, json.dumps(data, indent=2) + "\n")

    def present() -> bool:
        try:
            return SERVER_NAME in (_read_json(path).get(key) or {})
        except SetupError:
            return False

    what = _entry_message(path, _existing_entry(path, key), entry)
    return Change("", path, what, apply, undo, present)


def _marked_block(
    path: Path, block: str, begin: str, end: str, what: str, refuse_if: str = ""
) -> Change:
    """Write `block` between markers in a text file. Text outside the markers is not touched.

    ``refuse_if`` is a text that must not appear outside the markers (for example a TOML table
    the user already wrote by hand: a second one would make the file invalid).
    """

    def strip(text: str) -> str:
        if (begin in text) != (end in text):
            raise SetupError(
                f"{path} has only one of the two nexus-mcp markers. Fix or remove it, then retry."
            )
        if begin in text:
            head, rest = text.split(begin, 1)
            _, tail = rest.split(end, 1)
            return (head.rstrip("\n") + "\n" + tail.lstrip("\n")).strip("\n")
        return text

    def apply() -> None:
        existing = path.read_text() if path.exists() else ""
        base = strip(existing)
        if refuse_if and refuse_if in base:
            raise SetupError(
                f"{path} already defines {refuse_if}. Remove it or edit it by hand: "
                "a second table would make the file invalid."
            )
        sep = "\n\n" if base else ""
        _backup(path)
        _write_atomic(path, f"{base}{sep}{begin}\n{block.rstrip()}\n{end}\n")

    def undo() -> None:
        if not path.exists():
            return
        text = path.read_text()
        if begin not in text and end not in text:
            return
        rest = strip(text)
        if rest.strip():
            _write_atomic(path, rest + "\n")
        else:
            path.unlink()

    def present() -> bool:
        return path.exists() and begin in path.read_text()

    return Change("", path, what, apply, undo, present)


def _own_file(path: Path, text: str, what: str) -> Change:
    """A file that setup owns completely (a skill file or a rules file)."""

    bak = path.with_name(path.name + ".nexus-bak")

    def apply() -> None:
        # A file of the user with other content is kept, and put back by --uninstall.
        if path.exists() and path.read_text() != text:
            _backup(path)
        _write_atomic(path, text)

    def undo() -> None:
        if bak.exists():
            os.replace(bak, path)
        elif path.exists():
            path.unlink()
            try:
                path.parent.rmdir()  # only when empty
            except OSError:
                pass

    return Change("", path, what, apply, undo, path.exists)


# --- per-client plans -------------------------------------------------------------


def _desktop_config(home: Path) -> Path:
    if sys.platform == "darwin":
        return home / "Library" / "Application Support" / "Claude" / "claude_desktop_config.json"
    if sys.platform.startswith("win"):
        return (
            Path(os.environ.get("APPDATA", home / "AppData" / "Roaming"))
            / "Claude"
            / ("claude_desktop_config.json")
        )
    return home / ".config" / "Claude" / "claude_desktop_config.json"


def _cline_config(home: Path) -> Path:
    tail = Path("globalStorage") / "saoudrizwan.claude-dev" / "settings" / "cline_mcp_settings.json"
    if sys.platform == "darwin":
        return home / "Library" / "Application Support" / "Code" / "User" / tail
    if sys.platform.startswith("win"):
        return (
            Path(os.environ.get("APPDATA", home / "AppData" / "Roaming")) / "Code" / "User" / tail
        )
    return home / ".config" / "Code" / "User" / tail


def _cline_cli_config(home: Path) -> Path:
    """The config of the Cline CLI and of the Cline that Antigravity runs: `~/.cline/data/...`.

    It is not the VS Code file of `_cline_config`. A machine can have both, and the client that
    runs reads only one of them.
    """
    return home / ".cline" / "data" / "settings" / "cline_mcp_settings.json"


def _cline_cli_entry(path: Path, spec: Dict[str, object]) -> dict:
    """The entry for `_cline_cli_config`. That file nests the launch under `transport`.

    The keys that the user set (`disabled`, `timeout`, `autoApprove`) stay. The entry is
    enabled, because the command is an install. The default timeout is 300 s, as in the
    entries that Cline writes: the first search loads the embedding model.
    """
    existing = _existing_entry(path, "mcpServers") or {}
    entry = {k: v for k, v in existing.items() if k not in ("type", "command", "args", "env")}
    old = existing.get("transport") if isinstance(existing.get("transport"), dict) else {}
    transport: Dict[str, object] = {"type": "stdio", **spec}
    if isinstance(old.get("env"), dict):
        transport["env"] = old["env"]
    entry["transport"] = transport
    entry["disabled"] = False
    entry.setdefault("timeout", 300)
    return entry


def _toml_block(spec: Dict[str, object]) -> str:
    args = ", ".join(json.dumps(a) for a in spec["args"])  # type: ignore[union-attr]
    return f"[mcp_servers.{SERVER_NAME}]\ncommand = {json.dumps(spec['command'])}\nargs = [{args}]"


def _claude_code_change(spec: Dict[str, object], home: Path) -> Change:
    """Use the `claude` CLI when it exists. Otherwise edit ~/.claude.json.

    The CLI always writes to the real home. When ``home`` is another folder (the hidden
    ``--home`` flag, used by tests and dry runs) the CLI would change the real config, so the
    file path is used.
    """
    cfg = home / ".claude.json"
    fallback = _json_entry(cfg, "mcpServers", {"type": "stdio", **spec, "env": {}})
    claude = shutil.which("claude")
    if not claude or home.resolve() != Path.home().resolve():
        return fallback
    launch = _launch_text(spec)
    existing = _existing_entry(cfg, "mcpServers")

    def apply() -> None:
        current = _existing_entry(cfg, "mcpServers")
        if current is not None:
            if _launch_text(current) == launch:
                return  # already current: `claude mcp add` fails on a second run
            undo()  # an older launch: remove it, then add the new one
        cmd = [
            claude,
            "mcp",
            "add",
            "--scope",
            "user",
            SERVER_NAME,
            "--",
            spec["command"],
            *spec["args"],
        ]  # type: ignore[misc]
        subprocess.run(cmd, check=True, capture_output=True, text=True, timeout=60)

    def undo() -> None:
        subprocess.run(
            [claude, "mcp", "remove", "--scope", "user", SERVER_NAME],
            check=False,
            capture_output=True,
            text=True,
            timeout=60,
        )

    what = f"run: claude mcp add --scope user {SERVER_NAME} -- {launch}"
    if existing is not None and _launch_text(existing) == launch:
        what = f"keep MCP server '{SERVER_NAME}' in {cfg} (already `{launch}`)"
    elif existing is not None:
        what += f" (replaces `{_launch_text(existing)}`)"
    return Change(
        "",
        cfg,
        what,
        apply,
        undo,
        fallback.present,
    )


def build_plan(client: str, project: Path, home: Path, with_skill: bool = True) -> Plan:
    """Plan the changes for one client. Nothing is written here."""
    spec = launch_spec()
    plan = Plan(client)
    changes: List[Change] = []
    skill = skill_text() if with_skill else ""

    if client == "claude-code":
        changes.append(_claude_code_change(spec, home))
        if with_skill:
            changes.append(
                _own_file(
                    home / ".claude" / "skills" / "nexus-mcp" / "SKILL.md",
                    skill,
                    "install the skill",
                )
            )
    elif client == "claude-desktop":
        changes.append(_json_entry(_desktop_config(home), "mcpServers", dict(spec)))
        plan.notes.append(
            "Claude Desktop has no skill folder; the server instructions carry the routing."
        )
    elif client == "cursor":
        changes.append(_json_entry(home / ".cursor" / "mcp.json", "mcpServers", dict(spec)))
        if with_skill:
            mdc = (
                "---\ndescription: Use the nexus-mcp tools for code questions\n"
                "alwaysApply: false\n---\n\n" + skill_body(skill)
            )
            changes.append(
                _own_file(
                    project / ".cursor" / "rules" / "nexus-mcp.mdc", mdc, "install the rules file"
                )
            )
    elif client == "vscode":
        changes.append(
            _json_entry(project / ".vscode" / "mcp.json", "servers", {"type": "stdio", **spec})
        )
    elif client == "windsurf":
        changes.append(
            _json_entry(
                home / ".codeium" / "windsurf" / "mcp_config.json", "mcpServers", dict(spec)
            )
        )
    elif client == "gemini":
        changes.append(_json_entry(home / ".gemini" / "settings.json", "mcpServers", dict(spec)))
        if with_skill:
            changes.append(
                _marked_block(
                    project / "GEMINI.md",
                    skill_body(skill),
                    BEGIN,
                    END,
                    f"add a marked nexus-mcp block to {project / 'GEMINI.md'}",
                )
            )
    elif client == "codex":
        changes.append(
            _marked_block(
                home / ".codex" / "config.toml",
                _toml_block(spec),
                TOML_BEGIN,
                TOML_END,
                f"add [mcp_servers.{SERVER_NAME}] to {home / '.codex' / 'config.toml'}",
                refuse_if=f"[mcp_servers.{SERVER_NAME}]",
            )
        )
        if with_skill:
            changes.append(
                _marked_block(
                    project / "AGENTS.md",
                    skill_body(skill),
                    BEGIN,
                    END,
                    f"add a marked nexus-mcp block to {project / 'AGENTS.md'}",
                )
            )
    elif client == "cline":
        # Two Cline files exist. The Cline CLI (and the Cline that Antigravity runs) reads
        # `~/.cline/data/settings/...`. The VS Code extension reads its own globalStorage file.
        # Write the files of the installs that are there: the client that runs reads only one.
        cli = _cline_cli_config(home)
        if cli.parent.is_dir():
            changes.append(_json_entry(cli, "mcpServers", _cline_cli_entry(cli, spec)))
        vscode = _cline_config(home)
        if vscode.parent.is_dir() or not changes:
            # Cline writes `"type": "stdio"` in the entries that it adds itself.
            changes.append(_json_entry(vscode, "mcpServers", dict(spec, type="stdio")))
    else:
        raise SetupError(f"Unknown client '{client}'. Choose from: {', '.join(CLIENTS)}.")

    for change in changes:
        change.client = client
    plan.changes = changes
    return plan


def detect_clients(home: Path) -> List[str]:
    """Clients that look installed on this machine (a config folder or a CLI exists)."""
    found = []
    probes = {
        "claude-code": lambda: shutil.which("claude") or (home / ".claude").is_dir(),
        "claude-desktop": lambda: _desktop_config(home).parent.is_dir(),
        "cursor": lambda: (home / ".cursor").is_dir(),
        "windsurf": lambda: (home / ".codeium" / "windsurf").is_dir(),
        "gemini": lambda: shutil.which("gemini") or (home / ".gemini").is_dir(),
        "codex": lambda: shutil.which("codex") or (home / ".codex").is_dir(),
        "cline": lambda: any(f(home).parent.is_dir() for f in (_cline_config, _cline_cli_config)),
    }
    for name, probe in probes.items():
        try:
            if probe():
                found.append(name)
        except OSError:
            continue
    return found


# --- command ----------------------------------------------------------------------


def _parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="nexus-mcp-ci setup",
        description=(
            "Add the Nexus-MCP server and its skill to your MCP client. "
            "Shows each change first. Writes nothing until you say yes (or pass --yes)."
        ),
    )
    p.add_argument(
        "--client",
        action="append",
        choices=CLIENTS,
        help="Client to set up (repeat for more). Default: every client found on this machine",
    )
    p.add_argument("--yes", action="store_true", help="Do not ask; make the shown changes")
    p.add_argument("--dry-run", action="store_true", help="Show the changes and write nothing")
    p.add_argument("--uninstall", action="store_true", help="Remove what setup wrote")
    p.add_argument(
        "--no-skill", action="store_true", help="Add the server only, not the skill text"
    )
    p.add_argument("--no-index", action="store_true", help="Do not start an index of this folder")
    p.add_argument(
        "--project", default=".", help="Project folder for project-level files (default: .)"
    )
    p.add_argument("--home", default=None, help=argparse.SUPPRESS)
    return p


def _confirm(question: str) -> bool:
    if not sys.stdin.isatty():
        return False
    return input(f"{question} [y/N] ").strip().lower() in ("y", "yes")


_PROJECT_MARKERS = (
    ".git",
    "pyproject.toml",
    "package.json",
    "go.mod",
    "Cargo.toml",
    "pom.xml",
    "build.gradle",
    "Gemfile",
    "composer.json",
    "requirements.txt",
)


def _looks_like_project(project: Path, home: Path) -> bool:
    """A folder worth indexing: not the home folder, not the root, and it has a project marker."""
    if project == home.resolve() or project == Path(project.anchor):
        return False
    return any((project / marker).exists() for marker in _PROJECT_MARKERS)


INDEX_LOG = "setup-index.log"
# The last line of the log: the index result, or the error. `setup` returns before the index ends.
_INDEX_CODE = (
    "import asyncio, json\n"
    "try:\n"
    "    from nexus_mcp import core_api\n"
    "    result = asyncio.run(core_api.index('.'))\n"
    "except BaseException as exc:\n"
    "    result = {'error': f'{type(exc).__name__}: {exc}'}\n"
    "print('nexus-mcp setup index:', 'FAILED' if 'error' in result else 'DONE', "
    "json.dumps(result, default=str), flush=True)\n"
)


def _start_index(project: Path) -> Path:
    """Index `project` in a detached process. Return its log, `<project>/.nexus/setup-index.log`."""
    log = project / ".nexus" / INDEX_LOG
    log.parent.mkdir(parents=True, exist_ok=True)
    with open(log, "w") as out:
        subprocess.Popen(
            [sys.executable, "-c", _INDEX_CODE],
            cwd=project,
            stdin=subprocess.DEVNULL,
            stdout=out,
            stderr=subprocess.STDOUT,
            start_new_session=True,
        )
    return log


def run_setup(argv: List[str]) -> int:
    args = _parser().parse_args(argv)
    home = Path(args.home).expanduser() if args.home else Path.home()
    project = Path(args.project).expanduser().resolve()

    clients = args.client or detect_clients(home)
    if not clients:
        print(
            "No MCP client found on this machine. Name one: "
            f"nexus-mcp-ci setup --client <{'|'.join(CLIENTS)}>",
            file=sys.stderr,
        )
        return 2

    try:
        plans = [build_plan(c, project, home, with_skill=not args.no_skill) for c in clients]
    except SetupError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2

    verb = "Remove" if args.uninstall else "Change"
    failed = 0
    changed = 0
    for plan in plans:
        print(f"\n{plan.client}")
        for change in plan.changes:
            print(f"  {verb.lower()}: {change.what}")
        for note in plan.notes:
            print(f"  note: {note}")
        if args.dry_run:
            continue
        if not args.yes and not _confirm(f"{verb} {plan.client}?"):
            print("  skipped (pass --yes to make the changes without asking)")
            continue
        for change in plan.changes:
            try:
                (change.undo if args.uninstall else change.apply)()
                changed += 1
            except (SetupError, OSError, subprocess.SubprocessError) as exc:
                detail = getattr(exc, "stderr", None) or exc
                print(f"  error: {change.path}: {str(detail).strip()}", file=sys.stderr)
                failed += 1

    if args.dry_run:
        print("\nDry run. Nothing was written.")
        return 0
    if failed:
        return 1
    if changed and not args.uninstall:
        if not args.no_index and args.yes:
            if _looks_like_project(project, home):
                log = _start_index(project)
                print(
                    f"\nIndexing {project} in the background. The first index downloads the "
                    "embedding model (about 130 MB) unless it is already cached. The last line "
                    f"of {log} says DONE or FAILED when it ends."
                )
            else:
                print(
                    f"\nNot indexing {project}: it does not look like a project folder. "
                    "Your agent can call `index` in the right folder."
                )
        print(f"\n{RELOAD_LINE}")
        print(STAR_LINE)
    elif changed:
        print("\nRemoved. Reload your client.")
    return 0
