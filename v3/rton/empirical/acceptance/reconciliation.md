# RTON Empirical Preparation & Acceptance Reconciliation (`rton.empirical.acceptance.v1`)

**Scope & Authority:** Independent reconciliation and acceptance specification under `v3/rton/empirical/acceptance/**` (Batch 04-I / R08-D). Reconciles stabilized R07-B (`eligibility/`), R07-C (`scenarios/`), and R07-D (`review/`) documents, the accepted mathematical report (`v3/rton/acceptance/final_035_math/candidate_report.json`), frozen RTON-toy.1.1 APIs, and the supervisor R06-C reconciliation.

**Epistemic Boundary:** This document separates **(A) Design & Specification Reconciliation** from **(B) Observed Self-Test Outcomes**. No empirical match data (`metrica_game_1`, `DFL-MAT-J03WMX`) was read, scanned, or executed; no scientific validity, calibrated uncertainty, football pass success, possession, or causal claims are made.

---

## 1. Baseline Grounding & R06-C / Batch 03.5 Reconciliation

### 1.1 Accepted Mathematical & Engineering Baseline
- **`final_035_math/candidate_report.json`:** `contract == "RTON-toy.1.1"`, `final_acceptance == false`, `passed == true`, `source_stable == true`, `historical_raw_engine == "36/37, exit 1; not rewritten"`, `raw_policy_classification.passed == true` (86 raw comparisons with `raw_exit == 1` strictly explained by `malformed_plan_5`), `47` policy checks, `8` provenance networks, `9` callbacks, `18` quality adapter gates, `25` baseline partition/cap gates. Do **not** rewrite `final_acceptance: false`.
- **R07-C Observation Confirmed:** No local `R06-C` report file exists in `v3/`, `docs/`, or `v2/experiments/reports/`. Its governance constraints enter solely through the supervisor's reconciliation in the Batch 04-I task prompt.
- **V3/V2 Engineering Baseline:** V3 combined suite `572 passed, 1 skipped` (intentional legacy parity skip via `RTON_RUN_CANDIDATE_PARITY=0`); R07-A historical verification matched `5,451` unique paths (including 8 large files) and `5,550` union paths (`216` unverified due to 2 GiB aggregate cap); V2 tests were previously blocked by cache prohibition (now explicitly clarified for isolated synthetic V2 fixture testing under R08-A only).
- **Frozen RTON-toy.1.1 Stack (Untouched):**
  - `v3/rton/integration/certified_v1_1.py` (`evaluate_execution`, `evaluate_network`)
  - `v3/rton/engine/contract_v1_1.py`, `sequence.py`, `network_v1_1.py`
  - `v3/rton/physics/certified_v1_1.py`, `exact_v1_1.py`, `primitives.py`
  - `v3/rton/baselines/production_adapter.py`, `comparator.py`
  - `v3/rton/quality_gate/adapter.py`, `v3/rton/kinematics/quality.py`

---

## 2. Explicit Resolution of Specification Contradictions

### 2.1 R07-D Claim: "`>= 8/9` Worlds Forced `INVALID` When Focal Varies" (`PROTOCOL_REVIEW.md:60-64, 143`)
- **R07-D Draft Claim:** Stated that perturbing focal actors' initial position or CV velocity across 9 worlds algebraically forces at most 1 of 9 worlds to satisfy `ball == holder`, making `>= 8/9` worlds `INVALID` and `R` forced to `INVALID`.
- **Reconciliation (Precise Mathematical Condition):** That statement is **only true if the focal actor's actual CV path in those worlds differs from the fixed `ball_path` during a positive-duration hold interval** (or differs in position at `t=0` for `[0, 0]`, or at reception instant `t=receive`). It is **NOT** a generic theorem across all possible multi-world perturbations:
  1. If `release_0 == 0` and only the initial holder `A`'s **velocity** is perturbed across 9 worlds (keeping `A(0)` equal to `ball(0)` and receiver `B` unperturbed), the initial hold `[0, 0]` is a singleton check (`_times(ball, A, 0, 0) == [0]`) and passes in all 9 worlds!
  2. If a world perturbation modifies only non-held players or creates duplicate focal trajectories across a subset of worlds (e.g., 4 of 9 worlds share `B`'s path), fewer than 8 worlds fail hold equality.
  3. **Frozen Minimal Sensitivity Design:** Keeps **all focal-team paths identical across all 9 worlds** (`nominal` + 4 common opponent position shifts `+/- 1/4 m` + 4 common opponent velocity shifts `+/- 1/4 m/s`, ordered `nominal, +x_pos, -x_pos, +y_pos, -y_pos, +x_vel, -x_vel, +y_vel, -y_vel`). Structural equality collapse (e.g., `1 cm = 1/100 m` focal perturbation on a positive hold) is documented and tested as a **separate synthetic regression**, not mixed into the main defender-only sensitivity run and not overclaimed as universal across all possible perturbations.

### 2.2 Pilot Scope & Ceilings (`ELIGIBILITY_SPEC.md` & `eligibility_ledger.schema.json` vs Supervisor / Reviewer Reconciliation)
- **Draft R07-B/C Conflict:** `ELIGIBILITY_SPEC.md:193` and `scenarios/SPECIFICATION.md:62-64` budgeted **20 anchors total** (`10` Metrica + `10` IDSSE) -> `20 * 64 * 9 * 3 = 34,560` scheduled pairs/method (`<= 69,120` baseline block checks). `eligibility_ledger.schema.json:108,122` hardcoded `anchors_per_match: 10`, `max_pairs_per_method: 34560`.
- **Reconciliation (Narrower Future Conditional Pilot Scope):**
  - **Primary Conditional Pilot Target:** **IDSSE `DFL-MAT-J03WMX` ONLY**, **max `10` anchors**, **max `17,280` scheduled pair slots PER method** (`10 * 64 * 9 * 3 = 17,280`), **`<= 34,560` block slots for baseline** (`2 * 17,280 = 34,560`), horizons `{2/5, 1, 2}` s (`0.4, 1.0, 2.0` s), `1` worker, `2 GiB` RAM, `60 s/anchor`, `30 min` total.
  - **Metrica (`metrica_game_1`):** Preserved in provenance inventory only, **deferred** pending rights resolution and missing context (`ball_in_play=None`, `ball_z_m=None`, `pitch_status="assumed"`). No new data acquisition.
  - **Note on Existing Draft Schemas:** Draft schemas under `v3/rton/empirical_prep/**` are NOT edited in this batch; any cross-module acceptance check for the conditional pilot enforces the narrower `<= 10` IDSSE anchors / `<= 17,280` pairs per method / `<= 34,560` baseline block slots ceiling.

### 2.3 Strict Cohort, Roster & Holder Boundaries (No Measured Anchor Scan)
- **Metadata Finding (`source_provenance_audit.json`):** `DFL-MAT-J03WMX` has `on_pitch == -1` across all `5,838,680` slots (`roster_membership == "unknown"`) and `attack_direction == "unknown"`. `metrica_game_1` additionally lacks `ball_z_m` and `ball_in_play`.
- **Reconciliation:**
  - `strict_context_confirmed` **cannot be established from recorded metadata**; no actual eligible count has been measured because no full-match scan was run (and must not be run here).
  - IDSSE has recorded `ball_in_play` and `ball_z_m` capability (`provider_documented` pitch `105 x 68 m`), so a specific anchor in an authorized future conditional run must causally confirm `ball_in_play == active` and ground proxy `ball_z_m <= 0.30 m` (`3/10` m).
  - **No Silent Inference:** A conditional pilot requires an **explicit owner-approved stable declared `11v11` identity roster** and **hypothetical initial holder**, NEVER inferring membership from observed 22 players or possession from ball proximity, and NEVER inferring attack direction (Euclidean direction-neutral geometry only).
  - **Synthetic vs Real:** Batch 04-I implements and tests assumed contexts with **synthetic fixtures only**. It does **NOT** approve real roster, holder, or source rights, does **NOT** read actual frame windows, and does **NOT** execute any pilot.

### 2.4 Draft Schemas (`rton.bounded_window.v1` & `rton.empirical_prep.eligibility.v1`) vs Agreed Additive Handoff (`rton.empirical.prefix.v1`)
The prompt specifies an additive internal synthetic handoff contract (`version = "rton.empirical.prefix.v1"`) for R08-B/C/D without editing existing R07 draft schemas. Key differences reconciled:

| Field / Aspect | R07 Draft Schemas (`bounded_window_reader` / `eligibility_ledger`) | Agreed Additive Handoff (`rton.empirical.prefix.v1`) | Acceptance Rule |
| :--- | :--- | :--- | :--- |
| **Schema Version** | `"rton.bounded_window.v1"` / `"rton.empirical_prep.eligibility.v1"` | `"rton.empirical.prefix.v1"` | Both versions explicitly recognized; additive handoff strictly validated for B/C/D synthetic boundary. |
| **Source Kind / Match ID** | `match_id` enum restricted to `["metrica_game_1", "DFL-MAT-J03WMX"]` | `source_kind: "synthetic_fixture"` + free `match_id: str` | Reject real-data claims masquerading as `synthetic_fixture`; real sources emit `BLOCKED_EVALUATION`. |
| **`period` & `source_frame_id`** | Integer (`period >= 1`, `source_frame_id >= 0`) | Strings (`period: str`, `source_frame_id: str`) | Consistently use `source_frame_id` everywhere (never canonical array index as ID); distinct index metadata allowed separately. |
| **Numeric Encoding** | JSON `number` (`timestamp_s`, `max_timestamp_s`, `xy_m`) | **Strict reduced rational strings** (`cutoff_s`, `t_s`, `x_m`, `y_m`, `n/d` with `d > 0`, `n/1` for ints) | Reject JSON floats, bools, NaN/Inf, unreduced/malformed tokens; convert to `Fraction` for quality diagnostics without changing scenario math. |
| **Roster Shape** | Array of `PlayerDescriptor` in `bounded_window` | Mapping `{player_id: team_id}` (exact two-team non-empty strings) | Matches frozen `RTON-toy.1.1` `config["roster"]` directly; zero omitted required players in every frame. |
| **Eligibility / Cohort** | `online_eligible: bool` + `cohort_assignment` | `eligibility: "ELIGIBLE" | "EXCLUDED" | "BLOCKED"` + `cohort` + `holder_id: str | null` + `context` + `reason_codes` | Fail-closed consistency: `ELIGIBLE` cannot carry `excluded_ineligible`; `BLOCKED` required on real source pending policy. |
| **Frames** | `WindowFrame` with `row_present`, `ball`, `players` | Chronological `<= cutoff_s`, `players: {id: {x_m, y_m, xy_valid}}`, `ball: {...}` | Exact encodings of observations (not physical truth); zero future frames (`t_s > cutoff_s`). |

### 2.5 R07-B JSON Schema Parse != Full Semantic Validation
JSON Schema Draft 2020-12 validation (`bounded_window_reader.schema.json`, `eligibility_ledger.schema.json`) only checks structural types, required keys, and enum membership. It **cannot** verify:
- Strict reduced rational string canonicalization (`n/d`, `gcd(|n|, d) == 1`, `d > 0`, no floats/bools);
- Chronological monotonicity of frames and dual cutoff enforcement (`t_s <= cutoff_s` and `source_frame_id` consistency);
- Complete roster presence in every frame with zero silent opponent dropping;
- Exact `SHA256("3504|{match_id}|{period}|{source_frame_id}")` ranking integrity;
- Causal prefix quality diagnostics (`v3.rton.kinematics.quality` / `v3.rton.quality_gate.adapter`) and non-mutation of caller inputs;
- Consistency between `cohort`, `eligibility`, `context`, and `reason_codes`.
Therefore, the acceptance harness implements full semantic validators beyond schema parsing.

### 2.6 Frozen Quality Gate Provenance & `BLOCKED_EVALUATION` Boundary
- `v3/rton/quality_gate/adapter.py` (`admit_toy_world`) is strictly for **independently declared exact rational toy worlds** (`path_origin == "explicit_rational_declaration"`), emitting `inferred_from_measurements: false`.
- **Forbidden Relabeling:** Measurement-derived CV proposals (`proposal_origin == "prefix_measurement_derived"`, quantized onto `g_p=1/100 m`, `g_v=1/100 m/s`) MUST **never** be passed to `admit_toy_world` with `path_origin="explicit_rational_declaration"` or forced `complete=True`/`quality_ok=True` flags.
- **Real Source Status:** Evaluation on real tracking sources (`metrica_game_1`, `DFL-MAT-J03WMX`) is **`BLOCKED_EVALUATION`** pending an owner-approved measurement provenance admission contract. Synthetic fixtures may exercise the frozen engine via honest declared synthetic scenarios with explicit fixture provenance outside `scenario_world` (since `scenario_world` rejects extra keys with `EXTRA_STATE_FLAG`).

### 2.7 Exact Estimator, Quantization, Toy Physics & Stationary/CV Separation
- **CV Generation Only:** Main minimal pilot uses CV proposal generation only (latest valid sample `<= anchor` and latest `<= anchor - 1/5 s`, both within `<= 1/25 s` of target, actual `dt > 0`, no future interpolation, quality gate separately passing). Stationary vs CV forecast comparison is a **separate future descriptive study** with separate denominators — never pool or compare raw candidate counts across stationary vs CV as method quality.
- **Quantization Lattice:** `Q_g(z) = g * round_ties_even(z / g)` with `g_p = 1/100 m`, `g_v = 1/100 m/s`, `g_t = 1/20 s`. Source timestamps are **not** rounded for estimator `dt`.
- **Provisional Toy Config:** `contact_radius = 1/2`, `capture_speed_limit = 12`, `min_dwell = 1/5`, generator max flight speed `15`, first `release = 0`, `C=A` allowed in 2-pass, no defender-dependent candidate exclusions. At `H = 2/5` (`0.4 s`), 2-pass chains require at least `2*(1/20) + 2*(1/5) = 1/2 s > 2/5 s`, so **zero two-pass candidates** is the exact expected result.
- **Canonical Plan Identity & Endpoint Dedup:** Sorted UTF-8 JSON without whitespace, `ID = SHA256(canonical_without_id)`, ranking `SHA256("3504|{anchor_key}|{canonical_plan}")` (top 64 bounded), `first_action_key` matching `v3/rton/engine/network_v1_1.py:action`, terminal reception `(x, y)` deduplicated within first-action group for `first_action_bounds` while preserving distinct schedules as separate `per_plan` IDs.

---

## 3. Mandatory Blockers & Contract Decisions Needing Owner Approval

1. **BL-1 (Measurement Provenance Admission Contract):** Frozen `quality_gate/adapter.py` blocks `path_origin != "explicit_rational_declaration"`. Owner must approve a versioned admission contract for `prefix_measurement_derived` proposals before any real-data evaluation (currently `BLOCKED_EVALUATION`).
2. **BL-2 (Authoritative Roster, Initial Holder & Rights for `DFL-MAT-J03WMX`):** `on_pitch == -1` everywhere (`40` squad slots vs `22` observed), `possession_team is None`, `official_checksum_verified == False`. Owner must explicitly approve a stable declared `11v11` roster rule, hypothetical initial holder rule, Euclidean direction-neutrality, and internal research use rights before any IDSSE pilot.
3. **BL-3 (Bounded Window Reader I/O Proof on Real Storage):** Current V2 loaders (`metrica.py`, `idsse.py`, `catalog.py`) load entire matches (`~489-512 MiB` RAM) and V2 `arrays.npz` is zip-compressed. Real pilot execution is **blocked** until an actual bounded reader backend passes byte/RSS bounds, zero whole-match deserialization, and future-mutation canary invariance proofs (unsupported real storage blocks pilot).
4. **BL-4 (Pilot Scope & Parameter Preregistration Lock):** Confirm narrower IDSSE-only pilot (`<= 10` anchors, `<= 17,280` pairs/method, `<= 34,560` baseline block checks, horizons `{2/5, 1, 2}` s, CV-only, defender-only 9-world shifts, provisional config `r=1/2, cap=12, dwell=1/5, gen_max_speed=15`) and confirm proceeding despite `final_035_engineering` `NO-GO` and missing local `R06-C` artifact.
5. **BL-5 (Post-Freeze R08-B / R08-C Gate):** Before integrated execution, supervisor/acceptance must run the cross-module acceptance suite against the frozen R08-B and R08-C APIs (see `CROSS_MODULE_ACCEPTANCE_PLAN.md`).

---

## 4. Separation of Design Analysis vs Observed Self-Test Outcomes

- **Design / Specification Analysis (Sections 1–3 above):** Derived by inspecting frozen V3 source code, R07 preparatory documents, `candidate_report.json`, and supervisor reconciliation rules. Does not constitute empirical validation.
- **Observed Self-Test Outcomes:** Recorded separately in `v3/rton/empirical/acceptance/evidence/<run_id>/` by `run_selftest.py` using strictly synthetic fixtures, independent hand-math checks, mocks, and honest declared synthetic scenarios on frozen V3 production APIs.
