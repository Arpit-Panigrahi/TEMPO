# R09 Delivery — Synthetic CV Trajectory & 9-World Builder (`v3/rton/empirical/scenarios/trajectories_039.py`)

**Scope & Status:** Additive synthetic-only scenario world builder under owned paths ONLY (`trajectories_039.py`, `test_trajectories_039.py`, `trajectory_evidence_039/**`, `DELIVERY_TRAJECTORIES_039.md`). Existing `generator.py` placeholder is untouched. No real tracking files read, no pilot or match execution, no candidate enumeration or engine integration implemented.

---

## 1. Delivered API (`v3.rton.empirical.scenarios.trajectories_039`)

- **`build_worlds(prefix, horizon_s="1/1") -> dict`**
  - Returns JSON-safe `rton.empirical.world_bundle.v1` mapping with `status` in `{"PROPOSALS_READY", "BLOCKED_EVALUATION"}`, zero Python `float` values, and all rational coordinates/times/states/residuals encoded as canonical reduced `"n/d"` strings (`d > 0`, `gcd(|n|, d) == 1`).
  - **Fail-closed validation:** Validates `horizon_s > 0`, `schema_version == "rton.empirical.prefix.v1"`, `source_kind == "synthetic_fixture"`, non-real `match_id` / `source_provenance`, absence of `events` or future fields, `eligibility == "ELIGIBLE"`, cohort/context consistency, complete two-team `roster` present in every frame, valid `holder_id` in `roster`, chronological `t_s <= cutoff_s`, matching `period` and anchor `source_frame_id`, strict bool `xy_valid`/`conflict`/`in_play`, and frozen `v3.rton.kinematics.quality.evaluate_world_prefix` (`QualityConfig()`) without flag forcing.
  - **Unambiguous `anchor_key`:** Encodes `f"{match_id}|{period}|{source_frame_id}"` and rejects delimiter/control characters (`|`, `\n`, `\r`, `\x00`) in any component.
  - **Exact CV extraction & quantization:** Selects latest valid frame `t1 <= cutoff_s` within `1/25` s of `cutoff_s` and latest valid frame `t0 <= cutoff_s - 1/5` within `1/25` s of `cutoff_s - 1/5` with actual elapsed `dt = t1 - t0 > 0` (no timestamp rounding, no future interpolation). Computes `v = (p(t1) - p(t0)) / dt` and quantizes `p(t1)` and `v` independently once on `g_p = 1/100 m`, `g_v = 1/100 m/s` using exact signed ties-to-even (`round_ties_even` / `quantize_lattice`).
  - **9 ordered sensitivity worlds:** `["nominal", "pos_px", "pos_nx", "pos_py", "pos_ny", "vel_px", "vel_nx", "vel_py", "vel_ny"]` covering `[0/1, horizon_s]`. All focal-team paths are identical across all 9 worlds; only opponents shift by `+/- 1/4 m` (position) and `+/- 1/4 m/s` (velocity).
  - **Honest provenance & limitations:** Emits `proposal_origin = "prefix_measurement_derived"`, `inferred_from_measurements = True`, `measurement_exact = False`, `quantization_only = True`, `real_data_certified = False`, permutation-invariant `source_prefix_digest`, per-player quantization residuals, propagated horizon bound `(1 + H)/200 m` (explicitly scoped to unquantized affine proposal only, not sensor/forecast error), and explicit documentation of the `1 cm` focal-perturbation hold-equality collapse limitation.
- **Exact helpers:** `parse_canonical_rational`, `round_ties_even`, `quantize_lattice`, `encode_anchor_key`, `compute_prefix_digest`.

---

## 2. Verification & Evidence

- **Focused test suite (`test_trajectories_039.py`):**
  `python -B -m pytest v3/rton/empirical/scenarios/test_trajectories_039.py -v -p no:cacheprovider --basetemp=<unique_temp>` -> **17 passed, 0 failed** (exit `0`).
- **Existing placeholder regression (`test_generator.py` + `test_trajectories_039.py`):**
  **31 passed, 0 failed** (exit `0`).
- **Evidence artifacts (`v3/rton/empirical/scenarios/trajectory_evidence_039/`):**
  - `sample_world_bundle.json`: Output of `build_worlds` on `v3/rton/empirical/eligibility/example_prefix_handoff.json` with `horizon_s="1/1"`.
  - `pytest_output.txt` / `pytest_exit.txt`: Exact pytest transcript and exit status `0`.
  - `integrity_manifest.json`: Pre/post dependency SHA-256 hashes, owned deliverable SHA-256 hashes, and unchanged `git HEAD` (`45337adf42b6a40a453b9628059c8e3caf78fc55`).
