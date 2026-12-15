# P6 defensive breakdowns (original pipeline): SUPERSEDED

**Superseded by [`experiments/modules/p6_breakdowns/`](../modules/p6_breakdowns/), which runs P6 on the shared research core (`experiments/core/`).** This package is kept unchanged as the reference implementation: the core regression test compares against it bitwise.

- The registered plan, [results/p6_plan.md](../../results/p6_plan.md), and the frozen configs are unchanged.
- The registered run was paused before any outcome join (`dab37cf`). It resumes in the overnight batch runner (`python -B -X utf8 -m experiments.core.batch --queue <queue.yaml>`), not with `python -m experiments.p6_breakdowns.run`.
- P6's option sets from `TEMPO_DATA_DIR/cache/p6/` were migrated into the shared cache `TEMPO_DATA_DIR/cache/core/options/73dece0878/` without recomputation (12 sampled sets were recomputed and are bitwise identical). The B/D feature caches here are what the regression compares against.
- Regression result (all 9 evaluation matches, outcome-free): possession, grid, eligibility, the 400-moment samples and the option tasks are identical; B and D are bitwise identical for all 3,600 sampled moments; R is bitwise identical for all 969 moments whose option sets P6 had cached. See [results/core_platform.md](../../results/core_platform.md).

Do not run `run.py` here for the registered run: it would compute option sets into the old cache and bypass the demand planner and the dev-mode guard.
