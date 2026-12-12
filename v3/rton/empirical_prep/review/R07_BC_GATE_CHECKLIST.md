# Independent Gate Checklist for Reviewing R07-B & R07-C Deliverables (After Stabilization)

Use this checklist **only after** R07-B (e.g., scenario/world/plan generators) and R07-C (e.g., anchor/manifest/adapter prep) freeze. Do not waive any `CRITICAL` gate without documented supervisor decision.

## Gate 1 — Scope, Integrity & Provenance
- [ ] **G1.1** Zero edits to frozen V1/V2/V3 source code (`integration/certified_v1_1.py`, `physics/certified_v1_1.py`, `baselines/production_adapter.py`, `quality_gate/adapter.py`), frozen oracle, tests, raw match data, or existing reports.
- [ ] **G1.2** `git HEAD` unchanged (`45337adf42b6a40a453b9628059c8e3caf78fc55`), zero `__pycache__` / `.pytest_cache` artifacts created (`python -B -p no:cacheprovider`), zero network/installs/raw-match full dumps.
- [ ] **G1.3** Pre- and post-run SHA-256 verification recorded cleanly with exact commands and exit codes.

## Gate 2 — Causal & Outcome-Blind Hygiene (`CRITICAL`)
- [ ] **G2.1** Anchor selection uses **zero** future frames (`t > anchor_time_s`), **zero** `Match.events`, **zero** chosen-pass outcomes, and **zero** shot/goal conditioning (`sampling.py:1-4`, `quality_gate/adapter.py:11-18`).
- [ ] **G2.2** Seed 3504 ranking uses deterministic `SHA256(seed|match|period|frame)` with exact documented field encoding and zero post-hoc cherry-picking.
- [ ] **G2.3** Future-perturbation canary (`F8`) passes bit-identically.

## Gate 3 — Epistemic & Type Boundaries (`CRITICAL`)
- [ ] **G3.1** **Zero `float -> Fraction` auto-promotion** of noisy measurements (`quality_gate/adapter.py:8-10, 114-120`); exact rationals used strictly for declared/constructed scenario hypotheses with explicit `path_origin` provenance.
- [ ] **G3.2** `calibrated_error_radius` remains `None` / uncalibrated unless derived on a separate held-out Calibration split of unseen matches (`quality.py:1121-1125`).
- [ ] **G3.3** Strict context-confirmed cohort vs assumption-conditional (`context_unknown`) cohort are strictly separated; **Metrica strict cohort is reported honestly as `0` (empty)** unless supervisor formally changes the contract.

## Gate 4 — Roster, Degeneracy & Budget Parity (`CRITICAL`)
- [ ] **G4.1** Roster handling explicitly reconciles `28` (Metrica) / `40` (IDSSE) roster slots vs `22` observed players (and rejects/handles Metrica's `6` 23-player frames) per supervisor-approved rule—no silent player dropping (`quality.py:15`).
- [ ] **G4.2** Fixed-`ball_path` vs 9-world perturbation interaction is explicitly addressed or diagnosed (`F7` anti-degeneracy check included; no unacknowledged `>95%` hold-equality `INVALID` collapse).
- [ ] **G4.3** Candidate (`evaluate_network`) and baseline (`compare_production`) receive identical `(anchor, horizon, plan, world)` tensors and matched pair/block budgets (`F5`), with `H = 0.4 s` `min_dwell` feasibility verified.

## Gate 5 — Statistical & Claim Discipline
- [ ] **G5.1** Zero p-values, zero hypothesis tests, zero `N=34,560` i.i.d. claims; metrics grouped by anchor within `(match_id, horizon_s, cohort)` per `METRIC_SCHEMA.json`.
- [ ] **G5.2** All prohibited claims in `CLAIM_LEDGER.md` are absent from docs, docstrings, and emitted JSON metadata.
