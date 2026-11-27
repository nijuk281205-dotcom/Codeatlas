# Evaluation results

## 1. Call-graph accuracy (sample project, dynamic ground truth)

| Edge set | Static edges | Truth edges | TP | Precision | Recall |
|---|---|---|---|---|---|
| all_edges | 19 | 19 | 19 | 1.0 | 1.0 |
| without_heuristic | 18 | 19 | 18 | 1.0 | 0.947 |
| exact | 12 | 19 | 12 | 1.0 | 0.632 |
| inferred | 6 | 19 | 6 | 1.0 | 0.316 |
| heuristic | 1 | 19 | 1 | 1.0 | 0.053 |

Note: dynamic ground truth only contains edges that were *executed*, so precision is a lower bound.

## 2. Explanation grounding (structural claims checked against the graph)

| Mode | Functions | Claims | Unsupported | Hallucination rate | Precision | Recall |
|---|---|---|---|---|---|---|
| heuristic | 19 | 38 | 0 | 0.0 | 1.0 | 1.0 |

> No LLM configured: only the heuristic baseline was run. Set ANTHROPIC_API_KEY (or CODEATLAS_LLM=ollama) and re-run to fill the ai_only vs grounded ablation.

## 3. Scalability (Python standard-library packages)

| Package | Files | LOC | Functions | Call edges | Seconds | LOC/s |
|---|---|---|---|---|---|---|
| json | 5 | 1143 | 23 | 13 | 0.017 | 67034 |
| unittest | 13 | 5644 | 407 | 407 | 0.122 | 46410 |
| email | 29 | 8752 | 528 | 500 | 0.145 | 60288 |
| asyncio | 33 | 11791 | 967 | 981 | 0.274 | 43079 |
| logging | 3 | 4421 | 258 | 249 | 0.102 | 43405 |
| http | 5 | 4930 | 244 | 290 | 0.122 | 40249 |
| xml | 22 | 7168 | 711 | 438 | 0.157 | 45686 |
| concurrent | 5 | 1526 | 96 | 81 | 0.024 | 64386 |
| importlib | 24 | 5259 | 441 | 274 | 0.082 | 64075 |
| multiprocessing | 23 | 7348 | 628 | 585 | 0.138 | 53087 |
