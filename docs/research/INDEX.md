# Research Index

Research notes for libraries and technologies used in Nexus-MCP. Check here before implementing with any external library.

| Library | Status | Notes |
|---------|--------|-------|
| LanceDB | Documented in [RESEARCH.md](../RESEARCH.md#1-lancedb) | API reference, FTS, gotchas, memory profile. Phase 2: PyArrow schema, flat search, SQL-style filters |
| Embedding Models | [embedding-models-2026-10.md](embedding-models-2026-10.md), [RESEARCH.md](../RESEARCH.md#2-embedding-models) | bge-small-en is the default (measured 2026-10-03: no candidate beat it; memory and fusion are the real levers). jina-code is deprecated (2026-10-05); ONNX strategy, GPU/MPS auto-detection |
| rustworkx | Documented in [RESEARCH.md](../RESEARCH.md#3-rustworkx-code-graph) | Graph algorithms, memory, porting guide |
| ONNX Runtime | Documented in [RESEARCH.md](../RESEARCH.md#2-embedding-models) | PyTorch replacement, quantization |
| sentence-transformers | Used in Phase 1-2 | Model loading wrapper; lazy load + unload pattern in `embedding_service.py` |
| FastMCP | Used in Phase 2+ | v3.1 API: `FastMCP(name)`, `@mcp.tool()`. Tools in `mcp._local_provider._components` (key: `tool:{name}`). `FunctionTool.fn` for raw function access. No `description` kwarg in v3 |
| FlashRank | Removed (2026-10-26) | The reranker lowered hit@1 and was deleted; see CHANGELOG |
| tree-sitter | Ported from CodeGrok | 9 languages, ThreadLocalParserFactory for parallel parsing |
| ast-grep | Ported from code-graph-mcp | 25+ languages, structural patterns. Sequential only (internal counters not thread-safe) |
| watchdog | Ported from code-graph-mcp | Debounced watcher with async support |
| pathspec | Used in Phase 2 | .gitignore matching; use `"gitignore"` pattern (not deprecated `"gitwildmatch"`) |
| pyarrow | Used in Phase 2 | LanceDB schema definition; `pa.list_(pa.float32(), dims)` for vector columns |
| Open-source adoption | [OSS-ADOPTION.md](OSS-ADOPTION.md) | What makes developers adopt a tool (2026-11-08): README and site pattern, credible benchmarks, distribution, and a growth checklist |
| Coding-agent demand | [coding-agent-demand-2026-11.md](coding-agent-demand-2026-11.md) | What developers and enterprise managers search for (2026-11-10): context engineering, harness engineering, the verification gap, token routing, governance. Includes what measurably does not work |
| rich | Optional (self_test) | Console tables, panels, colored output. Graceful fallback to plain print when not installed |
