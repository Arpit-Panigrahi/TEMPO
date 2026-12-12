# Phase 1 R11/041 Candidate Enumeration Delivery (`v3/rton/empirical/phase1_041/candidates/`)

**Scope & Status:** Exclusive additive optimization under `v3/rton/empirical/phase1_041/candidates/**` ONLY.  
**Zero edits** to `v3/rton/empirical/scenarios/candidates_040.py`, `test_candidates_040.py`, frozen `RTON-toy.1.1` core, V1/V2, or R07-R10 files.  
**Real-Data Status:** Unconditionally blocked (`BLOCKED_EVALUATION`); synthetic-only fixtures used throughout.

---

## 1. Deliverables

| File | Purpose |
| :--- | :--- |
| [`__init__.py`](file:///C:/Users/arpit/Desktop/fcie/v3/rton/empirical/phase1_041/candidates/__init__.py) | Package exports for Phase 1 `candidates` optimization |
| [`optimized_041.py`](file:///C:/Users/arpit/Desktop/fcie/v3/rton/empirical/phase1_041/candidates/optimized_041.py) | Exact parity optimized `build_candidates(..., checkpoint=None)`, `build_candidates_with_metrics(...)`, and `build_incomplete_candidate_bundle(...)` |
| [`test_optimized_041.py`](file:///C:/Users/arpit/Desktop/fcie/v3/rton/empirical/phase1_041/candidates/test_optimized_041.py) | Focused pytest suite (38 tests) verifying bytewise canonical parity, `exclusion_sink`, checkpoints/incomplete aborts, fail-closed rejections, and additive metrics |
| [`benchmark_candidates_041.py`](file:///C:/Users/arpit/Desktop/fcie/v3/rton/empirical/phase1_041/candidates/benchmark_candidates_041.py) | Reproducible before/after uninstrumented timing, isolated subprocess OS working set / `tracemalloc` overhead, and `cProfile` profiler |
| [`benchmark_report_041.json`](file:///C:/Users/arpit/Desktop/fcie/v3/rton/empirical/phase1_041/candidates/evidence_041/benchmark_report_041.json) / [`.md`](file:///C:/Users/arpit/Desktop/fcie/v3/rton/empirical/phase1_041/candidates/evidence_041/benchmark_report_041.md) | Recorded benchmark & profile report |
| [`pytest_041.txt`](file:///C:/Users/arpit/Desktop/fcie/v3/rton/empirical/phase1_041/candidates/evidence_041/pytest_041.txt) / [`.exit`](file:///C:/Users/arpit/Desktop/fcie/v3/rton/empirical/phase1_041/candidates/evidence_041/pytest_041.exit) | Full pytest log (`38 passed in 34.34s`, exit `0`) |
| `READY_041.json` | Atomic completion marker with file SHA-256 map, public signatures, and test summary |

---

## 2. Exact-Parity Optimizations (`optimized_041.py`)

1. **Exact Integer Cross-Multiplication:** `_eval_flight_exact_fast` evaluates zero-displacement, `15 m/s` generator speed, `12 m/s` relative capture speed, and collinear segment velocity using exact integer cross-multiplications, constructing `Fraction` objects and formatted witnesses only when a flight fails and only once per unique flight.
2. **Bounded Per-Actor Precompute & Lazy Pass-1 Caching:** Precomputes exact grid positions, formatted strings, and JSON knot strings once per focal actor (`(A) * (n+1)`). For each outer `b`, Pass 0 (`a -> b`) is computed once (`<= n-4` entries), and Pass 1 (`b -> c, j -> k`) is computed lazily only if at least one Pass 0 timing succeeds for `b`, then discarded when `b` advances (peak cache footprint bounded to current `b`).
3. **Zero-Allocation Exclusion Stream Hashing:** Precomputes nested-list `FINAL_DWELL`, `MID_DWELL`, and 2-pass `times` byte slices (`O(n^3)` for `n <= 40`) and buffers pre-existing `bytes` references in `hash_chunk` (`b"".join` every 4096 refs), preserving exact enumeration order and byte-for-byte `exclusion_stream_digest_sha256` without per-tuple string/bytes churn.
4. **Lazy Plan Materialization & Incremental Ranking:** Computes canonical plan JSON strings and SHA-256 IDs/ranks without constructing full `plan` dicts for non-winning candidates; only the `<= max_candidates` (`<= 64`) winning plans are materialized into dicts and grouped via frozen `v3.rton.engine.network_v1_1.action`.
5. **Deterministic Checkpoints & Fail-Closed Incomplete Semantics:** Calls `checkpoint` deterministically at `post_validate`, `pre_enumeration`, `pre_pass1_precompute`, every `2048` considered / `512` eligible schedules in `enumeration_loop`, `post_enumeration`, `pre_first_action_grouping`, and `pre_final_digest`. If `checkpoint` raises, the exception propagates without returning a partial top-64; `build_incomplete_candidate_bundle` provides explicit `INCOMPLETE_ENUMERATION` labeling (`enumeration_complete=False`, `candidate_universe_frozen=False`, `plans=[]`).
6. **Provenance & Additive Metrics Separation:** `build_candidates` preserves `rton.empirical.candidate_bundle.v1` provenance and hashed payloads byte-for-byte identically to `candidates_040`; `build_candidates_with_metrics` exposes `rton.empirical.candidate_metrics.041.v1` outside the hashed `candidate_bundle`.

---

## 3. Profiling & Benchmark Summary (Synthetic 11v11 Only)

- **`tracemalloc` Overhead vs Real Work (`H=2/1`, isolated subprocesses):**
  - `candidates_040` on `reachable_h2` (`988,400` considered, `7,596` eligible): `2.1640s` uninstrumented vs `31.7168s` with `tracemalloc` (`14.66x` slowdown); `cProfile` (`7.594s`, `16.25M` calls) showed hot loops in `build_candidates`, `dict.get`, `hashlib.update`, `Fraction`, and `_get_chain_json`.
  - `candidates_040` on `dense_h2` (`988,400` considered, `116,698` eligible): `9.8186s` uninstrumented vs `48.9331s` with `tracemalloc` (`4.98x` slowdown); `cProfile` (`31.381s`, `78.75M` calls) showed `make_plan` (`21.66s` cumtime) and `_normalize_parsed_knots`/`Fraction` dominating real work.
  - `optimized_041` on `reachable_h2`: **`0.3818s`** uninstrumented vs `15.4944s` with `tracemalloc` (`40.58x` slowdown), OS peak working set `54.63 MiB` (no `tracemalloc`), `tracemalloc` peak heap `7.64 MiB`.
  - `optimized_041` on `dense_h2`: **`0.7402s`** uninstrumented vs `32.2875s` with `tracemalloc` (`43.62x` slowdown), OS peak working set `65.26 MiB` (no `tracemalloc`), `tracemalloc` peak heap `17.14 MiB`.
  - **Key operational finding:** Enabling Python `tracemalloc` during timed execution adds ~15-32s of allocation-tracking overhead on 11v11 `H=2/1` and must be kept separate from timed/deadline pipeline runs.
- **Uninstrumented Sequential Walltime (Before `040` -> After `041`, bytewise parity verified):**
  - `reachable_h04` (`H=2/5`): `0.0133s` -> `0.0089s` (`1.49x`)
  - `reachable_h1` (`H=1/1`): `0.1741s` -> `0.0597s` (`2.92x`)
  - `reachable_h2` (`H=2/1`): `3.7040s` -> `0.4234s` (`8.75x`)
  - **3-Horizon Reachable 11v11 Candidate Sum:** `3.8914s` -> **`0.4920s`** (`7.91x`)
  - `empty_h2` (`H=2/1`): `1.8889s` -> `0.3920s` (`4.82x`)
  - `witness_h1` (`H=1/1`): `0.1671s` -> `0.0503s` (`3.32x`)
  - `dense_h2` (`H=2/1`, `116,698` eligible): `16.7322s` -> **`0.8905s`** (`18.79x`)
- **Limitations:** Candidate generation only (not final end-to-end multi-stage pipeline benchmark under concurrent workers).
