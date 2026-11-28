# Using nexus-mcp

The server instructions and the tool descriptions say which tool answers which question.
Three more points:

- For "where is", "how does" and "what calls" questions, call `search`, `find_symbol` or `graph`
  first, before Grep, Glob or a file read. One call returns the code, so no read follows.
- The index is already attached. Do not call `index` first: call it only after a tool answers
  "No codebase indexed".
- Use the exact argument names: `find_symbol(symbol_name=...)`, `search(query=...)` and
  `graph(symbol_name=..., direction=..., transitive=...)`. None of them takes a `path`.
- Put all the names you need in one `find_symbol` call, not one call or read per name.
- With linked repos (`nexus-mcp-ci link`), `search` and `find_symbol` also look in them, and a path
  starts with the repo name. `graph` follows client calls to the routes of the other repos: a line
  that ends with `via GET /orders/{}` is such a call. Use `transitive=true` for the impact across repos.
- A `warning` field means a background reindex runs, so a result can be a little old.
- For a project of a few thousand lines, or files outside the indexed path, read the
  files directly.
