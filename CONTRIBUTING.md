# Contributing

Thank you for your help. The fastest useful contribution is a result: run
`uvx --python 3.12 nexus-mcp-ci eval` on your project and share it with `nexus-mcp-ci eval share <id>`.

## Set up

```bash
git clone https://github.com/jaggernaut007/nexus-mcp-ci && cd nexus-mcp-ci
uv sync --extra dev
uv run pytest -m "not slow"
uv run ruff check .
```

More detail: [docs/DEVELOPER_GUIDE.md](docs/DEVELOPER_GUIDE.md).

## The north-star gate

The project aims at high-quality coding changes, at a lower cost, in faster sessions.

- Measure: the cost (tokens and dollars) and the wall time of a task in the live benchmark
  (`benchmarks/`), against the Grep and Read condition.
- Gate: quality must not fall. The benchmark answer score and hit@1 on the retrieval
  suites (`python -m evals.retrieval.run`) must not fall. When they exist, impact recall on
  the seeded breakage set (`evals/impact/`) and the change-safety benchmark must not fall
  either.
- Keep a change only when it lowers cost or wall time and the other does not rise.
- Record the before and after numbers in `CHANGELOG.md`.

## Published numbers

Do not edit a block between `<!-- results:start -->` and `<!-- results:end -->` (or
`<!-- hero:start -->` in `site/index.html`) by hand. Do not edit the `repos` list of
`benchmarks/published/results.json` by hand either: run `python -m benchmarks.latest_published`
to write it, then run `python scripts/publish_results.py`. CI runs both with `--check`. The
steps are in [docs/BENCHMARKING.md](docs/BENCHMARKING.md). `docs/CLI.md` and `docs/CONFIGURATION.md` are generated too: run
`python scripts/gen_cli_docs.py` (Python 3.12) and `python scripts/gen_config_docs.py`.
`python scripts/check_docs.py` checks versions, tool counts, the docs index and the generated
pages; CI runs it, and an offline link check.

## Pull requests

- Work on a branch, never on `main`.
- Use semantic commit messages (`feat:`, `fix:`, `docs:`).
- Add a test for each public function, and a regression test for each fix.
- Keep each test under 5 seconds.
- Write docs in short, plain sentences.

## Security

Report a vulnerability privately: see [SECURITY.md](SECURITY.md).
