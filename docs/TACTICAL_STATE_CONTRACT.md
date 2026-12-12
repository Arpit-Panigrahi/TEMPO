# TEMPO Tactical State Contract (Phase 04)

> **Schema Version:** `4.0.0` (`TACTICAL_STATE_VERSION`) | **Default Prospective Mode:** `FeatureMode.PAST_ONLY_CAUSAL` | **Status:** Implemented & Tested (`T1–T6` PASS)

This contract specifies causal possession inference, rule-based candidate team phases, geometric team shape/line bands, pressing, rest defence, overload/transition exposure, and `SpatialEngine`-backed passing lane/cover-shadow snapshots implemented in [`src/tempo/tactical/`](../src/tempo/tactical/__init__.py).

---

## 1. Authoritative Pipeline & Causal Leakage Guarantees

- **Inputs:** Canonical [`MatchWorldState`](../src/tempo/data/world_state.py) (`v2.0.0`), [`SpatialEngine`](../src/tempo/analytics/spatial_service.py) / [`spatial_primitives.py`](../src/tempo/analytics/spatial_primitives.py) (`v3.0.0`), and match-scoped `EventReference` objects.
- **No Future Leakage (`PAST_ONLY_CAUSAL`):**
  - [`TacticalStateEngine.evaluate_world_state`](../src/tempo/tactical/engine.py) processes frames monotonically (`0 .. T-1`), advancing the per-period event cursor strictly to events whose `start_frame_id <= cur_source_frame_id`. Future events and future `end_frame_id` fields never alter state at frame `<= t`.
  - Proven prefix-invariant in [`test_strict_past_only_prefix_invariance_including_future_events`](../tests/test_tactical_state.py).

---

## 2. State Semantics & Explicit Thresholds ([`TacticalStateConfig`](../src/tempo/tactical/state_contract.py))

### Ball & Possession (`CausalPossessionStateMachine`)
- **Ball In/Out:** `ball_in_play_state` is `"out_of_play"` when outside `[-oob_tolerance_m, L + oob_tolerance_m] x [-oob_tolerance_m, W + oob_tolerance_m]` (`oob_tolerance_m = 0.5m`) or on an exact causal `BALL OUT` event; `"unknown"` when `ball_xy_valid == False`; else `"in_play"`.
- **Possession Labels:** `"observed_event"`, `"inferred"`, `"contested"`, `"unknown"`. `possession_team` is strictly `None` when `"contested"` or `"unknown"`, or when ball is absent/out-of-play.
- **Thresholds & Hysteresis:** `control_radius_m = 2.5m`, `contested_radius_m = 3.2m`, `distance_tie_margin_m = 0.8m`, `arrival_tie_margin_sec = 0.25s`, `event_carryover_sec = 1.0s`, `in_flight_carry_sec = 1.5s`, `switch_hysteresis_sec = 0.24s` (anti-flicker causal dwell before committing a tracking switch), `transition_window_sec = 4.0s`.
- **Contiguous Intervals:** Causal `PossessionInterval` partitioning sums monotonically across `0 .. T-1` without peeking ahead.

### Team Phase (`phase_confidence_label = "rule_based_candidate"`)
Evaluated separately in each team's own L->R attacking coordinate frame `[0, L]`:
- `out_of_play`, `unknown` (contested/unknown/invalid ball), `transition_attack` / `transition_defense` (causal turnover within `transition_window_sec`), `build_up` (`x < L/3`), `progression` (`L/3 <= x < 2L/3`), `final_third` (`x >= 2L/3`), and `defensive_block`.

### Tactical Primitives (`src/tempo/tactical/primitives.py`)
1. **Team Structure (`TeamStructureSnapshot`):** Computes `width_m`, `depth_m`, `hull_area_m2`, `compactness`, and longitudinal percentile lines in each team's own L->R frame. Optional `candidate_formation_bands` (`label_provenance = "geometric_line_cluster_candidate"`) emits band strings (e.g. `"2-3-5"`) ONLY when `valid_outfield_players >= min_formation_outfield_players` (`8`) and clear longitudinal gaps (`formation_band_gap_m = 6.5m`) exist; never fabricates positional player roles.
2. **Pressing (`PressingSnapshot`):** Wraps `compute_target_pressure` around the ball in the possessing frame (`nearest_presser_player_id`, distances, `defenders_within_{3,5,10}m`, `pressure_index`, `block_height` `"high_block"|"mid_block"|"low_block"`). Explicitly stamped `model_label = "uncalibrated_heuristic"`.
3. **Rest Defence (`RestDefenceSnapshot`):** Inspects valid outfielders lagging `>= rest_defence_min_lag_m` (`6.0m`) behind the ball; emits `"2+3"` / `"3+2"` only when total valid team `>= 6`, rest count is in `[2, 7]`, and sorted longitudinal gap exceeds `rest_defence_band_gap_m` (`7.5m`). Abstains cleanly (`available = False`, explicit `reason`) otherwise.
4. **Overload & Transition (`OverloadAndTransitionSnapshot`):** Uses `compute_region_superiority` on local ball box (`+/- 12m x +/- 10m`) and attacking half, integrating optional authoritative `ppcf_grid` share (`ball_zone_control_share`) and uncalibrated `transition_exposure_index`.
5. **Passing Network (`PassingNetworkSnapshot`):** Evaluates teammate corridors via `compute_passing_corridor_feasibility` (`pass_speed_mps = 15.0`) and `compute_cover_shadow_cone` (`blocker_radius_m = 1.2m`).

---

## 3. API & Catalog Exposure

- **Catalog:** `EpisodeCatalog.get_episode_tactical_state(episode_id, feature_mode=FeatureMode.PAST_ONLY_CAUSAL)` + additive `tactical_state_contract` metadata in `get_episode_data(episode_id)` preserving all Phase 01–03 schema keys.
- **FastAPI Route:** `GET /api/tactical_state/{episode_id}?frame_idx=...&feature_mode=...` returns strict NaN-free JSON (`404` on unknown ID, `400` on out-of-range `frame_idx` or invalid `feature_mode`).

---

## 4. Known Limitations & Phase 05 Input Contract

- **Limitations:** Single empirical match (`Sample_Game_1`) — no empirical cross-match calibration or generalization claimed; all thresholds are frozen uncalibrated rules (`rule_based_candidate`, `uncalibrated_heuristic`); no player-role classifier or calibrated xG/pass probability.
- **Phase 05 Input Contract:** Prospective Domino detection MUST consume `MatchTacticalStateTimeline` under `FeatureMode.PAST_ONLY_CAUSAL`, using `frames[t]` (`rest_defence`, `pressing`, `overload`, `home_structure`/`away_structure`, `possession`) strictly up to time `t` without future shot outcome leakage.
