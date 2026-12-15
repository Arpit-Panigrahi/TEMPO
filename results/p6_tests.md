# P6 tests and injected leaks

```bash
python -B -X utf8 -m pytest experiments/p6_breakdowns/tests -q -p no:cacheprovider
```

## Suites (`experiments/p6_breakdowns/tests/`)

| file | what it checks (plan test) |
| --- | --- |
| `test_possession.py` | raw-state rules (holder, contested, loose, dead); hysteresis adopts a new value exactly when the dwell has elapsed and ignores shorter flicker; `dead` is immediate; period reset; the committed state at row i never depends on later rows (random raw streams, and real `possession()` on the synthetic match after mutating every later row) (1) |
| `test_leakage.py` | every B, D and R feature, each moment's eligibility, the option-set tasks and records are bitwise identical after mutating every tracking row and the ball status after t; the rolling-window displacement distances are bitwise identical at t, t − 1 s, t − 2 s; the outcome-free stage takes no events and is identical next to two different event streams; no outcome-free module imports outcome or event code; no outcome column is reachable from `Moment`, the moment row or the features; the stratified sample is proportional, deterministic and in stream order; R at each lag is anchored on the holder at that lag; D deltas equal the lagged structure differences (2, 3) |
| `test_outcomes.py` | strict bounds of `box_entry_10s`, `regain_5s` and `shot_10s` (exactly at τ: no; τ + ε: yes; exactly τ + h: yes; τ + h + ε: no); possession-maintained logic (defending holder before, at and after the entry); entry must be in play; own-team holders are not a regain; per-outcome period-end censoring regardless of what happened; rows of the next period are never read; shot team, period and synced clock; unsynced shots dropped and counted (4) |
| `test_evaluate.py` | LOMO: each evaluation match held out once, Game 1 never used, held-out labels never reach the fit; bootstrap determinism and moment weighting; exact decision wording; model sets as registered; mechanism OLS and clustered bootstrap; pseudo-entry lags; freeze check refuses untracked or modified files and requires all three (5, 6, 7) |

## Injected leaks (plan test 8)

Each leak was injected by hand into a copy of the code, the relevant tests were run, and the file was restored (verified with `diff`). None of the injections is committed.

| # | injected leak | file | caught by |
| --- | --- | --- | --- |
| 1 | the baseline snapshot reads row t + 5 instead of t | `features.py` | `test_all_features_and_eligibility_identical_after_mutating_every_row_after_t` (2 failed) |
| 2 | possession reads the raw state of row i + 1 | `possession.py` | `test_committed_state_never_depends_on_later_rows`, `test_possession_on_tracking_is_causal`, and the hysteresis tests (9 failed) |
| 3 | outcome window without the strict lower bound (rows with t = τ count) | `outcomes.py` | `test_box_entry_strict_bounds[τ]`, `test_regain_strict_bounds[τ]` (2 failed) |
| 4 | the 10 s rolling window for `n_def_displaced` reads 1 s ahead | `structure.py` | **not caught at first**: the displaced count is too coarse to change. A direct test was added, `test_rolling_displacement_values_identical_after_mutating_every_row_after_t`, which catches it (2 failed) and passes on the clean code |
| 5 | the sampling module imports the outcome module | `dataset.py` | `test_outcome_free_modules_never_import_outcome_or_event_code` (1 failed) |
| 6 | lagged option sets anchored on the t holder (the P5 HIGH finding) | `features.py` | `test_r_is_anchored_on_the_holder_at_each_lag` (1 failed) |
| 7 | the defending-holder rule counts the attacking team's own holders | `outcomes.py` | `test_entry_requires_possession_maintained`, `test_own_team_holders_are_not_a_regain`, censoring test (5 failed) |
