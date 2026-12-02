"""Project registry + ingestion (folder, zip upload, GitHub URL). No web-framework imports here."""
from __future__ import annotations

import ast
import io
import os
from collections import OrderedDict
import re
import shutil
import subprocess
import tempfile
import time
import uuid
import zipfile

from .analyzer import analyze_directory
from .architecture import reconstruct
from .graph import CodeGraph

MAX_ZIP_BYTES = 50 * 1024 * 1024
MAX_FILES = 5000
WORKDIR = os.path.join(tempfile.gettempdir(), "codeatlas_projects")
MAX_PROJECTS = int(os.environ.get("CODEATLAS_MAX_PROJECTS", "20"))
MAX_UNZIPPED = 200 * 1024 * 1024
PROJECTS: "OrderedDict[str, Analysis]" = OrderedDict()


class Analysis:
    def __init__(self, name, root, source, workdir=None):
        self.workdir = workdir                      # temp dir we own (deleted on eviction); None for the sample
        t0 = time.perf_counter()
        self.id, self.name, self.source, self.root = uuid.uuid4().hex[:10], name, source, root
        self.cg = CodeGraph(analyze_directory(root))
        self.arch = reconstruct(self.cg)
        self.seconds = round(time.perf_counter() - t0, 3)

    def summary(self):
        s = self.cg.stats()
        return {"id": self.id, "name": self.name, "source": self.source, "analysis_seconds": self.seconds, **s,
                "style": self.arch["style"], "modularity": self.arch["modularity"],
                "hotspots": self.cg.hotspots(), "dead": self.cg.dead_functions(), "entry_points": self.cg.entry_points(),
                "cycles": self.arch["cycles"], "violations": self.arch["violations"]}


def register(name, root, source, workdir=None) -> Analysis:
    try:
        a = Analysis(name, root, source, workdir)
    except Exception:
        if workdir:
            shutil.rmtree(workdir, ignore_errors=True)
        raise
    PROJECTS[a.id] = a
    while len(PROJECTS) > MAX_PROJECTS:             # evict oldest, free its files
        _, old = PROJECTS.popitem(last=False)
        if old.workdir:
            shutil.rmtree(old.workdir, ignore_errors=True)
    return a


def from_zip(filename: str, data: bytes) -> Analysis:
    if len(data) > MAX_ZIP_BYTES:
        raise ValueError("zip too large (50 MB max)")
    dest = os.path.join(WORKDIR, uuid.uuid4().hex)
    os.makedirs(dest)
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        if len(z.infolist()) > MAX_FILES:
            raise ValueError("too many files in archive")
        if sum(i.file_size for i in z.infolist()) > MAX_UNZIPPED:
            shutil.rmtree(dest, ignore_errors=True)
            raise ValueError("archive is too large once unzipped (200 MB max)")
        for info in z.infolist():
            target = os.path.realpath(os.path.join(dest, info.filename))
            if not target.startswith(os.path.realpath(dest) + os.sep) and target != os.path.realpath(dest):
                shutil.rmtree(dest, ignore_errors=True)
                raise ValueError("unsafe path in archive")      # zip-slip protection
        z.extractall(dest)
    return register(os.path.splitext(filename)[0], _single_root(dest), "zip upload", dest)


def from_files(files: list) -> Analysis:
    """files: list[(filename, bytes)] of loose .py files."""
    dest = os.path.join(WORKDIR, uuid.uuid4().hex)
    os.makedirs(dest)
    for name, data in files:
        safe = os.path.basename(name)
        if safe.endswith(".py"):
            with open(os.path.join(dest, safe), "wb") as f:
                f.write(data)
    return register("uploaded files", dest, "file upload", dest)


MAX_CODE_CHARS = 300_000


def from_code(code: str, filename: str = "") -> Analysis:
    """Analyse Python source pasted into the page. Validated first so the user gets a friendly message."""
    code = code or ""
    if not code.strip():
        raise ValueError("Paste some Python code first.")
    if len(code) > MAX_CODE_CHARS:
        raise ValueError("The pasted code is too large (300,000 characters max). Upload it as a zip file instead.")
    try:
        ast.parse(code)
    except SyntaxError as e:
        raise ValueError(f"This does not look like valid Python 3: {e.msg} on line {e.lineno}. Fix it and try again.")
    except ValueError:
        raise ValueError("The pasted text contains characters that Python source cannot hold (for example null bytes).")
    stem = re.sub(r"[^A-Za-z0-9_-]", "_", os.path.splitext(os.path.basename((filename or "").strip()))[0]).strip("_") or "snippet"
    dest = os.path.join(WORKDIR, uuid.uuid4().hex)
    os.makedirs(dest)
    with open(os.path.join(dest, stem + ".py"), "w", encoding="utf-8") as f:
        f.write(code)
    return register(f"pasted: {stem}.py", dest, "pasted code", dest)


def from_github(url: str) -> Analysis:
    m = re.fullmatch(r"https://github\.com/([\w.-]+)/([\w.-]+?)(?:\.git)?/?", url.strip())
    if not m:
        raise ValueError("only https://github.com/<owner>/<repo> URLs are supported")
    dest = os.path.join(WORKDIR, uuid.uuid4().hex)
    r = subprocess.run(["git", "clone", "--depth", "1", "--single-branch", "--no-tags", f"https://github.com/{m[1]}/{m[2]}.git", dest],
                       capture_output=True, text=True, timeout=120)
    if r.returncode:
        shutil.rmtree(dest, ignore_errors=True)
        raise ValueError("git clone failed: " + r.stderr.strip()[-200:])
    shutil.rmtree(os.path.join(dest, ".git"), ignore_errors=True)
    return register(f"{m[1]}/{m[2]}", dest, "github", dest)


def from_path(path: str, name=None) -> Analysis:
    if not os.path.isdir(path):
        raise ValueError(f"not a directory: {path}")
    return register(name or os.path.basename(os.path.abspath(path)), path, "local path")


def _single_root(dest):
    entries = [e for e in os.listdir(dest) if not e.startswith(("__MACOSX", "."))]
    if len(entries) == 1 and os.path.isdir(os.path.join(dest, entries[0])):
        return os.path.join(dest, entries[0])
    return dest


def get(pid: str) -> Analysis:
    if pid not in PROJECTS:
        raise KeyError(pid)
    return PROJECTS[pid]
