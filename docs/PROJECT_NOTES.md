# Project notes for reviews and viva

## Title and naming
**CodeAtlas: Graph-Grounded AI for Source-Code Reverse Engineering and Architecture Reconstruction.**
Say "source-level reverse engineering" explicitly — plain "reverse engineering" is usually read as binary RE.

## Objectives
1. Recover function/class/import structure from a Python repository using AST parsing.
2. Build call and module-dependency graphs, each edge labelled with a resolution confidence.
3. Reconstruct probable architecture: layers, components, violations, coupling.
4. Generate explanations with an LLM that receives graph context, and verify its structural claims against the graph.
5. Support change-impact analysis, feature tracing and natural-language Q&A.
6. Evaluate accuracy, hallucination reduction and scalability on real projects.

## Research gap (use this slide in Review-2)
Reverse-engineering/architecture-recovery tools give structure but not readable explanations; LLM code-summarisation gives
explanations but works on isolated snippets and can misstate how code is connected. Few student-oriented tools combine the two
**and measure** the accuracy of the explanation's structural claims. CodeAtlas does.

## Extra references to add (verify details before citing)
* Salis et al., *PyCG: Practical Call Graph Generation in Python*, ICSE 2021 (call-graph ground truth/benchmark).
* Blondel et al., *Fast unfolding of communities in large networks*, 2008 (Louvain).
* R. C. Martin, *OO Design Quality Metrics* (instability / abstractness), 1994.
* Zhang et al., *RepoCoder*, EMNLP 2023 (repository-level retrieval for code).
* Edge et al., *From Local to Global: A Graph RAG Approach*, Microsoft Research 2024.
* Ji et al., *Survey of Hallucination in Natural Language Generation*, ACM Computing Surveys 2023.
Compare against: Sourcegraph, Understand (SciTools), Doxygen/pyan, CodeQL, Copilot Chat, DeepWiki.

## Evaluation plan (this is what earns marks)
| Experiment | Method | Metric |
|---|---|---|
| Call-graph accuracy | 3-5 open-source repos (e.g. Flask, Requests, Click). Dynamic truth by running their tests under `sys.setprofile`, plus PyCG output | precision / recall per edge tier |
| Explanation ablation | 50-100 sampled functions; `ai_only` vs `grounded` | claim precision, hallucination rate (automatic verifier) + 1-5 rubric from 5-10 classmates |
| Architecture | Repos with known layering (docs/diagrams) | agreement of recovered layers/components with reference |
| Scalability | Time vs LOC | seconds, LOC/s (already in `eval/`) |

## Suggested work split (4 members)
Parser+graph engine · backend/API+ingestion · frontend/visualisation · AI layer+evaluation. Everyone owns one measurable result.

## Roadmap from here
Wk1-2 run harness on 3 real repos, fix resolution misses · Wk3-4 LLM ablation numbers · Wk5 tree-sitter for JS/Java ·
Wk6 UI polish, screenshots · Wk7 report + demo video. Commit often from every member (git history is evidence).

## Likely viva questions
* *Why not just ask ChatGPT?* — it sees snippets; we supply verified structure and check its claims. Show the ablation table.
* *How do you resolve `self.repo.save()`?* — attribute types from annotations/constructors, MRO lookup; see `_walk_chain`.
* *What can't it do?* — dynamic dispatch, reflection, non-Python code (see README limitations).
* *How do you know the graph is right?* — dynamic traces and hand-labelled edges; edges carry confidence tiers.
* *What is Louvain / instability?* — modularity-maximising community detection; I = Ce/(Ca+Ce).
