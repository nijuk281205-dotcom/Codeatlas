# CodeAtlas — AI-assisted source-code reverse engineering & architecture reconstruction

Mini-project (CSE, VTU). CodeAtlas parses a Python codebase, rebuilds its **call graph** and **module dependency graph**,
recovers the **probable architecture** (layers, components, violations), and explains code with an LLM that is
**grounded in the graph** — then *measures* whether that grounding reduces hallucinated structural claims.

**Core claim being tested:** graph-grounded explanations are more accurate than AI-only explanations.

## Quick start
```bash
python -m venv .venv && source .venv/bin/activate      # Windows: .venv\Scripts\activate
pip install -r requirements.txt
python run.py                                          # open http://127.0.0.1:8000
```
Click **Open the sample project**, upload `.zip`/`.py` files, paste a GitHub URL (needs `git`), or **paste Python code** straight into the text box (one file, up to 300,000 characters).

Optional LLM (without it everything works; explanations fall back to the deterministic heuristic engine):
```bash
export ANTHROPIC_API_KEY=sk-...            # Anthropic API   (model: CODEATLAS_MODEL, default claude-sonnet-5-5)
# or free & local:
ollama pull qwen2.5-coder:7b && export CODEATLAS_LLM=ollama
```

## What it does
| Feature | Where |
|---|---|
| AST parsing: functions, classes, imports, calls, complexity | `app/analyzer.py` |
| Call-graph resolution (imports, aliases, relative imports, `self.x`, inheritance, type inference from `x = Foo()` / annotations); every edge tagged `exact` / `inferred` / `heuristic` | `app/graph.py` |
| Change-impact analysis (reverse reachability + risk score), feature tracing, dead code, hotspots, import cycles | `app/graph.py` |
| Architecture recovery: layer classification, Louvain components + modularity, Martin instability, layer-violation detection, Mermaid diagram | `app/architecture.py` |
| Explanations: `heuristic` / `ai_only` / `grounded` + **verifier** that checks the model's claimed callers/callees against the graph | `app/explain.py` |
| Natural-language Q&A (graph retrieval first, LLM second) | `app/qa.py` |
| REST API + dashboard (Cytoscape.js interactive graph, Mermaid architecture view) | `app/main.py`, `app/templates`, `app/static` |
| Evaluation harness (call-graph P/R, explanation ablation, scalability) | `eval/evaluate.py` |

## Run the evaluation / tests
```bash
python eval/evaluate.py          # writes eval/RESULTS.md and eval/results.json
python -m unittest discover -s tests
```
For real numbers, run it on larger projects: `python eval/evaluate.py --entry <project_dir> <module:function>`
(dynamic ground truth via `sys.setprofile`) or `--path <dir> --truth truth.json` (hand-labelled edges).

## Honest limitations (put these in the report — lecturers respect it)
* Python only (the analyzer interface is language-pluggable; tree-sitter is the planned multi-language route).
* Static analysis misses dynamic dispatch, `getattr`, decorators that wrap calls, monkey-patching; nested functions are not attributed.
* `heuristic` edges (unique method name on an untyped receiver) can be wrong — they are drawn dashed and reported separately.
* Dynamic ground truth only contains *executed* edges, so measured precision is a lower bound. The sample project is tiny and
  was written with the tool in mind — its 1.0/1.0 is a sanity check, **not** a research result. Use real repos for the report.
* The ai_only vs grounded ablation needs an LLM; the repo ships the harness, not those numbers.
* Layer classification is name-based; unconventional naming lands in "Unclassified".

## Project layout
```
app/        analyzer, graph, architecture, explain, qa, service, main (FastAPI), templates/, static/
eval/       evaluate.py (+ RESULTS.md after running)
samples/    shop/ - small layered demo app (has dead code, constructor chains, a heuristic edge)
tests/      24 unit tests (stdlib unittest)
docs/       PROJECT_NOTES.md - objectives, research gap, evaluation plan, roadmap, viva Q&A
```
