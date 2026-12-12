# RTON-toy.1 Batch 03.1 / R05 Kinematics Audit & Bugfix Delivery

- Repository HEAD: `45337adf42b6a40a453b9628059c8e3caf78fc55` (dirty workspace preserved)
- Ownership scope: `v3/rton/kinematics/**` (plus `v3/rton/quality_gate/**` in companion delivery)
- Preserved files: `v3/rton/kinematics/__init__.py` (`d58934de0fe5f2912e7782f4cd85cd3ae44b1bf68aeec3c5ca6d0f592468a7fc`), all 16 original tests in `v3/rton/kinematics/test_quality.py`, and all non-owned directories (`physics`, `engine`, `oracle`, `v2`, legacy docs).

## Audited Real Bugs Fixed (with TDD)
1. `_unpack_sample` (`v3/rton/kinematics/quality.py`): Non-bool `xy_valid` values (e.g., `"false"`, `0`, `1`, `"true"`) previously used `bool(xy_flag)` coercion on mappings (turning `"false"` into `True`) and were unchecked on `PositionSample`. Now fails closed (`xy_flag = False`) whenever `xy_valid` is not `None` and not a strict `bool`.
2. `_require_finite_positive_float` (`v3/rton/kinematics/quality.py`): Converts `OverflowError` from huge integer inputs into `ValueError`.
3. `PrefixKinematicsQualityTracker.step` (`v3/rton/kinematics/quality.py`): `period_regression` previously overwrote `self._last_period` and `self._last_t` backwards to the regressed values. Now preserves the monotonic `(period, timestamp_sec)` watermark identically to `non_chronological`.
4. `PrefixKinematicsQualityTracker._resolve_pending_jump` (`v3/rton/kinematics/quality.py`): Consecutive gross steps (`multi-frame wild teleportation`) previously cleared `_pending_jump`, allowing `min_samples=2` to bypass warmup on the next clean step and potentially allowing `returned_to_pre_spike` against a non-clean anchor. Now chains `_PendingJumpState(pre_spike_buffer=(), ...)` so clean resumption enforces `REASON_IDENTITY_RESET_WARMUP` and spike recovery requires a non-empty `pre_spike_buffer`.
5. `evaluate_world_prefix` (`v3/rton/kinematics/quality.py`):
   - Synchronized `REASON_INVALID_TIMESTAMP`, `REASON_NON_CHRONOLOGICAL_TIMESTAMP`, `REASON_PERIOD_REGRESSION`, `REASON_DT_BELOW_MIN`, and `REASON_TIME_GAP` across all players now fail `world_complete` and record the reason in `world_reasons`.
   - Invalid/non-string/empty player keys and non-sequence player values fail closed (`world_complete=False`, `world_quality_ok=False`) instead of raising `TypeError`/`ValueError`.
6. `assess_toy_world_flags` (`v3/rton/kinematics/quality.py`):
   - Enforces strict prefix-only slicing up to `evaluation_frame_index` so future frames beyond the evaluated index are never inspected.
   - Ensures `complete` requires all `player_flags[pid]["complete"]` and valid index bounds (out-of-range `evaluation_frame_index` sets both `complete=False` and `quality_ok=False`).

## Verification
Command:
`python -B -m pytest -p no:cacheprovider --basetemp=v3/rton/quality_gate/_pytest_tmp v3/rton/kinematics/test_quality.py v3/rton/quality_gate/test_adapter.py -v`
Result: Exit 0 — 32 passed (22 in `test_quality.py`: 16 preserved original + 6 new TDD bugfix tests; 10 in `test_adapter.py`).
Coverage: Not measured (`coverage` and `pytest-cov` are not installed in this environment).
