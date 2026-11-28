# ADR-031: Cost per Safe Change, from Real Commits

## Status: Accepted
## Date: 2026-11-26

## Context

The published headline is the median cost of a read-only question against Grep and Read.
With the 3.0.0 runs it falls from "lower on 8 of 11 repos" to 5 of 11, because a newer Claude
Code answers a simple question cheaply with Grep. That number does not test the claim of the
owner: Nexus-MCP gives the agent the right files and the files that the change touches, so
the change has fewer bugs, fewer missed call sites and fewer vulnerabilities.

The change-safety benchmark (ADR-028) has the right shape, but its four pilot tasks are tiny,
both conditions were safe on all of them, and a record kept no files that the agent saw or
edited. It had no security check.

The owner chose (2026-11-26): the tasks come from real commits, and the headline is the cost
per safe change.

## Decision

**A safe change** has 0 failed hidden tests, more than 0 passed tests, 0 missed sites and 0
new security findings.

**The headline** is the cost per safe change: the total cost of all the runs of a condition,
divided by the number of safe runs. A condition with no safe run has no finite value ("inf").
The wall time per safe change uses the same rule. Lower is better. The number puts the cost
and the quality into one value: a cheap run that breaks the change costs more per safe change.

**The context of the change** is reported next to it. It is the mechanism, not the gate:

- `context_recall`: the share of the gold files (`must_edit` and `must_see`) that the agent
  saw before its first edit. "Saw" is a Read path, a file in a Nexus-MCP result, or a path
  in a Grep or Glob result (`RunTrace.seen_before_first_edit`).
- `context_precision`: the share of the seen files that are gold or `acceptable`.
- `edit_recall`: the share of `must_edit` that the agent edited. `extra_edits`: edited files
  that are not gold.
- The report tests the hypothesis. It gives the safe rate of the runs at or above the median
  recall and of the runs below it, and the point-biserial correlation. If recall predicts a
  safe change, it becomes a cheap leading number for later work.

- `blind_edits`: files that the agent edited before the run saw them at all. Claude Code
  lets an agent edit a file that only a Grep result showed (the flask smoke run did this),
  so a Grep line counts as seen; an edit with no Read, Grep or Nexus-MCP hit first is blind.

**The security check** runs `ruff --select S` (the Bandit rules, S101 `assert` left out) on
each changed Python file, before and after. A finding is new when the starting file does not
have the same rule on the same line text, so moved code is not new. TypeScript has no scanner
in the dev dependencies: its value is `null`, not 0.

**The tasks** come from real commits (`benchmarks/change_safety/mine.py`):

- A candidate is not a merge, a release, a docs, a style, a compat or a version-support
  commit. It changes 2 to 8 source files and at least one test module.
- The agent starts at the parent. The hidden tests are the test files of the commit, put into
  the project after the agent stops.
- **The bias rule:** the gold files come from the diff and `git grep -w` only, never from
  Nexus-MCP or another tool under test. `must_edit` is the source files of the commit;
  `must_see` is its test files and the files that use a public name that it changes (a name in
  more than 15 files is too common and is left out).
- A site is a file that uses a public name that the commit removes, at the parent, and does
  not use it at the commit. The stale pattern is the name.
- **The offline gate** keeps a task only when the start fails the hidden tests, the real
  commit is safe, and the commit without its largest `must_edit` file is not safe.
- A person writes each prompt from the commit message or the change log. It names the
  behaviour, never the files or the internal functions to edit. It can name the public API
  that a user of the project sees, as a ticket does. A mined task has `prompt_reviewed:
  false`; the runner refuses it until the owner sets it to true.
- The tests of each repo run in their own venv (`benchmarks/repos-full/.venv-<repo>`), and the
  agent gets the same `python` on its `PATH`. The repo itself is not installed: `PYTHONPATH`
  points at the work tree, so the tests use the code that the agent edited.

## Consequences

- The read-only benchmark stays. It is the cost of finding code. The cost per safe change is
  the primary number for a change to Nexus-MCP (CLAUDE.md, north star).
- The README headline does not change until the owner decides (the published-numbers rule,
  ADR-021).
- A run needs full clones in `benchmarks/repos-full/` (ignored by git), and a test venv for
  each repo. Old commits need old dependencies; the gate drops them, so the set leans to
  recent commits.
- The stream of a run can be kept (`--save-raw`), so the context numbers can be checked by
  hand against the record.
- Not covered: TypeScript security findings, and agents other than Claude Code.
