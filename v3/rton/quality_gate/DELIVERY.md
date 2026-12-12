# RTON-toy.1 Batch 03.1 / R05 Quality-Gate Admission Adapter Delivery

- Repository HEAD: `45337adf42b6a40a453b9628059c8e3caf78fc55` (dirty workspace preserved)
- Ownership scope: `v3/rton/quality_gate/**` (companion to `v3/rton/kinematics/**`)
- Production dependencies: Python standard library + `v3.rton.kinematics.quality` only (zero imports of `v3.rton.engine`, `v3.rton.physics`, or `v3.rton.oracle` in production code).

## Adapter Contract (`rton.quality_gate.v1`)
- `admit_toy_world(...)` and `admit_toy_worlds(...)` implement explicit fail-closed admission for synthetic observed tracking prefixes paired with separately supplied exact rational `scenario_world` declarations (`[0, H]` player paths).
- Epistemic separation:
  - Diagnostics (`theil_sen`, `backward_diff`, `posthoc`) remain strictly float-space and non-certifying (`diagnostic_only=True`, `certified_trajectory=False`) and are separated from admission `eligibility`.
  - Exact rational `player_paths` are never inferred from measurements or converted from floats (`float` paths fail closed with `UNSUPPORTED_FLOAT_PATH` and leave `quality_ok=False` so engine/oracle returns `UNKNOWN`).
  - Inspecting a complete `[0, H]` hypothetical `scenario_world["player_paths"]` checks a counterfactual declaration and never accesses observed future tracking or future ground truth.
- Gate validations:
  - Strict two-team non-empty `roster` and exact identity parity across `roster`, `observed_prefix`, and `scenario_world["player_paths"]` (no dropping opponents).
  - Strict `bool` checks on `complete` / `quality_ok`; rejects corrupt, partial/missing, or extra state flags; never overrides existing `False` flags; rejects stale `precomputed_quality_flags`.
  - Enforces prefix-only evaluation (`slice_observed_prefix`, `prefix_cutoff_sec`, `evaluation_frame_index`), preserves world IDs and copied paths without mutating inputs, and exports strict JSON-safe provenance via `to_json_safe_admission`.

## Verification & Paired Synthetic Result
- Command: `python -B -m pytest -p no:cacheprovider --basetemp=v3/rton/quality_gate/_pytest_tmp v3/rton/kinematics/test_quality.py v3/rton/quality_gate/test_adapter.py -v`
- Result: Exit 0 — 32 passed (22 kinematics + 10 quality_gate unit/negative/stub-engine/frozen-oracle integration tests).
- Measured paired synthetic diagnostic (12-frame noisy CV `a2` at `sigma=0.02m`, `seed=11`, isolated posthoc): Theil-Sen `rmse_pos_vector_m=0.0220 m`, `rmse_vel_vector_mps=0.1242 m/s` vs backward-diff `rmse_vel_vector_mps=1.1508 m/s`; `calibrated_error_radius=None`.
- Coverage: Not measured (`coverage` and `pytest-cov` not installed).
- Limitations: Synthetic RTON-toy.1 contract only; no empirical match claims, no causal/novelty/pass-success claims, no full-repo acceptance while concurrent writers active.
