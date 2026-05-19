# code_graph — Repo-Level Code Graph Search

A pure-Python implementation of repository-level code graph construction and search, based on the **CodeFuse-CGM** paper (NeurIPS 2025).

---

## What Is This?

When an AI agent (like Claude Code) needs to find relevant code in a large repo, the naive approach is to load all source files into context — which can cost **100K+ tokens** for a medium repo. This module builds a **structural graph** of the codebase and uses it to retrieve only the relevant subgraph for a given query, typically **~200–500 tokens** instead.

```
Query: "memory search"
  ↓
Anchor Locator (fuzzy match on names/paths)
  ↓  finds: search(), _fuzzy_locate(), AnchorLocator
BFS Expand (1-hop neighbors via CALLS/IMPORTS/CONTAINS)
  ↓  adds: GraphIndex, NodeType, locate()
Formatter (compact signatures, no code bodies)
  ↓
~250 tokens  vs  ~12,000 tokens flat  →  95% savings
```

---

## Method: CodeFuse-CGM

Based on: **CodeFuse-CGM: A Graph-Based Code Memory for Repository-Level Code Generation** (arxiv 2505.16901, NeurIPS 2025).

The paper proposes building a directed graph G = (V, E) over a codebase:

### Node Types
| Type | Description |
|------|-------------|
| `REPO` | Repository root (one per graph) |
| `PACKAGE` | Python package directory (`__init__.py`) |
| `FILE` | `.py` source file |
| `CLASS` | Class definition |
| `FUNCTION` | Function / method definition |
| `ATTRIBUTE` | Module-level or class-level variable |
| `TEXTFILE` | Non-Python text files (`.md`, `.yaml`, etc.) |

### Edge Types
| Type | Description |
|------|-------------|
| `CONTAINS` | Hierarchical: REPO→PKG→FILE→CLASS→FUNC |
| `CALLS` | `foo()` calls `bar()` (cross-file resolved) |
| `IMPORTS` | `from module import X` |
| `EXTENDS` | Class inheritance (`class A(B)`) |

### Retrieval Algorithm (CGM Section 4.3)
1. **Anchor** — find anchor nodes matching the query (fuzzy string match on names/paths)
2. **Expand** — BFS from anchors for `hops` steps following any edge type
3. **Root path** — walk CONTAINS edges upward to REPO for connectivity context
4. **Format** — serialize as compact signatures (no code bodies) for LLM context

### Why CGM and Not Tree-sitter?

Tree-sitter is a **single-file parser** — it gives you the AST of one file at a time. It cannot resolve cross-file relationships like:
- Which function in `file_a.py` calls which function in `file_b.py`
- Which class imports from which module
- Which class inherits from a class defined elsewhere

CGM uses Python's `ast` module to parse each file AND resolves cross-file references by building a module-to-file index and matching import names. This is what enables the CALLS/IMPORTS/EXTENDS edges in the graph.

---

## Install Requirements

No mandatory external dependencies — everything works with **Python stdlib only**.

```
Python >= 3.10 (uses match-case, walrus operator, union types)
```

Optional (for better anchor quality):
```bash
pip install rapidfuzz   # faster + better fuzzy matching; falls back to difflib if absent
pip install numpy       # only needed for semantic (embedding) anchor search
```

The builder uses only: `ast`, `os`, `pathlib`, `collections`, `dataclasses`, `json`, `hashlib`, `difflib`.

---

## Commands

### Build and search any Python repo

```bash
# Build graph from a repo + run a query
python -m code_graph.demo --repo /path/to/your/repo --query "authentication"

# Multiple queries
python -m code_graph.demo --repo /path/to/repo \
  --query "login flow" \
  --query "database connection"

# Exclude large non-source directories
python -m code_graph.demo --repo /path/to/repo \
  --exclude tests \
  --exclude docs \
  --exclude node_modules \
  --query "search"

# Force rebuild (ignore cache)
python -m code_graph.demo --repo /path/to/repo --force-rebuild --query "auth"

# Full output including code bodies (use for small subgraphs)
python -m code_graph.demo --repo /path/to/repo --query "auth" --mode full

# Expand 2 hops instead of 1 (broader context)
python -m code_graph.demo --repo /path/to/repo --query "auth" --hops 2
```

### Load a pre-built graph JSON

```bash
python -m code_graph.demo --json path/to/graph.json --query "memory search"
```

### Self-referential demo (the code_graph module graphing itself)

```bash
# From the og-memory repo root:
python -m code_graph.demo --repo code_graph --query "anchor fuzzy" --query "BFS expand"
```

### MemOS large-scale demo

```bash
# Pre-built graph (loads in ~3s, searches in ~1.5s)
python -m code_graph.demo --json CodeFuse-CGM/out/memos_codegraph.json \
  --query "memory search" --query "add memory"

# Fresh build from source (takes ~66s to build, cached after)
python -m code_graph.demo --repo CodeFuse-CGM/MemOS \
  --query "memory search" --query "add memory"
```

---

## How to Replicate on a Different Repo

### Step 1 — Point at any Python repo

```bash
python -m code_graph.demo --repo /absolute/path/to/target-repo --query "your query"
```

The first run builds and caches the graph at `.code_graph_cache/<repo-name>_<hash>.graph.json`. Subsequent runs load from cache in < 1s.

### Step 2 — Exclude non-source directories

If the repo contains large directories that aren't source code (test fixtures, generated files, vendored deps, data dumps), exclude them:

```bash
python -m code_graph.demo --repo /path/to/repo \
  --exclude .venv \
  --exclude node_modules \
  --exclude "fixtures" \
  --exclude "data" \
  --query "your query"
```

Default exclusions (always applied): `.git`, `.venv`, `venv`, `env`, `__pycache__`, `node_modules`, `dist`, `build`, `.pytest_cache`, `.tox`, `.mypy_cache`, `.code_graph_cache`.

### Step 3 — Use as a Python API

```python
from code_graph import CodeGraphSearcher

# Build or load from cache
searcher = CodeGraphSearcher.from_repo(
    "/path/to/repo",
    exclude_dirs={"tests", "docs"},   # optional extra excludes
    force_rebuild=False,               # set True to ignore cache
)

# Show graph statistics
print(searcher.stats())
# → Graph: 158 nodes (79 funcs, 13 classes, 9 files, 0 pkgs) | 307 edges ...

# Search (returns LLM-ready string ~200-500 tokens)
result = searcher.search("authentication flow", hops=1)
print(result)

# Load from a pre-built JSON
searcher2 = CodeGraphSearcher.from_json("path/to/graph.json")
```

---

## File Structure

```
code_graph/
├── __init__.py      # Public API: CodeGraphSearcher
├── models.py        # Dataclasses: NodeType, EdgeType, Node, Edge, Graph
├── builder.py       # build_graph(repo_path) → Graph  (uses ast module)
├── store.py         # Disk cache + in-process singleton
├── index.py         # GraphIndex: adjacency lists, BFS, path-to-root
├── anchor.py        # AnchorLocator: fuzzy + semantic anchor search
├── expander.py      # SubgraphExpander: BFS subgraph expansion
├── formatter.py     # SubgraphFormatter: compact / full output
└── demo.py          # CLI demo script
```

---

## Performance

| Repo | Files | Nodes | Edges | Build Time | Query Time | Tokens/Query |
|------|-------|-------|-------|-----------|-----------|-------------|
| `code_graph/` (self) | 9 | 158 | 307 | 0.4s (fresh) / 0.04s (cache) | ~20-45ms | ~200-280 |
| `og_memory_mcp/` | 4 | 16 | 27 | 0.25s | ~5-12ms | ~70-110 |
| MemOS (large) | 547 | 6661 | 49513 | ~66s (fresh) / 2s (cache) | ~1.5s | ~500-2000 |

**Token savings vs. loading all functions flat:**
- Small repo (79 funcs): ~95% savings
- Large repo (3238 funcs): ~99% savings

---

## Known Limitations

1. **Python only** — the builder uses `ast.parse()` which only works on Python source. Other languages would need a different parser.
2. **Difflib fallback quality** — without `rapidfuzz`, fuzzy anchor matching is slower and less accurate for long queries. Install `rapidfuzz` for production use.
3. **Large god-files** — repos with 1000+ line files containing many functions with similar names (like MemOS `single_cube.py`) will produce large subgraphs because many functions match the query and their 1-hop neighborhoods overlap.
4. **Cross-file CALLS resolution** — the builder resolves calls using import alias tracking and qualname matching. Dynamic calls (e.g. `getattr(obj, method_name)()`) are not captured.
5. **No incremental update** — changing a file requires rebuilding the whole graph (`--force-rebuild`). A file-watcher + incremental update is a future improvement.
