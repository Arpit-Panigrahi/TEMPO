# Module template (Phase B)

Copy this directory to `experiments/modules/<name>/` and build one study on the shared core. Every module follows the same five phases (full description: [docs/RESEARCH_PLATFORM.md](../../../docs/RESEARCH_PLATFORM.md)).

| phase | who | what this module must provide |
| --- | --- | --- |
| A | platform | nothing (the core exists) |
| B | module agent, own branch | `plan.md`, `config.json`, `features.py`, `outcomes.py`, `evaluate.py`, `module.py`, `tests/`; an outcome-free smoke on **Game 1 only** |
| C | Codex | reviews the plan and the code **before** any expensive run |
| D | one overnight runner | the approved module is added to the queue; never run it yourself on the evaluation matches |
| E | independent reviewer | reads `results/<name>_experiment.md`; you write `results/<name>_review.md` by hand |

## Files

| file | rule |
| --- | --- |
| `plan.md` | the pre-registration; commit it (with `config.json`) before any outcome exists on an evaluation match |
| `config.json` | every registered number (sample size, seed, horizons, thresholds) |
| `features.py` | moments (`experiments.core.moments`) and features composed from core blocks; rows ≤ t only; **never imports outcome code** |
| `outcomes.py` | outcomes only through `experiments.core.outcomes.labels.join` (strict `(t, t + H]`, censoring, the dev-mode guard) |
| `evaluate.py` | models and the primary contrast via `experiments.core.evaluation` (LOMO, bootstrap, exact decision wording) |
| `module.py` | the batch contract (`experiments.core.batch.contract.ResearchModule`): prepare → option_demand → features → outcomes → evaluate → report |
| `tests/` | leakage (future and event mutation), import isolation, dev-mode guard, wording; keep them passing |

## Phase B checklist

1. Write `plan.md` and `config.json`; commit them first.
2. Edit `features.py` (moment spec, blocks) and `module.py` (name, report).
3. Make `tests/` pass: `python -B -X utf8 -m pytest experiments/modules/<name>/tests -q -p no:cacheprovider`.
4. Smoke on Game 1 only, outcome-free:
   ```python
   from experiments.modules.<name>.module import build
   m = build(sample=8); prep = m.prepare('metrica_game_1', 99)
   ```
   Option sets for the smoke go through `OptionCache.ensure` (it takes the machine-wide RTON lock). Outcomes on Game 1 need `experiments.core.guards.devmode.dev_access()`; any evaluation match raises `OutcomeAccessError`.
5. Check the demand: add the module to a queue and run `python -B -X utf8 -m experiments.core.batch --queue <q.yaml> --plan-only`.
6. Hand over for Phase C review. Do not run on evaluation matches.

Use P6 (`experiments/modules/p6_breakdowns/`) as the worked example.
