"""Graph layer: resolve raw call sites into a call graph, build the module dependency graph,
and provide impact analysis, feature tracing and code-health metrics."""
from __future__ import annotations

import re
from collections import defaultdict

import networkx as nx

from .analyzer import Project

COMMON_METHODS = {"get", "set", "add", "append", "items", "keys", "values", "join", "split", "strip", "format",
                  "update", "pop", "remove", "extend", "sort", "copy", "read", "write", "close", "open", "lower",
                  "upper", "replace", "startswith", "endswith", "encode", "decode", "count", "index", "insert"}


class CodeGraph:
    def __init__(self, project: Project):
        self.p = project
        self.ns = {m: {} for m in project.modules}      # module -> alias -> target
        self.external = set()
        self.methods_by_name = defaultdict(list)
        for f in project.funcs.values():
            if f.cls:
                self.methods_by_name[f.name].append(f.qname)
        self._build_namespaces()
        self.calls = nx.DiGraph()
        self.calls.add_nodes_from(project.funcs)
        self._build_call_graph()
        self.modules = self._build_module_graph()

    # ---------- namespaces ----------
    def _has_symbol(self, q): return q in self.p.funcs or q in self.p.classes or q in self.p.modules

    def _build_namespaces(self):
        p = self.p
        for mname, m in p.modules.items():
            ns = self.ns[mname]
            for q in m.functions:
                if p.funcs[q].cls is None:
                    ns[p.funcs[q].name] = q
            for q in m.classes:
                if q.rpartition(".")[0] == mname:
                    ns[p.classes[q].name] = q
            for imp in m.imports:
                if imp.name is None:                      # import a.b [as x]
                    target = imp.module if imp.alias != imp.module.split(".")[0] or "." not in imp.module else imp.module.split(".")[0]
                    if imp.module in p.modules or target in p.modules:
                        ns[imp.alias] = imp.module if imp.module in p.modules and imp.alias != imp.module.split(".")[0] else target
                    else:
                        self.external.add(imp.alias)
                else:                                     # from a import b [as c]
                    cand = f"{imp.module}.{imp.name}" if imp.module else imp.name
                    if self._has_symbol(cand):
                        ns[imp.alias] = cand
                    elif imp.module in p.modules:         # re-exported name in a package __init__
                        ns[imp.alias] = self._reexport(imp.module, imp.name) or cand
                    else:
                        self.external.add(imp.alias)

    def _reexport(self, module, name, depth=0):
        if depth > 5:
            return None
        tgt = self.ns.get(module, {}).get(name)
        if tgt:
            return tgt
        for imp in self.p.modules[module].imports:
            if imp.alias == name and imp.name:
                cand = f"{imp.module}.{imp.name}"
                if self._has_symbol(cand):
                    return cand
                if imp.module in self.p.modules:
                    return self._reexport(imp.module, imp.name, depth + 1)
        return None

    # ---------- resolution ----------
    def _find_method(self, cls_q, name, seen=None):
        seen = seen or set()
        if cls_q in seen or cls_q not in self.p.classes:
            return None
        seen.add(cls_q)
        q = f"{cls_q}.{name}"
        if q in self.p.funcs:
            return q
        c = self.p.classes[cls_q]
        for b in c.bases:
            bq = self._resolve_name(c.module, b)
            if bq in self.p.classes:
                r = self._find_method(bq, name, seen)
                if r:
                    return r
        return None

    def _resolve_name(self, module, expr):
        """Resolve a dotted name used in `module` to a project qname (func/class/module) or None."""
        parts = expr.split(".")
        cur = self.ns.get(module, {}).get(parts[0])
        for part in parts[1:]:
            if cur is None:
                return None
            if cur in self.p.modules:
                nxt = f"{cur}.{part}"
                cur = self.ns[cur].get(part) or (nxt if self._has_symbol(nxt) else None)
            elif cur in self.p.classes:
                cur = self._find_method(cur, part)
            else:
                return None
        return cur

    def _type_of(self, func, head_chain):
        """Return class qname for a variable chain like 'x' or 'self.repo' inside func, if inferable."""
        if head_chain == "self" or head_chain == "cls":
            return func.cls
        if head_chain.startswith("self.") and func.cls:
            attr = head_chain[5:]
            c = self.p.classes.get(func.cls)
            texpr = (func.local_types.get(head_chain)) or (c.attr_types.get(attr) if c else None)
        else:
            texpr = func.local_types.get(head_chain)
        if not texpr:
            return None
        q = self._resolve_name(func.module, texpr)
        return q if q in self.p.classes else None

    def resolve_call(self, func, expr):
        """-> list[(target_qname, confidence)]  confidence in {'exact','inferred','heuristic'}"""
        parts = expr.split(".")
        mod = func.module
        # 1. plain name / imported alias / module attribute chain
        if parts[0] not in ("self", "cls") and parts[0] not in func.local_types:
            t = self._resolve_name(mod, expr)
            if t:
                return self._as_edges(t, "exact")
            if parts[0] in self.ns.get(mod, {}) or parts[0] in self.external:
                return []                                       # resolved to something outside / non-callable
        # 2. typed receiver: self.m(), self.attr.m(), var.m()
        if len(parts) >= 2:
            recv, meth = ".".join(parts[:-1]), parts[-1]
            cls = self._type_of(func, recv)
            if cls:
                m = self._find_method(cls, meth)
                if m:
                    return [(m, "inferred")]
            elif recv in func.local_types or recv.split(".")[0] in ("self", "cls"):
                pass
            # 3. nested chains through attribute types: a.b.c.m
            if len(parts) > 2:
                t = self._walk_chain(func, parts)
                if t:
                    return [(t, "inferred")]
            # 4. heuristic: unique project method with that name on an unknown receiver
            if meth not in COMMON_METHODS and parts[0] not in self.external and parts[0] not in self.ns.get(mod, {}):
                cands = self.methods_by_name.get(meth, [])
                if len(cands) == 1:
                    return [(cands[0], "heuristic")]
        return []

    def _walk_chain(self, func, parts):
        cls = self._type_of(func, parts[0]) if parts[0] != "self" else func.cls
        for part in parts[1:-1]:
            if not cls:
                return None
            c = self.p.classes.get(cls)
            texpr = c.attr_types.get(part) if c else None
            cls = self._resolve_name(c.module, texpr) if texpr else None
            if cls not in self.p.classes:
                return None
        return self._find_method(cls, parts[-1]) if cls else None

    def _as_edges(self, target, conf):
        if target in self.p.funcs:
            return [(target, conf)]
        if target in self.p.classes:                              # constructor call
            init = self._find_method(target, "__init__")
            return [(init, conf)] if init else []
        return []

    def _build_call_graph(self):
        for f in self.p.funcs.values():
            for cs in f.calls:
                for tgt, conf in self.resolve_call(f, cs.expr):
                    if self.calls.has_edge(f.qname, tgt):
                        self.calls[f.qname][tgt]["lines"].append(cs.lineno)
                    else:
                        self.calls.add_edge(f.qname, tgt, confidence=conf, lines=[cs.lineno])

    # ---------- module dependency graph ----------
    def _build_module_graph(self):
        g = nx.DiGraph()
        g.add_nodes_from(self.p.modules)
        for mname, m in self.p.modules.items():
            for imp in m.imports:
                tgt = None
                cand = f"{imp.module}.{imp.name}" if imp.name else imp.module
                if cand in self.p.modules:
                    tgt = cand
                elif imp.module in self.p.modules:
                    tgt = imp.module
                else:                                              # import a.b.c -> deepest internal prefix
                    bits = imp.module.split(".")
                    while bits and ".".join(bits) not in self.p.modules:
                        bits.pop()
                    tgt = ".".join(bits) or None
                if tgt and tgt != mname:
                    w = g[mname][tgt]["imports"] + 1 if g.has_edge(mname, tgt) else 1
                    g.add_edge(mname, tgt, imports=w, calls=0)
        for u, v, d in self.calls.edges(data=True):
            mu, mv = self.p.funcs[u].module, self.p.funcs[v].module
            if mu != mv:
                if not g.has_edge(mu, mv):
                    g.add_edge(mu, mv, imports=0, calls=0)
                g[mu][mv]["calls"] += 1
        return g

    # ---------- analyses ----------
    def callers(self, q): return sorted(self.calls.predecessors(q))
    def callees(self, q): return sorted(self.calls.successors(q))

    def impact(self, q, max_depth=None):
        """Reverse reachability: everything that (transitively) depends on q."""
        if q not in self.calls:
            return None
        dist = nx.single_source_shortest_path_length(self.calls.reverse(copy=False), q, cutoff=max_depth)
        dist.pop(q, None)
        affected = sorted(dist, key=lambda x: (dist[x], x))
        mods = sorted({self.p.funcs[a].module for a in affected} - {self.p.funcs[q].module})
        entries = [a for a in affected if self.calls.in_degree(a) == 0]
        risk = len(affected) + 0.5 * len(mods) + 0.2 * self.p.funcs[q].complexity
        return {"target": q, "affected": [{"qname": a, "depth": dist[a]} for a in affected],
                "affected_modules": mods, "entry_points": entries,
                "risk_score": round(risk, 1),
                "risk_level": "high" if risk >= 10 else "medium" if risk >= 4 else "low"}

    def trace_feature(self, keyword):
        kw = keyword.lower().strip()
        toks = [t for t in re.split(r"\W+", kw) if t]
        seeds = [q for q, f in self.p.funcs.items()
                 if all(t in (f.qname + " " + f.doc).lower() for t in toks)] if toks else []
        nodes = set(seeds)
        for s in seeds:
            nodes |= nx.descendants(self.calls, s) | nx.ancestors(self.calls, s)
        return {"keyword": keyword, "seeds": seeds, "nodes": sorted(nodes),
                "modules": sorted({self.p.funcs[n].module for n in nodes})}

    def entry_points(self):
        out = []
        for q, f in self.p.funcs.items():
            if f.name in ("main", "run", "cli", "app") or f.decorators or f.module.endswith("__main__"):
                out.append(q)
        return sorted(set(out) | {q for q in self.calls if self.calls.in_degree(q) == 0 and self.calls.out_degree(q) > 2})

    def dead_functions(self):
        keep = set(self.entry_points())
        out = []
        for q, f in self.p.funcs.items():
            if self.calls.in_degree(q) == 0 and q not in keep and not (f.name.startswith("__") or f.name.startswith("test")):
                out.append(q)
        return sorted(out)

    def cycles(self):
        return [sorted(c) for c in nx.strongly_connected_components(self.modules) if len(c) > 1]

    def hotspots(self, n=8):
        rows = []
        for q, f in self.p.funcs.items():
            rows.append({"qname": q, "complexity": f.complexity, "fan_in": self.calls.in_degree(q),
                         "fan_out": self.calls.out_degree(q), "loc": f.end_lineno - f.lineno + 1})
        rows.sort(key=lambda r: (r["complexity"] * 2 + r["fan_in"] + r["fan_out"]), reverse=True)
        return rows[:n]

    def stats(self):
        conf = defaultdict(int)
        for _, _, d in self.calls.edges(data=True):
            conf[d["confidence"]] += 1
        return {"files": len(self.p.modules), "loc": self.p.loc, "classes": len(self.p.classes),
                "functions": len(self.p.funcs), "call_edges": self.calls.number_of_edges(),
                "edge_confidence": dict(conf), "module_edges": self.modules.number_of_edges(),
                "parse_errors": self.p.errors}

    # ---------- export ----------
    def to_cytoscape(self, max_nodes=400, min_conf=None):
        nodes = list(self.calls.nodes)
        if len(nodes) > max_nodes:                                # keep most connected
            nodes = sorted(nodes, key=lambda n: self.calls.degree(n), reverse=True)[:max_nodes]
        keep = set(nodes)
        els = [{"data": {"id": n, "label": self.p.funcs[n].name, "module": self.p.funcs[n].module,
                         "complexity": self.p.funcs[n].complexity, "fan_in": self.calls.in_degree(n)}} for n in nodes]
        for u, v, d in self.calls.edges(data=True):
            if u in keep and v in keep:
                els.append({"data": {"id": f"{u}->{v}", "source": u, "target": v, "confidence": d["confidence"]}})
        return els

    def to_mermaid_calls(self, max_nodes=40):
        nodes = sorted(self.calls.nodes, key=lambda n: self.calls.degree(n), reverse=True)[:max_nodes]
        keep, ids = set(nodes), {n: f"n{i}" for i, n in enumerate(nodes)}
        lines = ["flowchart LR"] + [f'  {ids[n]}["{self.p.funcs[n].name}"]' for n in nodes]
        for u, v, d in self.calls.edges(data=True):
            if u in keep and v in keep:
                lines.append(f"  {ids[u]} {'-->' if d['confidence'] != 'heuristic' else '-.->'} {ids[v]}")
        return "\n".join(lines)
