"""
Unified Scenario & Intervention API Service (Phase 06).

Defines typed versioned contracts (`SCENARIO_SCHEMA_VERSION = "6.0.0"`), canonical
SHA-256 `scenario_id` hashing, bounded match-isolated LRU caching, strict input
validation, immutable factual preservation, and honest illustrative evaluation labels.

Physical feasibility bounds and multi-agent dynamics are deferred to Phases 07-08;
Phase 06 supports `noop` and `fixed_context_*` positional sensitivity cleanly
without claiming physical feasibility.
"""

from __future__ import annotations

from collections import OrderedDict
import hashlib
import json
from typing import Any, Dict, List, Literal, Optional, Tuple
import numpy as np
from pydantic import BaseModel, ConfigDict, Field, model_validator

from tempo.analytics.pitch_control import SPATIAL_ENGINE_VERSION
from tempo.analytics.spatial_service import SpatialEngine, SpatialFrameInput
from tempo.causal.scm_domino import MIN_CONTROL_DENOMINATOR, compute_backline_gap_m
from tempo.data.world_state import (
    DirectionTransform,
    FeatureMode,
    FrameKey,
    MatchWorldState,
    TeamSide,
)
from tempo.sim.physics_sim import (
    PhysicsSimConfig,
    SIMULATION_V1_VERSION,
    integrate_single_agent_pursuit,
    run_seeded_parameter_sensitivity,
)
from tempo.sim.multi_agent_sim import (
    MULTI_AGENT_SIM_VERSION,
    MultiAgentSimConfig,
    ReactivePolicyName,
    simulate_reactive_multi_agent,
)


SCENARIO_SCHEMA_VERSION = "6.0.0"

ScenarioActionType = Literal[
    "noop",
    "fixed_context_anchor_hold",
    "fixed_context_target_position",
    "physics_anchor_hold",
    "physics_target_position",
    "reactive_anchor_hold",
    "reactive_target_position",
]
SimulationRealismLabel = Literal[
    "observed",
    "fixed_context_illustrative",
    "physics_constrained_v1",
    "reactive_multi_agent_v1",
]


class ScenarioValidationError(ValueError):
    """Raised when a scenario request violates match/frame/player/coordinate constraints."""


class ScenarioIntervention(BaseModel):
    """Typed single-player intervention specification."""
    model_config = ConfigDict(frozen=True)

    player_id: str = Field(..., min_length=1)
    action_type: ScenarioActionType
    target_xy_m: Optional[Tuple[float, float]] = None
    coordinate_frame: Literal["normalized_attack_ltr", "canonical_match_fixed"] = "normalized_attack_ltr"

    @model_validator(mode="after")
    def _validate_target(self) -> "ScenarioIntervention":
        if self.target_xy_m is not None:
            x, y = float(self.target_xy_m[0]), float(self.target_xy_m[1])
            if not (np.isfinite(x) and np.isfinite(y)):
                raise ValueError("target_xy_m must contain finite coordinates.")
        if (
            self.action_type
            in (
                "fixed_context_target_position",
                "physics_target_position",
                "reactive_target_position",
            )
            and self.target_xy_m is None
        ):
            raise ValueError(f"target_xy_m is required for action_type='{self.action_type}'.")
        return self


class ScenarioRequest(BaseModel):
    """Canonical request evaluated cleanly by the backend scenario authority."""
    model_config = ConfigDict(frozen=True)

    schema_version: str = SCENARIO_SCHEMA_VERSION
    episode_id: str = Field(..., min_length=1)
    match_id: Optional[str] = None
    period: Optional[int] = Field(default=None, ge=1)
    intervention_source_frame_id: Optional[int] = Field(default=None, ge=0)
    intervention_frame_idx: Optional[int] = Field(default=None, ge=0)
    horizon_frames: Optional[int] = Field(default=None, ge=1, le=600)
    feature_mode: FeatureMode = FeatureMode.RETROSPECTIVE_CENTERED
    seed: int = 0
    intervention: ScenarioIntervention
    physics_config: PhysicsSimConfig = Field(default_factory=PhysicsSimConfig)
    reactive_policy: ReactivePolicyName = "reactive_balanced_cover"
    sensitivity_samples: int = Field(default=0, ge=0, le=32)
    spatial_model_version: str = SPATIAL_ENGINE_VERSION
    simulation_model_version: str = "6.0.0-illustrative"


class ScenarioResult(BaseModel):
    """Deterministic, immutable-factual scenario response shared across UI & exports."""
    model_config = ConfigDict(frozen=True)

    schema_version: str = SCENARIO_SCHEMA_VERSION
    scenario_id: str
    match_id: str
    episode_id: str
    period: int
    intervention_frame_idx: int
    intervention_source_frame_id: int
    evaluation_frame_idx: int
    evaluation_source_frame_id: int
    horizon_frames: int
    player_id: str
    player_roster_idx: int
    player_jersey: str
    defending_team: str
    attacking_team: str
    coordinate_frame: str
    feature_mode: FeatureMode
    action_type: ScenarioActionType
    realism_label: SimulationRealismLabel
    physically_feasible: bool = False
    target_reachable: Optional[bool] = None
    simulation_status: Literal[
        "observed_noop_replay",
        "fixed_context_illustrative_not_physically_simulated",
        "physics_constrained_v1_unreactive_others",
        "reactive_multi_agent_simulated",
    ]
    feasibility_note: str
    physics_summary: Optional[Dict[str, Any]] = None
    sensitivity_summary: Optional[Dict[str, Any]] = None
    policy_comparison: Optional[Dict[str, Any]] = None
    modified_att_coords: Optional[List[List[Optional[List[float]]]]] = None
    factual_immutable: bool = True
    seed: int
    observed_xy_normalized_m: Tuple[float, float]
    target_xy_normalized_m: Tuple[float, float]
    target_xy_canonical_m: Tuple[float, float]
    # Signed metrics comparing scenario vs immutable factual baseline
    gap_observed_m: Optional[float]
    gap_scenario_m: Optional[float]
    gap_delta_m: Optional[float]
    shot_zone_ppcf_observed: Optional[float]
    shot_zone_ppcf_scenario: Optional[float]
    shot_zone_delta_ppcf: Optional[float]
    relative_change_pct: Optional[float]
    relative_change_available: bool
    danger_space_observed_m2: Optional[float]
    danger_space_scenario_m2: Optional[float]
    danger_space_delta_m2: Optional[float]
    modified_def_coords: List[List[Optional[List[float]]]]
    replay_hint: Dict[str, Any]
    provenance: Dict[str, Any]

    def to_json_dict(self) -> Dict[str, Any]:
        return self.model_dump(mode="json")

    def to_json_string(self) -> str:
        return json.dumps(self.to_json_dict(), allow_nan=False)


class ScenarioStore:
    """Bounded LRU store keyed by canonical deterministic `scenario_id`."""

    def __init__(self, maxsize: int = 128):
        self.maxsize = max(1, int(maxsize))
        self._store: OrderedDict[str, ScenarioResult] = OrderedDict()
        self._spatial_bundles: OrderedDict[str, Dict[str, Any]] = OrderedDict()

    def get(self, scenario_id: str) -> Optional[ScenarioResult]:
        if scenario_id not in self._store:
            return None
        self._store.move_to_end(scenario_id)
        if scenario_id in self._spatial_bundles:
            self._spatial_bundles.move_to_end(scenario_id)
        return self._store[scenario_id]

    def get_spatial_bundle(self, scenario_id: str) -> Optional[Dict[str, Any]]:
        if scenario_id not in self._spatial_bundles:
            return None
        self._spatial_bundles.move_to_end(scenario_id)
        return self._spatial_bundles[scenario_id]

    def put(
        self,
        result: ScenarioResult,
        spatial_bundle: Optional[Dict[str, Any]] = None,
    ) -> None:
        sid = result.scenario_id
        if sid in self._store:
            self._store.move_to_end(sid)
        self._store[sid] = result
        if spatial_bundle is not None:
            if sid in self._spatial_bundles:
                self._spatial_bundles.move_to_end(sid)
            self._spatial_bundles[sid] = spatial_bundle
        while len(self._store) > self.maxsize:
            evicted_sid, _ = self._store.popitem(last=False)
            self._spatial_bundles.pop(evicted_sid, None)

    def clear(self) -> None:
        self._store.clear()
        self._spatial_bundles.clear()

    def __len__(self) -> int:
        return len(self._store)


def compute_shot_zone_ppcf_mean(
    ppcf_grid: np.ndarray,
    grid_X: np.ndarray,
    grid_Y: np.ndarray,
    ball_xy: np.ndarray,
    pitch_len: float,
    pitch_wid: float,
) -> float:
    """Authoritative +/-8m zone PPCF mean matching SCMDominoDetector."""
    shot_x = float(np.clip(ball_xy[0], 0.0, pitch_len)) if np.isfinite(ball_xy[0]) else pitch_len * 0.9
    shot_y = float(np.clip(ball_xy[1], 0.0, pitch_wid)) if np.isfinite(ball_xy[1]) else pitch_wid * 0.5
    zone_mask = (
        (grid_X >= shot_x - 8.0) & (grid_X <= shot_x + 8.0)
        & (grid_Y >= shot_y - 8.0) & (grid_Y <= shot_y + 8.0)
    )
    if not np.any(zone_mask):
        nearest_idx = int(np.argmin((grid_X - shot_x) ** 2 + (grid_Y - shot_y) ** 2))
        return float(ppcf_grid.flat[nearest_idx])
    return float(np.mean(ppcf_grid[zone_mask]))


def canonical_scenario_id(
    *,
    match_id: str,
    episode_id: str,
    period: int,
    intervention_source_frame_id: int,
    horizon_frames: int,
    feature_mode: FeatureMode,
    player_id: str,
    action_type: ScenarioActionType,
    target_xy_norm_m: Tuple[float, float],
    seed: int,
    spatial_config_digest: str,
    spatial_model_version: str,
    simulation_model_version: str,
    physics_config_digest: str = "",
    sensitivity_samples: int = 0,
) -> str:
    payload = json.dumps(
        {
            "schema_version": SCENARIO_SCHEMA_VERSION,
            "match_id": match_id,
            "episode_id": episode_id,
            "period": int(period),
            "intervention_source_frame_id": int(intervention_source_frame_id),
            "horizon_frames": int(horizon_frames),
            "feature_mode": feature_mode.value,
            "player_id": player_id,
            "action_type": action_type,
            "target_xy_norm_m": [round(float(target_xy_norm_m[0]), 4), round(float(target_xy_norm_m[1]), 4)],
            "seed": int(seed),
            "spatial_config_digest": spatial_config_digest,
            "spatial_model_version": spatial_model_version,
            "simulation_model_version": simulation_model_version,
            "physics_config_digest": physics_config_digest,
            "sensitivity_samples": int(sensitivity_samples),
        },
        sort_keys=True,
    )
    return "scn_" + hashlib.sha256(payload.encode("utf-8")).hexdigest()[:24]


class ScenarioEvaluator:
    """Validates and deterministically evaluates Phase 06 fixed-context & noop scenarios."""

    @staticmethod
    def evaluate(
        *,
        req: ScenarioRequest,
        ep_data: Dict[str, Any],
        ctx: Dict[str, Any],
        store: ScenarioStore,
    ) -> ScenarioResult:
        match_id = str(ctx["match_id"])
        if req.match_id is not None and req.match_id != match_id:
            raise ScenarioValidationError(
                f"match_id mismatch: request gave '{req.match_id}', episode belongs to '{match_id}'."
            )

        ws: MatchWorldState = ctx["world_state"]
        T = int(ctx["total_frames"])
        pitch_len = float(ws.metadata.pitch_length_m)
        pitch_wid = float(ws.metadata.pitch_width_m)

        # Resolve intervention frame & period consistently
        f_idx = req.intervention_frame_idx
        s_fid = req.intervention_source_frame_id
        if f_idx is None and s_fid is None:
            f_idx = int(ctx["domino_frame_idx"])
        elif f_idx is None and s_fid is not None:
            matches = np.where(ctx["source_frame_ids"] == int(s_fid))[0]
            if len(matches) == 0:
                raise ScenarioValidationError(
                    f"source_frame_id={s_fid} not found in episode '{req.episode_id}'."
                )
            f_idx = int(matches[0])
        assert f_idx is not None
        if f_idx < 0 or f_idx >= T:
            raise ScenarioValidationError(f"intervention_frame_idx={f_idx} outside [0, {T - 1}].")

        actual_period = int(ctx["periods"][f_idx])
        actual_fid = int(ctx["source_frame_ids"][f_idx])
        if req.period is not None and int(req.period) != actual_period:
            raise ScenarioValidationError(
                f"period mismatch: request period={req.period}, frame {f_idx} has period={actual_period}."
            )
        if s_fid is not None and int(s_fid) != actual_fid:
            raise ScenarioValidationError(
                f"source_frame_id mismatch: request gave {s_fid}, frame {f_idx} maps to {actual_fid}."
            )

        # Validate horizon cleanly within available episode frames
        max_h = T - f_idx
        horizon = int(req.horizon_frames) if req.horizon_frames is not None else max_h
        if horizon < 1 or horizon > max_h:
            raise ScenarioValidationError(
                f"horizon_frames={horizon} invalid for frame {f_idx}; valid range is [1, {max_h}]."
            )
        end_idx = f_idx + horizon  # exclusive
        eval_idx = min(int(ep_data["threat_frame_idx"]), end_idx - 1)

        # Resolve defending team & validate scoped player_id strictly
        att_team = TeamSide.HOME if ep_data["attacking_team"].lower() == "home" else TeamSide.AWAY
        def_team = TeamSide.AWAY if att_team == TeamSide.HOME else TeamSide.HOME
        def_roster = ws.metadata.away_roster if def_team == TeamSide.AWAY else ws.metadata.home_roster
        pid = req.intervention.player_id
        roster_match = next((p for p in def_roster if p.player_id == pid), None)
        if roster_match is None:
            raise ScenarioValidationError(
                f"Player '{pid}' not found on defending roster ({def_team.value}) for episode '{req.episode_id}'."
            )
        p_idx = int(roster_match.roster_index)

        # Confirm observed player coordinates are valid at intervention frame
        def_xy: np.ndarray = ctx["def_xy"]
        def_vel: np.ndarray = ctx["def_vel"]
        def_xmask: np.ndarray = ctx["def_xy_valid"]
        def_vmask: np.ndarray = ctx["def_vel_valid"]
        if not bool(def_xmask[f_idx, p_idx]) or not (
            np.isfinite(def_xy[f_idx, p_idx, 0]) and np.isfinite(def_xy[f_idx, p_idx, 1])
        ):
            raise ScenarioValidationError(
                f"Player '{pid}' lacks valid tracking observation at frame {f_idx} (source_frame_id={actual_fid})."
            )

        obs_norm_xy = (float(def_xy[f_idx, p_idx, 0]), float(def_xy[f_idx, p_idx, 1]))
        norm_view = ws.normalize_attack_direction(att_team, period=actual_period)
        transform: DirectionTransform = norm_view.transform

        backline_indices: List[int] = list(ep_data.get("backline_indices", []))
        action = req.intervention.action_type

        if action == "noop":
            target_norm = obs_norm_xy
        elif action in ("fixed_context_anchor_hold", "physics_anchor_hold", "reactive_anchor_hold"):
            other = [
                i for i in backline_indices
                if i != p_idx and bool(def_xmask[f_idx, i]) and np.isfinite(def_xy[f_idx, i, 0])
            ]
            anchor_x = float(np.median(def_xy[f_idx, other, 0])) if other else obs_norm_xy[0]
            target_norm = (float(np.clip(anchor_x, 0.0, pitch_len)), obs_norm_xy[1])
        else:
            raw_tgt = req.intervention.target_xy_m
            assert raw_tgt is not None
            tx, ty = float(raw_tgt[0]), float(raw_tgt[1])
            if not (0.0 <= tx <= pitch_len and 0.0 <= ty <= pitch_wid):
                raise ScenarioValidationError(
                    f"target_xy_m=({tx}, {ty}) out of pitch bounds [0, {pitch_len}] x [0, {pitch_wid}]."
                )
            if req.intervention.coordinate_frame == "canonical_match_fixed":
                t_arr = transform.transform_xy(np.array([tx, ty], dtype=float))
                target_norm = (float(t_arr[0]), float(t_arr[1]))
            else:
                target_norm = (tx, ty)

        # Canonical match-fixed counterpart for completeness
        tgt_can_arr = transform.inverse_transform_xy(np.array(target_norm, dtype=float))
        target_canon = (float(tgt_can_arr[0]), float(tgt_can_arr[1]))

        is_physics = action in ("physics_anchor_hold", "physics_target_position")
        is_reactive = action in ("reactive_anchor_hold", "reactive_target_position")
        phys_digest = req.physics_config.config_digest() if (is_physics or is_reactive) else ""
        sim_ver = (
            MULTI_AGENT_SIM_VERSION if is_reactive else (SIMULATION_V1_VERSION if is_physics else req.simulation_model_version)
        )
        policy_key = f"{phys_digest}:{req.reactive_policy}" if is_reactive else phys_digest

        engine: SpatialEngine = ctx["spatial_engine"]
        scn_id = canonical_scenario_id(
            match_id=match_id,
            episode_id=req.episode_id,
            period=actual_period,
            intervention_source_frame_id=actual_fid,
            horizon_frames=horizon,
            feature_mode=req.feature_mode,
            player_id=pid,
            action_type=action,
            target_xy_norm_m=target_norm,
            seed=req.seed,
            spatial_config_digest=engine.config.config_digest(),
            spatial_model_version=req.spatial_model_version,
            simulation_model_version=sim_ver,
            physics_config_digest=policy_key,
            sensitivity_samples=req.sensitivity_samples,
        )
        cached = store.get(scn_id)
        if cached is not None:
            return cached

        # Construct immutable modified defender array (NEVER mutates ctx['def_xy'])
        mod_def_xy = np.array(def_xy, dtype=float, copy=True)
        mod_def_vel = np.array(def_vel, dtype=float, copy=True)
        mod_def_vmask = np.array(def_vmask, dtype=bool, copy=True)
        mod_att_xy = np.array(ctx["att_xy"], dtype=float, copy=True)
        mod_att_vel = np.array(ctx["att_vel"], dtype=float, copy=True)
        mod_att_vmask = np.array(ctx["att_vel_valid"], dtype=bool, copy=True)
        mod_ball_xy = np.array(ctx["ball_xy"], dtype=float, copy=True)
        mod_ball_valid = np.array(ctx["ball_xy_valid"], dtype=bool, copy=True)
        phys_traj = None
        reactive_res = None
        policy_cmp_dict: Optional[Dict[str, Any]] = None

        if action == "fixed_context_anchor_hold":
            for t in range(f_idx, end_idx):
                if not bool(def_xmask[t, p_idx]):
                    continue
                other_t = [i for i in backline_indices if i != p_idx and bool(def_xmask[t, i])]
                ax_t = float(np.median(mod_def_xy[t, other_t, 0])) if other_t else target_norm[0]
                mod_def_xy[t, p_idx] = [ax_t, obs_norm_xy[1]]
                mod_def_vel[t, p_idx] = [0.0, 0.0]
                mod_def_vmask[t, p_idx] = True
        elif action == "fixed_context_target_position":
            for t in range(f_idx, end_idx):
                if not bool(def_xmask[t, p_idx]):
                    continue
                mod_def_xy[t, p_idx] = [target_norm[0], target_norm[1]]
                mod_def_vel[t, p_idx] = [0.0, 0.0]
                mod_def_vmask[t, p_idx] = True
        elif is_physics:
            times_slice = ws.source_timestamps_sec[f_idx:end_idx]
            try:
                phys_traj = integrate_single_agent_pursuit(
                    p0_xy_m=def_xy[f_idx, p_idx],
                    v0_mps=def_vel[f_idx, p_idx],
                    v0_valid=bool(def_vmask[f_idx, p_idx]),
                    target_xy_m=np.array(target_norm, dtype=float),
                    times_sec=times_slice,
                    pitch_length_m=pitch_len,
                    pitch_width_m=pitch_wid,
                    config=req.physics_config,
                )
            except ValueError as exc:
                raise ScenarioValidationError(str(exc)) from exc
            if not phys_traj.physically_feasible:
                raise ScenarioValidationError(
                    f"Physics trajectory rejected ({phys_traj.feasibility_reason})."
                )
            for offset in range(len(phys_traj.positions_m)):
                t_step = f_idx + offset
                if bool(def_xmask[t_step, p_idx]):
                    mod_def_xy[t_step, p_idx] = phys_traj.positions_m[offset]
                    mod_def_vel[t_step, p_idx] = phys_traj.velocities_mps[offset]
                    mod_def_vmask[t_step, p_idx] = True
        elif is_reactive:
            times_slice = ws.source_timestamps_sec[f_idx:end_idx]
            att_xy_0 = ctx["att_xy"][f_idx]
            att_vel_0 = ctx["att_vel"][f_idx]
            att_xm_0 = ctx["att_xy_valid"][f_idx]
            att_vm_0 = ctx["att_vel_valid"][f_idx]
            def_xy_0 = def_xy[f_idx]
            def_vel_0 = def_vel[f_idx]
            def_xm_0 = def_xmask[f_idx]
            def_vm_0 = def_vmask[f_idx]
            ball_0 = ctx["ball_xy"][f_idx]
            b_ok_0 = bool(ctx["ball_xy_valid"][f_idx])

            m_cfg = MultiAgentSimConfig(policy_name=req.reactive_policy, physics=req.physics_config)
            try:
                reactive_res = simulate_reactive_multi_agent(
                    att_p0_m=att_xy_0, att_v0_mps=att_vel_0, att_xy_valid=att_xm_0, att_vel_valid=att_vm_0,
                    def_p0_m=def_xy_0, def_v0_mps=def_vel_0, def_xy_valid=def_xm_0, def_vel_valid=def_vm_0,
                    ball_p0_m=ball_0, ball_v0_mps=None, ball_xy_valid0=b_ok_0, ball_vel_valid0=False,
                    times_sec=times_slice, pitch_length_m=pitch_len, pitch_width_m=pitch_wid,
                    intervened_def_idx=p_idx, intervened_target_xy_m=np.array(target_norm, dtype=float),
                    seed=req.seed, config=m_cfg,
                )
            except ValueError as exc:
                raise ScenarioValidationError(str(exc)) from exc

            for offset in range(len(times_slice)):
                t_step = f_idx + offset
                mod_att_xy[t_step, att_xm_0] = reactive_res.att_positions_m[offset, att_xm_0]
                mod_att_vel[t_step, att_xm_0] = reactive_res.att_velocities_mps[offset, att_xm_0]
                mod_att_vmask[t_step, att_xm_0] = True
                mod_def_xy[t_step, def_xm_0] = reactive_res.def_positions_m[offset, def_xm_0]
                mod_def_vel[t_step, def_xm_0] = reactive_res.def_velocities_mps[offset, def_xm_0]
                mod_def_vmask[t_step, def_xm_0] = True
                if reactive_res.ball_available:
                    mod_ball_xy[t_step] = reactive_res.ball_positions_m[offset]
                    mod_ball_valid[t_step] = True

            # Within-model baseline comparison (same policy without intervention vs alternative policy)
            alt_policy: ReactivePolicyName = (
                "reactive_aggressive_press"
                if req.reactive_policy == "reactive_balanced_cover"
                else "reactive_balanced_cover"
            )
            noop_roll = simulate_reactive_multi_agent(
                att_p0_m=att_xy_0, att_v0_mps=att_vel_0, att_xy_valid=att_xm_0, att_vel_valid=att_vm_0,
                def_p0_m=def_xy_0, def_v0_mps=def_vel_0, def_xy_valid=def_xm_0, def_vel_valid=def_vm_0,
                ball_p0_m=ball_0, ball_v0_mps=None, ball_xy_valid0=b_ok_0, ball_vel_valid0=False,
                times_sec=times_slice, pitch_length_m=pitch_len, pitch_width_m=pitch_wid,
                intervened_def_idx=None, intervened_target_xy_m=None,
                seed=req.seed, config=m_cfg,
            )
            alt_roll = simulate_reactive_multi_agent(
                att_p0_m=att_xy_0, att_v0_mps=att_vel_0, att_xy_valid=att_xm_0, att_vel_valid=att_vm_0,
                def_p0_m=def_xy_0, def_v0_mps=def_vel_0, def_xy_valid=def_xm_0, def_vel_valid=def_vm_0,
                ball_p0_m=ball_0, ball_v0_mps=None, ball_xy_valid0=b_ok_0, ball_vel_valid0=False,
                times_sec=times_slice, pitch_length_m=pitch_len, pitch_width_m=pitch_wid,
                intervened_def_idx=p_idx, intervened_target_xy_m=np.array(target_norm, dtype=float),
                seed=req.seed, config=m_cfg.model_copy(update={"policy_name": alt_policy}),
            )

            ev_off = min(eval_idx - f_idx, len(times_slice) - 1)
            fk_cmp = FrameKey(
                match_id=match_id,
                period=int(ctx["periods"][eval_idx]),
                source_frame_id=int(ctx["source_frame_ids"][eval_idx]),
            )

            def _roll_zone_ppcf(rr) -> Optional[float]:
                sp_r = engine.evaluate_frame(
                    SpatialFrameInput(
                        frame_key=fk_cmp, feature_mode=ctx["feature_mode"], scenario="fixed_context_cf",
                        att_xy_m=rr.att_positions_m[ev_off], att_vel_mps=rr.att_velocities_mps[ev_off],
                        att_xy_valid=att_xm_0, att_vel_valid=att_xm_0,
                        def_xy_m=rr.def_positions_m[ev_off], def_vel_mps=rr.def_velocities_mps[ev_off],
                        def_xy_valid=def_xm_0, def_vel_valid=def_xm_0,
                        ball_xy_m=rr.ball_positions_m[ev_off] if rr.ball_available else ctx["ball_xy"][eval_idx],
                        ball_xy_valid=bool(rr.ball_available or ctx["ball_xy_valid"][eval_idx]),
                    )
                )
                if not sp_r.available or sp_r.ppcf is None:
                    return None
                b_ref = rr.ball_positions_m[ev_off] if rr.ball_available else ctx["ball_xy"][eval_idx]
                return compute_shot_zone_ppcf_mean(
                    sp_r.ppcf, engine.pc_engine.grid_X, engine.pc_engine.grid_Y, b_ref, pitch_len, pitch_wid
                )

            ppcf_noop_model = _roll_zone_ppcf(noop_roll)
            ppcf_sel_model = _roll_zone_ppcf(reactive_res)
            ppcf_alt_model = _roll_zone_ppcf(alt_roll)
            policy_cmp_dict = {
                "selected_policy": req.reactive_policy,
                "alternative_policy": alt_policy,
                "reactive_noop_shot_zone_ppcf": round(ppcf_noop_model, 4) if ppcf_noop_model is not None else None,
                "selected_policy_shot_zone_ppcf": round(ppcf_sel_model, 4) if ppcf_sel_model is not None else None,
                "alternative_policy_shot_zone_ppcf": round(ppcf_alt_model, 4) if ppcf_alt_model is not None else None,
                "within_policy_intervention_delta_ppcf": (
                    round(float(ppcf_noop_model - ppcf_sel_model), 4)
                    if (ppcf_noop_model is not None and ppcf_sel_model is not None) else None
                ),
                "policy_disagreement_ppcf": (
                    round(float(ppcf_sel_model - ppcf_alt_model), 4)
                    if (ppcf_sel_model is not None and ppcf_alt_model is not None) else None
                ),
            }

        # Evaluate factual vs scenario at intervention & evaluation frames strictly via SpatialEngine
        obs_gap = compute_backline_gap_m(def_xy[f_idx], backline_indices, valid_mask=def_xmask[f_idx])
        scn_gap = compute_backline_gap_m(mod_def_xy[f_idx], backline_indices, valid_mask=def_xmask[f_idx])
        gap_delta = (
            round(float(obs_gap - scn_gap), 3)
            if (obs_gap is not None and scn_gap is not None)
            else None
        )

        fk_eval = FrameKey(
            match_id=match_id,
            period=int(ctx["periods"][eval_idx]),
            source_frame_id=int(ctx["source_frame_ids"][eval_idx]),
        )
        sp_obs = engine.evaluate_frame(
            SpatialFrameInput(
                frame_key=fk_eval,
                feature_mode=ctx["feature_mode"],
                scenario="observed",
                att_xy_m=ctx["att_xy"][eval_idx],
                att_vel_mps=ctx["att_vel"][eval_idx],
                att_xy_valid=ctx["att_xy_valid"][eval_idx],
                att_vel_valid=ctx["att_vel_valid"][eval_idx],
                def_xy_m=def_xy[eval_idx],
                def_vel_mps=def_vel[eval_idx],
                def_xy_valid=def_xmask[eval_idx],
                def_vel_valid=def_vmask[eval_idx],
                ball_xy_m=ctx["ball_xy"][eval_idx],
                ball_xy_valid=bool(ctx["ball_xy_valid"][eval_idx]),
            )
        )
        if action == "noop":
            sp_scn = sp_obs
        else:
            sp_scn = engine.evaluate_frame(
                SpatialFrameInput(
                    frame_key=fk_eval,
                    feature_mode=ctx["feature_mode"],
                    scenario="fixed_context_cf",
                    att_xy_m=mod_att_xy[eval_idx],
                    att_vel_mps=mod_att_vel[eval_idx],
                    att_xy_valid=ctx["att_xy_valid"][eval_idx],
                    att_vel_valid=mod_att_vmask[eval_idx],
                    def_xy_m=mod_def_xy[eval_idx],
                    def_vel_mps=mod_def_vel[eval_idx],
                    def_xy_valid=def_xmask[eval_idx],
                    def_vel_valid=mod_def_vmask[eval_idx],
                    ball_xy_m=mod_ball_xy[eval_idx],
                    ball_xy_valid=bool(mod_ball_valid[eval_idx]),
                )
            )

        if sp_obs.available and sp_scn.available and sp_obs.ppcf is not None and sp_scn.ppcf is not None:
            ball_ev = ctx["ball_xy"][eval_idx]
            zone_obs = compute_shot_zone_ppcf_mean(
                sp_obs.ppcf, engine.pc_engine.grid_X, engine.pc_engine.grid_Y, ball_ev, pitch_len, pitch_wid
            )
            zone_scn = compute_shot_zone_ppcf_mean(
                sp_scn.ppcf, engine.pc_engine.grid_X, engine.pc_engine.grid_Y, ball_ev, pitch_len, pitch_wid
            )
            zone_delta = 0.0 if action == "noop" else float(zone_obs - zone_scn)
            if zone_obs >= MIN_CONTROL_DENOMINATOR:
                rel_avail = True
                rel_pct = round(float(zone_delta / zone_obs * 100.0), 2)
            else:
                rel_avail = False
                rel_pct = None
            danger_obs = float(sp_obs.dangerous_space_control_m2 or 0.0)
            danger_scn = float(sp_scn.dangerous_space_control_m2 or 0.0)
            danger_delta = 0.0 if action == "noop" else float(danger_obs - danger_scn)
        else:
            zone_obs = zone_scn = zone_delta = None
            rel_avail = False
            rel_pct = None
            danger_obs = danger_scn = danger_delta = None

        if is_physics and phys_traj is not None:
            realism: SimulationRealismLabel = "physics_constrained_v1"
            sim_status: Literal[
                "observed_noop_replay",
                "fixed_context_illustrative_not_physically_simulated",
                "physics_constrained_v1_unreactive_others",
            ] = "physics_constrained_v1_unreactive_others"
            feas_note = (
                f"{phys_traj.feasibility_reason} (bounded speed={req.physics_config.max_speed_mps}m/s, "
                f"accel={req.physics_config.max_accel_mps2}m/s2; other players observed/unreactive until Phase 08)."
            )
            phys_feasible_flag = phys_traj.physically_feasible
            target_reach_flag: Optional[bool] = phys_traj.target_reachable_within_horizon
            phys_summary: Optional[Dict[str, Any]] = {
                "model_version": req.physics_config.model_version,
                "config_digest": req.physics_config.config_digest(),
                "reached_target": phys_traj.reached_target,
                "target_reachable_within_horizon": phys_traj.target_reachable_within_horizon,
                "time_to_reach_sec": phys_traj.time_to_reach_sec,
                "final_distance_to_target_m": phys_traj.final_distance_to_target_m,
                "min_required_speed_mps": phys_traj.min_required_speed_mps,
                "max_realized_speed_mps": phys_traj.max_realized_speed_mps,
                "max_realized_accel_mps2": phys_traj.max_realized_accel_mps2,
                "clamped_steps": phys_traj.clamped_steps,
                "initial_velocity_assumed_zero": phys_traj.initial_velocity_assumed_zero,
            }
        elif is_reactive and reactive_res is not None:
            realism = "reactive_multi_agent_v1"
            sim_status = "reactive_multi_agent_simulated"
            feas_note = (
                f"Simultaneous reactive simulation ({reactive_res.policy_name}, seed={req.seed}, "
                f"no future observed frames used; uncalibrated rule policy)."
            )
            phys_feasible_flag = reactive_res.physically_feasible
            target_reach_flag = None
            phys_summary = {
                "model_version": MULTI_AGENT_SIM_VERSION,
                "policy_name": reactive_res.policy_name,
                "max_realized_speed_mps": reactive_res.max_realized_speed_mps,
                "max_realized_accel_mps2": reactive_res.max_realized_accel_mps2,
                "min_inter_agent_dist_m": reactive_res.min_inter_agent_dist_m,
                "ball_available": reactive_res.ball_available,
                "ball_fallback_reason": reactive_res.ball_fallback_reason,
            }
        else:
            realism = "observed" if action == "noop" else "fixed_context_illustrative"
            sim_status = (
                "observed_noop_replay"
                if action == "noop"
                else "fixed_context_illustrative_not_physically_simulated"
            )
            feas_note = (
                "Exact observed replay (no position perturbation applied)."
                if action == "noop"
                else "Fixed-context illustrative positional hold; physical kinematic feasibility and reactive opponents arrive in Phases 07-08."
            )
            phys_feasible_flag = False
            target_reach_flag = None
            phys_summary = None

        sens_dict: Optional[Dict[str, Any]] = None
        if is_physics and req.sensitivity_samples > 0 and sp_obs.available and sp_obs.ppcf is not None:
            times_slice = ws.source_timestamps_sec[f_idx:end_idx]
            ball_ev = ctx["ball_xy"][eval_idx]

            def _eval_sample(cfg_i: PhysicsSimConfig) -> Tuple[Optional[float], Optional[float]]:
                tr_i = integrate_single_agent_pursuit(
                    p0_xy_m=def_xy[f_idx, p_idx],
                    v0_mps=def_vel[f_idx, p_idx],
                    v0_valid=bool(def_vmask[f_idx, p_idx]),
                    target_xy_m=np.array(target_norm, dtype=float),
                    times_sec=times_slice,
                    pitch_length_m=pitch_len,
                    pitch_width_m=pitch_wid,
                    config=cfg_i,
                )
                if not tr_i.physically_feasible:
                    return None, None
                step_ev = min(eval_idx - f_idx, len(tr_i.positions_m) - 1)
                d_xy_ev = np.array(def_xy[eval_idx], dtype=float, copy=True)
                d_vel_ev = np.array(def_vel[eval_idx], dtype=float, copy=True)
                d_vm_ev = np.array(def_vmask[eval_idx], dtype=bool, copy=True)
                d_xy_ev[p_idx] = tr_i.positions_m[step_ev]
                d_vel_ev[p_idx] = tr_i.velocities_mps[step_ev]
                d_vm_ev[p_idx] = True
                sp_i = engine.evaluate_frame(
                    SpatialFrameInput(
                        frame_key=fk_eval,
                        feature_mode=ctx["feature_mode"],
                        scenario="fixed_context_cf",
                        att_xy_m=ctx["att_xy"][eval_idx],
                        att_vel_mps=ctx["att_vel"][eval_idx],
                        att_xy_valid=ctx["att_xy_valid"][eval_idx],
                        att_vel_valid=ctx["att_vel_valid"][eval_idx],
                        def_xy_m=d_xy_ev,
                        def_vel_mps=d_vel_ev,
                        def_xy_valid=def_xmask[eval_idx],
                        def_vel_valid=d_vm_ev,
                        ball_xy_m=ball_ev,
                        ball_xy_valid=bool(ctx["ball_xy_valid"][eval_idx]),
                    )
                )
                if not sp_i.available or sp_i.ppcf is None:
                    return None, None
                z_i = compute_shot_zone_ppcf_mean(
                    sp_i.ppcf, engine.pc_engine.grid_X, engine.pc_engine.grid_Y, ball_ev, pitch_len, pitch_wid
                )
                return float(zone_obs - z_i), float((danger_obs or 0.0) - float(sp_i.dangerous_space_control_m2 or 0.0))

            sens_dict = run_seeded_parameter_sensitivity(
                seed=req.seed,
                num_samples=req.sensitivity_samples,
                base_config=req.physics_config,
                evaluator_fn=_eval_sample,
            ).model_dump(mode="json")

        mod_sanitized = ws.sanitize_coords_for_json(mod_def_xy, def_xmask)
        mod_att_sanitized = (
            ws.sanitize_coords_for_json(mod_att_xy, ctx["att_xy_valid"])
            if is_reactive else None
        )
        replay_url = (
            f"/matches?episode={req.episode_id}&scenario_id={scn_id}&frame={f_idx}&compare=1"
        )

        result = ScenarioResult(
            schema_version=SCENARIO_SCHEMA_VERSION,
            scenario_id=scn_id,
            match_id=match_id,
            episode_id=req.episode_id,
            period=actual_period,
            intervention_frame_idx=f_idx,
            intervention_source_frame_id=actual_fid,
            evaluation_frame_idx=eval_idx,
            evaluation_source_frame_id=int(ctx["source_frame_ids"][eval_idx]),
            horizon_frames=horizon,
            player_id=pid,
            player_roster_idx=p_idx,
            player_jersey=str(roster_match.shirt_number or roster_match.source_player_label),
            defending_team=def_team.value,
            attacking_team=att_team.value,
            coordinate_frame=req.intervention.coordinate_frame,
            feature_mode=req.feature_mode,
            action_type=action,
            realism_label=realism,
            physically_feasible=phys_feasible_flag,
            target_reachable=target_reach_flag,
            simulation_status=sim_status,
            feasibility_note=feas_note,
            physics_summary=phys_summary,
            sensitivity_summary=sens_dict,
            policy_comparison=policy_cmp_dict,
            modified_att_coords=mod_att_sanitized,
            factual_immutable=True,
            seed=int(req.seed),
            observed_xy_normalized_m=(round(obs_norm_xy[0], 3), round(obs_norm_xy[1], 3)),
            target_xy_normalized_m=(round(target_norm[0], 3), round(target_norm[1], 3)),
            target_xy_canonical_m=(round(target_canon[0], 3), round(target_canon[1], 3)),
            gap_observed_m=round(float(obs_gap), 2) if obs_gap is not None else None,
            gap_scenario_m=round(float(scn_gap), 2) if scn_gap is not None else None,
            gap_delta_m=round(float(gap_delta), 2) if gap_delta is not None else None,
            shot_zone_ppcf_observed=round(zone_obs, 4) if zone_obs is not None else None,
            shot_zone_ppcf_scenario=round(zone_scn, 4) if zone_scn is not None else None,
            shot_zone_delta_ppcf=round(zone_delta, 4) if zone_delta is not None else None,
            relative_change_pct=rel_pct,
            relative_change_available=rel_avail,
            danger_space_observed_m2=round(danger_obs, 2) if danger_obs is not None else None,
            danger_space_scenario_m2=round(danger_scn, 2) if danger_scn is not None else None,
            danger_space_delta_m2=round(danger_delta, 2) if danger_delta is not None else None,
            modified_def_coords=mod_sanitized,
            replay_hint={
                "episode_id": req.episode_id,
                "scenario_id": scn_id,
                "frame_idx": f_idx,
                "evaluation_frame_idx": eval_idx,
                "player_id": pid,
                "player_roster_idx": p_idx,
                "action_type": action,
                "target_xy_normalized_m": [round(target_norm[0], 3), round(target_norm[1], 3)],
                "url": replay_url,
            },
            provenance={
                "spatial_model_version": engine.config.model_version,
                "spatial_config_digest": engine.config.config_digest(),
                "simulation_model_version": sim_ver,
                "direction_flipped": bool(transform.flip_180_applied),
                "xg_model_present": False,
                "reactive_opponents": bool(is_reactive),
            },
        )
        spatial_bundle = {
            "att_xy": mod_att_xy,
            "att_vel": mod_att_vel,
            "att_xy_valid": np.array(ctx["att_xy_valid"], dtype=bool, copy=True),
            "att_vel_valid": mod_att_vmask,
            "def_xy": mod_def_xy,
            "def_vel": mod_def_vel,
            "def_xy_valid": np.array(def_xmask, dtype=bool, copy=True),
            "def_vel_valid": mod_def_vmask,
            "ball_xy": mod_ball_xy,
            "ball_valid": mod_ball_valid,
            "feature_mode": ctx["feature_mode"],
        }
        store.put(result, spatial_bundle=spatial_bundle)
        return result
