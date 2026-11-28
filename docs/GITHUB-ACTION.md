# GitHub Action

The repository root has an `action.yml`. It runs `nexus-mcp-ci` in a workflow. The default
runs the free, offline `eval` on the checked-out repository and writes the result to the job
summary.

```yaml
name: nexus-eval
on: [pull_request]

jobs:
  eval:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - uses: jaggernaut007/nexus-mcp-ci@v3.0.0
        with:
          args: eval . --questions 30
```

## Check a pull request

`check` lists the callers, references and tests that a diff did not update. It needs an index,
so build one first. The step fails the job when a finding has the severity of `--fail-on`
(default `high`).

```yaml
      - uses: actions/checkout@v4
        with:
          fetch-depth: 0   # check needs the base commit
      - uses: jaggernaut007/nexus-mcp-ci@v3.0.0
        with:
          args: index .
      - uses: jaggernaut007/nexus-mcp-ci@v3.0.0
        with:
          args: check . --base origin/${{ github.base_ref }} --fail-on high
```

The result is a lower bound: edges are static and name-based. Reference: [CLI.md](CLI.md).

## Inputs

| Input | Default | Meaning |
|---|---|---|
| `args` | `eval .` | Arguments for `nexus-mcp-ci`. Any subcommand works. |
| `version` | latest | Version of `nexus-mcp-ci` to run, for example `2.3.0`. |
| `python-version` | `3.12` | Python for `uvx`. Supported: 3.10, 3.11, 3.12. |

## Notes

- The action installs `uv` with `astral-sh/setup-uv`, then runs `uvx`. The first run downloads
  the packages (about 160 to 190 MB) and the embedding model (about 32 MB). Cache `~/.cache/huggingface` to avoid
  the model download on later runs.
- The inputs reach the shell as environment variables, not as text in the script.
