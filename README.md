# CGM-Demo

Demo of **code graph** search over a large Python repository — based on the CodeFuse-CGM paper (NeurIPS 2025).

---

## Setup

```bash
git clone <repo-url>
cd CGM-Demo
pip install rapidfuzz   # optional (if you want to build graph no need to download this)
```

---

## Commands

### Build graph and run demo queries

```bash
python3 -m code_graph.demo --repo scikit-learn # or you can put any repo you want
```

### Search with a custom query

```bash
python3 -m code_graph.demo --repo scikit-learn --query "fit" --query "predict"
```

### Change BFS depth (default: 1 hop)

```bash
python3 -m code_graph.demo --repo scikit-learn --query "cross_val_score" --hops 2
```

### Load a pre-built graph (skips rebuild)

```bash
python3 -m code_graph.demo --json scikit-learn/.codegraph_cache.json --query "fit"
```

### Force rebuild the graph from scratch

```bash
python3 -m code_graph.demo --repo scikit-learn --force-rebuild
```

### Full output mode (show code bodies, not just signatures)

```bash
python3 -m code_graph.demo --repo scikit-learn --query "fit" --mode full
```

### Exclude specific directories

```bash
python3 -m code_graph.demo --repo scikit-learn --exclude tests --exclude benchmarks
```

### Render graph to DOT/SVG (requires graphviz)

```bash
python3 -m code_graph.demo --repo scikit-learn --render out/
```

---

For a full explanation of how the graph works, node types, edge types, and the retrieval algorithm, see [`code_graph/README.md`](code_graph/README.md).
