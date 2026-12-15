# P6 review, interpretation and limitations

This file is written by hand and is never generated. `experiments/p6_breakdowns/report.py` embeds a block between `<!-- review-top:start -->` and `<!-- review-top:end -->` at the top of `results/p6_experiment.md` when one exists.

## Run status

- **2026-12-15:** Registered run paused by owner on 2026-12-15 before any outcome join; resumes or migrates to the shared core.
  - The run (`python -B -X utf8 -m experiments.p6_breakdowns.run`, started 12:49) was stopped at 21:07 during stage 4 (option sets). Outcomes were never computed or joined, and no `p6_rows_eval.json` / `p6_results_eval.json` exists.
  - Option sets cached under `TEMPO_DATA_DIR/cache/p6/`: `metrica_game_2` 873/873 and `metrica_game_3` 780/780 (complete), `DFL-MAT-J03WMX` 348/810, the other six IDSSE matches 0. The outcome-free B and D feature caches exist for all 9 matches. Rerunning the same command resumes from these caches.
  - The laptop was in standby from 13:31 to 20:29 (lid closed, on battery), which suspended the run. That time is not compute.
