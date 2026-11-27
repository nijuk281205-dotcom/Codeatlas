"""Natural-language Q&A over the repository. Graph retrieval first, LLM (if configured) second."""
from __future__ import annotations

import re

from . import explain as ex
from .architecture import reconstruct
from .graph import CodeGraph

STOP = set("the a an of to in is are what which who does do how where why for and or this that it me about my "
           "show tell explain function functions method code file module".split())


def _stem(t): return re.sub(r"(ing|ed|es|s)$", "", t) if len(t) > 4 else t


def _tokens(s): return [_stem(t) for t in re.split(r"[^a-z0-9]+", re.sub(r"([a-z])([A-Z])", r"\1 \2", s).lower()) if t and t not in STOP]


def find_function(cg: CodeGraph, text: str):
    """Best-effort lookup: exact qname/name mentioned in text, else token-overlap score."""
    for q in cg.p.funcs:
        if q in text:
            return q
    names = {}
    for q, f in cg.p.funcs.items():
        names.setdefault(f.name, []).append(q)
    for w in re.findall(r"[A-Za-z_][\w.]*", text):
        last = w.split(".")[-1]
        if last in names and len(names[last]) == 1 and last not in ("main", "run"):
            return names[last][0]
        if w in names and len(names[w]) == 1:
            return names[w][0]
    return None


def search(cg: CodeGraph, question: str, k=5):
    toks = set(_tokens(question))
    scored = []
    for q, f in cg.p.funcs.items():
        hay = set(_tokens(q)) | set(_tokens(f.doc)) | set(_tokens(cg.p.modules[f.module].doc))
        s = len(toks & hay) + 0.5 * len(toks & set(_tokens(f.name)))
        if s:
            scored.append((s, q))
    return [q for _, q in sorted(scored, reverse=True)[:k]]


def ask(cg: CodeGraph, question: str) -> dict:
    ql = question.lower()
    target = find_function(cg, question)
    fmt = lambda xs: ", ".join(xs) if xs else "none"

    if re.search(r"who calls|what calls|callers? of|used by|where is .* used", ql) and target:
        return _a(f"`{target}` is called by: {fmt(cg.callers(target))}.", [target] + cg.callers(target), "graph")
    if re.search(r"what does .* call|callees|calls what|depends on", ql) and target:
        return _a(f"`{target}` calls: {fmt(cg.callees(target))}.", [target] + cg.callees(target), "graph")
    if re.search(r"impact|affect|break|change|modify|risk", ql) and target:
        r = cg.impact(target)
        return _a(f"Changing `{target}` can affect {len(r['affected'])} function(s) in {len(r['affected_modules'])} other module(s) "
                  f"(risk: {r['risk_level']}): {fmt([a['qname'] for a in r['affected']])}.",
                  [target] + [a["qname"] for a in r["affected"]], "graph")
    if re.search(r"dead|unused|never called", ql):
        d = cg.dead_functions()
        return _a(f"Functions with no callers: {fmt(d)}.", d, "graph")
    if re.search(r"entry|start|begin|main", ql) and not target:
        e = cg.entry_points()
        return _a(f"Likely entry points: {fmt(e)}.", e, "graph")
    if re.search(r"complex|hotspot|refactor|risky", ql):
        h = cg.hotspots(5)
        return _a("Most complex / most connected functions: " + "; ".join(f"{r['qname']} (cc={r['complexity']}, in={r['fan_in']}, out={r['fan_out']})" for r in h) + ".",
                  [r["qname"] for r in h], "graph")
    if re.search(r"architect|layer|structure|design|cycle|coupl", ql):
        a = reconstruct(cg)
        txt = f"Recovered style: {a['style']}. Layers: " + "; ".join(f"{k}: {', '.join(v)}" for k, v in a["layers"].items()) + "."
        if a["violations"]:
            txt += " Violations: " + "; ".join(f"{v['from']}→{v['to']}" for v in a["violations"]) + "."
        if a["cycles"]:
            txt += f" Import cycles: {a['cycles']}."
        return _a(txt, [], "graph")
    if target and re.search(r"explain|what|how|why|purpose|does", ql):
        e = ex.explain(cg, target, "grounded")
        return _a(f"**{target}** — {e['summary']}", [target] + cg.callers(target) + cg.callees(target), e["mode"], e.get("note"))

    hits = search(cg, question)
    if not hits:
        return _a("I could not find anything in the codebase matching that question. Try naming a function, e.g. 'explain checkout'.", [], "none")
    if ex.provider() != "none":
        ctx = "\n\n".join(f"### {q}\ncallers: {cg.callers(q)}\ncallees: {cg.callees(q)}\n{cg.p.funcs[q].source}" for q in hits[:4])
        try:
            ans = ex.call_llm(f"Answer the question using ONLY this verified code context. Cite qualified function names.\n\n{ctx}\n\nQuestion: {question}")
            return _a(ans.strip(), hits, "llm-graph-rag")
        except Exception as e:
            pass
    lines = [f"`{q}` — {ex.heuristic_explain(cg, q)['summary'].split('. ')[0]}." for q in hits]
    return _a("Most relevant functions:\n" + "\n".join("- " + l for l in lines), hits, "retrieval")


def _a(answer, refs, source, note=None):
    return {"answer": answer, "references": list(dict.fromkeys(refs)), "source": source, "note": note}
