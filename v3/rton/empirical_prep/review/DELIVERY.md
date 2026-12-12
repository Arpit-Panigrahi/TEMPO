# R07-D Delivery: Independent Protocol Review & Falsification Plan

**Assigned Exclusive Directory:** `v3/rton/empirical_prep/review/**`  
**Role:** Independent protocol review, falsification plan, metric schema, claim ledger, R07-B/C gate checklist, and post-approval pilot work split.  
**Execution Status:** Preparatory documentation and evidence ONLY. Zero production code edits, zero test runs, zero raw match scans, zero empirical execution, zero data acquisition.

## Deliverables
- [PROTOCOL_REVIEW.md](PROTOCOL_REVIEW.md) — Grounded baseline audit, methodological/engineering challenges (including positive-dwell `ball_path` degeneracy, roster mismatch, empty strict Metrica cohort, budget asymmetry, and sampling/horizon biases), resource/reserve/hard-stop design, staged experiment plan, supervisor-decision contradictions, and 4-thread post-approval pilot split.
- [FALSIFICATION_PLAN.md](FALSIFICATION_PLAN.md) — Preregisterable falsification checks `F1–F8` (joint inclusion in relaxed, world-set monotonicity, cap-interval coverage, canonical keys, matched denominators, match/horizon-paired motion error, abstention/missingness + anti-degeneracy audit, causal prefix canary).
- [METRIC_SCHEMA.json](METRIC_SCHEMA.json) — Machine-readable schema separating Layers `L1–L4` with numerators, denominators, clustering (`anchor` nested in `match_id`), and descriptive-only uncertainty rules.
- [CLAIM_LEDGER.md](CLAIM_LEDGER.md) — Permitted vs prohibited claims table.
- [R07_BC_GATE_CHECKLIST.md](R07_BC_GATE_CHECKLIST.md) — Independent review checklist for R07-B/C deliverables after stabilization.
- [evidence/pre_state.json](evidence/pre_state.json) & [evidence/post_state.json](evidence/post_state.json) — Pre/post `git HEAD`, `git status`, and SHA-256 verification across 42 inspected reference files.

## What Cannot Be Established From Available Local Files
1. **`R06-C` report:** Not present in local workspace (`v3/`, `docs/`, `v2/experiments/reports/`).
2. **Full historical V2 preservation (`5,451`-entry manifest):** Reported missing in `v3/rton/acceptance/final_035_engineering/DELIVERY.md:10` (plus 8 files `>20 MiB` unhashed in `large-skips.json:1-34`).
3. **Authoritative match metadata gaps:** Official provider checksums (`official_checksum_verified=False`), Metrica physical pitch dimensions (`assumed_105x68_m`), `on_pitch` substitution membership (`100%` unknown), `attack_direction` (`unknown`), and `possession_team` (`None`).
4. **Concurrently drafted R07-B/C deliverables:** Intentionally excluded from dependency until frozen.
5. **Calibrated uncertainty / human construct validity:** `calibrated_error_radius: None` (`v3/rton/kinematics/quality.py:1121`) and `0` human labels (`docs/v2/ANNOTATION_V0_1.md:3`).
