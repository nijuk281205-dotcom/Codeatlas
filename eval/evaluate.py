"""Evaluation harness - produces the numbers for the report.

  python eval/evaluate.py                       # all three experiments on the sample project
  python eval/evaluate.py --entry samples/shop main:demo    # dynamic ground truth for another project
  python eval/evaluate.py --truth truth.json --path some/repo   # manually-labelled edges: [["a.f","b.g"], ...]

Experiment 1  call-graph accuracy  (static edges vs. edges observed at run time / hand-labelled)
Experiment 2  explanation grounding (heuristic vs AI-only vs graph-grounded: claim precision/recall)
Experiment 3  scalability           (analysis time vs. size on real packages)
"""
import argparse, importlib, json, os, sys, time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from app.analyzer import analyze_directory          # noqa: E402
from app.graph import CodeGraph                     # noqa: E402
from app import explain as ex                       # noqa: E402


def dynamic_edges(root, entry):
    """Run `module:function` under a profiler; return the set of (caller, callee) between project functions."""
    root = os.path.abspath(root)
    cg = CodeGraph(analyze_directory(root))
    index = {(os.path.join(root, f.file), f.first_lineno): q for q, f in cg.p.funcs.items()}
    seen = set()

    def prof(frame, event, arg):
        if event == "call" and frame.f_back:
            callee = index.get((frame.f_code.co_filename, frame.f_code.co_firstlineno))
            caller = index.get((frame.f_back.f_code.co_filename, frame.f_back.f_code.co_firstlineno))
            if callee and caller:
                seen.add((caller, callee))
    sys.path.insert(0, root)
    modname, func = entry.split(":")
    mod = importlib.import_module(modname)
    sys.setprofile(prof)
    try:
        getattr(mod, func)()
    finally:
        sys.setprofile(None)
        sys.path.remove(root)
    return cg, seen


def prf(static, truth):
    tp = len(static & truth)
    return {"static_edges": len(static), "truth_edges": len(truth), "true_positive": tp,
            "precision": round(tp / len(static), 3) if static else 0, "recall": round(tp / len(truth), 3) if truth else 0}


def exp_callgraph(path, entry=None, truth_file=None):
    if truth_file:
        cg = CodeGraph(analyze_directory(path)); truth = {tuple(e) for e in json.load(open(truth_file))}
    else:
        cg, truth = dynamic_edges(path, entry)
    out = {"all_edges": prf(set(cg.calls.edges()), truth)}
    for conf in ("exact", "inferred", "heuristic"):
        sub = {(u, v) for u, v, d in cg.calls.edges(data=True) if d["confidence"] == conf}
        out[conf] = prf(sub, truth)
    no_h = {(u, v) for u, v, d in cg.calls.edges(data=True) if d["confidence"] != "heuristic"}
    out["without_heuristic"] = prf(no_h, truth)
    out["missed"] = sorted(f"{u} -> {v}" for u, v in truth - set(cg.calls.edges()))
    out["extra_static_only"] = sorted(f"{u} -> {v}" for u, v in set(cg.calls.edges()) - truth)
    return out


def exp_explain(path, limit=40):
    cg = CodeGraph(analyze_directory(path))
    funcs = list(cg.p.funcs)[:limit]
    modes = ["heuristic"] + (["ai_only", "grounded"] if ex.provider() != "none" else [])
    res = {}
    for mode in modes:
        P, R, hall, claims = [], [], 0, 0
        for q in funcs:
            try:
                v = ex.explain(cg, q, mode)["verification"]
            except Exception as e:
                continue
            P.append(v["precision"]); R.append(v["recall"]); hall += len(v["unsupported"]); claims += v["claims"]
        n = max(len(P), 1)
        res[mode] = {"functions": len(P), "claims": claims, "unsupported_claims": hall,
                     "hallucination_rate": round(hall / claims, 3) if claims else 0.0,
                     "mean_precision": round(sum(P) / n, 3), "mean_recall": round(sum(R) / n, 3)}
    if len(modes) == 1:
        res["note"] = "No LLM configured: only the heuristic baseline was run. Set ANTHROPIC_API_KEY (or CODEATLAS_LLM=ollama) and re-run to fill the ai_only vs grounded ablation."
    return res


def exp_scale():
    base = os.path.dirname(os.__file__)
    rows = []
    for pkg in ["json", "unittest", "email", "asyncio", "logging", "http", "xml", "concurrent", "importlib", "multiprocessing"]:
        p = os.path.join(base, pkg)
        if not os.path.isdir(p):
            continue
        t = time.perf_counter(); cg = CodeGraph(analyze_directory(p)); dt = time.perf_counter() - t
        s = cg.stats()
        rows.append({"package": pkg, "files": s["files"], "loc": s["loc"], "functions": s["functions"],
                     "call_edges": s["call_edges"], "seconds": round(dt, 3), "loc_per_sec": int(s["loc"] / dt) if dt else 0})
    return rows


def to_markdown(r):
    L = ["# Evaluation results\n", "## 1. Call-graph accuracy (sample project, dynamic ground truth)\n",
         "| Edge set | Static edges | Truth edges | TP | Precision | Recall |", "|---|---|---|---|---|---|"]
    for k in ("all_edges", "without_heuristic", "exact", "inferred", "heuristic"):
        x = r["callgraph"][k]; L.append(f"| {k} | {x['static_edges']} | {x['truth_edges']} | {x['true_positive']} | {x['precision']} | {x['recall']} |")
    L += ["", "Note: dynamic ground truth only contains edges that were *executed*, so precision is a lower bound.", "",
          "## 2. Explanation grounding (structural claims checked against the graph)\n",
          "| Mode | Functions | Claims | Unsupported | Hallucination rate | Precision | Recall |", "|---|---|---|---|---|---|---|"]
    for m, x in r["explain"].items():
        if isinstance(x, dict):
            L.append(f"| {m} | {x['functions']} | {x['claims']} | {x['unsupported_claims']} | {x['hallucination_rate']} | {x['mean_precision']} | {x['mean_recall']} |")
    if "note" in r["explain"]:
        L.append("\n> " + r["explain"]["note"])
    L += ["", "## 3. Scalability (Python standard-library packages)\n", "| Package | Files | LOC | Functions | Call edges | Seconds | LOC/s |", "|---|---|---|---|---|---|---|"]
    for x in r["scale"]:
        L.append(f"| {x['package']} | {x['files']} | {x['loc']} | {x['functions']} | {x['call_edges']} | {x['seconds']} | {x['loc_per_sec']} |")
    return "\n".join(L) + "\n"


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--path", default=os.path.join(ROOT, "samples", "shop"))
    ap.add_argument("--entry", nargs=2, metavar=("PATH", "MODULE:FUNC"))
    ap.add_argument("--truth")
    a = ap.parse_args()
    path, entry = (a.entry[0], a.entry[1]) if a.entry else (a.path, "main:demo")
    result = {"callgraph": exp_callgraph(path, entry, a.truth), "explain": exp_explain(path), "scale": exp_scale()}
    out = os.path.join(ROOT, "eval")
    json.dump(result, open(os.path.join(out, "results.json"), "w"), indent=2)
    open(os.path.join(out, "RESULTS.md"), "w").write(to_markdown(result))
    print(to_markdown(result))
    print("missed edges:", result["callgraph"]["missed"]); print("static-only edges:", result["callgraph"]["extra_static_only"])
