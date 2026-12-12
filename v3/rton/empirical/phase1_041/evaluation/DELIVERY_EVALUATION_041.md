# TEMPO V3 Phase 1 (R11 / 041) — Evaluation Optimization & Parity Delivery

**Exclusive Owned Subtree:** `v3/rton/empirical/phase1_041/evaluation/**`  
**Status:** `READY` (additive evaluation path + independent profiler/benchmark + 20/20 parity & cap tests passing).  
**Zero Edits Outside Scope:** Frozen RTON-toy.1.1 core, V1/V2, R07–R10 sources/tests/manifests/evidence, shared initializers, B/C paths, caches, and git state remain untouched.

---

## 1. Deliverables (`v3/rton/empirical/phase1_041/evaluation/`)

| File | Purpose |
| :--- | :--- |
| [`__init__.py`](file:///C:/Users/arpit/Desktop/fcie/v3/rton/empirical/phase1_041/evaluation/__init__.py) | Package exports for Phase 1 evaluation (`evaluate_matched`, `reconstruct_partial_results`, `normalize_for_parity`, schema constants) |
| [`optimized_041.py`](file:///C:/Users/arpit/Desktop/fcie/v3/rton/empirical/phase1_041/evaluation/optimized_041.py) | Exact matched dual-evaluator `evaluate_matched(plans, worlds, config, *, max_pair_checks=None, max_block_checks=None, checkpoint=None, emit=None)` + `reconstruct_partial_results` |
| [`profile_041.py`](file:///C:/Users/arpit/Desktop/fcie/v3/rton/empirical/phase1_041/evaluation/profile_041.py) | Standalone profiler (`cProfile`), `tracemalloc` overhead analyzer, and uninstrumented benchmark (`python -B -m v3.rton.empirical.phase1_041.evaluation.profile_041`) |
| [`test_optimized_041.py`](file:///C:/Users/arpit/Desktop/fcie/v3/rton/empirical/phase1_041/evaluation/test_optimized_041.py) | 20-test parity, boundary, cap, random seeded, checkpoint/partial-reconstruction, and isolation suite |
| [`evidence_041/profile_and_benchmark_041.json`](file:///C:/Users/arpit/Desktop/fcie/v3/rton/empirical/phase1_041/evaluation/evidence_041/profile_and_benchmark_041.json) / [`.md`](file:///C:/Users/arpit/Desktop/fcie/v3/rton/empirical/phase1_041/evaluation/evidence_041/profile_and_benchmark_041.md) | Recorded uninstrumented timings, `tracemalloc` overhead, OS working set, and frozen `cProfile` hotspots |
| [`evidence_041/pytest_optimized_041.txt`](file:///C:/Users/arpit/Desktop/fcie/v3/rton/empirical/phase1_041/evaluation/evidence_041/pytest_optimized_041.txt) | Retained pytest output log (`20 passed`) |
| [`READY_041.json`](file:///C:/Users/arpit/Desktop/fcie/v3/rton/empirical/phase1_041/evaluation/READY_041.json) | Final atomic readiness marker with SHA-256 manifest, public signatures, and test/benchmark summaries |

---

## 2. Profiling Findings on Frozen Evaluators

On bounded synthetic `synth_r10c_reachable_01` (`H=1/1`, `max_candidates=16`, 16 plans × 9 worlds = 144 pairs, 261 baseline blocks):
- **Separate `tracemalloc` overhead:** Running with `tracemalloc.start()` slowed the frozen evaluators by **`4.115x`** (`2.5372 s` uninstrumented vs `10.4413 s` with `tracemalloc`, `tracemalloc` peak `4,879,947` bytes). For `evaluate_matched`, `tracemalloc` caused a **`2.289x`** slowdown (`0.6881 s` vs `1.5752 s`, `tracemalloc` peak `5,658,769` bytes).
- **Frozen `cProfile` bottlenecks (`33,046,774` calls in `11.726 s`):**
  1. Repeated `Fraction` parsing/construction and arithmetic (`fractions.forward`, `_from_coprime_ints`, `_sub`, `__new__`, `_richcmp`, `math.gcd`) inside `primitives._position` (`157,842` calls) and `primitives._minimum`.
  2. Re-parsing `config`, `plans`, and all `22` `world['player_paths']` per pair and per block across `evaluate_network` and `compare_production`.
  3. Redundant `copy.deepcopy(plan/world/config)` and `exact_json` / `json.dumps` on every block/check.
  4. Duplicate interval geometry evaluation across `joint` and `baseline`, and across plans sharing initial holds or first-pass flights.

---

## 3. Exact Optimization & Incremental Resource Semantics (`optimized_041.py`)

`evaluate_matched` returns raw schemas matching `evaluate_network` (`"joint"`) and `compare_production` (`"baseline"`, directly compatible with `production_adapter.to_json_safe`), plus `"metrics"`:
- **Per-run only (zero global caching):** Parses/validates `config`, `plans`, and `worlds` once per call; caches `primitives.check_control` and `primitives.check_flight` results in local per-run dicts keyed by `(world_index, actor, start, end, canonical_restricted_ball_subpath)`.
- **Exact parity preserved:** Preserves `unknown-world-{i}` vs `('missing', i)` ID rules, `nonexact or corrupt world` / `incomplete or corrupt world` / `callback_exception` precedence, `mismatch_time`, closed contact `d^2 <= 1/4`, `first_action_bounds`, `endpoint_bounds`, `witness`, `counterexample`, and plan-major/world-minor caps.
- **Resource & partial bounds:** Calls `checkpoint()` before the matrix, each pair, and each block; emits `matrix_started`, `block_completed`, `pair_completed`, and (only after full completion) `matrix_completed`. `reconstruct_partial_results(...)` independently reconstructs sound partial Kleene bounds from emitted events with uncomputed pairs/blocks marked explicit `UNKNOWN`.

---

## 4. Uninstrumented Benchmark & Verification Summary

- **Uninstrumented Bounded Workload (`16` plans × `9` worlds, `H=1/1`):**
  - Frozen `evaluate_network` + `compare_production`: `1.1587 s + 1.3785 s = 2.5372 s`
  - Optimized `evaluate_matched`: **`0.6881 s`** (`3.687x` speedup, raw joint & raw baseline & normalized JSON parity `True`)
- **Uninstrumented Representative `11v11` 3-Horizon `max_candidates=64` (`reachable_11v11`, `H=2/5, 1/1, 2/1`):**
  - Total (world + translation + candidate prep + `evaluate_matched` for both methods): **`8.1873 s`** (`<= 60.0 s` ceiling: `True`)
  - Evaluation-only (`evaluate_matched`): **`4.5534 s`** (`0.0793 s` @ `2/5`, `1.3392 s` @ `1/1`, `3.1349 s` @ `2/1`)
  - OS Peak Working Set (instrumented run): `99,934,208` bytes (`~95.3 MiB` vs `2 GiB` ceiling)
- **Focused Pytest Suite (`test_optimized_041.py`):** `20 passed` (`exit 0`, zero skips).
