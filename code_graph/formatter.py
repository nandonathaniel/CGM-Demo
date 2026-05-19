"""SubgraphFormatter: serialize a subgraph into a compact LLM-readable string.

Two modes:
  - compact: signatures + paths only (~500 tokens for 50-node subgraph)
  - full:    signatures + full code content (use when model needs to edit)
"""

from __future__ import annotations

from code_graph.models import Graph, Node, NodeType

_TYPE_ORDER = {
    NodeType.REPO: 0,
    NodeType.PACKAGE: 1,
    NodeType.FILE: 2,
    NodeType.CLASS: 3,
    NodeType.FUNCTION: 4,
    NodeType.ATTRIBUTE: 5,
    NodeType.TEXTFILE: 6,
}

_INCLUDE_TYPES_COMPACT = {NodeType.FILE, NodeType.CLASS, NodeType.FUNCTION}


def _sort_key(node: Node) -> tuple[int, str, int]:
    return (_TYPE_ORDER.get(node.type, 9), node.path or node.name, node.start_line)


class SubgraphFormatter:
    def format_compact(self, node_ids: set[str], graph: Graph) -> str:
        """Compact repr: type + name/signature + file location. No code bodies."""
        # Separate FILE nodes from content nodes
        file_nodes: dict[str, Node] = {}  # path → FILE node
        content_nodes: list[Node] = []

        for nid in node_ids:
            n = graph.get(nid)
            if not n or n.type not in _INCLUDE_TYPES_COMPACT:
                continue
            if n.type == NodeType.FILE:
                path = n.path or n.name
                file_nodes[path] = n
            else:
                content_nodes.append(n)

        # Group content nodes by their file path
        from collections import defaultdict
        by_file: dict[str, list[Node]] = defaultdict(list)
        for n in content_nodes:
            key = n.path or "?"
            by_file[key].append(n)

        # All file paths: those with FILE nodes + those that only appear via content
        all_files = sorted(set(file_nodes) | set(by_file))

        lines: list[str] = ["=== Code Graph Subgraph ===\n"]

        for file_path in all_files:
            lines.append(f"\n📄 {file_path}")
            file_content = sorted(by_file.get(file_path, []), key=_sort_key)
            for node in file_content:
                loc = f":{node.start_line}-{node.end_line}" if node.start_line else ""
                if node.type == NodeType.CLASS:
                    parents = node.extra.get("superclasses", "")
                    parent_str = f"({parents})" if parents else ""
                    lines.append(f"  CLASS {node.name}{parent_str}  [{file_path}{loc}]")
                elif node.type == NodeType.FUNCTION:
                    raw_header = node.extra.get("header") or node.name
                    header = raw_header.lstrip()
                    if not (header.startswith("def ") or header.startswith("async def ")):
                        header = f"def {header}"
                    lines.append(f"    {header}  [{file_path}{loc}]")

        # stats footer
        fn_count = sum(1 for ns in by_file.values() for n in ns if n.type == NodeType.FUNCTION)
        cls_count = sum(1 for ns in by_file.values() for n in ns if n.type == NodeType.CLASS)
        file_count = len(all_files)
        lines.append(f"\n[{file_count} files, {cls_count} classes, {fn_count} functions]")
        return "\n".join(lines)

    def format_full(self, node_ids: set[str], graph: Graph) -> str:
        """Full repr: includes code bodies. Use only for small subgraphs."""
        nodes = [n for nid in node_ids if (n := graph.get(nid)) and n.type in _INCLUDE_TYPES_COMPACT]
        nodes.sort(key=_sort_key)

        lines: list[str] = ["=== Code Graph Subgraph (full) ===\n"]
        current_file: str | None = None

        for node in nodes:
            if node.type == NodeType.FILE:
                current_file = node.path or node.name
                lines.append(f"\n# {current_file}")
            elif node.type == NodeType.CLASS:
                loc = f":{node.start_line}" if node.start_line else ""
                lines.append(f"\n## class {node.name}  [{current_file}{loc}]")
                if node.text:
                    lines.append(f"```python\n{node.text}\n```")
            elif node.type == NodeType.FUNCTION:
                header = node.extra.get("header") or node.name
                loc = f":{node.start_line}" if node.start_line else ""
                lines.append(f"\n### {header}  [{current_file}{loc}]")
                if node.text:
                    lines.append(f"```python\n{node.text}\n```")

        return "\n".join(lines)

    def format_stats(self, graph: Graph) -> str:
        """One-line graph statistics for the demo."""
        s = graph.stats
        return (
            f"Graph: {s.get('nodes.total', 0)} nodes "
            f"({s.get('nodes.Function', 0)} funcs, "
            f"{s.get('nodes.Class', 0)} classes, "
            f"{s.get('nodes.File', 0)} files, "
            f"{s.get('nodes.Package', 0)} pkgs)  |  "
            f"{s.get('edges.total', 0)} edges "
            f"({s.get('edges.calls', 0)} calls, "
            f"{s.get('edges.imports', 0)} imports, "
            f"{s.get('edges.extends', 0)} extends)"
        )
