# RTON Empirical Prep — Eligibility & Bounded Window Specification (`rton.empirical_prep.eligibility.v1`)

**Status:** Preparatory Design & Contract Specification ONLY (Batch 04-P / R07).  
**Scope:** Strictly preparatory; zero production edits, zero raw data scans, zero anchor selections, zero empirical experiments executed.  
**Target Frozen Downstream Stack (Read-Only Reference):**
- Integration: `v3.rton.integration.certified_v1_1` ([certified_v1_1.py:10-15](file:///C:/Users/arpit/Desktop/fcie/v3/rton/integration/certified_v1_1.py#L10-L15))
- Physics: `v3.rton.physics.certified_v1_1` ([certified_v1_1.py:13-22](file:///C:/Users/arpit/Desktop/fcie/v3/rton/physics/certified_v1_1.py#L13-L22))
- Baseline: `v3.rton.baselines.production_adapter.compare_production` ([production_adapter.py:64-72](file:///C:/Users/arpit/Desktop/fcie/v3/rton/baselines/production_adapter.py#L64-L72))
- Quality Gate: `v3.rton.quality_gate.adapter` ([adapter.py:558-777](file:///C:/Users/arpit/Desktop/fcie/v3/rton/quality_gate/adapter.py#L558-L777))
- Kinematics Quality: `v3.rton.kinematics.quality` ([quality.py:153-966](file:///C:/Users/arpit/Desktop/fcie/v3/rton/kinematics/quality.py#L153-L966))

**Schemas & Artifacts in This Directory:**
- Bounded Window Schema: [`bounded_window_reader.schema.json`](file:///C:/Users/arpit/Desktop/fcie/v3/rton/empirical_prep/eligibility/bounded_window_reader.schema.json) (`rton.bounded_window.v1`)
- Eligibility Ledger Schema: [`eligibility_ledger.schema.json`](file:///C:/Users/arpit/Desktop/fcie/v3/rton/empirical_prep/eligibility/eligibility_ledger.schema.json) (`rton.empirical_prep.eligibility.v1`)
- Local Source Provenance Audit: [`source_provenance_audit.json`](file:///C:/Users/arpit/Desktop/fcie/v3/rton/empirical_prep/eligibility/source_provenance_audit.json)
- Synthetic Metadata Test Cases: [`synthetic_test_cases.json`](file:///C:/Users/arpit/Desktop/fcie/v3/rton/empirical_prep/eligibility/synthetic_test_cases.json)
- Delivery & Gating Summary: [`DELIVERY.md`](file:///C:/Users/arpit/Desktop/fcie/v3/rton/empirical_prep/eligibility/DELIVERY.md)

---

## 1. Local Source Availability, Checksum & License Audit

All audit facts below come exclusively from V2 catalog/provider code, provenance manifests, and audited V2 summary reports—**no raw XML/CSV files were read or scanned, and no network/public queries were executed**.

| Property | `metrica_game_1` (Dev) | `DFL-MAT-J03WMX` (Descriptive Transfer) | Citation |
| :--- | :--- | :--- | :--- |
| **Provider** | `metrica` | `idsse` (DFL / Sportec Solutions AG TRACAB Gen5) | [catalog.py:56-91](file:///C:/Users/arpit/Desktop/fcie/v2/data/catalog.py#L56-L91) |
| **Local Location** | `data/metrica/` (3 CSVs) | Repo root `.` (3 XMLs; owner-supplied) | [LOCAL_PROVENANCE.json:4-28](file:///C:/Users/arpit/Desktop/fcie/data/idsse/LOCAL_PROVENANCE.json#L4-L28) |
| **Corpus Coverage** | 1 sample match | 1 of 7 published IDSSE matches (`J03WN1`..`J03WR9` absent) | [MANIFEST.json:34-133](file:///C:/Users/arpit/Desktop/fcie/data/idsse/MANIFEST.json#L34-L133) |
| **Local File SHA-256** | Recorded (`0a3d0eff...`, `0a3df68a...`, `097dda63...`) | Recorded (`a8847286...`, `6f9741ea...`, `d3dd92e5...`) | [V2_002A_001.json:10-41](file:///C:/Users/arpit/Desktop/fcie/v2/experiments/registry/V2_002A_001.json#L10-L41) |
| **Match Fingerprint SHA-256** | `916b367a...ac164c` | `e938663b...4411c9` | [V2_002A_001.json:117,469](file:///C:/Users/arpit/Desktop/fcie/v2/experiments/registry/V2_002A_001.json#L117) |
| **Publisher Checksum** | **UNVERIFIED** (`official_checksum_verified: false`) | **UNVERIFIED** (`official_checksum_verified: false`; Figshare 403/CF blocked) | [catalog.py:63,82](file:///C:/Users/arpit/Desktop/fcie/v2/data/catalog.py#L63); [MANIFEST.json:16-20](file:///C:/Users/arpit/Desktop/fcie/data/idsse/MANIFEST.json#L16-L20) |
| **License / Rights Status** | `unknown_local_evidence_absent` (**rights NOT verified**) | Published `CC BY 4.0` (Bassek et al., 2025); local files owner-supplied with unverified publisher checksum; redistribution review open | [ATTRIBUTION.md:8-17](file:///C:/Users/arpit/Desktop/fcie/data/idsse/ATTRIBUTION.md#L8-L17); [V2_003P_R1.md:74](file:///C:/Users/arpit/Desktop/fcie/docs/v2/V2_003P_R1.md#L74) |
| **Pitch Dimensions** | `105.0 x 68.0 m` (`pitch_status: "assumed"`) | `105.0 x 68.0 m` (`pitch_status: "provider_documented"`) | [metrica.py:164](file:///C:/Users/arpit/Desktop/fcie/v2/data/providers/metrica.py#L164); [idsse.py:479-480](file:///C:/Users/arpit/Desktop/fcie/v2/data/providers/idsse.py#L479-L480) |
| **Frames / Cadence** | `145,006` (P1 `71,268`, P2 `73,738`), `0.04 s` | `145,967` (P1 `70,708`, P2 `75,259`), `0.04 s` | [full_match.json:38-85](file:///C:/Users/arpit/Desktop/fcie/v2/experiments/reports/v2_001a_r1/full_match.json#L38-L85); [idsse_full_match.json:43-90](file:///C:/Users/arpit/Desktop/fcie/v2/experiments/reports/v2_001b_r1/idsse_full_match.json#L43-L90) |
| **Manifest Drift Note** | N/A | `data/idsse/MANIFEST.json:47` still reads `not_acquired_blocked`; `LOCAL_PROVENANCE.json` records the subsequent owner XML upload | [MANIFEST.json:47](file:///C:/Users/arpit/Desktop/fcie/data/idsse/MANIFEST.json#L47); [LOCAL_PROVENANCE.json:4](file:///C:/Users/arpit/Desktop/fcie/data/idsse/LOCAL_PROVENANCE.json#L4) |

**Critical Distinction:** Local SHA-256 hashes prove **file stability on disk**, NOT publisher authenticity or legal redistribution rights. Neither dataset has `official_checksum_verified=True`.

**Existing Local Caches (Metadata Inventory Only):**
- `v2/runtime/cache/` contains 4 subdirectories (`DFL-MAT-J03WMX_523ebca75648eeb7916e67b7`, `DFL-MAT-J03WMX_c3b61a161516a95ab0dbd221`, `metrica_game_1_2d3843d4af48fae40ecfc858`, `metrica_game_1_5e7e6b0ede2594ba7753afde`), and `v2/experiments/reports/v2_001c/cache/` contains 2 subdirectories.
- Per [V2_002A.md:4](file:///C:/Users/arpit/Desktop/fcie/docs/v2/V2_002A.md#L4) and [catalog.py:281-378](file:///C:/Users/arpit/Desktop/fcie/v2/data/catalog.py#L281-L378), any use of cached artifacts MUST re-verify `impl_digest`, `config_digest`, `raw_sha256`, and `version == 'v2-001b.1'` fail-closed, and must never expose `events` or frames past `prefix_cutoff`.

---

## 2. Bounded Window Read Interface (`rton.bounded_window.v1`)

### 2.1 Architectural Gap in Current V2 Loaders
Current V2 adapters (`v2/data/providers/metrica.py:load_match`, `v2/data/providers/idsse.py:load_match`, and `v2/data/catalog.py:_load_match_cache`) materialize the **entire match** (`~145k` frames, `~489-512 MiB` peak working set per match, `~55-141 s` cold load; [V2_001B_R1.md:35,41](file:///C:/Users/arpit/Desktop/fcie/docs/v2/V2_001B_R1.md#L35)) into a `Match` object containing `events` and all future timestamps. Even `v2/api/app.py:get_frame_chunk` (`MAX_CHUNK_FRAMES=250`, [app.py:28,645-700](file:///C:/Users/arpit/Desktop/fcie/v2/api/app.py#L645-L700)) operates only after whole-match residency.

### 2.2 Required Bounded Window API Contract
For Phase 2 empirical prep/pilot execution under the operational ceilings (`1` worker, `2 GiB` RAM, `60 s/anchor`, `30 min` total), downstream code MUST read tracking strictly through a `BoundedWindowReader` interface conforming to [`bounded_window_reader.schema.json`](file:///C:/Users/arpit/Desktop/fcie/v3/rton/empirical_prep/eligibility/bounded_window_reader.schema.json):

```python
def read_prefix_window(
    *,
    match_id: str,
    period: int,
    anchor_source_frame_id: int | None = None,
    anchor_timestamp_s: float | None = None,
    prefix_cutoff_period: int,
    prefix_cutoff_source_frame_id: int,
    prefix_cutoff_timestamp_s: float,
    prior_window_s: float,
    expected_match_fingerprint_sha256: str | None = None,
) -> BoundedWindowSlice: ...

def read_posthoc_horizon_window(
    *,
    match_id: str,
    period: int,
    anchor_source_frame_id: int,
    anchor_timestamp_s: float,
    horizon_window_s: float,
    online_decision_sealed: bool,  # MUST be True; raises if False
    expected_match_fingerprint_sha256: str | None = None,
) -> BoundedWindowSlice: ...
```

### 2.3 Hard Invariants for Bounded I/O & Anti-Leakage
1. **No whole-match loading into eligibility/admission:**
   - Recommended storage backend: a read-only pre-indexed **uncompressed columnar slice store** (e.g., `memmap`-backed `.npy` arrays indexed by `(period, source_frame_id)` with a separate small `period_index.json`, built once offline) OR **streaming line/element-bounded seek** over CSV/XML (`FrameSet` byte-offset index). Note: `arrays.npz` in V2 cache is zip-compressed (`np.savez` in [catalog.py:275](file:///C:/Users/arpit/Desktop/fcie/v2/data/catalog.py#L275)), so `np.load` decompresses whole entries unless converted to uncompressed `.npy` memmap or streamed by bounded byte ranges.
2. **Hard Cutoff Enforcement:**
   - When `caller_role == "online_eligibility"`, `horizon_window_s` MUST be `None` and `include_events` MUST be `False`.
   - Every returned frame `f` MUST satisfy `f.period == period == prefix_cutoff.period`, `f.source_frame_id <= prefix_cutoff.max_source_frame_id`, and `f.timestamp_s <= prefix_cutoff.max_timestamp_s` (using exact comparison as in [adapter.py:219-255](file:///C:/Users/arpit/Desktop/fcie/v3/rton/quality_gate/adapter.py#L219-L255)).
   - Returning or even inspecting any frame with `t > prefix_cutoff.max_timestamp_s` or any `Match.events` record MUST fail closed with `FUTURE_INPUT_DETECTED` / `EVENT_LEAKAGE_FORBIDDEN`.
3. **Provenance & Hash Verification:**
   - Every `BoundedWindowSlice` MUST carry `raw_sha256`, `match_fingerprint_sha256`, `official_checksum_verified`, `license_status`, `pitch_status`, `contract_version == "v2-001b.1"`, and `io_bounds` (`whole_match_loaded: false`, `future_frames_exposed: false`, `events_exposed: false`, `bytes_read_window`, `peak_rss_bytes`, `read_elapsed_ms`).
4. **Bounded I/O Proof Requirements (for Phase 2 acceptance tests):**
   - **Canary Future-Mutation Invariance Test:** Mutating all frames `t > t_cutoff` and all `events` in a synthetic match file MUST produce bit-identical `BoundedWindowSlice` outputs (`frames`, `roster`, `online_eligible`, `selection_rank_sha256`), differing ONLY in `raw_sha256` if whole-file hashing is logged separately.
   - **Byte/Memory Bound Test:** `bytes_read_window` for a single `5.0 s` (`~126` frames at `25 Hz`) window slice MUST be `O(window_frames * roster_size)` (order `~10^5` bytes, `< 5 MiB`), NOT `O(match_frames)` (`> 150 MiB`), and process peak RSS MUST remain `< 2 GiB`.
   - **No Whole-Match Deserialization Assertion:** Monkeypatching/instrumenting `read_team`, `_stream_positions`, and `np.load` on full arrays in unit tests MUST prove zero whole-match frame arrays are materialized per anchor read.

---

## 3. Provider Capability & Confirmation Matrix (Metrica vs IDSSE)

| Signal / Context Dimension | Metrica (`metrica_game_1`) | IDSSE (`DFL-MAT-J03WMX`) | Required Action / Classification |
| :--- | :--- | :--- | :--- |
| **Pitch Dimensions** | **Assumed** (`105.0 x 68.0 m`, [metrica.py:164](file:///C:/Users/arpit/Desktop/fcie/v2/data/providers/metrica.py#L164)) | **Confirmed** (`provider_documented` `105.0 x 68.0 m`, [idsse.py:479-480](file:///C:/Users/arpit/Desktop/fcie/v2/data/providers/idsse.py#L479-L480)) | Metrica needs owner confirmation/assumption; IDSSE confirmed locally. |
| **Frame Key & Monotonic Clock** | **Confirmed** (`0.04 s` cadence, [full_match.json:53-76](file:///C:/Users/arpit/Desktop/fcie/v2/experiments/reports/v2_001a_r1/full_match.json#L53-L76)) | **Confirmed** (`0.04 s` cadence, [idsse_full_match.json:58-82](file:///C:/Users/arpit/Desktop/fcie/v2/experiments/reports/v2_001b_r1/idsse_full_match.json#L58-L82)) | Confirmed locally in same-period causal slice. |
| **Player XY & Validity Mask** | **Confirmed** (`valid[i, :-1]`, `3,190,138 / 4,060,168` valid) | **Confirmed** (`valid[i, :-1]`, `3,211,274 / 5,838,680` valid) | Confirmed locally; missing slots (`NaN`) never zero-filled. |
| **Ball XY & Conflict Flag** | **Confirmed when valid** (`88,251` valid, `56,755` unknown) | **Confirmed** (`145,967 / 145,967` valid, `0` conflicts) | Missing or conflicted ball (`ball_conflict=True`) excludes anchor. |
| **Ball Height (`ball_z_m`)** | **Cannot be confirmed** (`ball_z_m=None`, [catalog.py:66](file:///C:/Users/arpit/Desktop/fcie/v2/data/catalog.py#L66)) | **Confirmed** (`145,967 / 145,967` valid, [idsse_full_match.json:114](file:///C:/Users/arpit/Desktop/fcie/v2/experiments/reports/v2_001b_r1/idsse_full_match.json#L114)) | Metrica cannot verify ground-pass height (`z <= 0.30 m`) -> requires **assumption-conditional ground-ball premise**; IDSSE confirms `z <= 0.30 m` causally. |
| **Ball In-Play (`ball_in_play`)** | **Cannot be confirmed** (`ball_in_play=None`, [catalog.py:67](file:///C:/Users/arpit/Desktop/fcie/v2/data/catalog.py#L67)) | **Confirmed** (`active=85,369`, `inactive=60,598`, `0` unknown, [idsse_full_match.json:115-119](file:///C:/Users/arpit/Desktop/fcie/v2/experiments/reports/v2_001b_r1/idsse_full_match.json#L115-L119)) | Metrica cannot distinguish live play vs stoppage causally -> requires **assumption-conditional live-ball premise**; IDSSE confirms `ball_in_play == 1` causally. |
| **Roster Membership (`on_pitch`) & Substitutions** | **Cannot be confirmed** (`on_pitch = -1`, `28` squad IDs, `6` frames have `23` observed; [metrica.py:158](file:///C:/Users/arpit/Desktop/fcie/v2/data/providers/metrica.py#L158); [full_match.json:102-105](file:///C:/Users/arpit/Desktop/fcie/v2/experiments/reports/v2_001a_r1/full_match.json#L102-L105)) | **Cannot be confirmed** (`on_pitch = -1`, `40` squad IDs; event timestamps lag `-0.37 +/- 1.82 s`, max `27.34 s`; [idsse.py:466,482](file:///C:/Users/arpit/Desktop/fcie/v2/data/providers/idsse.py#L466); [MANIFEST.json:136](file:///C:/Users/arpit/Desktop/fcie/data/idsse/MANIFEST.json#L136)) | **Even with IDSSE capabilities, active roster membership is UNKNOWN.** Requires authoritative frame-aligned lineup/sub metadata OR **explicit assumption-conditional stable-observed-22 premise**. |
| **Attack Direction** | **Cannot be confirmed** (`unknown` in headers, [V2_003P_R1.md:23](file:///C:/Users/arpit/Desktop/fcie/docs/v2/V2_003P_R1.md#L23)) | **Cannot be confirmed** (`unknown`; event attrs are not half-level truth, [V2_003P_R1.md:24-26](file:///C:/Users/arpit/Desktop/fcie/docs/v2/V2_003P_R1.md#L24-L26); [direction_audit.json](file:///C:/Users/arpit/Desktop/fcie/v2/experiments/reports/v2_003p_r1/run1/direction_audit.json)) | Needs owner per-half declaration (`user_confirmed`) or purely **Euclidean direction-neutral** scenario framing. |
| **Initial Ball Holder / Control** | **Cannot be confirmed** (`possession_team: None`) | **Cannot be confirmed** (`possession_team: None`; event lag up to `27.34 s`) | Needs explicit **hypothetical holder evidence/assumption** (causal prefix proximity only; no event/outcome leakage). |
| **Causal Prefix Kinematics** | **Confirmed diagnostic** (`backward_velocity`, `TheilSen`, `<= 15.0 m/s`) | **Confirmed diagnostic** (`backward_velocity`, `TheilSen`, `<= 15.0 m/s`) | `diagnostic_only=True`, `certified_trajectory=False` ([quality.py:7-9](file:///C:/Users/arpit/Desktop/fcie/v3/rton/kinematics/quality.py#L7-L9)). |

---

## 4. Eligibility & Admission Rules (Causal Online Stage)

All eligibility rules below evaluate **strictly at `t <= t_anchor`** (`prefix_cutoff_timestamp_s = t_anchor`) with `future_information_used_for_eligibility = False`.

### 4.1 Candidate Grid & Anchor Alignment (Outcome-Blind)
To match `V2-002A` ([sampling.py:22-49,174-189](file:///C:/Users/arpit/Desktop/fcie/v2/research/sampling.py#L22-L49)) and avoid clustered consecutive 25 Hz anchors:
- Within each period `p`, generate nominal candidate times `t_nom = p_start_s + step * anchor_stride_s` with `anchor_stride_s = 5.0 s`.
- Snap forward causally to the earliest frame in period `p` at `t_anchor >= t_nom - 1e-9` within `anchor_tolerance_s = 0.04 s` (`delta = t_anchor - t_nom <= 0.04 s`). If none exists, emit `MISSING_ANCHOR_WITHIN_TOLERANCE` (`online_eligible = False`).
- **Zero event reads** (`Match.events` is never read).

### 4.2 Same-Period Chronological Complete Prefix & Quality Flags
Aligned directly with `v3/rton/kinematics/quality.py` ([QualityConfig](file:///C:/Users/arpit/Desktop/fcie/v3/rton/kinematics/quality.py#L154-L180), [evaluate_world_prefix](file:///C:/Users/arpit/Desktop/fcie/v3/rton/kinematics/quality.py#L742-L855)) and `v3/rton/quality_gate/adapter.py` ([admit_toy_world](file:///C:/Users/arpit/Desktop/fcie/v3/rton/quality_gate/adapter.py#L558-L777)):
1. **Prefix Span:**
   - Trailing kinematics window: `window_sec = 0.28 s` (`nominal_samples = 8`, `min_samples = 5`, `max_window_samples = 64`).
   - Optional macro-prefix stability window: `prior_context_s = 5.0 s` (configurable; default `>= 0.28 s` for RTON kinematics admission, recommended `5.0 s` for roster identity stability matching `V2-002A`).
2. **Chronology & Gap Checks:**
   - Every consecutive frame pair in the prefix MUST share `period == p_anchor` and satisfy `min_dt_sec <= dt <= max_gap_sec` (`1e-6 s <= dt <= 0.25 s`). Violations emit `PREFIX_NON_CHRONOLOGICAL_OR_INVALID_TS`, `PREFIX_TIME_GAP`, `PREFIX_PERIOD_TRUNCATED`, or `PREFIX_INSUFFICIENT_SAMPLES`.
3. **No Silent Opponent Dropping & Full-Roster Completeness:**
   - Every player in the candidate active roster (`22` players = `11` home + `11` away) MUST have `observed == True` (`xy_m` finite) at **every frame** in the evaluated prefix (`PREFIX_MISSING_PLAYER_OBSERVATION` / `INCOMPLETE_ROSTER_NO_SILENT_DROP` otherwise).
   - **Out-of-bounds coordinates** (`32,860` in Metrica, `89,246` in IDSSE) are preserved unclipped per [V2_001A.md:91,105](file:///C:/Users/arpit/Desktop/fcie/docs/v2/V2_001A.md#L91) and [idsse_full_match.json:109](file:///C:/Users/arpit/Desktop/fcie/v2/experiments/reports/v2_001b_r1/idsse_full_match.json#L109); they do not silently fail or clip coordinates.
4. **Kinematics Diagnostic Gates (Fail-Closed):**
   - For EVERY player in the active roster across the trailing `0.28 s` window up to `t_anchor`:
     - Backward difference speed `<= 15.0 m/s` (`KINEMATICS_GROSS_STEP_EXCEEDED` on spike, e.g., `37.273 m/s` spike reported in [V2_003P_R1.md:72](file:///C:/Users/arpit/Desktop/fcie/docs/v2/V2_003P_R1.md#L72); `KINEMATICS_POST_SPIKE_ABSTENTION` on post-spike frame).
     - Trailing componentwise Theil-Sen diagnostic valid (`>= 5` clean samples) and `speed <= 15.0 m/s` (`KINEMATICS_SPEED_GATE_EXCEEDED`).
   - Both `diagnostic_only = True` and `certified_trajectory = False` are mandatory; float velocities are NEVER converted to `fractions.Fraction` certified RTON paths inside the gate ([adapter.py:8-10](file:///C:/Users/arpit/Desktop/fcie/v3/rton/quality_gate/adapter.py#L8-L10)).

### 4.3 Roster Membership, `on_pitch`, Substitutions, Visible vs Active Count
- **Visible vs Actual Active Count:**
  - `visible_home_count` and `visible_away_count` count `valid[t, j] == True` slots at `t_anchor` and across the prefix.
  - `actual_active_count_confirmed` is `True` **ONLY** when `Match.provenance['roster_status'] == 'provider_documented'` and `on_pitch[t, j] in {0, 1}` is authoritatively populated ([invariants.py:77-78](file:///C:/Users/arpit/Desktop/fcie/v2/contracts/invariants.py#L77-L78)).
  - Currently, BOTH `metrica_game_1` (`4,060,168` slots) and `DFL-MAT-J03WMX` (`5,838,680` slots) have `on_pitch == -1` (`UNKNOWN`) everywhere.
- **Substitution / Overlap Guard:**
  - If the prefix window observes `> 11` players on either team (e.g., Metrica's `6` frames with `23` observed players) or the set of observed player IDs changes inside the prefix (`prefix_identity_stable == False`), emit `ROSTER_IDENTITY_UNSTABLE_OVERLAP` and exclude (`online_eligible = False`).
  - If `< 11` players are observed on either team across the prefix, emit `INCOMPLETE_ROSTER_NO_SILENT_DROP` and exclude (`online_eligible = False`), because without authoritative disciplinary/lineup records a missing player cannot be distinguished from a tracking dropout.
- **Strict vs Conditional Roster Routing:**
  - `strict_context_confirmed` REQUIRES `roster_membership_status == "provider_documented"` (`actual_active_count_confirmed == True`).
  - `assumption_conditional_context_unknown` accepts `roster_membership_status == "unknown"` ONLY when `visible_home_count == 11`, `visible_away_count == 11`, `prefix_identity_stable == True`, and `substitution_or_overlap_flag == False` across the full prefix, tagged `on_pitch_provenance = "unknown_assumed_from_stable_observed_22_prefix"`.

### 4.4 Ball XY / Z / In-Play & Ground-Pass Context Gates
- `ball_xy_valid == True` and `ball_conflict == False` at `t_anchor` (and across prefix if ball continuity is required; otherwise `BALL_POSITION_MISSING_OR_CONFLICT`).
- **IDSSE (`ball_z_valid=True`, `ball_in_play != -1`):**
  - If `ball_in_play_status == "inactive"` (`0`): EXCLUDE with `BALL_INACTIVE`.
  - If `ball_z_m > max_ground_ball_z_m` (`0.30 m`, aligned with [passing.py:29,144](file:///C:/Users/arpit/Desktop/fcie/v2/features/passing.py#L29)): EXCLUDE with `BALL_AIRBORNE_ABOVE_MAX_Z`.
  - If `ball_in_play_status == "active"` and `ball_z_m <= 0.30 m`: ground-ball & active-play predicates are **confirmed**.
- **Metrica (`ball_z_valid=False`, `ball_in_play=None`):**
  - Emit `BALL_Z_UNKNOWN` and `BALL_IN_PLAY_UNKNOWN`; CANNOT enter `strict_context_confirmed`. Eligible ONLY for `assumption_conditional_context_unknown` (`conditional_tier = "metrica_full_context_assumed"`).

### 4.5 Admissible Hypothetical Holder Evidence & Anti-Leakage Rules
RTON-toy.1.1 (`parse_plan`, [reference.py:346-348](file:///C:/Users/arpit/Desktop/fcie/v3/rton/oracle/reference.py#L346-L348)) requires a declared `initial_holder` and exact `ball_path == holder_path` over `[0, release_1]` (`min_dwell > 0`). Real tracking has `possession_team: None` and non-zero player-ball offsets (`V2-002A` median nearest-player distance `3.00-4.87 m`).
- **Causal Proximity Evidence (Strictly `t <= t_anchor`, zero event inspection):**
  - Compute `d_1 <= d_2` (nearest and second-nearest Euclidean distance from observed players to `ball_xy(t_anchor)` with deterministic lexicographic `player_id` tie-break).
  - Predeclared thresholds: `r_hold_max = 1.5 m`, `delta_ambig = 0.5 m`.
  - **`HOLDER_PROXIMAL_PREFIX_EVIDENCE`:** `d_1 <= r_hold_max` AND `(d_2 - d_1) >= delta_ambig` (and `d_1 <= r_hold_max` for at least `min_hold_prefix_frames`, e.g., `>= 2` trailing frames). Sets `candidate_player_id` and `candidate_team_id` with `assumption_status = "authoritative_control_absent_hypothetical_only"`.
  - **`HOLDER_AMBIGUOUS_CONTESTED`:** `d_1 <= r_hold_max` AND `(d_2 - d_1) < delta_ambig`. Sets `candidate_player_id = null`, `assumption_status = "no_holder_evidence"`.
  - **`HOLDER_NO_EVIDENCE_FREE_BALL`:** `d_1 > r_hold_max`. Sets `candidate_player_id = null`, `assumption_status = "no_holder_evidence"`.
  - **`HOLDER_BALL_MISSING`:** `ball_xy_valid == False`.
- **Forbidden Leakage:**
  - NEVER read `Match.events` (`Play`, `Pass`, `ShotAtGoal`, `Start`/`End` frames) to infer `initial_holder`, select anchors, or filter plans.
  - NEVER condition on chosen pass, pass outcome, or shot proximity.
  - When constructing synthetic RTON scenarios in Phase 2, `initial_holder` and `ball_path[0]` must be documented as explicit **counterfactual scenario hypotheses** (e.g., either gated to `HOLDER_PROXIMAL_PREFIX_EVIDENCE` anchors with explicit ball-to-holder anchor snap disclosure, or symmetric hypothetical evaluation without outcome conditioning).

---

## 5. Cohort Separation, Empty Strict Cohort Honesty & Conditional Alternative

### 5.1 Two Disjoint Eligible Cohorts (Never Conflated)
1. **`strict_context_confirmed`:** Requires ALL of:
   - `roster_membership_status == "provider_documented"` (`on_pitch` in `{0, 1}`, `actual_active_count_confirmed == True`)
   - `pitch_status == "provider_documented"`
   - `ball_xy_valid == True` AND `ball_z_status == "ground_confirmed"` (`ball_z_m <= 0.30 m`) AND `ball_in_play_status == "active"`
   - `attack_direction_status in ("provider_documented", "user_confirmed")` (unless explicitly waived by owner for Euclidean direction-neutral tests—even then, roster blocks!)
   - `prefix_complete == True` AND `prefix_quality_ok == True`
2. **`assumption_conditional_context_unknown`:** Explicitly labeled `ASSUMPTION_CONDITIONAL`, NEVER called confirmed:
   - Tier 1 (`idsse_partial_context_grounded`): IDSSE active ground-ball confirmed (`ball_in_play == active`, `ball_z_m <= 0.30 m`, `pitch_status == provider_documented`), stable observed `11v11` prefix, clean `0.28 s` kinematics, with `on_pitch` assumed from stable 22-player prefix and `attack_direction` unknown / Euclidean-neutral.
   - Tier 2 (`metrica_full_context_assumed`): Metrica dev match with `ball_xy_valid == True`, stable observed `11v11` prefix, clean `0.28 s` kinematics, with `pitch_dimensions`, `ball_z_m`, `ball_in_play`, `on_pitch`, and `attack_direction` explicitly assumed.

### 5.2 Honest Empty-Strict-Cohort Finding & Proposed Conditional Experiment
Because **both** `metrica_game_1` and `DFL-MAT-J03WMX` have `roster_membership = "unknown"` (`on_pitch == -1` for all `4,060,168` Metrica and `5,838,680` IDSSE slots) and `attack_direction = "unknown"`, **the `strict_context_confirmed` cohort will be EMPTY (`0` anchors) in both matches**. We MUST report `strict_cohort_empty: true`, `strict_cohort_count: 0` honestly—**we MUST NOT relax `strict_context_confirmed` to populate it.**

**Proposed Honest Alternative (Subject to Supervisor/Owner Approval):**
Execute a bounded **Limited Conditional Scenario Stress-Test** strictly inside `assumption_conditional_context_unknown` (`idsse_partial_context_grounded` on `DFL-MAT-J03WMX` + `metrica_full_context_assumed` on `metrica_game_1`), using the pre-approved operational ceilings (`10` anchors/match, `64` plans x `9` worlds x `3` horizons `{0.4, 1.0, 2.0} s`, max `34,560` pairs/method, `1` worker, `2 GiB` RAM, `60 s/anchor`, `30 min` total) as a finite engineering/transfer stress-test—**never claiming empirical validation, calibrated uncertainty, or causal identification**.

---

## 6. Outcome-Blind Ranking (`seed=3504`) & Separated Posthoc Horizon Availability

1. **Deterministic Outcome-Blind Ranking (Computed ONLY over `online_eligible` records):**
   - Hash input string (UTF-8): `f"{3504}|{match_id}|{period}|{anchor_source_frame_id}"`
   - Digest: `selection_rank_sha256 = hashlib.sha256(payload.encode("utf-8")).hexdigest()`
   - Deterministic total order within each `(match_id, cohort_assignment)`: sort ascending by `(selection_rank_sha256, period, anchor_source_frame_id)`.
   - Assign `cohort_rank = 1, 2, ...`:
     - Ranks `1..10`: `selection_role = "primary_top10"`
     - Ranks `11..20`: `selection_role = "reserve_frozen"`
     - Ranks `> 20`: `selection_role = "unselected_eligible"`
     - Ineligible records: `cohort_rank = null`, `selection_role = "excluded"`, and `reason_codes` frozen in the ledger.
2. **Strict Separation of Horizon Availability (`0.4 s`, `1.0 s`, `2.0 s`):**
   - During Stage 1 (online eligibility & `seed=3504` ranking), `horizon_check_stage = "not_evaluated_online"` and `horizon_availability = null`.
   - Only AFTER the primary top-10, frozen reserves, and exclusion ledger are sealed does Stage 2 (`read_posthoc_horizon_window`, offline posthoc eval) inspect `(t_anchor, t_anchor + H]` in the same period for `H in {0.4, 1.0, 2.0} s` (`step_offset` `{10, 25, 50}` at `25 Hz`, `horizon_time_tolerance_s = 0.04 s` per [forecasting_baselines.py:27-28](file:///C:/Users/arpit/Desktop/fcie/v2/research/forecasting_baselines.py#L27-L28)).
   - If a primary anchor hits period end (`HORIZON_PERIOD_TRUNCATED`) or a future tracking gap (`HORIZON_FUTURE_GAP`) or future missing player (`HORIZON_FUTURE_MISSING_ROSTER`), **its `online_eligible` status and rank are NEVER retroactively changed**; attrition is reported transparently and any reserve promotion (if pre-authorized) follows the already-frozen `reserve_frozen` order (`11, 12, ...`) with full matched-cohort accounting.
