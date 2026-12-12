# TEMPO Authoritative Spatial Engine Contract (Phase 03)

> **Engine Version:** `3.0.0` (`SPATIAL_ENGINE_VERSION`) | **Baseline Model:** `fastest_arrival_logistic_baseline` | **Status:** Implemented & Tested (`S1–S7` PASS)

This document defines the canonical, deterministic spatial computation pipeline shared identically across [`SCMDominoDetector`](../src/tempo/causal/scm_domino.py), [`EpisodeCatalog`](../src/tempo/data/episode_catalog.py), and `GET /api/pitch_control/{episode_id}/{frame_idx}` in [`app/server.py`](../app/server.py).

---

## 1. Authoritative Calculation Pipeline

```text
MatchWorldState / NormalizedDirectionView (Phase 02)
   ├── trajectories & velocities (exact causal FeatureMode)
   ├── explicit xy_valid_mask & vel_valid_mask
   └── dynamic pitch_length_m x pitch_width_m
          │
          ▼
   SpatialEngine (spatial_service.py)  ◄───► SpatialFrameCache(maxsize=512)
          ├── PitchControlEngine (pitch_control.py)
          ├── Geometry & Shape Metrics (geometry/pitch.py)
          └── Composable Primitives (spatial_primitives.py)
                 │
                 ├──► SCMDominoDetector (danger areas, backline gap, shot-zone PPCF)
                 ├──► EpisodeCatalog (factual & fixed-context counterfactual series)
                 └──► GET /api/pitch_control/{episode_id}/{frame_idx}
```

- **Zero Reconstruction Drift:** `/api/pitch_control/{episode_id}/{frame_idx}` delegates directly to `catalog.get_frame_pitch_control_payload(...)`, reading full-precision `att_pos`, `att_vel`, `att_xy_valid`, `att_vel_valid`, `def_pos`, `def_vel`, `def_xy_valid`, and `def_vel_valid` stored per episode context. `spatial_authority` is `true` and `velocities_assumed_zero` is `false`.
- **Full-Precision Scalar Preservation:** API responses include full-resolution authoritative integrals (`att_area_m2_full`, `def_area_m2_full`, `danger_space_m2_full`, plus `0.1`-rounded `att_area_m2`, `def_area_m2`, `danger_space_m2`) alongside the optional `downsample_stride=2` `ppcf` display grid. UI heatmaps never re-integrate downsampled display grids.

---

## 2. Mathematical Model & Default Parameters

[`SpatialConfig`](../src/tempo/analytics/pitch_control.py) (frozen Pydantic model):

| Parameter | Default (`SpatialConfig`) | Catalog Override | Physical Role |
| :--- | :--- | :--- | :--- |
| `model_version` | `"3.0.0"` | `"3.0.0"` | Version stamp embedded in cache keys & API responses |
| `model_name` | `"fastest_arrival_logistic_baseline"` | `"fastest_arrival_logistic_baseline"` | Explicit model family identifier |
| `pitch_length_m` | `105.0` | `MatchConfig.pitch_length_m` | Dynamic attacking longitudinal extent (`x ∈ [0, L]`) |
| `pitch_width_m` | `68.0` | `MatchConfig.pitch_width_m` | Dynamic lateral extent (`y ∈ [0, W]`) |
| `grid_nx`, `grid_ny` | `50`, `32` | `45`, `30` | Cell counts for quadrature grid |
| `reaction_time_sec` | `0.7` s | `0.7` s | Reaction projection horizon before sprint |
| `max_speed_mps` | `5.5` m/s | `5.5` m/s | Constant post-reaction pursuit speed |
| `time_scale_sec` | `0.45` s | `0.45` s | Logistic competition scale (`(T_def - T_att) / time_scale_sec`) |
| `danger_decay_length_m` | `28.0` m | `28.0` m | Exponential decay toward target goal `(L, W/2)` |
| `danger_x_power` | `1.5` | `1.5` | Longitudinal `(x / L)^1.5` progression weight |
| `velocity_fallback_policy` | `"zero_with_count"` | `"zero_with_count"` | `"zero_with_count"` \| `"exclude_invalid_vel"` |
| `out_of_bounds_policy` | `"allow_with_count"` | `"allow_with_count"` | `"allow_with_count"` \| `"clamp"` \| `"exclude"` |

### Core Equations
1. **Reaction Projection & Arrival Time (`compute_team_arrival_surface`):**
   $$\mathbf{r}_i = \mathbf{p}_i + \mathbf{v}_i \cdot \tau_{\text{react}}, \qquad T_i(\mathbf{x}) = \tau_{\text{react}} + \frac{\|\mathbf{x} - \mathbf{r}_i\|_2}{v_{\max}}$$
   $$T_{\text{team}}(\mathbf{x}) = \min_{i \in \text{Valid}(\text{team})} T_i(\mathbf{x})$$
2. **Fastest-Arrival Logistic Control:**
   $$\text{PPCF}(\mathbf{x}) = \sigma\!\left(\text{clip}\!\left(\frac{T_{\text{def}}(\mathbf{x}) - T_{\text{att}}(\mathbf{x})}{s_t},\, -60,\, 60\right)\right), \qquad \sigma(z) = \frac{1}{1 + e^{-z}}$$
   > **Honest Scope Note:** This is a deterministic **fastest-arrival logistic baseline** inspired by Spearman kinematic arrival times—it does *not* integrate time-stepped player arrival-probability density ODEs or ball-flight trajectory distributions over multi-pass futures.
3. **Cell-Centered Midpoint Quadrature:**
   - Grid centers span `[L/(2*nx), L - L/(2*nx)]` × `[W/(2*ny), W - W/(2*ny)]`, preserving exact cell area `dA = (L / nx) * (W / ny)` and summing exactly to `L * W` across the pitch.
   - Controlled areas: `att_area = dA * sum(PPCF > 0.5)`, `def_area = dA * sum(PPCF <= 0.5)`.
   - Dangerous space integral:
     $$w_{\text{danger}}(\mathbf{x}) = \exp\!\left(-\frac{\|\mathbf{x} - \mathbf{x}_{\text{goal}}\|_2}{28.0}\right) \left(\text{clip}\!\left(\frac{x}{L}, 0, 1\right)\right)^{1.5}, \qquad \mathcal{D}_{\text{danger}} = \sum_{\mathbf{x}} \text{PPCF}(\mathbf{x}) \, w_{\text{danger}}(\mathbf{x}) \, dA$$
4. **Ball Travel-Time Primitive (`compute_ball_travel_time_surface`):**
   - Euclidean ball arrival time `T_ball(x) = ||x - p_ball||_2 / v_ball` kept cleanly decoupled from player PPCF control.

---

## 3. Validity Masks & Fallback Transparency

- **Zero Fabricated Coordinate Masking:** Non-finite (`NaN`/`inf`) positions or `xy_valid_mask == False` entries are strictly excluded before arrival-time evaluation.
- **Explicit Velocity Handling:** When `vel_valid_mask == False` or velocity is non-finite:
  - `"zero_with_count"` (default): zeroes that player's reaction velocity and increments `velocity_fallback_count`.
  - `"exclude_invalid_vel"`: excludes agents lacking valid velocity estimates.
- **Missing Team Unavailability:** If either attacking or defending teams have `0` valid players:
  - `available = False`, `ppcf = None`, `att_area_m2 = None`, `def_area_m2 = None`, `danger_space_m2 = None`.
  - Neutral `0.5` is **never** emitted as a pseudo-measured surface.
  - Status codes: `"measured"`, `"unavailable_attacking_team"`, `"unavailable_defending_team"`, `"unavailable_both_teams"`.

---

## 4. Geometry & Composable Primitives

### Pitch & Shape Geometry ([`src/tempo/geometry/pitch.py`](../src/tempo/geometry/pitch.py))
- `filter_valid_positions(positions, xy_valid_mask=None)` returns valid 2D coordinates plus original slot indices.
- `compute_team_shape_metrics(positions, xy_valid_mask=None)`: width (`max y - min y`), depth (`max x - min x`), spread, centroid, plus `QhullError`-safe `hull_area_m2` (`None` when `< 3` unique points or collinear; `available` / `hull_available` flags explicit).
- `compute_backline_line_geometry(positions, backline_indices, ...)`: sorts valid defenders by lateral `y` and reports adjacent 2D gap width (`max_adjacent_2d_gap_m`), `max_gap_pair_y_m`, largest channel `LineChannelOpening`, depth median, and depth dispersion (`np.std` / ddof=0). Delegated to directly by `SCMDominoDetector.compute_backline_gap_m`.
- `compute_relative_coordinates(...)`: transforms target positions/velocities relative to a reference anchor frame.
- `compute_spatial_entropy(...)` & `compute_voronoi_dominance(...)`: accept dynamic `(pitch_length, pitch_width)` and explicit validity masks.

### Composable Spatial Primitives ([`src/tempo/analytics/spatial_primitives.py`](../src/tempo/analytics/spatial_primitives.py))
1. **`compute_target_pressure`**: distance-and-TTI-based opponent pressure around a valid target `(x, y)` (`counts_within_radii` default `(3m, 5m, 10m)`, `nearest_opponent_dist_m`, `min_opponent_arrival_time_sec`, bounded `[0, 1]` heuristic `pressure_index`, plus explicit `"unavailable_target"` / `"unavailable_opponents"` statuses).
2. **`compute_passing_corridor_feasibility`**: samples the segment `[passer, destination]` against opponent arrival times vs `t_ball = d / pass_speed_mps`, reporting `min_interception_margin_sec`, bottleneck coordinates, status (`"feasible"`, `"contested"` for `|margin| <= 0.25s`, `"blocked"` for `margin < -0.25s`, or `"unavailable"` for zero-length / invalid / OOB passes).
3. **`compute_region_superiority`**: exact player counts, numerical superiority (`att - def`), coordinate quality ratio within `RectRegion` or `CircleRegion`, and optional masked `modelled_att_control_share` from an explicit `ppcf_grid`.
4. **`compute_cover_shadow_cone`**: vectorized wedge check downstream of a `(ball -> blocker)` ray given `blocker_radius_m` / half-angle, returning per-target boolean occlusion masks (`in_shadow`) and minimum lateral ray clearance.

---

## 5. Cache Keying & API Response Schema

### Bounded Cache (`SpatialFrameCache(maxsize=512)`)
LRU cache keyed by the strict 8-tuple:
`(match_id, episode_id, period, source_frame_id, feature_mode, scenario, model_version, config_digest)`
Preventing collisions across matches, periods, causal vs retrospective modes, counterfactual scenarios, and config parameters.

### `GET /api/pitch_control/{episode_id}/{frame_idx}?counterfactual=false|true`
Returns:
- Provenance: `episode_id`, `schema_version`, `model_version`, `model_name`, `config_digest`, `frame_idx`, `frame_key` (`match_id`, `period`, `source_frame_id`), `feature_mode`, `scenario`, `is_counterfactual`, `available`, `status`, `spatial_authority: true`, `velocities_assumed_zero: false`, `units`
- Grid metadata: `nx`, `ny`, `pitch_length_m`, `pitch_width_m`, `cell_area_m2`, `resampling`, `display_nx`, `display_ny`
- Data quality: `att_valid_count`, `def_valid_count`, `att_vel_valid_count`, `def_vel_valid_count`, `att_vel_fallback_count`, `def_vel_fallback_count`, `att_oob_count`, `def_oob_count`
- Metrics & Visual Grid: `ppcf`, `att_area_m2`, `def_area_m2`, `danger_space_m2`, `att_area_m2_full`, `def_area_m2_full`, `danger_space_m2_full`, `att_shape`, `def_shape`

---

## 6. Measured CPU Benchmarks & All 8 Real Metrica Episodes

- **Measured CPU Hardware:** `Intel(R) Core(TM) Ultra 9 185H` (`16` physical cores / `22` logical processors, Windows 11, pure CPU NumPy execution, zero network calls).
- **Single-Frame `45 x 30` Pitch Control Latency (50 measured frames):**
  - Cold call: `3.977 ms`
  - Warm uncached: `p50 = 2.377 ms`, `p95 = 3.156 ms`
  - `SpatialFrameCache` cached lookup: `p50 = 0.125 ms`, `p95 = 0.212 ms`
- **All 8 Real Metrica Game 1 Episodes (`retrospective_centered`, unified Phase 03 midpoint `45 x 30` grid):**
  - Total 8-episode CPU evaluation: `10.25 s` (`retrospective_centered`), `9.78 s` (`past_only_causal`).

| Episode | Period | Domino `source_frame_id` | Danger (`m^2`) | Att / Def Area (`m^2`) | Shot-Zone PPCF (`actual -> cf`) | Phase 02->03 API Parity |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| `ep_01_goal_player9` | 1 | `2178` | `500.9714` | `5753.08 / 1386.92` | `0.476 -> 0.473` | Fixed (was zero-vel shortcut; now `< 1e-9` exact parity) |
| `ep_02_shot_player10` | 1 | `5760` | `154.7979` | `3578.12 / 3561.88` | `0.568 -> 0.560` | Fixed (`< 1e-9` exact parity) |
| `ep_03_shot_player21` | 1 | `7593` | `448.0728` | `5704.51 / 1435.49` | `0.429 -> 0.428` | Fixed (`< 1e-9` exact parity) |
| `ep_04_shot_player8` | 1 | `9443` | `92.5566` | `2801.64 / 4338.36` | `0.332 -> 0.309` | Fixed (`< 1e-9` exact parity) |
| `ep_05_shot_player8` | 1 | `18219` | `483.6912` | `5451.51 / 1688.49` | `0.421 -> 0.421` | Fixed (`< 1e-9` exact parity) |
| `ep_06_shot_player24` | 1 | `19345` | `197.1535` | `4573.29 / 2566.71` | `0.387 -> 0.390` | Fixed (`< 1e-9` exact parity) |
| `ep_07_goal_player10` | 2 | `89898` | `535.7459` | `5851.69 / 1288.31` | `0.387 -> 0.433` | Fixed (`< 1e-9` exact parity) |
| `ep_08_goal_player9` | 2 | `98934` | `526.0016` | `5366.77 / 1773.23` | `0.351 -> 0.358` | Fixed (`< 1e-9` exact parity) |

> Note: Phase 03 updates grid sampling from boundary-inclusive `linspace(0, L, nx)` (whose interior vs edge weights varied slightly from exact `cell_area`) to uniform cell-centered midpoint quadrature `(L / nx) * (W / ny)` so `att_area + def_area == pitch_length_m * pitch_width_m` (`7140.0 m^2` on `105m x 68m`) cleanly across all grids.

---

## 7. Calibration Plan, Limitations & Phase 04 Input Contract

### Held-Out Multi-Match Calibration Plan (Deferred to Empirical Phase)
- Parameters in `SpatialConfig` v`3.0.0` (`reaction_time_sec=0.7`, `max_speed_mps=5.5`, `time_scale_sec=0.45`, `danger_decay_length_m=28.0`, `danger_x_power=1.5`) remain frozen heuristic defaults because only one empirical match (`Sample_Game_1`, 8 episodes) is present locally.
- Future parameter calibration will reserve Game 1 solely as a smoke/development reference and fit kinematic speeds, reaction horizons, and logistic scales on held-out multi-match optical tracking event outcomes (interception, pass completion, shot threat) once multiple empirical matches are onboarded.

### Known Limitations
- Same-model verification session prior to external review; live headless browser DOM rendering deferred (`playwright` unavailable offline).
- Uncalibrated `pressure_index` and danger weights; no possession classifier, player-role detector, or calibrated xG model implemented yet.
- `EpisodeCatalog` retains `feature_mode="retrospective_centered"` by default for Phase 01–02 manifest compatibility while supporting causal `past_only_causal` selection explicitly.

### Phase 04 Input Contract
Downstream **Phase 04 (Tactical State Representation & Event Semantics)** MUST consume:
1. `EpisodeCatalog` / `NormalizedDirectionView` trajectories with explicit `FeatureMode.PAST_ONLY_CAUSAL` for any predictive or prospective state features.
2. `SpatialEngine` (`evaluate_view_frame` / `get_frame_spatial_result`) and `spatial_primitives.py` primitives (`compute_target_pressure`, `compute_passing_corridor_feasibility`, `compute_region_superiority`, `compute_cover_shadow_cone`) instead of ad-hoc distance formulas or fixed `105 x 68` constants.
3. Quality provenance (`available`, `status`, `velocity_fallback_count`) whenever computing downstream tactical states so unavailable observations propagate explicitly.
