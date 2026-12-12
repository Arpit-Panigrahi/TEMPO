# TEMPO Engineering Status & Phase Gate Log

> Authoritative local engineering status following Phase 00–01 execution. Distinguishes **implemented & tested** behavior from **illustrative** demonstrations and **planned** phases.

---

## 1. Phase Status Summary

| Phase | Scope | Status | Key Evidence |
| :--- | :--- | :--- | :--- |
| **Phase 00** | Reproducibility, dependencies, offline synthetic fixture, test isolation | **DONE** | [`pyproject.toml`](../pyproject.toml), [`requirements.txt`](../requirements.txt), [`tests/synthetic_fixture.py`](../tests/synthetic_fixture.py), [`tests/test_security_audit.py`](../tests/test_security_audit.py) |
| **Phase 01** | Evidence integrity, scoring/identity/shape fixes, Coach & Export alignment, P0 security | **DONE** | [`src/tempo/causal/scm_domino.py`](../src/tempo/causal/scm_domino.py), [`src/tempo/data/episode_catalog.py`](../src/tempo/data/episode_catalog.py), [`app/server.py`](../app/server.py), [`app/static/matches.js`](../app/static/matches.js), [`app/static/admin.html`](../app/static/admin.html) |
| **Checkpoint 01R** | Corrective hardening: offline/env test isolation, missing-data kinematics/PPCF, separate narration store, unified coordinate/identity logic, UI/doc hygiene | **PASS (Phase 02 Gate Cleared)** | [`tests/conftest.py`](../tests/conftest.py), [`src/tempo/data/metrica_io.py`](../src/tempo/data/metrica_io.py), [`src/tempo/analytics/pitch_control.py`](../src/tempo/analytics/pitch_control.py), [`src/tempo/causal/tactical_llm.py`](../src/tempo/causal/tactical_llm.py), [`app/server.py`](../app/server.py), [`app/static/structure.html`](../app/static/structure.html), [`app/static/warroom.html`](../app/static/warroom.html), [`app/static/matches.html`](../app/static/matches.html), [`README.md`](../README.md) |
| **Phase 02** | Canonical football world state: versioned schema, key-synchronized Metrica adapter, scoped player IDs, past-only vs. retrospective kinematics, multi-match isolation | **DONE (G1–G7: PASS)** | [`src/tempo/data/world_state.py`](../src/tempo/data/world_state.py), [`src/tempo/data/kinematics.py`](../src/tempo/data/kinematics.py), [`src/tempo/data/metrica_adapter.py`](../src/tempo/data/metrica_adapter.py), [`src/tempo/data/metrica_io.py`](../src/tempo/data/metrica_io.py), [`src/tempo/data/episode_catalog.py`](../src/tempo/data/episode_catalog.py), [`tests/test_world_state.py`](../tests/test_world_state.py), [`WORLD_STATE_CONTRACT.md`](./WORLD_STATE_CONTRACT.md) |
| **Phase 03** | Authoritative spatial engine: fastest-arrival PPCF (`3.0.0`), dynamic pitch geometry, composable spatial primitives, unified `SpatialEngine` + bounded cache, zero-vel API fix, UI race guards | **DONE (S1–S7: PASS)** | [`src/tempo/analytics/pitch_control.py`](../src/tempo/analytics/pitch_control.py), [`src/tempo/geometry/pitch.py`](../src/tempo/geometry/pitch.py), [`src/tempo/analytics/spatial_primitives.py`](../src/tempo/analytics/spatial_primitives.py), [`src/tempo/analytics/spatial_service.py`](../src/tempo/analytics/spatial_service.py), [`src/tempo/causal/scm_domino.py`](../src/tempo/causal/scm_domino.py), [`src/tempo/data/episode_catalog.py`](../src/tempo/data/episode_catalog.py), [`app/server.py`](../app/server.py), [`tests/test_spatial_engine.py`](../tests/test_spatial_engine.py), [`SPATIAL_ENGINE_CONTRACT.md`](./SPATIAL_ENGINE_CONTRACT.md) |
| **Phase 04** | Possession & tactical state engine: causal state machine + hysteresis, rule-based phases, geometric structure/pressing/rest-defence/overload/passing, `/api/tactical_state/{id}` | **DONE (T1–T6: PASS)** | [`src/tempo/tactical/state_contract.py`](../src/tempo/tactical/state_contract.py), [`src/tempo/tactical/possession.py`](../src/tempo/tactical/possession.py), [`src/tempo/tactical/primitives.py`](../src/tempo/tactical/primitives.py), [`src/tempo/tactical/engine.py`](../src/tempo/tactical/engine.py), [`src/tempo/data/episode_catalog.py`](../src/tempo/data/episode_catalog.py), [`app/server.py`](../app/server.py), [`tests/test_tactical_state.py`](../tests/test_tactical_state.py), [`TACTICAL_STATE_CONTRACT.md`](./TACTICAL_STATE_CONTRACT.md) |
| **Phase 05** | Prospective Domino & mechanisms: causal trailing baseline/z-score detector (`5.0.0`), ranked 4-mechanism hypotheses, split-leakage guards & eval protocol, `/api/prospective_domino/{id}` | **DONE (D1–D6: PASS)** | [`src/tempo/causal/prospective_domino.py`](../src/tempo/causal/prospective_domino.py), [`src/tempo/causal/domino_eval.py`](../src/tempo/causal/domino_eval.py), [`src/tempo/data/episode_catalog.py`](../src/tempo/data/episode_catalog.py), [`app/server.py`](../app/server.py), [`tests/test_prospective_domino.py`](../tests/test_prospective_domino.py), [`DOMINO_PROSPECTIVE_CONTRACT.md`](./DOMINO_PROSPECTIVE_CONTRACT.md) |
| **Phase 06** | Unified Scenario & Intervention API: typed `ScenarioRequest`/`ScenarioResult` (`6.0.0`), canonical SHA-256 ID + LRU store, War Room -> Match Center/Sportscode/Coach parity | **DONE (C1–C5: PASS)** | [`src/tempo/causal/scenario_service.py`](../src/tempo/causal/scenario_service.py), [`src/tempo/data/episode_catalog.py`](../src/tempo/data/episode_catalog.py), [`app/server.py`](../app/server.py), [`app/static/scenario_client.js`](../app/static/scenario_client.js), [`app/static/warroom.html`](../app/static/warroom.html), [`app/static/matches.js`](../app/static/matches.js), [`tests/test_scenario_api.py`](../tests/test_scenario_api.py), [`SCENARIO_API_CONTRACT.md`](./SCENARIO_API_CONTRACT.md) |
| **Phase 07** | Physics-Constrained Simulation v1: semi-implicit Euler integrator (`7.0.0`), sharp-reversal braking & turn-rate limits, reachability, ball ground-pass baseline, seeded sensitivity | **DONE (P1–P5: PASS)** | [`src/tempo/sim/physics_sim.py`](../src/tempo/sim/physics_sim.py), [`src/tempo/causal/scenario_service.py`](../src/tempo/causal/scenario_service.py), [`tests/test_physics_sim.py`](../tests/test_physics_sim.py), [`PHYSICS_SIMULATION_CONTRACT.md`](./PHYSICS_SIMULATION_CONTRACT.md) |
| **Phase 08** | Reactive Multi-Agent Simulation: simultaneous order-invariant updates (`8.0.0`), two rule baselines (`reactive_balanced_cover` vs `reactive_aggressive_press`), personal-space separation, Scenario API comparison | **DONE (M1–M5: PASS)** | [`src/tempo/sim/multi_agent_sim.py`](../src/tempo/sim/multi_agent_sim.py), [`src/tempo/causal/scenario_service.py`](../src/tempo/causal/scenario_service.py), [`tests/test_multi_agent_sim.py`](../tests/test_multi_agent_sim.py), [`MULTI_AGENT_SIM_CONTRACT.md`](./MULTI_AGENT_SIM_CONTRACT.md) |
| **Phase 09** | Predictive Threat & Causal Evaluation Harness: separated quantities, formal `CausalEstimandSpec`, leakage/split guards, Brier/logloss/ECE/PR, `/api/evaluation/readiness` | **ENG PASS / EMP BLOCKED** | [`src/tempo/eval/predictive_causal.py`](../src/tempo/eval/predictive_causal.py), [`app/server.py`](../app/server.py), [`tests/test_predictive_eval.py`](../tests/test_predictive_eval.py), [`PREDICTIVE_EVAL_CONTRACT.md`](./PREDICTIVE_EVAL_CONTRACT.md) |
| **Phase 10** | Professional Analyst Workstation (UI unification, War Room physics/reactive action selector, accessibility, readiness/estimand/video integration, offline checks & docs) | **DONE (U1–U5: PASS)** | [`docs/WORKSTATION_ACCEPTANCE.md`](./WORKSTATION_ACCEPTANCE.md), [`tests/test_workstation_integration.py`](../tests/test_workstation_integration.py) |
| **Phase 10R** | Full Frontend Industrialization (unified design system, headless Chrome 158 CDP audit across 8 routes × 5 viewports, vector locks, zero horizontal overflow) | **DONE (F1–F7: PASS)** | [`docs/FRONTEND_INDUSTRIAL_AUDIT.md`](./FRONTEND_INDUSTRIAL_AUDIT.md), [`docs/FRONTEND_ACCEPTANCE.md`](./FRONTEND_ACCEPTANCE.md), [`tests/test_frontend_industrial.py`](../tests/test_frontend_industrial.py) |
| **Research Correction** | TEMPO Research-Centric Correction (Gates R1–R6): accuracy fixes, dynamic readiness, full-match prospective sampling, temporal tactical graph & competing chains, benchmark stream & label separation, trajectory baselines, causal gap analysis, research methods doc | **DONE (R1–R6: PASS)** | [`src/tempo/eval/predictive_causal.py`](../src/tempo/eval/predictive_causal.py), [`src/tempo/tactical/relationship_graph.py`](../src/tempo/tactical/relationship_graph.py), [`src/tempo/eval/benchmark_stream.py`](../src/tempo/eval/benchmark_stream.py), [`src/tempo/sim/trajectory_benchmark.py`](../src/tempo/sim/trajectory_benchmark.py), [`docs/RESEARCH_GAP_AND_METHODS.md`](./RESEARCH_GAP_AND_METHODS.md), [`tests/test_tactical_graph.py`](../tests/test_tactical_graph.py), [`tests/test_research_benchmarks.py`](../tests/test_research_benchmarks.py) |

---

## 2. Phase 00 — Reproducibility & Isolation Details

- **Declared Dependencies:** Reconciled [`pyproject.toml`](../pyproject.toml) and [`requirements.txt`](../requirements.txt) to include `fastapi>=0.100.0`, `uvicorn>=0.23.0`, `pydantic>=2.0.0`, and `httpx>=0.24.0` alongside `numpy`, `scipy`, `matplotlib`, `polars`, `duckdb`, `tqdm`, `pytest`.
- **Dataset & Fixture Provenance:**
  - Local sample match (`data/metrica/Sample_Game_1_*.csv`, gitignored): Metrica Sports Game 1 (25 FPS optical tracking + raw events).
  - Offline deterministic synthetic fixture ([`tests/synthetic_fixture.py`](../tests/synthetic_fixture.py)): Generates Metrica-format CSVs in temporary test directories covering Period 1 (Away attacking) and Period 2 (Home attacking) plus `NaN` bench observations, without copying external datasets.
- **Test Isolation:** [`app/server.py`](../app/server.py) (`_get_env_file`), [`src/tempo/security/auth.py`](../src/tempo/security/auth.py), and [`src/tempo/causal/tactical_llm.py`](../src/tempo/causal/tactical_llm.py) honor `TEMPO_ENV_FILE`. [`tests/test_security_audit.py`](../tests/test_security_audit.py) writes only to a `tempfile.TemporaryDirectory()` and never reads or overwrites the repository's `.env`.

---

## 3. Phase 01 — Implemented Fixes & Evidence Pointers

1. **Mathematical Evidence (`src/tempo/causal/scm_domino.py`):**
   - Removed the `max(29.0, ...)` benefit floor (lines 195→229); `risk_reduction_pct` is now signed (`positive`, `0.0`, or `negative`) when `shot_zone_ppcf_actual >= 1e-3`, and `None` (`risk_reduction_available=False`) when baseline factual control is near zero (`< 1e-3`).
   - Primary counterfactual metric `shot_zone_delta_ppcf` reports signed PPCF difference (`actual - cf`, units in `[-1.0, 1.0]`) alongside `danger_space_delta_m2` (`m^2`).
   - Removed the hardcoded `cf_gap_width_m=3.8` constant; both `actual_gap_width_m` and `cf_gap_width_m` use `compute_backline_gap_m` (max 2D Euclidean distance between laterally adjacent `y`-sorted valid defenders in `backline_indices` at `domino_frame`, or `None` if `< 2` valid defenders).
   - Added `counterfactual_mode="noop"` support (exact identity comparison yielding `0.0` deltas) and labeled outputs explicitly with `detection_mode="retrospective_shot_conditioned_candidate"` and `counterfactual_mode="fixed_context_illustrative"`.
   - Guarded [`src/tempo/geometry/pitch.py`](../src/tempo/geometry/pitch.py) `compute_defensive_hull_metrics` against `QhullError` on collinear/sparse inputs.

2. **Identity, Shape & API Integrity (`src/tempo/data/episode_catalog.py`, `app/server.py`, `app/static/matches.js`):**
   - Unknown `episode_id` raises `KeyError` in `EpisodeCatalog.get_episode_data` and returns HTTP `404` in `/api/episode/{id}`, `/api/coach_ai/query`, `/api/export/sportscode/{id}`, and `/api/pitch_control/{id}/{frame}` without fallback to `manifest[0]` or cache insertion.
   - [`app/static/matches.js`](../app/static/matches.js), [`app/static/structure.html`](../app/static/structure.html), and [`app/static/warroom.html`](../app/static/warroom.html) resolve `attacking_team`/`defending_team` dynamically, index `cf_def_coords[f][idx]` (`[frame][defender][xy]`), check finite coordinates before rendering, and handle both Home and Away attacking directions.

3. **UI & Export Honesty (`matches.js`, `matches.html`, `analytics.html`, `coach.html`, `structure.html`, `warroom.html`, `landing.html`, `app/server.py`):**
   - Removed fabricated quantitative claims (`0.74 -> 0.04 xG`, `-94.6%`, `500 rollouts`, `p < 0.001`, `97%`/`98.2%` confidence, `3 / 5 methods`, `1.4m offside`, `88%` rest-defence formula).
   - Replaced Match Center & Analytics fake rollouts with real backend PPCF / dangerous-space time-series data; disabled stochastic Monte Carlo buttons (`Phase 07`).
   - Fixed [`app/static/coach.html`](../app/static/coach.html) to read `data.answer`, pass the selected `episode_id` and `frame_idx`, render via `textContent`, and display HTTP errors rather than falling back to hardcoded success text.
   - Disabled misleading War Room save/apply transfer (`#applyWarRoomBtn`, pending Phase 06 Scenario API).

4. **P0 Security (`app/server.py`, `run_studio.py`, `app/static/admin.html`):**
   - Guarded `POST /api/configure_gemini` and `POST /api/clear_gemini` with `_require_admin(request)`.
   - Removed automatic Gemini API calls from ordinary `GET /api/episode/{id}`; `POST /api/generate_ai_dossier/{id}` returns HTTP `503` if no server key is configured and `502` if Gemini fails.
   - Changed [`run_studio.py`](../run_studio.py) default host bind to `127.0.0.1` (`TEMPO_HOST` overrideable).
   - Replaced `innerHTML` row interpolation in [`app/static/admin.html`](../app/static/admin.html) `renderAuditRows` with DOM `textContent` nodes.

---

## 4. Checkpoint 01R Corrective Hardening & Verification Gate

**Phase 02 Entry Gate Decision:** **PASS**

### Fixes Implemented in Checkpoint 01R
1. **Test Isolation, Pre-Import `.env` Sentinel Guard & Offline Safety ([`tests/conftest.py`](../tests/conftest.py), [`src/tempo/causal/tactical_llm.py`](../src/tempo/causal/tactical_llm.py), [`app/server.py`](../app/server.py)):**
   - [`tests/conftest.py`](../tests/conftest.py) sets `TEMPO_ENV_FILE` to a session temporary file, scrubs inherited `GEMINI_API_KEY` / `GOOGLE_API_KEY`, sets non-secret test `TEMPO_ADMIN_KEY`, and installs `.env` sentinel guards (`builtins.open`, `Path.open`, `read_text`/`write_text`, `read_bytes`/`write_bytes`) plus outbound network guards (`urllib.request.urlopen` and non-loopback `socket.create_connection`) **at module load time prior to collection/import of `app.server`**.
   - Any unmocked outbound network call is both blocked (`OutboundNetworkBlockedError`) and recorded in `UNMOCKED_NETWORK_ATTEMPTS`, preventing production `except Exception` fallback handlers from swallowing calls into false passes.
   - `reset_tempo_singletons` clears `catalog._cache`, `catalog._manifest`, `_narration_store`, `narrator` state/cache, `admin_auth` failure/revocation state, `rate_limiter._history`, and `audit_logger` events/counters before and after every test.
   - `GeminiTacticalNarrator.validate_api_key_with_status` differentiates invalid keys / provider rejections (`400`/`401`/`403` -> HTTP `400`) from upstream network/timeout/`5xx` unavailability (HTTP `503`) without leaking secrets or raw provider errors; interactive local bootstrap in `AdminAuthManager` remains intact when run outside automated test/smoke harnesses.
2. **Missing-Data Safety in Kinematics & Pitch Control ([`src/tempo/data/metrica_io.py`](../src/tempo/data/metrica_io.py), [`src/tempo/analytics/pitch_control.py`](../src/tempo/analytics/pitch_control.py)):**
   - `MetricaLoader.compute_velocities` validates both `x` and `y` with `np.isfinite`, safely handles `T=0`, `T=1`, `T=2..6`, partial `NaN`, `inf`, and all-missing tracks without crashing or interpolating across unobserved stretches; explicitly documents symmetric Savitzky-Golay smoothing within contiguous stretches of length `>= 7`.
   - `PitchControlEngine.compute_frame_pitch_control` filters non-finite positions cleanly, falls back missing/non-finite velocities explicitly to `0.0`, clamps logits, and guarantees strictly finite `[0, 1]` PPCF outputs even for empty or all-missing teams.
3. **Separate Narration Cache ([`app/server.py`](../app/server.py), [`src/tempo/causal/tactical_llm.py`](../src/tempo/causal/tactical_llm.py)):**
   - Removed all in-place mutations to `catalog._cache[episode_id]["cf_dossier"]`. AI-generated dossiers live in `_narration_store`, invalidate on key configure/clear/flush/fallback, and leave `GET /api/episode/{id}` deterministic and external-call free.
4. **Coordinate Projection & Player Identity ([`app/static/structure.html`](../app/static/structure.html), [`app/static/warroom.html`](../app/static/warroom.html), [`app/static/matches.js`](../app/static/matches.js)):**
   - Fixed `structure.html` player selection identity to check both `team` (`"attack"` / `"defense"`) and `idx` across focus tabs and opponent overlays, eliminating index collisions after initial defensive selection.
   - Unified canvas projection across `matches.js`, `structure.html`, and `warroom.html` to `origin="lower"` (`y = 68 -> top`, `y = 0 -> bottom`).
5. **Evidence & Legacy Asset Hygiene ([`app/server.py`](../app/server.py), [`app/static/matches.html`](../app/static/matches.html), [`app/static/matches.js`](../app/static/matches.js), [`app/static/landing.html`](../app/static/landing.html), [`app/static/404.html`](../app/static/404.html), [`app/static/analytics.html`](../app/static/analytics.html), [`app/static/coach.html`](../app/static/coach.html), [`README.md`](../README.md)):**
   - Blocked HTTP serving (`404`) of legacy illustrative files (`/static/data/*`, `/static/studio.js`, `/static/Episode07Pitch.tsx`) without deleting repository files, and added segregation headers to `studio.js` and `Episode07Pitch.tsx`.
   - Replaced hardcoded `17` sidebar badges, stale `59:55`/`22'`/`41'`/`74'`/`7.3m` timeline/navigator strings, pre-load placeholder metrics (`1,248`/`52.4`/`27.8`/`0.47`), `Offside Wall`/`3.8m` War Room strings, remaining `landing.html`/`404.html` overclaims, and outdated `README.md` equations with implemented values and dynamic episode-driven DOM rendering.

### Verified Checks (Checkpoint 01R)
- `python -m pytest tests -v`: **30 passed, 0 failed** (exit `0`, 1 deprecation warning from FastAPI `TestClient`/httpx), covering:
  - All 8 real Metrica Game 1 catalog episodes serialized cleanly with `json.dumps(..., allow_nan=False)`.
  - Pre-import real-`.env` sentinel blocking, swallowed-network-attempt detection (`test_swallowed_network_attempt_cannot_false_pass`), singleton & `catalog._cache`/`_manifest` reset across tests, and isolated FastAPI route & zero-credential output assertions (`test_isolated_routes_catalog_reset_and_zero_credential_output`).
  - Missing-data kinematics/PPCF edge cases, provider rejection (`400`) vs unavailable (`503`), separate `_narration_store` invalidation, and `404` blocking of legacy static paths.
- `python -m compileall -q src app tests run_studio.py scripts`: **exit `0`**.
- `node --check app/static/matches.js` & stdin `node --check` on extracted inline `<script>` blocks across all 7 HTML pages (`landing.html`, `matches.html`, `structure.html`, `warroom.html`, `analytics.html`, `coach.html`, `admin.html`): **all exit `0`**.
- Playwright check: **not installed** in this offline environment; live browser DOM execution was not performed (deferred to Phase 10).

---

## 5. Phase 02 — Canonical Football World State & Exit Gates (PASS)

**Gate Status (G1–G7): PASS** | **Schema Version:** `2.0.0` | **Metrica Adapter Version:** `2.0.0`

See [`docs/WORLD_STATE_CONTRACT.md`](./WORLD_STATE_CONTRACT.md) for the complete schema/transform specification.

### Exit Gate Evidence
- **G1 Canonical Schema & Key Join:** Implemented [`src/tempo/data/world_state.py`](../src/tempo/data/world_state.py) (`schema_version="2.0.0"`, Pydantic boundary models + read-only NumPy arrays) and [`src/tempo/data/metrica_adapter.py`](../src/tempo/data/metrica_adapter.py) joining Home/Away streams by `(period, source_frame_id)`. Tested shuffled rows, dropped frames, duplicate frame keys (`DuplicateFrameKeyError`), Home/Away clock divergence (`ClockMismatchError`), and ball conflicts (`BallConflictError` / flagged without averaging) in [`tests/test_world_state.py`](../tests/test_world_state.py).
- **G2 Scoped Identities, Validity Masks & Transforms:** Match-scoped player IDs (`"{match_id}:{side}:{label}"`) decoupled from array indices preserve identity across substitutions; invalid/missing observations stay `null` in strict JSON (`allow_nan=False`) paired with explicit boolean masks; factual arrays are `write=False`. Direction transforms preserve exact inverse round-trip within `< 1e-6 m` and transform velocities linearly without translation; unspecified directions raise `ValueError`.
- **G3 Exact Source Event Anchoring:** Implemented `anchor_event_to_world_state`; Episode 07 anchors cleanly to `source_frame_id=90005` (`anchor_status="exact"`), while truncated/missing events report `"out_of_window"`, `"missing"`, or `"nearest_within_tolerance"` cleanly (no hardcoded `250` offset).
- **G4 Past-Only vs. Retrospective Kinematics:** [`src/tempo/data/kinematics.py`](../src/tempo/data/kinematics.py) separates `FeatureMode.PAST_ONLY_CAUSAL` (proven bitwise prefix-invariant under future mutations across irregular timestamps, gaps, and period boundaries) from `FeatureMode.RETROSPECTIVE_CENTERED`.
- **G5 Multi-Match & All 8 Real Episodes:** Registered a distinct second synthetic match (`synth_match_2`, 10 FPS, 100m×64m pitch, reversed directions, non-1 frame IDs, substitutions) alongside a second match catalog with zero cache/ID collisions. All 8 real Metrica Game 1 episodes remain strict JSON valid across both modes (default `retrospective_centered`: `24.11s` CPU total for 8 episodes; `past_only_causal`: `24.64s`, with minor candidate shifts on `ep_01` `2178->2179`, `ep_03` `7593->7595`, `ep_05` `18219->18212 / #19->#15` reflecting causal backward differences vs. centered smoothing).
- **G6 Regression & Compile Verification:** Isolated `python -m pytest tests -v` **37 passed, 0 failed** (`exit 0`, 1 `StarletteDeprecationWarning` on `TestClient`/httpx, `34.44s`), `python -m compileall -q src app tests run_studio.py scripts` **exit `0`**, pre-import `.env` sentinel + anti-swallow network guard intact. Browser DOM execution deferred to Phase 10.
- **G7 Documentation & Compatibility:** [`EpisodeCatalog`](../src/tempo/data/episode_catalog.py) and [`MetricaLoader`](../src/tempo/data/metrica_io.py) delegate to one canonical ingestion path; `/api/pitch_control/{id}/{frame_idx}` explicitly maps `frame_idx` to `frame_key` and flags `spatial_authority=False` (`velocities_assumed_zero=True`).

---

## 6. Phase 03 — Authoritative Spatial Intelligence Engine & Exit Gates (PASS)

**Gate Status (S1–S7): PASS** | **Spatial Engine Version:** `3.0.0` | **Model:** `fastest_arrival_logistic_baseline`

See [`docs/SPATIAL_ENGINE_CONTRACT.md`](./SPATIAL_ENGINE_CONTRACT.md) for the complete mathematical model, defaults, API response schema, 8-episode metrics, benchmarks, and Phase 04 input contract.

### Exit Gate Evidence (S1–S7)
- **S1 Single Authoritative Pipeline & Removal of API Zero-Velocity Shortcut:** Implemented [`SpatialEngine`](../src/tempo/analytics/spatial_service.py), [`SpatialFrameInput`](../src/tempo/analytics/spatial_service.py), [`SpatialFrameResult`](../src/tempo/analytics/spatial_service.py), and [`SpatialFrameCache`](../src/tempo/analytics/spatial_service.py). [`EpisodeCatalog`](../src/tempo/data/episode_catalog.py), [`SCMDominoDetector`](../src/tempo/causal/scm_domino.py), and `GET /api/pitch_control/{episode_id}/{frame_idx}` in [`app/server.py`](../app/server.py) now execute one canonical computation path preserving full-precision factual & counterfactual trajectories, velocities, and validity masks (`spatial_authority=True`, `velocities_assumed_zero=False`, API parity `< 1e-9` across both directions and synthetic multi-match catalogs).
- **S2 Honest Fastest-Arrival Baseline, Dynamic Pitch & Quadrature:** [`src/tempo/analytics/pitch_control.py`](../src/tempo/analytics/pitch_control.py) defines versioned `SpatialConfig`, explicit `velocity_fallback_policy` / `out_of_bounds_policy`, decoupled `compute_team_arrival_surface` and `compute_ball_travel_time_surface`, cell-centered midpoint quadrature (`att_area + def_area == pitch_length_m * pitch_width_m` within floating-point precision), and explicit missing-team unavailability (`available=False`, `ppcf=None`) so `0.5` never masquerades as measured control.
- **S3 Pitch Geometry & Shape Primitives:** [`src/tempo/geometry/pitch.py`](../src/tempo/geometry/pitch.py) implements `filter_valid_positions`, `compute_team_shape_metrics`, `compute_backline_line_geometry`, `compute_relative_coordinates`, dynamic-pitch `compute_spatial_entropy`, `compute_voronoi_dominance`, and degeneracy-safe `compute_defensive_hull_metrics` (delegated to by `SCMDominoDetector.compute_backline_gap_m`).
- **S4 Composable Spatial Primitives:** [`src/tempo/analytics/spatial_primitives.py`](../src/tempo/analytics/spatial_primitives.py) provides `compute_target_pressure`, `compute_passing_corridor_feasibility` (`feasible` / `contested` / `blocked` / `unavailable`), `compute_region_superiority` (`RectRegion`, `CircleRegion`, optical + PPCF share), and `compute_cover_shadow_cone`.
- **S5 Cache Key Isolation & Multi-Match Parity:** `SpatialFrameCache(maxsize=512)` keys strictly on `(match_id, episode_id, period, source_frame_id, feature_mode, scenario, model_version, config_digest)`. Verified across Metrica Game 1 (`105m x 68m`, 25 FPS) and synthetic Match 2 (`100m x 64m`, 10 FPS, both directions, pre-intervention counterfactual equality at frame `0`).
- **S6 Frontend Control Overlay Race Guards & Honest Labels:** [`app/static/matches.js`](../app/static/matches.js) guards `ensurePitchControlGrid` against episode/frame/mode staleness, suppresses stale PPCF heatmaps while `customDefenderPos` drag preview is active, and shows explicit status messages when control is unavailable or errors occur; [`app/static/warroom.html`](../app/static/warroom.html) renames the decoy checkbox from `"Zonal Shield"` to `"Selection Halo"`.
- **S7 Regression, Syntax & CPU Benchmarks:**
  - `python -m pytest tests -v`: **42 passed, 0 failed** (exit `0`, 1 `StarletteDeprecationWarning` on FastAPI `TestClient`/httpx, `46.98s`), including all 8 real Metrica Game 1 episodes strict JSON & API parity checks under pre-import `.env` sentinel + anti-swallow network isolation.
  - `python -m compileall -q src app tests run_studio.py scripts`: **exit `0`**.
  - `node --check app/static/matches.js` & stdin inline `<script>` checks across all 7 HTML pages: **all exit `0`**.
  - Pure CPU benchmark (`Intel(R) Core(TM) Ultra 9 185H`, `16` cores / `22` logical processors, `45 x 30` grid): single-frame cold `3.977ms`, warm uncached `p50=2.377ms` / `p95=3.156ms`, cached `p50=0.125ms` / `p95=0.212ms`; full 8-episode evaluation `10.25s` (`retrospective_centered`) and `9.78s` (`past_only_causal`).

---

## 7. Phase 04 — Possession & Tactical State Engine (PASS)

**Gate Status (T1–T6): PASS** | **Schema Version:** `4.0.0` (`TACTICAL_STATE_VERSION`) | **Default Prospective Mode:** `FeatureMode.PAST_ONLY_CAUSAL`

See [`docs/TACTICAL_STATE_CONTRACT.md`](./TACTICAL_STATE_CONTRACT.md) for the complete contract, thresholds, and Phase 05 input boundary.

### Exit Gate Evidence (T1–T6)
- **T1 Typed Schema & Provenance:** [`src/tempo/tactical/state_contract.py`](../src/tempo/tactical/state_contract.py) defines versioned frozen Pydantic models (`TacticalStateConfig`, `MatchTacticalStateTimeline`) with strict JSON (`allow_nan=False`), `phase_confidence_label="rule_based_candidate"`, `model_label="uncalibrated_heuristic"`, and explicit `no_future_leakage_guaranteed`.
- **T2 Hand-Labeled Possession, Hysteresis & Absent-Ball Cases:** [`src/tempo/tactical/possession.py`](../src/tempo/tactical/possession.py) passes synthetic tests covering clean inferred possession, brief 2-frame anti-flicker hysteresis hold (`switch_hysteresis_sec=0.24s`), sustained turnover transition (`transition_attack`/`transition_defense`), contested duel (`possession_team=None`), out-of-play, absent-ball full abstention, observed event support, and contiguous `PossessionInterval` sums.
- **T3 Rule-Based Structure, Pressing, Rest Defence & Overload:** [`src/tempo/tactical/primitives.py`](../src/tempo/tactical/primitives.py) verified across positive/negative test fixtures in both attacking directions and custom `100m x 64m` dimensions (`candidate_formation_bands="2-3-5"`, `rest_defence="2+3"`, pressing candidate, local ball-zone overload + PPCF share, and cover-shadow passing lanes without fabricated player roles).
- **T4 Strict Past-Only Prefix Invariance:** [`tests/test_tactical_state.py`](../tests/test_tactical_state.py) mutates both future tracking trajectories (`idx >= 15`) and injects/mutates future events (`start_frame_id=117`, `end_frame_id` edits) confirming exact prefix identity on `frames[0..14]`.
- **T5 Real Episodes & API Regression:** All 8 Metrica Game 1 episodes serialize cleanly via `GET /api/tactical_state/{episode_id}` (`feature_mode="past_only_causal"`) and `?frame_idx=...`; unknown IDs return `404` and invalid indices/modes return `400`.
- **T6 Regression & Compile:** `python -m pytest tests/test_tactical_state.py -v` **5 passed** (`79.83s`); full `python -m pytest tests -v` **47 passed, 0 failed** (`172.35s`, 1 `StarletteDeprecationWarning`); `python -m compileall -q src app tests run_studio.py scripts` **exit `0`**.

---

---

## 8. Phase 05 — Prospective Domino Detection & Mechanism Hypotheses (PASS)

**Gate Status (D1–D6): PASS** | **Schema Version:** `5.0.0` (`PROSPECTIVE_DOMINO_VERSION`) | **Detection Mode:** `prospective_event_agnostic_causal`

See [`docs/DOMINO_PROSPECTIVE_CONTRACT.md`](./DOMINO_PROSPECTIVE_CONTRACT.md) for the scoring equations, mechanism evidence structure, evaluation protocol, and Phase 06 input contract.

### Exit Gate Evidence (D1–D6)
- **D1 Versioned Prospective/Retrospective Separation & Prefix Invariance:** [`ProspectiveDominoDetector`](../src/tempo/causal/prospective_domino.py) enforces `FeatureMode.PAST_ONLY_CAUSAL` by default (rejecting `RETROSPECTIVE_CENTERED` unless `allow_non_causal=True` is explicitly passed) and verified bit-identical causal signal prefixes across mutated future breakdown & shot injections.
- **D2 Deterministic Candidate/No-Event/Abstention & Multi-Candidate Support:** Steady compact possessions abstain cleanly (`no_candidate_abstained`, `candidates=()`), absent-ball windows abstain (`insufficient_valid_frames`), and multi-breakdown windows isolate disjoint intervals with causal onset-streak `argmax` peaks (`peak_score >= onset_score`) and zero forced root blame.
- **D3 Ranked Mechanism Hypotheses & Scoped IDs:** Ranked 4 physical mechanisms (`backline_separation`, `pressure_loss`, `local_overload`, `transition_exposure`) tagged `mechanism_hypothesis_evidenced_not_causal_proof` with match-scoped `involved_player_ids`.
- **D4 Evaluation Protocol & Leakage Guards:** [`src/tempo/causal/domino_eval.py`](../src/tempo/causal/domino_eval.py) enforces `validate_match_splits` / `validate_non_overlapping_windows` (`MatchSplitLeakageError`), tests precision/recall/false-alerts-per-90/lead-time on synthetic benchmarks, and withholds empirical rates (`unavailable_insufficient_independent_labels`, `None` metrics) when independent real-match labels are absent.
- **D5 Real Episode API & Regression:** `GET /api/prospective_domino/{episode_id}` exposes strict NaN-free JSON, threshold sensitivity `(0.48, 0.56, 0.64)`, and legacy baseline side-by-side comparison while keeping legacy `/api/episode/{id}` 100% compatible; `python -m pytest tests/test_prospective_domino.py -v` **5 passed** (`13.64s`), full `python -m pytest tests -v` **52 passed, 0 failed** (`130.10s`, 1 `StarletteDeprecationWarning`), `python -m compileall -q src app tests run_studio.py scripts` **exit `0`**.

---

## 9. Phase 06 — Unified Scenario & Intervention API (PASS)

**Gate Status (C1–C5): PASS** | **Schema Version:** `6.0.0` (`SCENARIO_SCHEMA_VERSION`) | **Realism Scope:** `observed` (`noop`) & `fixed_context_illustrative` (`physically_feasible=False` until Phase 07)

See [`docs/SCENARIO_API_CONTRACT.md`](./SCENARIO_API_CONTRACT.md) for validation rules, hash identity, endpoint behavior, and Phase 07 prerequisites.

### Exit Gate Evidence (C1–C5)
- **C1 Validation & Canonical Hash Identity:** [`ScenarioRequest`](../src/tempo/causal/scenario_service.py), [`ScenarioIntervention`](../src/tempo/causal/scenario_service.py), and [`ScenarioEvaluator`](../src/tempo/causal/scenario_service.py) normalize coordinates between `canonical_match_fixed` and `normalized_attack_ltr` to identical SHA-256 `scn_<24hex>` IDs and enforce strict HTTP `400`/`404` rejections (`unknown episode`, `match_id` mismatch, absent/non-defending `player_id`, out-of-bounds target, excessive `horizon_frames`).
- **C2 Bounded Store & Immutable Factuals:** [`ScenarioStore`](../src/tempo/causal/scenario_service.py) (`maxsize=128`) isolates cached scenarios cleanly; pre-intervention frames (`< intervention_frame_idx`) and original episode tracking arrays remain unmodified.
- **C3 Exact No-Op & Signed Effects Without False Physics:** `noop` emits `0.0` deltas (`realism_label="observed"`); `fixed_context_anchor_hold` and `fixed_context_target_position` preserve signed beneficial and harmful `shot_zone_delta_ppcf` / `danger_space_delta_m2` and explicitly mark `physically_feasible=False` (`fixed_context_illustrative_not_physically_simulated`).
- **C4 End-to-End Parity (API / War Room / Match Center / Sportscode / Coach):** [`app/static/scenario_client.js`](../app/static/scenario_client.js), [`app/static/warroom.html`](../app/static/warroom.html) (`#applyWarRoomBtn`), [`app/static/matches.js`](../app/static/matches.js) (`restoreActiveScenarioForEpisode`), `/api/export/sportscode/{id}?scenario_id=...`, and offline `POST /api/coach_ai/query` all resolve identical backend `scenario_id` and signed metrics. Live browser DOM execution remains deferred (`playwright` absent offline).
- **C5 Regression, JS & Compile Checks:** `python -m pytest tests/test_scenario_api.py -v` **4 passed** (`22.36s`), full `python -m pytest tests -v` **56 passed, 0 failed** (`191.07s`, 1 `StarletteDeprecationWarning`), `node --check` on JS + HTML inline `<script>` **exit `0`**, `python -m compileall -q` **exit `0`**.

---

## 10. Phase 07 — Physics-Constrained Simulation v1 (PASS)

**Gate Status (P1–P5): PASS** | **Model Version:** `7.0.0` (`SIMULATION_V1_VERSION`) | **Model Label:** `uncalibrated_physics_v1`

See [`docs/PHYSICS_SIMULATION_CONTRACT.md`](./PHYSICS_SIMULATION_CONTRACT.md) for integrator equations, reachability/boundary semantics, ball baseline, and Phase 08 input boundary.

### Exit Gate Evidence (P1–P5)
- **P1 Kinematic Bounds, Continuity & Boundaries:** [`integrate_single_agent_pursuit`](../src/tempo/sim/physics_sim.py) satisfies bounded speed (`8.5 m/s`), accel/decel (`4.5`/`5.5 m/s^2`), turn rate (`3.5 rad/s`), Euler continuity `(p_k - p_{k-1}) / dt_k == v_k`, irregular `dt`, `clamp`/`reject` pitch bounds, and infeasible-target flagging (`target_reachable_within_horizon=False`).
- **P2 Prefix, Observed No-Op & Ball Baseline:** Pre-intervention frames stay unmodified; observed `noop` stays separated from `physics_constrained_v1`; [`simulate_ball_ground_pass_baseline`](../src/tempo/sim/physics_sim.py) handles valid, OOB, and missing ball states cleanly.
- **P3 Seeded Sensitivity:** [`run_seeded_parameter_sensitivity`](../src/tempo/sim/physics_sim.py) verifies bit-identical repeatability by `seed`, logs exact `executed_samples`, and enforces `"model_parameter_sensitivity_not_empirical_confidence"`.
- **P4 Shared Scenario API:** `POST /api/scenarios/evaluate` supports `physics_target_position` and `physics_anchor_hold` with `sensitivity_samples`, starting trajectories strictly at observed positions and writing `physics_summary`.
- **P5 Regression & Compile:** `python -m pytest tests/test_physics_sim.py -v` **3 passed** (`9.46s`), full `python -m pytest tests -v` **59 passed, 0 failed** (`204.17s`, 1 `StarletteDeprecationWarning`), `python -m compileall -q` **exit `0`**.

---

## 11. Phase 08 — Reactive Multi-Agent Simulation (PASS)

**Gate Status (M1–M5): PASS** | **Model Version:** `8.0.0` (`MULTI_AGENT_SIM_VERSION`) | **Model Label:** `rule_based_reactive_uncalibrated_v1`

See [`docs/MULTI_AGENT_SIM_CONTRACT.md`](./MULTI_AGENT_SIM_CONTRACT.md) for simultaneous rollout semantics, policies, and Phase 09 input contract.

### Exit Gate Evidence (M1–M5)
- **M1 Physical Bounds, Seed & Order Invariance:** [`simulate_reactive_multi_agent`](../src/tempo/sim/multi_agent_sim.py) enforces bounded speed/accel via [`step_agent_bounded_euler`](../src/tempo/sim/physics_sim.py), strictly finite outputs, seed repeatability, and bit-identical array-permutation order invariance (`< 1e-12`).
- **M2 Intervention Adaptation & Missing Ball Handling:** Defending teammates and attacking support runners adapt measurably to contrasting interventions (`> 0.5m` / `> 0.1m`); invalid ball falls back explicitly (`ball_fallback_reason="ball_invalid_at_start_goal_reference_fallback"`) without invented offside or fake pass outcomes.
- **M3 No Future Leakage & Policy Contrast:** Multi-agent rollout takes zero `t > 0` observations; `"reactive_balanced_cover"` vs `"reactive_aggressive_press"` diverge clearly (`> 1.0m`).
- **M4 Scenario API & Sportscode Traceability:** `POST /api/scenarios/evaluate` handles `reactive_target_position`/`reactive_anchor_hold` in `< 5s` (`provenance.reactive_opponents=True`, `modified_att_coords`, `policy_comparison`), traced cleanly in `/api/export/sportscode/{id}`.
- **M5 Regression & Compile:** `python -m pytest tests/test_multi_agent_sim.py -v` **3 passed** (`9.51s`), full `python -m pytest tests -v` **62 passed, 0 failed** (`222.85s`, 1 `StarletteDeprecationWarning`), `python -m compileall -q` **exit `0`**.

---

## 12. Phase 09 — Predictive Threat & Causal Evaluation Harness (Engineering PASS / Empirical BLOCKED)

**Engineering Gate Status (E1–E5): PASS** | **Empirical Calibration Status: BLOCKED (`BLOCKED_SINGLE_EMPIRICAL_MATCH`)** | **Version:** `9.0.0`

See [`docs/PREDICTIVE_EVAL_CONTRACT.md`](./PREDICTIVE_EVAL_CONTRACT.md) for quantity separation, estimand definitions, anti-leakage checks, and Phase 10 UI integration flags.

### Exit Gate Evidence (E1–E5)
- **E1 Estimand & Outcome Separation:** Strictly separates `spatial_control`, `xt_proxy_uncalibrated`, `shot_probability` (blocked), and `conditional_xg` (blocked), linking formal [`CausalEstimandSpec`](../src/tempo/eval/predictive_causal.py) to scenarios (`identifiability_status="modeled_sensitivity_only_not_causal_identification"`).
- **E2 No Leakage & Match Split Guards:** Rejects `RETROSPECTIVE_CENTERED` features (`NonCausalTrainingLeakageError`) and shared matches (`MatchSplitLeakageError`); blocks empirical model registration below 10 matches.
- **E3 Analytic Metrics & Abstention:** Verified Brier, log-loss, ECE, and step PR-AUC mathematically; missing/single-class labels return explicit unavailable statuses.
- **E4 Readiness & Scenario Estimand API:** `GET /api/evaluation/readiness` and `GET /api/evaluation/scenario/{scenario_id}` emit strict NaN-free JSON surfacing blocked/uncalibrated UI flags honestly.
- **E5 Regression & Compile:** `python -m pytest tests/test_predictive_eval.py -v` **4 passed** (`8.39s`), full `python -m pytest tests -v` **66 passed, 0 failed** (`142.67s`, 1 `StarletteDeprecationWarning`), `python -m compileall -q` **exit `0`**.

---

## 13. Phase 10 — Professional Analyst Workstation (Engineering PASS / Browser E2E BLOCKED)

**Engineering Gate Status (U1–U5): PASS** | **Live Browser E2E (U6): BLOCKED (Playwright absent offline)** | **Version:** `10.0.0`

See [`docs/WORKSTATION_ACCEPTANCE.md`](./WORKSTATION_ACCEPTANCE.md) for route parity, local `run_studio.py` launch instructions, measured CPU latencies, accessibility verification, and browser E2E plan.

### Exit Gate Evidence (U1–U6)
- **U1 Match Center & Cross-Page Controls:** [`app/static/matches.html`](../app/static/matches.html) and [`app/static/matches.js`](../app/static/matches.js) integrate `/api/tactical_state/{id}` phase/possession pill, `/api/video/status/{id}` explicit local availability pill, dynamic Sportscode scenario URL (`Export XML`), dynamic `pitch_dims` scaling, reactive `modified_att_coords` + `modified_def_coords` rendering, and live canvas ARIA descriptions. [`app/static/warroom.html`](../app/static/warroom.html) and [`app/static/scenario_client.js`](../app/static/scenario_client.js) add Simulation Engine (`fixed_context_target_position`, `physics_target_position`, `reactive_target_position`) and Reactive Policy (`reactive_balanced_cover`, `reactive_aggressive_press`) selectors wired to `POST /api/scenarios/evaluate` -> Match Center. [`app/static/analytics.html`](../app/static/analytics.html) and [`app/static/structure.html`](../app/static/structure.html) surface `/api/evaluation/readiness`, `/api/prospective_domino/{id}`, and `/api/tactical_state/{id}` cleanly and remove stale Phase 01/04/06/07 placeholders.
- **U2 Video Status & Error/Empty/Direction Coverage:** `GET /api/video/status/{episode_id}` checks `TEMPO_VIDEO_DIR` with path-traversal safety cleanly reporting `available=False` offline; `tests/test_workstation_integration.py` verifies `404` on unknown IDs, graceful empty manifest `[]`, and both Home/Away attacking directions.
- **U3 End-to-End Reactive Scenario & JS Verification:** Node.js functional execution of `scenario_client.js` confirms `reactive_target_position` + `reactive_policy` + `localStorage` + URL generation; FastAPI integration verifies backend agreement across `POST /api/scenarios/evaluate`, `GET /api/scenarios/{id}`, `/api/export/sportscode/{id}`, `POST /api/coach_ai/query`, and `GET /api/evaluation/scenario/{id}`.
- **U4 Accessibility & Syntax:** `node --check` passes on `matches.js`, `scenario_client.js`, and all 8 inline `<script>` blocks; `<canvas>` and `<select>` elements across all 7 HTML pages carry explicit `aria-label` attributes; zero secret/API key leakage verified.
- **U5 CPU Latency Benchmark:** Cold & warm latencies measured in isolated `TestClient`: `/api/episodes` (`44.87` / `5.14 ms`), `/api/episode/{id}` (`1613.44` / `61.07 ms`), `/api/pitch_control/{id}/{f}` (`14.05` / `8.65 ms`), `/api/tactical_state/{id}` (`2159.60` / `94.17 ms`), `/api/prospective_domino/{id}` (`111.58` / `17.24 ms`), `/api/evaluation/readiness` (`7.16` / `5.59 ms`), `POST /api/scenarios/evaluate` reactive (`700.52` / `31.26 ms`).
- **U6 Browser E2E Runner:** Explicitly **`BLOCKED`** offline (`playwright_py=False`, `playwright_js=false`); documented pre-flight E2E spec in `docs/WORKSTATION_ACCEPTANCE.md`.

---

## 14. Phase 10R — Full Frontend Industrialization (PASS)

**Gate Status (F1–F7): PASS** | **Version:** `10.1.0-R` | **Browser Engine Verified:** Google Chrome `158.0.8127.37` (headless CDP, offline `--host-resolver-rules`)

See [`docs/FRONTEND_INDUSTRIAL_AUDIT.md`](./FRONTEND_INDUSTRIAL_AUDIT.md) and [`docs/FRONTEND_ACCEPTANCE.md`](./FRONTEND_ACCEPTANCE.md) for the complete before/after audit matrix, `docs/audit_screenshots/{before,after}/*.png` screenshots, design-system consolidation, backend scenario-grid parity contract, and Chrome interactive verification.

### Exit Gate Evidence (F1–F7)
- **F1 / F2 Unified Design System & Offline Accessibility:** Created [`app/static/tempo_core.css`](../app/static/tempo_core.css) (`--quiet: #939D8F`, `--muted: #B0B8AD`, offline system UI/mono fonts, `.skip-link`, `@media (prefers-reduced-motion)`) and [`app/static/tempo_ui.js`](../app/static/tempo_ui.js) (`initFocusTrap`, `initSidebarNavigation`, `createAbortControllerSlot`, `computePitchTransform`, `clampFrameIndex`, `isEditableElement`); removed external `fonts.googleapis.com` links and duplicated `Club workspace` sidebars across all 9 HTML pages.
- **F3 Backend/UI Parity & Real Interactive Workflows:** Added bounded `_spatial_bundles` LRU caching in [`ScenarioStore`](../src/tempo/causal/scenario_service.py), exact scenario/fail-closed frame evaluation in [`EpisodeCatalog.get_frame_spatial_result`](../src/tempo/data/episode_catalog.py), and optional `scenario_id` support on `GET /api/pitch_control/{episode_id}/{frame_idx}` in [`app/server.py`](../app/server.py). Fixed `/analytics` `/api/evaluation/readiness` binding (`empirical_validation_status`, `available_empirical_matches`, `readiness_matrix`) + SVG series chart; fixed `/structure` initial ball distance + `tac.frame` Phase 04 state rows; added War Room numeric sync, `Ctrl+Z` undo, & in-page `Evaluate Scenario Preview`; added `/coach` `?scenario_id=` + `/api/llm_status` + retry; added `/admin` vector lock SVG + confirmation guard.
- **F4 / F5 Real Headless Chrome 158 Verification:** Isolated loopback Chrome 158 CDP audit across all 8 routes × 5 viewports (`1440x900`, `1280x720`, `1024x768`, `768x1024`, `390x844`) verified **`0` console errors, `0` uncaught exceptions, `0` external URLs, and `40/40` `overflowX: false`** (`390px` mobile `/matches` exact width), plus live `War Room -> Match Center (?scenario_id= + Pitch Control overlay) -> Coach -> Analytics -> Admin` interactive flows.
- **F6 Final Suite:** `python -m pytest tests -v` -> **`73 passed, 1 warning in 220.47s`** (`exit 0`, adding `tests/test_frontend_industrial.py`), `python -m compileall -q` -> `exit 0`, `node --check` on `tempo_ui.js`, `matches.js`, `scenario_client.js`, and all HTML inline `<script>` blocks -> `exit 0`.

---

## 15. TEMPO Research-Centric Correction (Gates R1–R6: PASS)

**Gate Status (R1–R6): PASS** | **Scientific Demarcation:** Implementation verified; empirical claims strictly bounded.

See [`docs/RESEARCH_GAP_AND_METHODS.md`](./RESEARCH_GAP_AND_METHODS.md) for full requirements traceability, falsifiable hypotheses, mathematical formulations, tactical annotation guidelines, and verified citations.

### Exit Gate Evidence (R1–R6)
- **Gate R1 (Accuracy First & Defect Corrections):** In [`src/tempo/eval/predictive_causal.py`](../src/tempo/eval/predictive_causal.py), added optimizer convergence (`opt.success`) and finite parameters (`np.all(np.isfinite(opt.x))`) checks, training and test split class support verification (`BLOCKED_SINGLE_CLASS_TRAIN`), and explicit separation between training fit metrics (`train_fit_metrics`) and hold-out test metrics (`test_metrics`). Replaced hardcoded static PASS with dynamic verification (`verify_engineering_harness`). In [`src/tempo/data/episode_catalog.py`](../src/tempo/data/episode_catalog.py), tagged 8 editorial episodes with `sample_selection="retrospective_shot_conditioned"` and added `sample_full_match_intervals` for unbiased prospective segmentation across 90 minutes. In [`app/server.py`](../app/server.py) and [`app/static/matches.js`](../app/static/matches.js), differentiated disk asset presence from validated playback synchronization (`VIDEO: FILE PRESENT (UNSYNCHRONIZED)`). Moderated overreaching copy across `PRODUCT.md`, `README.md`, and `landing.html`. Verified by [`tests/test_predictive_eval.py`](../tests/test_predictive_eval.py) (**5 passed**).
- **Gate R2 (Temporal Tactical Graph & Competing Mechanism Chains):** Implemented [`src/tempo/tactical/relationship_graph.py`](../src/tempo/tactical/relationship_graph.py) (`2.0.0`) with typed nodes (ball, carrier, presser, cover, pass option, teammate, opponent) and directed typed edges (`PASS_LANE`, `PRESSING`, `ADJACENT_LINE`, `COVER_LINE`). Implemented past-only rolling window diff (`compute_temporal_edge_diff`) detecting adjacent backline gap expansions, passing corridor openings, pressure collapses, and compensatory shifts. Implemented multi-hypothesis competing mechanism chain evaluation (`evaluate_competing_mechanisms`) with clean abstention on ambiguous or missing data, avoiding single-defender blame. Verified by [`tests/test_tactical_graph.py`](../tests/test_tactical_graph.py) (**6 passed**).
- **Gate R3 (Full-Match Prospective Benchmark & Label Separation):** Implemented [`src/tempo/eval/benchmark_stream.py`](../src/tempo/eval/benchmark_stream.py) (`3.0.0`) providing a reproducible offline benchmark stream across the full 90-minute match data. Strictly separates observed events, independent expert annotations, heuristic proxies, and synthetic test labels. Enforces 1-to-1 event matching within tolerance windows, right-censoring, and false alert rates normalized per 90 minutes. Verified by [`tests/test_research_benchmarks.py`](../tests/test_research_benchmarks.py).
- **Gate R4 (Simulation & Trajectory Baseline Benchmark):** Implemented [`src/tempo/sim/trajectory_benchmark.py`](../src/tempo/sim/trajectory_benchmark.py) (`2.0.0`) evaluating No-Motion, Constant-Velocity, and Physics-v1 pursuit models across standardized 0.5s, 1.0s, and 2.0s horizons. Evaluates ADE (meters), FDE (meters), pitch boundary coverage, speed/accel constraint violations, and bit-identical deterministic replay. Formulates the mathematical gap between modeled contrast $\Delta_{\text{model}}$ and population causal estimands $\tau$ under SUTVA, consistency, positivity, and unobserved confounding violations. Verified by [`tests/test_research_benchmarks.py`](../tests/test_research_benchmarks.py) (**3 passed**).
- **Gate R5 (Detailed Research Documentation):** Authored [`docs/RESEARCH_GAP_AND_METHODS.md`](./RESEARCH_GAP_AND_METHODS.md) detailing requirements traceability, 3 falsifiable hypotheses, mathematical formulations, annotation guidelines, and verified citations (Wang et al., Nature Comm 2024; Felsen et al., Sci Rep 2022; Hernán & Robins 2020; Spearman 2018; Fernández & Bornn 2018). Updated [`docs/ENGINEERING_STATUS.md`](./ENGINEERING_STATUS.md).
- **Gate R6 (Full Regression Verification):** Full test suite passes cleanly with zero regressions, complete `compileall` exit `0`, and clean Node.js syntax checks.

---

## 16. Open Scientific, Product & Security Limitations

- **Same-Model Verification & Audit Caveat:** Phases 03–10R implementations and automated/browser checks were authored and verified within one agent lineage prior to independent human review.
- **Single Empirical Match Coverage (`BLOCKED_SINGLE_EMPIRICAL_MATCH`):** Tracking evaluation uses Metrica Sports Sample Game 1 (`1` match vs `10` required); calibrated `shot_probability`, `conditional_xg`, empirical Domino precision/recall, and multi-match cluster bootstrap CIs remain explicitly blocked.
- **Playwright Absent / Chrome CDP Used:** `playwright` remains absent offline in Python/Node; live headless browser verification was executed directly via installed Google Chrome `158.0.8127.37` and Node 22 WebSocket CDP against an isolated loopback FastAPI instance.
- **Segregated Legacy Files Retained on Disk:** [`app/static/studio.js`](../app/static/studio.js), [`app/static/Episode07Pitch.tsx`](../app/static/Episode07Pitch.tsx), and `app/static/data/episode_07_*.json` stay preserved and blocked from `/static/`.
- **Phases 11+ Not Started:** Autonomous scope terminates cleanly at Phase 10R.
