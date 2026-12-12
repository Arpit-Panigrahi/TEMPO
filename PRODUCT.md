# Product

<!-- impeccable:product-schema 1 -->

## Platform

web

## Users

Primary users: Elite Football Tactical Analysts, Head Coaches (Premier League / UEFA Champions League tier), and Sporting Directors.
Secondary users: Data Scientists and Opposition Scouts.

## Product Purpose

TEMPO (Tactical Emergence & Multi-agent Predictive Orchestrator) is an open-source tactical analysis platform exploring structural causal modeling and counterfactual simulation for football tracking data. It ingests 25 FPS tracking data to analyze candidate defensive rupture sequences, evaluate alternative defender positions under uncalibrated physics and multi-agent simulation policies, and quantify modeled changes in pitch control and space creation.

Success means: A head coach or analyst in the film room can identify candidate inflection moments before a goal or shot (e.g. 4.28s lookback window), drag a defender to an alternative position, and instantly see re-calculated physics pitch control and space metrics under explicit simulation assumptions.

## Positioning

Unlike traditional tools which focus primarily on descriptive frequencies ($xG$, touch heatmaps), TEMPO investigates **counterfactual tactical simulation**—evaluating how alternative defensive actions alter modeled spatial control while rigorously distinguishing modeled sensitivity from validated population causal effects.

## Operating Context

- Pre-match opposition scouting and post-match tactical debriefs in club film rooms.
- High-pressure matchday halftime reviews on tablets/touchscreens.
- High-density multi-monitor workstations and laptops.

## Capabilities and Constraints

- 25 FPS Metrica tracking ingestion normalized to FIFA 105m × 68m coordinates.
- Continuous spatial pitch control baseline (fastest-arrival logistic baseline inspired by Spearman 2018).
- Retrospective shot-conditioned candidate Domino detector and fixed-context illustrative depth-hold evaluation (attackers/teammates unreactive).
- Multi-page HTML5 Canvas studio (`/matches`, `/structure`, `/warroom`, `/analytics`, `/coach`, `/admin`) served over loopback by default.
- Optional server-side Google Gemini narration (explicit user/coach trigger only; admin-authenticated key management; zero client-side key leakage).
- **Current Constraints:** No calibrated xG model, no reactive multi-agent counterfactual policy, and no stochastic rollout engine yet; War Room scenario transfer is deferred to Phase 06.

## Brand Commitments

- Name: TEMPO (Tactical Emergence & Multi-agent Predictive Orchestrator).
- Aesthetic: Machine Football × Obsidian Slate.
- Voice: Authoritative, clinical, mathematical, honest about observed vs. modelled vs. illustrative quantities. Zero decorative AI slop.

## Evidence on Hand

- Real tracking sample: Metrica Sports Game 1 (`data/metrica/`, ignored by git) plus deterministic synthetic Metrica-format test fixtures (`tests/synthetic_fixture.py`).
- Episode 07 retrospective candidate diagnostic: candidate inflection at Frame 143 (`4.28s` lookback before shot at Frame 250), Away Defender #21; note that naive fixed-context freezing increases shot-zone PPCF (`0.387 -> 0.433`) when unreactive dynamics are held constant, motivating Phase 07–08 feasible/reactive simulation.
- Local unit and API/security regression tests (`tests/test_metrica_pipeline.py`, `tests/test_scm_and_catalog.py`, `tests/test_security_audit.py`). See `docs/ENGINEERING_STATUS.md`.

## Product Principles

1. **Causality over Correlation:** Every metric must link to an actionable decision or spatial consequence, not generic volume counts.
2. **Instant Executive Scanability:** Coaches must grasp the tactical breakdown in under 3 seconds; depth is available upon click, never in visual noise.
3. **No Decorative Slop:** Every pixel, line, badge, and vector must represent physical turf, tracking coordinates, or causal probabilities.
4. **Physical Pitch Truth:** The 105:68 FIFA pitch aspect ratio and player velocities must never be distorted or compromised for decorative framing.
