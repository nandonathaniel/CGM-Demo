"""GraphIndex: precomputed lookup tables for fast anchor search and BFS traversal.

Zero external dependencies — pure Python adjacency lists.
"""

from __future__ import annotations

from collections import defaultdict, deque

from code_graph.models import EdgeType, Graph, Node, NodeType


class GraphIndex:
    def __init__(self, graph: Graph) -> None:
        self.graph = graph
        # name (lowercased) → [node_ids]
        self._by_name: dict[str, list[str]] = defaultdict(list)
        # file path → node_id
        self._by_path: dict[str, str] = {}
        # all (text, node_id) pairs for fuzzy matching
        self.searchable: list[tuple[str, str]] = []
        # adjacency: out-edges and in-edges (any type)
        self._out: dict[str, list[str]] = defaultdict(list)
        self._in: dict[str, list[str]] = defaultdict(list)
        # contains edges only: parent → [children]
        self._contains: dict[str, list[str]] = defaultdict(list)
        # reverse contains: child → parent (for path-to-root)
        self._parent: dict[str, str] = {}

        self._build()

    def _build(self) -> None:
        for node_id, node in self.graph.nodes.items():
            if node.type in (NodeType.FUNCTION, NodeType.CLASS, NodeType.FILE, NodeType.PACKAGE):
                if node.name:
                    self._by_name[node.name.lower()].append(node_id)
                    self.searchable.append((node.name, node_id))
                if node.path:
                    self._by_path[node.path] = node_id
                    basename = node.path.split("/")[-1]
                    self._by_name[basename.lower()].append(node_id)
                    self.searchable.append((node.path, node_id))
                header = node.extra.get("header", "")
                if header and header != node.name:
                    self.searchable.append((header, node_id))

        # adjacency by edge type: type → source → [targets]
        self._out_by_type: dict[EdgeType, dict[str, list[str]]] = defaultdict(lambda: defaultdict(list))

        for edge in self.graph.edges:
            s, t = edge.source, edge.target
            self._out[s].append(t)
            self._in[t].append(s)
            self._out_by_type[edge.type][s].append(t)
            if edge.type == EdgeType.CONTAINS:
                self._contains[s].append(t)
                self._parent[t] = s

    # ── lookups ───────────────────────────────────────────────────────────────

    def get_by_name(self, name: str) -> list[str]:
        return self._by_name.get(name.lower(), [])

    def get_by_path(self, path: str) -> str | None:
        return self._by_path.get(path)

    def get_neighbors_by_type(self, node_id: str, edge_type: EdgeType) -> list[str]:
        return self._out_by_type[edge_type].get(node_id, [])

    # ── BFS (any edge, both directions) ──────────────────────────────────────

    def get_neighbors(self, node_id: str, hops: int = 1) -> set[str]:
        visited: set[str] = {node_id}
        frontier = {node_id}
        for _ in range(hops):
            nxt: set[str] = set()
            for n in frontier:
                nxt.update(self._out.get(n, []))
                nxt.update(self._in.get(n, []))
            frontier = nxt - visited
            visited |= frontier
        return visited - {node_id}

    # ── contains tree ────────────────────────────────────────────────────────

    def get_contains_children(self, node_id: str) -> list[str]:
        return self._contains.get(node_id, [])

    def get_all_descendants(self, node_id: str) -> set[str]:
        result: set[str] = set()
        queue = deque(self._contains.get(node_id, []))
        while queue:
            n = queue.popleft()
            if n not in result:
                result.add(n)
                queue.extend(self._contains.get(n, []))
        return result

    def get_path_to_root(self, node_id: str) -> list[str]:
        """Walk CONTAINS parent edges up to the REPO root."""
        path = [node_id]
        current = node_id
        seen: set[str] = {node_id}
        while current in self._parent:
            current = self._parent[current]
            if current in seen:
                break
            seen.add(current)
            path.append(current)
        return path

    # ── node access ───────────────────────────────────────────────────────────

    def node(self, node_id: str) -> Node | None:
        return self.graph.get(node_id)
