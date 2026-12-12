# TEMPO Unified Scenario & Intervention API Contract (Phase 06)

> **Schema Version:** `6.0.0` (`SCENARIO_SCHEMA_VERSION`) | **Simulation Note:** `physically_feasible=False` (`fixed_context_illustrative_not_physically_simulated` until Phase 07) | **Status:** Implemented & Tested (`C1–C5` PASS)

---

## 1. Backend Single Authority & Canonical Identity

Implemented in [`src/tempo/causal/scenario_service.py`](../src/tempo/causal/scenario_service.py), [`src/tempo/data/episode_catalog.py`](../src/tempo/data/episode_catalog.py), and [`app/server.py`](../app/server.py):

- **Canonical Request (`ScenarioRequest`):** `episode_id`, optional `match_id`, `period`, `intervention_frame_idx` / `intervention_source_frame_id`, `horizon_frames`, `feature_mode`, `seed`, `intervention` (`player_id`, `action_type`: `"noop" | "fixed_context_anchor_hold" | "fixed_context_target_position"`, `target_xy_m`, `coordinate_frame`: `"normalized_attack_ltr" | "canonical_match_fixed"`), `spatial_model_version`, `simulation_model_version`.
- **Canonical Scenario ID:** `scn_` + 24 hex chars of SHA-256 over normalized attacking-L->R target coordinates `(4dp)`, scoped `player_id`, `(match_id, episode_id, period, intervention_source_frame_id, horizon_frames)`, `feature_mode`, `seed`, and spatial/sim model versions. Equivalent `canonical_match_fixed` and `normalized_attack_ltr` coordinates produce identical `scenario_id` hashes.
- **Bounded Cache & Immutable Factuals:** [`ScenarioStore`](../src/tempo/causal/scenario_service.py) LRU (`maxsize=128`) keyed by `scenario_id`, cleared on `catalog.clear_caches()`. Observed episode tracking/danger arrays stay strictly untouched (`factual_immutable=True`).
- **Validation Matrix (`ScenarioValidationError` -> HTTP `400`, missing ID -> HTTP `404`):** Unknown `episode_id` (`404`), `match_id`/`period`/`source_frame_id` mismatches (`400`), non-defending or absent/invalid `player_id` (`400`), out-of-bounds or non-finite `target_xy_m` (`400`), excessive `horizon_frames` (`400`).

---

## 2. Endpoints & Cross-Surface Parity

| Endpoint | Behavior |
| :--- | :--- |
| `POST /api/scenarios/evaluate` | Validates `ScenarioRequest`, checks bounds & player observation validity, evaluates authoritative `SpatialEngine` + adjacent 2D gap deltas, stores result |
| `GET /api/scenarios/{scenario_id}` | Returns cached `ScenarioResult` by exact `scn_<24hex>` ID (`400` malformed, `404` unknown/evicted) |
| `GET /api/export/sportscode/{ep_id}?scenario_id=...` | Validates episode match and appends scenario ID, action, target coordinates, signed PPCF/danger deltas, and `physically_feasible=false` into XML |
| `POST /api/coach_ai/query` | Accepts optional `scenario_id` and injects deterministic scenario evidence offline without calling external LLM providers |

---

## 3. UI Transfer & Deferred Live Browser E2E

- **War Room (`#applyWarRoomBtn`) -> Match Center (`/matches?episode=...&scenario_id=...`):** Uses [`app/static/scenario_client.js`](../app/static/scenario_client.js) (`buildScenarioRequestPayload`, `saveActiveScenarioState`, `loadActiveScenarioState`, `buildMatchCenterUrl`, `buildSportscodeUrl`, `formatScenarioStatusText`) with request-sequence race guards (`scenarioRequestSeq`, `scenarioFetchSeq`) and `localStorage` restoration.
- **Offline JS + API Testing vs. Deferred Browser E2E:** Functional JS logic passed Node execution (`test_scenario_sportscode_coach_and_js_client_parity`), `node --check` exited `0`, and `TestClient(app)` verified API parity; live headless browser DOM E2E remains BLOCKED/deferred (`playwright` absent offline).

---

## 4. Phase 07 Input Contract

Downstream **Phase 07 (Physics-Constrained Simulation v1)** MUST extend [`ScenarioRequest`](../src/tempo/causal/scenario_service.py) / [`ScenarioEvaluator`](../src/tempo/causal/scenario_service.py) with bounded speed/acceleration/turn-rate integration, explicit feasibility reporting (`reached`, `min_required_speed_mps`, `physically_feasible`), exact pre-intervention factual prefix & observed-replay vs forward-prediction `noop` semantics.
