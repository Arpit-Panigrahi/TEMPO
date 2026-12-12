# TEMPO Batch 03.1 / R05 — Independent Acceptance Preparation & Runbook (RTON-toy.1)

**Scope & Status:** Preparation-only acceptance harness, frozen-oracle audit, and preservation baseline under exclusive ownership `v3/rton/acceptance/**`. Concurrent writers (`v3/rton/physics`, `v3/rton/kinematics`, `v3/rton/engine`, `v3/rton/integration`) were active during preparation; **no final cross-module acceptance or GO/NO-GO approval is issued here.**

---

## 1. Preflight & Preservation Baseline

- **HEAD:** `45337adf42b6a40a453b9628059c8e3caf78fc55` (workspace dirty from prior V2/V3 work; no git mutations performed).
- **V2-003P-R1 Authoritative Manifest Verification** (comparing `v2/experiments/reports/v2_003p/preflight_20261203T060921064512Z.json`, `v2/experiments/reports/v2_003p_r1/run1/preservation_post_600s.json`, `final_freeze.json`, `prior_backend_inventory_check.json`):
  - **5,451** combined manifest entries (`5,443` checked `<= 20 MiB`: **5,443 matched**, **0 mismatched**, **0 missing**; **8** files `> 20 MiB` skipped without full re-hashing: `DFL_04_03_positions_raw_observed_DFL-COM-000001_DFL-MAT-J03WMX.xml`, the two `data/metrica/*.csv` tracking files, four `v2/experiments/reports/v2_001{c,e_r1}/cache/*/arrays.npz` caches, and `v2/experiments/reports/v2_002c/metrica_passing_candidates.jsonl`).
- **Protected Tracked & Legacy Baseline (`v3/rton/acceptance/preflight_baseline_hashes.json`):**
  - **6** frozen `v3/rton/oracle/*` files hashed.
  - **274** protected tracked & legacy files (`git ls-files`, `v2/{api,data,features,research,tests,web}`, `docs`, `src`, `app`, `tests`, `scripts`, excluding `.env*`, caches, `>20 MiB`, and unowned concurrent writers) hashed.
- **Uncovered Paths (no whole-repo byte claim from `git status` alone):**
  - Top-level uncovered non-writer counts recorded in `preflight_baseline_hashes.json`: `(root)` 4, `.agent` 52, `.agents` 334, `.claude` 863, `.gemini` 53, `.impeccable` 1, `data` 3, `outputs` 1, `references` 8, `scratch` 9, `v2` 2,676 (primarily `v2/experiments/reports/v2_001e_review/003p_*` and `v2/experiments/reports/v2_003p_r1/**` + R1 additions), plus active concurrent writer namespaces `v3/rton/{physics,kinematics,engine,integration}`.

---

## 2. Frozen Oracle Audit Findings

### 2.1 SHA-256 Verification
All 6 files in `v3/rton/oracle/` remain frozen and verified:
- `fixtures.py`: `fb17d61f051abf50d591bf3cbe2f7416bee987b04600955bf765149fbe2d7a5e` (31,409 bytes)
- `geometry.py`: `cf69dd610c7711945a5f3a5832d86d9e1cf20b499e06e34e4511f9362154a8c6` (7,705 bytes)
- `integration_spec.py`: `6507e2630af55401723c7692ae787e2ca7dbacaca4974d362bc0066b6b8fed00` (15,773 bytes)
- `rational.py`: `3c84c19ba0d5666b93ba406a7ac03b9c4967eac5f7d834de14a70102b73a47a4` (7,344 bytes)
- `reference.py`: `5517bfba4a812340bc7eecd6496657c8924b9ec563f64c9f2c09d1d2fd0e139a` (42,121 bytes — confirms Batch03 activity hash; final handoff had a typo)
- `test_oracle.py`: `18409a3cda46b56c955327a1536606a9f5c4fde8c45ac8c943a2e5b54c01265a` (22,434 bytes)

### 2.2 Frozen Oracle Verification Runs
- `python -B -m v3.rton.oracle.integration_spec` -> exit `0` (`primitives: 15 passed`, `engine: 37 passed`).
- `python -B -m pytest -p no:cacheprovider --noconftest -o addopts= --basetemp=v3/rton/acceptance/.pytest_tmp_oracle -v v3/rton/oracle/test_oracle.py` -> exit `0` (**20 passed** in 0.27s).

### 2.3 Gaps & Subtle Findings (Oracle Preserved Frozen)
1. **`integration_spec.py` Network Comparison Gap (IMPORTANT):**
   - `verify_engine_against_oracle` (`check_net`, lines 307–319) checks ONLY `act["per_plan"][pid]` for `(E_status, R_status)`.
   - It does **not** verify `world_ids` / `world_order`, per-`(plan_id, world_id)` pair outcomes, `pair_checks_used` / `capped_pairs`, `first_action_bounds` canonical key grouping, exact second-terminal-coordinate sets (`E`/`R` certified and non-excluded), or `worldwise` bounds.
   - It also hardcodes `oracle.reference` dict keys (`per_plan`, `E_status`, `R_status`) rather than `v3/rton/engine/DELIVERY.md` schema (`plans`, `E`, `R`, `pairs`, `endpoint_bounds`, `pairs_checked`, `world_order`), which would trigger a `KeyError` (schema mismatch, not math disagreement) if run directly without an adapter.
   - **Mitigation in `v3/rton/acceptance/harness.py`:** `adapt_network_output` + `compare_network_semantics` separate `SchemaMismatchError` from `MathDisagreementError` and check all plan IDs, world IDs, pair outcomes, canonical first-action keys, coordinate sets, worldwise bounds, and monotonicity invariants.
2. **`reference.py` Injected-Callback `UNKNOWN` Handling Note:**
   - In `_evaluate_execution_parsed` (lines 624–683), any injected `flight_check`/`control_check` returning `status != "VALID"` is treated as `STATUS_INVALID` and stores the first non-`VALID` result. Built-in oracle checks never return `UNKNOWN` (worlds are pre-validated in `_validate_and_parse_world`), so frozen oracle standalone behavior is unaffected. However, candidate `sequence.evaluate_execution` MUST follow Kleene 3-valued conjunction (`UNKNOWN AND INVALID -> INVALID`; `UNKNOWN AND VALID -> UNKNOWN`), which is enforced in `harness.run_candidate_parity_gate` and `analytic_cases.independent_evaluate_execution`.
3. **`integration_spec.py` Primitive & Execution Checks:**
   - Checks `status` only, not `per_opponent` `min_dist_sq` / `argmin_t` / `closed_contact` or `verify_contact_witness_and_minimum`. `harness.run_candidate_parity_gate` checks exact per-opponent values and witness consistency.

---

## 3. Quality Adapter & Baseline Comparison Plan

### 3.1 Quality Adapter (`v3.rton.kinematics.quality` -> `v3.rton.engine.sequence`)
- **Boundary:** Float-space kinematics diagnostics (`PrefixKinematicsQualityTracker`, `assess_toy_world_flags`) emit ONLY `complete: bool` and `quality_ok: bool` (plus diagnostic metadata).
- **Hard Non-Leakage Rules Enforced by `run_acceptance.py` (`run_quality_adapter_gate`):**
  1. **No `float -> Fraction` promotion:** Quality adapter must never emit certified rational `player_paths`.
  2. **Prefix causality (no lookahead):** Appending a spike at frame `k+1` must not alter `complete`/`quality_ok` at frame `k`.
  3. **No defender dropping:** Missing roster player sets `complete=False` (`UNKNOWN`), never silently omitting an opponent.
  4. **No calibrated error radius:** Spikes set `quality_ok=False` (`UNKNOWN`), never inflating `contact_radius`.

### 3.2 Baseline Comparison Plan
- **Coupled Single-World vs Independent-Edge Baseline:** Verify `oracle_evaluate_network` (`E=INVALID` on latent-incompatibility fixture) vs `oracle_evaluate_independent_edges` (`E_independent_edge=VALID` false positive).
- **Continuous `[a, b]` Quadratic vs Endpoint-Only Baseline:** Verify `F04(b)` and `C1`/`C2`/`oblique_clear` catch interior vertex contacts/minima missed by endpoint checks.
- **V2 Historical Separation:** Existing V2 models remain historical only; no empirical match processing prior to passing all synthetic gates.

---

## 4. Final Acceptance Runbook (Run ONLY After All Writers Complete)

Execute from `C:\Users\arpit\Desktop\fcie` with `$env:PYTHONDONTWRITEBYTECODE='1'` and unique owned `--basetemp` paths under `v3/rton/acceptance/`:

1. **Before/After Preservation Check (Pre-Run):**
   ```powershell
   $env:PYTHONDONTWRITEBYTECODE='1'
   python -B -m v3.rton.acceptance.run_acceptance --check-preservation
   ```
2. **Combined V3 Pytest Suite (Oracle + Physics + Kinematics + Engine + Acceptance Parity):**
   ```powershell
   $env:PYTHONDONTWRITEBYTECODE='1'
   $env:RTON_RUN_CANDIDATE_PARITY='1'
   python -B -m pytest -p no:cacheprovider --noconftest -o addopts= --basetemp=v3/rton/acceptance/.pytest_tmp_v3_final -v v3/rton/oracle/test_oracle.py v3/rton/physics/test_primitives.py v3/rton/kinematics/test_quality.py v3/rton/engine/test_sequence.py v3/rton/acceptance/test_acceptance_spec.py
   ```
3. **Production CLI / `integration_spec` & Full Semantic Parity + Quality Adapter + Preservation:**
   ```powershell
   $env:PYTHONDONTWRITEBYTECODE='1'
   python -B -m v3.rton.oracle.integration_spec --physics-module v3.rton.physics.primitives --engine-module v3.rton.engine.sequence
   python -B -m v3.rton.acceptance.run_acceptance --oracle-only --candidate-parity --check-preservation
   ```
   *(Note: if `integration_spec` fails with `KeyError` due to schema differences while `run_acceptance.py --candidate-parity` passes via `adapt_network_output`, classify as **Adapter Schema Mismatch**, NOT Mathematical Disagreement.)*
4. **Coverage Note:** `pytest-cov` and `coverage` are **not installed** in this environment (`find_spec` returned `False` for both); do not install packages during acceptance—record coverage tooling unavailability or use Python stdlib `trace` if line-execution inspection is required.
5. **V2 Regression Check (Unique Owned Basetemp, No Legacy Mutation):**
   ```powershell
   $env:PYTHONDONTWRITEBYTECODE='1'
   python -B -m pytest v2/tests -q -p no:cacheprovider --basetemp=v3/rton/acceptance/.pytest_tmp_v2_reg
   ```
6. **Post-Run Preservation & Before/After Manifest:**
   ```powershell
   $env:PYTHONDONTWRITEBYTECODE='1'
   python -B -m v3.rton.acceptance.run_acceptance --check-preservation
   ```
   Also hash all final files in `v3/rton/{oracle,physics,kinematics,engine,integration,acceptance}` into a new append-only manifest inside `v3/rton/acceptance/` without modifying Batch03 manifests.

### Independent GO / NO-GO Criteria
- **GO** requires ALL of:
  - `ORACLE_VALIDITY_GATE`: `PASS` (zero oracle drift)
  - `CANDIDATE_PARITY_GATE`: `PASS` (0 `MathDisagreementError`s; any `SchemaMismatchError` documented and resolved via approved adapter)
  - `QUALITY_ADAPTER_GATE`: `PASS` (prefix-only, boolean gating, zero float promotion)
  - `V2 Regression`: `91 passed`, exit `0`
  - `PRESERVATION_GATE`: `PASS` (`0` drift on oracle + 274 protected baseline files + V2-003P-R1 manifests)
- **NO-GO** on any `MathDisagreementError`, any `QUALITY_ADAPTER_GATE` failure, any V2 regression failure, or any unexpected hash drift.
