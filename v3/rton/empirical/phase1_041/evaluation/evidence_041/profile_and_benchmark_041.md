# R11 / 041 Evaluation Profiling & Uninstrumented Benchmark

## 1. Uninstrumented Bounded Comparison (16 plans x 9 worlds, H=1/1)

- Frozen `evaluate_network`: `1.1587 s`
- Frozen `compare_production`: `1.3785 s`
- Frozen total: `2.5372 s`
- Optimized `evaluate_matched`: `0.6881 s`
- Speedup: `3.687x`
- Exact Parity (raw joint, raw baseline, normalized): `True`, `True`, `True`

## 2. Uninstrumented Representative 11v11 3-Horizon max64 (`evaluate_matched`)

- Total (world+candidate prep + evaluation across H=2/5, 1/1, 2/1): `8.1873 s` (`<= 60.0 s`: `True`)
- Prep only: `3.6338 s`
- Evaluation only (`evaluate_matched`): `4.5534 s`

| Horizon | Plans | Prep (s) | Eval (s) | Blocks | Unique Ctrl | Ctrl Hits | Unique Flt | Flt Hits |
| :--- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `2/5` | 1 | 0.0314 | 0.0793 | 9 | 18 | 0 | 9 | 0 |
| `1/1` | 64 | 0.3061 | 1.3392 | 999 | 333 | 1242 | 378 | 621 |
| `2/1` | 64 | 3.2963 | 3.1349 | 1143 | 828 | 891 | 756 | 387 |

## 3. Separate Instrumented Memory & `tracemalloc` Overhead (16 plans, H=1/1)

- Frozen with `tracemalloc`: `10.4413 s` (`4.115x` slowdown vs uninstrumented)
- Frozen `tracemalloc` peak: `4879947` bytes
- Optimized with `tracemalloc`: `1.5752 s` (`2.289x` slowdown vs uninstrumented)
- Optimized `tracemalloc` peak: `5658769` bytes
- OS Peak Working Set (instrumented): `99934208` bytes

## 4. Top Frozen `cProfile` Hotspots

| Function | Calls | `tottime` (s) | `cumtime` (s) |
| :--- | ---: | ---: | ---: |
| `C:\Python314\Lib\fractions.py:697:forward` | 2464218 | 1.1629 | 4.7062 |
| `C:\Python314\Lib\fractions.py:361:_from_coprime_ints` | 2537334 | 0.9747 | 1.2832 |
| `~:0:<built-in method builtins.isinstance>` | 5824449 | 0.9696 | 1.5117 |
| `C:\Python314\Lib\fractions.py:810:_sub` | 1200068 | 0.7368 | 1.5066 |
| `C:\Python314\Lib\fractions.py:206:__new__` | 434831 | 0.7174 | 1.4273 |
| `C:\Python314\Lib\fractions.py:1021:_richcmp` | 799855 | 0.6383 | 1.4558 |
| `C:\Users\arpit\Desktop\fcie\v3\rton\physics\primitives.py:33:<genexpr>` | 473526 | 0.5479 | 4.1362 |
| `~:0:<built-in method math.gcd>` | 3985376 | 0.4535 | 0.4535 |
| `C:\Users\arpit\Desktop\fcie\v3\rton\physics\primitives.py:30:_position` | 157842 | 0.3700 | 5.4733 |
| `~:0:<built-in method __new__ of type object at 0x00007FFBF75F6D90>` | 2972165 | 0.3673 | 0.3673 |
