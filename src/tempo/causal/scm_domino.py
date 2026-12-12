"""
Structural Causal Model (SCM) Domino Candidate Detector & Fixed-Context Counterfactual Evaluator.

Scientific Scope & Assumptions (Phase 01):
- Detection is a *retrospective, shot-conditioned candidate search* over a lookback
  window preceding a known `threat_frame_idx` (not a prospective warning benchmark
  or a validated causal ground truth).
- Counterfactual evaluation is a *fixed-context illustrative perturbation*: only the
  candidate defender's trajectory from `domino_frame` onward is frozen to the
  backline median depth, while attackers, teammates, and ball trajectories remain
  unreactive.
- Primary counterfactual effect is reported as the signed difference in modelled
  attacking shot-zone Pitch Control (PPCF in [0, 1]), preserving negative, zero,
  and positive outcomes without arbitrary floors. Relative percentage change is
  reported only when baseline factual control >= MIN_CONTROL_DENOMINATOR.
"""

import numpy as np
from dataclasses import dataclass
from typing import List, Optional
from tempo.geometry.pitch import (
    compute_backline_line_geometry,
    compute_defensive_hull_metrics,
)
from tempo.analytics.pitch_control import PitchControlEngine


MIN_CONTROL_DENOMINATOR = 1e-3  # Minimum factual shot-zone PPCF to report relative %
GAP_DEFINITION = "max_adjacent_backline_2d_distance_m_at_domino_frame"


def compute_backline_gap_m(
    def_frame_coords: np.ndarray,
    backline_indices: List[int],
    valid_mask: Optional[np.ndarray] = None,
) -> Optional[float]:
    """
    Computes the maximum 2D Euclidean distance (meters) between laterally adjacent
    (y-sorted) defenders with finite coordinates in `backline_indices` for one frame.
    Delegates directly to `tempo.geometry.pitch.compute_backline_line_geometry`.
    """
    if def_frame_coords is None or len(backline_indices) < 2:
        return None
    geom = compute_backline_line_geometry(def_frame_coords, backline_indices, valid_mask=valid_mask)
    return geom.max_adjacent_2d_gap_m


@dataclass
class DominoAnalysisResult:
    """Quantitative results from retrospective candidate Domino search & fixed-context evaluation."""
    threat_frame: int
    threat_time_sec: float
    domino_frame: int
    domino_time_sec: float
    lead_time_sec: float
    causal_root_jersey: str
    causal_root_idx: int
    causal_root_error_desc: str
    actual_threat_scores: np.ndarray
    cf_threat_scores: np.ndarray
    structural_breakdown_scores: np.ndarray
    time_series_sec: np.ndarray
    risk_reduction_pct: Optional[float]
    domino_ppcf_grid: np.ndarray
    cf_ppcf_grid: np.ndarray
    actual_gap_width_m: Optional[float]
    cf_gap_width_m: Optional[float]
    shot_zone_ppcf_actual: float
    shot_zone_ppcf_cf: float
    cf_def_coords: np.ndarray
    backline_indices: List[int]
    shot_zone_delta_ppcf: float = 0.0
    danger_space_delta_m2: float = 0.0
    risk_reduction_available: bool = True
    detection_mode: str = "retrospective_shot_conditioned_candidate"
    counterfactual_mode: str = "fixed_context_illustrative"
    gap_definition: str = GAP_DEFINITION
    cf_def_vels: Optional[np.ndarray] = None
    cf_def_vel_valid: Optional[np.ndarray] = None


class SCMDominoDetector:
    """Retrospective candidate detector and fixed-context spatial evaluator."""

    def __init__(
        self,
        fps: float = 25.0,
        pitch_control_engine: Optional[PitchControlEngine] = None,
        lead_time_min_sec: float = 2.0,
        lead_time_max_sec: float = 7.5,
    ):
        self.fps = fps
        self.pc_engine = pitch_control_engine or PitchControlEngine(grid_nx=50, grid_ny=32)
        self.lead_time_min_frames = int(lead_time_min_sec * fps)
        self.lead_time_max_frames = int(lead_time_max_sec * fps)

    def analyze_episode(
        self,
        att_coords: np.ndarray,      # (T, N_att, 2)
        att_vels: np.ndarray,        # (T, N_att, 2)
        def_coords: np.ndarray,      # (T, N_def, 2)
        def_vels: np.ndarray,        # (T, N_def, 2)
        ball_coords: np.ndarray,     # (T, 2)
        times_sec: np.ndarray,       # (T,)
        def_jerseys: List[str],      # List of jersey numbers
        threat_frame_idx: int,       # Index within episode where terminal shot occurs
        counterfactual_mode: str = "fixed_context_hold_anchor",
        att_xy_valid: Optional[np.ndarray] = None,
        att_vel_valid: Optional[np.ndarray] = None,
        def_xy_valid: Optional[np.ndarray] = None,
        def_vel_valid: Optional[np.ndarray] = None,
    ) -> DominoAnalysisResult:
        """
        Executes retrospective candidate Domino search conditioned on `threat_frame_idx`
        and evaluates either a fixed-context anchor hold (`fixed_context_hold_anchor`)
        or an exact identity comparison (`noop`).
        """
        T = att_coords.shape[0]
        if T == 0:
            raise ValueError("Episode has zero frames.")
        if threat_frame_idx < 0 or threat_frame_idx >= T:
            raise ValueError(f"threat_frame_idx {threat_frame_idx} out of bounds [0, {T - 1}].")
        if counterfactual_mode not in ("fixed_context_hold_anchor", "noop"):
            raise ValueError(f"Unsupported counterfactual_mode: {counterfactual_mode}")

        att_xmask = (
            att_xy_valid
            if att_xy_valid is not None
            else (np.isfinite(att_coords[..., 0]) & np.isfinite(att_coords[..., 1]))
        )
        att_vmask = (
            att_vel_valid
            if att_vel_valid is not None
            else (np.isfinite(att_vels[..., 0]) & np.isfinite(att_vels[..., 1]))
        )
        def_xmask = (
            def_xy_valid
            if def_xy_valid is not None
            else (np.isfinite(def_coords[..., 0]) & np.isfinite(def_coords[..., 1]))
        )
        def_vmask = (
            def_vel_valid
            if def_vel_valid is not None
            else (np.isfinite(def_vels[..., 0]) & np.isfinite(def_vels[..., 1]))
        )

        structural_scores = np.zeros(T)
        danger_scores = np.zeros(T)

        for t in range(T):
            pc_res = self.pc_engine.compute_frame_pitch_control(
                att_coords[t], att_vels[t],
                def_coords[t], def_vels[t],
                att_xy_valid=att_xmask[t],
                att_vel_valid=att_vmask[t],
                def_xy_valid=def_xmask[t],
                def_vel_valid=def_vmask[t],
            )
            danger_scores[t] = pc_res["dangerous_space_control"]

            valid_def = def_xmask[t]
            valid_idx = np.where(valid_def)[0]
            if len(valid_idx) >= 4:
                d_pos = def_coords[t, valid_idx]
                sorted_order = np.argsort(-d_pos[:, 0])
                backline_rel = sorted_order[1:5] if len(sorted_order) >= 5 else sorted_order[:4]
                backline = d_pos[backline_rel]
                line_var = float(np.std(backline[:, 0]))
                frame_gap = compute_backline_gap_m(
                    def_coords[t], [int(valid_idx[i]) for i in backline_rel], valid_mask=valid_def
                )
                max_gap = frame_gap if frame_gap is not None else 0.0
            else:
                line_var = 0.0
                max_gap = 0.0

            _ = compute_defensive_hull_metrics(def_coords[t], valid_mask=valid_def)
            s_t = (line_var / 2.0) * 0.45 + (max_gap / 10.0) * 0.35 + (danger_scores[t] / 450.0) * 0.20
            structural_scores[t] = s_t

        # 2. Identify Candidate Domino Moment (retrospective lookback from threat_frame_idx)
        search_start = max(0, threat_frame_idx - self.lead_time_max_frames)
        search_end = max(1, threat_frame_idx - self.lead_time_min_frames)

        if T >= 2:
            grad_s = np.gradient(structural_scores)
        else:
            grad_s = np.zeros(T)
        window_grad = grad_s[search_start:search_end]

        if len(window_grad) == 0:
            domino_idx = max(0, min(threat_frame_idx - 1, threat_frame_idx - int(3.5 * self.fps)))
        else:
            domino_idx = search_start + int(np.argmax(window_grad))

        lead_time_sec = float(times_sec[threat_frame_idx] - times_sec[domino_idx])

        # 3. Candidate Causal Root Attribution
        def_domino = def_coords[domino_idx]
        valid_indices = np.where(def_xmask[domino_idx])[0]

        if len(valid_indices) > 0:
            d_x = def_domino[valid_indices, 0]
            sorted_d_indices = valid_indices[np.argsort(-d_x)]
            outfield_backline_indices = (
                sorted_d_indices[1:5] if len(sorted_d_indices) >= 5 else sorted_d_indices[:4]
            )
            backline_list = [int(idx) for idx in outfield_backline_indices]
            backline_median_x = float(np.median(def_domino[outfield_backline_indices, 0]))

            causal_scores = []
            for idx in outfield_backline_indices:
                dx = abs(def_domino[idx, 0] - backline_median_x)
                v_vec = def_vels[domino_idx, idx]
                v_ok = bool(def_vmask[domino_idx, idx]) and np.all(np.isfinite(v_vec))
                v_norm = float(np.linalg.norm(v_vec)) if v_ok else 0.0
                causal_scores.append(dx * (v_norm + 0.5))

            best_cand_idx = int(np.argmax(causal_scores))
            causal_root_idx = int(outfield_backline_indices[best_cand_idx])
            causal_root_jersey = str(def_jerseys[causal_root_idx]) if 0 <= causal_root_idx < len(def_jerseys) else str(causal_root_idx)
            actual_gap_width = compute_backline_gap_m(def_domino, backline_list, valid_mask=def_xmask[domino_idx])

            gap_text = f"{actual_gap_width:.1f}m" if actual_gap_width is not None else "unavailable"
            if def_domino[causal_root_idx, 0] > backline_median_x:
                error_desc = (
                    f"Candidate root #{causal_root_jersey} positioned "
                    f"{abs(def_domino[causal_root_idx, 0] - backline_median_x):.1f}m deeper than backline median"
                )
            else:
                error_desc = (
                    f"Candidate root #{causal_root_jersey} stepped {abs(def_domino[causal_root_idx, 0] - backline_median_x):.1f}m "
                    f"ahead of backline median (max backline gap {gap_text})"
                )
        else:
            backline_list = []
            backline_median_x = 0.0
            causal_root_idx = -1
            causal_root_jersey = ""
            actual_gap_width = None
            error_desc = "Insufficient valid defender coordinates at candidate domino frame"

        # 4. Counterfactual Evaluation (Fixed-Context Illustrative or No-Op)
        cf_def_coords = def_coords.copy()
        cf_def_vels = def_vels.copy()
        cf_def_vmask = def_vmask.copy()

        resolved_cf_mode = "noop" if counterfactual_mode == "noop" else "fixed_context_illustrative"
        if (
            counterfactual_mode == "fixed_context_hold_anchor"
            and causal_root_idx >= 0
            and bool(def_xmask[domino_idx, causal_root_idx])
        ):
            anchor_x = backline_median_x
            ideal_y = float(def_domino[causal_root_idx, 1])
            for t in range(domino_idx, T):
                other_indices = [
                    i for i in backline_list
                    if i != causal_root_idx and bool(def_xmask[t, i])
                ]
                ideal_x = float(np.median(cf_def_coords[t, other_indices, 0])) if other_indices else anchor_x
                cf_def_coords[t, causal_root_idx] = np.array([ideal_x, ideal_y])
                cf_def_vels[t, causal_root_idx] = np.array([0.0, 0.0])
                cf_def_vmask[t, causal_root_idx] = True

        cf_danger_scores = np.zeros(T)
        for t in range(T):
            if t < domino_idx or counterfactual_mode == "noop":
                cf_danger_scores[t] = danger_scores[t]
            else:
                cf_pc = self.pc_engine.compute_frame_pitch_control(
                    att_coords[t], att_vels[t],
                    cf_def_coords[t], cf_def_vels[t],
                    att_xy_valid=att_xmask[t],
                    att_vel_valid=att_vmask[t],
                    def_xy_valid=def_xmask[t],
                    def_vel_valid=cf_def_vmask[t],
                )
                cf_danger_scores[t] = cf_pc["dangerous_space_control"]

        domino_pc = self.pc_engine.compute_frame_pitch_control(
            att_coords[domino_idx], att_vels[domino_idx],
            def_coords[domino_idx], def_vels[domino_idx],
            att_xy_valid=att_xmask[domino_idx],
            att_vel_valid=att_vmask[domino_idx],
            def_xy_valid=def_xmask[domino_idx],
            def_vel_valid=def_vmask[domino_idx],
        )
        cf_domino_pc = self.pc_engine.compute_frame_pitch_control(
            att_coords[domino_idx], att_vels[domino_idx],
            cf_def_coords[domino_idx], cf_def_vels[domino_idx],
            att_xy_valid=att_xmask[domino_idx],
            att_vel_valid=att_vmask[domino_idx],
            def_xy_valid=def_xmask[domino_idx],
            def_vel_valid=cf_def_vmask[domino_idx],
        )

        pitch_len = float(self.pc_engine.pitch_length)
        pitch_wid = float(self.pc_engine.pitch_width)
        ball_shot_pos = ball_coords[threat_frame_idx]
        shot_x = float(np.clip(ball_shot_pos[0], 0.0, pitch_len)) if np.isfinite(ball_shot_pos[0]) else pitch_len * 0.9
        shot_y = float(np.clip(ball_shot_pos[1], 0.0, pitch_wid)) if np.isfinite(ball_shot_pos[1]) else pitch_wid * 0.5
        grid_X = self.pc_engine.grid_X
        grid_Y = self.pc_engine.grid_Y
        shot_zone_mask = (
            (grid_X >= shot_x - 8.0) & (grid_X <= shot_x + 8.0)
            & (grid_Y >= shot_y - 8.0) & (grid_Y <= shot_y + 8.0)
        )
        if not np.any(shot_zone_mask):
            nearest_idx = np.argmin((grid_X - shot_x) ** 2 + (grid_Y - shot_y) ** 2)
            shot_zone_mask = np.zeros_like(grid_X, dtype=bool)
            shot_zone_mask.flat[nearest_idx] = True

        actual_shot_pc = self.pc_engine.compute_frame_pitch_control(
            att_coords[threat_frame_idx], att_vels[threat_frame_idx],
            def_coords[threat_frame_idx], def_vels[threat_frame_idx],
            att_xy_valid=att_xmask[threat_frame_idx],
            att_vel_valid=att_vmask[threat_frame_idx],
            def_xy_valid=def_xmask[threat_frame_idx],
            def_vel_valid=def_vmask[threat_frame_idx],
        )
        cf_shot_pc = self.pc_engine.compute_frame_pitch_control(
            att_coords[threat_frame_idx], att_vels[threat_frame_idx],
            cf_def_coords[threat_frame_idx], cf_def_vels[threat_frame_idx],
            att_xy_valid=att_xmask[threat_frame_idx],
            att_vel_valid=att_vmask[threat_frame_idx],
            def_xy_valid=def_xmask[threat_frame_idx],
            def_vel_valid=cf_def_vmask[threat_frame_idx],
        )

        actual_shot_zone_ctrl = float(np.mean(actual_shot_pc["ppcf"][shot_zone_mask]))
        cf_shot_zone_ctrl = float(np.mean(cf_shot_pc["ppcf"][shot_zone_mask]))
        shot_zone_delta_ppcf = float(actual_shot_zone_ctrl - cf_shot_zone_ctrl)
        danger_space_delta_m2 = float(danger_scores[threat_frame_idx] - cf_danger_scores[threat_frame_idx])

        if actual_shot_zone_ctrl >= MIN_CONTROL_DENOMINATOR:
            risk_reduction_pct: Optional[float] = round(
                float((actual_shot_zone_ctrl - cf_shot_zone_ctrl) / actual_shot_zone_ctrl * 100.0),
                1,
            )
            risk_reduction_available = True
        else:
            risk_reduction_pct = None
            risk_reduction_available = False

        cf_gap_width = compute_backline_gap_m(cf_def_coords[domino_idx], backline_list, valid_mask=def_xmask[domino_idx])

        return DominoAnalysisResult(
            threat_frame=int(threat_frame_idx),
            threat_time_sec=float(times_sec[threat_frame_idx]),
            domino_frame=int(domino_idx),
            domino_time_sec=float(times_sec[domino_idx]),
            lead_time_sec=lead_time_sec,
            causal_root_jersey=str(causal_root_jersey),
            causal_root_idx=int(causal_root_idx),
            causal_root_error_desc=error_desc,
            actual_threat_scores=danger_scores,
            cf_threat_scores=cf_danger_scores,
            structural_breakdown_scores=structural_scores,
            time_series_sec=times_sec,
            risk_reduction_pct=risk_reduction_pct,
            domino_ppcf_grid=domino_pc["ppcf"],
            cf_ppcf_grid=cf_domino_pc["ppcf"],
            actual_gap_width_m=actual_gap_width,
            cf_gap_width_m=cf_gap_width,
            shot_zone_ppcf_actual=actual_shot_zone_ctrl,
            shot_zone_ppcf_cf=cf_shot_zone_ctrl,
            cf_def_coords=cf_def_coords,
            backline_indices=backline_list,
            shot_zone_delta_ppcf=round(shot_zone_delta_ppcf, 4),
            danger_space_delta_m2=round(danger_space_delta_m2, 2),
            risk_reduction_available=risk_reduction_available,
            detection_mode="retrospective_shot_conditioned_candidate",
            counterfactual_mode=resolved_cf_mode,
            gap_definition=GAP_DEFINITION,
            cf_def_vels=cf_def_vels,
            cf_def_vel_valid=cf_def_vmask,
        )
