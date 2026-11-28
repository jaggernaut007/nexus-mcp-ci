# What developers and enterprise managers search for in coding-agent optimisation

Date: 2026-11-10. Scope: the demand side of coding agents. What developers search for, what
enterprise managers search for, and what the two groups pay for. This note gives the findings,
the numbers, the sources, and what they mean for Nexus-MCP.

## Method and its limit

No public source ranks search terms for this topic. Google Trends does not expose the data, and
no analyst firm publishes a term leaderboard. The ranking below is an inference. It uses four
kinds of evidence:

- developer surveys: 15,000 (JetBrains), 10,900 (Stack Overflow), 1,100 (Sonar), 800 (Qodo);
- enterprise telemetry: 22,000 developers on 4,000 teams (Faros);
- buyer-side procurement guides;
- GitHub traction on harness repositories.

One term count exists: "context engineering" gets about 2,900 searches a month. That figure
comes from one agency blog, not a keyword tool. Treat it as directional.

## Findings

### 1. Developers search "context engineering" first

Developers want control of what the agent reads before it writes. The searches cover rules
files, skills, MCP scoping, repository retrieval, and prompt-cache reuse.

- 42.6% of developers now use a central context or rules system (Qodo 2026).
- 42.7% of engineering leaders name insufficient agent context as a top quality gap (Qodo 2026).
- 34.6% say agents always follow organisational standards. 65.4% say they do not (Qodo 2026).
- The definition in use: "curating what the model sees so that you get a better result"
  (Birgitta Böckeler, Thoughtworks, for martinfowler.com, 2026-02-05).

### 2. "Harness engineering" is the umbrella that absorbed it

The harness is the layer around the model: tools, context, memory, permissions, recovery,
observability. Developers now search for this layer, not for a stronger model.

- **Same model, 8 harnesses, same 25 tasks: 68% to 88% success.** Same provider, same tools.
  This is the only well-measured number in the field. Source: marmelab, 246 repositories and
  57 publications reviewed, 2026-09-24.
- About 98.4% of Claude Code is harness engineering. About 1.6% is AI decision logic
  (cited in 6AM TECH, 2026-08-11).
- Traction on harness repositories, by stars: `obra/superpowers` 288k, `affaan-m/ECC` 260k,
  `anthropics/claude-code` 142k, `github/spec-kit` 137k (marmelab, 2026-09-24).

### 3. Public benchmark scores do not transfer. This is the root cause.

| Benchmark | Code | Top-model resolution rate |
|---|---|---|
| SWE-bench Verified | public, open source | 70%+ |
| SWE-bench Pro | includes proprietary code | about 23% |
| Real-SWE | authorised private production code | 16.2% to 38.8% |

Real-SWE (Specific Labs, September 2026) runs frontier models on private production code. The
best harness resolves 38.8% of real tickets. Several well-known models land between 16.2% and
33.8%. The gap is private context, not model strength: business logic, internal conventions,
and real consequences. Source: 6AM TECH, 2026-09-15.

One datapoint shows the reverse: a weaker model with good context beat a top-tier model with
none on a Faros correctness benchmark (Faros, 2026-05-21).

### 4. Enterprise managers search "the verification gap"

This is the top-paid problem.

- **96%** do not fully trust AI output. Only **48%** verify it (Sonar, 1,100 developers,
  2026-01-08).
- AI writes **42%** of committed code. Developers expect **65%** by 2027 (Sonar).
- **26%** of both developers and engineering leaders name review and validation as the number
  one delivery constraint (Qodo, 500 developers and 300 leaders).
- Only **3.7%** of leaders say current processes are sufficient to keep quality and governance
  as agents take on more work (Qodo).
- **89%** of organisations had an AI-related production incident (Qodo).

### 5. The review tax has hard numbers

Faros telemetry, 22,000 developers on 4,000 teams, high-adoption teams:

| Metric | Change |
|---|---|
| Pull request size | +51% |
| Bugs per pull request | +54% |
| Median time in PR review | +441% |
| Median time to first review | +156.6% |
| Average time in PR review | +199.6% |
| Pull requests merged with no review | +31% |
| Time in QA | +300.6% |
| Monthly incidents | +125.4% |

Sources: Faros, 2026-05-21 and 2026-09-18.

The perception splits from the record. **94%** of technology leaders rate AI code above human
code (New Relic, 200 leaders, 2026). The telemetry shows higher incidents and slower
remediation at the same time.

### 6. Token cost is a manager search, not a developer search

Only **6%** of developers switched tools because of cost. The top reason is better output, at
**25%** (Stack Overflow 2026, 13,144 responses). Cost content is written for buyers.

The buyer-side numbers:

- A 10,000-seat enterprise recovers **14% to 21%** of agent spend with a router behind its
  existing harnesses. Base case is 13.8%: $1.97M down to $1.70M a month (Accenture, arXiv
  2609.28919, 2026-09-24).
- Three quarters of that saving comes from model crossover on long sessions.
- Cache lifetime matters more than the router. A one-hour cache lifts the saving to 17.1%.
- Without a top-model licence the saving falls to 2.3%. The lever needs the top model.
- Lowering the router confidence threshold from 0.8 to 0.5 *reduces* the saving to 10%: more
  false downgrades, more correction turns.

The right unit is **cost per verified task**, not tokens. A cheap run that fails is waste.

### 7. Managers search governance and control plane

Enterprise procurement criteria, per a 2026 buyer guide:

- SSO and SCIM on every surface: IDE plugin, CLI, cloud agent, API keys. Not only the admin
  console.
- A DPA that covers prompts, source code, indexing, logs, subprocessors and cloud-agent
  environments.
- Training opt-out as the org default, contractually enforceable, not an individual toggle.
- MCP allowlisting that fails closed on unknown tools, plus folder scoping and tool-call logs.
- Separate budget lines for seats and metered agent usage, with hard overage caps.
- A human review gate for generated code and cloud changes, written into the rollout policy.

Source: aichoiceengine.com enterprise procurement checklist, 2026.

Accenture adds: own the control plane, keep the choice of models open, and ask vendors seven
questions before signing.

### 8. The ROI question is unanswered, and managers know it

- Only **one in four** companies report meaningful cycle-time gain from agentic tools
  (McKinsey, September 2026).
- In **30%** of companies productivity *fell* after teams adopted agentic AI (McKinsey).
- Investment in agentic software development grows more than **12×** from 2025 to 2026
  (McKinsey).
- Nearly half of developers worldwide distrust AI accuracy (McKinsey).
- Most enterprises exceed their AI budgets (McKinsey).

DORA frames the same tension as the "productivity dip" of a rollout, and publishes an ROI
framework to defend the budget.

## What does not work

These are popular, well-searched, and measurably bad.

- **Adding a reviewer agent.** On a base of 41% success, a second reviewer agent lowered the
  rate by **8 percentage points** (NLAH, arXiv 2603.25723, via marmelab).
- **Agent teams.** A four-role team resolves 72.2% of SWE-bench 500. The best single agent
  resolves 71.8%. Past four agent-to-agent handovers it stops working. Microsoft grew an Azure
  operations team past 50 specialists and rolled back: "problems requiring more than four
  handoffs almost always failed."
- **Writing permission rules in advance.** Rule writers blocked **20.1 percentage points fewer**
  bad actions than people who approved each action as it came. 93% of permission prompts get
  approved anyway. A rule that ends in a prompt is not a rule. (Study with 113 participants,
  via marmelab.)
- **More mandatory checks before a merge.** OpenAI does the opposite: few mandatory checks,
  short-lived pull requests, and a re-run for a flaky test. "Corrections are cheap, and waiting
  is expensive."
- **Reviewing harder.** Agentic review is the first intervention with measured gains, but the
  leverage is at the authoring stage. Adding gates treats the symptom (Faros).

## Not found

No reliable data was found on:

- relative search volume for these terms, beyond the single 2,900 figure;
- the effect of any harness change on *total* cost of ownership in a named company;
- whether context quality or harness quality matters more; every study varies one at a time;
- the cost of the verification gap in currency.

## What this means for Nexus-MCP

The repository already sits in the highest-demand cluster. The searches are for repository
context *before* the agent writes: a codebase map, symbol lookup, call-graph blast radius, and
memory. That is `map`, `find_symbol`, `graph`, and `memory`.

| Finding | What it means here |
|---|---|
| Context beats model strength | Keep the pitch on input quality, not on the embedding model. The published medians already do this. |
| Cost per verified task is the unit | The benchmarks report tokens and dollars. Add correctness to the same row, so the unit matches what buyers measure. |
| Blast radius is a named buyer feature | Qodo markets a "Software Map" for breaking-change detection. `graph --transitive` does the same job. Give it a documented, benchmarked case. |
| Token waste is a real feature | Agents that grep and glob burn context. Precise retrieval is the documented fix. The token story is the north star, and it matches the market. |
| Public benchmark scores are discounted | State the harness, the model, the retry policy and the token budget with every number. The benchmark docs already do this. Keep it. |
| Reviewer agents make output worse | Do not add an auto-review tool. Add retrieval and graph facts, and let the human or the existing reviewer decide. |
| Governance is a gate, not a feature list | Local-only, no API keys and MCP-native are procurement arguments. Keep them in the README and `llms.txt`. |

### Actions worth taking

1. **Add a correctness column** to the comparison tables, so the unit is cost per correct
   answer. The data exists in `benchmarks/published/results.json`.
2. **Publish one blast-radius example**: a shared symbol, `graph --transitive`, and the files
   that would break. This is the searched problem.
3. **Cite the harness numbers** (68% to 88%) in `docs/POSITIONING.md`. It justifies the
   category better than any model claim.
4. **Do not claim ROI.** McKinsey shows one in four firms see a gain. Claim tokens and
   correctness, which are measurable here.

## Sources

- McKinsey via CIO Dive, "Enterprises keep betting on coding agents despite lackluster
  results", 2026-09-22:
  https://www.ciodive.com/news/enterprises-bet-coding-agents-despite-ROI/830943/
- JetBrains Developer Ecosystem Survey 2026, AI coding agent adoption, 2026-08:
  https://blog.jetbrains.com/research/2026/08/ai-coding-agent-adoption-2026/
- Stack Overflow Developer Survey 2026, AI: https://survey.stackoverflow.co/2026/ai
- Qodo, State of AI Code Quality Report 2026: https://www.qodo.ai/state-of-ai-code-quality-report/
- Sonar, "Verification gap" press release, 2026-01-08:
  https://www.sonarsource.com/company/press-releases/sonar-data-reveals-critical-verification-gap-in-ai-coding/
- Faros, "AI-generated code is creating a code review burden for senior engineers", 2026-05-21:
  https://www.faros.ai/blog/ai-code-quality-senior-engineer-review-burden
- Faros, "The Speed Trap: 8 takeaways", 2026-09-18:
  https://www.faros.ai/blog/ai-speed-trap-takeaways
- Faros, "The AI code quality mirage", 2026-08-06:
  https://www.faros.ai/blog/ai-code-quality-mirage
- Abbasi, Aqrawi and Kwartler (Accenture), "Control the Harness, Control the Cost", arXiv
  2609.28919, 2026-09-24: https://arxiv.org/html/2609.28919v1
- marmelab, "The State Of AI Harness Engineering 2026", 2026-09-24:
  https://marmelab.com/blog/2026/09/24/the-state-of-ai-harness-engineering-2026.html
- Böckeler, "Context Engineering for Coding Agents", martinfowler.com, 2026-02-05:
  https://martinfowler.com/articles/exploring-gen-ai/context-engineering-coding-agents.html
- 6AM TECH, "Why 70%+ public scores collapse to 16-39%", 2026-09-15:
  https://sixamtech.ai/en/blog/ai-coding-agents-enterprise-codebase-real-pass-rate
- DORA, ROI of AI-assisted Software Development: https://dora.dev/ai/
- Enterprise AI coding assistant procurement checklist, 2026:
  https://aichoiceengine.com/ai-harnesses/guides/enterprise-ai-coding-procurement-checklist
- Nilsson, "Optimizing Token Usage for AI Coding Agents in 2026", 2026-09-09:
  https://sebnilsson.com/blog/optimizing-token-usage-for-ai-coding-agents-in-2026
- ISHIR, context engineering search volume (2,900/month; single source, unverified):
  https://www.ishir.com/blog/336022/context-engineering-for-ai-coding-assistants-the-missing-discipline-behind-high-volume-search-interest.htm

