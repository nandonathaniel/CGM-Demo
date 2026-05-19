"""Pure dataclasses for the code graph — no heavy dependencies."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Any


class NodeType(str, Enum):
    REPO = "Repo"
    PACKAGE = "Package"
    FILE = "File"
    TEXTFILE = "Textfile"
    CLASS = "Class"
    ATTRIBUTE = "Attribute"
    FUNCTION = "Function"

    @classmethod
    def from_str(cls, s: str) -> "NodeType":
        for member in cls:
            if member.value.lower() == s.lower():
                return member
        return cls.FUNCTION  # fallback


class EdgeType(str, Enum):
    CONTAINS = "contains"
    IMPORTS = "imports"
    EXTENDS = "extends"
    CALLS = "calls"
    REFERENCES = "references"

    @classmethod
    def from_str(cls, s: str) -> "EdgeType":
        for member in cls:
            if member.value.lower() == s.lower():
                return member
        return cls.REFERENCES  # fallback


@dataclass
class Node:
    id: str
    type: NodeType
    name: str
    path: str = ""
    text: str = ""
    start_line: int = 0
    end_line: int = 0
    # extra: header (function signature), comment, class_type, etc.
    extra: dict[str, Any] = field(default_factory=dict)

    @property
    def display_name(self) -> str:
        """Best human-readable name for this node."""
        if self.type == NodeType.FUNCTION:
            return self.extra.get("header") or self.name
        if self.path:
            return self.path
        return self.name

    @classmethod
    def from_dict(cls, d: dict) -> "Node":
        node_type = NodeType.from_str(d.get("nodeType", "Function"))
        name = (
            d.get("name")
            or d.get("fileName")
            or d.get("className")
            or d.get("repoName")
            or d.get("id", "")
        )
        path = d.get("filePath") or d.get("path") or ""
        extra = {
            k: v for k, v in d.items()
            if k not in {"nodeType", "id", "name", "fileName", "className",
                         "repoName", "filePath", "path", "text", "clean_text",
                         "startLoc", "endLoc"}
        }
        return cls(
            id=d["id"],
            type=node_type,
            name=name,
            path=path,
            text=d.get("clean_text") or d.get("text") or "",
            start_line=d.get("startLoc") or 0,
            end_line=d.get("endLoc") or 0,
            extra=extra,
        )


@dataclass
class Edge:
    type: EdgeType
    source: str
    target: str

    @classmethod
    def from_dict(cls, d: dict) -> "Edge":
        return cls(
            type=EdgeType.from_str(d.get("edgeType", "references")),
            source=d["source"],
            target=d["target"],
        )


@dataclass
class Graph:
    repo_name: str
    nodes: dict[str, Node] = field(default_factory=dict)  # id → Node
    edges: list[Edge] = field(default_factory=list)

    def get(self, node_id: str) -> Node | None:
        return self.nodes.get(node_id)

    @property
    def stats(self) -> dict[str, int]:
        from collections import Counter
        node_counts = Counter(n.type.value for n in self.nodes.values())
        edge_counts = Counter(e.type.value for e in self.edges)
        return {**{f"nodes.{k}": v for k, v in node_counts.items()},
                **{f"edges.{k}": v for k, v in edge_counts.items()},
                "nodes.total": len(self.nodes),
                "edges.total": len(self.edges)}

    @classmethod
    def from_dict(cls, data: dict) -> "Graph":
        nodes_raw = data.get("nodes", [])
        repo_name = next(
            (n.get("repoName") or n.get("name", "repo")
             for n in nodes_raw if n.get("nodeType", "").lower() == "repo"),
            "repo",
        )
        graph = cls(repo_name=repo_name)
        for n in nodes_raw:
            node = Node.from_dict(n)
            graph.nodes[node.id] = node
        for e in data.get("edges", []):
            if e.get("source") in graph.nodes and e.get("target") in graph.nodes:
                graph.edges.append(Edge.from_dict(e))
        return graph
