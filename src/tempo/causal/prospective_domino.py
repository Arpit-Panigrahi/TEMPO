"""
Prospective Event-Agnostic Domino Candidate Detector & Mechanism Hypotheses (Phase 05).

Strictly separates from legacy Phase 01 retrospective shot-conditioned search:
- Consumes ONLY Phase 04 `MatchTacticalStateTimeline` under `FeatureMode.PAST_ONLY_CAUSAL`
  (unless `allow_non_causal=True` is explicitly passed for sensitivity testing).
- Computes causal trailing baselines and z-scores at frame `t` using ONLY frames `<= t`
  within the same period (zero future normalization, zero knowledge of future shots).
- Emits zero, one, or multiple disjoint candidates with onset/peak/duration, or abstains cleanly.
- Ranks 4 physical mechanism hypotheses using transparent structural/spatial evidence
  without claiming causal responsibility.
"""

from __future__ import annotations

from collections import deque
import hashlib
import json
from typing import Any, Deque, Dict, List, Literal, Optional, Tuple
import numpy as np
from pydantic import BaseModel, ConfigDict, Field

from tempo.data.world_state import FeatureMode, TeamSide
from tempo.tactical.state_contract import FrameTacticalState, MatchTacticalStateTimeline


PROSPECTIVE_DOMINO_VERSION = "5.0.0"

MechanismType = Literal[
    "backline_separation",
    "pressure_loss",
    "local_overload",
    "transition_exposure",
]


class ProspectiveDominoConfig(BaseModel):
    """Validated frozen configuration for causal prospective breakdown candidate detection."""
    model_config = ConfigDict(frozen=True)

    model_version: str = PROSPECTIVE_DOMINO_VERSION
    baseline_window_frames: int = Field(default=25, ge=5)
    min_warmup_frames: int = Field(default=8, ge=2)
    onset_threshold: float = Field(default=0.56, gt=0.0, lt=1.0)
    release_threshold: float = Field(default=0.40, gt=0.0, lt=1.0)
    min_onset_hold_frames: int = Field(default=3, ge=1)
    min_sigma: float = Field(default=0.05, gt=0.0)
    # Component weights (sum to 1.0)
    w_separation: float = Field(default=0.30, ge=0.0)
    w_pressure_loss: float = Field(default=0.25, ge=0.0)
    w_overload: float = Field(default=0.25, ge=0.0)
    w_transition: float = Field(default=0.20, ge=0.0)
    # Level vs positive causal z-score blend
    level_weight: float = Field(default=0.60, ge=0.0, le=1.0)
    z_blend_weight: float = Field(default=0.40, ge=0.0, le=1.0)
    # Scaling denominators (fixed constants, zero dataset leakage)
    ref_width_m: float = Field(default=48.0, gt=0.0)
    ref_depth_m: float = Field(default=38.0, gt=0.0)
    ref_press_dist_m: float = Field(default=12.0, gt=0.0)
    ref_overload_count: float = Field(default=3.0, gt=0.0)

    def config_digest(self) -> str:
        payload = json.dumps(self.model_dump(mode="json"), sort_keys=True)
        return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:12]


class MechanismHypothesis(BaseModel):
    """Ranked structural/spatial mechanism hypothesis backed by transparent evidence."""
    model_config = ConfigDict(frozen=True)

    mechanism_type: MechanismType
    rank: int = Field(..., ge=1)
    evidence_score: float = Field(..., ge=0.0, le=1.0)
    defending_team: Optional[TeamSide] = None
    involved_player_ids: Tuple[str, ...] = Field(default_factory=tuple)
    metrics: Dict[str, Optional[float]] = Field(default_factory=dict)
    rationale: str
    claim_scope: Literal["mechanism_hypothesis_evidenced_not_causal_proof"] = (
        "mechanism_hypothesis_evidenced_not_causal_proof"
    )


class ProspectiveDominoCandidate(BaseModel):
    """Detected prospective structural breakdown candidate with onset, peak & mechanism ranking."""
    model_config = ConfigDict(frozen=True)

    candidate_id: str
    period: int = Field(..., ge=1)
    onset_frame_idx: int = Field(..., ge=0)
    onset_source_frame_id: int = Field(..., ge=0)
    onset_time_sec: float
    peak_frame_idx: int = Field(..., ge=0)
    peak_source_frame_id: int = Field(..., ge=0)
    peak_time_sec: float
    end_frame_idx: int = Field(..., ge=0)
    end_source_frame_id: int = Field(..., ge=0)
    end_time_sec: float
    duration_sec: float
    onset_score: float
    peak_score: float
    defending_team: Optional[TeamSide] = None
    attacking_team: Optional[TeamSide] = None
    hypotheses: Tuple[MechanismHypothesis, ...]
    closed: bool = True


class FrameProspectiveSignal(BaseModel):
    """Per-frame causal signal audit trail (no future leakage)."""
    model_config = ConfigDict(frozen=True)

    frame_idx: int = Field(..., ge=0)
    source_frame_id: int = Field(..., ge=0)
    score: Optional[float] = None
    raw_risk: Optional[float] = None
    causal_z_score: Optional[float] = None
    abstained: bool
    abstain_reason: Optional[str] = None
    component_scores: Dict[str, Optional[float]] = Field(default_factory=dict)


class ProspectiveDominoResult(BaseModel):
    """Complete output of ProspectiveDominoDetector over a match/episode window."""
    model_config = ConfigDict(frozen=True)

    schema_version: str = PROSPECTIVE_DOMINO_VERSION
    detection_mode: Literal["prospective_event_agnostic_causal"] = "prospective_event_agnostic_causal"
    match_id: str
    feature_mode: FeatureMode
    no_future_leakage_guaranteed: bool
    config: ProspectiveDominoConfig
    config_digest: str
    status: Literal["candidates_detected", "no_candidate_abstained", "insufficient_valid_frames"]
    candidates: Tuple[ProspectiveDominoCandidate, ...]
    frame_signals: Tuple[FrameProspectiveSignal, ...]

    def to_json_dict(self) -> Dict[str, Any]:
        return self.model_dump(mode="json")

    def to_json_string(self) -> str:
        return json.dumps(self.to_json_dict(), allow_nan=False)


def _extract_components(
    f: FrameTacticalState,
    cfg: ProspectiveDominoConfig,
) -> Tuple[Optional[Dict[str, float]], Optional[str], Optional[TeamSide], Optional[TeamSide]]:
    poss = f.possession
    if poss.ball_in_play_state != "in_play" or poss.possession_team is None:
        return None, f"abstain_{poss.ball_in_play_state}_{poss.possession_status}", None, None

    att_team = poss.possession_team
    def_team = TeamSide.AWAY if att_team == TeamSide.HOME else TeamSide.HOME
    def_struct = f.away_structure if def_team == TeamSide.AWAY else f.home_structure
    if def_struct.valid_count < 3 or def_struct.width_m is None or def_struct.depth_m is None:
        return None, "insufficient_valid_defenders", def_team, att_team

    # 1. Separation / compactness loss (0..1)
    w_norm = float(np.clip(def_struct.width_m / cfg.ref_width_m, 0.0, 1.0))
    d_norm = float(np.clip(def_struct.depth_m / cfg.ref_depth_m, 0.0, 1.0))
    comp_loss = float(np.clip(1.0 - def_struct.compactness, 0.0, 1.0))
    sep_score = 0.35 * w_norm + 0.35 * d_norm + 0.30 * comp_loss

    # 2. Pressure loss (0..1): inverse pressure & enlarged nearest-defender gap
    if f.pressing.available and f.pressing.pressure_index is not None and f.pressing.nearest_defender_dist_m is not None:
        p_inv = float(np.clip(1.0 - f.pressing.pressure_index, 0.0, 1.0))
        d_gap = float(np.clip(f.pressing.nearest_defender_dist_m / cfg.ref_press_dist_m, 0.0, 1.0))
        press_loss_score = 0.5 * p_inv + 0.5 * d_gap
    else:
        press_loss_score = 0.0

    # 3. Local overload & attackers behind defensive line (0..1)
    if f.overload.available and f.overload.ball_zone_superiority is not None:
        sup_pos = float(np.clip(max(0, f.overload.ball_zone_superiority) / cfg.ref_overload_count, 0.0, 1.0))
        ahead = float(np.clip((f.overload.attackers_ahead_of_def_line_count or 0) / 3.0, 0.0, 1.0))
        overload_score = 0.65 * sup_pos + 0.35 * ahead
    else:
        overload_score = 0.0

    # 4. Transition exposure (0..1)
    if f.overload.available and f.overload.transition_exposure_index is not None:
        base_exp = float(f.overload.transition_exposure_index)
        turn_boost = 0.25 if poss.is_turnover_transition else 0.0
        trans_score = float(np.clip(base_exp + turn_boost, 0.0, 1.0))
    elif poss.is_turnover_transition:
        trans_score = 0.5
    else:
        trans_score = 0.0

    comps = {
        "backline_separation": round(sep_score, 4),
        "pressure_loss": round(press_loss_score, 4),
        "local_overload": round(overload_score, 4),
        "transition_exposure": round(trans_score, 4),
    }
    return comps, None, def_team, att_team


def _build_hypotheses(
    f_peak: FrameTacticalState,
    peak_comps: Dict[str, float],
    def_team: Optional[TeamSide],
) -> Tuple[MechanismHypothesis, ...]:
    def_struct = (
        f_peak.away_structure if def_team == TeamSide.AWAY else f_peak.home_structure
    ) if def_team is not None else None
    presser_id = f_peak.pressing.nearest_presser_player_id
    carrier_id = f_peak.possession.carrier_player_id

    entries: List[Tuple[MechanismType, float, Tuple[str, ...], Dict[str, Optional[float]], str]] = [
        (
            "backline_separation",
            peak_comps["backline_separation"],
            (),
            {
                "width_m": def_struct.width_m if def_struct else None,
                "depth_m": def_struct.depth_m if def_struct else None,
                "compactness": def_struct.compactness if def_struct else None,
            },
            "Defensive unit width/depth expansion and reduced hull compactness relative to baseline.",
        ),
        (
            "pressure_loss",
            peak_comps["pressure_loss"],
            (presser_id,) if presser_id else (),
            {
                "nearest_defender_dist_m": f_peak.pressing.nearest_defender_dist_m,
                "pressure_index": f_peak.pressing.pressure_index,
                "defenders_within_5m": float(f_peak.pressing.defenders_within_5m),
            },
            "Increased distance/arrival-time gap between closest defender and ball carrier.",
        ),
        (
            "local_overload",
            peak_comps["local_overload"],
            (carrier_id,) if carrier_id else (),
            {
                "ball_zone_superiority": float(f_peak.overload.ball_zone_superiority)
                if f_peak.overload.ball_zone_superiority is not None else None,
                "attackers_ahead_of_def_line": float(f_peak.overload.attackers_ahead_of_def_line_count)
                if f_peak.overload.attackers_ahead_of_def_line_count is not None else None,
            },
            "Attacking numerical overload in the ball box or runners ahead of defensive line.",
        ),
        (
            "transition_exposure",
            peak_comps["transition_exposure"],
            tuple(f_peak.rest_defence.rest_player_ids[:3]) if f_peak.rest_defence.available else (),
            {
                "transition_exposure_index": f_peak.overload.transition_exposure_index,
                "turnover_window_active": 1.0 if f_peak.possession.is_turnover_transition else 0.0,
            },
            "Unsettled defensive transition or elevated transition exposure index.",
        ),
    ]
    entries.sort(key=lambda item: (-item[1], item[0]))
    return tuple(
        MechanismHypothesis(
            mechanism_type=mtype,
            rank=idx + 1,
            evidence_score=round(float(score), 4),
            defending_team=def_team,
            involved_player_ids=pids,
            metrics=metrics,
            rationale=rationale,
        )
        for idx, (mtype, score, pids, metrics, rationale) in enumerate(entries)
    )


class ProspectiveDominoDetector:
    """Strictly causal, event-agnostic Phase 05 structural breakdown detector."""

    def __init__(self, config: Optional[ProspectiveDominoConfig] = None):
        self.config = config or ProspectiveDominoConfig()

    def detect(
        self,
        timeline: MatchTacticalStateTimeline,
        *,
        allow_non_causal: bool = False,
    ) -> ProspectiveDominoResult:
        """
        Scans `timeline` strictly causally forward (`t = 0 .. T-1`).
        Refuses non-causal `RETROSPECTIVE_CENTERED` timelines unless `allow_non_causal=True`.
        """
        if timeline.feature_mode != FeatureMode.PAST_ONLY_CAUSAL and not allow_non_causal:
            raise ValueError(
                f"ProspectiveDominoDetector requires FeatureMode.PAST_ONLY_CAUSAL "
                f"(received {timeline.feature_mode.value}). Pass allow_non_causal=True only for sensitivity checks."
            )

        cfg = self.config
        frames = timeline.frames
        trail_risks: Deque[float] = deque(maxlen=cfg.baseline_window_frames)
        cur_period: Optional[int] = None

        frame_signals: List[FrameProspectiveSignal] = []
        candidates: List[ProspectiveDominoCandidate] = []

        # Active hysteresis state
        above_streak: int = 0
        streak_start_idx: Optional[int] = None
        in_candidate: bool = False
        cand_onset_frame: Optional[FrameTacticalState] = None
        cand_onset_score: float = 0.0
        cand_peak_frame: Optional[FrameTacticalState] = None
        cand_peak_score: float = -1.0
        cand_peak_comps: Dict[str, float] = {}
        cand_def_team: Optional[TeamSide] = None
        cand_att_team: Optional[TeamSide] = None
        cand_last_active_frame: Optional[FrameTacticalState] = None

        def _close_candidate(closed: bool) -> None:
            nonlocal in_candidate, cand_onset_frame, cand_peak_frame, cand_last_active_frame
            if not in_candidate or cand_onset_frame is None or cand_peak_frame is None or cand_last_active_frame is None:
                in_candidate = False
                return
            c_idx = len(candidates) + 1
            hyps = _build_hypotheses(cand_peak_frame, cand_peak_comps, cand_def_team)
            candidates.append(
                ProspectiveDominoCandidate(
                    candidate_id=f"{timeline.match_id}:p{cand_onset_frame.period}:cand_{c_idx:03d}",
                    period=cand_onset_frame.period,
                    onset_frame_idx=cand_onset_frame.frame_idx,
                    onset_source_frame_id=cand_onset_frame.frame_key.source_frame_id,
                    onset_time_sec=cand_onset_frame.source_timestamp_sec,
                    peak_frame_idx=cand_peak_frame.frame_idx,
                    peak_source_frame_id=cand_peak_frame.frame_key.source_frame_id,
                    peak_time_sec=cand_peak_frame.source_timestamp_sec,
                    end_frame_idx=cand_last_active_frame.frame_idx,
                    end_source_frame_id=cand_last_active_frame.frame_key.source_frame_id,
                    end_time_sec=cand_last_active_frame.source_timestamp_sec,
                    duration_sec=round(
                        max(0.0, cand_last_active_frame.source_timestamp_sec - cand_onset_frame.source_timestamp_sec), 4
                    ),
                    onset_score=round(cand_onset_score, 4),
                    peak_score=round(cand_peak_score, 4),
                    defending_team=cand_def_team,
                    attacking_team=cand_att_team,
                    hypotheses=hyps,
                    closed=closed,
                )
            )
            in_candidate = False
            cand_onset_frame = None
            cand_peak_frame = None
            cand_last_active_frame = None

        valid_scored_count = 0
        for f in frames:
            if cur_period is None or f.period != cur_period:
                _close_candidate(closed=True)
                trail_risks.clear()
                above_streak = 0
                streak_start_idx = None
                cur_period = f.period

            comps, abstain_reason, def_team, att_team = _extract_components(f, cfg)
            if comps is None:
                above_streak = 0
                streak_start_idx = None
                _close_candidate(closed=True)
                frame_signals.append(
                    FrameProspectiveSignal(
                        frame_idx=f.frame_idx,
                        source_frame_id=f.frame_key.source_frame_id,
                        abstained=True,
                        abstain_reason=abstain_reason,
                    )
                )
                continue

            raw_risk = float(
                cfg.w_separation * comps["backline_separation"]
                + cfg.w_pressure_loss * comps["pressure_loss"]
                + cfg.w_overload * comps["local_overload"]
                + cfg.w_transition * comps["transition_exposure"]
            )

            if len(trail_risks) < cfg.min_warmup_frames:
                trail_risks.append(raw_risk)
                frame_signals.append(
                    FrameProspectiveSignal(
                        frame_idx=f.frame_idx,
                        source_frame_id=f.frame_key.source_frame_id,
                        raw_risk=round(raw_risk, 4),
                        abstained=True,
                        abstain_reason="causal_baseline_warmup",
                        component_scores=comps,
                    )
                )
                continue

            trail_arr = np.asarray(trail_risks, dtype=float)
            mu = float(np.mean(trail_arr))
            sigma = max(float(np.std(trail_arr)), cfg.min_sigma)
            z_val = float((raw_risk - mu) / sigma)
            z_sig = float(1.0 / (1.0 + np.exp(-np.clip(z_val, -10.0, 10.0))))
            score = float(np.clip(cfg.level_weight * raw_risk + cfg.z_blend_weight * z_sig, 0.0, 1.0))

            # Append strictly AFTER scoring current frame so baseline uses < t only!
            trail_risks.append(raw_risk)
            valid_scored_count += 1

            frame_signals.append(
                FrameProspectiveSignal(
                    frame_idx=f.frame_idx,
                    source_frame_id=f.frame_key.source_frame_id,
                    score=round(score, 4),
                    raw_risk=round(raw_risk, 4),
                    causal_z_score=round(z_val, 4),
                    abstained=False,
                    component_scores=comps,
                )
            )

            # Causal hysteresis onset/peak/release
            if not in_candidate:
                if score >= cfg.onset_threshold:
                    if above_streak == 0:
                        streak_start_idx = f.frame_idx
                    above_streak += 1
                    if above_streak >= cfg.min_onset_hold_frames:
                        in_candidate = True
                        start_i = streak_start_idx if streak_start_idx is not None else f.frame_idx
                        onset_f = frames[start_i]
                        cand_onset_frame = onset_f
                        cand_onset_score = float(frame_signals[start_i].score or round(score, 4))
                        best_i = max(
                            range(start_i, f.frame_idx + 1),
                            key=lambda k: float(frame_signals[k].score or -1.0),
                        )
                        best_f = frames[best_i]
                        best_comps, _, best_def, best_att = _extract_components(best_f, cfg)
                        cand_peak_frame = best_f
                        cand_peak_score = float(frame_signals[best_i].score or round(score, 4))
                        cand_peak_comps = dict(best_comps or comps)
                        cand_def_team = best_def if best_def is not None else def_team
                        cand_att_team = best_att if best_att is not None else att_team
                        cand_last_active_frame = f
                else:
                    above_streak = 0
                    streak_start_idx = None
            else:
                if score >= cfg.release_threshold:
                    cand_last_active_frame = f
                    if score > cand_peak_score:
                        cand_peak_score = score
                        cand_peak_frame = f
                        cand_peak_comps = dict(comps)
                        cand_def_team = def_team
                        cand_att_team = att_team
                else:
                    _close_candidate(closed=True)
                    above_streak = 0
                    streak_start_idx = None

        if in_candidate:
            _close_candidate(closed=False)

        if valid_scored_count == 0:
            status: Literal["candidates_detected", "no_candidate_abstained", "insufficient_valid_frames"] = (
                "insufficient_valid_frames"
            )
        elif candidates:
            status = "candidates_detected"
        else:
            status = "no_candidate_abstained"

        return ProspectiveDominoResult(
            schema_version=PROSPECTIVE_DOMINO_VERSION,
            match_id=timeline.match_id,
            feature_mode=timeline.feature_mode,
            no_future_leakage_guaranteed=bool(timeline.feature_mode == FeatureMode.PAST_ONLY_CAUSAL),
            config=cfg,
            config_digest=cfg.config_digest(),
            status=status,
            candidates=tuple(candidates),
            frame_signals=tuple(frame_signals),
        )
