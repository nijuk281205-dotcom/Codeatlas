"""Static analysis layer: parse Python source into symbols, imports and raw call sites.

Uses the standard-library ``ast`` module (a real parser, not regexes), so it works
with no third-party dependency. Language support is pluggable: add another module
that returns the same ``ModuleInfo`` structure (e.g. via tree-sitter).
"""
from __future__ import annotations

import ast
import os
from dataclasses import dataclass, field
from typing import Optional

SKIP_DIRS = {".git", "__pycache__", "venv", ".venv", "env", "node_modules", "build", "dist",
             ".tox", ".mypy_cache", ".pytest_cache", "site-packages", ".idea", ".vscode"}
MAX_FILE_BYTES = 1_000_000
MAX_FILES = int(os.environ.get("CODEATLAS_MAX_FILES", "4000"))


@dataclass
class CallSite:
    expr: str                 # dotted callee expression, e.g. "self.repo.save"
    lineno: int


@dataclass
class FuncInfo:
    qname: str
    name: str
    module: str
    cls: Optional[str]        # qualified class name if method
    file: str
    lineno: int               # line of `def`
    first_lineno: int         # first decorator line (matches code.co_firstlineno)
    end_lineno: int
    args: list = field(default_factory=list)
    doc: str = ""
    complexity: int = 1
    calls: list = field(default_factory=list)          # list[CallSite]
    local_types: dict = field(default_factory=dict)   # var -> type expr (from x = Foo() / annotations)
    features: dict = field(default_factory=dict)       # loops, branches, try, returns, raises
    decorators: list = field(default_factory=list)
    source: str = ""


@dataclass
class ClassInfo:
    qname: str
    name: str
    module: str
    file: str
    lineno: int
    bases: list = field(default_factory=list)
    methods: list = field(default_factory=list)
    attr_types: dict = field(default_factory=dict)     # self.x -> type expr
    doc: str = ""


@dataclass
class ImportRef:
    module: str               # target module as written (resolved for relative imports)
    name: Optional[str]       # imported symbol for "from m import name"
    alias: str
    lineno: int


@dataclass
class ModuleInfo:
    name: str
    file: str
    loc: int = 0
    doc: str = ""
    imports: list = field(default_factory=list)
    functions: list = field(default_factory=list)      # qnames (incl. methods)
    classes: list = field(default_factory=list)        # qnames
    is_package: bool = False


def module_name_for(rel_path: str) -> tuple[str, bool]:
    parts = rel_path[:-3].replace("\\", "/").split("/")
    if parts[-1] == "__init__":
        return ".".join(parts[:-1]) or "__init__", True
    return ".".join(parts), False


def dotted(node: ast.AST) -> Optional[str]:
    """Turn Name/Attribute chains into 'a.b.c'. Calls in the chain collapse to their callee."""
    parts = []
    while True:
        if isinstance(node, ast.Attribute):
            parts.append(node.attr)
            node = node.value
        elif isinstance(node, ast.Name):
            parts.append(node.id)
            break
        elif isinstance(node, ast.Call):          # a().b -> keep resolving through a()
            node = node.func
        else:
            return None
    return ".".join(reversed(parts))


def type_expr(ann: Optional[ast.AST]) -> Optional[str]:
    if ann is None:
        return None
    if isinstance(ann, ast.Constant) and isinstance(ann.value, str):
        return ann.value.strip("'\" ") or None
    if isinstance(ann, ast.Subscript):            # Optional[Foo] / list[Foo] -> Foo
        inner = ann.slice
        if isinstance(inner, ast.Tuple) and inner.elts:
            inner = inner.elts[0]
        return type_expr(inner)
    if isinstance(ann, ast.BinOp):                # Foo | None
        return type_expr(ann.left)
    return dotted(ann)


class _FuncVisitor(ast.NodeVisitor):
    """Collects calls / control-flow features of ONE function body (not nested defs)."""

    def __init__(self):
        self.calls, self.local_types = [], {}
        self.complexity = 1
        self.features = {"loops": 0, "branches": 0, "try": 0, "returns": 0, "raises": 0, "yields": 0}

    def _bump(self, key=None):
        self.complexity += 1
        if key:
            self.features[key] += 1

    def visit_If(self, n): self._bump("branches"); self.generic_visit(n)
    def visit_IfExp(self, n): self._bump(); self.generic_visit(n)
    def visit_For(self, n): self._bump("loops"); self.generic_visit(n)
    visit_AsyncFor = visit_While = visit_For
    def visit_ExceptHandler(self, n): self._bump(); self.generic_visit(n)
    def visit_comprehension(self, n): self._bump(); self.generic_visit(n)
    def visit_Assert(self, n): self._bump(); self.generic_visit(n)
    def visit_Try(self, n): self.features["try"] += 1; self.generic_visit(n)
    def visit_Return(self, n): self.features["returns"] += 1; self.generic_visit(n)
    def visit_Raise(self, n): self.features["raises"] += 1; self.generic_visit(n)
    def visit_Yield(self, n): self.features["yields"] += 1; self.generic_visit(n)
    visit_YieldFrom = visit_Yield

    def visit_BoolOp(self, n):
        self.complexity += len(n.values) - 1
        self.generic_visit(n)

    def visit_Call(self, n):
        name = dotted(n.func)
        if name:
            self.calls.append(CallSite(name, n.lineno))
        self.generic_visit(n)

    def _record(self, targets, value):
        if isinstance(value, ast.Call):
            callee = dotted(value.func)
            if callee:
                for t in targets:
                    key = dotted(t)
                    if key:
                        self.local_types[key] = callee          # x = Foo()  ->  x : Foo
        elif isinstance(value, ast.Name):                        # self.repo = repo
            for t in targets:
                key = dotted(t)
                if key:
                    self.local_types.setdefault(key, "=" + value.id)

    def visit_Assign(self, n): self._record(n.targets, n.value); self.generic_visit(n)

    def visit_AnnAssign(self, n):
        t, key = type_expr(n.annotation), dotted(n.target)
        if t and key:
            self.local_types[key] = t
        elif n.value is not None:
            self._record([n.target], n.value)
        self.generic_visit(n)

    def visit_FunctionDef(self, n): pass                         # nested defs: not attributed
    visit_AsyncFunctionDef = visit_Lambda = visit_FunctionDef


class _ModuleVisitor:
    def __init__(self, info, source, tree, funcs, classes):
        self.m, self.funcs, self.classes = info, funcs, classes
        self.lines = source.splitlines()
        self.pkg = info.name if info.is_package else info.name.rpartition(".")[0]
        self._walk_body(tree.body, None)
        self._collect_imports(tree)

    def _collect_imports(self, tree):
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for a in node.names:
                    self.m.imports.append(ImportRef(a.name, None, a.asname or a.name.split(".")[0], node.lineno))
            elif isinstance(node, ast.ImportFrom):
                base = node.module or ""
                if node.level:
                    parts = self.pkg.split(".") if self.pkg else []
                    parts = parts[: max(len(parts) - (node.level - 1), 0)]
                    base = ".".join(p for p in parts + ([node.module] if node.module else []) if p)
                for a in node.names:
                    if a.name != "*":
                        self.m.imports.append(ImportRef(base, a.name, a.asname or a.name, node.lineno))

    def _walk_body(self, body, cls):
        for node in body:
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                self._func(node, cls)
            elif isinstance(node, ast.ClassDef):
                self._class(node, cls)
            elif isinstance(node, (ast.If, ast.Try, ast.With)):      # defs inside guards
                subs = []
                for fname in ("body", "orelse", "finalbody", "handlers"):
                    for x in getattr(node, fname, []):
                        subs.extend(x.body if isinstance(x, ast.ExceptHandler) else [x])
                self._walk_body(subs, cls)

    def _class(self, node, outer):
        q = f"{outer.qname if outer else self.m.name}.{node.name}"
        ci = ClassInfo(q, node.name, self.m.name, self.m.file, node.lineno,
                       bases=[b for b in (dotted(x) for x in node.bases) if b],
                       doc=(ast.get_docstring(node) or "").strip())
        self.classes[q] = ci
        self.m.classes.append(q)
        self._walk_body(node.body, ci)

    def _func(self, node, cls):
        q = f"{cls.qname if cls else self.m.name}.{node.name}"
        fv = _FuncVisitor()
        for stmt in node.body:
            fv.visit(stmt)
        args = node.args.posonlyargs + node.args.args + node.args.kwonlyargs
        local = dict(fv.local_types)
        for a in args:
            t = type_expr(a.annotation)
            if t:
                local[a.arg] = t
        for k, v in list(local.items()):                 # self.x = param  -> type of param
            if v.startswith("="):
                resolved = local.get(v[1:])
                if resolved and not resolved.startswith("="):
                    local[k] = resolved
                else:
                    del local[k]
        decos = [d for d in (dotted(x.func if isinstance(x, ast.Call) else x) for x in node.decorator_list) if d]
        first = min([node.lineno] + [d.lineno for d in node.decorator_list])
        end = getattr(node, "end_lineno", node.lineno)
        fi = FuncInfo(q, node.name, self.m.name, cls.qname if cls else None, self.m.file, node.lineno, first, end,
                      args=[a.arg for a in args], doc=(ast.get_docstring(node) or "").strip(),
                      complexity=fv.complexity, calls=fv.calls, local_types=local, features=fv.features,
                      decorators=decos, source="\n".join(self.lines[first - 1:end]))
        self.funcs[q] = fi
        self.m.functions.append(q)
        if cls:
            cls.methods.append(q)
            for k, v in local.items():
                if k.startswith("self.") and k.count(".") == 1:
                    cls.attr_types.setdefault(k[5:], v)


@dataclass
class Project:
    root: str
    modules: dict
    funcs: dict
    classes: dict
    errors: list

    @property
    def loc(self) -> int:
        return sum(m.loc for m in self.modules.values())


def analyze_directory(root: str) -> Project:
    root = os.path.abspath(root)
    modules, funcs, classes, errors = {}, {}, {}, []
    seen_files = 0
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = sorted(d for d in dirnames if d not in SKIP_DIRS and not d.endswith(".egg-info"))
        for fn in sorted(filenames):
            if not fn.endswith(".py"):
                continue
            path = os.path.join(dirpath, fn)
            rel = os.path.relpath(path, root)
            seen_files += 1
            if seen_files > MAX_FILES:
                if seen_files == MAX_FILES + 1:
                    errors.append(f"Stopped after {MAX_FILES} Python files (size limit for this server).")
                continue
            try:
                if os.path.getsize(path) > MAX_FILE_BYTES:
                    errors.append(f"{rel}: skipped (file too large)")
                    continue
                with open(path, "r", encoding="utf-8", errors="replace") as f:
                    src = f.read()
                name, is_pkg = module_name_for(rel)
                info = ModuleInfo(name, rel, loc=sum(1 for l in src.splitlines() if l.strip()), is_package=is_pkg)
                tree = ast.parse(src, filename=rel)
                info.doc = (ast.get_docstring(tree) or "").strip()
                _ModuleVisitor(info, src, tree, funcs, classes)
                modules[name] = info
            except (SyntaxError, ValueError, RecursionError) as e:
                errors.append(f"{rel}: {type(e).__name__}: {e}")
    return Project(root, modules, funcs, classes, errors)
