"""SubgraphExpander: expand anchor nodes into a connected subgraph.

Implements the CGM paper Retriever algorithm (Section 4.3):
  1. Start from anchor nodes
  2. Expand 1-hop neighbors (local dependencies)
  3. Add path-to-root for connectivity (upstream context)
  4. Expand FILE nodes to include all their inner nodes (classes, functions)
"""

from __future__ import annotations

from code_graph.index import GraphIndex
from code_graph.models import NodeType


class SubgraphExpander:
    def __init__(self, index: GraphIndex) -> None:
        self.index = index

    def expand(
        self,
        anchor_ids: set[str],
        *,
        hops: int = 1,
        include_file_internals: bool = True,
        include_root_path: bool = True,
    ) -> set[str]:
        """Expand anchor nodes into a connected subgraph.

        Returns the full set of node_ids in the subgraph.
        """
        if not anchor_ids:
            return set()

        result = set(anchor_ids)

        # Step 1: BFS expand `hops` steps (all edge types)
        for anchor_id in anchor_ids:
            result |= self.index.get_neighbors(anchor_id, hops=hops)

        # Step 2: path to root for connectivity + upstream context
        if include_root_path:
            for anchor_id in anchor_ids:
                path = self.index.get_path_to_root(anchor_id)
                result.update(path)

        # Step 3: for FILE anchors only, include all inner nodes.
        # Files dragged in by BFS/path-to-root are kept as headers without explosion.
        if include_file_internals:
            file_anchors = {
                nid for nid in anchor_ids
                if (n := self.index.node(nid)) and n.type == NodeType.FILE
            }
            for file_id in file_anchors:
                result |= self.index.get_all_descendants(file_id)

        return result

    def expand_strict(
        self,
        anchor_ids: set[str],
        *,
        hops: int = 1,
    ) -> set[str]:
        """Minimal expansion: anchors + 1-hop only, no root path, no file internals.

        Useful when you want tight context (fewer tokens).
        """
        result = set(anchor_ids)
        for anchor_id in anchor_ids:
            result |= self.index.get_neighbors(anchor_id, hops=hops)
        return result
