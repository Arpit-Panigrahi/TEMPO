# RTON Empirical Prep — Eligibility & Bounded I/O Delivery (Batch 04-P / R07)

**Owner Scope:** Exclusive preparatory documentation and machine-readable schemas/audit artifacts under `v3/rton/empirical_prep/eligibility/**` only.  
**Status:** Preparation Complete — **Ready for Supervisor Contract Reconciliation Only** (No empirical runs, no anchor scans, no raw XML/CSV reads, no code edits).

---

## 1. Delivered Artifacts

| Artifact | Purpose | Path |
| :--- | :--- | :--- |
| **Eligibility & Bounded Read Spec** | Versioned specification (`rton.empirical_prep.eligibility.v1` + `rton.bounded_window.v1`) with V2/V3 path/line citations | [`ELIGIBILITY_SPEC.md`](file:///C:/Users/arpit/Desktop/fcie/v3/rton/empirical_prep/eligibility/ELIGIBILITY_SPEC.md) |
| **Bounded Window Schema** | JSON Schema (Draft 2020-12) enforcing cutoff, no whole-match loading, no event/future leakage, and I/O bounds | [`bounded_window_reader.schema.json`](file:///C:/Users/arpit/Desktop/fcie/v3/rton/empirical_prep/eligibility/bounded_window_reader.schema.json) |
| **Eligibility Ledger Schema** | JSON Schema (Draft 2020-12) for online eligibility, reason codes, cohort separation, `seed=3504` ranking, and separated posthoc horizons | [`eligibility_ledger.schema.json`](file:///C:/Users/arpit/Desktop/fcie/v3/rton/empirical_prep/eligibility/eligibility_ledger.schema.json) |
| **Source Provenance Audit** | Metadata-only audit of `metrica_game_1`, `DFL-MAT-J03WMX`, unacquired IDSSE matches, checksums, and license status | [`source_provenance_audit.json`](file:///C:/Users/arpit/Desktop/fcie/v3/rton/empirical_prep/eligibility/source_provenance_audit.json) |
| **Synthetic Test Cases** | 10 synthetic metadata-only test scenarios covering strict vs conditional cohorts, no-silent-drop, gross-speed spike, leakage, and horizons | [`synthetic_test_cases.json`](file:///C:/Users/arpit/Desktop/fcie/v3/rton/empirical_prep/eligibility/synthetic_test_cases.json) |
| **Integrity Ledger** | Pre/post `git HEAD` and SHA-256 verification of untouched repo files + new `eligibility/**` outputs | [`integrity_pre_post.json`](file:///C:/Users/arpit/Desktop/fcie/v3/rton/empirical_prep/eligibility/integrity_pre_post.json) |

---

## 2. Key Gating Decisions for Later Implementation

1. **Strict Cohort Empty Declaration:** Under current V2 contracts (`on_pitch == -1` everywhere, `roster_status == "unknown"`, `attack_direction == "unknown"`), `strict_context_confirmed` has **0 eligible anchors** in both `metrica_game_1` and `DFL-MAT-J03WMX`. Later implementation MUST report `strict_cohort_empty: true` and MUST NOT relabel `assumption_conditional_context_unknown` as confirmed.
2. **Two-Tier Conditional Alternative:** Route `DFL-MAT-J03WMX` into `idsse_partial_context_grounded` (confirmed `ball_in_play=active`, `ball_z_m <= 0.30 m`, `pitch=provider_documented`; assumed stable `11v11` active roster + Euclidean-neutral direction) and `metrica_game_1` into `metrica_full_context_assumed` (assumed `pitch`, `ball_z`, `ball_in_play`, and stable `11v11` roster).
3. **No Silent Opponent Dropping & Kinematics Fail-Closed:** Any missing player slot, `23`-player overlap (`6` Metrica frames), or `> 15.0 m/s` step/speed anomaly (`37.273 m/s` spike) inside the `0.28 s` trailing window fails closed (`excluded_ineligible`) without clipping or dropping defenders.
4. **Causal Leakage Barrier:** `read_prefix_window` (`caller_role = "online_eligibility"`) rejects `horizon_window_s != None`, `include_events != False`, and any sample `> prefix_cutoff.max_timestamp_s`. Horizon availability (`0.4 s`, `1.0 s`, `2.0 s`) is evaluated strictly post-selection in `read_posthoc_horizon_window`.
5. **Outcome-Blind Selection (`seed=3504`):** Deterministic `SHA256("3504|{match_id}|{period}|{source_frame_id}")` over the `online_eligible` pool freezes top-10 primary anchors, ordered reserves (`11..20`), and exclusions before any posthoc horizon check or scenario evaluation.
6. **Hypothetical Holder Evidence:** Because `possession_team` is `None` in both providers and IDSSE events have `-0.37 +/- 1.82 s` (max `27.34 s`) lag, holder candidacy is strictly prefix-proximal (`HOLDER_PROXIMAL_PREFIX_EVIDENCE` vs `HOLDER_AMBIGUOUS_CONTESTED` vs `HOLDER_NO_EVIDENCE_FREE_BALL`) and never uses event outcomes, pass selection, or shot proximity.

---

## 3. Blockers Requiring Supervisor / Owner Approval Before Any Pilot Execution

1. **B1 — Empty Strict Cohort & Conditional Experiment Sign-Off:** Owner/supervisor must explicitly authorize running the Phase 2 limited pilot strictly as an **`ASSUMPTION_CONDITIONAL` scenario stress-test** (given `strict_context_confirmed` is empty `0/0`) rather than an empirical confirmation study.
2. **B2 — Unverified Publisher Checksums & Metrica Rights:** `official_checksum_verified` is `False` for both `metrica_game_1` and `DFL-MAT-J03WMX`; `metrica_game_1` rights remain `unknown_local_evidence_absent`; Figshare API/DOI remains blocked (`HTTP 403` / Cloudflare). Owner must confirm whether local internal-only dev/transfer use is authorized without external redistribution.
3. **B3 — Bounded Window Backend Implementation:** Current V2 loaders (`metrica.py`, `idsse.py`, `catalog.py`) load entire matches (`~489-512 MiB` RAM, `~55-141 s`). Phase 2 implementation needs supervisor authorization to build a read-only indexed slice/memmap reader (and decide whether `v2/runtime/cache/` or a new versioned sidecar index is permitted, noting `V2_002A.md:4` open `E-M2` note).
4. **B4 — Hypothetical Holder & Scenario Plan Construction Policy:** Supervisor must reconcile with sibling R07 threads how `initial_holder` and `64` plans x `9` worlds are parameterized when `holder_evidence` is `HOLDER_NO_EVIDENCE_FREE_BALL` or `HOLDER_AMBIGUOUS_CONTESTED` (e.g., restrict to `HOLDER_PROXIMAL_PREFIX_EVIDENCE` anchors vs explicit counterfactual snap/ball-holder sweep), and confirm operational ceilings (`10` anchors/match, `34,560` pairs/method, `1` worker, `2 GiB`, `60 s/anchor`, `30 min`) for the conditional cohort.
5. **B5 — Attack Direction Policy:** Confirm whether RTON pilot evaluations remain strictly **Euclidean direction-neutral** (`attack_direction = "unknown"` preserved) or require owner per-half `user_confirmed` declarations.
