"""Load, save, and cache Graph objects by repo path."""

from __future__ import annotations

import hashlib
import json
import logging
from pathlib import Path

from code_graph.models import Graph

logger = logging.getLogger(__name__)

# In-process cache: repo_path → Graph
_cache: dict[str, Graph] = {}

# Default location to store generated graph JSONs
_DEFAULT_CACHE_DIR = Path(__file__).parent.parent / ".code_graph_cache"


def cache_path_for_repo(repo_path: str | Path, cache_dir: Path | None = None) -> Path:
    """Deterministic JSON path for a given repo."""
    repo_path = Path(repo_path).resolve()
    digest = hashlib.sha256(str(repo_path).encode()).hexdigest()[:12]
    name = repo_path.name
    base = cache_dir or _DEFAULT_CACHE_DIR
    return base / f"{name}_{digest}.graph.json"


def load(json_path: str | Path) -> Graph:
    """Load Graph from a JSON file."""
    json_path = Path(json_path)
    logger.info("Loading graph from %s", json_path)
    data = json.loads(json_path.read_text(encoding="utf-8"))
    return Graph.from_dict(data)


def save(graph: Graph, json_path: str | Path) -> None:
    """Save Graph to a JSON file (raw node/edge dicts, compatible with CGM parser)."""
    json_path = Path(json_path)
    json_path.parent.mkdir(parents=True, exist_ok=True)

    nodes_out = []
    for node in graph.nodes.values():
        d: dict = {
            "nodeType": node.type.value,
            "id": node.id,
            "name": node.name,
        }
        if node.path:
            d["filePath"] = node.path
        if node.text:
            d["text"] = node.text
            d["clean_text"] = node.text
        if node.start_line:
            d["startLoc"] = node.start_line
        if node.end_line:
            d["endLoc"] = node.end_line
        d.update(node.extra)
        nodes_out.append(d)

    edges_out = [
        {"edgeType": e.type.value, "source": e.source, "target": e.target}
        for e in graph.edges
    ]
    json_path.write_text(
        json.dumps({"nodes": nodes_out, "edges": edges_out}, indent=2, ensure_ascii=False),
        encoding="utf-8",
    )
    logger.info("Saved graph to %s (%d nodes, %d edges)", json_path, len(nodes_out), len(edges_out))


def get_or_build(
    repo_path: str | Path,
    *,
    cache_dir: Path | None = None,
    force_rebuild: bool = False,
    exclude_dirs: set[str] | None = None,
) -> Graph:
    """Return cached Graph or build from repo_path if not yet built."""
    from code_graph.builder import build_graph, DEFAULT_EXCLUDE_DIRS

    repo_path = Path(repo_path).resolve()
    key = str(repo_path)

    if not force_rebuild and key in _cache:
        return _cache[key]

    json_path = cache_path_for_repo(repo_path, cache_dir)

    if not force_rebuild and json_path.exists():
        logger.info("Loading cached graph for %s", repo_path.name)
        graph = load(json_path)
    else:
        logger.info("Building graph for %s ...", repo_path.name)
        merged_excludes = DEFAULT_EXCLUDE_DIRS | (exclude_dirs or set())
        graph = build_graph(repo_path, exclude_dirs=merged_excludes)
        save(graph, json_path)
        logger.info("Graph built and cached at %s", json_path)

    _cache[key] = graph
    return graph


def evict(repo_path: str | Path) -> None:
    """Remove a repo's Graph from the in-process cache."""
    _cache.pop(str(Path(repo_path).resolve()), None)
