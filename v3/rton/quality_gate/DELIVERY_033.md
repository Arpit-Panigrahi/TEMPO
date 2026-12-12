# RTON-toy.1.1 Batch 03.3 Corrective Delivery — `v3/rton/quality_gate` & `v3/rton/kinematics`

- Repository HEAD: `45337adf42b6a40a453b9628059c8e3caf78fc55` (dirty workspace preserved; zero git mutations)
- Ownership scope: `v3/rton/quality_gate/**` and `v3/rton/kinematics/**` ONLY
- Preserved prior deliveries & logs (untouched): `v3/rton/quality_gate/DELIVERY.md`, `v3/rton/quality_gate/SHA256.txt`, `v3/rton/kinematics/DELIVERY_R05.md`, `v3/rton/kinematics/SHA256_R05.txt`, all frozen `v3/rton/oracle/*` files, and all non-owned files.

## Confirmed Issues Fixed (TDD RED -> GREEN)

1. **Reproduced `Decimal` timestamp cutoff bypass (`v3/rton/quality_gate/adapter.py`)**:
   - `_extract_sample_timestamp`, `slice_observed_prefix`, `_check_prefix_cutoff_violations` (now `_check_prefix_timestamps`), and `admit_toy_world` previously checked `isinstance(..., (int, float, Fraction, numbers.Real))` (excluding `Decimal`, which does not inherit from `numbers.Real`), allowing `Decimal("0.32")` to bypass `prefix_cutoff_sec=0.28` and `max_timestamp_sec=0.28` while `kinematics.quality` accepted `Decimal`.
   - Fixed via shared exact numeric coercion (`v3.rton.kinematics.quality._coerce_exact_real`), accepting finite non-bool `(int, float, Decimal, Fraction, numbers.Real)` consistently across `kinematics` and `quality_gate`.
2. **Exact cutoff comparison without float rounding (`v3/rton/quality_gate/adapter.py`)**:
   - Cutoff comparisons now compare exact `Fraction` representations (`_coerce_exact_real`, `_parse_cutoff_timestamp`) so a just-future `Decimal` or `Fraction` (e.g., `Decimal("0.28000000000000002664535259100375697016717")` vs `0.28`, or `Decimal("0.28000000000000000001")` vs `Decimal("0.28")`, or `Fraction(7, 25) + Fraction(1, 10**20)` vs `Fraction(7, 25)`) never rounds into `<= cutoff` through `float(...)`, while preserving existing legitimate float timestamp behavior (`7 * 0.04 <= 0.28`).
3. **Fail-closed invalid/unsupported/dual-key timestamps (`v3/rton/quality_gate/adapter.py`, `v3/rton/kinematics/quality.py`)**:
   - `slice_observed_prefix(..., max_timestamp_sec=...)` now stops (`break`) before any invalid/nonfinite/bool/str/conflicting timestamp (`t_val is None`) rather than retaining unverified samples.
   - `admit_toy_world` sets `GATE_REASON_INVALID_TIMESTAMP` (`"INVALID_TIMESTAMP"`), `complete=False`, `quality_ok=False`, `admitted=False`, and `eligibility["invalid_timestamp_detected"]=True` on invalid/nonfinite/bool/str/conflicting timestamps (in both `PositionSample` and `Mapping` forms).
   - Dual-key mappings containing both `"timestamp_sec"` and `"t"` are checked in both `_unpack_sample` (`quality.py`) and `_extract_mapping_timestamps` (`adapter.py`); mismatched or invalid keys fail closed, and any key `> cutoff` triggers `GATE_REASON_FUTURE_INPUT_DETECTED`.
   - `assess_toy_world_flags` (`quality.py`) sets `prefix_samples[pid] = []` when `evaluation_frame_index` is out of range so out-of-range sequences are not evaluated.
4. **Strict rational scenario parsing (`v3/rton/quality_gate/adapter.py`)**:
   - `_parse_exact_rational` now uses `_STRICT_RATIONAL_RE` (`re.ASCII`, matching `v3/rton/oracle/rational.py`): trims external whitespace, rejects underscores (`"1_0"`), embedded whitespace (`"1 / 2"`), `bool`, `float` (`UNSUPPORTED_FLOAT_PATH`), `Decimal`, and nonfinite strings (`"nan"`, `"inf"`).
5. **Batch duplicate world IDs & JSON-safe fallback (`v3/rton/quality_gate/adapter.py`)**:
   - `admit_toy_worlds` safely handles non-str/unhashable `id` values when indexing `observed_prefixes` Mapping and removes stale `GATE_REASON_ADMITTED` from `reasons` and `eligibility["reasons"]` when marking duplicate world IDs rejected (`GATE_REASON_INVALID_WORLD_ID`).
   - `_json_safe_value` handles `Decimal` and arbitrary corrupt objects so `to_json_safe_admission` remains strict `json.dumps(..., allow_nan=False)` safe.

## Exact Public API (`rton.quality_gate.v1` / `rton.kinematics.quality.v1`)

### `v3.rton.quality_gate` (`__init__.py` / `adapter.py`)
- Functions:
  - `slice_observed_prefix(player_samples, *, max_timestamp_sec=None, max_frames=None)`
  - `validate_exact_scenario_world(scenario_world, *, roster, horizon, require_explicit_flags=False)`
  - `admit_toy_world(*, observed_prefix, scenario_world, roster, horizon, config=QualityConfig(), prefix_cutoff_sec=None, evaluation_frame_index=-1, require_explicit_world_flags=False, precomputed_quality_flags=None, path_origin="explicit_rational_declaration")`
  - `admit_toy_worlds(*, observed_prefixes, scenario_worlds, roster, horizon, config=QualityConfig(), prefix_cutoff_sec=None, evaluation_frame_index=-1, require_explicit_world_flags=False)`
  - `to_json_safe_admission(admission)`
- Constants / Contract:
  - `QUALITY_GATE_CONTRACT_VERSION = "rton.quality_gate.v1"`, `ADAPTER_CONTRACT`
- Reason codes (`GATE_REASON_*`):
  - `ADMITTED`, `MISSING_ROSTER`, `INVALID_ROSTER`, `MISSING_WORLD`, `INVALID_WORLD_ID`, `MISSING_OBSERVED_PREFIX`, `IDENTITY_MISMATCH`, `CORRUPT_STATE_FLAG`, `MISSING_STATE_FLAG`, `EXTRA_STATE_FLAG`, `EXISTING_FALSE_FLAG`, `STALE_QUALITY_FLAGS`, `INFERRED_PATH_FORBIDDEN`, `UNSUPPORTED_FLOAT_PATH`, `CORRUPT_SCENARIO_PATH`, `NON_CV_SCENARIO_PATH`, `FUTURE_INPUT_DETECTED`, `INVALID_TIMESTAMP`, `QUALITY_NOT_OK`, `WORLD_INCOMPLETE`.

### `v3.rton.kinematics.quality` (`__init__.py` / `quality.py`)
- `QUALITY_API_VERSION = "rton.kinematics.quality.v1"`
- `QualityConfig`, `PositionSample`, `RawObservation`, `BackwardDiffDiagnostic`, `TheilSenDiagnostic`, `PlayerFrameQuality`, `PrefixKinematicsQualityTracker`
- `evaluate_player_prefix`, `evaluate_world_prefix`, `assess_toy_world_flags`, `evaluate_posthoc_horizon_quality`
- Reason codes (`REASON_*`): `OK`, `INITIAL_FRAME`, `MISSING_POSITION`, `INVALID_TIMESTAMP`, `NON_CHRONOLOGICAL_TIMESTAMP`, `PERIOD_BOUNDARY`, `PERIOD_REGRESSION`, `TIME_GAP`, `DT_BELOW_MIN`, `GROSS_STEP_ABSTENTION`, `POST_SPIKE_ABSTENTION`, `ESTIMATED_SPEED_EXCEEDS_GATE`, `INSUFFICIENT_WINDOW_SAMPLES`, `IDENTITY_RESET_WARMUP`, `MISSING_ROSTER`, `INVALID_ROSTER`, `UNKNOWN_PLAYER`, `MISSING_PLAYER_OBSERVATION`, `PLAYER_INELIGIBLE`, `TIMESTAMP_ALIGNMENT_MISMATCH`.

## Verification Commands, Outcomes, & Examples

1. **Preflight hash verification**:
   - Verified all 6 frozen `v3/rton/oracle/*` SHA-256 hashes, all 4 `v3/rton/quality_gate/SHA256.txt` hashes, all 4 `v3/rton/kinematics/SHA256_R05.txt` hashes, 60 `v3/rton/integration/r1_evidence/post-manifest.json` entries, 12 `v3/rton/baselines/MANIFEST_032.json` entries, and 274 `v3/rton/acceptance/preflight_baseline_hashes.json` `protected_hashes` entries: **0 mismatches**.
2. **Baseline test run (32 existing tests)**:
   - Command: `python -B -m pytest -p no:cacheprovider --noconftest -o addopts= --basetemp=v3/rton/quality_gate/_pytest_tmp_033_pre -v v3/rton/kinematics/test_quality.py v3/rton/quality_gate/test_adapter.py`
   - Exit code: `0` (**32 passed**).
3. **TDD RED run (5 new failing tests reproducing Decimal bypass & strict parsing/dual-key gaps)**:
   - Command: `python -B -m pytest -p no:cacheprovider --noconftest -o addopts= --basetemp=v3/rton/quality_gate/_pytest_tmp_033_red -v v3/rton/kinematics/test_quality.py v3/rton/quality_gate/test_adapter.py`
   - Exit code: `1` (**32 passed, 5 failed**).
4. **TDD GREEN / Final run (32 retained + 5 new = 37 tests)**:
   - Command: `python -B -m pytest -p no:cacheprovider --noconftest -o addopts= --basetemp=v3/rton/quality_gate/_pytest_tmp_033_final -v v3/rton/kinematics/test_quality.py v3/rton/quality_gate/test_adapter.py`
   - Exit code: `0` (**37 passed in 0.53s**). Log saved in `v3/rton/quality_gate/evidence_033/test_final.txt`.
5. **Clean/admitted & corrupt/abstained examples** (`v3/rton/quality_gate/evidence_033/examples.json`):
   - Clean 8-frame `dt=0.04` positive control (`w_clean_033`, `prefix_cutoff_sec=0.28`, `evaluation_frame_index=7`): `admitted=True`, `complete=True`, `quality_ok=True`, `reasons=["ADMITTED"]`.
   - Future `Decimal("0.32")` appended vs `prefix_cutoff_sec=0.28`: `admitted=False`, `complete=False`, `quality_ok=False`, `reasons=["FUTURE_INPUT_DETECTED"]`, `eligibility["future_input_detected"]=True`.
   - Corrupt gross spike (`x=50.0` at `t=0.28`): `admitted=False`, `complete=True`, `quality_ok=False`, `reasons=["QUALITY_NOT_OK"]`, `player_flags["b1"]["reasons"]=["GROSS_STEP_ABSTENTION"]`.

## Changed & Added Paths

- Modified (owned):
  - `v3/rton/kinematics/quality.py`
  - `v3/rton/kinematics/test_quality.py`
  - `v3/rton/quality_gate/__init__.py`
  - `v3/rton/quality_gate/adapter.py`
  - `v3/rton/quality_gate/test_adapter.py`
- Added (owned):
  - `v3/rton/quality_gate/DELIVERY_033.md`
  - `v3/rton/quality_gate/MANIFEST_033.json`
  - `v3/rton/quality_gate/evidence_033/examples.json`
  - `v3/rton/quality_gate/evidence_033/test_final.txt`
  - `v3/rton/kinematics/DELIVERY_033.md`
  - `v3/rton/kinematics/MANIFEST_033.json`

## Limitations & Stop Boundary

- Coverage was not measured (`coverage` / `pytest-cov` not installed; no package installation performed).
- Full V2 regression suite and final cross-module acceptance (`run_acceptance.py --candidate-parity`) were NOT executed during concurrent writer Batch 03.3.
- Synthetic `RTON-toy.1.1` contract only; no real match data, no scientific novelty, and no empirical robustness/pass-success claims.
- Pre/post SHA-256 hashes are recorded in `v3/rton/quality_gate/MANIFEST_033.json` and `v3/rton/kinematics/MANIFEST_033.json`. Stopped at individual delivery.
