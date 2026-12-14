# P3 test record

Commands, run from the repository root with `PYTHONUTF8=1`:

```bash
python -B -X utf8 -m pytest tests -q -p no:cacheprovider
python -B -X utf8 -m pytest v2/tests -q -p no:cacheprovider
python -B -X utf8 -m pytest experiments/p3_pass_robustness/tests -q -p no:cacheprovider
```

The worktree needs `data/metrica` junctioned to `TEMPO_DATA_DIR/metrica`, and the two SkillCorner vendor files with their committed LF bytes, as in P2. Without these, `tests` shows 6 failures and 21 skips, caused by missing data and line endings, not by the code.

## Baseline (before P3 code, at `a1416b8`)

| suite | result |
| --- | --- |
| `tests` | 107 passed |
| `v2/tests` | 157 passed, 2 failed, 6 skipped |

The 2 `v2/tests` failures are the known temp-path validator cases:
- `test_idsse_oracle_detects_corruptions_and_cli_exits`
- `test_cli_integrity_failure_nonzero`

## After P3

| suite | result |
| --- | --- |
| `tests` | 107 passed (unchanged) |
| `v2/tests` | 157 passed, 2 failed, 6 skipped (unchanged; same 2 known failures) |
| `experiments/p3_pass_robustness/tests` | 29 passed (new) |

The 29 new tests cover:
- **Snapping:** 7 tests on synthetic ball trajectories.
- **Leakage:** 8 tests. Labels and features stay identical, including every RTON cell, when all post-release frames are mutated. One control case shows that a change at the release frame itself does alter the label.
- **Labels:** 7 tests. Early-stop labels equal exhaustive `evaluate_network` labels; exclusions; the horizon.
- **CV and bootstrap:** 7 tests. Splits are disjoint and the development match is never used; the bootstrap is seeded, weighted and degenerate on constant input; the decision rule; metrics.

Neither `v3/rton` nor `src/tempo` nor any existing test was modified (`git diff a1416b8 -- v3 src tests v2` is empty).
