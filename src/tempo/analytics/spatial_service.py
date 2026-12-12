"""
Authoritative Per-Frame Spatial Evaluation Service & Bounded Frame Cache (Phase 03).

Provides a single deterministic numerical calculation path consumed identically by:
- SCMDominoDetector
- EpisodeCatalog
- FastAPI GET /api/pitch_control/{episode_id}/{frame_idx}

Guarantees full-precision scalar areas come strictly from the authoritative evaluation
grid (never recomputed from downsampled display grids), and explicit unavailability when
an entire team lacks valid observed coordinates.
"""

from __future__ import annotations

from collections import OrderedDict
from dataclasses import dataclass
from typing import Any, Dict, Literal, Optional, Tuple
import numpy as np

from tempo.analytics.pitch_control import PitchControlEngine, SpatialConfig
from tempo.data.world_state import (
    FeatureMode,
    FrameKey,
    NormalizedDirectionView,
    TeamSide,
    WORLD_STATE_SCHEMA_VERSION,
)
from tempo.geometry.pitch import TeamShapeMetrics, compute_team_shape_metrics


@dataclass(frozen=True)
class SpatialFrameInput:
    """Canonical per-frame arrays + validity masks fed into SpatialEngine."""
    frame_key: FrameKey
    feature_mode: FeatureMode
    scenario: Literal["observed", "fixed_context_cf", "noop"]
    att_xy_m: np.ndarray
    att_vel_mps: Optional[np.ndarray]
    att_xy_valid: Optional[np.ndarray]
    att_vel_valid: Optional[np.ndarray]
    def_xy_m: np.ndarray
    def_vel_mps: Optional[np.ndarray]
    def_xy_valid: Optional[np.ndarray]
    def_vel_valid: Optional[np.ndarray]
    ball_xy_m: Optional[np.ndarray] = None
    ball_xy_valid: bool = False


@dataclass(frozen=True)
class SpatialFrameResult:
    """Authoritative spatial field + shape metrics with full quality provenance."""
    schema_version: str
    config: SpatialConfig
    frame_key: FrameKey
    feature_mode: FeatureMode
    scenario: Literal["observed", "fixed_context_cf", "noop"]
    available: bool
    status: str
    ppcf: Optional[np.ndarray]             # Read-only (grid_ny, grid_nx) or None if unavailable
    att_min_tti_sec: Optional[np.ndarray]
    def_min_tti_sec: Optional[np.ndarray]
    att_controlled_area_m2: Optional[float]
    def_controlled_area_m2: Optional[float]
    dangerous_space_control_m2: Optional[float]
    att_shape: TeamShapeMetrics
    def_shape: TeamShapeMetrics
    quality: Dict[str, int]
    cell_area_m2: float

    def to_api_payload(
        self,
        episode_id: str,
        frame_idx: int,
        downsample_stride: int = 2,
    ) -> Dict[str, Any]:
        """
        Formats API JSON payload preserving full-precision authoritative scalars
        while optionally downsampling the visual grid for lightweight transfer.
        """
        stride = max(1, int(downsample_stride))
        ppcf_list = None
        if self.available and self.ppcf is not None:
            ds = self.ppcf[::stride, ::stride]
            ppcf_list = [[round(float(val), 4) for val in row] for row in ds]

        return {
            "episode_id": episode_id,
            "schema_version": self.schema_version,
            "model_version": self.config.model_version,
            "model_name": self.config.model_name,
            "config_digest": self.config.config_digest(),
            "frame_idx": int(frame_idx),
            "frame_key": self.frame_key.model_dump(mode="json"),
            "feature_mode": self.feature_mode.value,
            "scenario": self.scenario,
            "is_counterfactual": self.scenario == "fixed_context_cf",
            "available": self.available,
            "status": self.status,
            "spatial_authority": True,
            "velocities_assumed_zero": False,
            "units": {"position": "m", "velocity": "m/s", "area": "m^2", "time": "s"},
            "grid": {
                "nx": self.config.grid_nx,
                "ny": self.config.grid_ny,
                "pitch_length_m": self.config.pitch_length_m,
                "pitch_width_m": self.config.pitch_width_m,
                "cell_area_m2": self.cell_area_m2,
                "resampling": f"stride_{stride}_display_only" if stride > 1 else "full_resolution",
                "display_nx": len(ppcf_list[0]) if ppcf_list else 0,
                "display_ny": len(ppcf_list) if ppcf_list else 0,
            },
            "quality": dict(self.quality),
            "ppcf": ppcf_list,
            "att_area_m2": round(self.att_controlled_area_m2, 1) if self.att_controlled_area_m2 is not None else None,
            "def_area_m2": round(self.def_controlled_area_m2, 1) if self.def_controlled_area_m2 is not None else None,
            "danger_space_m2": round(self.dangerous_space_control_m2, 1) if self.dangerous_space_control_m2 is not None else None,
            "att_area_m2_full": self.att_controlled_area_m2,
            "def_area_m2_full": self.def_controlled_area_m2,
            "danger_space_m2_full": self.dangerous_space_control_m2,
            "att_shape": {
                "valid_count": self.att_shape.valid_count,
                "width_m": self.att_shape.width_m,
                "depth_m": self.att_shape.depth_m,
                "hull_area_m2": self.att_shape.hull_area_m2,
            },
            "def_shape": {
                "valid_count": self.def_shape.valid_count,
                "width_m": self.def_shape.width_m,
                "depth_m": self.def_shape.depth_m,
                "hull_area_m2": self.def_shape.hull_area_m2,
            },
        }


SpatialCacheKey = Tuple[str, str, int, int, str, str, str, str]


class SpatialFrameCache:
    """Bounded LRU cache keyed cleanly by match, episode, frame key, mode, scenario & config."""

    def __init__(self, maxsize: int = 512):
        self.maxsize = max(1, int(maxsize))
        self._store: OrderedDict[SpatialCacheKey, SpatialFrameResult] = OrderedDict()

    @staticmethod
    def build_key(
        episode_id: str,
        frame_input: SpatialFrameInput,
        config: SpatialConfig,
    ) -> SpatialCacheKey:
        return (
            frame_input.frame_key.match_id,
            episode_id,
            int(frame_input.frame_key.period),
            int(frame_input.frame_key.source_frame_id),
            frame_input.feature_mode.value,
            frame_input.scenario,
            config.model_version,
            config.config_digest(),
        )

    def get(self, key: SpatialCacheKey) -> Optional[SpatialFrameResult]:
        if key not in self._store:
            return None
        self._store.move_to_end(key)
        return self._store[key]

    def put(self, key: SpatialCacheKey, value: SpatialFrameResult) -> None:
        if key in self._store:
            self._store.move_to_end(key)
        self._store[key] = value
        while len(self._store) > self.maxsize:
            self._store.popitem(last=False)

    def clear(self) -> None:
        self._store.clear()

    def __len__(self) -> int:
        return len(self._store)


class SpatialEngine:
    """Authoritative spatial evaluator sharing one SpatialConfig / PitchControlEngine."""

    def __init__(self, config: Optional[SpatialConfig] = None):
        self.config = config or SpatialConfig()
        self.pc_engine = PitchControlEngine(config=self.config)

    def evaluate_frame(self, frame_input: SpatialFrameInput) -> SpatialFrameResult:
        res = self.pc_engine.evaluate_pitch_control(
            frame_input.att_xy_m,
            frame_input.att_vel_mps,
            frame_input.def_xy_m,
            frame_input.def_vel_mps,
            att_xy_valid=frame_input.att_xy_valid,
            att_vel_valid=frame_input.att_vel_valid,
            def_xy_valid=frame_input.def_xy_valid,
            def_vel_valid=frame_input.def_vel_valid,
        )
        ppcf_ro = None
        if res["ppcf"] is not None:
            ppcf_ro = np.array(res["ppcf"], dtype=float, copy=True)
            ppcf_ro.setflags(write=False)

        att_shape = compute_team_shape_metrics(frame_input.att_xy_m, frame_input.att_xy_valid)
        def_shape = compute_team_shape_metrics(frame_input.def_xy_m, frame_input.def_xy_valid)

        return SpatialFrameResult(
            schema_version=WORLD_STATE_SCHEMA_VERSION,
            config=self.config,
            frame_key=frame_input.frame_key,
            feature_mode=frame_input.feature_mode,
            scenario=frame_input.scenario,
            available=res["available"],
            status=res["status"],
            ppcf=ppcf_ro,
            att_min_tti_sec=res["att_min_tti_sec"],
            def_min_tti_sec=res["def_min_tti_sec"],
            att_controlled_area_m2=res["att_controlled_area"],
            def_controlled_area_m2=res["def_controlled_area"],
            dangerous_space_control_m2=res["dangerous_space_control"],
            att_shape=att_shape,
            def_shape=def_shape,
            quality=res["quality"],
            cell_area_m2=self.pc_engine.cell_area,
        )

    def evaluate_from_normalized_view(
        self,
        view: NormalizedDirectionView,
        frame_idx: int,
    ) -> SpatialFrameResult:
        """Evaluates factual frame directly from a Phase 02 NormalizedDirectionView."""
        ws = view.world_state
        if frame_idx < 0 or frame_idx >= ws.num_frames:
            raise IndexError(f"Frame index {frame_idx} out of bounds [0, {ws.num_frames}).")
        fk = FrameKey(
            match_id=ws.match_id,
            period=int(ws.periods[frame_idx]),
            source_frame_id=int(ws.source_frame_ids[frame_idx]),
        )
        att_is_home = view.transform.attacking_team == TeamSide.HOME
        if att_is_home:
            att_xy, att_v, att_xv, att_vv = view.home_xy_m[frame_idx], view.home_vel_mps[frame_idx], ws.home_xy_valid[frame_idx], ws.home_vel_valid[frame_idx]
            def_xy, def_v, def_xv, def_vv = view.away_xy_m[frame_idx], view.away_vel_mps[frame_idx], ws.away_xy_valid[frame_idx], ws.away_vel_valid[frame_idx]
        else:
            att_xy, att_v, att_xv, att_vv = view.away_xy_m[frame_idx], view.away_vel_mps[frame_idx], ws.away_xy_valid[frame_idx], ws.away_vel_valid[frame_idx]
            def_xy, def_v, def_xv, def_vv = view.home_xy_m[frame_idx], view.home_vel_mps[frame_idx], ws.home_xy_valid[frame_idx], ws.home_vel_valid[frame_idx]

        f_input = SpatialFrameInput(
            frame_key=fk,
            feature_mode=ws.provenance.feature_mode,
            scenario="observed",
            att_xy_m=att_xy,
            att_vel_mps=att_v,
            att_xy_valid=att_xv,
            att_vel_valid=att_vv,
            def_xy_m=def_xy,
            def_vel_mps=def_v,
            def_xy_valid=def_xv,
            def_vel_valid=def_vv,
            ball_xy_m=view.ball_xy_m[frame_idx],
            ball_xy_valid=bool(ws.ball_xy_valid[frame_idx]),
        )
        return self.evaluate_frame(f_input)
