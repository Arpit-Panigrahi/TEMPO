# RTON-toy.1.1 Batch 03.3 Kinematics Corrective Delivery

- Repository HEAD: `45337adf42b6a40a453b9628059c8e3caf78fc55` (dirty workspace preserved; zero git mutations)
- Ownership scope: `v3/rton/kinematics/**` (companion to `v3/rton/quality_gate/**`; see `v3/rton/quality_gate/DELIVERY_033.md` for full combined report & examples)
- Preserved prior files: `v3/rton/kinematics/__init__.py`, `v3/rton/kinematics/DELIVERY_R05.md`, `v3/rton/kinematics/SHA256_R05.txt`, and all 22 prior tests in `v3/rton/kinematics/test_quality.py`.

## Batch 03.3 Changes (`v3/rton/kinematics/quality.py`, `test_quality.py`)
1. Added `_coerce_exact_real(value)` to convert accepted finite non-bool numeric types (`int | float | Decimal | Fraction | numbers.Real`) into exact `Fraction` without float rounding (shared with `v3/rton/quality_gate/adapter.py`).
2. Updated `_unpack_sample` so mappings containing both `"timestamp_sec"` and `"t"` validate both and fail closed (`t_raw = None` -> `REASON_INVALID_TIMESTAMP`) if either is invalid or their values disagree.
3. Updated `assess_toy_world_flags` to pass `prefix_samples[pid] = []` when `evaluation_frame_index` is out of range instead of evaluating the full sequence.
4. Added TDD test `test_dual_timestamp_mapping_conflict_fails_closed` (23 kinematics tests total; 37 combined tests with `v3/rton/quality_gate/test_adapter.py`, exit 0).

## Pre/Post Manifest
- Recorded in `v3/rton/kinematics/MANIFEST_033.json`.
- Coverage unavailable (`coverage`/`pytest-cov` not installed). Stopped at individual delivery.
