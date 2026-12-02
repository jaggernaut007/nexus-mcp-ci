# ADR-032: Deliver Change Context Without a Tool Call

## Status: Rejected (both steps measured and discarded, 2026-12-01)
## Date: 2026-11-28

## Context

On the 12 hard Django tasks (docs/EVALS.md, 2026-11-28) the agent called Nexus-MCP in 7 of 36
runs. Two fixes that change a tool result or the skill (`method_family` in `find_symbol`,
"check the examples first") cannot help a run that makes no call: a replay of the 7 calls
against the new `find_symbol` found 1 call that `method_family` would change, on a task that
was already 3 / 3 safe. So the next lever is the delivery of context, not its content.

ADR-027 added a `Stop` hook (`nexus-mcp-ci check --hook`) and chose "no hook on
`PreToolUse`", because the call graph answer is "one `graph` call away". The benchmark shows
that the agent does not make that call. The change-safety runner also loads no hooks, so the
`Stop` hook was never measured (ADR-027, Consequences).

Claude Code lets a `PreToolUse` hook return `hookSpecificOutput.additionalContext` with no
permission decision: the text goes to the model with the call, and the call runs as before.

## Decision (proposed, in two steps, each measured alone)

1. **Measure the `Stop` hook that exists.** The change-safety runner gives the Nexus-MCP
   condition the plugin hook through `--settings`, with the pinned `nexus-mcp-ci` in place of
   `uvx`. No product code changes.
2. **An edit-context hook on `PreToolUse`** (`Edit`, `MultiEdit`), only on the first edit of
   each source file in a session. `nexus-mcp-ci context --hook` reads the hook JSON, finds the
   functions and classes that hold the text to replace, and returns at most about 800
   characters:
   - the callers in other files, by file (at most 8 files);
   - the overrides in subclasses and the `method_family` of a method;
   - the test files that name the symbol (at most 3).

   It is silent when `NEXUS_HOOK=off`, there is no index, the file is a test file or a new
   file, nothing is found, or the file was edited before in the session (a digest per
   `session_id` next to the index). It always exits 0. A cold load of the Django graph takes
   0.7 s.

Keep rule for each step: on the 12 hard tasks and the 18 tasks of 2026-11-27, 3 reps, the cost
per safe change falls and the safe count does not fall.

## Alternatives considered

- **A `PostToolUse` hook.** The agent has already made the edit; a context note before the
  edit can change it.
- **Context on every edit.** On the hard set a run makes 4 to 15 edits; most go to a file
  already edited. One note for each file keeps the cost to the files that the change touches.
- **A stronger instruction to call `graph`.** Tried on 2026-11-27 ("call `graph` before you
  edit"): more calls, the same safe count.

## Result of step 1 (2026-11-28)

Discarded. With the `Stop` hook the Nexus-MCP condition was 30 / 36 safe on the hard set
($0.276 per safe change, against 29 / 36 and $0.273) and 33 / 54 on the 18 tasks ($0.127,
against 35 / 54 and $0.111). The hook spoke in 14 of 90 runs and made none of them safer.
Most of its `high` findings were callers of a function "which changed its parameters" that
still fit the new signature. A text match with no call edge, the kind of site that a change
misses, is only `medium`, so the hook did not name it. Step 2 must not reuse these
severities as they are. Details in `docs/EVALS.md`.

## Result of the severity fix (2026-11-29, offline)

The severities of `check` changed (ADR-025, amended): a signature change is `high` only when
an old call no longer fits (`params_fit`); a removed name that its old file still imports is
`moved` and `low`; a text use of a distinct removed name on a source code line is `high`; and
`sibling_override` is a new `high` kind. `benchmarks/change_safety/replay.py` replays the
recorded agent edits and runs `check` with the old and the new code, for free.

On the 90 hook runs, false alarms in safe runs fell from 13 to 1, and the runs with a missed
site that get a `high` finding rose from 0 / 3 to 3 / 3. On 180 held-out runs (no hook, both
conditions) they went from 31 to 6 and from 0 / 4 to 4 / 4. Step 2 can use these severities.

Live on the 18 tasks (3 reps): with the fixed check the hook gives 34 / 54 safe, $0.114 and
51.4 s per safe change, against 33 / 54, $0.127 and 57.4 s with the old check. The fix is
kept. Against no hook (35 / 54, $0.111, 44.6 s) the hook is still not better, so the
benchmark condition stays without it. The hook spoke only in the 3 runs of `django-4bbc27c8`
and named the missed Oracle override each time; each agent kept it on purpose. Details in
`docs/EVALS.md`.

## Step 2, built (2026-11-29)

`src/nexus_mcp/evaluate/context_hook.py` and `nexus-mcp-ci context --hook`, as decided, with
these details:

- The note is one line for each symbol (at most 3), at most 900 characters. The method family
  is the farthest base class that defines the method and every subclass of it (the
  `method_family` of 2026-11-28, here and not in `find_symbol`). An edit of a class lists its
  subclasses.
- A test list is left out for a name in more than 10 test files (`Flask`).
- Claude Code passes `additionalContext` to the model (a Haiku check quoted the note word for
  word), but does not write it to the stream-json. So the hook keeps its notes in
  `context-hook-seen.json` next to the index, and the runner reads them from there.
- The plugin does not ship the hook until the keep rule passes.

An offline replay of 180 recorded runs (`docs/EVALS.md`) gave a note in 167 runs, about 230
tokens a run, and a note that named the missed file in 13 of the 62 runs that missed one.

## Result of step 2 (2026-12-01)

Discarded. Live, with the note only, the Nexus-MCP condition was 34 / 54 safe on the 18 tasks
($0.111 and 43.1 s per safe change, against 35 / 54, $0.111 and 44.6 s) and 25 / 36 on the hard
set ($0.379 and 117.2 s, against 29 / 36, $0.273 and 86.7 s). The note came in 77 of 90 runs.
The two tasks where the offline replay saw the note name the missed file, `flask-fbb6f0bc`
and `django-4bbc27c8`, stayed 0 / 3 safe. A note before an edit did not change what the agent
did with it. `nexus-mcp-ci context` stays as a command; the plugin does not ship the hook.
Details in `docs/EVALS.md`.

## Consequences

- The note costs tokens in each run that edits a file with callers, up to about 200 tokens a
  file. The benchmark counts them in the cost.
- Claude Code only, like the `Stop` hook.
- `method_family` (built 2026-11-28, not measured, not shipped) is a part of the note.
