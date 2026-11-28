# Agent Workflow Changes (2026-09-29)

Record of the global harness changes made in `~/.claude` and how they apply to this
project. The `~/.claude` files themselves are not edited from this repo; this document
is the project-side record.

## Worktree + ship.sh git workflow

Every chat session works in its own worktree and ships to `main` through a script.
Scripts were tested in a scratch repo; the `settings.json` hook wiring is untested
until a new session starts.

Default flow:

1. `EnterWorktree` before the first edit (branch off `main`).
2. Commit on that branch.
3. Run `~/.claude/scripts/ship.sh` (rebases on `main`, fast-forwards `main`, pushes `main`).
4. `ExitWorktree`. The branch stays for history.

New scripts in `~/.claude/scripts/`:

- `guard-main.sh` (PreToolUse hook): blocks edits, commits, merges, rebases and pushes on `main`/`master`; blocks pushes to `main` unless via `ship.sh`.
- `session-start.sh` (SessionStart hook): tells the agent the rule and next step for the current repo.
- `ship.sh`: refuses a dirty tree or a run from `main`; runs `$SHIP_CHECK` first if set; `--no-push` skips the push.

Edited files: `settings.json` (two hooks added), `hooks.json` (emptied; held only inert
"description" entries), `CLAUDE.md` (Git Workflow section), `skills/git-push` and
`skills/session-handoff` (commit on branch, ship with `ship.sh`; session start calls
`EnterWorktree` if on `main`), `agents/proto-builder.md` (commits only on the branch),
`agents/proto-scaffolder.md` (may make the first commit of a new repo on `main`),
`project-template/CLAUDE.md`, `workflows/README.md`, plus memory entries
(`feedback_git_worktree.md`, `MEMORY.md`). Backups: `~/.claude/backups/pre-worktree/`.

Notes:

- Bypass: when work on `main` is requested in chat, run `export CLAUDE_ALLOW_MAIN=1`.
- Folders that are not git repos (e.g. `~/dev`, `~/.claude`) are unaffected.
- Follow-up: `settings.json` holds API keys (context7, tavily, Snyk) in plaintext; move to environment variables or a secret store.

Project-side: rules added to `AGENTS.md` and `CLAUDE.md` ("Git Workflow"). Suggested
gate for this repo: `SHIP_CHECK="ruff check . && pytest -v"`.

## Nexus-MCP in skills (pending, to apply in `~/.claude/skills`)

Nexus-MCP is a code context engine. Any skill or agent that explores, reviews,
refactors or hands off code should route through it before built-in file tools.
Guidance block to add to each such skill (git-push, session-handoff, code-review /
exploration skills, proto-builder, proto-scaffolder):

- Run `status` first; if `indexed: false`, run `index`.
- Use `search`, `find_symbol` and `explain` before `Read`/`Grep`/`Glob`.
- Before refactoring or editing a shared symbol, run `graph(symbol_name, transitive=True)` for change impact (a lower bound in dynamic code).
- Use `map(detail="summary")` for orientation; `memory(action="store"/"search")` to persist context across sessions (useful in session-handoff).
- Fall back to `Read` once Nexus-MCP names the files, or for files outside the index.

The canonical skill for this is `plugin/skills/nexus-mcp/SKILL.md` in this repo.
Status: not yet applied to the `~/.claude` skills (folder is not reachable from the
Cowork session).
