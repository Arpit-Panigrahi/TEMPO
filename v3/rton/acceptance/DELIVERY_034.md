# Batch 03.4 Acceptance Individual Delivery (`v3/rton/acceptance/**`)

Synthetic `RTON-toy.1.1` only. Individual writer delivery; **NOT** final cross-module acceptance. No git mutations, deletions, downloads, network, installs, secrets, raw-match processing, servers, subagents, V2 suite, or final candidate-parity execution.

## Completed Gate Modules (Additive Versioned Files)

1. **Executable Policy Ledger & Raw Frozen Comparison (`gates_034.py`, `raw_034.py`, `primitive_034.py`, `run_acceptance_034.py`)**:
   - `gates_034.policy_cases()` and `run_policy(candidate)` verify exact candidate vs frozen oracle expectations for:
     - `broken_chain`, `zero_duration`, `reversed_duration`, `beyond_horizon`, `overlap` -> candidate `INVALID`, oracle `ValueError` (and with corrupt world `complete=False` or float `player_paths` -> candidate `UNKNOWN`, oracle `ValueError`).
     - `empty_plans` -> candidate `EMPTY`, oracle `ValueError`.
     - `negative`, `self_pass`, `unknown_actor` (with clean and corrupt worlds) and `duplicate_plans`, `duplicate_worlds`, `empty_worlds`, `bad_config`, `bad_schema` -> `ValueError` in both.
     - Strict ASCII rational grammar: rejects `'1_0'`, `'1 / 1'`, `'1\t0'`, `'nan'`, `'Infinity'`, `'-Infinity'`, `''`, `'\u0661'` (oracle `VALID` on `'\u0661'`), `'1/0'`, `True`, `False`, `1.0`, `Decimal('1')`; accepts `' 1 '`, `'+1'`, `'1.0'`, `'1/1'`, `'1e0'`, `'10e-1'`.
     - Corrupt/unsupported worlds (`complete=False`, piecewise velocity change, `1.0` path) -> `UNKNOWN`; Unicode digit path `'\u0661'` -> candidate `UNKNOWN`, oracle `VALID`.
     - Legacy oracle callback `UNKNOWN` bug (`callback_unknown_legacy_bug`) -> candidate `UNKNOWN`, oracle `INVALID`.
   - `raw_034.collect(candidate)` enumerates all 86 comparisons (`52` frozen = `15` primitives + `37` engine; `34` additional = `2` adversarial + `32` seeded networks) without stopping on disagreement. `run_acceptance_034.classify_raw` passes only if all 86 rows were enumerated and every error is strictly `malformed_plan_5` (`known_chain_case` matching exact frozen input + oracle `ValueError` + candidate `INVALID` + `broken_chain` policy check passing). `_loggable` keeps failure JSON strict even when buggy mocks return non-JSON objects.

2. **Provenance, Bounds & Minimizing Witness Gates (`gates_034.py`, `candidate_034.py`, `harness_v1_1.py`)**:
   - `gates_034.check_network` validates strict JSON, exact integer `pair_checks_used` / `pairs_checked` / `capped_pairs` (rejecting `bool`), `world_ids` / `world_order`, per-plan/per-world IDs, required `witness` when `E_status == 'VALID'` and `counterexample` when `R_status == 'INVALID'` (string ID in `world_statuses`, rejecting `bool`, negative, out-of-range, wrong ID, or `None`), `pairs` (`world_index` `int`, `world_id`, `plan_id`, `status`), and `first_action_bounds` (canonical key IDs, `plan_ids`, `E`/`R` certified-in & non-excluded coordinate sets/counts, `worldwise` bounds).
   - `candidate_034.network_cases()` covers both single-group (`canonical_one_pass_cap_{1,2,4,9}`) and multi-group (`multi_group_dedup_cap_{1,4,8,16}`) fixtures with 1-pass plans, collinear redundant knots in hold and flight, rational equivalents, distinct second-terminal coordinates, and pair caps.
   - `candidate_034.run_callbacks` verifies exception containment (`private callback detail` never leaked), missing/non-dict/non-string-key/float/malformed-rational evidence -> `UNKNOWN`, and Kleene conjunction in both orders (`INVALID` overrides `UNKNOWN`, before and after).
   - `harness_v1_1.check_minimum` recomputes exact piecewise-quadratic minima over `[a, b]` and accepts any exact minimizing witness `t in [a, b]` without earliest-root fiction.

3. **Quality Adapter Gate (`quality_034.py`)**:
   - Tests the stable `v3.rton.quality_gate.adapter` against an injected execution callable using >=8 `0.04s` valid frames (`prefix_cutoff_sec=0.28`, `evaluation_frame_index=7`):
     - Clean positive control (`admitted=True`, `complete=True`, `quality_ok=True`, `strict_json(result['world'])`, `assert_typed_equal` preventing `0 -> 0.0` float promotion, `execution == 'VALID'`).
     - Rejects `Decimal('0.32')`, `Decimal('0.28000000000000000001')`, `Fraction(7, 25) + Fraction(1, 10**20)`, gross spike (`500.0`), missing defender, invalid rational paths (`1.0`, `True`, `'1_0'`, `'1 / 2'`, `'nan'`, `'\u0661'`, `Decimal('1')`), false `complete`/`quality_ok` flags, `path_origin='inferred_from_measurements'`, `stale_flags`, batch duplicate IDs (`admit_toy_worlds`), unsliced future input, and verifies exact prefix isolation after `slice_observed_prefix`.

4. **Baseline Partition & Cap Gate (`baseline_034.py`)**:
   - Exercises `production_adapter.compare_production` against independent block expectations across `partition`, `latent`, `one_pass`, `boundary` (shared closed `t=3` contact), and `hidden` across 5 cap settings (`{}`, `max_pair_checks=1`, `max_pair_checks=0`, `max_block_checks=1`, `max_block_checks=0`) = 25 cases.
   - Asserts `latent` (`joint_E='INVALID'`, `relaxed_E='VALID'`), `partition` (`joint_E='INVALID'`, `relaxed_E='INVALID'` under Block 0 midhold containment, distinct from frozen edge split), `one_pass` (`joint_E='VALID'`, `relaxed_E='VALID'`), and agreement with `candidate.evaluate_network` whenever `max_block_checks` is unset and `max_pair_checks > 0`.

5. **Explicit One-Command Runner (`run_acceptance_034.py`)**:
   - Dormant unless invoked with `--enable-candidate --output <NEW_JSON_PATH>` (refuses overwrite with `'x'`).
   - Runs `preservation_pre`, `policy`, `raw` (86 rows), `provenance_networks`, `callbacks`, `quality`, `baseline`, `preservation_post`, and `raw_policy_classification`; checks pre/post source hashes for stability; rejects empty list gates (`bool(value)` required); returns nonzero exit code on unexpected failure without silent skips.

## Verification Commands, Outcomes, & Preservation

All pytest runs set `PYTEST_DISABLE_PLUGIN_AUTOLOAD=1`, `RTON_RUN_CANDIDATE_PARITY=0`, and used `python -B -m pytest -p no:cacheprovider --noconftest -o addopts= --basetemp=...`:
- Full acceptance tests (mock/independent/stable-adapter only):
  `python -B -m pytest -p no:cacheprovider --noconftest -o addopts= --basetemp=v3/rton/acceptance/evidence_034/tmp-final2-034 -v v3/rton/acceptance/test_gates_034.py v3/rton/acceptance/test_acceptance_v1_1.py v3/rton/acceptance/test_acceptance_spec.py`
  -> Exit `0`: **76 passed, 1 skipped** (`test_gates_034.py`: 56 passed; `test_acceptance_v1_1.py`: 12 passed; `test_acceptance_spec.py`: 8 passed, 1 skipped due to `RTON_RUN_CANDIDATE_PARITY=0` on the legacy parity gate). Log: `v3/rton/acceptance/evidence_034/final2_034.txt` (`.exit`).
- Zero-skip Batch 03.3 + 03.4 gate self-tests:
  `python -B -m pytest -p no:cacheprovider --noconftest -o addopts= --basetemp=v3/rton/acceptance/evidence_034/tmp-noskip-034 -v v3/rton/acceptance/test_gates_034.py v3/rton/acceptance/test_acceptance_v1_1.py`
  -> Exit `0`: **68 passed** (0 skipped). Log: `v3/rton/acceptance/evidence_034/noskip_034.txt` (`.exit`).
- Legacy oracle & preservation CLI:
  `python -B -m v3.rton.acceptance.run_acceptance --check-preservation --oracle-only`
  -> Exit `0`: `ORACLE_VALIDITY_GATE` `PASS` (15 primitives, 37 engine, 5 analytic, 2 adversarial, 32 seeded) and `PRESERVATION_GATE` `PASS` (6 oracle hashes, 274 protected hashes, 0 drift). Log: `v3/rton/acceptance/evidence_034/legacy_oracle_preservation.json` (`.exit`).
- Latest manifest & preservation verification (`MANIFEST_034.json`):
  - Verified 6 frozen `v3/rton/oracle/*` hashes, 274 `preflight_baseline_hashes.json` protected hashes, 6 `SHA256_acceptance.txt` hashes, 20 `evidence_033/post.json` hashes, 8 `quality_gate/MANIFEST_033.json`, 6 `kinematics/MANIFEST_033.json`, 43 `baselines/MANIFEST_034.json`, and 85 `integration/evidence_034/final-manifest.json` entries: **0 mismatches**.
  - HEAD verified: `45337adf42b6a40a453b9628059c8e3caf78fc55`. Coverage unavailable (not installed).

## Final Supervisor Command (Run Only After All Writers Freeze)

```powershell
python -B -m v3.rton.acceptance.run_acceptance_034 --enable-candidate --output v3/rton/acceptance/evidence_034/final_candidate_report.json
```

Stopped at individual `acceptance/**` delivery without running final candidate parity or claiming final acceptance.
