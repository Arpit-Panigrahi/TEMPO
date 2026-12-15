# P6 module plan (pointer)

The registered plan is **[results/p6_plan.md](../../../results/p6_plan.md)**, frozen at commit `912af72` with `results/p6_frozen_config.json` and `results/p3b_frozen_config.json`. It is **unchanged** by the migration onto the core.

What changed is only where the code lives:

| registered step | original code | core-based code |
| --- | --- | --- |
| in play, causal possession, 1 s grid, eligibility, stratified sample | `experiments/p6_breakdowns/{inplay,possession,moments,dataset}.py` | `experiments.core.{tracking,possession,moments}` with `features.moment_spec` |
| B, D, R features | `experiments/p6_breakdowns/{features,structure}.py` | `experiments.core.features.{baseline,structure,rton}` composed in `features.py` |
| option sets (resumable) | `experiments/p6_breakdowns/optionrun.py`, `cache/p6/` | the shared core cache `cache/core/options/73dece0878/` (P6's sets migrated, sampled ones verified bitwise) |
| outcomes | `experiments/p6_breakdowns/outcomes.py` | `experiments.core.outcomes.labels` (same definitions, guarded) |
| LOMO, bootstrap, decision | `experiments/p6_breakdowns/evaluate.py` | `experiments.core.evaluation` composed in `evaluate.py` |
| mechanism, report | `experiments/p6_breakdowns/{mechanism,report}.py` | ported unchanged (`mechanism.py`, `report.py`) |
| one command | `python -m experiments.p6_breakdowns.run` | `python -m experiments.core.batch --queue <queue.yaml>` |

The regression test (`tests/test_regression.py`, and `regression.py` on the real caches) shows the core-computed possession, moments, sample and B, D, R features are bitwise identical to the original pipeline. See `results/core_platform.md`.
