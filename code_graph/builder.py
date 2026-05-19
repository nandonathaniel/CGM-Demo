"""Build a Graph from a Python repository using AST parsing.

Implements the graph construction described in the CGM paper (Section 3):
- Hierarchical edges (contains): REPO → PKG → FILE → CLASS/FUNC via AST
- Reference edges (calls, imports, extends): lightweight semantic analysis
"""

from __future__ import annotations

import ast
import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Iterable

from code_graph.models import Edge, EdgeType, Graph, Node, NodeType

PYTHON_SUFFIX = ".py"
TEXT_SUFFIXES = {".md", ".txt", ".rst", ".toml", ".yaml", ".yml", ".json", ".ini", ".cfg"}
DEFAULT_EXCLUDE_DIRS = {
    ".git", ".hg", ".svn", ".mypy_cache", ".pytest_cache", ".ruff_cache",
    ".tox", ".venv", "venv", "env", "__pycache__", "node_modules",
    "dist", "build", ".idea", ".vscode", ".code_graph_cache",
}


@dataclass
class _FileInfo:
    path: Path
    rel_path: str
    node_id: str
    text: str
    tree: ast.AST | None = None
    imports: list[ast.AST] = field(default_factory=list)
    functions_by_qualname: dict[str, str] = field(default_factory=dict)
    functions_by_name: dict[str, list[str]] = field(default_factory=dict)
    classes_by_qualname: dict[str, str] = field(default_factory=dict)
    classes_by_name: dict[str, list[str]] = field(default_factory=dict)
    import_aliases: dict[str, str] = field(default_factory=dict)
    class_defs: list[tuple[str, ast.ClassDef]] = field(default_factory=list)


@dataclass
class _ScopeInfo:
    node_id: str
    kind: str
    qualname: str
    class_qualname: str | None


class _Builder:
    def __init__(
        self,
        repo_path: Path,
        repo_name: str | None = None,
        include_text_files: bool = True,
        exclude_dirs: set[str] | None = None,
    ) -> None:
        self.repo_path = repo_path.resolve()
        self.repo_name = repo_name or self.repo_path.name
        self.include_text_files = include_text_files
        self.exclude_dirs = exclude_dirs or DEFAULT_EXCLUDE_DIRS
        self._nodes: list[dict] = []
        self._edges: list[dict] = []
        self._edge_keys: set[tuple[str, str, str]] = set()
        self._counter = 0
        self.repo_id = self._new_id("repo")
        self.package_ids: dict[str, str] = {}
        self.python_files: dict[str, _FileInfo] = {}
        self.file_by_module: dict[str, str] = {}
        self.class_by_name: dict[str, list[str]] = {}
        self.function_by_name: dict[str, list[str]] = {}
        self.class_qualname_to_node: dict[str, str] = {}
        self.function_qualname_to_node: dict[str, str] = {}

    def build(self) -> Graph:
        self._nodes.append({"nodeType": "Repo", "id": self.repo_id, "repoName": self.repo_name})
        self._walk()
        self._parse_files()
        self._build_ref_edges()
        return Graph.from_dict({"nodes": self._nodes, "edges": self._edges})

    # ── filesystem walk ──────────────────────────────────────────────────────

    def _walk(self) -> None:
        for cur_dir, dir_names, file_names in os.walk(self.repo_path):
            dir_names[:] = sorted(d for d in dir_names if d not in self.exclude_dirs)
            cur_path = Path(cur_dir)
            rel_dir = self._rel(cur_path)
            parent_id = self._parent_pkg_id(cur_path)

            if rel_dir != ".":
                pkg_id = self._get_or_create_pkg(rel_dir)
                self._add_edge("contains", parent_id, pkg_id)
                parent_id = pkg_id

            for fname in sorted(file_names):
                fpath = cur_path / fname
                rel_path = self._rel(fpath)
                suffix = fpath.suffix.lower()

                if suffix == PYTHON_SUFFIX:
                    fid = self._new_id("file")
                    text = self._read(fpath)
                    self._nodes.append({
                        "nodeType": "File", "id": fid,
                        "fileName": fname, "filePath": rel_path,
                        "text": text, "clean_text": text,
                    })
                    self._add_edge("contains", parent_id, fid)
                    info = _FileInfo(fpath, rel_path, fid, text)
                    self.python_files[rel_path] = info
                    self.file_by_module[self._module(rel_path)] = fid

                elif self.include_text_files and suffix in TEXT_SUFFIXES:
                    tid = self._new_id("textfile")
                    self._nodes.append({
                        "nodeType": "Textfile", "id": tid,
                        "name": fname, "path": rel_path,
                        "text": self._read(fpath),
                    })
                    self._add_edge("contains", parent_id, tid)

    # ── AST parsing ──────────────────────────────────────────────────────────

    def _parse_files(self) -> None:
        for info in self.python_files.values():
            try:
                info.tree = ast.parse(info.text, filename=str(info.path))
            except SyntaxError:
                info.tree = None
                continue
            self._parse_body(info, info.tree.body, info.node_id, [])
            self._collect_imports(info)

    def _parse_body(
        self,
        info: _FileInfo,
        body: Iterable[ast.stmt],
        parent_id: str,
        qual_parts: list[str],
        class_qualname: str | None = None,
    ) -> None:
        for stmt in body:
            if isinstance(stmt, ast.ClassDef):
                cid = self._new_id("class")
                qualname = ".".join([*qual_parts, stmt.name])
                text = ast.get_source_segment(info.text, stmt) or ""
                clean = self._strip_children(info.text, stmt)
                self._nodes.append({
                    "nodeType": "Class", "id": cid,
                    "className": stmt.name, "classType": "class",
                    "filePath": info.rel_path,
                    "comment": ast.get_docstring(stmt) or "",
                    "text": text, "clean_text": clean,
                    "startLoc": stmt.lineno,
                    "endLoc": getattr(stmt, "end_lineno", stmt.lineno),
                })
                self._add_edge("contains", parent_id, cid)
                info.classes_by_qualname[qualname] = cid
                info.classes_by_name.setdefault(stmt.name, []).append(cid)
                fqn = f"{self._module(info.rel_path)}.{qualname}"
                self.class_qualname_to_node[fqn] = cid
                self.class_by_name.setdefault(stmt.name, []).append(cid)
                info.class_defs.append((cid, stmt))
                self._parse_body(info, stmt.body, cid, [*qual_parts, stmt.name], qualname)

            elif isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef)):
                fid = self._new_id("func")
                qualname = ".".join([*qual_parts, stmt.name])
                text = ast.get_source_segment(info.text, stmt) or ""
                self._nodes.append({
                    "nodeType": "Function", "id": fid,
                    "name": stmt.name,
                    "filePath": info.rel_path,
                    "header": self._func_header(text),
                    "comment": ast.get_docstring(stmt) or "",
                    "text": text,
                    "startLoc": stmt.lineno,
                    "endLoc": getattr(stmt, "end_lineno", stmt.lineno),
                })
                self._add_edge("contains", parent_id, fid)
                info.functions_by_qualname[qualname] = fid
                info.functions_by_name.setdefault(stmt.name, []).append(fid)
                fqn = f"{self._module(info.rel_path)}.{qualname}"
                self.function_qualname_to_node[fqn] = fid
                self.function_by_name.setdefault(stmt.name, []).append(fid)

            elif isinstance(stmt, (ast.Assign, ast.AnnAssign)):
                for name in self._assign_names(stmt):
                    aid = self._new_id("attr")
                    self._nodes.append({
                        "nodeType": "Attribute", "id": aid,
                        "name": name,
                        "attributeType": self._ann_text(info.text, stmt),
                        "text": ast.get_source_segment(info.text, stmt) or "",
                        "startLoc": stmt.lineno,
                        "endLoc": getattr(stmt, "end_lineno", stmt.lineno),
                    })
                    self._add_edge("contains", parent_id, aid)

    def _collect_imports(self, info: _FileInfo) -> None:
        if info.tree is None:
            return
        for node in ast.walk(info.tree):
            if isinstance(node, ast.Import):
                info.imports.append(node)
                for alias in node.names:
                    local = alias.asname or alias.name.split(".")[0]
                    info.import_aliases[local] = alias.name
            elif isinstance(node, ast.ImportFrom):
                info.imports.append(node)
                module = self._resolve_from(info.rel_path, node.module or "", node.level)
                for alias in node.names:
                    if alias.name == "*":
                        continue
                    local = alias.asname or alias.name
                    info.import_aliases[local] = f"{module}.{alias.name}" if module else alias.name

    # ── reference edges ──────────────────────────────────────────────────────

    def _build_ref_edges(self) -> None:
        for info in self.python_files.values():
            if info.tree is None:
                continue
            for class_id, class_def in info.class_defs:
                self._add_extends(class_id, class_def, info)
            self._add_imports(info)
            scope: list[_ScopeInfo] = [
                _ScopeInfo(info.node_id, "file", self._module(info.rel_path), None)
            ]
            self._visit_calls(info, info.tree, scope)

    def _add_imports(self, info: _FileInfo) -> None:
        for node in info.imports:
            targets: set[str] = set()
            if isinstance(node, ast.Import):
                for alias in node.names:
                    targets |= self._resolve_dotted(alias.name)
            elif isinstance(node, ast.ImportFrom):
                module = self._resolve_from(info.rel_path, node.module or "", node.level)
                targets |= self._resolve_dotted(module)
                for alias in node.names:
                    if alias.name != "*":
                        sym = f"{module}.{alias.name}" if module else alias.name
                        targets |= self._resolve_dotted(sym)
            for t in targets:
                if t != info.node_id:
                    self._add_edge("imports", info.node_id, t)

    def _add_extends(self, class_id: str, stmt: ast.ClassDef, info: _FileInfo) -> None:
        for base in stmt.bases:
            for t in self._resolve_expr(base, info):
                if t != class_id:
                    self._add_edge("extends", class_id, t)

    def _visit_calls(self, info: _FileInfo, node: ast.AST, scope: list[_ScopeInfo]) -> None:
        for child in ast.iter_child_nodes(node):
            if isinstance(child, ast.ClassDef):
                cid = self._find_node(info.classes_by_name, child.name)
                qn = self._find_qualname(info.classes_by_qualname, cid)
                scope.append(_ScopeInfo(cid, "class", qn or child.name, qn or child.name))
                self._visit_calls(info, child, scope)
                scope.pop()
            elif isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)):
                fid = self._find_node(info.functions_by_name, child.name)
                cur_cls = next((s.class_qualname for s in reversed(scope) if s.class_qualname), None)
                qn = self._find_qualname(info.functions_by_qualname, fid)
                scope.append(_ScopeInfo(fid, "function", qn or child.name, cur_cls))
                self._visit_calls(info, child, scope)
                scope.pop()
            elif isinstance(child, ast.Call):
                caller = next((s for s in reversed(scope) if s.kind == "function"), None)
                if caller:
                    for t in self._resolve_call(child, info, caller.class_qualname):
                        if t != caller.node_id:
                            self._add_edge("calls", caller.node_id, t)
                self._visit_calls(info, child, scope)
            else:
                self._visit_calls(info, child, scope)

    # ── symbol resolution ────────────────────────────────────────────────────

    def _resolve_call(self, call: ast.Call, info: _FileInfo, cls_qn: str | None) -> set[str]:
        func = call.func
        if isinstance(func, ast.Name):
            return self._resolve_name(func.id, info, cls_qn)
        if isinstance(func, ast.Attribute):
            if isinstance(func.value, ast.Name):
                if func.value.id in {"self", "cls"} and cls_qn:
                    return self._resolve_method(info, cls_qn, func.attr)
                dotted = self._to_dotted(func)
                if dotted:
                    return self._resolve_dotted(dotted, prefer_fn=True)
                return self._resolve_name(func.attr, info, cls_qn)
            dotted = self._to_dotted(func)
            if dotted:
                return self._resolve_dotted(dotted, prefer_fn=True)
        return set()

    def _resolve_name(self, name: str, info: _FileInfo, cls_qn: str | None) -> set[str]:
        if cls_qn:
            m = self._resolve_method(info, cls_qn, name)
            if m:
                return m
        if name in info.functions_by_name:
            return set(info.functions_by_name[name])
        imp = info.import_aliases.get(name)
        if imp:
            return self._resolve_dotted(imp, prefer_fn=True)
        return set(self.function_by_name.get(name, []))

    def _resolve_method(self, info: _FileInfo, cls_qn: str, name: str) -> set[str]:
        exact = info.functions_by_qualname.get(f"{cls_qn}.{name}")
        if exact:
            return {exact}
        return {nid for qn, nid in info.functions_by_qualname.items() if qn.endswith(f".{name}")}

    def _resolve_expr(self, expr: ast.AST, info: _FileInfo) -> set[str]:
        if isinstance(expr, ast.Name):
            if expr.id in info.classes_by_name:
                return set(info.classes_by_name[expr.id])
            imp = info.import_aliases.get(expr.id)
            if imp:
                return self._resolve_dotted(imp)
            return set(self.class_by_name.get(expr.id, []))
        dotted = self._to_dotted(expr)
        if dotted:
            return self._resolve_dotted(dotted)
        return set()

    def _resolve_dotted(self, dotted: str, prefer_fn: bool = False) -> set[str]:
        if not dotted:
            return set()
        parts = dotted.split(".")
        targets: set[str] = set()
        for i in range(len(parts), 0, -1):
            module = ".".join(parts[:i])
            if module in self.file_by_module:
                targets.add(self.file_by_module[module])
                remainder = ".".join(parts[i:])
                if remainder:
                    fqn = f"{module}.{remainder}"
                    if fqn in self.class_qualname_to_node:
                        targets.add(self.class_qualname_to_node[fqn])
                    if fqn in self.function_qualname_to_node:
                        targets.add(self.function_qualname_to_node[fqn])
                break
        tail = parts[-1]
        if prefer_fn:
            targets.update(self.function_by_name.get(tail, []))
        targets.update(self.class_by_name.get(tail, []))
        if not prefer_fn:
            targets.update(self.function_by_name.get(tail, []))
        return targets

    def _resolve_from(self, rel_path: str, module: str, level: int) -> str:
        if level == 0:
            return module
        parts = self._module(rel_path).split(".")[:-1]
        base_len = max(len(parts) - level + 1, 0)
        base = parts[:base_len]
        if module:
            base.extend(module.split("."))
        return ".".join(p for p in base if p)

    # ── helpers ───────────────────────────────────────────────────────────────

    def _get_or_create_pkg(self, rel_dir: str) -> str:
        if rel_dir in self.package_ids:
            return self.package_ids[rel_dir]
        pid = self._new_id("pkg")
        self.package_ids[rel_dir] = pid
        self._nodes.append({"nodeType": "Package", "id": pid, "name": rel_dir.replace("/", ".")})
        return pid

    def _parent_pkg_id(self, path: Path) -> str:
        rel = self._rel(path)
        if rel == ".":
            return self.repo_id
        parent = Path(rel).parent.as_posix()
        if parent == ".":
            return self.repo_id
        return self._get_or_create_pkg(parent)

    def _rel(self, path: Path) -> str:
        try:
            return path.resolve().relative_to(self.repo_path).as_posix() or "."
        except ValueError:
            return path.as_posix()

    def _module(self, rel_path: str) -> str:
        parts = [p for p in Path(rel_path).with_suffix("").as_posix().split("/") if p]
        if parts and parts[-1] == "__init__":
            parts = parts[:-1]
        return ".".join(parts)

    _MAX_FILE_BYTES = 512 * 1024  # skip files larger than 512KB

    def _read(self, path: Path) -> str:
        try:
            size = path.stat().st_size
        except OSError:
            return ""
        if size > self._MAX_FILE_BYTES:
            return ""
        try:
            return path.read_text(encoding="utf-8")
        except (UnicodeDecodeError, OSError):
            try:
                return path.read_text(encoding="utf-8", errors="replace")
            except OSError:
                return ""

    def _strip_children(self, source: str, node: ast.AST) -> str:
        lines = source.splitlines(keepends=True)
        start = getattr(node, "lineno", 1)
        end = getattr(node, "end_lineno", start)
        selected = lines[start - 1: end]
        ranges = [
            (child.lineno - start, child.end_lineno - start)
            for child in ast.iter_child_nodes(node)
            if isinstance(child, (ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef))
            and hasattr(child, "lineno") and hasattr(child, "end_lineno")
        ]
        for cs, ce in sorted(ranges, reverse=True):
            del selected[cs: ce + 1]
        return "".join(selected)

    def _func_header(self, text: str) -> str:
        for line in text.splitlines():
            s = line.strip()
            if s.startswith(("def ", "async def ")):
                return s.rstrip(":")
        return text.splitlines()[0].strip() if text else ""

    def _assign_names(self, stmt: ast.Assign | ast.AnnAssign) -> list[str]:
        targets = stmt.targets if isinstance(stmt, ast.Assign) else [stmt.target]
        names: list[str] = []
        for t in targets:
            if isinstance(t, ast.Name):
                names.append(t.id)
            elif isinstance(t, ast.Attribute):
                names.append(t.attr)
            elif isinstance(t, (ast.Tuple, ast.List)):
                for elt in t.elts:
                    if isinstance(elt, ast.Name):
                        names.append(elt.id)
        return names

    def _ann_text(self, source: str, stmt: ast.Assign | ast.AnnAssign) -> str:
        if isinstance(stmt, ast.AnnAssign) and stmt.annotation is not None:
            return ast.get_source_segment(source, stmt.annotation) or ""
        return ""

    def _to_dotted(self, expr: ast.AST) -> str | None:
        if isinstance(expr, ast.Name):
            return expr.id
        if isinstance(expr, ast.Attribute):
            base = self._to_dotted(expr.value)
            return f"{base}.{expr.attr}" if base else expr.attr
        return None

    def _find_node(self, index: dict[str, list[str]], name: str) -> str:
        candidates = index.get(name, [])
        return candidates[-1] if candidates else ""

    def _find_qualname(self, index: dict[str, str], node_id: str) -> str | None:
        for qn, nid in index.items():
            if nid == node_id:
                return qn
        return None

    def _add_edge(self, edge_type: str, source: str, target: str) -> None:
        if not source or not target:
            return
        key = (edge_type, source, target)
        if key in self._edge_keys:
            return
        self._edge_keys.add(key)
        self._edges.append({"edgeType": edge_type, "source": source, "target": target})

    def _new_id(self, prefix: str) -> str:
        self._counter += 1
        return f"{prefix}_{self._counter}"


def build_graph(
    repo_path: str | Path,
    repo_name: str | None = None,
    include_text_files: bool = True,
    exclude_dirs: set[str] | None = None,
) -> Graph:
    """Build a Graph from a Python repository."""
    return _Builder(
        Path(repo_path),
        repo_name=repo_name,
        include_text_files=include_text_files,
        exclude_dirs=exclude_dirs,
    ).build()
