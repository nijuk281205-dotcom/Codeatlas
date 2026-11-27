"""Explanation layer.

Three modes (this is the ablation studied in eval/):
  heuristic - deterministic, template-based, built from the static-analysis facts (no LLM, no hallucination)
  ai_only   - LLM sees ONLY the function's source code
  grounded  - LLM sees source + callers + callees + module context from the graph (GraphRAG-style)
LLM backends: Anthropic API (ANTHROPIC_API_KEY) or a local Ollama server (free). Without either,
`explain()` falls back to the heuristic mode and says so.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import urllib.request

from .graph import CodeGraph

_CACHE: dict = {}


def provider() -> str:
    forced = os.environ.get("CODEATLAS_LLM", "").lower()
    if forced in ("none", "off"):
        return "none"
    if forced == "ollama":
        return "ollama"
    if os.environ.get("ANTHROPIC_API_KEY"):
        return "anthropic"
    return forced or "none"


def split_words(name: str) -> list:
    name = name.strip("_")
    return [w.lower() for w in re.sub(r"([a-z0-9])([A-Z])", r"\1 \2", name.replace("_", " ")).split()]


def build_context(cg: CodeGraph, q: str) -> dict:
    f = cg.p.funcs[q]
    sig = lambda x: f"{x} ({', '.join(cg.p.funcs[x].args)})"
    return {"qname": q, "signature": f"{f.name}({', '.join(f.args)})", "file": f.file, "lines": [f.lineno, f.end_lineno],
            "class": f.cls, "docstring": f.doc, "code": f.source,
            "callers": [sig(c) for c in cg.callers(q)], "callees": [sig(c) for c in cg.callees(q)],
            "module_doc": cg.p.modules[f.module].doc, "complexity": f.complexity, "features": f.features}


def heuristic_explain(cg: CodeGraph, q: str) -> dict:
    f, ctx = cg.p.funcs[q], build_context(cg, q)
    words = split_words(f.name)
    if f.name == "__init__":
        what = f"Constructor of {f.cls.split('.')[-1]}: initialises its state"
    elif f.doc:
        what = f.doc.split("\n\n")[0].replace("\n", " ").rstrip(".")
    elif words:
        verb, rest = words[0], " ".join(words[1:])
        what = f"Appears to {verb} {rest}".strip()
    else:
        what = "Helper function"
    parts = [what + "."]
    ft = f.features
    traits = [n for n, c in (("loops over data", ft["loops"]), ("branches on conditions", ft["branches"]),
                             ("handles exceptions", ft["try"]), ("raises errors", ft["raises"])) if c]
    if traits:
        parts.append("It " + ", ".join(traits) + ".")
    short = lambda lst: ", ".join(x.split(" (")[0] for x in lst)
    if ctx["callees"]:
        parts.append(f"It delegates to: {short(ctx['callees'])}.")
    if ctx["callers"]:
        parts.append(f"It is used by: {short(ctx['callers'])}.")
    else:
        parts.append("No caller found in the project (entry point, callback, or unused code).")
    parts.append(f"Cyclomatic complexity {f.complexity}" + (" (consider refactoring)." if f.complexity >= 10 else "."))
    return {"mode": "heuristic", "summary": " ".join(parts),
            "calls": [c.split(" (")[0] for c in ctx["callees"]], "called_by": [c.split(" (")[0] for c in ctx["callers"]]}


PROMPT_COMMON = ('Respond ONLY with JSON: {"summary": "<2-4 sentence explanation for a student>", '
                 '"calls": ["<qualified names of project functions this function calls>"], '
                 '"called_by": ["<qualified names of project functions that call it, or [] if unknown>"]}. '
                 'Never invent function names. If something is not visible, leave the list empty.')


def build_prompt(ctx: dict, mode: str) -> str:
    if mode == "ai_only":
        return (f"Explain this Python function.\n\n```python\n{ctx['code']}\n```\n\n{PROMPT_COMMON}")
    return (f"You are explaining code using verified static-analysis facts. Facts are authoritative.\n"
            f"Function: {ctx['qname']}  ({ctx['file']}:{ctx['lines'][0]}-{ctx['lines'][1]})\n"
            f"Module doc: {ctx['module_doc'] or 'n/a'}\n"
            f"Verified callees: {ctx['callees'] or 'none'}\nVerified callers: {ctx['callers'] or 'none'}\n\n"
            f"```python\n{ctx['code']}\n```\n\n{PROMPT_COMMON}\n"
            f"Only list calls/callers that appear in the verified facts. Cite them by qualified name.")


def _http_json(url, payload, headers, timeout=60):
    req = urllib.request.Request(url, json.dumps(payload).encode(), headers, method="POST")
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read())


def call_llm(prompt: str) -> str:
    prov = provider()
    if prov == "anthropic":
        r = _http_json("https://api.anthropic.com/v1/messages",
                       {"model": os.environ.get("CODEATLAS_MODEL", "claude-sonnet-5-5"), "max_tokens": 700,
                        "messages": [{"role": "user", "content": prompt}]},
                       {"x-api-key": os.environ["ANTHROPIC_API_KEY"], "anthropic-version": "2023-06-01",
                        "content-type": "application/json"})
        return "".join(b.get("text", "") for b in r["content"])
    if prov == "ollama":
        r = _http_json(os.environ.get("OLLAMA_URL", "http://localhost:11434") + "/api/generate",
                       {"model": os.environ.get("CODEATLAS_MODEL", "qwen2.5-coder:7b"), "prompt": prompt, "stream": False},
                       {"content-type": "application/json"}, timeout=180)
        return r.get("response", "")
    raise RuntimeError("no LLM configured")


def parse_json(text: str) -> dict:
    m = re.search(r"\{.*\}", text, re.S)
    try:
        d = json.loads(m.group(0)) if m else {}
    except json.JSONDecodeError:
        d = {}
    return {"summary": str(d.get("summary") or text.strip()[:600]),
            "calls": [str(x) for x in d.get("calls", []) if x] if isinstance(d.get("calls"), list) else [],
            "called_by": [str(x) for x in d.get("called_by", []) if x] if isinstance(d.get("called_by"), list) else []}


def verify(cg: CodeGraph, q: str, result: dict) -> dict:
    """Check the model's structural claims against the static graph (hallucination detector)."""
    norm = lambda n: n.split(" (")[0].strip()
    truth_calls, truth_by = set(cg.callees(q)), set(cg.callers(q))
    short = lambda s: {x.rsplit(".", 1)[-1] for x in s}
    def ok(claim, truth):
        c = norm(claim)
        return c in truth or c in short(truth) or any(t.endswith("." + c) for t in truth)
    cc, cb = result.get("calls", []), result.get("called_by", [])
    bad = [c for c in cc if not ok(c, truth_calls)] + [c for c in cb if not ok(c, truth_by)]
    claims = len(cc) + len(cb)
    found = sum(1 for t in truth_calls if any(norm(c) == t or t.endswith("." + norm(c)) for c in cc)) + \
            sum(1 for t in truth_by if any(norm(c) == t or t.endswith("." + norm(c)) for c in cb))
    total_truth = len(truth_calls) + len(truth_by)
    return {"claims": claims, "unsupported": bad,
            "precision": round(1 - len(bad) / claims, 3) if claims else 1.0,
            "recall": round(found / total_truth, 3) if total_truth else 1.0}


def explain(cg: CodeGraph, q: str, mode: str = "grounded") -> dict:
    if q not in cg.p.funcs:
        raise KeyError(q)
    if mode == "heuristic" or provider() == "none":
        res = heuristic_explain(cg, q)
        if mode != "heuristic":
            res["note"] = "No LLM configured (set ANTHROPIC_API_KEY or CODEATLAS_LLM=ollama); showing heuristic explanation."
    else:
        ctx = build_context(cg, q)
        key = hashlib.sha1(f"{mode}|{provider()}|{ctx['code']}|{ctx['callers']}|{ctx['callees']}".encode()).hexdigest()
        if key not in _CACHE:
            try:
                _CACHE[key] = {"mode": mode, **parse_json(call_llm(build_prompt(ctx, mode)))}
            except Exception as e:                                   # network/model failure -> graceful fallback
                res = heuristic_explain(cg, q)
                res["note"] = f"LLM call failed ({type(e).__name__}); showing heuristic explanation."
                return {**res, "verification": verify(cg, q, res), "context": build_context(cg, q)}
        res = dict(_CACHE[key])
    return {**res, "verification": verify(cg, q, res), "context": build_context(cg, q)}
