"""code_graph: build and search a repository-level code graph.

Public API:
    CodeGraphSearcher.from_repo(repo_path) -> CodeGraphSearcher
    searcher.search(query) -> str          # compact subgraph for LLM
    searcher.stats() -> str                # graph statistics
"""

from __future__ import annotations

import logging
from pathlib import Path

from code_graph.anchor import AnchorLocator
from code_graph.builder import build_graph
from code_graph.expander import SubgraphExpander
from code_graph.formatter import SubgraphFormatter
from code_graph.index import GraphIndex
from code_graph.models import Graph
from code_graph import store

logger = logging.getLogger(__name__)

__all__ = ["CodeGraphSearcher", "build_graph", "Graph"]


class CodeGraphSearcher:
    """One-stop interface: build graph → search → format for LLM."""

    def __init__(self, graph: Graph) -> None:
        self._graph = graph
        self._index = GraphIndex(graph)
        self._anchor = AnchorLocator(self._index)
        self._expander = SubgraphExpander(self._index)
        self._formatter = SubgraphFormatter()

    # ── constructors ─────────────────────────────────────────────────────────

    @classmethod
    def from_repo(
        cls,
        repo_path: str | Path,
        *,
        force_rebuild: bool = False,
        cache_dir: Path | None = None,
        exclude_dirs: set[str] | None = None,
    ) -> "CodeGraphSearcher":
        """Build (or load cached) graph from a Python repository."""
        graph = store.get_or_build(
            repo_path,
            force_rebuild=force_rebuild,
            cache_dir=cache_dir,
            exclude_dirs=exclude_dirs,
        )
        return cls(graph)

    @classmethod
    def from_json(cls, json_path: str | Path) -> "CodeGraphSearcher":
        """Load graph from a pre-built JSON file (e.g. memos_codegraph.json)."""
        graph = store.load(json_path)
        return cls(graph)

    # ── search ────────────────────────────────────────────────────────────────

    def search(
        self,
        query: str,
        *,
        hops: int = 1,
        mode: str = "compact",
    ) -> str:
        """Search the code graph and return a formatted subgraph.

        Args:
            query: Natural language or keyword query.
            hops:  BFS expansion depth (1 = local dependencies only).
            mode:  "compact" (signatures only) or "full" (with code bodies).

        Returns:
            LLM-ready string describing the relevant subgraph.
        """
        anchors = self._anchor.locate(query)
        if not anchors:
            return f"No anchor nodes found for query: {query!r}"

        node_ids = self._expander.expand(anchors, hops=hops)

        if mode == "full":
            return self._formatter.format_full(node_ids, self._graph)
        return self._formatter.format_compact(node_ids, self._graph)

    def search_strict(self, query: str, hops: int = 1) -> str:
        """Minimal search: anchor + BFS only, no root path, no file internals."""
        anchors = self._anchor.locate(query)
        if not anchors:
            return f"No anchor nodes found for query: {query!r}"
        node_ids = self._expander.expand_strict(anchors, hops=hops)
        return self._formatter.format_compact(node_ids, self._graph)

    # ── info ──────────────────────────────────────────────────────────────────

    def stats(self) -> str:
        return self._formatter.format_stats(self._graph)

    @property
    def graph(self) -> Graph:
        return self._graph

    @property
    def index(self) -> GraphIndex:
        return self._index
