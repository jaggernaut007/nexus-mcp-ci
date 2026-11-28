# Usage Guide

## Getting Started

### Installation

```bash
# Install from PyPI
pip install nexus-mcp-ci

# Optional: with PyTorch (the model bge-small-en-torch, faster on Apple Silicon, large install)
pip install 'nexus-mcp-ci[torch]'
```

Or install from source for development:

```bash
git clone https://github.com/jaggernaut007/nexus-mcp-ci.git
cd nexus-mcp-ci
pip install -e ".[dev]"
```

### Running the Server

```bash
nexus-mcp-ci
```

The server starts on stdio (the default MCP transport). Configure your MCP client to connect to `nexus-mcp-ci`. The `nexus-mcp` command is an alias for the same entry point.

### MCP Client Configuration

**Claude Code:**

```bash
claude mcp add nexus-mcp -- nexus-mcp-ci
```

**Claude Desktop** (add to `~/Library/Application Support/Claude/claude_desktop_config.json`):

```json
{
  "mcpServers": {
    "nexus-mcp": {
      "command": "nexus-mcp-ci",
      "args": []
    }
  }
}
```

**Other MCP clients** (Cursor, Windsurf, Cline, etc.):

```json
{
  "nexus-mcp": {
    "command": "nexus-mcp-ci",
    "transport": "stdio"
  }
}
```

See the full [Installation Guide](INSTALLATION.md) for client-specific instructions.

## Tool Reference

Nexus-MCP exposes 8 tools. The v2.0.0 release merged the old 15 tools; see the [CHANGELOG](../CHANGELOG.md) for the old-to-new mapping and [ADR-017](adr/ADR-017-tool-consolidation.md) for the reason.

### Discovery & Indexing

#### `index`
Index a codebase directory. Call it before any other tool except `status`.

```
# Single directory
index(path="/path/to/your/project")

# Multiple directories (comma-separated)
index(path="/path/to/project/src,/path/to/project/lib,/path/to/project/tests")

# Multiple directories (using paths parameter)
index(path="/path/to/project/src", paths="/path/to/project/lib,/path/to/project/tests")
```

Parameters:
- `path` — Absolute path to the codebase directory. Accepts comma-separated paths for multi-folder indexing.
- `paths` — (Optional) Additional comma-separated paths to index alongside `path`.

When you give multiple paths, the server indexes each folder in sequence (discover → parse → embed → store) and merges the results into shared engines. This keeps peak RAM low. The server removes duplicate files across overlapping paths.

Returns indexing statistics: file count, symbol count, chunk count, graph size and timing. Later calls run an incremental reindex (only changed files). The tool reports progress while it runs. When it finishes, a file watcher keeps the index fresh (`NEXUS_AUTO_WATCH`, default on).

#### `status`
Check whether a codebase is indexed, index size, engine availability and memory usage.

```
status()
```

Returns version, indexing state, chunk counts, graph stats, peak RSS memory and a `hint` field. If files changed since the last index, the result includes `stale` and `staleness_warning`, and the server starts a background reindex. The staleness check runs at most once every `NEXUS_STALENESS_CHECK_INTERVAL` seconds (default 15).

When the project has linked repos, the result also has a `linked` list. Each entry has `name`, `path`, `files`, `stale` and `skip_reason`. `skip_reason` is `null` when the repo is attached. A skipped link does not stop the project. When a linked repo is stale, the result has `linked_warning`. The server never changes a linked index. Run `nexus-mcp-ci link --refresh` to index it again.

#### Linked repos
Link another repo, such as the back end of a front end, from the folder of the project:

```bash
nexus-mcp-ci link ../backend --name backend   # index it if needed, then save the link
nexus-mcp-ci links                            # show the links and their state
nexus-mcp-ci link --refresh                   # index the changed files of every linked repo
nexus-mcp-ci unlink backend                   # remove the link; the index stays on disk
```

`search` and `find_symbol` also look in the linked repos. A result of a linked repo shows the link name first in its path (`backend/src/app.py`). `find_symbol` with `detail="full"` adds a `repo` field. If a file of a linked repo changed after its index, the result has no snippet for it and the `warning` tells you to run `nexus-mcp-ci link --refresh`.

`graph` follows client calls to the routes of linked repos (ADR-030). A call from a client to a route that another repo serves has an edge, and the answer adds `linked_callers` (who calls this route handler), `linked_callees` (which route a client function calls) or, with `transitive=true`, `linked_impacted` (the screens and callers that a change reaches in the other repos). A line ends with `via GET /orders/{}`; with `detail="full"` an entry has `via`, `resolution` (`exact` or `suffix`) and `repo`. A symbol that only a linked repo defines is found too. An edge exists only when exactly one route fits, so the list is a lower bound. Read: Python (FastAPI and Flask routers with a prefix in the same file, `requests`, `httpx`), and JavaScript and TypeScript (Express-style routes, NestJS, Next.js route files, `fetch`, `axios`, `ky`, `$fetch`). A client URL that starts with a base-URL variable (`${BASE}/orders`) is read from its first `/`. A call in a test file and a call to a host outside the project get no edge. The edges are in memory: nothing is saved with them, and they are built again after a reindex. Inside one repo the boundary edges of ADR-026 are used.
The links are in `~/.nexus-mcp/links.json` (`NEXUS_LINKS_FILE`). Each repo keeps its own index in `<repo>/.nexus`. See [ADR-030](adr/ADR-030-linked-repos.md).

#### `map`
Project overview: files, languages, modules and structure. Use it before you list directories or open files one by one.

```
map(detail="summary")        # files, languages, symbol counts, quality, top modules
map(detail="architecture")   # layers, dependencies, classes, entry points, hub symbols
map(detail="full")           # both
```

`map` replaces the old `overview()` and `architecture()` tools.

### Search

#### `search`
Finds code by meaning or keyword: semantic + keyword + graph search, with code snippets.

```
search(query="authentication middleware", limit=10)
```

Parameters:
- `query` — Natural language or code query. Exact names (`parse_config`) bring their definitions first.
- `limit` — Max results (1-100, default 10)

The schema that the model sees holds only these two. The Python API (`nexus_mcp.core_api.search`) also takes `language`, `symbol_type` ("function", "class", "method", "variable" or "module"), `mode` ("hybrid", "vector" or "bm25"), `live_grep` and `detail` ("compact" or "full"). Agents used none of them in 49 calls, and each parameter costs prompt tokens on every turn.

Returns results with `filepath` (relative), `code_snippet`, `symbol_name`, `symbol_type`, `line_start`/`line_end`, and a `hint` field. A compact response has only `total`, `results`, `hint` and, when the index is stale, `warning`; `detail="full"` adds `query`, `search_mode`, `engines_used` and the `language` of each result. With `detail="compact"` each of the top 3 results carries its whole symbol, up to 2000 characters (cut at a line boundary and marked `(truncated)` when longer), so the agent can answer without a file read. The other results show the signature and the first docstring line (160 characters at most, with no `(truncated)` mark). The snippet is the code only: the stored chunk text also has a `# path:line` line, a `type: name` line, a copy of the signature and docstring, and `Imports:` and `Calls:` lines, and compact mode leaves those out. The fields that repeat the snippet (`signature`, `docstring`, `parent`), the internal fields (`id`, `score`, `rrf_score`, `_fusion_sources`, `absolute_path`) and empty values are also left out. Measured on a 460-file project, a compact result is about 7,000 characters, 40% of a full one.

Results in test files come after results in source files, unless the query itself asks for tests (a word such as "test", "fixture" or "mock", or a name such as `test_login`). No result is removed. On a 45,000-chunk index of django, where 70% of the chunks are tests, this raised hit@1 from 6 of 12 to 8 of 12 task queries. A query can hold exact names written as `snake_case` or `CamelCase` (`"parse_config RetryPolicy"`): their definitions come first, and a file that defines more of the names comes before the others. Hybrid mode fuses vector and keyword results; With `detail="full"` the snippet is up to 2000 characters and those fields are present. Raw embedding vectors are always stripped. The tool falls back to live grep on its own when hybrid results are sparse. If the index looks stale, the result carries a `warning` (in full mode the field is always there and is null when the index is fresh). A background reindex starts, and the results still return at once.

### Graph Analysis

#### `find_symbol`
Finds symbol definitions by name. Returns file path, line numbers, type, the `code` of the symbol, and its callers and callees.

```
find_symbol(symbol_name="UserService", exact=True)
find_symbol(symbol_name="should_keep, AUTO_APPLY_CATEGORIES, MailClassification")
```

Pass several names in one call (commas or spaces between them, 8 names at most): an agent pays for each call with one more read of its prompt. `code` is the whole symbol without its common indent, 6,000 characters at most for one symbol and 12,000 for one call; longer code is cut at a line and marked `(truncated)`, and `start_line` and `end_line` say where the rest is. A name with more than 3 definitions gets code for the first 3 (source files before test files). A name with no graph node, such as a constant, comes from the chunk table. Names with no match are in `not_found`.

A class longer than 2,000 characters gets `outline` in place of `code`. The outline holds the class line, the docstring and the attributes (25 lines or 1,200 characters at most). It then has one line for each method, with its line range (60 methods at most). The result also has a `hint`: ask for `Class.method` to get the code of a method. A short class, a class with no methods in the graph, and a function keep `code`. A `Class.method` name works with `exact=False` too. `more_matches` counts the matches past the first 10 of one name.

The code is read from the file at the path that the index stores, and only when that file is a regular file inside an indexed folder (symlinks are followed first), not larger than `NEXUS_MAX_FILE_SIZE_MB`; at most 1,000 lines are read for one symbol. The node of a whole file (the graph has one for each file, named like it) comes after functions and classes and has no code. When the file changed after it was indexed, so that the stored lines no longer hold the symbol, its code is left out and the result has a `warning`. A name has at most 10 entries (`more_matches` counts the rest). A symbol gets no code when less than 200 characters of the call budget are left.

Use `exact=False` for fuzzy substring matching. With `detail="compact"` (default) the callers and callees are given by name as `file -> ["name:line"]`, at most 20 each (`callers_total` or `callees_total` gives the true count when there are more). With `detail="full"` each symbol has every node field and the raw relationship records with node ids. A compact result is about a third of the size of a full one.

#### `graph`
Trace the call graph of a symbol. This tool replaces `find_callers`, `find_callees` and `impact`.

```
graph(symbol_name="authenticate", direction="callers")        # who calls this
graph(symbol_name="process_request", direction="callees")     # what this calls
graph(symbol_name="DatabaseConnection", direction="callers",
      transitive=True)                                         # change blast radius
```

Parameters:
- `symbol_name` — Name of the function or symbol
- `direction` — "callers" (default) or "callees"
- `transitive` — `True` returns the full transitive change impact. It works only with `direction="callers"`. Run it before you refactor a shared symbol.
- The Python API also takes `max_depth` and `detail` ("compact", or "full" with 25 symbols at most). Compact: callers or callees as `file -> ["name:line"]`, source files before test files. "full": one record for each symbol with docstring, complexity, signature types and the node id.

With `transitive=True` and `detail="compact"`, the result has `total_impacted` and `impacted_files` (`file -> [names]`, every impacted symbol). The `impacted_symbols` list of records is only in `detail="full"`. A compact result is about 10% of the size of a full one.

A callers result (immediate or transitive) also has `references`: every line where the name appears as a whole word, from a live text search of the project.

```
"references": {"total_files": 3, "total_lines": 6, "truncated": false,
               "files": {"src/agents/budget.py": ["12: def ensure_budget(n):"],
                         "src/agents/runtime.py": ["4: from budget import ensure_budget",
                                                   "88: ensure_budget(cost)"]},
               "test_files": {"tests/test_budget.py": 3}}
```

The caller list holds only the calls that static analysis resolved, so it is a lower bound. `references` is the complete text answer, so a separate grep is not needed. Source files come first, each line with its code (at most 8 lines per file, 60 lines in all, 110 characters per line). A source file past the budget is a line count in `more_files`. Test files are a line count each in `test_files`. `truncated` says when a cap cut the list, and the totals always count everything. In the caller lists a test file with more than 3 symbols shows 3 and `+N more`. A name with no graph node (a constant, or a language without graph support) returns its `references` with an empty caller list instead of an error.

> **Limit:** call edges are static and name-based. Dynamic dispatch, callbacks and reflection are invisible, and a name shared by several definitions gets no edge. Treat results as a lower bound and use `search` for other call sites. See [Known Limitations](../README.md#known-limits).

#### `analyze`
Run code analysis on the indexed codebase: complexity metrics, dependency analysis, code smells and quality scores.

```
analyze(path="src/auth/")
```

The optional `path` parameter filters analysis to a subdirectory or file.

### Memory

#### `memory`
Persist and retrieve project context across sessions. This tool replaces `remember`, `recall` and `forget`.

```
# Store
memory(action="store",
       content="The auth service uses JWT tokens with 24h expiry",
       tags="auth,jwt")

# Search
memory(action="search", query="how does authentication work?", tags="auth")

# Delete
memory(action="delete", tags="temporary")
memory(action="delete", memory_id="abc-123")
```

Parameters:
- `action` — "store", "search" or "delete"
- `content` — Text to store (`action="store"`)
- `query` — Natural language query (`action="search"`)
- `tags` — Comma-separated; they set the tags when you store and filter when you search or delete
- `memory_id` — The note to delete (`action="delete"`)
- The Python API also takes `memory_type`, `ttl`, `project` and `limit`.

Memory types: note (default), decision, conversation, status, preference, doc.

With `NEXUS_PERMISSION_LEVEL=read`, `memory` allows `action="search"` only. `store` and `delete` need the `full` level.

## Configuration

Set via environment variables before starting the server:

```bash
# Embedding model selection
export NEXUS_EMBEDDING_MODEL=bge-small-en       # Default: bge-small-en (384d, int8 ONNX, CPU)
                                                 # bge-small-en-torch needs the `torch` extra
export NEXUS_EMBEDDING_DEVICE=auto               # PyTorch model only: auto, cpu, cuda, mps. ONNX is CPU only

# Search tuning
export NEXUS_SEARCH_MODE=hybrid          # hybrid, vector, or bm25
export NEXUS_FUSION_WEIGHT_VECTOR=0.5    # Vector weight in RRF
export NEXUS_FUSION_WEIGHT_BM25=0.3      # BM25 weight in RRF
export NEXUS_WARM_START=true             # Load the index and the model while the server starts

# Resource limits
export NEXUS_MAX_FILE_SIZE_MB=10         # Skip files larger than this
export NEXUS_MAX_MEMORY_MB=350           # Memory budget target

# Logging
export NEXUS_LOG_LEVEL=INFO              # DEBUG, INFO, WARNING, ERROR
export NEXUS_LOG_FORMAT=json             # text or json (json for production)

# Storage
export NEXUS_STORAGE_DIR=.nexus          # Where indexes are stored

# Freshness
export NEXUS_AUTO_WATCH=true             # Debounced file watcher starts after index()
export NEXUS_STALENESS_CHECK_INTERVAL=15 # Seconds between status()/search() staleness checks

# Security and observability
export NEXUS_PERMISSION_LEVEL=full       # full or read (read allows query-only tools)
export NEXUS_AUDIT_ENABLED=true          # Audit log with correlation IDs
export NEXUS_RATE_LIMIT_ENABLED=false    # Per-tool token-bucket rate limiting
```

See [CONFIGURATION.md](CONFIGURATION.md) for every variable.

### Embedding Models

Nexus-MCP runs one embedding model at a time. Only registered model names are accepted; custom model names raise a `ConfigurationError`. `jina-code` was removed in 3.0.0: use `bge-small-en` and re-index.

| Model | HuggingFace ID | Dims | Code-specific? | Notes |
|-------|---------------|------|:-:|---|
| `bge-small-en` (default) | `Xenova/bge-small-en-v1.5` | 384 | No | int8 ONNX file, 32 MB download, ONNX Runtime on the CPU, no PyTorch |
| `bge-small-en-torch` | `BAAI/bge-small-en-v1.5` | 384 | No | fp32 weights on PyTorch, on a GPU (CUDA or Apple MPS) when present, else the CPU. Needs `pip install 'nexus-mcp-ci[torch]'`. About 2 times faster than the default on Apple Silicon |

The two models give slightly different vectors, so a switch rebuilds the index. The device
setting `NEXUS_EMBEDDING_DEVICE` applies to the PyTorch model only. See [ADR-029](adr/ADR-029-cpu-only-onnx-embeddings.md).

## Best Practices

### Indexing

1. **Index from the project root** — Point `index` at the top-level directory, not a subdirectory. This ensures .gitignore is respected and relative paths are meaningful.

2. **Use multi-folder indexing for monorepos** — For projects with multiple source roots (e.g., `src/`, `lib/`, `plugins/`), pass them as comma-separated paths in a single `index` call. Each folder is processed sequentially to keep RAM usage low.

3. **Let incremental reindex handle changes** — After the first full index, subsequent `index` calls only process changed files. No need to clear and re-index.

4. **Check status after indexing** — Use `status` to verify chunk counts and graph stats look reasonable.

### Searching

1. **Start with hybrid mode** — The default `hybrid` mode combines all three engines for the best results. Only switch to `vector` or `bm25` if you have a specific reason.

2. **Use filters to narrow results** — The `language` and `symbol_type` filters are applied before search, making results more relevant and queries faster.


### Memory

1. **Tag everything** — Tags make recall much more effective. Use consistent tag conventions (e.g., "auth", "api", "bug").

2. **Use TTL for ephemeral context** — Set `ttl="session"` or `ttl="day"` for temporary context that shouldn't persist.

3. **Use memory types semantically** — "decision" for architectural choices, "note" for observations, "status" for current state.

### Performance

1. **Monitor memory** — Check `status()` memory stats periodically. Peak RSS should stay under 350MB for typical codebases.

2. **Large codebases** — For codebases >10K files, consider increasing `NEXUS_MAX_WORKERS` for faster parallel parsing, or increasing `NEXUS_EMBEDDING_BATCH_SIZE` for faster embedding.

3. **Search latency** — If search is slow, try `mode="vector"` (skips BM25 and graph) or reduce the `limit`.
