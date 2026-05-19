#!/usr/bin/env python3
"""Demo: build and search a code graph from any Python repository.

Usage:
    python -m code_graph.demo --repo /path/to/any/repo
    python -m code_graph.demo --repo /path/to/repo --query "authentication"
    python -m code_graph.demo --json out/memos_codegraph.json --query "memory search"
"""

from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path


def main() -> None:
    parser = argparse.ArgumentParser(description="Code Graph demo")
    src = parser.add_mutually_exclusive_group(required=True)
    src.add_argument("--repo", help="Path to a Python repository to analyze")
    src.add_argument("--json", help="Path to a pre-built code graph JSON")
    parser.add_argument("--query", "-q", action="append", default=[],
                        help="Search query (can be passed multiple times)")
    parser.add_argument("--hops", type=int, default=1,
                        help="BFS expansion depth (default: 1)")
    parser.add_argument("--mode", choices=["compact", "full"], default="compact",
                        help="Output mode: compact (signatures) or full (with code)")
    parser.add_argument("--force-rebuild", action="store_true",
                        help="Force re-build even if cache exists")
    parser.add_argument("--exclude", action="append", default=[],
                        metavar="DIR", help="Directory name to exclude (can repeat)")
    parser.add_argument("--render", metavar="OUT_DIR",
                        help="Also render DOT/SVG to this directory (requires graphviz)")
    args = parser.parse_args()

    # ── import ────────────────────────────────────────────────────────────────
    sys.path.insert(0, str(Path(__file__).parent.parent))
    from code_graph import CodeGraphSearcher

    # ── build / load ──────────────────────────────────────────────────────────
    print("=" * 60)
    if args.repo:
        repo_path = Path(args.repo).resolve()
        print(f"Repository : {repo_path}")
        print(f"Building graph {'(force rebuild)' if args.force_rebuild else '(or loading cache)'}...")
        t0 = time.perf_counter()
        searcher = CodeGraphSearcher.from_repo(
            repo_path,
            force_rebuild=args.force_rebuild,
            exclude_dirs=set(args.exclude) if args.exclude else None,
        )
        elapsed = time.perf_counter() - t0
        print(f"Done in {elapsed:.2f}s")
    else:
        json_path = Path(args.json)
        print(f"Loading graph from {json_path}")
        t0 = time.perf_counter()
        searcher = CodeGraphSearcher.from_json(json_path)
        elapsed = time.perf_counter() - t0
        print(f"Done in {elapsed:.2f}s")

    print()
    print(searcher.stats())
    print("=" * 60)

    # ── render ────────────────────────────────────────────────────────────────
    if args.render:
        _render(searcher.graph, Path(args.render))

    # ── queries ───────────────────────────────────────────────────────────────
    queries = args.query or _default_queries(searcher)

    for query in queries:
        print(f"\n{'─' * 60}")
        print(f"Query: {query!r}  (hops={args.hops})")
        print("─" * 60)

        t0 = time.perf_counter()
        result = searcher.search(query, hops=args.hops, mode=args.mode)
        elapsed = time.perf_counter() - t0

        print(result)

        # token estimate (rough: 1 token ≈ 4 chars)
        tokens_estimate = len(result) // 4
        print(f"\n[search took {elapsed*1000:.1f}ms, ~{tokens_estimate} tokens]")

    print("\n" + "=" * 60)
    _show_token_savings(searcher)


def _default_queries(searcher) -> list[str]:
    """Pick a few interesting queries from the graph itself."""
    from code_graph.models import NodeType
    fn_names = [
        n.name for n in searcher.graph.nodes.values()
        if n.type == NodeType.FUNCTION and not n.name.startswith("_")
    ]
    # pick 3 diverse function names as demo queries
    step = max(1, len(fn_names) // 3)
    return fn_names[::step][:3] or ["search", "init", "process"]


def _render(graph, out_dir: Path) -> None:
    """Render full graph + contains-only view to DOT/SVG."""
    import json, shutil, subprocess
    from pathlib import Path

    out_dir.mkdir(parents=True, exist_ok=True)

    # build raw dict for render_codegraph
    nodes_raw = []
    edges_raw = []
    for node in graph.nodes.values():
        d = {"nodeType": node.type.value, "id": node.id, "name": node.name}
        if node.path:
            d["filePath"] = node.path
        if node.extra.get("header"):
            d["header"] = node.extra["header"]
        nodes_raw.append(d)
    for edge in graph.edges:
        edges_raw.append({"edgeType": edge.type.value, "source": edge.source, "target": edge.target})

    tmp_json = out_dir / f"{graph.repo_name}.graph.json"
    tmp_json.write_text(json.dumps({"nodes": nodes_raw, "edges": edges_raw}))
    print(f"Saved graph JSON → {tmp_json}")

    # render contains-only (manageable size)
    script = Path(__file__).parent.parent / "CodeFuse-CGM" / "scripts" / "render_codegraph.py"
    if script.exists():
        for edge_type, suffix in [("contains", "contains"), ("calls", "calls_sample")]:
            dot_out = out_dir / f"{graph.repo_name}_{suffix}.dot"
            svg_out = out_dir / f"{graph.repo_name}_{suffix}.svg"
            cmd = [
                sys.executable, str(script),
                "--graph", str(tmp_json),
                "--dot-out", str(dot_out),
            ]
            if edge_type == "calls":
                cmd += ["--edge-type", "calls", "--max-nodes", "80", "--layout", "sfdp"]
            else:
                cmd += ["--edge-type", "contains"]

            if shutil.which("dot"):
                cmd += ["--svg-out", str(svg_out)]

            try:
                subprocess.run(cmd, check=True, capture_output=True)
                print(f"Rendered {edge_type} graph → {svg_out if shutil.which('dot') else dot_out}")
            except subprocess.CalledProcessError as e:
                print(f"Render failed: {e.stderr.decode()[:200]}")
    else:
        print("render_codegraph.py not found — skipping SVG render")


def _show_token_savings(searcher) -> None:
    """Show how much token savings the graph provides vs. flat search."""
    from code_graph.models import NodeType

    total_fn = sum(
        1 for n in searcher.graph.nodes.values() if n.type == NodeType.FUNCTION
    )
    avg_fn_tokens = 150  # ~600 chars per function on average
    flat_tokens = total_fn * avg_fn_tokens

    # typical subgraph: ~30-80 nodes, compact format ~500 tokens
    typical_subgraph_tokens = 500

    savings_pct = int((1 - typical_subgraph_tokens / max(flat_tokens, 1)) * 100)
    print(f"Token savings estimate:")
    print(f"  Flat search (all {total_fn} functions): ~{flat_tokens:,} tokens")
    print(f"  Graph subgraph search:                 ~{typical_subgraph_tokens:,} tokens")
    print(f"  Savings: ~{savings_pct}%")


if __name__ == "__main__":
    main()
