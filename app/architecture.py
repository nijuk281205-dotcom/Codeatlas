"""Architecture reconstruction: layer recovery, component clustering (Louvain), and design-quality metrics."""
from __future__ import annotations

import re

import networkx as nx

from .graph import CodeGraph

LAYERS = [  # (name, rank, keyword regex) - lower rank = closer to the user
    ("Presentation", 0, r"(^|[._])(ui|view|views|route|routes|router|api|controller|controllers|handler|handlers|cli|web|app|templates?|main|endpoints?)([._]|$)"),
    ("Business", 1, r"(^|[._])(service|services|core|logic|domain|manager|usecase|usecases|engine|workflow|pricing|billing|checkout)([._]|$)"),
    ("Data", 2, r"(^|[._])(model|models|db|database|repo|repository|repositories|dao|store|storage|entity|entities|schema|schemas|orm)([._]|$)"),
    ("Utility", 3, r"(^|[._])(util|utils|helper|helpers|common|shared|lib|config|settings|constants|logging)([._]|$)"),
]
TEST_RE = r"(^|[._])(tests?|conftest|spec)([._]|$)"


def classify(mod: str) -> str:
    low = mod.lower()
    if re.search(TEST_RE, low):
        return "Tests"
    for name, _, rx in LAYERS:
        if re.search(rx, low):
            return name
    return "Unclassified"


def reconstruct(cg: CodeGraph) -> dict:
    mg = cg.modules
    layer_of = {m: classify(m) for m in mg}
    rank = {n: r for n, r, _ in LAYERS}

    # instability I = Ce / (Ca + Ce)  (R. Martin); 0 = stable, 1 = unstable
    metrics = {}
    for m in mg:
        ce, ca = mg.out_degree(m), mg.in_degree(m)
        metrics[m] = {"layer": layer_of[m], "ca": ca, "ce": ce,
                      "instability": round(ce / (ca + ce), 2) if ca + ce else 0.0,
                      "loc": cg.p.modules[m].loc, "functions": len(cg.p.modules[m].functions)}

    # unclassified modules: infer from dependencies (sinks with no deps -> Utility/Foundation)
    for m in mg:
        if layer_of[m] == "Unclassified" and mg.out_degree(m) == 0 and mg.in_degree(m) > 0:
            layer_of[m] = metrics[m]["layer"] = "Utility"

    violations = []
    for u, v, d in mg.edges(data=True):
        lu, lv = layer_of[u], layer_of[v]
        if lu in rank and lv in rank and rank[lu] > rank[lv] and lu != "Utility":
            violations.append({"from": u, "to": v, "from_layer": lu, "to_layer": lv,
                               "reason": f"{lu} layer depends on higher {lv} layer"})

    # Louvain communities on the undirected, weighted module graph
    ug = nx.Graph()
    ug.add_nodes_from(mg)
    for u, v, d in mg.edges(data=True):
        w = d.get("imports", 0) + d.get("calls", 0) or 1
        ug.add_edge(u, v, weight=ug[u][v]["weight"] + w if ug.has_edge(u, v) else w)
    comps, modularity = [], 0.0
    if ug.number_of_edges():
        parts = nx.community.louvain_communities(ug, weight="weight", seed=42)
        modularity = round(nx.community.modularity(ug, parts, weight="weight"), 3)
        parts = sorted(parts, key=lambda s: (-len(s), sorted(s)[0]))
    else:
        parts = [{m} for m in mg]
    for i, part in enumerate(parts, 1):
        layers = [layer_of[m] for m in part]
        dominant = max(set(layers), key=layers.count)
        comps.append({"id": i, "modules": sorted(part), "dominant_layer": dominant,
                      "size": len(part), "loc": sum(metrics[m]["loc"] for m in part)})

    # cohesion / coupling across components
    comp_of = {m: c["id"] for c in comps for m in c["modules"]}
    inter = sum(1 for u, v in mg.edges() if comp_of[u] != comp_of[v])
    total = mg.number_of_edges() or 1
    return {"layers": _group(layer_of), "components": comps, "modularity": modularity,
            "metrics": metrics, "violations": violations, "cycles": cg.cycles(),
            "coupling_ratio": round(inter / total, 2), "mermaid": _mermaid(cg, layer_of, violations),
            "style": _style(layer_of, violations, cg)}


def _group(layer_of):
    out = {}
    for m, l in layer_of.items():
        out.setdefault(l, []).append(m)
    return {k: sorted(v) for k, v in out.items()}


def _style(layer_of, violations, cg):
    present = {l for l in layer_of.values() if l in ("Presentation", "Business", "Data")}
    if len(present) >= 3 and not violations:
        return "Layered (Presentation -> Business -> Data), clean dependency direction"
    if len(present) >= 3:
        return "Layered architecture with dependency-direction violations"
    if len(layer_of) <= 3:
        return "Small script-style application"
    return "Modular / flat package structure (no clear layering)"


def _mermaid(cg, layer_of, violations):
    bad = {(v["from"], v["to"]) for v in violations}
    ids = {m: f"m{i}" for i, m in enumerate(cg.modules.nodes)}
    lines = ["flowchart TB"]
    order = [n for n, _, _ in LAYERS] + ["Tests", "Unclassified"]
    for layer in order:
        mods = [m for m in cg.modules.nodes if layer_of[m] == layer]
        if mods:
            lines.append(f'  subgraph L_{layer}["{layer}"]')
            lines += [f'    {ids[m]}["{m}"]' for m in mods]
            lines.append("  end")
    for u, v in cg.modules.edges():
        lines.append(f"  {ids[u]} {'==>' if (u, v) in bad else '-->'} {ids[v]}")
    for u, v in bad:
        lines.append(f"  linkStyle default stroke:#888")
        break
    return "\n".join(lines)
