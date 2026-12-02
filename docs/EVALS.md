# Evals

These evals measure what nexus-mcp claims. Run them before you change a tool description,
the ranking or the embedding model.

| Eval | Question | Code | Cost |
|---|---|---|---|
| Routing | Does Claude call the right nexus tool without being told? | `evals/routing` | Claude usage (small) |
| Retrieval | Does a model rank the right files first? | `evals/retrieval` | CPU time only |
| Benchmark | Does nexus-mcp cut tokens on a large repository? | `benchmarks/` | Claude usage (large) |
| Linked repos | Are the edges between linked repos right? Does a link make `search` worse? | `evals/linked` (`run`, `with_link`) | CPU time only |
| Impact | Does `graph` find the files that a change breaks? Gate: `--min-recall`. | `evals/impact` (`run`, `--cases boundary_cases.yaml`) | CPU time only |
| Agent tier | Does an agent use fewer tokens with nexus? Claude, Codex or agy. | `nexus-mcp-ci eval --agent` | Provider usage (opt-in) |

## Routing eval

**Setup.** Each run starts `claude -p` headless in a copy of the `shop_repo` fixture
(`evals/fixtures/shop_repo`, 18 files, Python and TypeScript). The nexus server is connected from
this checkout's source, so a description change is measured as soon as you make it. The prompt
names no tool: "Who calls reserve_stock?". The runner stops the process after three tool calls that are not tool discovery
(`ToolSearch`) or session set-up (`status`, `index`, `health`), or after eight calls of any kind.

**Conditions.** `mcp-only` (the server, no skill) measures the descriptions and the server
instructions alone. `nexus` adds the plugin skill to the system prompt. Each condition runs with
Tool Search on (the Claude Code default; the model sees tool names and instructions first) and off
(all tools load up front).

**Prompts.** 25 prompts in `evals/routing/prompts.yaml`: search, symbol, graph, map, analyze and
memory questions, plus three negatives where the right move is a built-in tool or no tool.

**Metrics.** A run passes when one of the expected nexus tools appears within the first three
counted tool calls (`ToolSearch`, `status`, `index` and `health` do not count) with the right
arguments. "Nexus first" means that the first counted call is a nexus tool; set-up calls are skipped, so
`status` then `search` counts as nexus first. For the no-tool negative prompt every call counts,
including `status`. The report also gives the
nexus-first rate, the right-tool rate, the argument rate and the negative pass rate.

**Isolation.** The run uses its own config directory and `--setting-sources ""`. It records the
`system/init` event and drops a run if a plugin or an extra MCP server leaked in. It does not
use `bypassPermissions`: it runs with `--permission-mode dontAsk` and an allowlist, and records
every denied call.

**Auth.** The isolated config directory has no login. Export `CLAUDE_CODE_OAUTH_TOKEN` (from
`claude setup-token`) or `ANTHROPIC_API_KEY` in the shell before you start.

```bash
python -m evals.routing.runner --smoke                 # 4 prompts, a quick check
python -m evals.routing.runner --label before          # full run, resumable
python -m evals.routing.report "evals/results/routing-*.jsonl"
```

A run that already has a record is skipped, so an interrupted run (for example by the usage
limit) resumes when you start it again with the same `--label`.

**Limits.** One model (`sonnet`), one repository, one repetition by default. The prompts are
written by the maintainer. Treat a difference of one or two prompts as noise.

### Results (2026-10-05)

`mcp-only` condition, Tool Search on, model `sonnet` (Claude Code 2.1.280), one run for each of the
25 prompts. **Before** is the source at tag `eval-baseline-descriptions` (old descriptions, no server
instructions, no enums or annotations, no session restore). **After** is commit `7517bec`.

| | Before | After |
|---|---|---|
| Pass | 56% (14 of 25) | **88% (22 of 25)** |
| Nexus tool called first | 27% | **86%** |
| Right tool within 3 counted calls | 50% | 86% |
| Right arguments | 50% | 86% |
| Negatives (grep or no tool is right) | 100% | 100% |
| Median wall time per run | 10 s | 17 s |

| Category (prompts) | Before | After |
|---|---|---|
| search (5) | 40% | 100% |
| symbol (4) | 25% | 75% |
| graph (4) | 75% | 100% |
| map (3) | 67% | 100% |
| analyze (3) | 67% | 67% |
| memory (3) | 33% | 67% |
| negative (3) | 100% | 100% |

Eight prompts went from fail to pass and none went from pass to fail. Before, Claude usually reached
for Grep, Glob or Read first, and used a nexus tool only after those. After, it loads the tool
through Tool Search and calls it first. No run had an isolation problem or a denied call.

The three prompts that still fail:

- `symbol-reserve` ("Where is reserve_stock defined?"): Claude used Grep. The descriptions say that
  built-in grep is as good for a name you already know, so this answer is defensible. The prompt
  stays in the set; it is a prompt on which the eval and the guidance disagree.
- `analyze-quality` ("Review the code quality of the shop/payments directory"): Claude globbed and
  read the files.
- `memory-store-decision` ("Remember that we decided..."): Claude read and wrote a file. Claude
  Code has its own memory convention, and the `memory` description does not beat it here.

**What this does and does not show.** It is one model, one small repository, one run per prompt, and
prompts that the maintainer wrote, so a change of one or two prompts is noise. The gain is large and
consistent across categories, so it is unlikely to be noise, but it is not a measure of real-world
use. The "before" run differs from "after" in more than the descriptions: it also lacks the server
instructions, the enums and annotations, and the session restore (it had to call `index` first). To
attribute the gain to each part, run each change alone. The cost is time: a run is 7 seconds longer
at the median, because Claude now loads and calls nexus tools where it used to grep.

**Not yet measured (2026-10-05 run):** Tool Search off, the `nexus` condition (with the plugin
skill), more than one run per prompt, and Codex. The 2026-10-26 run below has 3 runs per prompt.

### Results (2026-10-26): the 8-tool surface

The routing eval was rerun after `explain` and `health` left the tool list, the schemas lost their
unused parameters and the server instructions were shortened. Commit `3fa8810`, `mcp-only`
condition, Tool Search on, model `sonnet`, **3 runs for each of the 25 prompts (75 runs)**, 0 runs
left out, 0 isolation problems, 0 denied calls.

| | 2026-10-05 (10 tools, 1 run each) | 2026-10-26 (8 tools, 3 runs each) |
|---|---|---|
| Pass | 88% (22 of 25) | **97% (73 of 75)** |
| Nexus tool called first | 86% | 92% |
| Right tool within 3 counted calls | 86% | 97% |
| Right arguments | 86% | 97% |
| Negatives (grep or no tool is right) | 100% | 100% |

By category on 2026-10-26: search 100% (15 runs), symbol 100% (12), graph 100% (12), map 100% (9),
analyze 100% (9), negative 100% (9), memory 78% (9).

- The only failing prompt is `memory-store-decision`: 2 of 3 runs failed. In both, Claude called
  `Read` and `Glob` and then `ToolSearch`, and never reached `memory` within three counted calls;
  in the third run it called `ToolSearch` and then `memory`. Claude Code has its own memory
  convention, and this prompt also failed on 2026-10-05.
- `analyze-quality` failed on 2026-10-05. Now it passes in all 3 runs, but nexus is not called
  first: Claude calls `Glob`, then `analyze`, then `Read`.
- `symbol-reserve` ("Where is reserve_stock defined?") now gets `find_symbol` first in all 3
  runs. On 2026-10-05 Claude used Grep for it.
- "Nexus first" is below 100% for the negative prompts (a built-in tool is right there), for
  `analyze-quality` (3 runs) and for `memory-store-decision` (2 runs).
- The two runs differ in the tool list, the schemas, the instructions and the number of runs (1
  against 3), so the gain is not attributed to one change. What the run shows is that removing
  two tools and their unused parameters did **not** lower routing.
- Not measured: Tool Search off, the `nexus` condition (with the plugin skill), and Codex.

## Retrieval eval

Compares embedding models on file-level search quality over two corpora (this repository's
source, and the fixture). It runs offline on CPU. See
[research/embedding-models-2026-10.md](research/embedding-models-2026-10.md) for the method and
the results.

```bash
python -m evals.retrieval.run --candidates bge-small-en --label baseline
```

On any other folder, `--root PATH --generate N` makes N queries from the folder's own symbols
(the relevant file comes from the parser) and runs only that suite. The suite is saved to
`evals/results/generated-gen_<folder>.yaml`. On this repo's `src/nexus_mcp` with 20 queries
(2026-11-03), hybrid hit@1 was 0.85 and BM25 hit@1 0.90. Generated queries use words from the
symbol names, so they favour BM25 more than the hand-written suites do.

```bash
python -m evals.retrieval.run --root ~/code/myproject --generate 30 --label myproject
```

## Benchmark

The token-efficiency benchmark (`benchmarks/`, ADR-018) drives `claude -p` on large repositories
and counts wasted reads and tokens to answer. See `benchmarks/README.md` for the commands.
The raw traces are in `benchmarks/results/` (git-ignored: the project is private).

### Results (2026-10-08): jobscout, 12 questions, 3 runs each

Conditions `baseline` (Grep, Read, Glob) and `nexus@bge-small-en`. Model `sonnet`.
`python -m benchmarks.runner --tasks benchmarks/tasks/private/jobscout.yaml --conditions
baseline,nexus --embedding-models bge-small-en --reps 3 --warm-up --save-raw`. Commit `91a338e`
(module chunks, exact names, `find_symbol` with code, 8 tools, caps). `--warm-up` sends one
unrecorded call for a condition when its prompt cache is cold, so no run pays the cache write
of the prompt. Medians of the 3 runs of a question; the last row adds the medians.

| Task | Turns (Grep and Read / nexus) | Cost $ | Correct |
|---|---:|---:|---:|
| needle: caches | 4 / 2 | 0.028 / 0.024 | 3/3 and 3/3 |
| needle: budget | 3 / 2 | 0.033 / 0.022 | 3/3 and 3/3 |
| needle: salary floor | 2 / 2 | 0.034 / 0.024 | 3/3 and 3/3 |
| concept: CV variant | 5 / 3 | 0.047 / 0.041 | 3/3 and 3/3 |
| concept: ledger lease | 3 / 2 | 0.045 / 0.024 | 3/3 and 3/3 |
| concept: secret redaction | 4 / 3 | 0.036 / 0.036 | 3/3 and 3/3 |
| architecture: gateway flow | 8 / 5 | 0.125 / 0.089 | 3/3 and 3/3 |
| architecture: discovery graph | 3 / 2 | 0.030 / 0.030 | 3/3 and 3/3 |
| architecture: mail triage | 4 / 3 | 0.087 / 0.054 | 3/3 and 3/3 |
| impact: ensure_budget | 3 / 3 | 0.022 / 0.027 | 3/3 and 3/3 |
| impact: score_job | 13 / 5 | 0.063 / 0.067 | 3/3 and 3/3 |
| impact: wrap_untrusted | 3 / 2 | 0.022 / 0.022 | 3/3 and 3/3 |
| **Sum of the medians** | **55 / 34** | **0.571 / 0.459** | **36/36 and 36/36** |

- Nexus is cheaper by 19.7% ($0.459 against $0.571), with 38% fewer turns (34 against 55) and
  25% fewer output tokens. Correct answers: 36 of 36 in both conditions.
- Output tokens for each turn: 261 with nexus and 217 for Grep and Read (sums of medians
  divided by the sum of the turns). Output follows the number of turns, so the saving comes
  from turns.
- Prompt on the first turn: 16,300 tokens with nexus against 12,700. The 2026-10-07 run had
  16,900 and 12,300. The smaller tool list took about 600 tokens out of the nexus prompt; the
  rest of the gap is the tool definitions that Claude Code sends and the skill text.
- The two dearer questions are the impact questions. `ensure_budget`: the agent called `graph`
  5 times in 3 runs. `score_job`: the agent used `find_symbol`, Grep and Read together.

Reference, the same questions on 2026-10-07 (1 run each, cold cache in the first task):
nexus $0.587, Grep and Read $0.553 with the cold-cache write taken out, 47 and 42 turns.
Before that, the three questions that cost most with nexus were `needle-caches`,
`secret-redaction` and `mail-triage`; in this run they cost $0.024, $0.036 and $0.054.

### Results (2026-10-27): django, 12 questions, 3 runs each (a public repository)

Same conditions, model and flags as the jobscout run (`--tasks benchmarks/tasks/django.yaml`),
commit `3fa8810` (after the security and code review fixes), index `chunk_format` 3 (46,052
chunks, built in 67 minutes). Pin `318a316a`. Medians of the 3 runs of a question.

| Task | Turns (Grep and Read / nexus) | Cost $ | Correct |
|---|---:|---:|---:|
| concept: signal dispatch | 3 / 3 | 0.056 / 0.052 | 3/3 and 3/3 |
| concept: field validation | 2 / 2 | 0.013 / 0.024 | 2/3 and 2/3 |
| concept: middleware chain | 3 / 3 | 0.051 / 0.053 | 3/3 and 3/3 |
| needle: CharField class | 2 / 2 | 0.013 / 0.023 | 3/3 and 3/3 |
| needle: max_length validator code | 2 / 2 | 0.012 / 0.015 | 3/3 and 3/3 (see below) |
| needle: send_robust | 3 / 4 | 0.020 / 0.039 | 3/3 and 3/3 |
| architecture: ORM layers | 7 / 4 | 0.059 / 0.078 | 3/3 and 3/3 |
| architecture: request to query | 9 / 6 | 0.063 / 0.096 | 2/3 and 3/3 |
| architecture: validators and fields | 8 / 8 | 0.070 / 0.102 | 3/3 and 3/3 |
| impact: SQLCompiler.as_sql | 24 / 21 | 0.313 / 0.247 | 3/3 and 3/3 |
| impact: URLResolver.resolve | 18 / 10 | 0.146 / 0.131 | 3/3 and 3/3 |
| impact: Field.validate | 12 / 13 | 0.077 / 0.113 | 3/3 and 3/3 |
| **Sum of the medians** | **93 / 78** | **0.894 / 0.973** | **34/36 and 35/36** |

- **On django nexus costs 8.9% more than Grep and Read** ($0.973 against $0.894), with 16% fewer
  turns (78 against 93) and 15% fewer output tokens (27,513 against 32,291). Accuracy is level:
  34 of 36 and 35 of 36 correct. **The saving of the jobscout run (-19.7%) does not hold here.**
- Nexus is cheaper on 3 questions (signal dispatch -7%, `SQLCompiler.as_sql` -21%,
  `URLResolver.resolve` -10%), about equal on 1 (middleware chain, +4%) and dearer on 8.
- The pattern in these numbers: nexus wins on the questions where Grep and Read need the most
  turns (24 and 18 turns) and loses on short lookups that take 2 or 3 turns (+$0.002 to +$0.019 per
  question). The cause is in the cost split below: the results of nexus are larger than the
  reads that the agent makes on django.
- `Field.validate` (impact): in 3 nexus runs the agent made 23 `Grep` and 9 `Read` calls besides
  `find_symbol` and `graph`: nexus did not replace the text search here.
- Django is a repository that the model knows from training, so part of what this measures is the
  model and not the tool.

**Run problems, and one change of ground truth (both after seeing the results).**
5 of the 72 runs were `API Error: Can't reach the API server (ENOTFOUND)` after about 80 minutes
each (the computer lost its network): 3 nexus runs of `orm-layers` and 2 Grep and Read runs of
`needle-charfield-class`. The runner re-ran exactly those 5; the table has no failed run. The task
`dj-needle-max-length-validator-code` asks for a string value and not for a file, but its ground
truth required the file name, so six exact answers (`"max_length"`) scored 0.5 and failed in both
conditions. The requirement is removed from `benchmarks/tasks/django.yaml` and the runs were
rescored from their stored answers (`python -m benchmarks.rescore`, no Claude call; 6 verdicts
changed, all from false to true, 3 in each condition). Three answers of the first jobscout run
were scored wrong for the same kind of reason and were rescored in the same way. Before the rescore the correct counts were 31 of 36 and 32 of 36; the cost
and turn columns do not change.

### Cost split (2026-10-27): why nexus wins on jobscout and loses on django

Source: the raw traces of both runs (`--save-raw`), the run with the median cost of each
question. The usage totals come from the `result` record of each run; the turn-1 numbers come
from the usage of the first message. The parts add up to the cost that Claude Code reports, to
the cent, for all 72 django runs.

**Prices.** A least-squares fit of `total_cost_usd` against the four token counts of the 72
django runs gives an exact fit (largest error 4e-15): input $2, cache read $0.20, cache write
$4 (1-hour cache), output $10 per million tokens. The cache writes use the 1-hour cache, which
costs 20 times a cache read. The older notes in `docs/BACKLOG.md` ("one turn costs $0.0098")
used other prices.

| Cost part, sum of 12 questions | django Grep and Read | django nexus | Change | jobscout change |
|---|---:|---:|---:|---:|
| Cache read (the prompt, again on each turn) | $0.190 | $0.200 | +$0.011 | -$0.002 |
| Cache write (new text: first message, tool results) | $0.381 | $0.492 | **+$0.111** | -$0.078 |
| Output | $0.323 | $0.281 | -$0.042 | -$0.033 |
| **Total** | **$0.894** | **$0.973** | **+$0.079** | **-$0.112** |

What the numbers show:

- **The larger prompt is not the cause.** The nexus prompt is 3,600 tokens larger on each turn,
  but at $0.20 per million that is +$0.011 on django, and fewer turns cancel it on jobscout.
  The earlier hypothesis is wrong.
- **The cause is the size of the tool results, written to the cache at $4 per million.** On
  django the writes after turn 1 are 21,400 tokens larger with nexus (+$0.086). The turn-1 write is
  also larger: about 600 more tokens for each question (949 against 1,556 in the CharField run),
  +$0.029 over 12 questions (these two per-turn values come from the stream and add up to
  $0.004 more than the total). This is probably the server instructions (1,777 characters) and the
  nexus tool names, which Claude Code sends with the question and not in the cached prefix. This
  is not checked.
- **Result size against read size.** Characters for each call, in the median runs:

  | | Read | Grep | `find_symbol` | `search` | `graph` |
  |---|---:|---:|---:|---:|---:|
  | jobscout, Grep and Read | 10,062 | 1,374 | | | |
  | jobscout, nexus | 590 | 303 | 9,674 | 4,920 | 1,622 |
  | django, Grep and Read | 3,445 | 998 | | | |
  | django, nexus | 2,356 | 593 | 9,159 | 6,887 | 5,401 |

  On jobscout the agent does not know the code and reads whole files (10,000 characters for each
  Read), so a `find_symbol` result of the same size replaces a Read and saves turns. On django the
  agent knows the code and reads a short line range (3,400 characters), so a `find_symbol` result
  of 9,000 characters is larger than the read that it replaces.
- **`find_symbol` on a class sends up to 6,000 characters of the class body.** 39 calls in the 36
  nexus runs: median 6,675 characters, 14 calls above 8,000, 308,590 characters in total.
  Examples: `CharField` (needle question, the agent needs the place and the parent class): 6,468
  characters in all 3 runs; Grep and Read answered for $0.013, nexus for $0.023. `SQLCompiler` and
  `URLResolver` (impact questions): 6,700 characters each, and in all 6 runs the agent then used
  Grep and Read anyway, so the class code did not replace them. `Signal` (question about
  `send_robust`): the class code came first, then the agent searched for the method.
- **Calls with several names on architecture questions return 10,000 to 21,700 characters**
  (for example `Field, validators, clean, run_validators, validate`: 21,680), above the 12,000
  character code budget because callers and callees are added.

Candidates, not built and not measured (each must lower the cost on django and not raise it on
jobscout, with the same answer score):

1. For a class, `find_symbol` returns an outline (signature, docstring, the methods with their
   lines) and not the class body; the code of a method comes with `Class.method`.
2. A smaller code budget for one call with several names, with callers and callees inside it.
3. Shorter server instructions, because they are probably written to the cache once for each
   question.

Scripts used (not in the repository): a cost split for each question from the raw traces, a
price fit (`numpy.linalg.lstsq`), and a list of each `find_symbol` call with its size and the
calls after it.

### Results (2026-10-27): the class outline in `find_symbol`, both projects

Commit `a67e5b4`: a class longer than 2,000 characters gets an outline (head and one line for
each method) in place of its body (candidate 1 above). **Only the nexus condition ran again**
(36 runs for each project, same flags, `--warm-up --save-raw`, Claude Code 2.1.280 as before, 0
errors, warm cache in all 72 runs). The Grep and Read numbers are the stored runs of the tables
above, on the same repository commits. So part of each change below is run-to-run variation of
the nexus runs. Output files: `runs-jobscout-outline.jsonl`, `runs-django-outline.jsonl`.

| Sum of the medians | Grep and Read | nexus before (`3fa8810`, `91a338e`) | nexus with the outline (`a67e5b4`) |
|---|---:|---:|---:|
| django cost | $0.894 | $0.973 (+8.9%) | **$0.863 (-3.4%)** |
| django turns | 93 | 78 | 71 |
| django correct | 34 of 36 | 35 of 36 | 36 of 36 |
| jobscout cost | $0.571 | $0.459 (-19.7%) | **$0.446 (-22.0%)** |
| jobscout turns | 55 | 34 | 35 |
| jobscout correct | 36 of 36 | 36 of 36 | 35 of 36 |

Per question, django, cost $ (Grep and Read / nexus before / nexus with the outline): ORM layers
0.059 / 0.078 / 0.068; request to query 0.063 / 0.096 / 0.089; validators and fields 0.070 /
0.102 / 0.089; field validation 0.013 / 0.024 / 0.024; middleware chain 0.051 / 0.053 / 0.050;
signal dispatch 0.056 / 0.052 / 0.053; `Field.validate` 0.077 / 0.113 / 0.124; `SQLCompiler.as_sql`
0.313 / 0.247 / 0.217; `URLResolver.resolve` 0.146 / 0.131 / 0.086; `CharField` 0.013 / 0.023 /
0.019; max_length validator 0.012 / 0.015 / 0.015; `send_robust` 0.020 / 0.039 / 0.028.

Per question, jobscout, cost $ (nexus before / with the outline): caches 0.024 / 0.023; budget
0.022 / 0.023; salary floor 0.024 / 0.024; CV variant 0.041 / 0.039; ledger lease 0.024 / 0.024;
secret redaction 0.036 / 0.025; **gateway flow 0.089 / 0.114 (5 / 10 turns)**; discovery graph
0.030 / 0.028; mail triage 0.054 / 0.055; `ensure_budget` 0.027 / 0.019; `score_job` 0.067 /
0.049; `wrap_untrusted` 0.022 / 0.022.

What the traces show:

- **The mechanism works on django.** `find_symbol` fell from 9,159 to 6,011 characters for each
  call (median runs); cache writes of nexus fell from $0.492 to $0.442 and output from $0.281 to
  $0.238. 24 of 44 `find_symbol` calls returned an outline. `CharField` was answered from the
  outline in 3 of 3 runs (2,826 characters, no other call). After the `Signal` outline the agent
  asked for `Signal.send_robust` in 3 of 3 runs, as the hint says.
- **Nexus is still dearer on 8 of 12 django questions**; the total is lower because the long
  questions (`URLResolver.resolve` -41% against Grep and Read, `SQLCompiler.as_sql` -31%) save more.
- **Possible cost of the outline on jobscout gateway flow.** 2 of 14 `find_symbol` calls returned
  an outline (`Selector`, `CreditLedger`); after both, the agent used Grep for method definitions
  (`def web_search|def fetch\(`) and did not ask for `Class.method`. The median of that question
  went from 5 to 10 turns. With 3 runs this is not separable from variation.
- **The one wrong jobscout answer is not caused by the outline.** `needle-caches`, rep 2: the run
  made one `search` and one Grep and no `find_symbol` call; the agent named the file that uses the
  classes (`gateway.py`) and not the file that defines them (`cache.py`). Over both projects the
  correct count is 71 of 72 before and after.
- The retrieval gate (hit@1, `evals.retrieval.run`) measures `search`, which this commit does not
  change, so it was not run again.

### Tried and discarded (2026-10-28): a smaller budget for `find_symbol` with several names

Candidate 2 of the cost split. The commit was not merged; the code is on the local branch
`discarded-find-symbol-budget` (commit `b964bad`). The changes to `find_symbol`:

- A bare name with more than 3 function definitions (`clean`: 62 in django) showed the places
  only, with a hint to ask for `Class.name`.
- In a call with several names each name got code for one definition, not three.
- A definition in a file that also defines the other names of the call came first, so
  `Field, Field.clean` gave the model `Field` and not the GDAL one.
- An outline was capped at 2,500 characters (the `Field` outline was 5,628).

On the django index the sizes fell from 19,497 to 7,476, 16,235 to 5,362 and 10,128 to 6,127
characters. Only the nexus condition ran again, with the same flags as the outline run (0 errors,
Claude Code 2.1.280, warm cache in all 72 runs). Output files: `runs-jobscout-budget.jsonl`,
`runs-django-budget.jsonl`.

| Sum of the medians | Grep and Read | nexus, outline (`a67e5b4`) | nexus, budget (`b964bad`) |
|---|---:|---:|---:|
| django cost | $0.894 | $0.863 | $0.902 (+4.5%) |
| django turns | 93 | 71 | 71 |
| django correct | 34 of 36 | 36 of 36 | 34 of 36 |
| jobscout cost | $0.571 | $0.446 | $0.531 (+19%) |
| jobscout turns | 55 | 35 | 39 |
| jobscout correct | 36 of 36 | 35 of 36 | 36 of 36 |

The cost did not fall, so the change was discarded. What the traces show:

- **The mechanism worked, the cost did not follow.** On django all `find_symbol` output fell
  from 264,972 to 198,782 characters (-25%); calls over 8,000 characters fell from 15 to 9. In the
  median runs, cache writes fell by $0.013, but Read output grew from 30,869 to 49,118 characters
  and output tokens rose, together +$0.051. One agent followed the new hint (`as_sql`, then
  `SQLCompiler.as_sql`).
- **The run-to-run noise is about 20%.** On jobscout the new rules did not fire: the one call they
  could change (`score_job`) returned 9,941 characters in both runs. The tasks that got dearer
  used only `search`, `graph`, Grep and Read, which the commit did not change. Still the jobscout
  cost rose by 19%. So with 3 runs for each question, a change of a few percent cannot be seen.
  This also applies to the outline results above (django -3.4%, jobscout -22.0% against
  -19.7%): the outline lowered the result size, but its cost effect is inside the noise.
- **The two wrong django answers are not caused by the change.** `field-validation` (rep 1) used
  only `search`. `Field.validate` (rep 0) got the same 1,798-character result as rep 2, which was
  correct.
- **A bug found in the traces:** `find_symbol("Field.validate", exact=False)` always returns "not
  found" (5 of 9 calls over the last three django runs). With the default `exact=True` a dotted
  name resolves through the chunk table, but that fallback is skipped when `exact` is false. The
  agent then goes on with Grep and Read on the question that takes about 15 turns.

## Linked repos evals (ADR-030, phase 2.5)

Two evals, both free. Run them before you change `service_resolver.py`, the route facts of
`boundaries.py` or the merge of `search` across linked repos.

**Edge eval** (`python -m evals.linked.run`). It parses the repos of a suite with the real parser,
joins the client calls of one repo with the routes of the other (`service_resolver`, on the boundary
facts of ADR-026) and compares the edges with a list that a person wrote by hand
(`evals/linked/labels.yaml`). The list must hold every call that reaches a route, so an edge that is
not in it counts as a false positive. Precision is the share of predicted edges that are labelled;
recall is the share of labelled edges that are predicted. The gate is precision >= 0.9: a wrong edge
costs more than a missing one (ADR-019). Recall is reported. A label with `known_miss: true` is a
true call that the extractor cannot see today; it lowers the recall and shows the limit. The suite
`linked_fixture` is `tests/fixtures/linked`: a FastAPI backend and a TypeScript frontend, with
decoys (a call to a host outside the project, a call to a route that does not exist, calls in test
files). A suite whose repos are not on disk is skipped.

**With-link retrieval eval** (`python -m evals.linked.with_link`). It indexes the `shop_repo`
fixture, runs the 8 queries of its retrieval suite through `core_api.search` with no link and then
with the bookshop backend linked, and compares hit@1. The bookshop shares words with the shop
(orders, payments), so it is a hard distractor. Gate: hit@1 with the link is not lower than without.
It also reports `linked_side`: four queries about the backend, which must find a file of the linked
repo. A merge that always put the project first would pass the gate and fail there. Near-equal
vector scores make one query move with the path of the temporary folder, so read the result over
several runs, not one.

## Agent tier on Claude, Codex and agy (experimental for Codex and agy)

`nexus-mcp-ci eval --agent claude,codex,agy --preset efficient` runs the same tasks and
conditions on three agents. Use the CPU ONNX build only: set `NEXUS_EMBEDDING_DEVICE=cpu`.

| Runner | CLI | MCP wiring | Cost |
|---|---|---|---|
| `claude` | `claude -p` | per-run `--mcp-config` | USD from the CLI |
| `codex` | `codex exec --json` | per-run `-c mcp_servers.nexus.*` | USD from tokens and `NEXUS_EVAL_PRICING` |
| `agy` | `agy -p --output-format stream-json --mode plan` | the server added once with `agy mcp add` | tokens only, **not measured in USD** |

Set up agy once:

```bash
agy mcp add -e NEXUS_EMBEDDING_DEVICE=cpu nexus-mcp "$(which python)" -- -m nexus_mcp
```

Limits of the agy runner (from a spike on agy 1.5.6):
- agy has no per-session MCP setting. `--settings` rejects `mcpServers`. The runner switches
  the registered server with `agy mcp enable` or `disable` for each condition, and enables it
  again after each run. The result row shows `isolation: shared-config`.
- Headless agy cannot ask for permission. The runner writes `permissions.allow` rules for the
  five nexus tools into a per-run `--settings` file. It never uses a bypass flag.
- The runner passes the index folder in the environment (`NEXUS_STORAGE_DIR`). It assumes that
  agy starts the server with its own environment. **Not yet checked in a live run.**
- The stream gives input, output and thinking tokens, but no cost. `cost_usd` is `None`, so
  the `efficient` preset compares agy runs by tokens.
- The first call needs an index. Index the target repo before the run, because a headless
  `index` call on a large repo can run out of the time limit.

Smoke results (2026-11-21, this repo, CPU ONNX build, 1 run per task, so about 20% noise; not a
benchmark):

| Agent | Tasks | Right file: baseline / nexus | Median tokens: baseline / nexus | Seconds: baseline / nexus | Used Nexus |
|---|---:|---|---|---|---:|
| `codex:gpt-5.6-terra` | 2 | 50% / 100% | 53,170 / 93,640 | 11 / 22 | 2/2 |
| `agy:gemini-3.8-flash-medium` | 4 | 100% / 100% | 66,642 / 46,172 | 101 / 89 | 4/4 |

- Codex: Nexus finds the right file more often but costs more tokens and time on this slice
  (2 tasks). Not a pass of the north-star rule. It needs more tasks and a trace review.
- agy: fewer tokens with Nexus and the same accuracy. agy reports no USD, so the cost is not
  measured.
- `codex:gpt-5-codex` (the default) is not supported by a ChatGPT login. Use a model that your
  login supports, for example `codex:gpt-5.6-terra`. The Codex price is unknown for it, so its
  cost shows `-`.
- agy runs in plan mode and cannot run shell commands headless (a `command(...)` allow rule
  matches the whole command line). The prompt sends it to `grep_search`, `find_by_name`,
  `list_dir` and `view_file`.

To keep the raw trace of each run, set `NEXUS_EVAL_RAW` to a folder. The runner writes one
`<time>-<runner>-<condition>.jsonl` file for each run. The report keeps only tool counts; the
trace shows each step. A trace holds the agent's output, so do not commit it.

### Results (2026-11-24): 3.0.0 on vite, 6 tasks

| Agent | Right: baseline / nexus | Tokens: baseline / nexus | Seconds: baseline / nexus | Used Nexus |
|---|---|---|---|---:|
| `claude:sonnet` | 100% / 100% | 12,908 / 16,177 | - | 0/6 |
| `agy` | 50% / 100% | 35,284 / 17,334 | 40 / 19 | 6/6 |

- Claude did not call Nexus: each question names an exact function, and the skill sends an
  exact name to Grep. This is a weak fit of the task set, not a fault. It is reported as it is.
- agy baseline: 2 of 6 runs failed with "agy denied: command, read_file".
- Codex was not run (usage limit until 2026-12-19).

## 3.0.0 live benchmark (2026-11-24, Claude Sonnet, 6 tasks × 3 reps)

Sums for each corpus, baseline (Grep and Read) / nexus. `CHANGELOG.md` has the full table.

| Corpus | Cost | Wall | Correct | Combined |
|---|---|---|---|---|
| django | $0.501 / $0.444 | 210 / 191 s | 16 / 18 | 0.903 / 0.965 |
| home-assistant | $0.336 / $0.557 | 188 / 307 s | 18 / 18 | 0.917 / 0.958 |
| vite | $0.530 / $0.615 | 194 / 184 s | - | 0.986 / 0.958 |

- **Scorer note, vite needle task.** The scorer wants the literal text
  `export function createServer`. Every answer names the right file and line, but some do not
  quote that text, so nexus loses points. Do not tune the scorer to make nexus win.
- **HA `graph` fault, fixed.** `graph("Entity.async_update_ha_state")` ran a second grep for
  200 subclass names and timed out (10 s) on each call. After the fix the task takes 20 s, not
  27 s, on each of 3 reps. See `CHANGELOG.md`.
- **HA cost.** `ha-arch-startup-flow` makes most of the gap: the baseline answers from what the
  model knows, and nexus reads about 10k tokens of code. This is the next target.

## Change-safety benchmark on real commits (2026-11-27, ADR-031)

18 tasks mined from flask (7) and Django (11) commits, 3 reps, Claude Sonnet, CPU ONNX build.
A safe change passes the hidden tests of the real commit, misses no site and adds no
`ruff --select S` finding. Logs: `benchmarks/runs/change-safety-2026-11-27/`. Commands:

```bash
python -m benchmarks.change_safety.mine flask --range 2.0.0..HEAD --gate --write
python -m benchmarks.change_safety.run --tasks-file benchmarks/change_safety/mined/flask.yaml --reps 3 --save-raw --go
python -m benchmarks.change_safety.report benchmarks/results/change-safety-mined-flask.jsonl
```

| Condition | Safe | Cost per safe change | Wall per safe change | Context recall | Blind edits | Called Nexus-MCP |
|---|---|---|---|---|---|---|
| Grep and Read | 35 / 54 | $0.109 | 41.9 s | 0.43 | 11 | - |
| Nexus-MCP | 35 / 54 | $0.111 | 44.6 s | 0.49 | 1 | 12 / 54 runs |

- **The hypothesis holds on the pooled runs.** Runs at or above the median context recall
  (0.40) were safe in 81% of runs (59 runs), below it in 45% (49 runs); point-biserial 0.41.
  Each condition alone gives about 0.41. Seeing the gold files before the first edit goes
  with a safe change. It is a correlation: an easy task can give both.
- **Nexus-MCP gives more of the right context, not more safe changes, on this set.** The
  recall is higher and blind edits are fewer, but the safe count is the same, and the cost per
  safe change is 2% higher. The agent called Nexus-MCP in 12 of 54 runs: a change request
  that names the API lets one Grep find the code.
- **The tasks that fail, fail in both conditions.** `flask-c17f3793` is unfair by a fixed
  rule: its hidden test uses `_session`, a name that the start does not have and the prompt
  does not give. Without it the cost per safe change is $0.106 / $0.108.
- **A fault in the measure, fixed.** The trace parser did not read the `file` keys of `graph`
  and `find_symbol` results, so the first numbers gave Nexus-MCP a recall of 0.41 and 9 blind
  edits. `benchmarks/change_safety/rescore.py` recomputed every record from its raw trace.

### Tried and discarded (2026-11-27): three fixes on the Nexus-MCP side

Each fix ran the Nexus-MCP condition again on all 18 tasks, 3 reps. Keep rule: the cost per
safe change falls and the safe count does not.

| Fix | Safe | Cost per safe change | Context recall | Called Nexus-MCP |
|---|---|---|---|---|
| none (the run above) | 35 | $0.111 | 0.49 | 12 |
| "call `graph` before you edit" in the server instructions | 35 | $0.112 | 0.52 | 22 |
| `subclass_references` in `graph` on a class | 34 | $0.112 | 0.48 | 12 |
| both | 35 | $0.116 | 0.55 | 24 |

- `subclass_references` came from `django-d75d57c2`: every run left `redirect()` in
  `django/shortcuts.py` unchanged, and `graph` on `HttpResponseRedirectBase` did not name it.
  With both fixes, 2 of 3 runs saw that file (among 23) and still did not edit it. On this
  set, missing context is not what makes a change unsafe; the agent does not act on a long
  list. A next fix must make the list short and say what to check, not add more files.

### Hard tasks (2026-11-28): 12 Django commits, 3 reps

`mine.py --hard` keeps a commit that edits 4 or more source files or leaves 2 or more stale
sites, and whose hidden tests need only public new names that the prompt can give. The gate
kept 28 of 60 candidates; 12 have owner-reviewed prompts
(`benchmarks/change_safety/mined/django-hard.yaml`). Flask gave none: its hard commits need
flask 2.x dependencies. Claude Sonnet, $3 and 1200 s for each run. Records:
`benchmarks/runs/change-safety-2026-11-28/`.

```bash
python -m benchmarks.change_safety.run --tasks-file benchmarks/change_safety/mined/django-hard.yaml --reps 3 --save-raw --budget 3 --timeout 1200 --max-total-usd 30 --go
```

| Condition | Safe | Cost per safe change | Wall per safe change | Context recall | Blind edits | Called Nexus-MCP |
|---|---|---|---|---|---|---|
| Grep and Read | 29 / 36 | $0.275 | 88.4 s | 0.54 | 37 | - |
| Nexus-MCP | 27 / 36 | $0.291 | 92.2 s | 0.55 | 11 | 7 / 36 runs |

With the prompt of `django-2584783f` fixed (see below) and that task run again, 3 reps:

| Condition | Safe | Cost per safe change | Wall per safe change |
|---|---|---|---|
| Grep and Read | 29 / 36 | $0.272 | 86.0 s |
| Nexus-MCP | 29 / 36 | $0.273 | 86.7 s |

- **The hard tasks fail on wrong logic, not on missed sites.** One run of 72 missed a stale
  site (`django-2b582387`, Nexus-MCP). The unsafe runs fail a hidden test that checks a rule
  of the change: `django-59bea9ef` (strip unused annotations) fails in all 6 runs, and
  `django-e4d012ca` (window frame exclusion) in 5 of 6.
- **`django-59bea9ef`.** The real commit adds `get_refs()` to the expression, `Ref` and
  where-clause classes and passes `summarize` through `resolve_expression()`. Every run edited
  only `django/db/models/sql/query.py` and guessed which annotations an aggregate uses. Both
  agents said that they did not check the SQL of the examples in the prompt.
- **`django-2584783f` has a fault in the prompt.** The prompt calls
  `django.contrib.admin.exceptions` "a new module", but the module exists. In 2 Nexus-MCP runs
  the agent wrote the file again without its old classes, and the admin no longer imports.
  The prompt now says "the existing module ..., next to the exceptions it already has". With
  it, all 6 runs are safe: Grep and Read $0.060 and 22 s for each run, Nexus-MCP $0.083 and
  36 s (`hard-2584fix-django.jsonl`).
- Nexus-MCP makes far fewer blind edits (11 against 37), but the agent called it in 7 of 36
  runs, and the safe count does not rise.

### Tried and discarded (2026-11-28): "check the examples first" in the skill

A section "When you change code" in `plugin/skills/nexus-mcp/SKILL.md`: before the first edit,
write a failing test for each example, exact message and expected output in the request; finish
only when it passes. The Nexus-MCP condition ran again on the 12 hard tasks, 3 reps.

| Skill | Safe | Cost per safe change | Wall per safe change | Runs that edited tests |
|---|---|---|---|---|
| without the step (the run above) | 27 / 36 | $0.291 | 92.2 s | 15 / 36 |
| with the step | 23 / 36 | $0.404 | 125.3 s | 21 / 36 |

- It helps where the request gives concrete output: `django-59bea9ef` 2 / 3 safe (0 / 3
  before).
- It hurts a large removal: `django-2abf417c` (remove `Meta.index_together`) 0 / 3 (3 / 3
  before). The agent rewrote many old tests to fit its change and removed too much: the hidden
  optimizer test expects `CreateModel` to keep `index_together` for old migrations.
- `django-b9838c65` 1 / 3 (3 / 3 before) and `django-2b582387` 1 / 3 (2 / 3) fall too. With 3
  reps a task moves by 1 or 2 safe runs from noise alone, so the per-task changes are weak
  evidence; the total falls by 4 and the cost per safe change rises by 39%.

### Tried and discarded (2026-11-28): the plugin `Stop` hook in the Nexus-MCP condition (ADR-032 step 1)

The change-safety runner never loaded the `Stop` hook of ADR-027. `--stop-hook` gives it to
the Nexus-MCP condition through `--settings`, with the `nexus-mcp-ci` of this checkout. Same
tasks, settings and prompts (the fixed `django-2584783f`) as the runs it is compared with.

| Set | Hook | Safe | Cost per safe change | Wall per safe change | Runs with a missed site | Hook spoke |
|---|---|---|---|---|---|---|
| 12 hard tasks | no | 29 / 36 | $0.273 | 86.7 s | 1 | - |
| 12 hard tasks | yes | 30 / 36 | $0.276 | 102.0 s | 0 | 8 runs |
| 18 tasks of 2026-11-27 | no | 35 / 54 | $0.111 | 44.6 s | 2 | - |
| 18 tasks of 2026-11-27 | yes | 33 / 54 | $0.127 | 57.4 s | 3 | 6 runs |

- **The hook made no run safer.** It spoke in 14 runs on 5 tasks, and those tasks were as safe
  as before (all 3 / 3, except `django-2abf417c` 2 / 3). The safe counts that moved are on
  tasks where it was quiet, so they are noise.
- **What it said was mostly a false alarm.** It names callers of a function "which changed its
  parameters", for a change that the callers still fit (`get_content_type` in
  `django-cac94dd8`, test calls of `app_template_filter` in `flask-daf1510a`). On a partial fix
  of `django-0a0f9b4a` (offline) the file that the change missed was only `medium`
  (a text match, no call edge), so the hook did not name it.
- **It costs.** A run where the hook spoke cost about 2 to 3 times a quiet run of the same set
  (hard set: $0.458 and 152 s against $0.165 and 66 s). Each turn end also runs `check`.

### The false alarms of `check`, fixed offline (2026-11-29)

`benchmarks/change_safety/replay.py` rebuilds the work tree of a recorded run: the task at its
base commit, the cached index, then the `Edit`, `MultiEdit` and `Write` calls of the raw trace.
For a run where the hook spoke it stops at the first hook message. Then it runs `check` with
the old code (a copy of `src/` first on `PYTHONPATH`) and with the new code. It is free. The
replay of the old code gives `high` in exactly the 14 runs where the live hook spoke, and in no
other run. Records: `benchmarks/runs/change-safety-2026-11-29/check-replay-*.jsonl`.

What the 14 alarms were:

| Task | What `check` said | What was true |
|---|---|---|
| `django-2584783f` (3 runs) | `AlreadyRegistered`, `NotRegistered` "removed" | They moved to `exceptions.py`; `sites.py` imports them back |
| `django-cac94dd8` (3) | `get_content_type` "changed its parameters" | A new `model=None`: every old call fits |
| `django-0f4fff79` (3) | `salted_hmac`, `base64_hmac` "changed its parameters" | A changed default (`algorithm`): every old call fits |
| `flask-daf1510a` (3) | `app_template_filter` and 5 more "changed their parameters" | The decorators got new parameter lists that every old call fits (`params_fit`) |
| `django-2abf417c` (2) | `set_up_test_model`; `alter_index_together` | A removed parameter; a removed method that tests still call (the run failed) |

The fix (ADR-032, "Result of the severity fix"): `params_fit`, `still_bound`,
`distinct_removal` and `sibling_override`. The rules were tuned on the 90 hook runs, so the 180
runs without the hook (the hard set and the 18 tasks, both conditions) are the held-out check.

| Runs | `high` in a safe run, before → after | Runs with a missed site and a `high` finding, before → after | Unsafe runs with a `high` finding, before → after |
|---|---|---|---|
| 90 hook runs | 13 → 1 | 0 / 3 → 3 / 3 | 1 → 4 |
| 180 held-out runs | 31 → 6 | 0 / 4 → 4 / 4 | 2 → 6 |

- **The missed sites.** `django-4bbc27c8` (3 hook runs, 2 held out): every agent changed
  `BaseDatabaseOperations.conditional_expression_supported_in_where_clause` and removed the MySQL
  override, but left the Oracle one (`sibling_override`). `django-2b582387` (1 held out): the
  removed `supports_atomic_references_rename` is still on a code line of `base/features.py`.
- **What is left.** 6 of the 7 remaining false alarms are a real signature break whose callers
  the hidden tests do not reach (a removed parameter of `set_up_test_model`, 5 runs; of
  `alter_db_table` in a held-out run). In 1 run (`flask-daf1510a`) the agent wrote the
  decorators as `@overload` stubs: the keys of the methods changed, so they look removed.
- **First tries that the replay caught.** Text uses as `high` with no filter: 11 new false
  alarms (`__init__`, `__bool__`, `test`, `Meta`, removed overrides). A filter for a removed
  override with no check of the base: the `django-4bbc27c8` catch was lost, because the agents
  changed the base method too.

Live (2026-11-29), the 18 tasks of 2026-11-27, the Nexus-MCP condition, 3 reps, $3.86.
Records: `benchmarks/runs/change-safety-2026-11-29/`.

| Condition | Safe | Cost per safe change | Wall per safe change | Runs with a missed site | Hook spoke |
|---|---|---|---|---|---|
| No hook | 35 / 54 | $0.111 | 44.6 s | 2 | - |
| Hook, old `check` | 33 / 54 | $0.127 | 57.4 s | 3 | 6 runs, all safe already |
| Hook, fixed `check` | 34 / 54 | $0.114 | 51.4 s | 3 | 3 runs, all `django-4bbc27c8` |

- **Kept against the shipped hook.** Cost and wall time per safe change fall by 10%, and the
  safe count does not fall. A quiet run costs what a run with no hook costs ($0.0715 against
  $0.0717) and takes about 2 s more, the time of `check` at each stop.
- **The hook in the benchmark condition stays off.** Against no hook it is 1 safe run lower
  (`django-21c51c26` 2 / 3 → 1 / 3 and `django-3b161e60` 2 / 3 → 3 / 3, both with a quiet hook,
  so noise) and slower.
- **It named the right site; the agent said no.** In all 3 `django-4bbc27c8` runs the hook named
  the Oracle override at `oracle/operations.py:708`. Each agent read the file and kept the
  override: "it is stricter than the new base logic". The real commit changed it. A hook can
  bring the site to the agent; it cannot make the agent agree.

### The edit-context note, replayed offline (ADR-032 step 2, 2026-11-29)

Before each first edit of a file in the 180 hard-set and 2026-11-27 runs (both conditions, no
hook), the replay ran `context_hook.context_note` on the tree as it was then. Records:
`benchmarks/runs/change-safety-2026-11-29/context-replay.jsonl`.

| Measure | Value |
|---|---|
| Runs with a note | 167 / 180 |
| Notes a run | 2.1 |
| Characters a run | 911 (about 230 tokens; at most 3,541) |
| Time of a note on Django | about 1.2 s (graph load and a text search) |
| Runs that missed a gold file or a site | 62 (19 of them safe anyway) |
| ... where a note named the missed file | 13 |

- **Where it names the miss.** `flask-fbb6f0bc` (5 of 6 runs, all unsafe): "`Flask.do_teardown_request`:
  called from `src/flask/ctx.py (AppContext.pop)`", the file that every unsafe run left out.
  `django-4bbc27c8` (3 of 6, all unsafe): the Oracle override. `django-85ac3359` (4) and
  `django-2b582387` (1) were safe anyway.
- **Where it cannot.** `django-59bea9ef`, `django-1ec3f096`, `django-57c8c8b1` and others miss
  files that the change must add new code to; nothing in the graph points there yet.
- **The live run decides.** About 230 tokens a run against a few more safe runs on 2 tasks.

### The edit-context note, live (ADR-032 step 2, 2026-12-01): discarded

The Nexus-MCP condition with `--edit-hook` only (no `Stop` hook), 3 reps, Claude Sonnet, the
build of `2e8178b`. The no-hook rows are the Nexus-MCP side of 2026-11-27 and 2026-11-28
(`django-2584783f` from its rerun). Records: `benchmarks/runs/change-safety-2026-11-30/`.

| Set | Condition | Safe | Cost per safe change | Wall per safe change | Cost a run |
|---|---|---|---|---|---|
| 18 tasks | no hook | 35 / 54 | $0.111 | 44.6 s | $0.072 |
| 18 tasks | note | 34 / 54 | $0.111 | 43.1 s | $0.070 |
| hard set | no hook | 29 / 36 | $0.273 | 86.7 s | $0.220 |
| hard set | note | 25 / 36 | $0.379 | 117.2 s | $0.263 |

- **The note came.** In 44 of 54 runs (1.4 notes, 596 characters a run) and in 33 of 36 hard
  runs (2.6 notes, 1,115 characters a run).
- **It did not make the target tasks safe.** `flask-fbb6f0bc`: a note on `src/flask/app.py` in
  each run, 0 / 3 safe, as before (hidden tests fail). `django-4bbc27c8`: a note on the base
  `operations.py` in 2 runs, 0 / 3 safe, and the Oracle site missed in all 3 (1 / 3 safe with no
  hook). The hook does not keep the note text, so this record cannot show which callers it named.
- **The hard set lost 4 safe runs.** `django-2abf417c` 3 / 3 → 1 / 3 (and $0.85 → $1.41 a
  run), `django-b9838c65` 3 / 3 → 1 / 3, `django-2b582387` 2 / 3 → 1 / 3; `django-e4d012ca`
  0 / 3 → 1 / 3. The losses are failed hidden tests, not missed sites. With 3 reps a task, a
  part of this can be noise, but no task shows a gain that the note explains.
- **Keep rule:** the safe count falls on both sets, and the cost per safe change rises on the
  hard set. The note is not kept; the plugin does not ship the hook.

### Prompt gaps fixed in 5 mined tasks (2026-12-01): kept

In 5 tasks, the hidden tests checked details that the prompt did not give, and the Bash rule
refused the test commands that some agents wrote. The fix names those details in the prompts and
says in `task_prompt` which Bash command the rule allows. Both conditions, 3 reps, Claude Sonnet.
The "before" rows are the same tasks in the runs of 2026-11-27 and 2026-11-28. The "after" rows use
the last prompt of each task. Records: `benchmarks/runs/change-safety-2026-12-01/`.

| Condition | Safe, before | Safe, after | Cost per safe change | Wall per safe change |
|---|---|---|---|---|
| Grep and Read | 1 / 15 | 14 / 15 | $1.198 → $0.147 | ~440 s → 64 s |
| Nexus-MCP | 1 / 15 | 14 / 15 | $1.274 → $0.132 | ~440 s → 59 s |

| Task | Safe, before | Safe, after |
|---|---|---|
| `django-57c8c8b1` | 0 / 6 | 6 / 6 |
| `django-e4d012ca` | 1 / 6 | 6 / 6 |
| `django-4bbc27c8` | 1 / 6 | 6 / 6 |
| `flask-c17f3793` | 0 / 6 | 6 / 6 |
| `django-65a9f141` | 0 / 6 | 4 / 6 |

- **No run had every test call refused** (0 / 30 in the first rerun).
- **Softer prompts failed.** With the WHERE-clause rule removed, `django-4bbc27c8` was 0 / 6
  (`WHERE (...) = True` for a `Q` filter). With the `_session` instruction written as a
  description, `flask-c17f3793` was 0 / 6. With `_session` explicit, it was still 0 / 6: the real
  commit also removes the marks in the session class, so `permanent` in `save_session` marked the
  session. The last sentence of the prompt gives this, and the task is 6 / 6.
- **`django-65a9f141` rep 2** raised `ImportError` in both conditions where the hidden test
  expects `TypeError`. This is an agent error; the prompt stays.
- **Caveat.** The other 25 tasks still have records from the old runner text. A full rerun
  gives the next clean comparison of the two conditions. Spend: $5.71.
