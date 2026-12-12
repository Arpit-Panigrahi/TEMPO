"""
Interpretable Rule-Based Tactical Primitives (Phase 04).

All primitives consume canonical meters/seconds coordinates and validity masks
via geometry/pitch.py and analytics/spatial_primitives.py without fabricating
positional roles or calibrated probabilities.
"""

from __future__ import annotations

from typing import List, Optional, Tuple
import numpy as np

from tempo.analytics.pitch_control import SpatialConfig
from tempo.analytics.spatial_primitives import (
    RectRegion,
    compute_cover_shadow_cone,
    compute_passing_corridor_feasibility,
    compute_region_superiority,
    compute_target_pressure,
)
from tempo.data.world_state import TeamSide
from tempo.geometry.pitch import compute_team_shape_metrics, filter_valid_positions
from tempo.tactical.state_contract import (
    BlockHeightLabel,
    OverloadAndTransitionSnapshot,
    PassingNetworkSnapshot,
    PassingOptionSummary,
    PressingSnapshot,
    RestDefenceSnapshot,
    TacticalStateConfig,
    TeamStructureSnapshot,
)


def compute_team_structure(
    team: TeamSide,
    positions_team_ltr_m: np.ndarray,
    xy_valid: Optional[np.ndarray],
    pitch_length_m: float,
    config: TacticalStateConfig,
) -> TeamStructureSnapshot:
    """
    Computes geometric team shape and candidate formation bands in the team's own
    attacking L->R coordinate frame [0, pitch_length_m]. Does NOT fabricate player roles.
    """
    shape = compute_team_shape_metrics(positions_team_ltr_m, xy_valid)
    valid_pts, _ = filter_valid_positions(positions_team_ltr_m, xy_valid)
    n = len(valid_pts)
    if n == 0:
        return TeamStructureSnapshot(
            team=team,
            valid_count=0,
            formation_available=False,
            formation_reason="no_valid_players",
        )

    xs_sorted = np.sort(valid_pts[:, 0])
    gk_excluded = False
    outfield_xs = xs_sorted
    if n >= 9 and xs_sorted[0] < 0.16 * pitch_length_m and (xs_sorted[1] - xs_sorted[0]) >= 6.0:
        outfield_xs = xs_sorted[1:]
        gk_excluded = True

    def_line = float(np.percentile(outfield_xs, 20)) if len(outfield_xs) >= 2 else float(outfield_xs[0])
    mid_line = float(np.median(outfield_xs))
    att_line = float(np.percentile(outfield_xs, 85)) if len(outfield_xs) >= 2 else float(outfield_xs[-1])

    cand_formation: Optional[str] = None
    form_avail = False
    form_reason: Optional[str] = None

    if len(outfield_xs) < config.min_formation_outfield_players:
        form_reason = f"insufficient_outfield_players ({len(outfield_xs)} < {config.min_formation_outfield_players})"
    else:
        # Cluster sorted X coordinates wherever consecutive gap >= adaptive or configured band threshold
        bands: List[List[float]] = [[float(outfield_xs[0])]]
        for val in outfield_xs[1:]:
            if float(val) - bands[-1][-1] >= config.formation_band_gap_m:
                bands.append([float(val)])
            else:
                bands[-1].append(float(val))
        # Fallback: if team spans significant depth (> 24m) and natural large gaps yielded 1 merged block, split largest 2 gaps
        if len(bands) == 1 and (float(outfield_xs[-1] - outfield_xs[0]) >= 20.0):
            diffs = np.diff(outfield_xs)
            top_cuts = sorted(np.argsort(diffs)[-2:].tolist())
            b0 = outfield_xs[: top_cuts[0] + 1]
            b1 = outfield_xs[top_cuts[0] + 1 : top_cuts[1] + 1]
            b2 = outfield_xs[top_cuts[1] + 1 :]
            if diffs[top_cuts[0]] >= 3.0 and diffs[top_cuts[1]] >= 3.0:
                bands = [b0.tolist(), b1.tolist(), b2.tolist()]
        if 2 <= len(bands) <= 4 and all(len(b) >= 1 for b in bands):
            cand_formation = "-".join(str(len(b)) for b in bands)
            form_avail = True
        else:
            form_reason = f"non_banded_longitudinal_layout ({len(bands)}_clusters)"

    return TeamStructureSnapshot(
        team=team,
        valid_count=shape.valid_count,
        centroid_m=(round(shape.centroid_m[0], 3), round(shape.centroid_m[1], 3)) if shape.centroid_m else None,
        width_m=round(shape.width_m, 3) if shape.width_m is not None else None,
        depth_m=round(shape.depth_m, 3) if shape.depth_m is not None else None,
        hull_area_m2=round(shape.hull_area_m2, 3),
        compactness=round(shape.isoperimetric_compactness, 4),
        defensive_line_x_m=round(def_line, 3),
        midfield_line_x_m=round(mid_line, 3),
        attacking_line_x_m=round(att_line, 3),
        candidate_formation_bands=cand_formation,
        formation_available=form_avail,
        formation_reason=form_reason,
        deepest_gk_excluded=gk_excluded,
    )


def compute_pressing_snapshot(
    *,
    possession_team: Optional[TeamSide],
    ball_xy_m: Optional[np.ndarray],
    ball_xy_valid: bool,
    def_positions_m: np.ndarray,
    def_velocities_mps: Optional[np.ndarray],
    def_xy_valid: Optional[np.ndarray],
    def_vel_valid: Optional[np.ndarray],
    def_player_ids: Tuple[str, ...],
    def_structure_own_ltr: TeamStructureSnapshot,
    pitch_length_m: float,
    spatial_config: SpatialConfig,
    tactical_config: TacticalStateConfig,
) -> PressingSnapshot:
    if possession_team is None:
        return PressingSnapshot(available=False, status="unavailable_possession")
    defending_team = TeamSide.AWAY if possession_team == TeamSide.HOME else TeamSide.HOME
    if not ball_xy_valid or ball_xy_m is None or not (np.isfinite(ball_xy_m[0]) and np.isfinite(ball_xy_m[1])):
        return PressingSnapshot(available=False, status="unavailable_ball", defending_team=defending_team)

    pr = compute_target_pressure(
        target_xy=ball_xy_m,
        opponent_positions=def_positions_m,
        opponent_velocities=def_velocities_mps,
        target_valid=True,
        opponent_xy_valid=def_xy_valid,
        opponent_vel_valid=def_vel_valid,
        radii_m=(3.0, 5.0, 10.0),
        config=spatial_config,
    )
    if not pr.available or pr.nearest_opponent_dist_m is None:
        return PressingSnapshot(available=False, status="unavailable_defenders", defending_team=defending_team)

    presser_id = (
        def_player_ids[pr.nearest_opponent_idx]
        if (pr.nearest_opponent_idx is not None and 0 <= pr.nearest_opponent_idx < len(def_player_ids))
        else None
    )
    pressing_cand = bool(
        pr.nearest_opponent_dist_m <= tactical_config.press_distance_m
        or (
            pr.min_opponent_arrival_time_sec is not None
            and pr.min_opponent_arrival_time_sec <= tactical_config.press_arrival_sec
            and (pr.pressure_index or 0.0) >= 0.50
        )
    )

    # Block height judged from defending team's own L->R outfield defensive line height
    def_x = def_structure_own_ltr.defensive_line_x_m
    if def_x is None:
        block_height: BlockHeightLabel = "unknown"
    elif def_x >= 0.42 * pitch_length_m:
        block_height = "high_block"
    elif def_x >= 0.25 * pitch_length_m:
        block_height = "mid_block"
    else:
        block_height = "low_block"

    return PressingSnapshot(
        available=True,
        status="measured",
        defending_team=defending_team,
        nearest_presser_player_id=presser_id,
        nearest_defender_dist_m=round(pr.nearest_opponent_dist_m, 3),
        min_defender_arrival_sec=round(pr.min_opponent_arrival_time_sec, 3) if pr.min_opponent_arrival_time_sec is not None else None,
        defenders_within_3m=int(pr.counts_within_radii.get("3m", 0)),
        defenders_within_5m=int(pr.counts_within_radii.get("5m", 0)),
        defenders_within_10m=int(pr.counts_within_radii.get("10m", 0)),
        pressure_index=round(pr.pressure_index, 4) if pr.pressure_index is not None else None,
        pressing_candidate=pressing_cand,
        block_height=block_height,
    )


def compute_rest_defence(
    *,
    possession_team: Optional[TeamSide],
    ball_att_ltr_m: Optional[np.ndarray],
    ball_xy_valid: bool,
    att_positions_ltr_m: np.ndarray,
    att_xy_valid: Optional[np.ndarray],
    att_player_ids: Tuple[str, ...],
    pitch_length_m: float,
    config: TacticalStateConfig,
) -> RestDefenceSnapshot:
    """
    Evaluates rest defence behind the ball (in possessing team's L->R coordinates).
    Emits e.g. '2+3' / '3+2' ONLY when sufficient players are observed and clear 2-band
    longitudinal separation exists; never guesses when evidence is insufficient.
    """
    if possession_team is None:
        return RestDefenceSnapshot(available=False, status="unavailable_possession", reason="possession_unknown_or_contested")
    if not ball_xy_valid or ball_att_ltr_m is None or not (np.isfinite(ball_att_ltr_m[0]) and np.isfinite(ball_att_ltr_m[1])):
        return RestDefenceSnapshot(available=False, status="unavailable_ball", covered_team=possession_team, reason="ball_invalid")

    valid_pts, orig_idxs = filter_valid_positions(att_positions_ltr_m, att_xy_valid)
    if len(valid_pts) < 6:
        return RestDefenceSnapshot(
            available=False,
            status="insufficient_players",
            covered_team=possession_team,
            reason=f"valid_team_players ({len(valid_pts)}) < 6",
        )

    # Optionally skip deepest player if positioned inside own box far behind rest (GK guard)
    xs = valid_pts[:, 0]
    order = np.argsort(xs)
    keep_local = order
    if len(valid_pts) >= 9 and xs[order[0]] < 0.16 * pitch_length_m and (xs[order[1]] - xs[order[0]]) >= 6.0:
        keep_local = order[1:]

    ball_x = float(ball_att_ltr_m[0])
    behind_local = [int(li) for li in keep_local if valid_pts[li, 0] <= ball_x - config.rest_defence_min_lag_m]
    # Keep deepest <= 6 outfield cover players (purely behind/at ball)
    if len(behind_local) < 2:
        return RestDefenceSnapshot(
            available=False,
            status="insufficient_players",
            covered_team=possession_team,
            rest_players_count=len(behind_local),
            rest_player_ids=tuple(att_player_ids[int(orig_idxs[li])] for li in behind_local if int(orig_idxs[li]) < len(att_player_ids)),
            reason=f"rest_players_behind_ball ({len(behind_local)}) < 2",
        )

    rest_pts = valid_pts[behind_local]
    rest_ids = tuple(
        att_player_ids[int(orig_idxs[li])]
        for li in behind_local
        if int(orig_idxs[li]) < len(att_player_ids)
    )
    rest_depth = float(np.max(rest_pts[:, 0]) - np.min(rest_pts[:, 0]))
    rest_width = float(np.max(rest_pts[:, 1]) - np.min(rest_pts[:, 1]))

    # Partition rest players into deep + midfield cover bands only if sorted gap >= rest_defence_band_gap_m
    rest_xs = np.sort(rest_pts[:, 0])
    gaps = np.diff(rest_xs)
    max_gap_idx = int(np.argmax(gaps))
    max_gap = float(gaps[max_gap_idx])

    if len(rest_pts) > 7:
        return RestDefenceSnapshot(
            available=False,
            status="ambiguous_bands",
            covered_team=possession_team,
            rest_players_count=len(rest_pts),
            rest_player_ids=rest_ids,
            rest_depth_m=round(rest_depth, 3),
            rest_width_m=round(rest_width, 3),
            reason=f"too_many_players_behind_ball ({len(rest_pts)}) for compact rest structure",
        )

    if max_gap >= config.rest_defence_band_gap_m:
        deep_cnt = max_gap_idx + 1
        mid_cnt = len(rest_pts) - deep_cnt
        return RestDefenceSnapshot(
            available=True,
            status="measured",
            covered_team=possession_team,
            rest_players_count=len(rest_pts),
            rest_player_ids=rest_ids,
            deep_cover_count=deep_cnt,
            mid_cover_count=mid_cnt,
            structure_label=f"{deep_cnt}+{mid_cnt}",
            rest_depth_m=round(rest_depth, 3),
            rest_width_m=round(rest_width, 3),
        )

    return RestDefenceSnapshot(
        available=True,
        status="measured",
        covered_team=possession_team,
        rest_players_count=len(rest_pts),
        rest_player_ids=rest_ids,
        deep_cover_count=len(rest_pts),
        mid_cover_count=0,
        structure_label=f"{len(rest_pts)}+0",
        rest_depth_m=round(rest_depth, 3),
        rest_width_m=round(rest_width, 3),
        reason="single_line_cover_no_split_gap",
    )


def compute_overload_and_transition(
    *,
    possession_team: Optional[TeamSide],
    ball_att_ltr_m: Optional[np.ndarray],
    ball_xy_valid: bool,
    att_positions_ltr_m: np.ndarray,
    def_positions_ltr_m: np.ndarray,
    att_xy_valid: Optional[np.ndarray],
    def_xy_valid: Optional[np.ndarray],
    pitch_length_m: float,
    pitch_width_m: float,
    config: TacticalStateConfig,
    ppcf_grid: Optional[np.ndarray] = None,
    grid_X: Optional[np.ndarray] = None,
    grid_Y: Optional[np.ndarray] = None,
    cell_area_m2: Optional[float] = None,
) -> OverloadAndTransitionSnapshot:
    if possession_team is None:
        return OverloadAndTransitionSnapshot(available=False, status="unavailable_possession")
    if not ball_xy_valid or ball_att_ltr_m is None or not (np.isfinite(ball_att_ltr_m[0]) and np.isfinite(ball_att_ltr_m[1])):
        return OverloadAndTransitionSnapshot(available=False, status="unavailable_ball", attacking_team=possession_team)

    att_pts, _ = filter_valid_positions(att_positions_ltr_m, att_xy_valid)
    def_pts, _ = filter_valid_positions(def_positions_ltr_m, def_xy_valid)
    if len(att_pts) == 0 or len(def_pts) == 0:
        return OverloadAndTransitionSnapshot(available=False, status="insufficient_players", attacking_team=possession_team)

    bx, by = float(ball_att_ltr_m[0]), float(ball_att_ltr_m[1])
    local_reg = RectRegion(
        x_min_m=max(0.0, bx - config.overload_box_half_x_m),
        x_max_m=min(pitch_length_m, bx + config.overload_box_half_x_m),
        y_min_m=max(0.0, by - config.overload_box_half_y_m),
        y_max_m=min(pitch_width_m, by + config.overload_box_half_y_m),
    )
    loc_sup = compute_region_superiority(
        local_reg,
        att_positions_ltr_m,
        def_positions_ltr_m,
        att_xy_valid=att_xy_valid,
        def_xy_valid=def_xy_valid,
        ppcf_grid=ppcf_grid,
        grid_X=grid_X,
        grid_Y=grid_Y,
        cell_area_m2=cell_area_m2,
    )
    half_reg = RectRegion(
        x_min_m=0.5 * pitch_length_m,
        x_max_m=pitch_length_m,
        y_min_m=0.0,
        y_max_m=pitch_width_m,
    )
    half_sup = compute_region_superiority(
        half_reg,
        att_positions_ltr_m,
        def_positions_ltr_m,
        att_xy_valid=att_xy_valid,
        def_xy_valid=def_xy_valid,
    )

    def_behind_ball = int(np.sum(def_pts[:, 0] >= bx))
    def_deep_line = float(np.percentile(def_pts[:, 0], 85)) if len(def_pts) >= 2 else float(def_pts[0, 0])
    att_ahead_line = int(np.sum(att_pts[:, 0] > def_deep_line))

    # Transition exposure combines attacking deficit behind ball + local offensive commitment
    att_behind_ball = int(np.sum(att_pts[:, 0] <= bx))
    deficit = max(0.0, 1.0 - float(att_behind_ball) / 4.0)
    def_outnumbered = max(0.0, min(1.0, float(att_ahead_line) / max(1.0, float(def_behind_ball))))
    exposure = float(np.clip(0.5 * deficit + 0.5 * def_outnumbered, 0.0, 1.0))

    return OverloadAndTransitionSnapshot(
        available=True,
        status="measured",
        attacking_team=possession_team,
        ball_zone_att_count=loc_sup.att_count_in_region,
        ball_zone_def_count=loc_sup.def_count_in_region,
        ball_zone_superiority=loc_sup.numerical_difference,
        ball_zone_control_share=round(loc_sup.modelled_att_control_share, 4) if loc_sup.modelled_att_control_share is not None else None,
        attacking_half_superiority=half_sup.numerical_difference,
        defenders_behind_ball_count=def_behind_ball,
        attackers_ahead_of_def_line_count=att_ahead_line,
        transition_exposure_index=round(exposure, 4),
        overload_candidate=bool(loc_sup.numerical_difference >= 1),
    )


def compute_passing_network(
    *,
    possession_team: Optional[TeamSide],
    carrier_player_id: Optional[str],
    ball_att_ltr_m: Optional[np.ndarray],
    ball_xy_valid: bool,
    att_positions_ltr_m: np.ndarray,
    att_xy_valid: Optional[np.ndarray],
    att_player_ids: Tuple[str, ...],
    def_positions_ltr_m: np.ndarray,
    def_velocities_ltr_mps: Optional[np.ndarray],
    def_xy_valid: Optional[np.ndarray],
    def_vel_valid: Optional[np.ndarray],
    def_player_ids: Tuple[str, ...],
    spatial_config: SpatialConfig,
    tactical_config: TacticalStateConfig,
) -> PassingNetworkSnapshot:
    if possession_team is None:
        return PassingNetworkSnapshot(available=False, status="unavailable_possession")
    if not ball_xy_valid or ball_att_ltr_m is None or not (np.isfinite(ball_att_ltr_m[0]) and np.isfinite(ball_att_ltr_m[1])):
        return PassingNetworkSnapshot(available=False, status="unavailable_ball")
    if not carrier_player_id or carrier_player_id not in att_player_ids:
        return PassingNetworkSnapshot(available=False, status="unavailable_carrier")

    carrier_idx = att_player_ids.index(carrier_player_id)
    if (
        carrier_idx >= len(att_positions_ltr_m)
        or (att_xy_valid is not None and not bool(att_xy_valid[carrier_idx]))
        or not (np.isfinite(att_positions_ltr_m[carrier_idx, 0]) and np.isfinite(att_positions_ltr_m[carrier_idx, 1]))
    ):
        return PassingNetworkSnapshot(available=False, status="unavailable_carrier", carrier_player_id=carrier_player_id)

    passer_xy = att_positions_ltr_m[carrier_idx, :2]
    att_pts, att_orig = filter_valid_positions(att_positions_ltr_m, att_xy_valid)
    receivers = [(int(oi), pt) for pt, oi in zip(att_pts, att_orig) if int(oi) != carrier_idx and int(oi) < len(att_player_ids)]
    if not receivers:
        return PassingNetworkSnapshot(available=False, status="no_valid_receivers", carrier_player_id=carrier_player_id)

    def_pts, def_orig = filter_valid_positions(def_positions_ltr_m, def_xy_valid)
    recv_coords = np.asarray([pt for _, pt in receivers], dtype=float)
    shadow_union = np.zeros(len(receivers), dtype=bool)
    if len(def_pts) > 0:
        for d_pt in def_pts:
            if np.linalg.norm(d_pt - passer_xy) <= 25.0:
                cs = compute_cover_shadow_cone(
                    ball_xy=ball_att_ltr_m[:2],
                    blocker_xy=d_pt,
                    target_points=recv_coords,
                    blocker_radius_m=1.2,
                )
                if cs.available:
                    shadow_union |= cs.in_shadow

    options: List[PassingOptionSummary] = []
    feasible_cnt = 0
    contested_cnt = 0
    blocked_cnt = 0
    best_forward_margin: Optional[float] = None

    for idx_r, (oi, r_pt) in enumerate(receivers):
        res = compute_passing_corridor_feasibility(
            passer_xy=passer_xy,
            target_xy=r_pt,
            def_positions=def_positions_ltr_m,
            def_velocities=def_velocities_ltr_mps,
            def_xy_valid=def_xy_valid,
            def_vel_valid=def_vel_valid,
            pass_speed_mps=tactical_config.pass_speed_mps,
            config=spatial_config,
        )
        if res.status == "feasible":
            feasible_cnt += 1
        elif res.status == "contested":
            contested_cnt += 1
        elif res.status == "blocked":
            blocked_cnt += 1

        margin = res.min_interception_margin_sec
        if margin is not None and r_pt[0] > passer_xy[0]:
            if best_forward_margin is None or margin > best_forward_margin:
                best_forward_margin = margin

        blocker_id = None
        if res.status in ("blocked", "contested") and res.critical_point_m is not None and len(def_pts) > 0:
            crit_arr = np.asarray(res.critical_point_m, dtype=float)
            nearest_def_local = int(np.argmin(np.linalg.norm(def_pts - crit_arr, axis=1)))
            orig_d_idx = int(def_orig[nearest_def_local])
            if 0 <= orig_d_idx < len(def_player_ids):
                blocker_id = def_player_ids[orig_d_idx]
        options.append(
            PassingOptionSummary(
                receiver_player_id=att_player_ids[oi],
                receiver_distance_m=round(float(np.linalg.norm(r_pt - passer_xy)), 3),
                corridor_status=res.status,
                min_interception_margin_sec=round(margin, 3) if margin is not None else None,
                in_cover_shadow=bool(shadow_union[idx_r]),
                blocking_defender_player_id=blocker_id,
            )
        )

    # Sort best margin first for bounded compact API payload
    options.sort(
        key=lambda o: (
            -(o.min_interception_margin_sec if o.min_interception_margin_sec is not None else -999.0),
            o.receiver_distance_m,
        )
    )
    return PassingNetworkSnapshot(
        available=True,
        status="measured",
        carrier_player_id=carrier_player_id,
        feasible_lane_count=feasible_cnt,
        contested_lane_count=contested_cnt,
        blocked_lane_count=blocked_cnt,
        best_forward_margin_sec=round(best_forward_margin, 3) if best_forward_margin is not None else None,
        top_options=tuple(options[: tactical_config.max_pass_options]),
    )
