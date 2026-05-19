"""AnchorLocator: find anchor node_ids from a query string.

Two strategies (matching CGM paper):
  1. Extractor: fuzzy string matching on names/paths (rapidfuzz)
  2. Inferer:   semantic embedding search (optional, requires embedder)
"""

from __future__ import annotations

import logging
from typing import Callable

from code_graph.index import GraphIndex
from code_graph.models import NodeType

logger = logging.getLogger(__name__)

_STOP_WORDS = {
    "the", "a", "an", "is", "in", "of", "to", "and", "or", "for",
    "how", "does", "what", "where", "which", "with", "that", "this",
    "function", "method", "class", "file", "module", "code", "def",
}

# Node types we want to anchor on (not REPO/PKG/ATTRIBUTE/TEXTFILE)
_ANCHOR_TYPES = {NodeType.FUNCTION, NodeType.CLASS, NodeType.FILE}


class AnchorLocator:
    def __init__(
        self,
        index: GraphIndex,
        fuzzy_limit: int = 5,
        fuzzy_score_cutoff: int = 60,
    ) -> None:
        self.index = index
        self.fuzzy_limit = fuzzy_limit
        self.fuzzy_score_cutoff = fuzzy_score_cutoff

    def locate(self, query: str, max_anchors: int = 8) -> set[str]:
        """Return a set of anchor node_ids for the given query."""
        anchors = self._fuzzy_locate(query)
        # cap to avoid subgraph explosion
        if len(anchors) > max_anchors:
            anchors = set(list(anchors)[:max_anchors])
        logger.debug("Anchor nodes for %r: %d anchors", query, len(anchors))
        return anchors

    def locate_with_semantic(
        self,
        query: str,
        embed_fn: Callable[[str], list[float]],
        top_k: int = 10,
    ) -> set[str]:
        """Fuzzy + semantic anchor search (use when embedder is available)."""
        anchors = self._fuzzy_locate(query)
        anchors |= self._semantic_locate(query, embed_fn, top_k)
        return anchors

    # ── fuzzy (Extractor) ────────────────────────────────────────────────────

    def _fuzzy_locate(self, query: str) -> set[str]:
        try:
            from rapidfuzz import process, fuzz
        except ImportError:
            logger.warning("rapidfuzz not installed — falling back to exact name match")
            return self._exact_locate(query)

        tokens = self._tokenize(query)
        result: set[str] = set()

        def _search(q: str) -> None:
            hits = process.extract(
                q,
                [text for text, _ in self.index.searchable],
                scorer=fuzz.WRatio,
                limit=self.fuzzy_limit,
                score_cutoff=self.fuzzy_score_cutoff,
            )
            for text, score, idx in hits:
                node_id = self.index.searchable[idx][1]
                node = self.index.node(node_id)
                if node and node.type in _ANCHOR_TYPES:
                    result.add(node_id)

        # search by full query and individual tokens
        _search(query)
        for token in tokens:
            if len(token) >= 3:
                _search(token)

        return result

    def _exact_locate(self, query: str) -> set[str]:
        """Scored fuzzy match using difflib (stdlib) — returns top-N by similarity."""
        import difflib

        tokens = self._tokenize(query)
        if not tokens:
            return set()

        # Score every searchable entry against every query token
        scored: dict[str, float] = {}
        for text, node_id in self.index.searchable:
            node = self.index.node(node_id)
            if not node or node.type not in _ANCHOR_TYPES:
                continue
            text_lower = text.lower()
            best = 0.0
            for token in tokens:
                s = difflib.SequenceMatcher(None, token, text_lower, autojunk=False).ratio()
                # exact substring bonus
                if token in text_lower:
                    s = max(s, 0.75)
                best = max(best, s)
            if best >= 0.6:
                prev = scored.get(node_id, 0.0)
                if best > prev:
                    scored[node_id] = best

        # Return top-K by score
        top = sorted(scored.items(), key=lambda x: x[1], reverse=True)[:self.fuzzy_limit]
        return {node_id for node_id, _ in top}

    # ── semantic (Inferer) ───────────────────────────────────────────────────

    def _semantic_locate(
        self,
        query: str,
        embed_fn: Callable[[str], list[float]],
        top_k: int,
    ) -> set[str]:
        try:
            import numpy as np
        except ImportError:
            logger.warning("numpy not available — skipping semantic anchor search")
            return set()

        # Build embedding index for searchable nodes (lazy, not cached yet)
        node_ids = []
        texts = []
        for text, node_id in self.index.searchable:
            node = self.index.node(node_id)
            if node and node.type in _ANCHOR_TYPES:
                node_ids.append(node_id)
                texts.append(text)

        if not texts:
            return set()

        query_vec = np.array(embed_fn(query))
        node_vecs = np.array([embed_fn(t) for t in texts])

        # cosine similarity
        norms = np.linalg.norm(node_vecs, axis=1, keepdims=True)
        norms[norms == 0] = 1e-9
        node_vecs_norm = node_vecs / norms
        query_norm = query_vec / (np.linalg.norm(query_vec) or 1e-9)
        scores = node_vecs_norm @ query_norm

        top_indices = np.argsort(scores)[::-1][:top_k]
        return {node_ids[i] for i in top_indices}

    # ── helpers ───────────────────────────────────────────────────────────────

    @staticmethod
    def _tokenize(query: str) -> list[str]:
        import re
        tokens = re.split(r"[\s\-_./\\]+", query.lower())
        return [t for t in tokens if t and t not in _STOP_WORDS]
