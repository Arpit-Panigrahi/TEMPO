# Phase 1 R11/041 Candidate Enumeration Benchmark & Profile

- **Schema:** `rton.empirical.candidate_benchmark.041.v1`
- **Python:** `3.14.0 (tags/v3.14.0:ebf955d, Oct  7 2025, 10:15:03) [MSC v.1944 64 bit (AMD64)]`

## 1. Uninstrumented Walltime (Before `040` vs After `041`, Bytewise Canonical Parity Verified)

| Case | H | Considered | Eligible | Before 040 Mean (s) | After 041 Mean (s) | Speedup (Mean) | Parity |
| :--- | :--- | ---: | ---: | ---: | ---: | ---: | :---: |
| `reachable_h04` | `2/5` | 5680 | 1 | 0.0133 | 0.0089 | 1.49x | PASS |
| `reachable_h1` | `1/1` | 114200 | 76 | 0.1741 | 0.0597 | 2.92x | PASS |
| `reachable_h2` | `2/1` | 988400 | 7596 | 3.7040 | 0.4234 | 8.75x | PASS |
| `empty_h2` | `2/1` | 988400 | 0 | 1.8889 | 0.3920 | 4.82x | PASS |
| `witness_h1` | `1/1` | 114200 | 18 | 0.1671 | 0.0503 | 3.32x | PASS |
| `dense_h2` | `2/1` | 988400 | 116698 | 16.7322 | 0.8905 | 18.79x | PASS |

- **3-Horizon Reachable 11v11 Candidate Sum (`H=2/5 + 1/1 + 2/1`):** `3.8914s` -> `0.4920s` (`7.91x`)

## 2. Isolated Subprocess Memory & `tracemalloc` Overhead (H=2/1)

| Case | Impl | Uninst (s) | Tracemalloc (s) | TM Slowdown | OS Peak WS No-TM (MiB) | OS Peak WS With-TM (MiB) | TM Peak Heap (MiB) |
| :--- | :--- | ---: | ---: | ---: | ---: | ---: | ---: |
| `reachable_h2` | `040` | 2.1640 | 31.7168 | 14.66x | 52.89 | 57.70 | 6.39 |
| `reachable_h2` | `041` | 0.3818 | 15.4944 | 40.58x | 54.63 | 59.48 | 7.64 |
| `dense_h2` | `040` | 9.8186 | 48.9331 | 4.98x | 74.96 | 93.36 | 26.35 |
| `dense_h2` | `041` | 0.7402 | 32.2875 | 43.62x | 65.26 | 84.02 | 17.14 |

## 3. Limitations

- Measures candidate generation only (candidates_040 vs optimized_041) on synthetic 11v11 bundles.
- Not a final end-to-end multi-stage pipeline benchmark under concurrent workers.
- Uninstrumented timings were collected sequentially with tracemalloc and cProfile disabled.
- Memory and tracemalloc overhead were measured in separate isolated subprocesses.
