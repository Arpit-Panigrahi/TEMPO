# P5 test results

Windows, Python 3.14.0, run on 2026-12-15 after the P5 run had exited (idle CPU). Commands:

```bash
python -B -X utf8 -m pytest tests -q -p no:cacheprovider
python -B -X utf8 -m pytest v2/tests -q -p no:cacheprovider
python -B -X utf8 -m pytest experiments/p3_pass_robustness/tests -q -p no:cacheprovider
python -B -X utf8 -m pytest experiments/p3b_moments/tests -q -p no:cacheprovider
python -B -X utf8 -m pytest experiments/p5_pressing/tests -q -p no:cacheprovider
python -B -X utf8 -m pytest v3/rton/empirical/product_readiness_064/tests -q -p no:cacheprovider
node --test v3/rton/empirical/product_readiness_064/ui/overlay_regression.cjs
node --test v3/rton/empirical/product_readiness_062/integrated_replay_regression.cjs
node --test v3/rton/empirical/product_readiness_063/ui/case_regression.cjs
```

| suite | result |
| --- | --- |
| `tests` | 107 passed (baseline: 107). See the note below. |
| `v2/tests` | 157 passed, 2 failed, 6 skipped (unchanged). The 2 failures are the known temp-path validator failures. |
| `experiments/p3_pass_robustness/tests` | 29 passed |
| `experiments/p3b_moments/tests` | 32 passed |
| `experiments/p5_pressing/tests` (new) | 40 passed. Details below. |
| 064 backend (`product_readiness_064/tests`) | 37 passed |
| 064 node (overlay 25 + 062 integrated replay 7 + 063 case 7) | 39 passed |

**The 40 P5 tests:**
- **Leakage (13).** After mutating all rows after t* (3 seeds), every feature is bitwise identical: S, P, the option sets at t* − 1 s and t* − 2 s, D and the mechanism pressure. The same holds after mutating every event field (3 seeds), and the sample is unchanged. The pipeline also runs on locator-only rows. Two control tests show that rows at t* − 1 s and t* − 2 s do move the features. The tests also cover window-period exclusion, that the earlier row is never after t*, and that the sample is seeded.
- **Regain outcome (17).** The strict lower bound at τ, τ + ε, τ + 5 s and τ + 5 s + ε; the pre-t* exclusion and its sensitivity; opponent events; the pass itself incomplete; a later own incomplete pass; own and non-possession events; another period; an event before the pass; an unsynced event; the earliest candidate; period-end censoring; an unknown outcome; and a join on a synthetic match.
- **Evaluation (10).** LOMO split integrity (Game 1 is never used), the bootstrap (deterministic, weighted, degenerate), the decision rule, the nesting of the model sets, OLS and the clustered bootstrap, the mechanism reading, the hull and goalkeeper rule, and the closing-speed sign. The freeze check refuses untracked and modified plans, and passes on this repository.

**Mutation check of the leakage tests.** Each leak was injected by hand and the code was then restored.

| injected leak | result |
| --- | --- |
| P snapshot read 2 rows after t* | the future-mutation tests error out (3/3) |
| defensive hull at t* read 3 rows after t* | the future-mutation tests fail (3/3) |
| earlier row searched forward in time (t* + lag, whole period) | 6 leakage tests fail |

**Note on `tests` in this worktree.** `core.autocrlf=true` checks out `app/static/vendor/skillcorner/SkillCorner_Tracking_Viewer.html` and `LICENSE` with CRLF line endings. That makes `test_pinned_viewer_integrity` fail (106/107). The committed bytes match the pinned SHA-256s (checked with `git show HEAD:…`). With LF copies checked out, the suite gives 107/107. The working copy was then restored; nothing was committed.

`v3/rton`, `src/tempo` and the existing tests were not modified.
