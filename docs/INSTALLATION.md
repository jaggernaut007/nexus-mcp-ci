# Nexus-MCP Installation Guide

[![jaggernaut007/Nexus-MCP MCP server](https://glama.ai/mcp/servers/jaggernaut007/Nexus-MCP/badges/card.svg)](https://glama.ai/mcp/servers/jaggernaut007/Nexus-MCP)
[![jaggernaut007/Nexus-MCP MCP server](https://glama.ai/mcp/servers/jaggernaut007/Nexus-MCP/badges/score.svg)](https://glama.ai/mcp/servers/jaggernaut007/Nexus-MCP)

## Quickest way: one command

You need [uv](https://docs.astral.sh/uv/getting-started/installation/). Then ask your agent
"Install Nexus-MCP from https://github.com/jaggernaut007/nexus-mcp-ci", or run:

```bash
uvx --python 3.12 nexus-mcp-ci setup
```

`setup` finds your MCP clients (Claude Code, Claude Desktop, Cursor, VS Code, Windsurf, Gemini CLI,
Codex, Cline), shows each change, and asks before it writes. It adds the server and a short skill
that tells the agent when to use each tool. Useful flags: `--dry-run` (show only), `--client codex`
(one client), `--yes` (do not ask), `--no-skill`, `--uninstall`. Reload your client afterwards.

Other ways in: the Claude Code plugin, a Claude Desktop extension, a Gemini CLI extension, install
links for VS Code and Cursor, a Docker image and a GitHub Action. See
[DISTRIBUTION.md](DISTRIBUTION.md). The rest of this page is the manual route.

---

## Prerequisites

- **Python 3.10, 3.11, or 3.12** (Python 3.13+ is not yet supported by tree-sitter-languages)
- **pip** (comes with Python)
- **ripgrep (rg)** (recommended for 100% search coverage fallback)

Check your Python version:

```bash
python3 --version
```

If you have multiple Python versions, ensure you use 3.10 or later.

---

## Install from PyPI (recommended)

The simplest way to install Nexus-MCP:

```bash
pip install nexus-mcp-ci
```

With optional extras:

```bash
# With PyTorch (the model bge-small-en-torch, uses a GPU when present, large install)
pip install 'nexus-mcp-ci[torch]'
```

The default install has no PyTorch and runs the embedding model on the CPU with ONNX Runtime.
A GPU is used only by the PyTorch model: install the extra and set
`NEXUS_EMBEDDING_MODEL=bge-small-en-torch`. It picks CUDA, then Apple MPS, then the CPU.

After installing, the `nexus-mcp` command is available globally:

```bash
nexus-mcp
```

> **Virtual environment recommended:** While `pip install nexus-mcp-ci` works globally, using a virtual environment avoids dependency conflicts:
> ```bash
> python3 -m venv ~/.nexus-mcp-venv
> source ~/.nexus-mcp-venv/bin/activate
> pip install nexus-mcp-ci
> ```

---

## Install from Source (for development)

### Quick Start (Setup Script)

```bash
# Clone the repository
git clone https://github.com/jaggernaut007/nexus-mcp-ci.git
cd nexus-mcp-ci

# Run setup script (creates venv, installs deps, verifies)
./setup.sh
```

**Setup script options:**

| Flag | Description |
|------|-------------|
| `--clean` | Remove existing venv before creating new |
| `--prod` | Install production dependencies only (no dev) |
| `--no-verify` | Skip verification step |
| `--help` | Show help message |

Examples:

```bash
./setup.sh                       # Dev install (pytest, ruff, mypy)
./setup.sh --clean               # Remove old venv, fresh install
./setup.sh --prod                # Production-only (no dev tools)
./setup.sh --clean --prod        # Clean production install
```

After setup, activate the environment:

```bash
source .venv/bin/activate
```

### Manual Install from Source

```bash
git clone https://github.com/jaggernaut007/nexus-mcp-ci.git
cd nexus-mcp-ci

# Option 1: Production only
pip install -e .

# Option 2: With dev dependencies
pip install -e ".[dev]"

# Option 4: With PyTorch (the model bge-small-en-torch)
pip install -e ".[torch]"
```

---

## Verify Installation

```bash
# Check the module imports correctly
python3 -c "import nexus_mcp; print('OK')"

# Check the CLI is available
nexus-mcp --help

# Run the self-test demo (exercises the 8 tools and the Python API)
python self_test/demo_mcp.py
```

---

## AI Tool Integrations

### Claude Code (CLI)

### Tool names by client

Use one server name everywhere: `nexus-mcp`. The prefix that a client adds to each tool
name comes from that name, so it differs by route:

| Route | Tool name the agent sees |
|---|---|
| `claude mcp add nexus-mcp -- nexus-mcp-ci` | `mcp__nexus-mcp__search` |
| Claude Code plugin (`/plugin install nexus-mcp@nexus-mcp`) | `mcp__plugin_nexus-mcp_nexus-mcp__search` |
| Claude Desktop, Cursor, Cline (`"nexus-mcp"` key) | `search`, shown under the server name |
| Codex (`[mcp_servers.nexus-mcp]`) | `search`, called through the server `nexus-mcp` |

Project files and prompts should name tools without the prefix (`search`, `graph`).

### Claude Code plugin (recommended)

The plugin registers the server and adds a routing skill. Install the package, then run
`/plugin marketplace add jaggernaut007/nexus-mcp-ci` and `/plugin install nexus-mcp@nexus-mcp`.
Do not also run `claude mcp add`; that registers the server twice.

### Codex CLI

```bash
codex mcp add nexus-mcp -- nexus-mcp-ci
```

or in `~/.codex/config.toml` (or a trusted project's `.codex/config.toml`):

```toml
[mcp_servers.nexus-mcp]
command = "nexus-mcp-ci"
startup_timeout_sec = 60   # the first start loads the embedding model; the default is 10
```

Codex reads the server instructions on connect. Add the short block from the README to
your `AGENTS.md` if you want the rules in the project too.

**If installed via pip (recommended):**

```bash
# If nexus-mcp is on your PATH (pip install nexus-mcp-ci)
claude mcp add nexus-mcp -- nexus-mcp-ci

# With environment variables
claude mcp add nexus-mcp -e NEXUS_EMBEDDING_MODEL=bge-small-en -- nexus-mcp-ci
```

**If installed in a virtual environment:**

```bash
# Use the full venv path so the MCP client finds the right Python
claude mcp add nexus-mcp -- /path/to/Nexus-MCP/.venv/bin/nexus-mcp

# If updating an existing registration, remove first
claude mcp remove nexus-mcp
claude mcp add nexus-mcp -- /path/to/Nexus-MCP/.venv/bin/nexus-mcp
```

> **Why use the full venv path?** MCP clients spawn the server as a subprocess. If you just use `nexus-mcp`, it resolves to whatever Python is on your system PATH — which may not have the required dependencies installed. Using the venv path ensures the server runs with the correct, isolated environment.

**Manual config** — add to your settings (`~/.claude/settings.json`):

```json
{
  "mcpServers": {
    "nexus-mcp": {
      "command": "nexus-mcp-ci"
    }
  }
}
```

**After setup**, reload your VS Code window (Cmd+Shift+P → "Reload Window") or restart Claude Code for the MCP server to start.

**Usage in Claude Code:**
```
> index my codebase at ./my-project
> search for authentication logic
> find_symbol User
> explain Config
```

---

### Claude Desktop

Add to your Claude Desktop configuration:

| Platform | Config File Location |
|----------|---------------------|
| macOS | `~/Library/Application Support/Claude/claude_desktop_config.json` |
| Windows | `%APPDATA%\Claude\claude_desktop_config.json` |
| Linux | `~/.config/Claude/claude_desktop_config.json` |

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

Restart Claude Desktop after saving.

---

### Cursor

Cursor supports MCP servers through its extension system:

1. **Open Settings** → Extensions → MCP
2. **Add Server Configuration**:

```json
{
  "nexus-mcp": {
    "command": "nexus-mcp-ci",
    "transport": "stdio"
  }
}
```

Or add to `.cursor/mcp.json` in your project:

```json
{
  "servers": {
    "nexus-mcp": {
      "command": "nexus-mcp-ci"
    }
  }
}
```

---

### Windsurf (Codeium)

Windsurf supports MCP through Cascade:

1. Open **Cascade Settings**
2. Navigate to **MCP Servers**
3. Add configuration:

```json
{
  "nexus-mcp": {
    "command": "nexus-mcp-ci",
    "transport": "stdio"
  }
}
```

---

### Cline (VS Code)

Add to Cline's MCP settings in VS Code:

1. Open Command Palette (`Ctrl+Shift+P` / `Cmd+Shift+P`)
2. Search "Cline: Open MCP Settings"
3. Add:

```json
{
  "mcpServers": {
    "nexus-mcp": {
      "command": "nexus-mcp-ci"
    }
  }
}
```

---

### Zed Editor

Zed supports MCP through its assistant panel. Add to settings:

```json
{
  "assistant": {
    "mcp_servers": {
      "nexus-mcp": {
        "command": "nexus-mcp-ci"
      }
    }
  }
}
```

---

### Continue (VS Code / JetBrains)

Add to your Continue configuration (`~/.continue/config.json`):

```json
{
  "mcpServers": [
    {
      "name": "nexus-mcp",
      "command": "nexus-mcp-ci"
    }
  ]
}
```

---

### Generic MCP Client

For any MCP-compatible client, use stdio transport:

```bash
# Command to run
nexus-mcp

# Transport
stdio (stdin/stdout)

# Protocol
Model Context Protocol (MCP)
```

---

## Configuration

All settings use the `NEXUS_` environment variable prefix:

| Variable | Default | Description |
|----------|---------|-------------|
| `NEXUS_STORAGE_DIR` | `.nexus` | Storage directory for indexes and graph DB |
| `NEXUS_EMBEDDING_MODEL` | `bge-small-en` | Embedding model: `bge-small-en` (int8 ONNX) or `bge-small-en-torch` (needs the `torch` extra) |
| `NEXUS_EMBEDDING_DEVICE` | `auto` | PyTorch model only: `auto`, `cpu`, `cuda` or `mps`. The ONNX model is CPU only |
| `NEXUS_MAX_FILE_SIZE_MB` | `10` | Skip files larger than this |
| `NEXUS_CHUNK_MAX_CHARS` | `4000` | Max characters per code chunk |
| `NEXUS_MAX_MEMORY_MB` | `350` | Memory budget in MB |
| `NEXUS_SEARCH_MODE` | `hybrid` | Search mode: `hybrid`, `vector`, or `bm25` |
| `NEXUS_LOG_LEVEL` | `INFO` | Logging level |
| `NEXUS_LOG_FORMAT` | `text` | Log format: `text` or `json` |
| `NEXUS_PERMISSION_LEVEL` | `full` | Permission level: `full` or `read` |
| `NEXUS_AUDIT_ENABLED` | `true` | Enable audit logging |
| `NEXUS_RATE_LIMIT_ENABLED` | `false` | Enable per-tool rate limiting |
| `NEXUS_AUTO_WATCH` | `true` | Auto-reindex on file change (debounced watcher started after `index`) |
| `NEXUS_STALENESS_CHECK_INTERVAL` | `15` | Seconds between `status()`/`search()` staleness checks |

Example:

```bash
NEXUS_LOG_LEVEL=DEBUG NEXUS_SEARCH_MODE=vector nexus-mcp
```

---

## Running Tests

```bash
# All tests (843)
pytest -v

# Skip slow performance benchmarks
pytest -m "not slow"

# Lint
ruff check .
```

---

## Troubleshooting

### The model needs PyTorch, or the model download fails

If you see `This embedding model needs PyTorch`, you set `NEXUS_EMBEDDING_MODEL=bge-small-en-torch`
without the extra. Install it, or use the default model:

```bash
pip install 'nexus-mcp-ci[torch]'
# or
NEXUS_EMBEDDING_MODEL=bge-small-en nexus-mcp-ci
```

The default model downloads one 32 MB file from the Hugging Face hub on first use. Without a
network, copy the Hugging Face cache (`~/.cache/huggingface`) to the machine, or set `HF_HOME`.

**MCP server not picking up new packages:** If you installed packages but the MCP server still errors, the server process needs a restart. Reload your VS Code window, restart Claude Code, or restart Claude Desktop.

**`NEXUS_EMBEDDING_MODEL=jina-code`:** the model was removed in 3.0.0. Use `bge-small-en` and re-index.

### `ModuleNotFoundError: No module named 'nexus_mcp'`

Ensure you installed with `pip install -e .` from the project root and are using the correct Python version (3.10+). If using a venv, make sure it's activated: `source .venv/bin/activate`.

### `tree-sitter` FutureWarning

The warning `Language(path, name) is deprecated` is harmless and comes from the tree-sitter-languages compatibility layer. It does not affect functionality.

### High memory usage during indexing

The embedding model is loaded during indexing and unloaded after. Peak RSS may exceed the 350MB target briefly. Set `NEXUS_MAX_MEMORY_MB` to adjust the budget.

### `pip` resolves dependency conflicts

If you see dependency conflict warnings from other installed packages, these are unrelated to Nexus-MCP and can be safely ignored as long as `import nexus_mcp` succeeds.

### Demo fails at indexing step

Ensure `tree-sitter==0.21.3` and `tree-sitter-languages>=1.10.0` are installed. These are pinned for compatibility.

### Server not found after install

If `nexus-mcp` command is not found, ensure the install location is on your PATH. With a venv, activate it first. Without a venv, you may need `python3 -m nexus_mcp.server` as a fallback.

### MCP client can't connect

- Ensure `nexus-mcp` is on the PATH that the MCP client uses
- If installed in a venv, use the full path: `/path/to/Nexus-MCP/.venv/bin/nexus-mcp`
- Check the client's logs for connection errors
