# Independent review of the shared research core

**Verdict: FAIL.** Hold the registered overnight batch until the outcome access, causal direction, cache locking and run identity findings are fixed and rechecked. Reviewed `0bc8e41` against `origin/feat/p6-defensive-breakdowns`. The review used the prior leakage findings in the P3b and P5 reviews and the registered P6 plan. The real-data reproductions did not compute or join evaluation labels. The tracking loader reread legacy pass tables as described below.

## Findings

| Severity | Location | Finding and concrete fix |
| --- | --- | --- |
| CRITICAL | `experiments/core/guards/devmode.py:54`, `experiments/core/guards/freeze.py:43`, `experiments/core/outcomes/labels.py:62` | A normal dev token correctly refuses evaluation IDs, but a caller can request registered access with an empty freeze manifest. I verified that the resulting token passes the evaluation-match check without loading evaluation outcomes. The public label helpers also accept raw inputs without an access check, and the join checks the tracking match without validating each moment's provenance. Require an approved, complete manifest tied to the runner and its exact match set. Validate provenance and apply the guard at every public outcome entry point. If the restriction must hold against arbitrary module code, run outcome computation in a separate process and deny feature and dev processes access to evaluation outcome data. |
| HIGH | `experiments/core/moments.py:147`, `experiments/core/moments.py:210`, `experiments/core/moments.py:234` | The first usable team-centroid observation in a period can occur after a candidate. It is then applied to that candidate's eligibility and features. A synthetic t=1 candidate was accepted with full tracking and returned `direction_unknown` on the prefix through t=1. Record the first valid inference row and withhold the direction until that row. Exercise the full prepare path with delayed direction evidence. |
| HIGH | `experiments/core/guards/isolation.py:40`, `experiments/core/guards/isolation.py:50`, `experiments/core/tracking.py:32`, `experiments/p3_pass_robustness/extract.py:60` | The checks detect eager indirect imports of an outcome-named module. Reproduced misses for a lazy import through a helper and an eager indirect import of a legacy pass loader. The tracking cache's hit path deserializes the legacy pass table for provider metadata and its extraction path builds that table. The ball-status cache miss calls a provider loader that also parses events. Move provider metadata into the tracking cache, use tracking-only readers for both cold and warm paths, and exercise real prepare, option, and feature entry points with event and pass file access denied. Add transitive import checks and regressions for both missed imports. |
| HIGH | `experiments/core/guards/freeze.py:18`, `experiments/core/guards/freeze.py:26`, `experiments/p5_pressing/freeze.py:17` | Ordinary same-mtime edits fail the Git diff check, but an edit marked skip-worktree passed in a temporary repository. The check covers listed files and the module directory while executable shared and legacy dependencies are outside its scope. Compare normalized working bytes directly with approved tree blobs, reject extra importable files including ignored ones, and bind the approved execution dependency tree and queue parameters. |
| HIGH | `experiments/core/options/keys.py:34`, `experiments/core/options/compute.py:24`, `experiments/core/batch/runner.py:127` | Match, row, and holder identify the frozen backend snapshot. Period is implicit in the row and attacking orientation is applied when counting features, outside option computation. The shared identity still omits the tracking revision and implementation revision as well as any custom backend inputs outside its settings. The 40-bit digest is used as the only config identity and can collide. For example, default-backend settings shaped as the custom backend envelope hash the same serialized input as that custom backend. Use a versioned cache namespace with a full digest of a uniform backend and settings envelope, backing input and implementation fingerprints, immutable settings, and a stored manifest validated on read. Verify legacy keys against their frozen input before importing them. |
| HIGH | `experiments/core/lock.py:43`, `experiments/core/lock.py:73`, `experiments/core/options/cache.py:83`, `experiments/core/options/cache.py:108` | A contender can see the file between exclusive creation and publication of the owner and treat it as stale. A stale-owner cleanup can race with a new owner. Different cache roots use different RTON locks, and killed parents can leave workers active after their lock becomes reclaimable. Cache writers can use `put` without locking and `ensure` computes its missing list before taking the lock from a potentially stale snapshot. Use a kernel-backed host lock and contain worker lifetimes, then refresh and recheck misses under lock. Use one serialization protocol for every cache writer, migration included. |
| HIGH | `experiments/core/batch/runner.py:54`, `experiments/core/batch/runner.py:103`, `experiments/core/batch/runner.py:193`, `experiments/core/batch/__main__.py:45` | Queue name and module freeze records do not identify the run. A toy batch resumed successfully after changing sample=4 to sample=1 under the same name and retained four feature rows per match. A changed match list can also reuse a completed evaluation and report. State is read before locking and reset writes outside the lock. Acquire the queue lock before loading or resetting state. Bind state and artifacts to immutable inputs including ordered matches, module IDs and params, code and data fingerprints. Reject changes or start a fresh generation. |
| MEDIUM | `experiments/core/outcomes/windows.py:13`, `experiments/core/outcomes/labels.py:89` | Tracking includes times up to `t+H+1e-9` while shots use the exact upper bound. A synthetic row 0.5 ns after the deadline entered the tracking window but an event at that time was excluded. Use one strict timestamp convention, preferably integer ticks at a documented resolution, and test both bounds for both data sources. |
| MEDIUM | `experiments/core/options/cache.py:52`, `experiments/core/options/cache.py:83`, `experiments/core/options/cache.py:97` | A torn tail is ignored, but the next append can attach to it. In a temporary cache, a successful put after a torn tail became a miss on reopen. Loaded duplicate keys also silently take the last value, and put updates memory before the append succeeds. Validate on load, reject conflicting and malformed interior records, repair a torn tail under lock, and publish in-memory records after the durable write succeeds. |
| MEDIUM | `experiments/core/batch/runner.py:55`, `experiments/core/batch/runner.py:217`, `experiments/core/batch/status.py:39` | The default status path is shared across queues, and a kill leaves a stale running state. A run with a worker override of 2 displayed 1 while its start log showed 2. No `results/batch_status.md` existed in the review checkout. Make status queue-specific, render effective workers, record and check PID and heartbeat, and distinguish blocked and stale runs from active work. |
| MEDIUM | `experiments/core/batch/runner.py:239`, `experiments/core/evaluation.py:41` | A full Game 1 dev run reaches evaluation after its permitted outcome join, then P6 and the template reject Game 1 in the evaluator. Add an outcome-only stop point or a diagnostics path for dev runs that cannot reach the registered evaluator. |
| LOW | `experiments/core/batch/runner.py:217`, `experiments/core/batch/runner.py:252` | The Windows power request is released on normal exit or a stage exception, and OS thread termination releases it when the process dies. Lock-acquisition failure is outside the `finally`, so an in-process caller can retain the request. Acquire it inside the protected scope and add a contention test. |
| LOW | `experiments/modules/p6_breakdowns/report.py:80` | The secondary pressing contrasts can print the bare phrase “adds value under this design.” The primary wording agrees with the plan, which says secondary contrasts are descriptive. Mark the secondary pressing contrasts explicitly descriptive in the generated report. |

## Verification

- **Migration.** Parsed all 2,193 raw source lines independently and grouped them by match, tracking row and holder under the frozen settings. All 292 duplicate keys had byte-identical canonical option JSON. The 1,901 resulting values matched the shared cache individually. There were zero malformed source rows and zero target mismatches. Timing and source provenance were excluded from the option payload comparison.
- **P6 bitwise check.** Ran `python -B -X utf8 -m experiments.modules.p6_breakdowns.regression --matches metrica_game_2 metrica_game_3 --workers 2`. Both matches had zero differences in possession, grid, eligible and sampled moments, and option tasks. Compared 400 B/D and 400 cached R moments per match plus 10 direct legacy B/D recomputations per match.
- **Causality and evaluation.** Possession commits in forward row order, lags use the selected historical rows' holders, and default snapshots use backward velocities. The registered sampler stratifies the eligible match grid with a fixed seed and uses tracking-derived fields. All 20 cached periods across the ten matches gave the same direction from the first row alone. LOMO fits scaling and logistic regression within the training fold. The bootstrap pairs per-moment log losses, resamples whole matches with moment weights, and uses 2,000 draws at seed 20261213. The P6 primary uses the exact registered sentences and requires the upper endpoint to be below zero. Reran P6 calibration in memory on Game 1 and reproduced the frozen JSON exactly, including 0.32 s dwell, 13.0 m displacement threshold and 1,936 eligible moments. The inherited P3b calibration defaults to Game 1 and retains the retrospective pass selection caveat from its review.
- **Batch and capacity.** Stage output replacement followed by a completion mark supports retry with unchanged inputs. The stale-state and concurrency findings above limit that guarantee. The laptop has 32 GiB installed and 31.44 GiB visible. A 14-process probe holding the two largest cached matches per worker used 3.88 GiB aggregate RSS and 3.56 GiB USS, with 5.22 GiB available at measurement. A separate 14-worker Game 1 run computed 14 frozen RTON option sets in 32.07 s. Peak aggregate worker RSS was 2.03 GiB, peak USS was 1.68 GiB, and system available RAM stayed at or above 7.15 GiB. Fourteen workers fit both sampled loads. The overnight peak with the largest tracking inputs, active solvers and the full batch parent combined remains unmeasured.
- **Branch constraints.** The requested protected-path diff was empty. The sole modified pre-existing file was `requirements.txt`, with one PyYAML line. No data, NPZ, SQLite or DB additions were found. The largest new blob across the eight commits was 14,967 bytes, and the HEAD tree had no blob over 50 MB. A credential-pattern scan of the added lines found no matches.

## Test reruns

Each suite ran separately with `python -B -X utf8 -m pytest`, without fail-fast.

| Suite | Result |
| --- | --- |
| `tests` | 106 passed on the full run with local fixtures, plus the pinned-viewer test passed on a targeted rerun using committed bytes |
| `v2/tests` | 157 passed, 2 known failures, 6 skipped |
| P3 | 29 passed |
| P3b | 32 passed |
| P5 | 40 passed |
| P6 | 59 passed |
| Core | 54 passed |
| Migrated P6 module | 9 passed |
| Template | 6 passed |
| 064 backend | 37 passed |

The initial `tests` run had 80 passes, 21 skips and 6 failures. Providing the existing local Metrica fixtures removed the fixture-related discrepancies. The full rerun then failed only the pinned-viewer check, which compares raw bytes. Windows checked out both the viewer and its license with CRLF. The targeted check passed when both files used their committed LF bytes. The checkout bytes were restored after the check.

The v2 failures were `test_idsse_oracle_detects_corruptions_and_cli_exits` and `test_cli_integrity_failure_nonzero`, as documented in the Phase A report.

## Re-review (2026-12-20)

**Verdict: FAIL.** Keep the registered overnight run on hold. The five fixes through `50dab86` improve the core, and the P6 feature regression and cache migration reproduce. The runner still opens outcome-bearing caches during planning, and the access check still accepts an unissued object. Cache writes and resume can also bind results to the wrong input generation.

### Status of the 13 original findings

| # | Original finding | Re-review status and regression evidence |
| --- | --- | --- |
| 1 | Outcome authorization and provenance | **Partial.** Empty manifest and foreign moment checks now reject, and raw helpers were made private. The adapted old tests reproduced empty-manifest authorization and entry into outcome computation with a foreign moment. New tests cover these paths. An unissued subclass still passed `require` in a synthetic probe without reading labels. The runner also issues registered access before it reaches outcomes. See findings below. |
| 2 | Direction inferred from future rows | **Fixed for candidate rows.** `direction_evidence` returns the evidence row, and eligibility withholds orientation until then. The named P6 test failed on old code at the missing evidence field. Its later assertions exercise earlier exclusions and eligibility after the evidence arrives. |
| 3 | Transitive imports and event isolation | **Partial.** The lazy and legacy-helper regression failed on the old static scanner. The new scanner and Game 1 stage subprocess cover direct prepare, options and features. The latter test needs the new harness API, and it skips the runner identity path and cold provider ingest. See findings below. |
| 4 | Committed-content freeze | **Partial.** The old skip-worktree test accepted edited bytes. New tests reject that case, ignored source and deleted tracked source. Runtime modules still load before freeze and the dependency list is incomplete. |
| 5 | Cache key completeness | **Partial.** The uniform full digest, immutable settings and cache manifest fix the old namespace collision. The adapted config-width test got 10 characters on old code. The new identity tests cover settings, revision and distinct input digests, but miss mutable inputs during computation and same-stat data edits. |
| 6 | Writer concurrency and RTON exclusion | **Partial.** Waiting `ensure` rechecks misses under lock. The adapted test recomputed two rows on old code and computes zero on new. The Windows subprocess test verifies live-holder refusal and lock release after exit. Its old failure at the retained lock file assertion does not exercise the old stale-owner race. Host-wide exclusion and reader visibility still have gaps. |
| 7 | Batch resume and reset | **Partial.** State loading and reset now happen inside the runner lock, and stored artifacts carry a manifest. Old code accepted changed queue params and returned an artifact with a changed manifest. Both new tests catch these cases. Refusing a changed run with `FreezeChanged` is sound. Use `--restart-module` for each module affected by a changed queue identity. Resume can still reject unchanged user inputs after the batch creates an event cache. |
| 8 | Strict outcome boundary | **Fixed on stored timestamps.** Both tracking and shots compare against the exact float deadline. The adapted test admitted the next representable time on the old tracking code. There is a clock representation issue for nominal frame deadlines, documented below. |
| 9 | Torn cache, malformed lines and duplicate conflicts | **Fixed.** Atomic replacement under a writer lock publishes disk contents before memory. The adapted old tests lost the post-tail append and accepted malformed interior JSON. Current tests also reject conflicting duplicate keys. |
| 10 | Status accuracy | **Mostly fixed.** The new test checks effective workers and another checks heartbeat refresh and dead PID detection via `--show-status`. The plain file remains a last snapshot after hard kill. Default filenames separate ordinary queue names, but distinct state roots sharing a queue name can still target the same file. |
| 11 | Game 1 evaluator crash | **Fixed.** A dev batch ends at outcomes and skips registered evaluation and reporting. The old toy-runner test created a report, which fails the new contract. |
| 12 | Keep-awake on lock failure | **Fixed.** The runner requests power only after taking its lock. The named contention test fails on old code at the unexpected power request. |
| 13 | Secondary decision wording | **Fixed.** The pressing report marks both registered secondary contrasts descriptive. The named report regression failed on old code at the wording assertion. |

### Remaining and new findings

| Severity | Location | Finding and concrete fix |
| --- | --- | --- |
| CRITICAL | `experiments/core/guards/devmode.py:107`, `experiments/core/guards/devmode.py:125`, `experiments/core/batch/runner.py:110` | `require` delegates to a virtual method on an `isinstance` check. An unissued subclass passed the check for an evaluation ID. Check exact issued identity and match centrally. Issue access only when entering the guarded outcome phase for an approved manifest, match set and effective parameters. The same-process private issuer is a convention. Enforce data access in a separate phase process if arbitrary module code must be unable to bypass it. |
| HIGH | `experiments/core/batch/contract.py:37`, `experiments/core/batch/identity.py:35`, `experiments/core/outcomes/events.py:25` | Planning and outcome-free runs hash pass and event cache bytes before feature execution. The new file audit rejected the default Game 1 identity hook on its pass-table open. On a cold event cache, identity records a missing file and the outcome stage creates it. A later resume can then reject the same run. Bind tracking and feature inputs separately. Establish outcome provenance from immutable source inputs inside the guarded phase, and test the actual runner with outcome reads denied and with a cache miss followed by restart. |
| HIGH | `experiments/core/batch/runner.py:231`, `experiments/core/batch/contract.py:67`, `experiments/core/guards/freeze.py:32`, `experiments/modules/p6_breakdowns/module.py:31` | Queue modules import and run their builders before freeze. The dependency list omits imported sources such as `v2/contracts`. The runner hashes arbitrary queue params but does not check them against the plan before allowing outcomes. For example, the P6 builder accepts a sample override and the P6 report suppresses publication later. Validate the manifest, resolved dependency closure and approved params before importing or executing registered code. |
| HIGH | `experiments/core/options/cache.py:115`, `experiments/core/options/cache.py:155`, `experiments/core/options/keys.py:100` | Work dispatch drops the expected tracking SHA, and publication recomputes the current SHA. In a scratch probe, replacing the source during work published the old result under the new checksum. A separate Windows probe replaced bytes in place and restored the mtime. Size, mtime, ctime and inode still matched, so the memoized checksum missed the changed bytes. Pin a verified immutable data snapshot, carry its digest through worker computation and publication, and reject a generation mismatch. Include the tracking decoder and declared backend dependencies in the implementation identity. |
| HIGH | `experiments/core/lock.py:96`, `experiments/core/options/cache.py:138`, `experiments/core/options/workers.py:54` | Kernel locking and Windows Job Object cleanup work within one data root. Two scratch data roots acquired separate RTON locks on this host, and public `ensure(lock=False)` still bypasses exclusion. In a parent-kill probe the workers disappeared within three seconds, but one PID still existed when a successor acquired the lock. Its execution state at acquisition was unverified. Use a host-global lock, hide the unlocked primitive, and verify worker quiescence before a successor may start. |
| MEDIUM | `experiments/core/ingest.py:42`, `experiments/core/tracking.py:117` | The final core NPZ is populated from tracking arrays and the status comes from tracking. Cold ingest still calls the full legacy extractor, which can parse events and materialize a pass table. BallStatus also accepts an equal-length file without proving it belongs to the same row timeline. Build caches with a tracking-only provider path and bind status to match and row timeline when importing it. |
| MEDIUM | `experiments/core/guards/isolation.py:174`, `experiments/core/tests/test_isolation.py:10` | A synthetic dotted helper import passed static isolation when its parent package initializer imported an outcome module. Python executes that initializer. Traverse package initializers and exercise the actual stages for every queued module so runtime coverage extends beyond the fixed import list and P6 smoke. |
| MEDIUM | `experiments/core/options/cache.py:89` | An existing cache reader kept returning a miss after another instance committed the key. Refresh on the committed generation or define the read view explicitly as a snapshot and refresh it at the feature boundary. |
| MEDIUM | `experiments/core/batch/heartbeat.py:8`, `requirements.txt:14` | The runner now requires undeclared `psutil` at import time. Simulating an install without it prevented the CLI from loading. Declare it or provide a platform-specific liveness fallback. |
| MEDIUM | `experiments/core/outcomes/windows.py:23` | For Game 2 sampled row 1400, adding 10 seconds gives `66.03999999999999`, while the nominal 25 Hz frame at the deadline is stored as `66.04`. This was the only window membership change among 3,600 evaluation moments at 5 and 10 seconds. Use exact source ticks or documented clock quantization for boundary comparisons. No evaluation labels were computed to measure the effect. |
| LOW | `experiments/core/batch/runner.py:58`, `experiments/core/batch/runner.py:146` | Queue name alone does not distinguish status files for distinct state roots. The ETA can retain misses filled by another process while waiting, and initial timing includes sleep-inflated historical samples. Include the state identity in the default status location, reconcile outstanding keys after the option lock, and exclude suspended timings from the ETA. |
| LOW | `experiments/modules/p6_breakdowns/report.py:157`, `experiments/modules/p6_breakdowns/analysis.py:68` | The report still calls the freeze values commit IDs after those values became blob IDs. Preserve and display the approved commit separately or label the hashes as blobs. |
| LOW | `experiments/core/tests/test_options.py:92` | The synthetic migration unit test passed with the laptop's data caches and failed with an empty data root. It stubs the solver but still requires the real Game 2 tracking checksum. Supply a tiny tracking fixture or inject a deterministic checksum for the unit test. |

### Verification and deviations

- **Resume policy.** Refuse-on-change is acceptable and avoids accidental artifact mixing. The remaining identity issue is a mutable event cache generated by the run itself, which the refusal policy cannot resolve.
- **Legacy import policy.** Retaining the P3 tracking dataclass and checking loader names plus file opens is reasonable for the tested feature subprocess. It does not establish a production runner boundary. Run the full outcome-free entry points under the same policy and keep pass/event extraction behind a guarded phase.
- **Direction and sampling.** P6 preparation returned zero `direction_unknown` exclusions in each of the nine evaluation matches and in Game 1. In all 20 periods, the first row provided direction evidence. There were 3,600 sampled evaluation moments and 400 sampled Game 1 moments. This exclusion did not change sampling on these inputs. A feed with delayed evidence has a coverage restriction on early moments and may also change stratum allocation.
- **Tracking-only load.** Independently checked imports into an empty core cache and warm rereads for Metrica Game 1 and IDSSE J03WMX with the file audit active. Both passed without forbidden file access. These checks used existing upstream tracking and BallStatus files. They establish the core-cache import path, while source-provider ingest and full runner planning have the gaps above.
- **Option re-key.** Independently parsed 2,193 legacy lines into 1,901 keys. All 292 duplicates agreed and every canonical payload matched the schema-2 target. The migration manifest records 25 of 25 solver recomputations matching. The re-review verified all stored values and the manifest, and did not rerun the 25 solves. The adapted migration test shows old code imported even when the recomputation stub disagreed. New code refuses before importing.
- **P6 bitwise.** Ran `python -B -X utf8 -m experiments.modules.p6_breakdowns.regression --matches metrica_game_2 metrica_game_3 --workers 2`. Zero differences. Each match contributed 400 B/D moments, 10 direct B/D recomputations and 400 R moments.
- **Old-code controls.** Used a detached `0bc8e41` worktree. Nine copied P6 and batch cases failed. Fifteen guard, boundary, cache and lock cases and four option and isolation cases failed after adapting old API names or signatures. Failures due to unavailable helpers or changed diagnostic fields establish an API difference only. Behavioral failures are identified in the status table.

### Re-review test reruns

Ran the suites separately with `python -B -X utf8 -m pytest`, without fail-fast. For the legacy `tests` suite, temporarily linked the existing local Metrica fixtures and used the committed LF bytes for the vendored viewer and license. Restored the checkout after the run.

| Suite | Result |
| --- | --- |
| Core | 78 passed |
| Migrated P6 module | 12 passed |
| Template | 6 passed |
| Legacy P6 | 59 passed |
| `tests` | 107 passed, including the timing test |
| `v2/tests` | 157 passed, 2 known failures, 6 skipped |

The v2 failures were the same output-path validation failures, `test_idsse_oracle_detects_corruptions_and_cli_exits` and `test_cli_integrity_failure_nonzero`.

## Re-review round 3 (2026-12-20)

**Verdict: FAIL.** Hold the overnight registered batch. The normal token check and tracking-only planning improved. The new test issuer still authorizes real evaluation loaders outside registration, and the post-outcome stage exposes outcome-selected cache membership to registered features.

Reviewed the branch through `c0164c3`, merged as `6679cfb`. I ran thirteen copied round-3 regressions in a detached `50dab86` worktree. They all failed. The table distinguishes failures that reproduced the old behavior from failures due to missing APIs. New gaps were checked by source inspection and scratch probes. No real evaluation outcomes were read by the access or post-option probes.

### Round-2 findings

| Finding | Status and regression evidence |
| --- | --- |
| Outcome access and lifecycle | **Partial.** Normal authorization now checks exact issued identity, and the runner issues access at the outcome boundary and revokes it on exit. The old regression accepted a copied authorization. The new test covers copies, subclasses and revocation. The test-mode issuer and caller-supplied registration still leave paths outside the intended boundary. |
| Planning leakage and outcome resume identity | **Partial.** The full audited Game 1 planning probe reproduces the forbidden pass-file open on old code and passes on the new path. Tracking identity no longer changes when the batch creates an event cache. Outcome digests are recorded but never used to validate completed outcome artifacts when resuming. |
| Pre-import freeze and approved parameters | **Partial.** The P6 parameter rejection and static dependency closure are implemented. The copied test could not import preflight on the baseline, and its new cases do not exercise parent-package execution or configuration reads. The exact planned match cohort is still unchecked. |
| Option input identity and write pinning | **Partial.** The old behavior published despite a changed input, and the new interrupted-compute test rejects that scenario. The new pin test detects a same-stat rewrite when called. The all-hit path never calls pin, and migration does not pin the bytes it verifies and publishes. |
| Host-wide lock and orphan workers | **Mostly fixed for the normal Windows runner.** Cross-root lock identity fails on the baseline, and the new live-holder and synthetic predecessor tests exercise the intended behavior. The public unlocked switch is gone. The test runs against the real production lock and can fail while another legitimate RTON job owns it. The synthetic ledger test does not itself reproduce a killed Windows worker pool. |
| Cold ingest and BallStatus provenance | **Partial.** Bound status rejects a wrong timeline. The copied test fails on old code because the writer API is absent. Legacy files are still accepted by length and then stamped with the current timeline, which cannot prove they came from that timeline. Fresh provider ingest still parses events. |
| Package initializer isolation | **Partial.** The baseline missed the initializer and the new transitive test catches it. Runtime coverage still depends on a fixed module list and stage-specific probes. The normal runner does not exercise each approved module under that audit. |
| Stale cache readers | **Fixed for ordinary atomic writes.** The old reader missed the subsequently committed key. The current reader refreshes on file replacement and the regression tests that behavior. |
| Undeclared psutil dependency | **Fixed.** The dependency is declared, and the new liveness regression checks live and exited PIDs with psutil unavailable. The baseline lacks the fallback API and imports psutil unconditionally. |
| Nominal clock boundary | **Fixed.** Tracking and event windows now use integer microseconds, retaining the nominal deadline frame while excluding timestamps at least one tick later. The updated test failed on old code because that frame dropped out of the tracking window. |
| Status namespace and option ETA | **Partial.** Explicit custom state roots get distinct paths, and the runner filters timings over the suspension cutoff and reconciles option-stage progress. The baseline lacks the new filename helper. The new test checks the helper and cutoff constant without verifying end-to-end ETA reconciliation. Distinct cache roots using their default state directories can still share the same status filename. |
| P6 report provenance wording | **Fixed for the normal registered path.** The renderer labels content hashes as blobs and separately shows the commit. Its focused test passes. The baseline lacks the new renderer helper. |
| Migration test requires local tracking | **Fixed.** The unit test injects a checksum. The round-2 empty-data run failed on missing real Game 2 tracking. |

### New and remaining findings

| Grade | Location | Finding and fix |
| --- | --- | --- |
| CRITICAL | `experiments/core/guards/devmode.py:164`, `experiments/core/outcomes/events.py:29`, `experiments/core/tests/test_p8_additions.py:137` | The pytest check is based on import presence and caller-controlled environment. In plain Python I exercised the guarded evaluation pass loader with a mocked read. The existing negative subprocess never imports pytest, and the positive test explicitly accepts a real evaluation ID. Remove the issuer from the production module or make the test access synthetic-only and deny that mode at every real data entry point. Test the case where pytest is imported outside a running test and the case where a real loader is called inside a running test. |
| HIGH | `experiments/core/batch/runner.py:213`, `experiments/core/batch/runner.py:225`, `experiments/core/batch/runner.py:254` | Post-outcome demand writes to the same cache object passed to feature code, and the same evaluation callback receives feature rows and post-option data. A scratch runner let a second module's feature callback detect an outcome-selected key from the first module without declaring a demand for that key. It can also happen across runs because the cache persists. Use a separate post-outcome namespace, pass features a read-only view of their predeclared demand, and pass post options only to a separate exploratory evaluator. Test cross-module and restart isolation. |
| HIGH | `experiments/core/guards/devmode.py:142`, `experiments/core/batch/registration.py:52`, `experiments/core/batch/registration.py:119`, `experiments/modules/_template/registration.json:3` | Registered access accepts a caller-supplied object's `recheck()`. The normal preflight also uses `find_spec`, which can execute parent initializers before validation, and does not check an approved match cohort. The template still omits the frozen P3b option settings it reads. Require the exact runner-owned registration, resolve source paths without executing parents, and freeze explicit configuration inputs and allowed matches. |
| HIGH | `experiments/core/batch/runner.py:205`, `experiments/core/batch/runner.py:250`, `experiments/core/outcomes/labels.py:149` | On resume the runner skips already-marked outcomes without validating the event/pass identities stored with them. A source change between matches can mix old and new labels. Pin or hash the exact consumed input bytes during the guarded phase, and validate completed outcome artifacts before using them alongside new ones. |
| HIGH | `experiments/core/options/cache.py:105`, `experiments/core/options/cache.py:178`, `experiments/core/options/keys.py:103`, `experiments/core/options/migrate.py:87` | A cached option survived an in-place Windows rewrite with restored mtime. All-hit `ensure` returned zero work and `get` served the old option. A separate synthetic migration verified the old input and then published under a new checksum after source replacement. Verify the current bytes once at run binding, use that immutable generation for feature and outcome reads, and carry the pinned digest from legacy verification through every import write. |
| HIGH | `experiments/core/options/compute.py:28`, `experiments/core/options/compute.py:70` | Pinned worker tracking remains in the global override map after computation, bypassing normal refresh and the bounded LRU, including in the parent if using one worker. The nine cached evaluation datasets sum to about 0.85 GiB of uncompressed arrays. If all 14 workers touch all matches, retained arrays alone could approach 11.9 GiB. This is an upper estimate, but it exceeds the available headroom in the earlier probes. Pass the pinned object directly, bound retention, and rerun the memory probe. |
| MEDIUM | `experiments/core/tracking.py:139`, `experiments/core/tests/test_rereview.py:183` | The wrong-timeline test only covers metadata written by the new writer. Legacy same-length status is accepted and stamped without verifying its provider row order. Verify the legacy timeline once against source before binding or require a provider-derived status artifact for registered runs. |
| MEDIUM | `experiments/core/outcomes/labels.py:192`, `experiments/core/outcomes/labels.py:216` | `join_at` coerces row inputs before validating, so fractional rows can silently become a different start. A synthetic row of `-1` returned `direction_unknown` without the promised `regain_row` field. Tracking provenance can also be skipped when every start is unknown. Validate all input rows and provenance up front, and return explicit null event rows and structured exclusions consistently. |
| MEDIUM | `experiments/core/evaluation.py:102` | `min_events([1, 0, NaN, 2, None], 2)` reported four observations but counted only two in the classes. A pooled count also cannot guarantee that every held-out training fold contains both classes. Normalize missing values, validate binary labels and integer thresholds, and document or test fold support separately. |
| MEDIUM | `experiments/core/options/cache.py:106`, `experiments/core/options/cache.py:119` | Refreshing on each distinct miss repeatedly parses the same match file. A scratch check with 750 missing keys against a roughly 1 MB cache performed 750 scans and took 68 seconds under laptop load. Refresh once per match and digest, or use the committed file generation to decide when another read is needed. |
| LOW | `experiments/core/batch/runner.py:56`, `experiments/core/tests/test_rereview.py:114` | Default status names still collide across cache roots with the same queue name. The new lock regression competes with live runs for the real lock. Use the state identity in status naming and an isolated lock namespace in the test while preserving the cross-root assertion. |

### Five additions and the open design choices

- **Post-outcome stage.** The normal runner orders this after guarded outcomes. Its dev path retains Game 1 access, and plan-only and feature stops skip it. The outcome-selected cache and evaluation channels above violate feature isolation.
- **`join_at`.** The normal guard precedes label computation and the same-window synthetic comparison passes on valid starts. The test issuer bypass and invalid-start handling remain open.
- **Census.** `sample_size=None` emits the eligible moments in stream order. The explicit sample path is preserved. The synthetic test checks order and count, and the P6 spot check exercises the existing sampled path.
- **`min_events`.** The underpowered wording is appropriately conservative for clean binary outcomes. The input and fold cases above need coverage.
- **Test-only access.** Unacceptable for the overnight release while it can authorize real evaluation I/O.
- **Separate cold ingest.** Acceptable as controlled provisioning for the overnight run if the required tracking and verified status artifacts are prepared beforehand and the runner fails closed on a miss. The provisioning command itself remains event-aware.
- **In-process guard convention.** Acceptable for vetted code under operator control as an accidental-misuse guard. It cannot substitute for blocking real I/O from test mode, preflight and feature phases.
- **P3 extract import.** Acceptable for the shared tracking dataclass with reviewed transitive imports, loader-name checks and stage-level file-open tests. The import exception does not grant permission to read pass files during feature work.

### Reproduction

- **P6 bitwise.** Game 2 and Game 3 each reproduced 400 B/D and 400 R moments and 10 direct legacy B/D recomputations, with zero differences. Ran `python -B -X utf8 -m experiments.modules.p6_breakdowns.regression --matches metrica_game_2 metrica_game_3 --workers 2`.
- **Re-keyed data.** Compared all 1,901 legacy option payloads against the active schema-2 cache. All matched. The migration manifest records 25 of 25 checks. I did not rerun those solver checks.
- **Preflight and clean-data checks.** P6 and template both passed preflight and recheck on the merged tree. The migration unit test also passed with an empty data root. This does not cover the unlisted template settings read.

### Test reruns

Ran the suites with `python -B -X utf8 -m pytest`, without fail-fast.

| Suite | Result |
| --- | --- |
| Core | 101 passed on the full rerun with an isolated `LOCALAPPDATA` inherited by both lock-test processes. The initial run had 100 passes and one cross-root lock test blocked by a live P7 smoke. The single case also passed separately in isolation. |
| Migrated P6 module | 12 passed |
| Template | 6 passed |
| Legacy P6 | 59 passed |
| `tests` | 105 passed in the full fixture-backed run. Two timing assertions failed. The scenario API timing test passed on a focused rerun. The workstation endpoint latency check still exceeded its 150 ms budget on that rerun. |
| `v2/tests` | 157 passed, 2 known failures, 6 skipped |

For the legacy suite I temporarily linked the local Metrica fixtures and supplied the committed LF viewer and license bytes. The checkout was restored after verification. The timing failures were `test_scenario_api_reactive_policy_comparison_and_runtime` and `test_cpu_endpoint_latency_budget`.

The v2 failures were the same output-path validation failures, `test_idsse_oracle_detects_corruptions_and_cli_exits` and `test_cli_integrity_failure_nonzero`.

## Re-review round 4 (2026-12-21)

**Verdict: FAIL. The core is not cleared for the registered overnight run.** The original guarded-loader and scoped-cache probes now fail closed through their intended APIs. On this laptop all seven IDSSE BallStatus artifacts fail the new registered preflight, and the documented ingest path reuses those same artifacts. The review also reproduced cross-module mutation through the scoped view and outcome-selected filesystem visibility from a feature callback.

Reviewed `fb1aaa8`, `3614163` and `04f8cbd`, merged as `5fb9f44`.

### Probe results

- **Test authorization.** Repeated the plain-Python probe with pytest and its runner imported, both environment checks set and the legacy pass loader mocked. The public real loader raised before touching the mock. The suite also checks denial of real joins and loaders from a running test with a test token. No real evaluation outcomes were read by these probes.
- **Post-option visibility.** An unplanned key produced the same permission error before and after a synthetic post-cache write. Direct pre-cache lookup still missed. The unplanned check branches before the backing getter, so it performs no cache lookup whose timing or exception could indicate hit or miss. This was a control-flow and exception check. I did not establish a statistical latency bound.
- **Aliasing and filesystem.** A feature callback using its scoped view was denied the key but could still list the synthetic post-cache JSONL. A scratch Windows junction pointing `options_post` at `options` made both namespaces resolve to the same directory, and the ordinary cache served the synthetic post key. The scoped view also returns the same mutable nested option object to multiple consumers and retains a bound backing-cache method.
- **Ordering.** Exercised the registered runner loop with three synthetic modules named P6, P7 and P8. Each options/features pair ran in order before any outcome or post stage. The existing two-module test also checks a resumed run with persisted post files. The merged tree's overnight queue includes only P6. P7 and P8 are on separate refs, and the fetched P8 tip `ff00dab` lacks `registration.json`, so this does not establish a real registered three-module run.

### Status of prior findings

| Finding | Round 4 status |
| --- | --- |
| Outcome authorization, token forgery and lifetime | **Fixed on the guarded API.** Exact issued identity and revocation still hold. The test-only path cannot authorize the real loaders or real tracking join. |
| Pre-import freeze, approved config and cohort | **Fixed for normal registration.** Preflight uses path resolution without importing parents, the issued registration binds matches and params, and the template now lists the inherited P3b config. Direct Git blob checks still cover hidden worktree edits and ignored source. |
| Direction look-ahead, lags and sampling | **Fixed on the registered path.** Direction remains unavailable until its evidence row, and census preserves the eligible stream order. The two-match P6 spot check covers the sampled path. |
| Transitive isolation, loader-name checks and planning | **Partial.** Static initializer traversal and the audited tracking-only planning path remain in place. Normal runner phases still share a process and filesystem with legacy loaders and cached outcomes. The P3 dataclass import exception is reasonable only with that limitation understood. |
| Cold ingest and BallStatus timeline | **Partial and operationally blocked.** Bound files validate their timeline and registered preflight formally rejects the legacy artifacts. Fresh ingest still invokes the legacy extractor, and the documented recovery cannot replace an existing legacy status file. |
| Strict outcome window and Game 1 evaluator | **Fixed.** Integer microseconds preserve the inclusive deadline, and dev mode ends without registered evaluation. |
| `join_at` validation and event rows | **Fixed for start validation.** Fractional, negative and boolean rows are rejected, provenance is checked even when every direction is unknown, and unknown starts return explicit null rows. Event-input provenance remains incomplete. |
| `min_events` | **Fixed for the stated pooled check.** Missing values and invalid labels are handled, the integer threshold is validated, and the evaluator remains responsible for fold support. |
| Shared cache keys, write pinning, migration and worker retention | **Mostly fixed for default RTON.** All-hit ensure verifies bytes, work pins the expected input, migration publishes under the verified digest, and worker overrides are restored. The feature read path still has a stale-hit gap. Custom backend identity still hashes only the defining module unless the caller supplies an implementation revision that includes its dependencies (`experiments/core/options/keys.py:76`). |
| Cache reader freshness, torn writes, and per-miss performance | **Fixed for supported atomic writes.** Generation-based refresh avoids repeated whole-file scans for repeated misses. Torn-tail and malformed or conflicting record handling remains covered. Returned values still alias mutable cache entries. |
| Post-outcome cache and registered feature isolation | **Partial.** Logical roots, planned-key checks, all-features-first scheduling, and separate exploratory evaluation close the original API path. Shared filesystem visibility, root aliasing, and mutable scoped values remain. |
| Host lock, worker shutdown and keep-awake | **Fixed for the single-user Windows run.** Cross-root kernel serialization and predecessor checks remain covered. The suite uses a scratch Windows lock directory. Normal power cleanup and contention handling remain covered. |
| Queue identity, reset, resume and outcome-input drift | **Partial.** State and reset remain locked. Plain `join` stores input digests and the runner now validates them before metrics. The validator misses the standard event-bearing `join_at` shape, and it runs after filling missing outcomes. |
| Status namespace, ETA and liveness | **Mostly fixed.** Automatic status names distinguish separate cache and state roots, suspended timings are filtered, and the psutil dependency and fallback remain covered. The raw status file is still a snapshot after a hard kill. |
| Report provenance and wording | **Fixed for ordinary runs.** Blobs and commit IDs are labeled separately, and secondary pressing wording remains explicitly descriptive. |
| Migration test requires local tracking | **Fixed.** The migration fixture uses an injected checksum. |

### New or remaining findings

| Grade | Location | Finding and fix |
| --- | --- | --- |
| HIGH | `experiments/core/ingest.py:24`, `experiments/core/tracking.py:178`, `experiments/core/batch/runner.py:337` | All seven local IDSSE status NPZs have `p6_legacy_length_checked` provenance. The registered preflight refused them. The prescribed ingest command returns the existing status before the provider path, so retrying it cannot provision the required replacement. Add an explicit tracking-only upgrade from provider positions, verify the timeline, and atomically write status with provider provenance. |
| HIGH | `experiments/core/options/cache.py:125`, `experiments/core/options/cache.py:251`, `experiments/core/batch/runner.py:222` | Scoped lookups return mutable nested backing data. A mutation through one module's planned lookup changed the value seen by another, while disk still held the original. The bound getter also exposes the unscoped cache. Pass detached, deeply immutable planned values and avoid retaining the backing cache on the handoff object. |
| HIGH | `experiments/core/batch/runner.py:222`, `experiments/core/batch/runner.py:234`, `experiments/core/guards/isolation.py:225` | Outcome-selected files remain visible from a feature callback, including on a later run. A Windows junction can also make the two logical roots share the same physical files. Reject aliased roots and enforce feature-phase filesystem permissions so post files, artifacts, and logs are inaccessible to the feature process. The in-process convention alone cannot support the requested hard boundary. |
| HIGH | `experiments/core/outcomes/labels.py:218`, `experiments/core/outcomes/labels.py:233`, `experiments/core/batch/runner.py:247` | Shot-enabled `join_at` stores event hashes per team. The runner validates only a top-level map, so resume skips that provenance. The two teams can also read different snapshots. Compute both teams from one guarded input snapshot and store a single match-level digest. Real `join` calls supplying both events and offsets should also carry provenance or be restricted to fixtures. |
| MEDIUM | `experiments/core/batch/runner.py:359` | Resume fills missing outcome artifacts before checking previously completed artifacts. It blocks before evaluation on recognized drift but can already have written labels from the new generation. Validate completed inputs in the guarded phase before filling gaps and check again before evaluation. |
| MEDIUM | `experiments/core/options/cache.py:113`, `experiments/core/options/cache.py:144`, `experiments/core/batch/runner.py:219` | Direct reads still serve a stale result after a same-size tracking rewrite with restored mtime. Verified input checks on ensure do not cover this read, particularly when resume has already marked options done. Bind and verify an immutable tracking generation at feature stage entry and use it for both tracking and scoped options. |
| LOW | `experiments/core/guards/devmode.py:183`, `experiments/core/tests/test_round3.py:71` | Plain Python can still satisfy the synthetic issuer's pytest import and environment checks. Real I/O was denied, but the claim that issuance requires a running test overstates the check. Document it as a synthetic test convenience or move issuance into a pytest fixture. Keep the real-data denial regardless. |

### Verification

- Independently compared all 1,901 legacy P6 option payloads against the active new cache. All matched, and the 292 source duplicates agreed. The migration manifest records 25 of 25 recomputations. Those solver checks were not rerun in this review.
- P6 Game 2 and Game 3 reproduced with zero differences, covering 800 B/D and 800 R moments in total plus 10 direct legacy B/D recomputations per match. Ran the regression with one worker.
- The provider-status gate refused all seven local IDSSE inputs. Calling the status provisioning function for each returned `cached` without contacting the mocked provider.

Ran the suites sequentially with `python -B -X utf8 -m pytest` and without fail-fast. The core lock test used an isolated Windows lock directory.

| Suite | Result |
| --- | --- |
| Core | 118 passed |
| Migrated P6 module | 12 passed |
| Template | 6 passed |
| Legacy P6 | 59 passed |
| `tests` | 107 passed, including both timing checks |
| `v2/tests` | 157 passed, 2 known failures, 6 skipped |

The v2 failures were the same output-path checks, `test_idsse_oracle_detects_corruptions_and_cli_exits` and `test_cli_integrity_failure_nonzero`.

For `tests`, I temporarily linked the existing Metrica fixtures and used the committed LF bytes for the vendored viewer and license. The fixture link and checkout bytes were restored afterwards.

## Re-review round 5 (2026-12-21)

**Verdict: PASS-WITH-FIXES. The core is cleared for the registered overnight run under the stated single-run conditions.** Use the approved module and queue revisions on this laptop with the tracking, status, event and pass inputs left untouched. The remaining findings are follow-ups for broader use. This is a core clearance.

Reviewed `53cba25`, `bc84e46` and `05c0aa9`, merged as `a4862ac`. No real evaluation outcomes were loaded by the review probes.

### Round-4 fixes and probe reruns

| Topic | Result |
| --- | --- |
| IDSSE BallStatus | **Verified locally.** The registered gate accepted all seven active artifacts. Each `ball_in_play` array was byte-identical to the archived legacy array. The active payload hashes matched the arrays. I independently hashed all 14 provider positions and match-information files, and those hashes matched the stored provenance and the source manifest. The entire NPZ files differ because the active artifacts include new provenance metadata. The new status-only path uses the provider positions and match information and replaces a legacy artifact. Normal cold ingest still calls the legacy extractor, outside the batch. |
| Real-loader probe | **Refused.** Plain Python could still issue a synthetic test token when given the pytest imports and environment markers. The guarded real pass loader rejected that token before reaching a mocked reader. Core tests also exercise real event and tracking denial. |
| Scoped reads and aliasing | **Original probes refused.** An unplanned key gave the same denial with and without the synthetic post key on disk. Mutating a nested result did not affect later reads or the backing cache. A Windows junction between namespaces was rejected. |
| Feature callback filesystem | **Original probes refused.** In the real runner feature hook with synthetic state, opening and listing a synthetic post-cache file raised. Scratch checks also confirmed scandir and glob denial. The callback could still query whether a known filename existed. See the remaining finding below. |
| Module order | **Verified with three synthetic modules.** P6, P7 and P8 completed options and features in queue order before the first outcomes stage. A P6 source preflight and recheck passed for all nine matches. The merged core checkout still contains only P6 in its overnight queue. I did not independently reproduce the reported integrated estimate of 6,791 option sets, 1,458 post-outcome sets and 5.9 hours. Plan-only verifies preparation and demand and does not exercise registered outcomes or evaluation. |
| `join_at` and resume | **Fixed for the built-in guarded path.** Both teams share one event snapshot and match-level digest. The runner collects nonempty digests at match level and within teams, validates completed artifacts before filling gaps, and validates again before evaluation. The focused tests cover one snapshot and rejection of a stale nested digest. |

### Deviations

1. **Feature-stage entry check without pinning through the stage. Acceptable for this run.** The runner verifies tracking digests for planned option keys before handing feature code detached option values. A match with no planned keys, such as P8's predictive stage, has no extra digest check here and relies on the earlier tracking identity. Callbacks still load tracking from the live cache. A rewrite could mix generations, so this judgment depends on the stipulated single-run, no-writer setup. Pin stage tracking and option reads to the same generation before supporting concurrent ingest or mutable inputs.
2. **Outcome digests in the artifacts instead of run identity. Acceptable for this run.** The outcome-agnostic planning path can stay free of event and pass reads. Guarded resume revalidates completed outcome artifacts before creating missing ones and before classification or reporting uses them. This also permits the first guarded join to create an event cache without invalidating the tracking-based run identity. Keep the inputs stable for the duration of outcome calculation and evaluation.

### Remaining findings

| Grade | Location | Finding |
| --- | --- | --- |
| LOW for the approved single-user run | `experiments/core/guards/fsdeny.py:19`, `experiments/core/batch/runner.py:228` | The audit hook covers the tested opens and directory enumeration, but an actual feature callback distinguished a missing from a present synthetic post-cache filename through `Path.exists()`. This is outcome-dependent metadata for a caller that already knows the path. The reviewed P6, P7 and P8 feature entry points do not use it. Document that the audit is an accidental-use guard and isolate the phase's filesystem before accepting untrusted callbacks or promising metadata denial. |
| LOW for the verified local artifacts | `experiments/core/tracking.py:168`, `experiments/core/tracking.py:178` | Preflight checks the provider source tag. The recorded payload and provider-file digests are written by ingest but are not independently rechecked at this gate. The seven existing files were checked in this review. Verify the stored digest and manifest at preflight if the status cache can be copied or edited between provisioning and registration. |

### Verification

- The full core suite passed **127 tests** after the probe fix. Ran `python -B -X utf8 -m pytest experiments/core/tests -q -p no:cacheprovider --tb=short` with an isolated Windows lock directory.
- The one-worker P6 regression reproduced Game 2 and Game 3 bitwise with zero differences across 800 B/D moments and 800 R moments. Each match also included 10 direct legacy B/D recomputations.
