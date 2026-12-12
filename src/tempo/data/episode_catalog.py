"""
Tactical Episode Cataloger & Authoritative Spatial Match Provider (Phase 03).

Unifies episode computation and frame-level pitch control queries under a single
deterministic SpatialConfig & SpatialEngine operating directly on canonical
MatchWorldState / NormalizedDirectionView trajectories and validity masks.
"""

from __future__ import annotations

import copy
from typing import Any, Dict, List, Optional, Tuple
import numpy as np

from tempo.analytics.pitch_control import PitchControlEngine, SpatialConfig
from tempo.analytics.spatial_service import (
    SpatialEngine,
    SpatialFrameCache,
    SpatialFrameInput,
    SpatialFrameResult,
)
from tempo.causal.scm_domino import SCMDominoDetector
from tempo.causal.prospective_domino import (
    PROSPECTIVE_DOMINO_VERSION,
    ProspectiveDominoConfig,
    ProspectiveDominoDetector,
)
from tempo.causal.domino_eval import evaluate_prospective_detection
from tempo.causal.scenario_service import (
    SCENARIO_SCHEMA_VERSION,
    ScenarioEvaluator,
    ScenarioRequest,
    ScenarioResult,
    ScenarioStore,
)
from tempo.data.kinematics import KinematicsConfig, compute_kinematics, fill_neutral_velocities
from tempo.data.metrica_adapter import (
    METRICA_ADAPTER_VERSION,
    MetricaCanonicalAdapter,
    MetricaMatchConfig,
    anchor_event_to_world_state,
    metrica_sample_game1_directions,
)
from tempo.data.world_state import (
    FeatureMode,
    FrameKey,
    MatchWorldState,
    TeamSide,
    WORLD_STATE_SCHEMA_VERSION,
)
from tempo.tactical.engine import TacticalStateEngine
from tempo.tactical.state_contract import MatchTacticalStateTimeline, TACTICAL_STATE_VERSION


class EpisodeCatalog:
    """Manages match-aware tactical episodes and authoritative per-frame spatial queries."""

    def __init__(
        self,
        data_dir: str = "data/metrica",
        config: Optional[MetricaMatchConfig] = None,
        feature_mode: FeatureMode = FeatureMode.RETROSPECTIVE_CENTERED,
        grid_nx: int = 45,
        grid_ny: int = 30,
    ):
        resolved_cfg = config or MetricaMatchConfig(
            attack_directions=metrica_sample_game1_directions()
        )
        self.feature_mode = feature_mode
        self.grid_nx = int(grid_nx)
        self.grid_ny = int(grid_ny)
        self._adapters: Dict[str, MetricaCanonicalAdapter] = {}
        self._default_match_id = resolved_cfg.match_id
        self.register_match(data_dir=data_dir, config=resolved_cfg)

        default_spatial_cfg = SpatialConfig(
            pitch_length_m=float(resolved_cfg.pitch_length_m),
            pitch_width_m=float(resolved_cfg.pitch_width_m),
            grid_nx=self.grid_nx,
            grid_ny=self.grid_ny,
        )
        self.spatial_engine = SpatialEngine(config=default_spatial_cfg)
        self.pc_engine = self.spatial_engine.pc_engine
        self.detector = SCMDominoDetector(fps=resolved_cfg.nominal_fps or 25.0, pitch_control_engine=self.pc_engine)
        self.tactical_engine = TacticalStateEngine(spatial_engine=self.spatial_engine)

        self._cache: Dict[str, Dict] = {}
        self._match_cache: Dict[Tuple[str, str], Dict] = {}
        self._spatial_contexts: Dict[str, Dict[str, Any]] = {}
        self._frame_cache = SpatialFrameCache(maxsize=512)
        self._tactical_cache: Dict[Tuple[str, str], MatchTacticalStateTimeline] = {}
        self._prospective_cache: Dict[Tuple[str, str, str], Dict[str, Any]] = {}
        self._scenario_store = ScenarioStore(maxsize=128)
        self._manifest: Optional[List[Dict]] = None

    def register_match(self, data_dir: str, config: MetricaMatchConfig) -> None:
        """Registers a local match adapter cleanly (supports arbitrary match IDs/configs)."""
        if config.match_id in self._adapters:
            raise ValueError(f"Duplicate match_id registration: {config.match_id}")
        self._adapters[config.match_id] = MetricaCanonicalAdapter(data_dir=data_dir, config=config)
        if hasattr(self, "_manifest"):
            self._manifest = None

    @property
    def adapter(self) -> MetricaCanonicalAdapter:
        return self._adapters[self._default_match_id]

    def _spatial_engine_for_match(self, pitch_len: float, pitch_wid: float) -> SpatialEngine:
        if (
            abs(self.spatial_engine.config.pitch_length_m - pitch_len) < 1e-6
            and abs(self.spatial_engine.config.pitch_width_m - pitch_wid) < 1e-6
        ):
            return self.spatial_engine
        cfg = self.spatial_engine.config.model_copy(
            update={"pitch_length_m": float(pitch_len), "pitch_width_m": float(pitch_wid)}
        )
        return SpatialEngine(config=cfg)

    def get_manifest(self) -> List[Dict]:
        if self._manifest is not None:
            return list(self._manifest)

        manifest: List[Dict] = []
        multiple_matches = len(self._adapters) > 1

        for match_id, adapter in self._adapters.items():
            events = adapter.load_events()
            ep_id_counter = 1
            for i, ev in enumerate(events):
                is_goal = "GOAL" in (ev.subtype or "") and ev.event_type == "SHOT"
                is_key_shot = ev.event_type == "SHOT" and not is_goal

                if is_goal or (is_key_shot and ep_id_counter <= 6):
                    base_id = (
                        f"ep_{ep_id_counter:02d}_{'goal' if is_goal else 'shot'}_"
                        f"{(ev.actor_label or 'unknown').lower()}"
                    )
                    ep_id = (
                        base_id
                        if (not multiple_matches or match_id == self._default_match_id)
                        else f"{match_id}__{base_id}"
                    )
                    start_t = ev.start_time_sec if ev.start_time_sec is not None else 0.0
                    time_min = int(start_t // 60)
                    time_sec = int(start_t % 60)
                    team_lbl = ev.source_team_label or (ev.team.value.capitalize() if ev.team else "Unknown")
                    label = f"{time_min:02d}:{time_sec:02d} - {'GOAL' if is_goal else 'SHOT'} ({team_lbl}: {ev.actor_label})"

                    manifest.append({
                        "id": ep_id,
                        "match_id": match_id,
                        "event_index": i,
                        "label": label,
                        "period": int(ev.period),
                        "start_time_sec": float(start_t),
                        "frame": int(ev.start_frame_id if ev.start_frame_id is not None else 0),
                        "team": team_lbl,
                        "player": ev.actor_label,
                        "subtype": ev.subtype,
                        "is_goal": is_goal,
                        "sample_selection": "retrospective_shot_conditioned",
                        "selection_bias_note": "Retrospective event-conditioned selection (terminal shot/goal); not an unbiased prospective possession sample.",
                    })
                    ep_id_counter += 1

        self._manifest = manifest
        return list(manifest)

    def sample_full_match_intervals(
        self,
        match_id: Optional[str] = None,
        interval_duration_sec: float = 10.0,
        step_sec: float = 5.0,
    ) -> List[Dict[str, Any]]:
        """
        Generates an unbiased prospective sample of sequential time intervals across the full match stream.
        Unlike the 8 editorial episodes which are retrospectively conditioned on terminal shots/goals,
        this generator segments the timeline without outcome conditioning, tagging:
        - negatives (no shot, no goal)
        - contested / neutral periods
        - strict match period boundaries (no bleed across half-time or full-time)
        """
        target_match = match_id or self._default_match_id
        adapter = self._adapters.get(target_match)
        if adapter is None:
            raise KeyError(f"Match '{target_match}' not loaded in catalog.")

        events = adapter.load_events()
        shots = [
            ev for ev in events
            if ev.event_type == "SHOT" and ev.start_time_sec is not None
        ]

        period_times: Dict[int, Tuple[float, float]] = {}
        for ev in events:
            if ev.start_time_sec is not None and ev.period in (1, 2):
                p = ev.period
                t = float(ev.start_time_sec)
                if p not in period_times:
                    period_times[p] = (t, t)
                else:
                    period_times[p] = (min(period_times[p][0], t), max(period_times[p][1], t))

        intervals: List[Dict[str, Any]] = []
        interval_counter = 1

        for period, (p_start, p_end) in sorted(period_times.items()):
            cur_t = p_start
            while cur_t + interval_duration_sec <= p_end:
                int_start = cur_t
                int_end = cur_t + interval_duration_sec
                int_id = f"{target_match}_p{period}_int_{interval_counter:04d}"

                int_shots = [
                    s for s in shots
                    if s.period == period and s.start_time_sec is not None and int_start <= s.start_time_sec <= int_end
                ]
                has_shot = len(int_shots) > 0
                has_goal = any("GOAL" in (s.subtype or "") for s in int_shots)

                window_events = [
                    ev for ev in events
                    if ev.period == period and ev.start_time_sec is not None and int_start <= ev.start_time_sec <= int_end
                ]
                home_count = sum(1 for ev in window_events if ev.team and ev.team.value == "home")
                away_count = sum(1 for ev in window_events if ev.team and ev.team.value == "away")
                if home_count > away_count:
                    possession = "Home"
                elif away_count > home_count:
                    possession = "Away"
                else:
                    possession = "Contested"

                fps = float(adapter.config.nominal_fps or 25.0)
                intervals.append({
                    "interval_id": int_id,
                    "match_id": target_match,
                    "period": period,
                    "start_time_sec": round(int_start, 2),
                    "end_time_sec": round(int_end, 2),
                    "start_frame": int(round(int_start * fps)),
                    "end_frame": int(round(int_end * fps)),
                    "sample_selection": "unbiased_prospective_interval",
                    "has_shot": has_shot,
                    "has_goal": has_goal,
                    "shot_count": len(int_shots),
                    "possession_team": possession,
                    "is_negative_interval": not has_shot,
                })
                interval_counter += 1
                cur_t += step_sec

        return intervals

    def get_episode_data(self, episode_id: str) -> Dict:
        if episode_id in self._cache and episode_id in self._spatial_contexts:
            return self._cache[episode_id]

        manifest = self.get_manifest()
        meta = next((m for m in manifest if m["id"] == episode_id), None)
        if meta is None:
            raise KeyError(f"Episode '{episode_id}' not found in catalog.")

        match_id = meta["match_id"]
        adapter = self._adapters[match_id]
        events = adapter.load_events()
        ev_ref = events[meta["event_index"]]
        target_frame = ev_ref.start_frame_id if ev_ref.start_frame_id is not None else meta["frame"]
        period = ev_ref.period
        attacking_team = meta["team"]
        defending_team = "Away" if attacking_team == "Home" else "Home"

        nominal_fps_hint = float(adapter.config.nominal_fps or 25.0)
        frame_start = max(1, int(target_frame) - int(10.0 * nominal_fps_hint))
        frame_end = int(target_frame) + int(1.5 * nominal_fps_hint)

        ws = adapter.load_world_state(
            frame_start=frame_start,
            frame_end=frame_end,
            period=period,
            kinematics=KinematicsConfig(mode=self.feature_mode, max_speed_mps=11.5),
        )
        T = ws.num_frames
        if T == 0:
            raise ValueError(f"No tracking frames loaded for episode '{episode_id}'.")

        anchor = anchor_event_to_world_state(ws, ev_ref, frame_tolerance=0)
        if anchor.aligned_frame_index is None:
            raise ValueError(
                f"Cannot anchor event {ev_ref.event_index} (period={period}, frame={target_frame}) "
                f"for episode '{episode_id}': {anchor.anchor_status} ({anchor.reason})"
            )
        threat_frame_idx = int(anchor.aligned_frame_index)

        att_side = TeamSide.HOME if attacking_team.lower() == "home" else TeamSide.AWAY
        norm = ws.normalize_attack_direction(att_side, period=period)
        flip = norm.transform.flip_180_applied

        home_coords = norm.home_xy_m
        away_coords = norm.away_xy_m
        ball_coords = norm.ball_xy_m

        home_vels, h_vel_fb = fill_neutral_velocities(norm.home_vel_mps, ws.home_vel_valid, fallback=0.0)
        away_vels, a_vel_fb = fill_neutral_velocities(norm.away_vel_mps, ws.away_vel_valid, fallback=0.0)

        home_jerseys = [p.shirt_number or p.source_player_label for p in ws.metadata.home_roster]
        away_jerseys = [p.shirt_number or p.source_player_label for p in ws.metadata.away_roster]
        home_player_ids = [p.player_id for p in ws.metadata.home_roster]
        away_player_ids = [p.player_id for p in ws.metadata.away_roster]

        if att_side == TeamSide.HOME:
            att_coords, att_vels = home_coords, home_vels
            att_xmask, att_vmask = ws.home_xy_valid, ws.home_vel_valid
            def_coords, def_vels, def_jerseys = away_coords, away_vels, away_jerseys
            def_xmask, def_vmask = ws.away_xy_valid, ws.away_vel_valid
        else:
            att_coords, att_vels = away_coords, away_vels
            att_xmask, att_vmask = ws.away_xy_valid, ws.away_vel_valid
            def_coords, def_vels, def_jerseys = home_coords, home_vels, home_jerseys
            def_xmask, def_vmask = ws.home_xy_valid, ws.home_vel_valid

        ep_fps = float(ws.metadata.nominal_fps or 25.0)
        match_spatial = self._spatial_engine_for_match(ws.metadata.pitch_length_m, ws.metadata.pitch_width_m)
        detector = SCMDominoDetector(fps=ep_fps, pitch_control_engine=match_spatial.pc_engine)

        res = detector.analyze_episode(
            att_coords=att_coords,
            att_vels=att_vels,
            def_coords=def_coords,
            def_vels=def_vels,
            ball_coords=ball_coords,
            times_sec=ws.source_timestamps_sec,
            def_jerseys=def_jerseys,
            threat_frame_idx=threat_frame_idx,
            att_xy_valid=att_xmask,
            att_vel_valid=att_vmask,
            def_xy_valid=def_xmask,
            def_vel_valid=def_vmask,
        )

        # Store full-precision spatial arrays/masks so /api/pitch_control has 100% parity
        cf_def_xy_ro = np.array(res.cf_def_coords, dtype=np.float64, copy=True)
        cf_def_xy_ro.setflags(write=False)
        cf_def_vel_arr = res.cf_def_vels if res.cf_def_vels is not None else def_vels
        cf_def_vel_ro = np.array(cf_def_vel_arr, dtype=np.float64, copy=True)
        cf_def_vel_ro.setflags(write=False)
        cf_def_vmask_arr = res.cf_def_vel_valid if res.cf_def_vel_valid is not None else def_vmask
        cf_def_vmask_ro = np.array(cf_def_vmask_arr, dtype=bool, copy=True)
        cf_def_vmask_ro.setflags(write=False)

        self._spatial_contexts[episode_id] = {
            "match_id": match_id,
            "period": int(period),
            "frame_start": int(frame_start),
            "frame_end": int(frame_end),
            "periods": ws.periods,
            "source_frame_ids": ws.source_frame_ids,
            "feature_mode": ws.provenance.feature_mode,
            "world_state": ws,
            "spatial_engine": match_spatial,
            "att_xy": att_coords,
            "att_vel": att_vels,
            "att_xy_valid": att_xmask,
            "att_vel_valid": att_vmask,
            "def_xy": def_coords,
            "def_vel": def_vels,
            "def_xy_valid": def_xmask,
            "def_vel_valid": def_vmask,
            "cf_def_xy": cf_def_xy_ro,
            "cf_def_vel": cf_def_vel_ro,
            "cf_def_vel_valid": cf_def_vmask_ro,
            "ball_xy": ball_coords,
            "ball_xy_valid": ws.ball_xy_valid,
            "domino_frame_idx": int(res.domino_frame),
            "threat_frame_idx": int(threat_frame_idx),
            "total_frames": int(T),
        }

        home_coords_json = ws.sanitize_coords_for_json(home_coords, ws.home_xy_valid)
        away_coords_json = ws.sanitize_coords_for_json(away_coords, ws.away_xy_valid)
        ball_coords_json = ws.sanitize_coords_for_json(ball_coords, ws.ball_xy_valid)
        cf_valid_mask = np.isfinite(res.cf_def_coords[..., 0]) & np.isfinite(res.cf_def_coords[..., 1])
        cf_def_coords_sanitized = ws.sanitize_coords_for_json(res.cf_def_coords, cf_valid_mask)

        actual_gap = round(float(res.actual_gap_width_m), 1) if res.actual_gap_width_m is not None else None
        cf_gap = round(float(res.cf_gap_width_m), 1) if res.cf_gap_width_m is not None else None
        gap_diff = round(actual_gap - cf_gap, 1) if (actual_gap is not None and cf_gap is not None) else None

        mins = int(res.domino_time_sec // 60)
        secs = res.domino_time_sec % 60
        danger_actual_threat = round(float(res.actual_threat_scores[threat_frame_idx]), 1)
        danger_cf_threat = round(float(res.cf_threat_scores[threat_frame_idx]), 1)

        if res.risk_reduction_pct is not None:
            ctrl_change_text = (
                f"shot-zone attacking PPCF shifts from {res.shot_zone_ppcf_actual:.3f} to {res.shot_zone_ppcf_cf:.3f} "
                f"(delta {res.shot_zone_delta_ppcf:+.3f}, {res.risk_reduction_pct:+.1f}% reduction; positive means lower attacking control)."
            )
        else:
            ctrl_change_text = (
                f"shot-zone attacking PPCF shifts from {res.shot_zone_ppcf_actual:.3f} to {res.shot_zone_ppcf_cf:.3f} "
                f"(delta {res.shot_zone_delta_ppcf:+.3f}; relative % unavailable near zero baseline)."
            )

        gap_clause = (
            f"Backline adjacent 2D gap changes from {actual_gap:.1f}m to {cf_gap:.1f}m (delta {gap_diff:+.1f}m)."
            if (actual_gap is not None and cf_gap is not None and gap_diff is not None)
            else "Backline gap unavailable due to missing defender coordinates."
        )

        domino_source_fid = int(ws.source_frame_ids[res.domino_frame])
        threat_source_fid = int(ws.source_frame_ids[threat_frame_idx])

        package = {
            "schema_version": WORLD_STATE_SCHEMA_VERSION,
            "match_id": match_id,
            "episode_id": meta["id"],
            "meta": copy.deepcopy(meta),
            "fps": round(ep_fps, 4),
            "period": int(period),
            "direction_flipped": bool(flip),
            "direction_transform": {
                "attacking_team": norm.transform.attacking_team.value,
                "period": norm.transform.period,
                "source_direction": norm.transform.source_direction.value,
                "flip_180_applied": bool(flip),
                "coordinate_convention": ws.metadata.coordinate_convention.model_dump(mode="json"),
            },
            "feature_mode": ws.provenance.feature_mode.value,
            "spatial_model": {
                "model_version": match_spatial.config.model_version,
                "model_name": match_spatial.config.model_name,
                "config_digest": match_spatial.config.config_digest(),
                "grid_nx": match_spatial.config.grid_nx,
                "grid_ny": match_spatial.config.grid_ny,
                "cell_area_m2": match_spatial.pc_engine.cell_area,
            },
            "total_frames": int(T),
            "source_frame_ids": [int(f) for f in ws.source_frame_ids],
            "periods": [int(p) for p in ws.periods],
            "period_elapsed_sec": [round(float(t), 4) for t in ws.period_elapsed_sec],
            "threat_frame_idx": int(threat_frame_idx),
            "threat_source_frame_id": threat_source_fid,
            "threat_time_sec": round(float(res.threat_time_sec), 2),
            "domino_frame_idx": int(res.domino_frame),
            "domino_source_frame_id": domino_source_fid,
            "domino_time_sec": round(float(res.domino_time_sec), 2),
            "lead_time_sec": round(float(res.lead_time_sec), 2),
            "causal_defender_jersey": str(res.causal_root_jersey),
            "causal_defender_idx": int(res.causal_root_idx),
            "causal_defender_player_id": (
                away_player_ids[res.causal_root_idx]
                if (att_side == TeamSide.HOME and 0 <= res.causal_root_idx < len(away_player_ids))
                else (
                    home_player_ids[res.causal_root_idx]
                    if (att_side == TeamSide.AWAY and 0 <= res.causal_root_idx < len(home_player_ids))
                    else None
                )
            ),
            "causal_error_desc": res.causal_root_error_desc,
            "risk_reduction_pct": res.risk_reduction_pct,
            "risk_reduction_available": bool(res.risk_reduction_available),
            "shot_zone_ppcf_actual": round(float(res.shot_zone_ppcf_actual), 4),
            "shot_zone_ppcf_cf": round(float(res.shot_zone_ppcf_cf), 4),
            "shot_zone_delta_ppcf": round(float(res.shot_zone_delta_ppcf), 4),
            "danger_space_actual_m2": danger_actual_threat,
            "danger_space_cf_m2": danger_cf_threat,
            "danger_space_delta_m2": round(float(res.danger_space_delta_m2), 2),
            "actual_gap_width_m": actual_gap,
            "cf_gap_width_m": cf_gap,
            "gap_definition": res.gap_definition,
            "detection_mode": res.detection_mode,
            "counterfactual_mode": res.counterfactual_mode,
            "times_sec": [round(float(t), 2) for t in ws.source_timestamps_sec],
            "structural_scores": [round(float(s), 3) for s in res.structural_breakdown_scores],
            "actual_danger_scores": [float(s) for s in res.actual_threat_scores],
            "cf_danger_scores": [float(s) for s in res.cf_threat_scores],
            "home_jerseys": home_jerseys,
            "away_jerseys": away_jerseys,
            "home_player_ids": home_player_ids,
            "away_player_ids": away_player_ids,
            "attacking_team": attacking_team,
            "defending_team": defending_team,
            "home_coords": home_coords_json,
            "away_coords": away_coords_json,
            "ball_coords": ball_coords_json,
            "cf_def_coords": cf_def_coords_sanitized,
            "home_xy_valid": [[bool(v) for v in row] for row in ws.home_xy_valid],
            "away_xy_valid": [[bool(v) for v in row] for row in ws.away_xy_valid],
            "ball_xy_valid": [bool(v) for v in ws.ball_xy_valid],
            "home_vel_valid": [[bool(v) for v in row] for row in ws.home_vel_valid],
            "away_vel_valid": [[bool(v) for v in row] for row in ws.away_vel_valid],
            "backline_indices": res.backline_indices,
            "pitch_dims": {
                "length": float(ws.metadata.pitch_length_m),
                "width": float(ws.metadata.pitch_width_m),
            },
            "provenance": {
                "schema_version": WORLD_STATE_SCHEMA_VERSION,
                "adapter_version": METRICA_ADAPTER_VERSION,
                "spatial_model_version": match_spatial.config.model_version,
                "spatial_model_name": match_spatial.config.model_name,
                "source_provider": ws.metadata.source_provider,
                "match_id": match_id,
                "is_synthetic": ws.metadata.is_synthetic,
                "dataset": f"{ws.metadata.source_provider} ({match_id})",
                "episode_id": meta["id"],
                "attacking_team": attacking_team,
                "defending_team": defending_team,
                "feature_mode": ws.provenance.feature_mode.value,
                "velocity_fallback_counts": {"home": h_vel_fb, "away": a_vel_fb},
                "event_anchor": anchor.model_dump(mode="json"),
                "sync_diagnostics": ws.provenance.sync_diagnostics,
                "input_files": ws.provenance.input_files,
                "detection_mode": res.detection_mode,
                "counterfactual_mode": res.counterfactual_mode,
                "gap_definition": res.gap_definition,
                "xg_model_present": False,
                "reactive_opponents": False,
            },
            "cf_dossier": {
                "headline": (
                    f"Retrospective Candidate Breakdown: {defending_team} Defender #{res.causal_root_jersey}"
                    if res.causal_root_jersey else "Retrospective Candidate Breakdown"
                ),
                "executive_summary": (
                    f"Retrospective shot-conditioned search placed a candidate inflection at {mins:02d}:{secs:04.1f} "
                    f"({res.lead_time_sec:.2f}s before shot). Under the fixed-context illustrative anchor hold "
                    f"(unreactive attackers/teammates), {ctrl_change_text} {gap_clause}"
                ),
                "actual_reality": {
                    "label": "Observed Tracking Snapshot",
                    "trigger": f"Candidate inflection flagged at {mins:02d}:{secs:04.1f} during {attacking_team} attack.",
                    "error_mechanism": res.causal_root_error_desc,
                    "tactical_cost": (
                        f"Max adjacent backline 2D gap at candidate frame: "
                        f"{f'{actual_gap:.1f}m' if actual_gap is not None else 'unavailable'}. "
                        f"Observed shot-zone PPCF at shot frame: {res.shot_zone_ppcf_actual:.3f}."
                    ),
                },
                "counterfactual_simulation": {
                    "label": "Fixed-Context Illustrative Intervention",
                    "action": (
                        f"{defending_team} Defender #{res.causal_root_jersey} held at backline median depth from candidate frame onward "
                        "(attackers and other defenders remain unreactive)."
                    ),
                    "channel_denial": gap_clause,
                    "offside_trap": "Not evaluated (no validated offside/pass-release classifier in Phase 01).",
                    "pitch_control_impact": ctrl_change_text,
                },
                "coaching_directives": {
                    "player_instruction": f"Review {defending_team} #{res.causal_root_jersey} line depth relative to adjacent backline defenders at {mins:02d}:{secs:04.1f}.",
                    "unit_coordination": "Assess backline depth alignment and inter-defender spacing on film before prescribing drill adjustments.",
                    "training_drill": "Film-room review of transition spacing and depth discipline (illustrative heuristic).",
                },
                "source": "tempo-rule-engine",
                "model": "SCM Candidate Detector v1.1 (Fixed-Context Illustrative)",
            },
            "tactical_state_contract": {
                "schema_version": TACTICAL_STATE_VERSION,
                "default_feature_mode": FeatureMode.PAST_ONLY_CAUSAL.value,
                "endpoint": f"/api/tactical_state/{meta['id']}",
            },
            "prospective_domino_contract": {
                "schema_version": PROSPECTIVE_DOMINO_VERSION,
                "default_feature_mode": FeatureMode.PAST_ONLY_CAUSAL.value,
                "endpoint": f"/api/prospective_domino/{meta['id']}",
            },
        }

        cache_key = (match_id, episode_id)
        self._match_cache[cache_key] = package
        self._cache[episode_id] = package
        return package

    def get_frame_spatial_result(
        self,
        episode_id: str,
        frame_idx: int,
        counterfactual: bool = False,
        scenario_id: Optional[str] = None,
    ) -> SpatialFrameResult:
        """
        Evaluates (or fetches from bounded cache) authoritative full-precision spatial field
        for `(episode_id, frame_idx, counterfactual, scenario_id)` using exact normalized arrays.
        """
        self.get_episode_data(episode_id)
        ctx = self._spatial_contexts[episode_id]
        T = ctx["total_frames"]
        if frame_idx < 0 or frame_idx >= T:
            raise ValueError(f"Invalid frame index {frame_idx}; valid range is 0..{T - 1}.")

        engine: SpatialEngine = ctx["spatial_engine"]
        fk = FrameKey(
            match_id=ctx["match_id"],
            period=int(ctx["periods"][frame_idx]),
            source_frame_id=int(ctx["source_frame_ids"][frame_idx]),
        )

        if scenario_id is not None:
            scn = self.get_scenario(scenario_id)
            if scn.episode_id != episode_id:
                raise ValueError(f"Scenario '{scenario_id}' does not belong to episode '{episode_id}'.")
            if scn.action_type == "noop":
                f_input = SpatialFrameInput(
                    frame_key=fk,
                    feature_mode=ctx["feature_mode"],
                    scenario="observed",
                    att_xy_m=ctx["att_xy"][frame_idx],
                    att_vel_mps=ctx["att_vel"][frame_idx],
                    att_xy_valid=ctx["att_xy_valid"][frame_idx],
                    att_vel_valid=ctx["att_vel_valid"][frame_idx],
                    def_xy_m=ctx["def_xy"][frame_idx],
                    def_vel_mps=ctx["def_vel"][frame_idx],
                    def_xy_valid=ctx["def_xy_valid"][frame_idx],
                    def_vel_valid=ctx["def_vel_valid"][frame_idx],
                    ball_xy_m=ctx["ball_xy"][frame_idx],
                    ball_xy_valid=bool(ctx["ball_xy_valid"][frame_idx]),
                )
                c_key = self._frame_cache.build_key(episode_id, f_input, engine.config)
                cached = self._frame_cache.get(c_key)
                if cached is not None:
                    return cached
                computed = engine.evaluate_frame(f_input)
                self._frame_cache.put(c_key, computed)
                return computed

            bundle = self._scenario_store.get_spatial_bundle(scenario_id)
            if bundle is None:
                # Reconstruct unavailable explicitly rather than returning stale fixed-context or zero grid
                from tempo.geometry.pitch import TeamShapeMetrics
                empty_shape = TeamShapeMetrics(
                    valid_count=0,
                    width_m=None,
                    depth_m=None,
                    centroid_m=None,
                    hull_area_m2=0.0,
                    hull_perimeter_m=0.0,
                    isoperimetric_compactness=0.0,
                    bbox_compactness=None,
                    mean_nearest_neighbor_m=None,
                    min_inter_player_dist_m=None,
                )
                return SpatialFrameResult(
                    schema_version=engine.config.model_version,
                    config=engine.config,
                    frame_key=fk,
                    feature_mode=ctx["feature_mode"],
                    scenario="fixed_context_cf",
                    available=False,
                    status="unavailable_missing_scenario_kinematics",
                    ppcf=None,
                    att_min_tti_sec=None,
                    def_min_tti_sec=None,
                    att_controlled_area_m2=None,
                    def_controlled_area_m2=None,
                    dangerous_space_control_m2=None,
                    att_shape=empty_shape,
                    def_shape=empty_shape,
                    quality={"att_valid": 0, "def_valid": 0, "ball_valid": 0},
                    cell_area_m2=engine.pc_engine.cell_area,
                )

            f_input = SpatialFrameInput(
                frame_key=fk,
                feature_mode=bundle["feature_mode"],
                scenario="fixed_context_cf",
                att_xy_m=bundle["att_xy"][frame_idx],
                att_vel_mps=bundle["att_vel"][frame_idx],
                att_xy_valid=bundle["att_xy_valid"][frame_idx],
                att_vel_valid=bundle["att_vel_valid"][frame_idx],
                def_xy_m=bundle["def_xy"][frame_idx],
                def_vel_mps=bundle["def_vel"][frame_idx],
                def_xy_valid=bundle["def_xy_valid"][frame_idx],
                def_vel_valid=bundle["def_vel_valid"][frame_idx],
                ball_xy_m=bundle["ball_xy"][frame_idx],
                ball_xy_valid=bool(bundle["ball_valid"][frame_idx]),
            )
            c_key = self._frame_cache.build_key(f"{episode_id}:{scenario_id}", f_input, engine.config)
            cached = self._frame_cache.get(c_key)
            if cached is not None:
                return cached
            computed = engine.evaluate_frame(f_input)
            self._frame_cache.put(c_key, computed)
            return computed

        scenario = "fixed_context_cf" if counterfactual else "observed"
        def_xy = ctx["cf_def_xy"][frame_idx] if counterfactual else ctx["def_xy"][frame_idx]
        def_vel = ctx["cf_def_vel"][frame_idx] if counterfactual else ctx["def_vel"][frame_idx]
        def_vmask = ctx["cf_def_vel_valid"][frame_idx] if counterfactual else ctx["def_vel_valid"][frame_idx]

        f_input = SpatialFrameInput(
            frame_key=fk,
            feature_mode=ctx["feature_mode"],
            scenario=scenario,
            att_xy_m=ctx["att_xy"][frame_idx],
            att_vel_mps=ctx["att_vel"][frame_idx],
            att_xy_valid=ctx["att_xy_valid"][frame_idx],
            att_vel_valid=ctx["att_vel_valid"][frame_idx],
            def_xy_m=def_xy,
            def_vel_mps=def_vel,
            def_xy_valid=ctx["def_xy_valid"][frame_idx],
            def_vel_valid=def_vmask,
            ball_xy_m=ctx["ball_xy"][frame_idx],
            ball_xy_valid=bool(ctx["ball_xy_valid"][frame_idx]),
        )
        c_key = self._frame_cache.build_key(episode_id, f_input, engine.config)
        cached = self._frame_cache.get(c_key)
        if cached is not None:
            return cached
        computed = engine.evaluate_frame(f_input)
        self._frame_cache.put(c_key, computed)
        return computed

    def get_frame_pitch_control_payload(
        self,
        episode_id: str,
        frame_idx: int,
        counterfactual: bool = False,
        downsample_stride: int = 2,
        scenario_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Builds API JSON payload directly from authoritative full-precision SpatialFrameResult."""
        sf_res = self.get_frame_spatial_result(
            episode_id,
            frame_idx,
            counterfactual=counterfactual,
            scenario_id=scenario_id,
        )
        payload = sf_res.to_api_payload(episode_id=episode_id, frame_idx=frame_idx, downsample_stride=downsample_stride)
        if scenario_id is not None:
            scn = self.get_scenario(scenario_id)
            window_active = bool(scn.intervention_frame_idx <= frame_idx < scn.intervention_frame_idx + scn.horizon_frames)
            payload["scenario_id"] = scenario_id
            payload["scenario_action_type"] = scn.action_type
            payload["simulation_status"] = scn.simulation_status
            payload["observed_or_scenario"] = "observed" if scn.action_type == "noop" else "scenario"
            payload["scenario_window_active"] = window_active
            payload["canonical_feature_mode"] = scn.feature_mode.value
        else:
            payload["observed_or_scenario"] = "fixed_context_cf" if counterfactual else "observed"
        return payload

    def get_episode_tactical_state(
        self,
        episode_id: str,
        feature_mode: Optional[FeatureMode] = None,
    ) -> MatchTacticalStateTimeline:
        """
        Computes/retrieves typed Phase 04 tactical state timeline for an episode.
        Defaults prospective feature calculation to `FeatureMode.PAST_ONLY_CAUSAL`.
        """
        self.get_episode_data(episode_id)
        target_mode = feature_mode if feature_mode is not None else FeatureMode.PAST_ONLY_CAUSAL
        if target_mode == FeatureMode.NONE:
            raise ValueError("FeatureMode.NONE is invalid for tactical state computation.")
        cache_key = (episode_id, target_mode.value)
        if cache_key in self._tactical_cache:
            return self._tactical_cache[cache_key]

        ctx = self._spatial_contexts[episode_id]
        match_id = ctx["match_id"]
        adapter = self._adapters[match_id]
        ws_existing = ctx["world_state"]
        if ws_existing.provenance.feature_mode == target_mode:
            ws_target = ws_existing
        else:
            k_cfg = KinematicsConfig(mode=target_mode, max_speed_mps=11.5)
            h_vel, h_vm, h_acc, h_am = compute_kinematics(
                ws_existing.home_xy_m, ws_existing.home_xy_valid, ws_existing.periods, ws_existing.source_timestamps_sec, k_cfg
            )
            a_vel, a_vm, a_acc, a_am = compute_kinematics(
                ws_existing.away_xy_m, ws_existing.away_xy_valid, ws_existing.periods, ws_existing.source_timestamps_sec, k_cfg
            )
            b_vel, b_vm, _, _ = compute_kinematics(
                ws_existing.ball_xy_m, ws_existing.ball_xy_valid, ws_existing.periods, ws_existing.source_timestamps_sec, k_cfg
            )
            prov = ws_existing.provenance.model_copy(
                update={"feature_mode": target_mode, "kinematics_params": {"mode": target_mode.value, "max_speed_mps": 11.5}}
            )
            ws_target = MatchWorldState(
                metadata=ws_existing.metadata,
                provenance=prov,
                periods=ws_existing.periods,
                source_frame_ids=ws_existing.source_frame_ids,
                source_timestamps_sec=ws_existing.source_timestamps_sec,
                period_elapsed_sec=ws_existing.period_elapsed_sec,
                frame_durations_sec=ws_existing.frame_durations_sec,
                dt_valid=ws_existing.dt_valid,
                home_xy_m=ws_existing.home_xy_m,
                home_xy_valid=ws_existing.home_xy_valid,
                home_status=ws_existing.home_status,
                away_xy_m=ws_existing.away_xy_m,
                away_xy_valid=ws_existing.away_xy_valid,
                away_status=ws_existing.away_status,
                ball_xy_m=ws_existing.ball_xy_m,
                ball_xy_valid=ws_existing.ball_xy_valid,
                ball_status=ws_existing.ball_status,
                home_vel_mps=h_vel,
                home_vel_valid=h_vm,
                away_vel_mps=a_vel,
                away_vel_valid=a_vm,
                ball_vel_mps=b_vel,
                ball_vel_valid=b_vm,
                home_accel_mps2=h_acc,
                home_accel_valid=h_am,
                away_accel_mps2=a_acc,
                away_accel_valid=a_am,
            )
        events = adapter.load_events()
        engine = TacticalStateEngine(
            config=self.tactical_engine.config,
            spatial_engine=ctx["spatial_engine"],
        )
        timeline = engine.evaluate_world_state(
            ws_target,
            events=events,
            ppcf_frame_indices={int(ctx["domino_frame_idx"]), int(ctx["threat_frame_idx"])},
        )
        self._tactical_cache[cache_key] = timeline
        return timeline

    def get_episode_world_state(self, episode_id: str) -> MatchWorldState:
        """Retrieves the canonical MatchWorldState for an episode."""
        if episode_id not in self._spatial_contexts:
            self.get_episode_data(episode_id)
        return self._spatial_contexts[episode_id]["world_state"]

    def get_episode_prospective_domino(
        self,
        episode_id: str,
        *,
        onset_threshold: Optional[float] = None,
        feature_mode: Optional[FeatureMode] = None,
    ) -> Dict[str, Any]:
        """
        Runs Phase 05 causal prospective event-agnostic Domino detection cleanly separated from
        legacy shot-conditioned SCMDominoDetector baseline. Defaults to `PAST_ONLY_CAUSAL`.
        """
        ep_data = self.get_episode_data(episode_id)
        target_mode = feature_mode if feature_mode is not None else FeatureMode.PAST_ONLY_CAUSAL
        if target_mode == FeatureMode.NONE:
            raise ValueError("FeatureMode.NONE is invalid for prospective Domino detection.")

        cfg = (
            ProspectiveDominoConfig(onset_threshold=float(onset_threshold))
            if onset_threshold is not None
            else ProspectiveDominoConfig()
        )
        cache_key = (episode_id, target_mode.value, cfg.config_digest())
        if cache_key in self._prospective_cache:
            return self._prospective_cache[cache_key]

        timeline = self.get_episode_tactical_state(episode_id, feature_mode=target_mode)
        allow_non_causal = target_mode != FeatureMode.PAST_ONLY_CAUSAL
        detector = ProspectiveDominoDetector(config=cfg)
        prosp = detector.detect(timeline, allow_non_causal=allow_non_causal)

        # Threshold sensitivity curve over causal timeline
        sens_entries: List[Dict[str, Any]] = []
        for thr in (0.48, 0.56, 0.64):
            s_res = ProspectiveDominoDetector(config=cfg.model_copy(update={"onset_threshold": thr})).detect(
                timeline, allow_non_causal=allow_non_causal
            )
            sens_entries.append({
                "onset_threshold": thr,
                "candidate_count": len(s_res.candidates),
                "first_onset_source_frame_id": (
                    s_res.candidates[0].onset_source_frame_id if s_res.candidates else None
                ),
            })

        dur_sec = (
            float(timeline.frames[-1].source_timestamp_sec - timeline.frames[0].source_timestamp_sec)
            if len(timeline.frames) >= 2 else 0.0
        )
        eval_rep = evaluate_prospective_detection(
            candidates=prosp.candidates,
            target_events_period_time=[(int(ep_data["period"]), float(ep_data["threat_time_sec"]))],
            evaluated_duration_sec=dur_sec,
            has_independent_labels=False,
            is_synthetic_benchmark=False,
        )

        payload = {
            "episode_id": episode_id,
            **prosp.to_json_dict(),
            "threshold_sensitivity": sens_entries,
            "evaluation_report": eval_rep.model_dump(mode="json"),
            "legacy_retrospective_baseline": {
                "detection_mode": ep_data["detection_mode"],
                "domino_frame_idx": ep_data["domino_frame_idx"],
                "domino_source_frame_id": ep_data["domino_source_frame_id"],
                "causal_defender_jersey": ep_data["causal_defender_jersey"],
                "causal_defender_player_id": ep_data["causal_defender_player_id"],
                "catalog_feature_mode": ep_data["feature_mode"],
            },
        }
        self._prospective_cache[cache_key] = payload
        return payload

    def evaluate_scenario(self, req: ScenarioRequest) -> ScenarioResult:
        """Evaluates and caches a validated ScenarioRequest without mutating factual tracking."""
        ep_data = self.get_episode_data(req.episode_id)
        ctx = self._spatial_contexts[req.episode_id]
        return ScenarioEvaluator.evaluate(
            req=req,
            ep_data=ep_data,
            ctx=ctx,
            store=self._scenario_store,
        )

    def get_scenario(self, scenario_id: str) -> ScenarioResult:
        res = self._scenario_store.get(scenario_id)
        if res is None:
            raise KeyError(f"Scenario '{scenario_id}' not found or evicted.")
        return res

    def clear_caches(self) -> None:
        self._cache.clear()
        self._match_cache.clear()
        self._spatial_contexts.clear()
        self._frame_cache.clear()
        self._tactical_cache.clear()
        self._prospective_cache.clear()
        self._scenario_store.clear()
        self._manifest = None
