# Benchmark run logs

Raw logs of each language benchmark run. Use them to check a result or to give evidence in
an issue. They are not published numbers: the README, the site and `llms.txt` take their
numbers only from `benchmarks/published/results.json`.

| Folder | Run |
|---|---|
| `languages-before` | Nexus-MCP 2.2.2 (`0430f01`): every tier, paid live A/B on 8 corpora |
| `languages-after` | The parser fixes (`613a650`): free tiers only |
| `languages-final` | The token cuts (`11cfccc`): free tiers, and a live A/B stopped after 5 of 8 corpora |
| `live-opt2` | Shorter tool text (`e5a9d9a`): the Nexus side of the live tier on 4 corpora |
| `languages-v2.3.0` | The 2.4.0 code before it was renumbered (`0de5088`): free tiers for Python, TypeScript and JavaScript; stopped before the live tier |
| `languages-v2.4.0` | 2.4.0: every tier for Python, TypeScript and JavaScript (Flask free tiers, Django live, Vite, webpack). The laptop slept during some webpack runs, so their `duration_ms` is long; their tokens are not affected |
| `languages-py-fix` | `Class.method` and overrides in `graph` (`53594ad`, issue #31): free tiers for Python, TypeScript and JavaScript, and the Django live A/B |
| `languages-refs-fix` | References ranked by the class of a method (`f1e9d56`): the Django live A/B. The console log also holds a Home Assistant index that was stopped before the live tier |
| `languages-defs-fix` | `defined_in` and the shorter fixed text (`45aec40`): the Django and Home Assistant live A/B. The first Home Assistant live tier stopped on a repo path bug; the console log holds the rerun on the same index |
| `languages-graph-cap` | The size cap of `graph` results (`cf1bb7a`): the Django and Home Assistant live A/B, on copies of the defs-fix indexes |
| `languages-v2.4.1` | 2.4.1: the full-path rule in the server instructions, built from `195090c` (the 2.4.1 code before the version bump). The Home Assistant and Django live A/B, on copies of the defs-fix indexes. The records say `nexus_version` 2.4.1, with a note, and keep `nexus_ref` 195090c |
| `languages-3.0.0` | The 3.0.0 code before the version bump, built from `14aff18` (the records say `nexus_version` 2.4.6). CPU ONNX build. Flask and vite quick, retrieval and graph tiers; Django, Home Assistant and vite live, 6 tasks × 3 reps |
| `languages-3.0.0-graphfix` | The `graph` reference fix (`b3d6125`): the Home Assistant live A/B against `languages-3.0.0`, on its own pinned index. Both 3.0.0 runs are in `HELD` (`benchmarks/latest_published.py`), not `ORDER`: they are not published yet |
| `competitors-2026-11-09` | Nexus-MCP against GitNexus 1.6.12, codebase-memory-mcp 0.12.1, Serena 2.1.0 and Graphify 0.9.104, with a Grep and Read row in the same session. Django (12 tasks, Nexus-MCP 2.4.6) and Home Assistant (6 tasks, Nexus-MCP 2.4.1 on the `languages-v2.4.1` index), 3 runs each. The tool rows use the `ext:<name>` condition. `*-index-times.txt` holds the index build time of each tool (the first Serena build on Django stopped on a prompt and was run again) |
| `change-safety-2026-11-27` | The change-safety benchmark on 18 tasks mined from flask and Django commits (ADR-031), 3 reps, Claude Sonnet, CPU ONNX build of `effa0ec`. `mined-*`: Grep and Read against Nexus-MCP. `graphfirst-*`, `subclass-*`, `combo-*`: the Nexus-MCP side with a candidate fix, all discarded (CHANGELOG). Records only; the raw traces stay in `benchmarks/results/raw/` |
| `change-safety-2026-11-28` | The change-safety benchmark on 12 hard Django tasks (`mined/django-hard.yaml`), 3 reps, Claude Sonnet, the same pinned build as `change-safety-2026-11-27`. `hard-django`: Grep and Read against Nexus-MCP. `hard-checkfirst-django`: the Nexus-MCP side with the "check the examples first" skill step, discarded (CHANGELOG). `hard-2584fix-django`: `django-2584783f` again, both conditions, after its prompt was fixed. `hard-stophook-django`, `stophook-flask`, `stophook-django`: the Nexus-MCP side with the plugin `Stop` hook (ADR-032 step 1), discarded. Records only |
| `change-safety-2026-11-29` | `stophook2-flask`, `stophook2-django`: the Nexus-MCP side of the 18 tasks of 2026-11-27 with the plugin `Stop` hook and the fixed `check` (`7d6bacd`), 3 reps, the same settings as `stophook-*`. `check-replay-*`: the `check` severity fix (ADR-032), offline and free: the agent edits of the change-safety runs replayed with `benchmarks/change_safety/replay.py`, then `check` with the old and the new code. `check-replay-hook-runs`: the 90 runs with the `Stop` hook (the state that the hook judged). `check-replay-held-out`: the 180 hard-set and 2026-11-27 runs without the hook, both conditions (the end state). One line per run with the `high` findings before and after. `context-replay`: what the edit-context note (ADR-032 step 2) would have said in the same 180 runs, before each first edit of a file: the number and length of the notes, the gold files and sites that the run missed, and the missed ones that a note named. Records only |
| `change-safety-2026-11-30` | The edit-context note (ADR-032 step 2, `2e8178b`): the Nexus-MCP side with `--edit-hook` only, 3 reps, Claude Sonnet. `edithook-flask`, `edithook-django`: the 18 tasks of 2026-11-27, the same settings as `stophook2-*`. `hard-edithook-django`: the 12 hard tasks, the same settings as `hard-stophook-django`. Discarded (CHANGELOG). Records only |
| `change-safety-2026-12-01` | The 5 gap tasks with rewritten prompts and the new Bash-rule text in `task_prompt`: both conditions, 3 reps, Claude Sonnet. `gapfix-*`: the first rewrite (the 4bbc27c8 and flask prompts softened). `gapfix2-*`: those 2 prompts explicit again. `gapfix3-flask`: the flask prompt with the session-class sentence. Kept (CHANGELOG). Records only |
| `setup` | One file per pinned install: version, commit and install time |

Each folder has:

- `<corpus>-live.jsonl`: one record per task, condition and rep (tokens, cost, turns, tool
  calls, the answer and its score).
- `<corpus>-quick.json`, `-retrieval.json`, `-graph.json`: the free tiers.
- `<run>.json`: one summary row per corpus.
- `console.log`: the console output of the run.

Add a run with `python scripts/archive_runs.py --log <run>=<console log>`. The script refuses
a file that holds a credential-like string.
