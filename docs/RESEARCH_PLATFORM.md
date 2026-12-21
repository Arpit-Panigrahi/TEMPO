# TEMPO research platform

One shared core (`experiments/core/`), one package per study (`experiments/modules/<name>/`), and one queued overnight runner. Every study follows the same pre-registration and review discipline as P3b, P5 and P6, and the core enforces the parts that earlier reviews found broken: causal moments, holder-anchored options, strict outcome windows, and no outcome on an evaluation match outside a registered run.

## Architecture

```
                        experiments/core  (library; never modifies v3/rton or src/tempo)
 ┌───────────────────────────────── outcome-free ─────────────────────────────────┐
 │ config ── tracking ── possession ── moments ─────────── features               │
 │ matches   P3 cache    causal holder  1 s grid,           B  baseline + pitch ctl│
 │ dev/eval  ball in     hysteresis,    eligibility,        D  structure + Δ1s/Δ2s │
 │ workers   play flag   contested /    lag rows and        P  pressure kinematics │
 │           snapshots   loose / dead   lag holders,        R  holder-anchored     │
 │                                      stratified sample      options + Δ + flags │
 │                                                          B1+ openness counts   │
 │ options: keys ─ cache (cache/core/options/<sha256>/<match>.<data>.jsonl) ─ demand ─ migrate│
 └────────────────────────────────────────────────────────────────────────────────┘
        ▲ never imports ▼ (transitive AST scan + import hook + file audit)
 ┌───────────────────────────── outcome side (guarded) ───────────────────────────┐
 │ outcomes: windows (t, t+H] · labels (box entry, regain, shot, censoring) · events│
 │ every entry point calls guards.devmode.require(access, match)                   │
 └────────────────────────────────────────────────────────────────────────────────┘
 evaluation: LOMO logistic (train-fold scaling) · paired match bootstrap · metrics · wording
 guards:     leakage harness · freeze check · dev mode · import isolation
 batch:      queue.yaml → freeze → prepare → demand plan → per module: options → features
             → outcomes → evaluate → report;  state.json + results/batch_status.md

 experiments/modules/
   _template/       the pattern every Phase B module copies
   p6_breakdowns/   P6 on the core (the proof; plan unchanged)
```

### Core modules

| module | what it provides | origin |
| --- | --- | --- |
| `config` | development match (`metrica_game_1`), the 9 evaluation matches in registered order, `TEMPO_DATA_DIR/cache/core`, default workers = physical cores − 2 | P3 match list |
| `tracking` | P3 tracking cache, ball in play from the tracking feed (IDSSE `BallStatus`, Metrica tracked ball), one-row snapshots | P6 `inplay`, P3b `snapshot` |
| `possession` | causal holder rule (1.5 m, tie margin, dwell hysteresis), contested / loose / dead / unknown; row i reads rows ≤ i | P6 `possession` |
| `moments` | fixed-step grid, ordered eligibility checks (built-in + module checks), lag rows and lag holders, outcome-blind seeded stratified sample with **stratification keys as a parameter** | P6 `moments` |
| `options` | `OptionKey(match, frame, holder, config_hash, data_sha)` (full SHA-256 of backend, settings and RTON source revision; tracking checksum), the shared locked cache, the demand planner, P6 migration | P6 `optionrun`, P3b `optionrun` |
| `features` | blocks B, D, P, R, B1+ (tables of outputs in each module's docstring); `compose` refuses name collisions | P6 / P5 / P3b |
| `outcomes` | box entry with possession maintained, regain from tracking possession, shot on the event clock (with the ±1 s IDSSE caveat), period-end censoring and per-reason accounting | P6 `outcomes` |
| `evaluation` | LOMO logistic, paired match-level bootstrap (2,000, seed 20261213), log-loss / Brier / AUC / ECE per match and pooled, exact decision wording | P3 `cv`, P3b `evaluate` |
| `guards` | `leakage` (future- and event-mutation bitwise tests for any feature function), `freeze`, `devmode`, `isolation` | P6 tests, P5 `freeze` |
| `batch` | the overnight runner | P6 `run` |

The core reproduces P6 exactly: on all 9 evaluation matches the core gives the same possession states, eligibility, samples and option tasks as P6's original pipeline. B and D are bitwise identical on all 3,600 sampled moments, and R on all 969 moments whose option sets P6 had cached ([results/core_platform.md](../results/core_platform.md)).

### The guards in one paragraph each

- **Dev mode.** Outcomes need an `OutcomeAccess`. `dev_access()` allows only `metrica_game_1`. `registered_access()` is issued only after the freeze check passes, and only the batch runner calls it. Any other attempt (no access, dev access on an evaluation match, or a hand-built access object) raises `OutcomeAccessError`. Event and pass loading go through the same check.
- **Registration.** A registered module package declares `registration.json` (`freeze` manifest, `approved_params`). The runner checks it **before importing the module**: the queue params must equal the approved params, and the manifest, module code and the module's resolved import closure must pass the freeze check. Outcome access is issued only when the outcome stage starts, after the freeze is checked again. It is an unforgeable in-process object: a copied, subclassed or hand-built access is refused.
- **Freeze.** A registered run needs a non-empty manifest with the module's `plan.md` and config; no manifest, an empty one or an invalid one is refused. Every manifest file, the module directory and the shared execution dependencies (`guards.freeze.DEFAULT_DEPENDENCIES`) are hashed and compared with the blobs in `HEAD`: modified, added (ignored files included) and removed files all fail, and `skip-worktree` cannot hide an edit. The access allows only the queue's matches.
- **Outcome access.** `outcomes.labels.join` is the only public outcome entry point. Every other label helper is private, and a test checks that each public outcome function refuses to run without access. `join` also checks that every moment comes from the tracking it labels.
- **Ingest.** Module stages read only `cache/core/tracking` and `cache/core/ballstatus`. `python -m experiments.core.ingest` builds them; it is a separate step because the provider loaders also parse events.
- **Leakage harness.** `check_future_mutation(trk, status, moments, fn)` replaces every tracking array and the ball status after t with random values, recomputes `fn` (possession, eligibility, options, features), and requires bitwise-identical output. `check_event_mutation` does the same for events, cycling three mutation styles. The core tests confirm the harness catches injected leaks: a feature reading row t + 5, possession with a one-row look-ahead, and a feature counting shots.
- **Isolation.** Feature, moment and option code never imports outcome code. The test checks this statically (AST) and at runtime (a clean interpreter imports the feature modules and lists any `*outcome*` module loaded).

## Phases A–E

| phase | who | output | gate |
| --- | --- | --- | --- |
| **A** | platform engineer | `experiments/core/`, `_template`, P6 on the core, this document | all suites green, P6 regression bitwise |
| **B** | one agent per study, own branch | `experiments/modules/<name>/`: plan, config, features, outcomes, evaluate, module, tests; an **outcome-free smoke on Game 1 only** | module tests green (leakage, isolation, dev-mode guard); `--plan-only` demand checked |
| **C** | Codex | review of each module's plan and code **before** any expensive run | approved, or changes requested |
| **D** | one overnight runner | `python -m experiments.core.batch --queue experiments/core/queues/overnight.yaml` runs every approved module on the 9 evaluation matches, sequentially, sharing option sets | `results/batch_status.md` reports `finished` |
| **E** | independent reviewers | each module's `results/<name>_experiment.md`; the author writes `results/<name>_review.md` by hand | review recorded; `STATUS.md` updated |

Only Phase D touches outcomes on evaluation matches, and only through the registered access.

## Adding a module (Phase B)

1. `cp -r experiments/modules/_template experiments/modules/<name>` and read its `README.md`.
2. Write `plan.md` (the pre-registration) and `config.json` (every registered number). Commit them first.
3. Edit `features.py`:
   - `moment_spec()` sets the grid, lags, eligibility checks and `StrataSpec` keys/levels;
   - `feature_row()` composes core blocks, for example `compose(Bb.baseline(...), Db.defensive(...), Pb.pressure(..., prefix='p_'), Rb.rton(...))`.
   - Module-specific features must be functions of rows ≤ t.
4. Edit `outcomes.py` (an `OutcomeSpec`), `evaluate.py` (models, the single primary contrast, the exact supported sentence ending in "add(s) value under this design") and `module.py` (name, report).
5. Keep the template tests and extend them. Run `python -B -X utf8 -m pytest experiments/modules/<name>/tests -q -p no:cacheprovider`.
6. Smoke on Game 1, outcome-free, through the real runner, with a dev queue (`mode: dev`, see `experiments/modules/p6_breakdowns/dev_smoke.yaml`):
   ```bash
   python -B -X utf8 -m experiments.core.batch --queue <dev_queue.yaml> --stop-after features --status <scratch>/status.md
   ```
7. Check the option demand against the other queued modules: add the module to a copy of the overnight queue and run it with `--plan-only`.
8. Hand over for Phase C. Do not run on evaluation matches.

**Optional helpers (added for P8).**
- `moments.prepare(..., sample_size=None)` is a census of every eligible moment, in stream order.
- `outcomes.labels.join_at(trk, [(row, team), ...], in_play, states, access, spec)` gives guarded labels for windows starting at given rows. Each start also gets `regain_row`, the event row; it is None if the regain label is censored. A start before its period's direction evidence gets `reason='direction_unknown'` and no labels.
- `evaluation.min_events(y, minimum, outcome)` returns the standard `underpowered` verdict, with `decision` = `NOT_ESTABLISHED`, when the rarer class has fewer than `minimum` events.
- A post-outcome option stage is opt-in. Set `post_outcome_estimate` (the planned set count) and override `post_outcome_option_demand(match_id, prep, labels)`. Their count appears in the plan, the ETA and `batch_status.md`.
  - **Isolation.** The runner computes these sets only after every module's feature stage has finished, under the RTON lock, into a separate cache namespace (`options_post/`). They reach only `explore(data, access)`, with `data[mid] = {prep, rows, labels, info, post_options}`, and are stored as `payload['exploratory']`. `evaluate` never sees them.
  - **Scoped reads.** Feature stages receive a `ScopedOptions` view that serves only that module's planned keys. Any other key raises `PermissionError`, and the view cannot enumerate the cache.
- `guards.devmode.registered_access_for_tests(module, matches)` is for module outcome tests on **synthetic tracking only**. It works only inside a pytest test that sets `TEMPO_TEST_REGISTERED_ACCESS=1`. Its mode, `registered_test`, is refused by every real loader (`require_real_data`) and by the outcome join on any tracking whose provider is not `synthetic`. The batch runner never issues it.
- `registration.json` must list the approved `matches` cohort, and the queue's matches must equal it. Registered runs also refuse IDSSE matches whose BallStatus is not provider-derived (`source = provider`). Provision these before an overnight run with `python -B -X utf8 -m experiments.core.ingest --status-only --matches <DFL ids>`. It reads only the match-information and positions XML, never the event file. Both files are checked against `data/checksums.json` before parsing and re-hashed afterwards. Their digests and a payload checksum are recorded. Any previous file is kept as `<match>.<old source>.npz`.
- During each feature callback, the option cache, `options_post/` and the batch state folder are blocked for open, listing, scandir and glob (`guards.fsdeny`, which follows junctions and symlinks). Aliased namespaces are refused. The scoped view holds detached copies and returns a fresh deep copy on every `get`.
- `join_at` reads events and offsets once for both teams and records one match-level `outcome_inputs` digest. On resume, every stored digest is checked before missing outcomes are filled and again before evaluation.

**Share option sets.** Modules that use the registered RTON settings (`OptionConfig.frozen_p3b()`, hash `73dece0878`), the same grid and holder-anchored lags get each other's option sets for free. If their samples are compatible, drawing with P6's seed (20261215) and strata maximises reuse (see the estimate below).

## Queueing an overnight run (Phase D)

```bash
# 1. plan (freeze check, outcome-blind preparation, demand plan; computes nothing expensive)
python -B -X utf8 -m experiments.core.batch --queue experiments/core/queues/overnight.yaml --plan-only
# 2. start, detached (survives closing the terminal); progress in results/batch_status.md
python -B -X utf8 -m experiments.core.batch --queue experiments/core/queues/overnight.yaml --detach
# 3. after a sleep, a crash or a kill: the same command resumes from the last completed unit
```

- **Order.** Every module is frozen and prepared first, then the demand plan is computed. Modules then run one after another in queue order: options, features, outcomes, evaluate, report. Module 1 never waits for option sets only module 2 needs.
- **One RTON stage at a time.** Option sets are computed under one machine-wide kernel lock at a fixed per-user path (`%LOCALAPPDATA%\tempo\rton.lock`), whatever `TEMPO_DATA_DIR` or `TEMPO_CORE_CACHE_DIR` say. The OS releases it if the holder dies, and a successor waits until the previous holder's workers have exited. Each computation pins a verified, content-addressed tracking snapshot, and results are published only if the live tracking bytes still have that checksum. Option workers are tied to the runner (a Windows job object), so they die with it. A dev smoke started during the night waits for it; it never runs alongside.
- **Workers.** `workers: auto` = physical cores − 2 (14 on the 16-core workstation). `--workers N` overrides.
- **Resumability.** `state.json` and stage outputs are written atomically. Option sets are appended to the cache per chunk and flushed to disk. A kill loses at most the chunk in flight. The tests kill the runner (`os._exit`) inside the options stage and inside the features stage; on resume, completed work is not redone and the final report is identical to an uninterrupted run.
- **Logs.** `TEMPO_DATA_DIR/cache/core/batch/<queue>/logs/batch.log` and one `<module>.log` per module; detached stdout goes to `runner.out`.
- **Run identity.** State and every stage artifact carry a manifest hash of the ordered matches, module ids and params, the freeze record (code revision) and the tracking checksums. If any of them changes under the same run (queue params, matches, code, frozen files or data), the run is refused with `FreezeChanged`, and an artifact whose manifest differs is never loaded. `--restart-module NAME` starts that module again; shared option sets stay cached.
- **Dev runs** (Game 1) finish after the outcome join (`finished (dev outcomes)`); they never reach the registered evaluator.

### Demand-planner savings: P6 + pressing redesign + rest defence

`python -B -X utf8 -m experiments.core.estimate` (outcome-free). P6's demand is its registered sample. The two other modules do not exist yet, so their demands are assumptions:

- **pressing_v2:** holder-anchored sets at t, t − 1 s and t − 2 s; whole-possession sampling (ball in the box allowed, no structure check); 600 moments per match.
- **rest_defence:** sets at t only; 400 moments per match.

Both use the 1 s grid. Wall time uses 36.3 s of worker time per set (P6's cached records, excluding the sleep-inflated ones) on 14 workers, about 2.6 s per set.

| scenario | option sets requested (no cache, no dedup) | unique | already cached (P6 migration) | to compute | wall time |
| --- | ---: | ---: | ---: | ---: | ---: |
| naive (each module alone, P6's old per-task runner) | 22,001 | | | 22,001 | ≈ 15.9 h |
| demand planner, independent sampling seeds | 22,001 | 11,649 | 1,759 | **9,890** | **≈ 7.1 h** |
| demand planner, coordinated seeds (P6's seed and strata) | 22,041 | 10,704 | 1,756 | **8,948** | **≈ 6.4 h** |

The planner removes duplicates both within a module and across modules:

- **Within a module:** P6 alone needs 7,388 tasks but only 6,189 unique sets, because a moment's t − 1 s row is often another sampled moment's t.
- **Across modules:** with independent seeds, 3,956 of pressing_v2's sets and 2,723 of rest defence's are shared with earlier modules; with coordinated seeds, rest defence needs no new set at all.

Per module (independent seeds):

| module | requested | unique | shared with earlier | new to compute | wall time |
| --- | ---: | ---: | ---: | ---: | ---: |
| p6_breakdowns | 7,388 | 6,189 | 0 | 4,451 (1,738 already cached) | 3.2 h |
| pressing_v2 | 11,013 | 8,539 | 3,956 | 4,566 | 3.3 h |
| rest_defence | 3,600 | 3,600 | 2,723 | 873 | 0.6 h |

## Laptop power settings for overnight runs

The runner requests keep-awake from Windows (`SetThreadExecutionState(ES_CONTINUOUS | ES_SYSTEM_REQUIRED)`). That prevents idle sleep but **not** the lid action. P6's first registered run lost 7 hours to standby with the lid closed on battery. Before starting:

1. **Plug the laptop in** and leave it plugged in all night.
2. **Lid close action → "Do nothing" when plugged in.** Control Panel → Hardware and Sound → Power Options → "Choose what closing the lid does" → *Plugged in: Do nothing* → Save. Or, from an administrator prompt:
   ```bat
   powercfg /setacvalueindex SCHEME_CURRENT SUB_BUTTONS LIDACTION 0
   powercfg /setactive SCHEME_CURRENT
   ```
3. **Sleep when plugged in → Never** (Settings → System → Power → Screen and sleep). The screen may still turn off.
4. Check with `powercfg /requests` while the run is going: the runner's `python.exe` should be listed under `SYSTEM`.
5. Leave Windows Update restarts paused for the night (Settings → Windows Update → Pause).

If the machine does sleep anyway, nothing is lost beyond the chunk in flight: rerun the same command. Per-set timings measured with `perf_counter` include suspended time, so cost estimates exclude records over 600 s.

## Reference

| task | command |
| --- | --- |
| all core tests | `python -B -X utf8 -m pytest experiments/core/tests -q -p no:cacheprovider` |
| P6 on the core, tests | `python -B -X utf8 -m pytest experiments/modules/p6_breakdowns/tests -q -p no:cacheprovider` |
| P6 bitwise regression on the real caches | `python -B -X utf8 -m experiments.modules.p6_breakdowns.regression` |
| migrate P6 option caches (+ verify 12) | `python -B -X utf8 -m experiments.core.options.migrate --verify 12` |
| demand estimate | `python -B -X utf8 -m experiments.core.estimate` |
| P6 dev smoke (Game 1, no outcomes) | `python -B -X utf8 -m experiments.core.batch --queue experiments/modules/p6_breakdowns/dev_smoke.yaml --stop-after features --status <scratch>/status.md` |

## Outcome windows

Times are compared as integer microsecond ticks: `tick(tau) < tick(x) <= tick(tau) + tick(H)`, for tracking rows and the shot clock alike. A nominal 25 Hz deadline frame (for example `56.04 + 10 s`, stored as `66.04`) is inside the window, and anything 1 µs or more after the deadline is outside.
