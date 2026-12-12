# Provenance & Synthetic-Only Admission Contract (`rton.empirical.provenance_admission.v1`)

**Scope & Authority:** TEMPO R09 / Batch 04-II additive specification under `v3/rton/empirical/acceptance/`. Resolves the measurement-derived proposal admission contract **without modifying** the frozen quality gate (`v3/rton/quality_gate/adapter.py`, `rton.quality_gate.v1`) or any frozen `RTON-toy.1.1` core modules.

**Real-Data Status:** **Unconditionally `BLOCKED_EVALUATION`**. No real tracking data (`DFL-MAT-J03WMX`, `metrica_game_1`, `.npz`, XML/CSV) is read, approved, or executed here. No access approval is invented or implied.

---

## 1. Epistemic & Operational Separation (5 Distinct Layers)

Measurement-derived scenarios MUST NEVER be conflated with independently declared exact rational toy scenarios or with empirical tracking truth. `provenance_039.py` enforces five strictly separated layers:

| Layer | Schema / API | Epistemic Status | Allowed Claims | Forbidden Claims |
| :--- | :--- | :--- | :--- | :--- |
| **1. Measured Prefix** | `rton.empirical.prefix.v1` | Causal discrete tracking observations (`<= cutoff_s`) | Recorded frame values (`observation_encoding_is_physical_truth=False`) | Physical truth, future frames, event exposure |
| **2. Diagnostics** | `v3.rton.kinematics.quality.v1` | Float-space causal quality diagnostics | `diagnostic_only=True`, `certified_trajectory=False` | Exact rational certification, forcing `quality_ok=True` |
| **3. Explicit Rational Hypothetical Model** | `rton.empirical.world_bundle.v1` + `rton.empirical.candidate_bundle.v1` | Quantized CV lattice counterfactual (`Q_g(p)+Q_g(v)t`, `g_p=1/100`, `g_v=1/100`, `g_t=1/20`) | `proposal_origin="prefix_measurement_derived"`, `inferred_from_measurements=True`, `proposed_trajectories_are_actual_observations=False` | Masquerading as `explicit_rational_declaration` or `inferred_from_measurements=False` |
| **4. Assumptions & Explicit Approval** | `rton.empirical.admission_approval.v1` | Hash-bound, commit-bound, time-bounded authorization | `scope="synthetic_infrastructure_only"`, explicit epistemic non-claims | Stale/expired/unhashed approval, real-data bypass |
| **5. Exact Scenario Certification** | `RTON-toy.1.1` (`certified_v1_1` / `production_adapter`) | Exact mathematical feasibility on declared model | Exact toy conditional feasibility (`E`, `R`, `UNKNOWN`) | Actual tracking truth, empirical validation, calibrated uncertainty, football pass/possession success |

### Hard Separation from Frozen Quality Gate (`v3.rton.quality_gate.adapter`)
- Frozen `admit_toy_world(...)` accepts **only** `path_origin="explicit_rational_declaration"` and emits `inferred_from_measurements=False` for independently declared toy scenarios.
- Passing a `prefix_measurement_derived` proposal into `admit_toy_world(..., path_origin="explicit_rational_declaration")` is a **forbidden provenance masquerade**.
- `guard_frozen_quality_gate_handoff(...)` and `validate_world_bundle_provenance(...)` reject any `prefix_measurement_derived` bundle carrying `inferred_from_measurements=False` or `path_origin="explicit_rational_declaration"`.
- Prefix diagnostics are independently verified via `v3.rton.kinematics.quality.assess_toy_world_flags(...)` (`diagnostic_only=True`, `certified_trajectory=False`) without altering the frozen adapter or forcing `quality_ok=True`.

---

## 2. Canonical Anchor Key, Immutability, & Tamper-Evident Hash Binding

### 2.1 Unambiguous `anchor_key` Encoding
- Canonical format: `anchor_key = f"{match_id}|{period}|{source_frame_id}"`.
- Delimiter rule: `match_id`, `period`, and `source_frame_id` MUST be non-empty strings with zero leading/trailing whitespace and MUST NOT contain `|`, `\r`, `\n`, `\t`, or `\0`. Any delimiter or control character is rejected fail-closed so the mapping `(match_id, period, source_frame_id) <-> anchor_key` is strictly bijective.

### 2.2 Canonical SHA-256 Digest Chain
All digests are computed over compact UTF-8 canonical JSON (`sort_keys=True`, `separators=(",", ":")`, `ensure_ascii=False`, `allow_nan=False`):
1. `prefix_digest_sha256` = SHA-256 of the validated `rton.empirical.prefix.v1` mapping.
2. `config_digest_sha256` = SHA-256 of `world_bundle["config"]` (`horizon`, `contact_radius="1/2"`, `capture_speed_limit="12/1"`, `min_dwell="1/5"`, `roster`, `max_pair_checks<=576`).
3. `worlds_digest_sha256` & `world_bundle_digest_sha256` = SHA-256 of the 9 ordered worlds (`nominal`, `pos_px`, `pos_nx`, `pos_py`, `pos_ny`, `vel_px`, `vel_nx`, `vel_py`, `vel_ny`) and the full `world_bundle`.
4. `plans_digest_sha256` & `candidate_bundle_digest_sha256` = SHA-256 of ordered `plans` (each `plan["id"] == SHA256(canonical_without_id)`) and the full `candidate_bundle`.
5. `approval_digest_sha256` = SHA-256 of the `rton.empirical.admission_approval.v1` manifest binding all four upstream digests, `anchor_key`, `approved_git_head`, `issued_utc`, and `expires_utc`.

---

## 3. Fail-Closed Synthetic Admission Guard (`provenance_039.py`)

`admit_synthetic_pipeline_bundles(...)` fails closed on all of the following:
- **Real-source bypass:** `source_kind != "synthetic_fixture"`, `match_id in {"DFL-MAT-J03WMX", "metrica_game_1"}`, `derived_from_real_match=True`, `allow_real_data=True`, or non-synthetic approval scope -> emits **`BLOCKED_EVALUATION`**.
- **Tampering:** Any post-approval modification to `prefix`, `config`, `worlds`, `nominal_states`, `plans`, or manifest digests -> **`REJECTED_TAMPERING`** / **`REJECTED_WORLD_BUNDLE`** / **`REJECTED_CANDIDATE_BUNDLE`**.
- **Stale approval:** `evaluation_utc >= expires_utc`, `evaluation_utc < issued_utc`, `approved_git_head` mismatch, or outdated approval schema version -> **`REJECTED_STALE_APPROVAL`**.
- **Duplicate IDs:** Duplicate `source_frame_id`, duplicate `world["id"]`, duplicate `plan["id"]`, duplicate whitespace-normalized player IDs, or duplicate JSON object keys (via `load_json_no_duplicate_keys`).
- **Incomplete roster:** Missing/extra players vs declared two-team `roster` in any frame, any world's `player_paths`, or `nominal_states` (zero silent opponent drop).
- **Mismatched candidate/world manifests:** `anchor_key`, `horizon_s`, `holder_id`, `roster`, `config_digest_sha256`, `world_bundle_digest_sha256`, or `source_prefix_digest_sha256` mismatch across bundles or ledger.
- **Forced flags & unsupported provenance:** Non-bool or `False` `complete`/`quality_ok` on prefix or worlds, fresh `assess_toy_world_flags` failure even if `prefix_quality_ok` was forced `True`, missing `context`/`provenance`/`diagnostics`, `future_information_used=True`, `events_exposed=True`, `events` key present anywhere, `proposed_trajectories_are_actual_observations=True`, or `inferred_from_measurements=False` on `prefix_measurement_derived`.

---

## 4. Future Real-Data Requirements (All Currently `BLOCKED_EVALUATION`)

Real tracking evaluation (`DFL-MAT-J03WMX` conditional pilot only; `metrica_game_1` deferred) remains **unconditionally blocked** until separate owner sign-off satisfies **all** of:
1. **Source Rights & Checksum Binding (`BL-2`):** Explicit internal research license & rights confirmation, `official_checksum_verified` documentation, and `raw_sha256` / `match_fingerprint_sha256` manifest binding.
2. **Explicit Roster, Holder, Ground & Direction Policy (`BL-2`):** Owner-signed rule for stable `11v11` roster (since IDSSE `on_pitch == -1` across 40 squad slots), explicit hypothetical initial holder rule (authoritative possession absent), causal `ball_in_play == active` & `ball_z_m <= 3/10 m` ground checks, and Euclidean direction-neutrality sign-off (`attack_direction_status == "unknown"`).
3. **Bounded-Window I/O Proof (`BL-3`):** Verified event-free `.npy` columnar slice sidecar (`np.load(..., mmap_mode='r')`) or verified `ZIP_STORED` offset reader passing `<= 5 MiB` read/window, `0` whole-match deserializations, `< 64 MiB` RSS delta, bit-identical output under future/event canary mutation, and fail-closed rejection of compressed `.npz`.
4. **Versioned Measurement Provenance Policy & Preregistration Lock (`BL-1`, `BL-4`):** Owner-signed real-data amendment to `rton.empirical.provenance_admission.v1` and preregistered IDSSE pilot ceilings (`<= 10` anchors, `64` plans x `9` worlds x `3` horizons `{2/5, 1, 2}`, `<= 17,280` pairs/method, `<= 34,560` baseline block checks, `1` worker, `2 GiB` RAM, `60 s/anchor`, `30 min` total).
5. **Post-Freeze Gate Execution (`BL-5`):** Passing lazy cross-module acceptance across frozen R08-B and R09-A/B modules on synthetic fixtures before any real-data authorization is issued.
