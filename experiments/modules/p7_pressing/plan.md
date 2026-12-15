# P7 module plan (pointer)

The registered plan is **[results/p7_plan.md](../../../results/p7_plan.md)**, with **[results/p7_frozen_config.json](../../../results/p7_frozen_config.json)**, both committed before any module code. Inherited registered values come from `results/p6_frozen_config.json` (possession, the P6 population and sample) and `results/p3b_frozen_config.json` (RTON, hash `73dece0878`).

| registered step | code |
| --- | --- |
| in play, causal possession, 1 s grid, eligibility | `experiments.core.{tracking,possession,moments}` with `features.moment_spec()` |
| P6's population and registered sample (for nesting) | `features.p6_spec()` (core blocks, P6's values) and `experiments.core.moments.sample` |
| nested stratified sample (third × population) | `features.sample()` |
| B, P, R features (holder-anchored lags) | `experiments.core.features.{baseline,pressure,rton}` composed in `features.py` |
| option sets | the shared core cache `cache/core/options/73dece0878/` |
| `loss_5s`, `loss_3s` | `experiments.core.outcomes.labels.join` (regain rule, guarded) in `outcomes.py` |
| LOMO, bootstrap, decision | `experiments.core.evaluation` in `evaluate.py` |
| batch stages and report | `module.py` |
