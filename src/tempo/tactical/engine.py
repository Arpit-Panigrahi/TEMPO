"""
Tactical State Engine Orchestrator (Phase 04).

Produces `MatchTacticalStateTimeline` from `MatchWorldState` (v2) + `SpatialEngine` (v3)
without retrospective leakage when run on `FeatureMode.PAST_ONLY_CAUSAL` trajectories.
"""

from __future__ import annotations

from collections import defaultdict
from typing import Any, Dict, List, Optional, Sequence, Set, Tuple
import numpy as np

from tempo.analytics.pitch_control import SpatialConfig
from tempo.analytics.spatial_service import SpatialEngine, SpatialFrameInput, SpatialFrameResult
from tempo.data.kinematics import fill_neutral_velocities
from tempo.data.world_state import (
    AttackDirection,
    EventReference,
    FeatureMode,
    FrameKey,
    MatchWorldState,
    NormalizedDirectionView,
    TeamSide,
)
from tempo.tactical.possession import CausalPossessionStateMachine
from tempo.tactical.primitives import (
    compute_overload_and_transition,
    compute_passing_network,
    compute_pressing_snapshot,
    compute_rest_defence,
    compute_team_structure,
)
from tempo.tactical.state_contract import (
    FrameTacticalState,
    MatchTacticalStateTimeline,
    TACTICAL_STATE_VERSION,
    TacticalStateConfig,
)


class TacticalStateEngine:
    """Authoritative Phase 04 tactical state evaluator."""

    def __init__(
        self,
        config: Optional[TacticalStateConfig] = None,
        spatial_engine: Optional[SpatialEngine] = None,
    ):
        self.config = config or TacticalStateConfig()
        self.spatial_engine = spatial_engine

    def evaluate_world_state(
        self,
        world_state: MatchWorldState,
        events: Sequence[EventReference] = (),
        *,
        spatial_config: Optional[SpatialConfig] = None,
        include_ppcf: bool = False,
        ppcf_frame_indices: Optional[Set[int]] = None,
        spatial_results_by_idx: Optional[Dict[int, SpatialFrameResult]] = None,
    ) -> MatchTacticalStateTimeline:
        """
        Evaluates all frames 0..T-1 sequentially using canonical world state & causal event
        filtering. Preserves exact prefix invariance under `FeatureMode.PAST_ONLY_CAUSAL`.
        """
        meta = world_state.metadata
        pitch_len = float(meta.pitch_length_m)
        pitch_wid = float(meta.pitch_width_m)

        sp_cfg = spatial_config or (
            self.spatial_engine.config
            if self.spatial_engine is not None
            else SpatialConfig(pitch_length_m=pitch_len, pitch_width_m=pitch_wid)
        )
        if abs(sp_cfg.pitch_length_m - pitch_len) > 1e-6 or abs(sp_cfg.pitch_width_m - pitch_wid) > 1e-6:
            sp_cfg = sp_cfg.model_copy(update={"pitch_length_m": pitch_len, "pitch_width_m": pitch_wid})

        sp_engine = self.spatial_engine
        if include_ppcf and sp_engine is None:
            sp_engine = SpatialEngine(config=sp_cfg)
        elif sp_engine is not None and (
            abs(sp_engine.config.pitch_length_m - pitch_len) > 1e-6
            or abs(sp_engine.config.pitch_width_m - pitch_wid) > 1e-6
        ):
            sp_engine = SpatialEngine(config=sp_cfg)

        home_ids = tuple(p.player_id for p in meta.home_roster)
        away_ids = tuple(p.player_id for p in meta.away_roster)

        # Precompute per-period directional views (home L->R and away L->R) cleanly
        unique_periods = sorted({int(p) for p in world_state.periods.tolist()})
        norm_views: Dict[Tuple[int, TeamSide], NormalizedDirectionView] = {}
        period_dir_ltr: Dict[Tuple[int, TeamSide], bool] = {}
        for p in unique_periods:
            for side in (TeamSide.HOME, TeamSide.AWAY):
                view = world_state.normalize_attack_direction(side, period=p)
                norm_views[(p, side)] = view
                period_dir_ltr[(p, side)] = not view.transform.flip_180_applied

        # Pre-index valid neutral-filled canonical velocities cleanly
        home_vel_filled, _ = fill_neutral_velocities(world_state.home_vel_mps, world_state.home_vel_valid, 0.0)
        away_vel_filled, _ = fill_neutral_velocities(world_state.away_vel_mps, world_state.away_vel_valid, 0.0)

        # Sort events strictly by (period, start_frame_id) and advance monotonically per frame
        # so causal evaluation at frame t never peeks at any event with start_frame_id > cur_fid.
        events_by_period: Dict[int, List[EventReference]] = defaultdict(list)
        for ev in events:
            if ev.start_frame_id is not None:
                events_by_period[int(ev.period)].append(ev)
        for p in events_by_period:
            events_by_period[p].sort(key=lambda e: (int(e.start_frame_id or 0), int(e.event_index)))

        ev_cursors: Dict[int, int] = {p: 0 for p in unique_periods}
        seen_events_by_period: Dict[int, List[EventReference]] = defaultdict(list)

        fsm = CausalPossessionStateMachine(
            config=self.config,
            pitch_length_m=pitch_len,
            pitch_width_m=pitch_wid,
            home_player_ids=home_ids,
            away_player_ids=away_ids,
        )

        frames_out: List[FrameTacticalState] = []
        T = world_state.num_frames
        is_causal = world_state.provenance.feature_mode == FeatureMode.PAST_ONLY_CAUSAL

        for idx in range(T):
            p = int(world_state.periods[idx])
            fid = int(world_state.source_frame_ids[idx])
            t_sec = float(world_state.source_timestamps_sec[idx])
            p_elapsed = float(world_state.period_elapsed_sec[idx])

            # Advance causal event cursor up to cur_fid ONLY
            p_evs = events_by_period.get(p, [])
            cur = ev_cursors.get(p, 0)
            while cur < len(p_evs) and (p_evs[cur].start_frame_id or 0) <= fid:
                seen_events_by_period[p].append(p_evs[cur])
                cur += 1
            ev_cursors[p] = cur

            # Wait: for retrospective mode only we still feed causal_events <= fid (consistent timeline)
            poss = fsm.step(
                frame_idx=idx,
                period=p,
                source_frame_id=fid,
                time_sec=t_sec,
                home_xy_m=world_state.home_xy_m[idx],
                home_vel_mps=home_vel_filled[idx],
                home_xy_valid=world_state.home_xy_valid[idx],
                home_vel_valid=world_state.home_vel_valid[idx],
                away_xy_m=world_state.away_xy_m[idx],
                away_vel_mps=away_vel_filled[idx],
                away_xy_valid=world_state.away_xy_valid[idx],
                away_vel_valid=world_state.away_vel_valid[idx],
                ball_xy_m=world_state.ball_xy_m[idx],
                ball_vel_mps=world_state.ball_vel_mps[idx],
                ball_xy_valid=bool(world_state.ball_xy_valid[idx]),
                ball_vel_valid=bool(world_state.ball_vel_valid[idx]),
                home_attacks_ltr=period_dir_ltr[(p, TeamSide.HOME)],
                away_attacks_ltr=period_dir_ltr[(p, TeamSide.AWAY)],
                causal_events=seen_events_by_period[p],
            )

            hv = norm_views[(p, TeamSide.HOME)]
            av = norm_views[(p, TeamSide.AWAY)]

            home_struct = compute_team_structure(
                TeamSide.HOME, hv.home_xy_m[idx], world_state.home_xy_valid[idx], pitch_len, self.config
            )
            away_struct = compute_team_structure(
                TeamSide.AWAY, av.away_xy_m[idx], world_state.away_xy_valid[idx], pitch_len, self.config
            )

            # Frame aligned to possessing team's L->R attacking direction
            poss_team = poss.possession_team
            if poss_team == TeamSide.HOME:
                pv = hv
                att_xy, att_vel, att_xm, att_vm, att_ids = (
                    pv.home_xy_m[idx], pv.home_vel_mps[idx], world_state.home_xy_valid[idx], world_state.home_vel_valid[idx], home_ids
                )
                def_xy, def_vel, def_xm, def_vm, def_ids = (
                    pv.away_xy_m[idx], pv.away_vel_mps[idx], world_state.away_xy_valid[idx], world_state.away_vel_valid[idx], away_ids
                )
                def_struct_own = away_struct
                ball_ltr = pv.ball_xy_m[idx]
            elif poss_team == TeamSide.AWAY:
                pv = av
                att_xy, att_vel, att_xm, att_vm, att_ids = (
                    pv.away_xy_m[idx], pv.away_vel_mps[idx], world_state.away_xy_valid[idx], world_state.away_vel_valid[idx], away_ids
                )
                def_xy, def_vel, def_xm, def_vm, def_ids = (
                    pv.home_xy_m[idx], pv.home_vel_mps[idx], world_state.home_xy_valid[idx], world_state.home_vel_valid[idx], home_ids
                )
                def_struct_own = home_struct
                ball_ltr = pv.ball_xy_m[idx]
            else:
                pv = hv
                att_xy = np.empty((0, 2), dtype=float)
                att_vel = np.empty((0, 2), dtype=float)
                att_xm = np.empty((0,), dtype=bool)
                att_vm = np.empty((0,), dtype=bool)
                att_ids = ()
                def_xy = np.empty((0, 2), dtype=float)
                def_vel = np.empty((0, 2), dtype=float)
                def_xm = np.empty((0,), dtype=bool)
                def_vm = np.empty((0,), dtype=bool)
                def_ids = ()
                def_struct_own = away_struct
                ball_ltr = pv.ball_xy_m[idx]

            ball_ok = bool(world_state.ball_xy_valid[idx] and poss.ball_in_play_state == "in_play")

            pressing = compute_pressing_snapshot(
                possession_team=poss_team,
                ball_xy_m=ball_ltr,
                ball_xy_valid=ball_ok,
                def_positions_m=def_xy,
                def_velocities_mps=def_vel,
                def_xy_valid=def_xm,
                def_vel_valid=def_vm,
                def_player_ids=def_ids,
                def_structure_own_ltr=def_struct_own,
                pitch_length_m=pitch_len,
                spatial_config=sp_cfg,
                tactical_config=self.config,
            )

            rest_def = compute_rest_defence(
                possession_team=poss_team,
                ball_att_ltr_m=ball_ltr,
                ball_xy_valid=ball_ok,
                att_positions_ltr_m=att_xy,
                att_xy_valid=att_xm,
                att_player_ids=att_ids,
                pitch_length_m=pitch_len,
                config=self.config,
            )

            # Optional authoritative PPCF share lookup for ball zone
            ppcf_grid = None
            grid_X = None
            grid_Y = None
            cell_area_m2 = None
            if spatial_results_by_idx and idx in spatial_results_by_idx:
                sr = spatial_results_by_idx[idx]
                if sr.available and sr.ppcf is not None and sp_engine is not None:
                    ppcf_grid = sr.ppcf
                    grid_X = sp_engine.pc_engine.grid_X
                    grid_Y = sp_engine.pc_engine.grid_Y
                    cell_area_m2 = sp_engine.pc_engine.cell_area
            elif (
                sp_engine is not None
                and poss_team is not None
                and (include_ppcf or (ppcf_frame_indices is not None and idx in ppcf_frame_indices))
            ):
                sp_in = SpatialFrameInput(
                    frame_key=FrameKey(match_id=meta.match_id, period=p, source_frame_id=fid),
                    feature_mode=world_state.provenance.feature_mode,
                    scenario="observed",
                    att_xy_m=att_xy,
                    att_vel_mps=att_vel,
                    att_xy_valid=att_xm,
                    att_vel_valid=att_vm,
                    def_xy_m=def_xy,
                    def_vel_mps=def_vel,
                    def_xy_valid=def_xm,
                    def_vel_valid=def_vm,
                    ball_xy_m=ball_ltr,
                    ball_xy_valid=ball_ok,
                )
                sr = sp_engine.evaluate_frame(sp_in)
                if sr.available and sr.ppcf is not None:
                    ppcf_grid = sr.ppcf
                    grid_X = sp_engine.pc_engine.grid_X
                    grid_Y = sp_engine.pc_engine.grid_Y
                    cell_area_m2 = sp_engine.pc_engine.cell_area

            overload = compute_overload_and_transition(
                possession_team=poss_team,
                ball_att_ltr_m=ball_ltr,
                ball_xy_valid=ball_ok,
                att_positions_ltr_m=att_xy,
                def_positions_ltr_m=def_xy,
                att_xy_valid=att_xm,
                def_xy_valid=def_xm,
                pitch_length_m=pitch_len,
                pitch_width_m=pitch_wid,
                config=self.config,
                ppcf_grid=ppcf_grid,
                grid_X=grid_X,
                grid_Y=grid_Y,
                cell_area_m2=cell_area_m2,
            )

            passing = compute_passing_network(
                possession_team=poss_team,
                carrier_player_id=poss.carrier_player_id,
                ball_att_ltr_m=ball_ltr,
                ball_xy_valid=ball_ok,
                att_positions_ltr_m=att_xy,
                att_xy_valid=att_xm,
                att_player_ids=att_ids,
                def_positions_ltr_m=def_xy,
                def_velocities_ltr_mps=def_vel,
                def_xy_valid=def_xm,
                def_vel_valid=def_vm,
                def_player_ids=def_ids,
                spatial_config=sp_cfg,
                tactical_config=self.config,
            )

            frames_out.append(
                FrameTacticalState(
                    frame_key=FrameKey(match_id=meta.match_id, period=p, source_frame_id=fid),
                    frame_idx=idx,
                    period=p,
                    source_timestamp_sec=round(t_sec, 4),
                    period_elapsed_sec=round(p_elapsed, 4),
                    feature_mode=world_state.provenance.feature_mode,
                    possession=poss,
                    home_structure=home_struct,
                    away_structure=away_struct,
                    pressing=pressing,
                    rest_defence=rest_def,
                    overload=overload,
                    passing=passing,
                )
            )

        intervals = fsm.get_intervals()
        return MatchTacticalStateTimeline(
            schema_version=TACTICAL_STATE_VERSION,
            match_id=meta.match_id,
            feature_mode=world_state.provenance.feature_mode,
            config=self.config,
            provenance={
                "world_state_schema": world_state.provenance.schema_version,
                "spatial_model_version": sp_cfg.model_version,
                "config_digest": self.config.config_digest(),
                "no_future_leakage_guaranteed": bool(is_causal),
                "total_frames": T,
                "total_intervals": len(intervals),
            },
            frames=tuple(frames_out),
            intervals=intervals,
        )
