# Analysis of the `codebase-search-index` agent runs (2026-11-10)

This document records the runs of the Nexus-MCP agent on the Lagrange control plane. It
gives the evidence for each defect, and the actions that follow.

- Control plane: `https://lgr.tensorblock.co` (`/v1` REST API, `Authorization: Bearer <key>`)
- Project: `proj_fb568d8f84fe` ("default"), org `org_0db6bf9991e4`
- Agent: `ag_b7c9a385ee01` ("codebase-search-index"), version 1 live, version 2 candidate
- Model: `tensorblock/gpt-6.1-sol`, harness `codex@0.160.1`, sandbox `docker`
- Run window: 2026-11-10T00:33Z to 2026-11-10T12:49Z. Analysis date: 2026-11-11.

The API key stays out of this repository. `.env` holds the key and `.gitignore` line 45
excludes it. Rotate the key if you paste it into a chat or an issue.

## How to repeat the read

```bash
KEY=$(grep -oE 'lgr_[A-Za-z0-9_-]+' .env)
curl -s -H "Authorization: Bearer $KEY" https://lgr.tensorblock.co/v1/me
curl -s -H "Authorization: Bearer $KEY" https://lgr.tensorblock.co/v1/agents
curl -s -H "Authorization: Bearer $KEY" 'https://lgr.tensorblock.co/v1/runs?limit=100'
curl -s -H "Authorization: Bearer $KEY" https://lgr.tensorblock.co/v1/runs/<run_id>/events
curl -s -H "Authorization: Bearer $KEY" https://lgr.tensorblock.co/v1/improvements
```

Useful endpoints:

| Endpoint | Content |
|---|---|
| `/v1/me` | project, org, and how the request authenticated |
| `/v1/agents`, `/v1/agents/{id}`, `/v1/agents/{id}/versions` | agent spec per version |
| `/v1/runs` | run list. Use `limit` and the `before` cursor |
| `/v1/runs/{id}` | one run, with `result`, `error` and `usage` |
| `/v1/runs/{id}/events` | timeline: `run.*`, `model.*`, `tool.call.*`, `artifact.created`, `log` |
| `/v1/runs/{id}/artifacts` | artifact list (empty for these runs) |
| `/v1/improvements` | candidate agent versions and the diff |

The endpoints `/v1/projects`, `/v1/threads`, `/v1/evals`, `/v1/runs/{id}/logs` and
`/v1/runs/{id}/usage` return 404. Usage lives on the run object and on
`model.call.completed` events.

## Run inventory

All 7 runs are listed. The list needs no pagination past `limit=100` (`has_more: false`).

| Run | v | Status | Wall | tok_in | Cache | Cost |
|---|---|---:|---:|---:|---:|---:|
| `run_8ae9beffc1dc` | 1 | succeeded | 24 s | 50,729 | 63 % | $0.049 |
| `run_11f6118539bf` | 1 | succeeded | 57 s | 97,004 | 86 % | $0.044 |
| `run_5875714f8add` | 1 | **failed** | 497 s | 505,324 | 90 % | $0.181 |
| `run_5232d35b139d` | 1 | succeeded | 552 s | 2,687,871 | 99 % | $0.375 |
| `run_82958ddc7a43` | 1 | succeeded | 156 s | 255,448 | 98 % | $0.065 |
| `run_4ae033dce2f8` | 2 | succeeded | 9 s | 22,091 | 50 % | $0.025 |
| `run_543d63fc1751` | 2 | succeeded | 10 s | 22,183 | 49 % | $0.026 |

Totals: **7 runs, 6 succeeded, 1 failed, $0.765, 3,480,004 tokens in, 14,463 tokens out,
3,346,259 cached (96.2 %), 1,304 s compute.**

Seven runs cover five distinct tasks: five original runs and two replays. Two runs produced
benchmark numbers: `run_5232d35b139d` built an index and ran the benchmark, and
`run_82958ddc7a43` read the report. One run failed on disk. Two v1 runs cloned a repo and
stopped. Both replays stopped at the first check.

## Run notes

### `run_8ae9beffc1dc` — flask request context, plain source reading

Six tool calls, one turn, 24 s. The `nexus` MCP server was absent, so the agent searched
`/workspace` and `/lgr/state`, read `ctx.py`, `app.py` and `globals.py` with `rg`, and
answered with file and line references. The answer is correct: `wsgi_app()` pushes at
`app.py:1653` and pops in `finally` at `app.py:1666`. One call pulled 25,010 characters from
three files. One `rg` call failed (exit 1, no match).

### `run_11f6118539bf` — django clone only

Seven tool calls, 57 s. It cloned django (7,097 tracked files, commit `6a8248f`), searched
`/lgr/state`, `/root/.codex` and `/opt` for the Nexus binary, found nothing, and stopped.
Result: "Indexing and benchmarking are blocked".

### `run_5875714f8add` — failed on the disk limit

Twenty-three tool calls in two turns, 497 s, $0.181. It cloned Nexus-MCP and django, then
ran `uv venv` and `uv pip install nexus-mcp-ci`. That install pulled GPU PyTorch: `uv` cache
6.0 G, venv 3.1 G. The sandbox reached 4.99 GB. Then:

```
run.failed  used more than 10 GiB of disk; delete files in the workspace or home directory
```

The failure came after 371 s with no event. All clone and install work was lost, except the
kept sandbox. Three `du` calls failed because they named paths that did not exist.

### `run_5232d35b139d` — recovery, then 9.2 of 10 minutes spent on polling

This run restored the sandbox of `run_5875714f8add` (log at +60 s) and recovered by hand:
`uv cache clean`, remove django, `git clone --depth 1` of flask, CPU-only torch. Disk use
fell to 1.8 GB. It then built an index and ran the benchmark:

- 83 supported source files, 1,632 chunks, index build 267.3 s, index kept at `flask/.nexus/`
- 30-question benchmark: verdict "Strong fit"
- median tokens to the right file 26,988 → 1,390; first file 20 % → 93.3 %; top three
  43.3 % → 93.3 %
- MCP `search`, `find_symbol` and `graph` passed against the saved index

Cost of that result: 41 tool calls, two turns, 2.69 M input tokens, 552 s of a 600 s limit
($0.375, 49 % of the total spend for the day).

Polling is the problem:

- **21 of 41 tool calls were poll-like** (`tail`, `du -sh`, `ps`, `pgrep`). Six of them failed.
- Idle windows of 54.6 s, 47.5 s, 30.2 s and 26.5 s came from repeated checks with no new data.
- Turn 1 used 1,653,139 input tokens. Turn 2 added 1,034,732.

Then the run did the work twice. It read `benchmark/report.md` at +442 s and wrote the final
answer at +458 s. In the same turn (seq 70) it started a **second** `nexus-mcp-ci eval …
--keep-index`, plus 8 duplicate poll commands in 28 ms. That eval ran 93 s to the end of the
run. No event shows a read of its output.

### `run_82958ddc7a43` — reads the existing report

Three tool calls, 156 s. It restored the sandbox of `run_5232d35b139d`, read
`benchmark/report.json` and printed all 30 questions. Total 684,717 → 57,797 proxy tokens,
91.6 % fewer. It states the caveat: the cost column is a proxy at $1 per million input
tokens, not real billing. Latency improved 3.1 % in aggregate, and Grep won every
exact-name lookup.

### `run_4ae033dce2f8` and `run_543d63fc1751` — the v2 replays

Both are `metadata.kind: eval_replay` for `improvement_id: imp_69e338693512`. They replay
`run_11f6118539bf` and `run_8ae9beffc1dc`. Both took 9–10 s and ~22 k tokens. Both report
`succeeded` without doing the task:

- `run_4ae033dce2f8`: "Django has not been cloned, indexed, or benchmarked."
- `run_543d63fc1751`: "Per your instructions, I stopped before cloning or indexing Flask."

Cause: the replays started in a **fresh** sandbox. No `restored the sandbox of run …` log
exists, and the kept sandbox is 275 KB and 276 KB. The originals kept 14 MB and 312 MB. The
new v2 instruction says "if the MCP tools and the CLI are both missing, say so and stop", so
the agent obeyed a correct rule in the wrong environment.

## Findings

### P0-1 — the `nexus` MCP server never started, in all 7 runs

Every run logs the same warning about 1.5 s after start:

```
log  warn  MCP server nexus did not start: MCP client for `nexus` failed to start:
           MCP startup failed: No such file or directory (os error 2)
```

Agent version 1 and version 2 both declare `mcp_servers: [{name: "nexus", command:
"nexus-mcp-ci", args: []}]`. That binary is not on `PATH` in the sandbox image. The agent
then called `codex.list_mcp_resources` and got `{"resources": []}`. Two runs installed the
package with `uv` and continued. Three runs gave up. The agent's own tool surface is
unusable with this configuration.

### P0-2 — the v2 eval replay is invalid, so the improvement is untested

`imp_69e338693512` is the only pending improvement (`state: pending`, `traffic: 0`,
`runs_analyzed: 5`, `base_version: 1`, `candidate_version: 2`). It adds a "Known
environment" section and a "Working efficiently" section. One new rule tells the agent to
check once and to stop when the tools are missing.

Both replays ran without the base sandbox. The rule fired. The agent stopped in 9–10 s. The
run status says `succeeded`, so a naive score sees two cheap successes with no work done.
The two replays cannot support a decision on version 2 in either direction.

### P1-1 — the disk limit fails the main task, late

The default install brings GPU PyTorch. The `uv` cache reached 6.0 G and the venv 3.1 G. The
sandbox limit is 10 GiB. The failure arrives after all the clone and install work, and it
discards that work.

### P1-2 — polling and a duplicate eval dominate the most expensive run

`run_5232d35b139d` shows the pattern that the improvement targets. The evidence is in the
run notes above: 21 of 41 poll-like calls, four long idle windows, and a second eval that
nobody read. The same run hit 552 s of a 600 s limit and 2.69 M input tokens.

### P2-1 — context bloat on source reads

`run_8ae9beffc1dc` pulled 25,010 characters in one call. Turn 1 of `run_5232d35b139d` then
resent a large history, and the run reached 1.65 M input tokens before the benchmark
finished. The v2 rule "print only the functions you need in narrow line ranges (about 60
lines each)" is correct and justified.

### P2-2 — the benchmark result is sound, but keep the caveats

The flask result is worth publishing, with three limits:

- Token and cost columns are a proxy: real model cost was $0, and cost uses $1 per million
  input tokens.
- Latency gain is 3.1 % in aggregate. Grep is faster for exact-name lookups.
- The numbers come from one repo and one index build.

## Improvement review: `imp_69e338693512`

Change 1, rewrite the workflow. Evidence: 21 poll-like shell calls that re-checked the same
log, index directory and disk use (run_5232), six `du` failures, filesystem searches in
run_8ae9 and run_11f6, and a 25,010-character read. Verdict: **the evidence holds.** The new
text names the venv, CLI, source, results and index paths. It asks for a foreground eval with
a long timeout. It asks for a shallow clone and narrow reads. These match the observed waste.

Change 2, the stop rule. It is the rule that produced the empty replays. Verdict: **keep the
rule, fix the environment.** A correct environment (binary on `PATH`, venv present) makes
the rule harmless. A fresh sandbox plus a missing binary makes the rule fatal.

The improvement needs three things before approval:

1. Replay with `restored the sandbox of run …` in the log, or pre-provision the venv.
2. A trap that fails the replay when the workspace is empty, for example "no files under
   `/workspace` after 30 s".
3. A guard that fails fast when `mcp_server nexus` does not start.

## Cost

| Item | Value |
|---|---|
| Total cost | $0.765 |
| Input tokens | 3,480,004 |
| Cached input tokens | 3,346,259 (96.2 %) |
| Output tokens | 14,463 |
| Compute | 1,304.7 s (21.7 min) |
| Most expensive run | `run_5232d35b139d`, $0.375 (49 %) |
| Failed run cost | `run_5875714f8add`, $0.181 (24 %) |
| Cost of the two empty replays | $0.051 |

About 73 % of the spend went to the two runs that needed disk recovery, index build or
polling. Caching holds the price down: 96.2 % of input tokens were cached. A short,
single-turn run costs about $0.025, and that floor comes from the system prompt and the tool
schema.

## Actions

| Priority | Action | Evidence |
|---|---|---|
| 1 | Install `nexus-mcp-ci` in the sandbox image with a pinned version, or set an absolute MCP `command` | P0-1, all 7 runs |
| 2 | Restore the base sandbox in `eval_replay`, then rerun `imp_69e338693512` | P0-2, replays are 275 KB |
| 3 | Bake the disk fix into the image: CPU-only torch, `uv cache clean`, shallow clone | P1-1, 10 GiB failure |
| 4 | Approve the workflow change, after action 2 | P1-2, 21/41 poll calls |
| 5 | Add a harness check for a missing MCP server, and a check for an empty workspace | P0-1, P0-2 |
| 6 | Block a second `nexus-mcp-ci eval` when `benchmark/report.json` exists for the same commit | 93 s of wasted eval |

## Method and limits

The analysis reads the REST API only: run list, run objects, events and improvements. It
does not read the sandbox files or the model transcripts. `model.delta` events hold the
streamed text, and `tool.call.completed` holds the tool output, so the timeline reflects
what the agent saw.

Tool-call timing comes from `span_id` pairs, so a batched set of calls in one turn shows
near-zero duration. Counts and command text are exact. "Poll-like" means a command that
matches `tail`, `du -sh`, `ps` or `pgrep`.

Wall time is `finished_at` minus `started_at`. Cost and tokens come from the `usage` object
on each run.
