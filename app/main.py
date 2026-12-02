"""FastAPI application: REST API + Jinja2 dashboard.  Run:  uvicorn app.main:app --reload"""
from __future__ import annotations

import os
import time
from collections import defaultdict, deque

from fastapi import FastAPI, File, HTTPException, Request, UploadFile
from fastapi.responses import HTMLResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from pydantic import BaseModel

from . import __version__, explain as ex, qa, service

HERE = os.path.dirname(__file__)
SAMPLE = os.path.join(os.path.dirname(HERE), "samples", "shop")

app = FastAPI(title="CodeAtlas", version=__version__)
app.mount("/static", StaticFiles(directory=os.path.join(HERE, "static")), name="static")
templates = Jinja2Templates(directory=os.path.join(HERE, "templates"))


_HITS: dict = defaultdict(deque)
LIMITS = {"analyze": (int(os.environ.get("CODEATLAS_RATE_ANALYZE", "10")), 60),
          "ai": (int(os.environ.get("CODEATLAS_RATE_AI", "30")), 60)}


def _limit(request: Request, bucket: str):
    """Tiny in-memory per-IP rate limiter (protects a public server and your API key)."""
    n, window = LIMITS[bucket]
    fwd = request.headers.get("x-forwarded-for", "")
    ip = fwd.split(",")[0].strip() or (request.client.host if request.client else "?")
    q, now = _HITS[(bucket, ip)], time.time()
    while q and now - q[0] > window:
        q.popleft()
    if len(q) >= n:
        raise HTTPException(429, f"Too many requests. Please wait a minute and try again ({n} per minute).")
    q.append(now)


class GithubReq(BaseModel):
    url: str


class CodeReq(BaseModel):
    code: str
    filename: str = ""


class AskReq(BaseModel):
    question: str


def _get(pid):
    try:
        return service.get(pid)
    except KeyError:
        raise HTTPException(404, "unknown project id - analyse a project first")


def _fn(a, q):
    if q not in a.cg.p.funcs:
        raise HTTPException(404, f"unknown function '{q}'")
    return q


@app.get("/", response_class=HTMLResponse)
def index(request: Request):
    return templates.TemplateResponse(request, "index.html", {"version": __version__, "llm": ex.provider()})


@app.get("/api/health")
def health():
    return {"status": "ok", "version": __version__, "llm_provider": ex.provider()}


def _run(fn, *a):
    try:
        return fn(*a).summary()
    except (ValueError, OSError) as e:
        raise HTTPException(400, str(e))
    except Exception as e:                       # bad zip etc.
        raise HTTPException(400, f"{type(e).__name__}: {e}")


@app.post("/api/analyze/sample")
def analyze_sample(request: Request):
    _limit(request, "analyze")
    return _run(service.from_path, SAMPLE, "sample: shop")


@app.post("/api/analyze/upload")
async def analyze_upload(request: Request, files: list[UploadFile] = File(...)):
    _limit(request, "analyze")
    blobs = [(f.filename or "file", await f.read()) for f in files]
    if len(blobs) == 1 and blobs[0][0].lower().endswith(".zip"):
        return _run(service.from_zip, blobs[0][0], blobs[0][1])
    return _run(service.from_files, blobs)


@app.post("/api/analyze/code")
def analyze_code(req: CodeReq, request: Request):
    _limit(request, "analyze")
    return _run(service.from_code, req.code, req.filename)


@app.post("/api/analyze/github")
def analyze_github(req: GithubReq, request: Request):
    _limit(request, "analyze")
    return _run(service.from_github, req.url)


@app.get("/api/projects/{pid}/summary")
def summary(pid: str):
    return _get(pid).summary()


@app.get("/api/projects/{pid}/graph")
def graph(pid: str, max_nodes: int = 400):
    a = _get(pid)
    return {"elements": a.cg.to_cytoscape(max_nodes), "mermaid": a.cg.to_mermaid_calls()}


@app.get("/api/projects/{pid}/functions")
def functions(pid: str):
    a = _get(pid)
    return [{"qname": q, "module": f.module, "cls": f.cls, "lineno": f.lineno, "complexity": f.complexity,
             "fan_in": a.cg.calls.in_degree(q), "fan_out": a.cg.calls.out_degree(q)} for q, f in a.cg.p.funcs.items()]


@app.get("/api/projects/{pid}/architecture")
def architecture(pid: str):
    return _get(pid).arch


@app.get("/api/projects/{pid}/function")
def function(pid: str, q: str):
    a = _get(pid)
    f = a.cg.p.funcs[_fn(a, q)]
    return {"qname": q, "file": f.file, "lineno": f.lineno, "end_lineno": f.end_lineno, "source": f.source,
            "doc": f.doc, "callers": a.cg.callers(q), "callees": a.cg.callees(q), "complexity": f.complexity}


@app.get("/api/projects/{pid}/explain")
def explain(request: Request, pid: str, q: str, mode: str = "grounded"):
    a = _get(pid)
    if mode != "heuristic":
        _limit(request, "ai")
    if mode not in ("heuristic", "ai_only", "grounded"):
        raise HTTPException(400, "mode must be heuristic | ai_only | grounded")
    return ex.explain(a.cg, _fn(a, q), mode)


@app.get("/api/projects/{pid}/impact")
def impact(pid: str, q: str):
    a = _get(pid)
    return a.cg.impact(_fn(a, q))


@app.get("/api/projects/{pid}/trace")
def trace(pid: str, feature: str):
    return _get(pid).cg.trace_feature(feature)


@app.post("/api/projects/{pid}/ask")
def ask(pid: str, req: AskReq, request: Request):
    _limit(request, "ai")
    if len(req.question) > 500:
        raise HTTPException(400, "Question is too long (500 characters max).")
    return qa.ask(_get(pid).cg, req.question)
