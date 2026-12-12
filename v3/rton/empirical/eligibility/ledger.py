"""Causal eligibility evaluation, cohort routing, seed-3504 ranking, and rton.empirical.prefix.v1 handoff.

Integrates read-only with ``v3.rton.kinematics.quality.evaluate_world_prefix``
using exact ``Fraction`` values parsed from canonical rational observations,
while keeping float kinematics diagnostics strictly separated from exact
rational handoff payloads (``diagnostic_only=True``, ``certified_trajectory=False``).
"""

from __future__ import annotations

import hashlib
import math
from dataclasses import dataclass
from fractions import Fraction
from types import MappingProxyType
from typing import Any, Dict, Iterable, List, Mapping, Optional, Sequence, Tuple, Union

from v3.rton.empirical.eligibility.backend import (
    BlockedRealAccessError,
    BoundedBackendError,
    FullMatchLoadingForbiddenError,
    FutureLeakageError,
    IOBudgetExceededError,
)
from v3.rton.empirical.eligibility.rationals import (
    format_canonical_rational,
    parse_exact_rational,
)
from v3.rton.empirical.eligibility.reader import BoundedWindowSlice, WindowFrame
from v3.rton.empirical.eligibility.schemas import (
    PREFIX_HANDOFF_SCHEMA_VERSION,
    validate_eligibility_ledger_payload,
    validate_prefix_handoff_payload,
)
from v3.rton.kinematics.quality import (
    QUALITY_API_VERSION,
    REASON_DT_BELOW_MIN,
    REASON_ESTIMATED_SPEED_EXCEEDS_GATE,
    REASON_GROSS_STEP_ABSTENTION,
    REASON_INSUFFICIENT_WINDOW_SAMPLES,
    REASON_INVALID_TIMESTAMP,
    REASON_MISSING_PLAYER_OBSERVATION,
    REASON_MISSING_POSITION,
    REASON_NON_CHRONOLOGICAL_TIMESTAMP,
    REASON_OK,
    REASON_PERIOD_BOUNDARY,
    REASON_PERIOD_REGRESSION,
    REASON_POST_SPIKE_ABSTENTION,
    REASON_TIME_GAP,
    PositionSample,
    QualityConfig,
    evaluate_world_prefix,
)

ELIGIBILITY_LEDGER_SCHEMA_VERSION = "rton.empirical_prep.eligibility.v1"
ELIGIBILITY_POLICY_VERSION = "rton.eligibility.policy.v1"
SELECTION_SEED = 3504
MAX_GROUND_BALL_Z_M = Fraction(3, 10)  # 0.30 m
R_HOLD_MAX_M = Fraction(3, 2)  # 1.5 m
DELTA_AMBIG_M = Fraction(1, 2)  # 0.5 m
MIN_HOLD_PREFIX_FRAMES = 2


def freeze_mapping(value: Any) -> Any:
    """Recursively freeze dicts/lists into immutable MappingProxyType/tuples."""
    if isinstance(value, Mapping):
        return MappingProxyType({k: freeze_mapping(v) for k, v in value.items()})
    if isinstance(value, (list, tuple)):
        return tuple(freeze_mapping(v) for v in value)
    return value


def unfreeze_to_json_dict(value: Any) -> Any:
    """Recursively convert MappingProxyType/tuples into plain JSON-serializable dicts/lists."""
    if isinstance(value, Mapping):
        return {str(k): unfreeze_to_json_dict(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [unfreeze_to_json_dict(v) for v in value]
    return value


@dataclass(frozen=True)
class ContextDeclaration:
    """Explicit separation of observed context metadata vs caller-declared assumptions.

    Never silently upgrades unknown context into ``strict_context_confirmed``.
    """

    attack_direction_status: str = "unknown"  # provider_documented | user_confirmed | unknown
    roster_membership_status: str = "unknown"  # provider_documented | unknown
    actual_active_count_confirmed: bool = False
    allow_conditional_stable_11v11_assumption: bool = True
    allow_conditional_direction_neutral: bool = True
    allow_conditional_ground_ball_assumption: bool = False
    allow_conditional_active_ball_assumption: bool = False
    hypothetical_holder_note: str = (
        "Causal prefix proximity only; authoritative possession absent in tracking."
    )


def compute_seed3504_rank_hash(
    *,
    match_id: str,
    period: int,
    source_frame_id: int,
    seed: int = SELECTION_SEED,
) -> Tuple[str, str]:
    """Return ``(hash_input, sha256_hex)`` for deterministic outcome-blind ranking."""
    hash_input = f"{seed}|{match_id}|{period}|{source_frame_id}"
    digest = hashlib.sha256(hash_input.encode("utf-8")).hexdigest()
    return hash_input, digest


def snap_candidate_grid_causal(
    index_entries: Sequence[Any],
    *,
    period: int,
    anchor_stride_s: Fraction = Fraction(5, 1),
    anchor_tolerance_s: Fraction = Fraction(1, 25),
) -> List[Dict[str, Any]]:
    """Snap nominal 5.0 s grid points forward causally within 0.04 s without reading events or future targets."""
    period_refs = sorted(
        (e for e in index_entries if e.period == period),
        key=lambda e: (e.t_s, e.source_frame_id),
    )
    if not period_refs:
        return []
    p_start = period_refs[0].t_s
    p_end = period_refs[-1].t_s
    candidates: List[Dict[str, Any]] = []
    step = 0
    cursor = 0
    while True:
        t_nom = p_start + step * anchor_stride_s
        if t_nom > p_end:
            break
        while cursor < len(period_refs) and period_refs[cursor].t_s < t_nom:
            cursor += 1
        if cursor < len(period_refs):
            cand = period_refs[cursor]
            delta = cand.t_s - t_nom
            if Fraction(0, 1) <= delta <= anchor_tolerance_s:
                candidates.append(
                    {
                        "period": period,
                        "nominal_step": step,
                        "nominal_time_s": t_nom,
                        "anchor_found": True,
                        "anchor_source_frame_id": cand.source_frame_id,
                        "anchor_timestamp_s": cand.t_s,
                        "anchor_snap_delta_s": delta,
                    }
                )
            else:
                candidates.append(
                    {
                        "period": period,
                        "nominal_step": step,
                        "nominal_time_s": t_nom,
                        "anchor_found": False,
                        "anchor_source_frame_id": None,
                        "anchor_timestamp_s": None,
                        "anchor_snap_delta_s": None,
                    }
                )
        else:
            candidates.append(
                {
                    "period": period,
                    "nominal_step": step,
                    "nominal_time_s": t_nom,
                    "anchor_found": False,
                    "anchor_source_frame_id": None,
                    "anchor_timestamp_s": None,
                    "anchor_snap_delta_s": None,
                }
            )
        step += 1
    return candidates


def _exact_margin_at_least(d1_sq: Fraction, d2_sq: Fraction, delta: Fraction) -> bool:
    """Exact rational test for ``sqrt(d2_sq) - sqrt(d1_sq) >= delta`` without float rounding."""
    if d2_sq < d1_sq:
        return False
    delta_sq = delta * delta
    rhs = d2_sq - d1_sq - delta_sq
    if rhs < 0:
        return False
    return rhs * rhs >= 4 * delta_sq * d1_sq


def evaluate_hypothetical_holder_prefix(
    frames: Sequence[WindowFrame],
    active_roster: Mapping[str, str],
    *,
    r_hold_max_m: Fraction = R_HOLD_MAX_M,
    delta_ambig_m: Fraction = DELTA_AMBIG_M,
    min_hold_prefix_frames: int = MIN_HOLD_PREFIX_FRAMES,
) -> Dict[str, Any]:
    """Compute causal prefix-proximal hypothetical holder evidence strictly from ``frames <= cutoff``.

    Uses exact rational squared distances and deterministic lexicographic ``player_id`` tie-breaks.
    Never reads events or future frames.
    """
    if not frames:
        return {
            "evidence_code": "HOLDER_BALL_MISSING",
            "candidate_player_id": None,
            "candidate_team_id": None,
            "distance_to_ball_m": None,
            "margin_to_second_m": None,
            "prefix_proximal_frames": 0,
            "assumption_status": "no_holder_evidence",
            "leakage_free": True,
            "exact_distance_sq_m2": None,
        }

    anchor = frames[-1]
    if not anchor.ball.observed or anchor.ball.conflict or anchor.ball.x_m is None or anchor.ball.y_m is None:
        return {
            "evidence_code": "HOLDER_BALL_MISSING",
            "candidate_player_id": None,
            "candidate_team_id": None,
            "distance_to_ball_m": None,
            "margin_to_second_m": None,
            "prefix_proximal_frames": 0,
            "assumption_status": "no_holder_evidence",
            "leakage_free": True,
            "exact_distance_sq_m2": None,
        }

    bx, by = anchor.ball.x_m, anchor.ball.y_m
    dists: List[Tuple[Fraction, str]] = []
    for pid in sorted(active_roster.keys()):
        pobs = anchor.players.get(pid)
        if pobs is not None and pobs.observed and pobs.x_m is not None and pobs.y_m is not None:
            dx = pobs.x_m - bx
            dy = pobs.y_m - by
            dists.append((dx * dx + dy * dy, pid))

    if not dists:
        return {
            "evidence_code": "HOLDER_NO_EVIDENCE_FREE_BALL",
            "candidate_player_id": None,
            "candidate_team_id": None,
            "distance_to_ball_m": None,
            "margin_to_second_m": None,
            "prefix_proximal_frames": 0,
            "assumption_status": "no_holder_evidence",
            "leakage_free": True,
            "exact_distance_sq_m2": None,
        }

    # Exact deterministic ordering by (distance_sq, player_id)
    dists.sort(key=lambda item: (item[0], item[1]))
    d1_sq, cand_pid = dists[0]
    d1_float = math.sqrt(float(d1_sq))
    r_hold_sq = r_hold_max_m * r_hold_max_m

    if len(dists) >= 2:
        d2_sq, _ = dists[1]
        d2_float = math.sqrt(float(d2_sq))
        margin_float: Optional[float] = max(0.0, d2_float - d1_float)
        margin_clear = _exact_margin_at_least(d1_sq, d2_sq, delta_ambig_m)
    else:
        d2_sq = None
        margin_float = None
        margin_clear = True

    if d1_sq > r_hold_sq:
        return {
            "evidence_code": "HOLDER_NO_EVIDENCE_FREE_BALL",
            "candidate_player_id": None,
            "candidate_team_id": None,
            "distance_to_ball_m": d1_float,
            "margin_to_second_m": margin_float,
            "prefix_proximal_frames": 0,
            "assumption_status": "no_holder_evidence",
            "leakage_free": True,
            "exact_distance_sq_m2": format_canonical_rational(d1_sq),
        }

    # Count consecutive trailing frames where cand_pid is within r_hold_max_m of ball
    prox_frames = 0
    for fr in reversed(frames):
        if not fr.ball.observed or fr.ball.conflict or fr.ball.x_m is None or fr.ball.y_m is None:
            break
        pobs = fr.players.get(cand_pid)
        if pobs is None or not pobs.observed or pobs.x_m is None or pobs.y_m is None:
            break
        dx = pobs.x_m - fr.ball.x_m
        dy = pobs.y_m - fr.ball.y_m
        if dx * dx + dy * dy <= r_hold_sq:
            prox_frames += 1
        else:
            break

    if not margin_clear:
        return {
            "evidence_code": "HOLDER_AMBIGUOUS_CONTESTED",
            "candidate_player_id": None,
            "candidate_team_id": None,
            "distance_to_ball_m": d1_float,
            "margin_to_second_m": margin_float,
            "prefix_proximal_frames": prox_frames,
            "assumption_status": "no_holder_evidence",
            "leakage_free": True,
            "exact_distance_sq_m2": format_canonical_rational(d1_sq),
        }

    if prox_frames < min_hold_prefix_frames:
        return {
            "evidence_code": "HOLDER_NO_EVIDENCE_FREE_BALL",
            "candidate_player_id": None,
            "candidate_team_id": None,
            "distance_to_ball_m": d1_float,
            "margin_to_second_m": margin_float,
            "prefix_proximal_frames": prox_frames,
            "assumption_status": "no_holder_evidence",
            "leakage_free": True,
            "exact_distance_sq_m2": format_canonical_rational(d1_sq),
        }

    return {
        "evidence_code": "HOLDER_PROXIMAL_PREFIX_EVIDENCE",
        "candidate_player_id": cand_pid,
        "candidate_team_id": active_roster[cand_pid],
        "distance_to_ball_m": d1_float,
        "margin_to_second_m": margin_float,
        "prefix_proximal_frames": prox_frames,
        "assumption_status": "authoritative_control_absent_hypothetical_only",
        "leakage_free": True,
        "exact_distance_sq_m2": format_canonical_rational(d1_sq),
    }


def _append_unique(items: List[str], code: str) -> None:
    if code not in items:
        items.append(code)


def _map_kinematics_reason(reason: str) -> Optional[str]:
    mapping = {
        REASON_GROSS_STEP_ABSTENTION: "KINEMATICS_GROSS_STEP_EXCEEDED",
        REASON_POST_SPIKE_ABSTENTION: "KINEMATICS_POST_SPIKE_ABSTENTION",
        REASON_ESTIMATED_SPEED_EXCEEDS_GATE: "KINEMATICS_SPEED_GATE_EXCEEDED",
        REASON_TIME_GAP: "PREFIX_TIME_GAP",
        REASON_INSUFFICIENT_WINDOW_SAMPLES: "PREFIX_INSUFFICIENT_SAMPLES",
        REASON_INVALID_TIMESTAMP: "PREFIX_NON_CHRONOLOGICAL_OR_INVALID_TS",
        REASON_NON_CHRONOLOGICAL_TIMESTAMP: "PREFIX_NON_CHRONOLOGICAL_OR_INVALID_TS",
        REASON_PERIOD_REGRESSION: "PREFIX_NON_CHRONOLOGICAL_OR_INVALID_TS",
        REASON_DT_BELOW_MIN: "PREFIX_NON_CHRONOLOGICAL_OR_INVALID_TS",
        REASON_PERIOD_BOUNDARY: "PREFIX_PERIOD_TRUNCATED",
        REASON_MISSING_POSITION: "PREFIX_MISSING_PLAYER_OBSERVATION",
        REASON_MISSING_PLAYER_OBSERVATION: "PREFIX_MISSING_PLAYER_OBSERVATION",
    }
    return mapping.get(reason)


def evaluate_prefix_window_eligibility(
    window_slice: BoundedWindowSlice,
    *,
    nominal_step: int = 0,
    nominal_time_s: Optional[Fraction] = None,
    context_decl: ContextDeclaration = ContextDeclaration(),
    quality_config: QualityConfig = QualityConfig(),
) -> Dict[str, Any]:
    """Evaluate causal online eligibility, cohort routing, and build ``rton.empirical.prefix.v1`` handoff."""
    if window_slice.caller_role != "online_eligibility":
        raise FutureLeakageError(
            "FUTURE_INPUT_DETECTED",
            "Online eligibility cannot evaluate a non-online BoundedWindowSlice.",
        )

    frames = window_slice.frames
    roster_map = {p.player_id: p.team_id for p in window_slice.roster}
    prov = window_slice.provenance
    reason_codes: List[str] = []

    if not frames:
        _append_unique(reason_codes, "MISSING_ANCHOR_WITHIN_TOLERANCE")
        _append_unique(reason_codes, "PREFIX_INSUFFICIENT_SAMPLES")
        return _assemble_evaluation_bundle(
            window_slice=window_slice,
            nominal_step=nominal_step,
            nominal_time_s=nominal_time_s,
            anchor_frame=None,
            active_roster={},
            online_eligible=False,
            eligibility_status="EXCLUDED",
            cohort="excluded_ineligible",
            conditional_tier="none",
            context_state=_empty_context_state(prov, context_decl),
            holder_evidence=evaluate_hypothetical_holder_prefix((), {}),
            prefix_quality=_empty_prefix_quality(),
            reason_codes=reason_codes,
            observed_evidence={"frames_present": 0},
            explicit_assumptions=_assumptions_dict(context_decl),
        )

    anchor = frames[-1]
    nom_t = nominal_time_s if nominal_time_s is not None else anchor.timestamp_s

    # 1. Roster stability & no-silent-drop inspection across ALL prefix frames
    frame_home_counts: List[int] = []
    frame_away_counts: List[int] = []
    observed_sets: List[frozenset[str]] = []
    unknown_ids_seen = False

    for fr in frames:
        obs_home = 0
        obs_away = 0
        obs_pids: set[str] = set()
        for pid, pobs in fr.players.items():
            if pid not in roster_map:
                unknown_ids_seen = True
                continue
            if pobs.observed:
                obs_pids.add(pid)
                if roster_map[pid] == "home":
                    obs_home += 1
                elif roster_map[pid] == "away":
                    obs_away += 1
        frame_home_counts.append(obs_home)
        frame_away_counts.append(obs_away)
        observed_sets.append(frozenset(obs_pids))

    anchor_home = frame_home_counts[-1]
    anchor_away = frame_away_counts[-1]
    all_sets_equal = len(set(observed_sets)) == 1
    exact_11v11_every_frame = all(h == 11 and a == 11 for h, a in zip(frame_home_counts, frame_away_counts))
    any_over_11 = unknown_ids_seen or any(h > 11 or a > 11 for h, a in zip(frame_home_counts, frame_away_counts))
    any_under_11 = any(h < 11 or a < 11 for h, a in zip(frame_home_counts, frame_away_counts))

    substitution_or_overlap_flag = bool(any_over_11 or not all_sets_equal)
    prefix_identity_stable = bool(all_sets_equal and exact_11v11_every_frame and not unknown_ids_seen)

    if any_over_11 or (not all_sets_equal and not any_under_11):
        _append_unique(reason_codes, "ROSTER_IDENTITY_UNSTABLE_OVERLAP")
    if any_under_11:
        _append_unique(reason_codes, "INCOMPLETE_ROSTER_NO_SILENT_DROP")
        _append_unique(reason_codes, "PREFIX_MISSING_PLAYER_OBSERVATION")

    # Authoritative on_pitch check if provider_documented
    if context_decl.roster_membership_status == "provider_documented":
        on_pitch_ok = context_decl.actual_active_count_confirmed and prefix_identity_stable
        if prefix_identity_stable:
            active_pids = observed_sets[-1]
            for fr in frames:
                for pid in active_pids:
                    if fr.players[pid].on_pitch is not True:
                        on_pitch_ok = False
        if not on_pitch_ok:
            _append_unique(reason_codes, "ROSTER_MEMBERSHIP_UNKNOWN")
        on_pitch_provenance = "provider_documented_active_set" if on_pitch_ok else "unresolved"
        actual_active_confirmed = bool(on_pitch_ok)
    else:
        _append_unique(reason_codes, "ROSTER_MEMBERSHIP_UNKNOWN")
        actual_active_confirmed = False
        on_pitch_provenance = (
            "unknown_assumed_from_stable_observed_22_prefix"
            if (prefix_identity_stable and context_decl.allow_conditional_stable_11v11_assumption)
            else "unresolved"
        )

    active_roster: Dict[str, str] = (
        {pid: roster_map[pid] for pid in sorted(observed_sets[-1])}
        if prefix_identity_stable
        else dict(roster_map)
    )

    # 2. Attack direction check
    if context_decl.attack_direction_status == "unknown":
        _append_unique(reason_codes, "ATTACK_DIRECTION_UNKNOWN")

    # 3. Ball XY / Z / in-play checks
    ball = anchor.ball
    ball_xy_valid = bool(ball.observed and not ball.conflict)
    if not ball_xy_valid:
        _append_unique(reason_codes, "BALL_POSITION_MISSING_OR_CONFLICT")

    if ball.in_play is True:
        ball_in_play_status = "active"
    elif ball.in_play is False:
        ball_in_play_status = "inactive"
        _append_unique(reason_codes, "BALL_INACTIVE")
    else:
        ball_in_play_status = "unknown"
        _append_unique(reason_codes, "BALL_IN_PLAY_UNKNOWN")

    if ball.z_valid and ball.z_m is not None:
        if ball.z_m <= MAX_GROUND_BALL_Z_M:
            ball_z_status = "ground_confirmed"
        else:
            ball_z_status = "airborne_excluded"
            _append_unique(reason_codes, "BALL_AIRBORNE_ABOVE_MAX_Z")
        ball_z_float: Optional[float] = float(ball.z_m)
    else:
        ball_z_status = "unknown"
        ball_z_float = None
        _append_unique(reason_codes, "BALL_Z_UNKNOWN")

    # 4. Frozen kinematics prefix quality (using exact Fraction PositionSamples)
    eval_roster = active_roster if prefix_identity_stable else roster_map
    player_samples: Dict[str, List[PositionSample]] = {pid: [] for pid in sorted(eval_roster.keys())}
    for fr in frames:
        for pid in player_samples:
            obs = fr.players.get(pid)
            if obs is None:
                player_samples[pid].append(
                    PositionSample(timestamp_sec=fr.timestamp_s, x=None, y=None, period=fr.period, xy_valid=False)
                )
            else:
                player_samples[pid].append(
                    PositionSample(
                        timestamp_sec=fr.timestamp_s,
                        x=obs.x_m,
                        y=obs.y_m,
                        period=fr.period,
                        xy_valid=obs.observed,
                    )
                )

    kin_eval = evaluate_world_prefix(player_samples, roster=eval_roster, config=quality_config)
    if kin_eval.get("diagnostic_only") is not True or kin_eval.get("certified_trajectory") is not False:
        raise RuntimeError("Frozen kinematics diagnostic boundary violated")

    max_speed = 0.0
    gross_step_flagged = False
    kin_window_samples = 0
    quality_reason_codes: List[str] = []

    for pid, pf_list in kin_eval["players"].items():
        if not pf_list:
            continue
        last = pf_list[-1]
        kin_window_samples = max(kin_window_samples, int(last["theil_sen"]["sample_count"]))
        bd = last["backward_diff"]
        ts = last["theil_sen"]
        if bd["gross_step_flagged"] or any(f["backward_diff"]["gross_step_flagged"] for f in pf_list[-quality_config.nominal_samples :]):
            gross_step_flagged = True
        for diag_spd in (bd["speed_mps"], ts["speed_mps"]):
            if diag_spd is not None and diag_spd > max_speed:
                max_speed = float(diag_spd)
        for rc in last["reason_codes"]:
            if rc != REASON_OK:
                _append_unique(quality_reason_codes, rc)
                mapped = _map_kinematics_reason(rc)
                if mapped is not None:
                    _append_unique(reason_codes, mapped)

    for w_rc in kin_eval["reasons"]:
        if w_rc != REASON_OK:
            _append_unique(quality_reason_codes, w_rc)
            mapped = _map_kinematics_reason(w_rc)
            if mapped is not None:
                _append_unique(reason_codes, mapped)

    dts = [float(frames[i].timestamp_s - frames[i - 1].timestamp_s) for i in range(1, len(frames))]
    max_gap_observed = max(dts) if dts else 0.0
    if len(frames) < quality_config.min_samples:
        _append_unique(reason_codes, "PREFIX_INSUFFICIENT_SAMPLES")

    prefix_complete = bool(kin_eval["world_complete"] and prefix_identity_stable)
    prefix_quality_ok = bool(
        prefix_complete
        and kin_eval["world_quality_ok"]
        and len(frames) >= quality_config.min_samples
        and not gross_step_flagged
    )

    if not quality_reason_codes and prefix_quality_ok:
        quality_reason_codes.append("OK")

    # 5. Hypothetical holder evidence (causal prefix only)
    holder_ev = evaluate_hypothetical_holder_prefix(frames, active_roster)
    _append_unique(reason_codes, holder_ev["evidence_code"])

    # 6. Cohort routing (never silently promote conditional to strict)
    base_tracking_ok = bool(
        prefix_identity_stable
        and not substitution_or_overlap_flag
        and prefix_complete
        and prefix_quality_ok
        and ball_xy_valid
        and ball_in_play_status != "inactive"
        and ball_z_status != "airborne_excluded"
    )

    strict_ok = bool(
        base_tracking_ok
        and actual_active_confirmed
        and prov.pitch_status == "provider_documented"
        and context_decl.attack_direction_status in ("provider_documented", "user_confirmed")
        and ball_z_status == "ground_confirmed"
        and ball_in_play_status == "active"
    )

    idsse_partial_ok = bool(
        base_tracking_ok
        and not strict_ok
        and prov.pitch_status == "provider_documented"
        and ball_z_status == "ground_confirmed"
        and ball_in_play_status == "active"
        and (actual_active_confirmed or context_decl.allow_conditional_stable_11v11_assumption)
        and (
            context_decl.attack_direction_status in ("provider_documented", "user_confirmed")
            or context_decl.allow_conditional_direction_neutral
        )
    )

    metrica_assumed_ok = bool(
        base_tracking_ok
        and not strict_ok
        and not idsse_partial_ok
        and (actual_active_confirmed or context_decl.allow_conditional_stable_11v11_assumption)
        and (
            context_decl.attack_direction_status in ("provider_documented", "user_confirmed")
            or context_decl.allow_conditional_direction_neutral
        )
        and (ball_z_status == "ground_confirmed" or context_decl.allow_conditional_ground_ball_assumption)
        and (ball_in_play_status == "active" or context_decl.allow_conditional_active_ball_assumption)
    )

    if strict_ok:
        online_eligible = True
        eligibility_status = "ELIGIBLE"
        cohort = "strict_context_confirmed"
        conditional_tier = "none"
        final_reasons = ["ELIGIBLE_STRICT_CONTEXT_CONFIRMED", holder_ev["evidence_code"], "HORIZON_NOT_EVALUATED_ONLINE"]
    elif idsse_partial_ok:
        online_eligible = True
        eligibility_status = "ELIGIBLE"
        cohort = "assumption_conditional_context_unknown"
        conditional_tier = "idsse_partial_context_grounded"
        final_reasons = ["ELIGIBLE_ASSUMPTION_CONDITIONAL_IDSSE_PARTIAL"]
        for r in reason_codes:
            _append_unique(final_reasons, r)
        _append_unique(final_reasons, "HORIZON_NOT_EVALUATED_ONLINE")
    elif metrica_assumed_ok:
        online_eligible = True
        eligibility_status = "ELIGIBLE"
        cohort = "assumption_conditional_context_unknown"
        conditional_tier = "metrica_full_context_assumed"
        final_reasons = ["ELIGIBLE_ASSUMPTION_CONDITIONAL_METRICA_ASSUMED"]
        for r in reason_codes:
            _append_unique(final_reasons, r)
        _append_unique(final_reasons, "HORIZON_NOT_EVALUATED_ONLINE")
    else:
        online_eligible = False
        eligibility_status = "EXCLUDED"
        cohort = "excluded_ineligible"
        conditional_tier = "none"
        final_reasons = list(reason_codes) if reason_codes else ["INCOMPLETE_ROSTER_NO_SILENT_DROP"]

    context_state = {
        "pitch_status": prov.pitch_status,
        "pitch_dimensions_m": [float(prov.pitch_dimensions_m[0]), float(prov.pitch_dimensions_m[1])],
        "attack_direction_status": context_decl.attack_direction_status,
        "roster_membership_status": context_decl.roster_membership_status,
        "on_pitch_provenance": on_pitch_provenance,
        "visible_home_count": anchor_home,
        "visible_away_count": anchor_away,
        "actual_active_count_confirmed": actual_active_confirmed,
        "prefix_identity_stable": prefix_identity_stable,
        "substitution_or_overlap_flag": substitution_or_overlap_flag,
        "ball_xy_valid": ball_xy_valid,
        "ball_z_status": ball_z_status,
        "ball_z_m": ball_z_float,
        "ball_in_play_status": ball_in_play_status,
    }
    prefix_quality = {
        "diagnostic_only": True,
        "certified_trajectory": False,
        "prefix_complete": prefix_complete,
        "prefix_quality_ok": prefix_quality_ok,
        "prefix_frame_count": len(frames),
        "prefix_start_timestamp_s": float(frames[0].timestamp_s),
        "prefix_max_gap_s": max_gap_observed,
        "kinematics_window_samples": kin_window_samples,
        "max_observed_speed_mps": max_speed,
        "gross_step_flagged": gross_step_flagged,
        "silent_opponent_drop_occurred": False,
        "quality_reason_codes": quality_reason_codes,
    }
    observed_evidence = {
        "source_kind": "synthetic_fixture",
        "pitch_status": prov.pitch_status,
        "ball_xy_valid": ball_xy_valid,
        "ball_z_status": ball_z_status,
        "ball_z_m_rational": format_canonical_rational(ball.z_m) if (ball.z_valid and ball.z_m is not None) else None,
        "ball_in_play_status": ball_in_play_status,
        "visible_home_count": anchor_home,
        "visible_away_count": anchor_away,
        "prefix_identity_stable": prefix_identity_stable,
        "kinematics_api_version": QUALITY_API_VERSION,
        "kinematics_diagnostic_only": True,
        "kinematics_certified_trajectory": False,
    }
    explicit_assumptions = _assumptions_dict(
        context_decl,
        conditional_tier=conditional_tier,
        cohort=cohort,
        holder_ev=holder_ev,
    )

    return _assemble_evaluation_bundle(
        window_slice=window_slice,
        nominal_step=nominal_step,
        nominal_time_s=nom_t,
        anchor_frame=anchor,
        active_roster=active_roster,
        online_eligible=online_eligible,
        eligibility_status=eligibility_status,
        cohort=cohort,
        conditional_tier=conditional_tier,
        context_state=context_state,
        holder_evidence=holder_ev,
        prefix_quality=prefix_quality,
        reason_codes=final_reasons,
        observed_evidence=observed_evidence,
        explicit_assumptions=explicit_assumptions,
    )


def _assumptions_dict(
    context_decl: ContextDeclaration,
    *,
    conditional_tier: str = "none",
    cohort: str = "excluded_ineligible",
    holder_ev: Optional[Mapping[str, Any]] = None,
) -> Dict[str, Any]:
    return {
        "assumption_conditional": cohort == "assumption_conditional_context_unknown",
        "conditional_tier": conditional_tier,
        "assumed_stable_11v11_from_prefix": (
            context_decl.roster_membership_status == "unknown"
            and cohort == "assumption_conditional_context_unknown"
        ),
        "direction_neutral_euclidean": context_decl.attack_direction_status == "unknown",
        "assumed_ground_ball": bool(
            cohort == "assumption_conditional_context_unknown"
            and conditional_tier == "metrica_full_context_assumed"
        ),
        "assumed_active_ball": bool(
            cohort == "assumption_conditional_context_unknown"
            and conditional_tier == "metrica_full_context_assumed"
        ),
        "hypothetical_holder_rule": context_decl.hypothetical_holder_note,
        "holder_assumption_status": (
            holder_ev.get("assumption_status") if holder_ev is not None else "no_holder_evidence"
        ),
    }


def _empty_context_state(prov: Any, context_decl: ContextDeclaration) -> Dict[str, Any]:
    return {
        "pitch_status": prov.pitch_status,
        "pitch_dimensions_m": [float(prov.pitch_dimensions_m[0]), float(prov.pitch_dimensions_m[1])],
        "attack_direction_status": context_decl.attack_direction_status,
        "roster_membership_status": context_decl.roster_membership_status,
        "on_pitch_provenance": "unresolved",
        "visible_home_count": 0,
        "visible_away_count": 0,
        "actual_active_count_confirmed": False,
        "prefix_identity_stable": False,
        "substitution_or_overlap_flag": False,
        "ball_xy_valid": False,
        "ball_z_status": "unknown",
        "ball_z_m": None,
        "ball_in_play_status": "unknown",
    }


def _empty_prefix_quality() -> Dict[str, Any]:
    return {
        "diagnostic_only": True,
        "certified_trajectory": False,
        "prefix_complete": False,
        "prefix_quality_ok": False,
        "prefix_frame_count": 0,
        "prefix_start_timestamp_s": None,
        "prefix_max_gap_s": None,
        "kinematics_window_samples": 0,
        "max_observed_speed_mps": None,
        "gross_step_flagged": False,
        "silent_opponent_drop_occurred": False,
        "quality_reason_codes": ["PREFIX_INSUFFICIENT_SAMPLES"],
    }


def _assemble_evaluation_bundle(
    *,
    window_slice: BoundedWindowSlice,
    nominal_step: int,
    nominal_time_s: Optional[Fraction],
    anchor_frame: Optional[WindowFrame],
    active_roster: Mapping[str, str],
    online_eligible: bool,
    eligibility_status: str,
    cohort: str,
    conditional_tier: str,
    context_state: Dict[str, Any],
    holder_evidence: Dict[str, Any],
    prefix_quality: Dict[str, Any],
    reason_codes: List[str],
    observed_evidence: Dict[str, Any],
    explicit_assumptions: Dict[str, Any],
) -> Dict[str, Any]:
    prov = window_slice.provenance
    p_int = window_slice.cutoff.period
    fid_int = anchor_frame.source_frame_id if anchor_frame is not None else window_slice.cutoff.max_source_frame_id
    t_q = anchor_frame.timestamp_s if anchor_frame is not None else window_slice.cutoff.max_timestamp_s
    nom_t_q = nominal_time_s if nominal_time_s is not None else t_q
    snap_delta_q = max(Fraction(0, 1), t_q - nom_t_q)

    hash_input, rank_sha = compute_seed3504_rank_hash(
        match_id=prov.match_id,
        period=p_int,
        source_frame_id=fid_int,
    )

    holder_ledger_ev = {
        "evidence_code": holder_evidence["evidence_code"],
        "candidate_player_id": holder_evidence["candidate_player_id"],
        "candidate_team_id": holder_evidence["candidate_team_id"],
        "distance_to_ball_m": holder_evidence["distance_to_ball_m"],
        "margin_to_second_m": holder_evidence["margin_to_second_m"],
        "prefix_proximal_frames": holder_evidence["prefix_proximal_frames"],
        "assumption_status": holder_evidence["assumption_status"],
        "leakage_free": True,
    }

    ledger_record = {
        "schema_version": ELIGIBILITY_LEDGER_SCHEMA_VERSION,
        "match_id": prov.match_id,
        "provider": prov.provider,
        "match_fingerprint_sha256": prov.match_fingerprint_sha256,
        "period": p_int,
        "nominal_step": nominal_step,
        "nominal_time_s": float(nom_t_q),
        "anchor_found": anchor_frame is not None,
        "anchor_source_frame_id": anchor_frame.source_frame_id if anchor_frame is not None else None,
        "anchor_timestamp_s": float(anchor_frame.timestamp_s) if anchor_frame is not None else None,
        "anchor_snap_delta_s": float(snap_delta_q) if anchor_frame is not None else None,
        "prefix_cutoff_timestamp_s": float(window_slice.cutoff.max_timestamp_s),
        "future_information_used_for_eligibility": False,
        "context": context_state,
        "holder_evidence": holder_ledger_ev,
        "prefix_quality": prefix_quality,
        "online_eligible": online_eligible,
        "cohort_assignment": cohort,
        "conditional_tier": conditional_tier,
        "reason_codes": list(reason_codes),
        "selection_seed": SELECTION_SEED,
        "selection_hash_input": hash_input if online_eligible else None,
        "selection_rank_sha256": rank_sha if online_eligible else None,
        "cohort_rank": None,
        "selection_role": "unselected_eligible" if online_eligible else "excluded",
        "horizon_check_stage": "not_evaluated_online",
        "horizon_availability": None,
    }

    handoff_dict = {
        "schema_version": PREFIX_HANDOFF_SCHEMA_VERSION,
        "source_kind": "synthetic_fixture",
        "match_id": prov.match_id,
        "period": str(p_int),
        "source_frame_id": str(fid_int),
        "cutoff_s": format_canonical_rational(window_slice.cutoff.max_timestamp_s),
        "roster": dict(active_roster),
        "holder_id": holder_evidence["candidate_player_id"] if online_eligible else None,
        "cohort": cohort,
        "eligibility": eligibility_status,
        "context": {
            "conditional_tier": conditional_tier,
            "observed_evidence": observed_evidence,
            "explicit_assumptions": explicit_assumptions,
            "holder_evidence": holder_evidence,
            "prefix_quality": prefix_quality,
            "state": context_state,
        },
        "frames": [
            {
                "source_frame_id": str(fr.source_frame_id),
                "period": str(fr.period),
                "t_s": format_canonical_rational(fr.timestamp_s),
                "players": {
                    pid: fr.players[pid].to_exact_dict()
                    for pid in (sorted(active_roster.keys()) if active_roster else sorted(fr.players.keys()))
                    if pid in fr.players
                },
                "ball": fr.ball.to_exact_dict(),
            }
            for fr in window_slice.frames
        ],
        "source_provenance": {
            "source_kind": "synthetic_fixture",
            "contract_version": prov.contract_version,
            "provider": prov.provider,
            "match_fingerprint_sha256": prov.match_fingerprint_sha256,
            "raw_sha256": [[n, h] for n, h in prov.raw_sha256],
            "official_checksum_verified": prov.official_checksum_verified,
            "license_status": prov.license_status,
            "pitch_status": prov.pitch_status,
            "read_backend": prov.read_backend,
            "io_bounds": window_slice.io_bounds.to_extended_dict(),
            "observation_encoding_is_physical_truth": False,
            "future_information_used": False,
            "events_exposed": False,
        },
        "reason_codes": list(reason_codes),
    }

    validate_prefix_handoff_payload(handoff_dict)
    return {
        "ledger_record": ledger_record,
        "prefix_handoff": freeze_mapping(handoff_dict),
    }


def build_blocked_prefix_handoff(
    *,
    match_id: str,
    period: int,
    source_frame_id: int,
    cutoff_s: Union[int, str, Fraction],
    reason_codes: Sequence[str],
    detail: str,
) -> MappingProxyType:
    """Build an immutable ``rton.empirical.prefix.v1`` BLOCKED handoff when backend/access is blocked."""
    cutoff_q = parse_exact_rational(cutoff_s, name="cutoff_s")
    payload = {
        "schema_version": PREFIX_HANDOFF_SCHEMA_VERSION,
        "source_kind": "synthetic_fixture",
        "match_id": match_id,
        "period": str(period),
        "source_frame_id": str(source_frame_id),
        "cutoff_s": format_canonical_rational(cutoff_q),
        "roster": {},
        "holder_id": None,
        "cohort": "excluded_ineligible",
        "eligibility": "BLOCKED",
        "context": {
            "conditional_tier": "none",
            "observed_evidence": {"blocked": True, "detail": detail},
            "explicit_assumptions": {"real_data_execution_authorized": False},
        },
        "frames": [],
        "source_provenance": {
            "source_kind": "synthetic_fixture",
            "blocked": True,
            "future_information_used": False,
            "events_exposed": False,
        },
        "reason_codes": list(reason_codes),
    }
    validate_prefix_handoff_payload(payload)
    return freeze_mapping(payload)


def rank_and_build_eligibility_ledger(
    *,
    match_id: str,
    provider: str,
    match_fingerprint_sha256: str,
    official_checksum_verified: bool,
    license_status: str,
    records: Sequence[Mapping[str, Any]],
    anchor_stride_s: float = 5.0,
    anchor_tolerance_s: float = 0.04,
    prior_context_s: float = 0.28,
) -> Dict[str, Any]:
    """Deterministically rank eligible records via SHA256(3504|...) and freeze ledger/reserves."""
    copied = [dict(r) for r in records]

    # Deterministic order per (match_id, cohort_assignment)
    for cohort in ("strict_context_confirmed", "assumption_conditional_context_unknown"):
        eligible_group = [
            r
            for r in copied
            if r["online_eligible"] is True and r["cohort_assignment"] == cohort
        ]
        eligible_group.sort(
            key=lambda r: (
                str(r["selection_rank_sha256"]),
                int(r["period"]),
                int(r["anchor_source_frame_id"]),
            )
        )
        for rank_idx, rec in enumerate(eligible_group, start=1):
            rec["cohort_rank"] = rank_idx
            if rank_idx <= 10:
                rec["selection_role"] = "primary_top10"
            elif rank_idx <= 20:
                rec["selection_role"] = "reserve_frozen"
            else:
                rec["selection_role"] = "unselected_eligible"

    for rec in copied:
        if not rec["online_eligible"]:
            rec["cohort_rank"] = None
            rec["selection_role"] = "excluded"

    strict_count = sum(
        1 for r in copied if r["online_eligible"] and r["cohort_assignment"] == "strict_context_confirmed"
    )
    cond_count = sum(
        1
        for r in copied
        if r["online_eligible"] and r["cohort_assignment"] == "assumption_conditional_context_unknown"
    )
    excluded_count = sum(1 for r in copied if not r["online_eligible"])
    reserves_count = sum(1 for r in copied if r["selection_role"] == "reserve_frozen")

    ledger = {
        "schema_version": ELIGIBILITY_LEDGER_SCHEMA_VERSION,
        "header": {
            "schema_version": ELIGIBILITY_LEDGER_SCHEMA_VERSION,
            "policy_version": ELIGIBILITY_POLICY_VERSION,
            "match_id": match_id,
            "provider": provider,
            "match_fingerprint_sha256": match_fingerprint_sha256,
            "official_checksum_verified": official_checksum_verified,
            "license_status": license_status,
            "selection_seed": SELECTION_SEED,
            "ranking_formula": "SHA256(seed|match_id|period|source_frame_id)",
            "candidate_grid_policy": {
                "anchor_stride_s": anchor_stride_s,
                "anchor_tolerance_s": anchor_tolerance_s,
                "prior_context_s": prior_context_s,
                "kinematics_window_s": 0.28,
                "kinematics_min_samples": 5,
                "kinematics_nominal_samples": 8,
                "max_gap_s": 0.25,
                "gross_step_speed_mps": 15.0,
                "max_ground_ball_z_m": 0.3,
                "require_stable_observed_11v11": True,
            },
            "operational_ceilings": {
                "anchors_per_match": 10,
                "plans_per_anchor": 64,
                "worlds_per_anchor": 9,
                "horizons_count": 3,
                "horizons_s": [0.4, 1.0, 2.0],
                "max_pairs_per_method": 34560,
                "workers": 1,
                "max_ram_gib": 2.0,
                "max_seconds_per_anchor": 60.0,
                "max_total_minutes": 30.0,
                "ceilings_are_operational_not_success_thresholds": True,
            },
            "strict_cohort_count": strict_count,
            "strict_cohort_empty": strict_count == 0,
            "assumption_conditional_cohort_count": cond_count,
            "excluded_count": excluded_count,
            "reserves_frozen_count": reserves_count,
            "no_future_observation_for_eligibility": True,
        },
        "records": copied,
    }
    validate_eligibility_ledger_payload(ledger, allow_synthetic_match_id=True)
    return ledger


def evaluate_posthoc_horizon_availability(
    *,
    sealed_ledger_record: Mapping[str, Any],
    posthoc_slice: BoundedWindowSlice,
    horizons_s: Sequence[Fraction] = (Fraction(2, 5), Fraction(1, 1), Fraction(2, 1)),
    tolerance_s: Fraction = Fraction(1, 25),
) -> Dict[str, Any]:
    """Offline posthoc horizon check; never mutates ``online_eligible``, ``cohort_rank``, or ``selection_role``."""
    if posthoc_slice.caller_role != "offline_posthoc_eval":
        raise FutureLeakageError("FUTURE_INPUT_DETECTED", "Requires offline_posthoc_eval slice")
    if not sealed_ledger_record.get("online_eligible"):
        raise ValueError("Posthoc horizon availability applies to sealed online-eligible records")

    anchor_ts = parse_exact_rational(
        f"{sealed_ledger_record['anchor_source_frame_id']}/25"
        if False
        else str(posthoc_slice.frames[0].timestamp_s),
        name="anchor_ts",
    )
    anchor_frame = posthoc_slice.frames[0]
    anchor_roster = {
        pid
        for pid, pobs in anchor_frame.players.items()
        if pobs.observed
    }

    availability: Dict[str, Dict[str, Any]] = {}
    frames = posthoc_slice.frames
    for h_q in horizons_s:
        h_label = f"{float(h_q):.1f}s"
        step_offset = int(round(float(h_q) * 25))
        target_ts = anchor_frame.timestamp_s + h_q
        matches = [f for f in frames if abs(f.timestamp_s - target_ts) <= tolerance_s]

        # Check gap along path up to target
        gap_detected = False
        roster_missing = False
        valid_ball = True
        if not matches:
            period_truncated = True
            available = False
            actual_dt: Optional[float] = None
            rc = "HORIZON_PERIOD_TRUNCATED"
        else:
            target_frame = min(matches, key=lambda f: (abs(f.timestamp_s - target_ts), f.source_frame_id))
            actual_dt = float(target_frame.timestamp_s - anchor_frame.timestamp_s)
            period_truncated = False
            upto_target = [f for f in frames if f.timestamp_s <= target_frame.timestamp_s]
            for idx in range(1, len(upto_target)):
                if upto_target[idx].timestamp_s - upto_target[idx - 1].timestamp_s > Fraction(1, 4):
                    gap_detected = True
            for f in upto_target:
                for pid in anchor_roster:
                    if pid not in f.players or not f.players[pid].observed:
                        roster_missing = True
                if not f.ball.observed or f.ball.conflict:
                    valid_ball = False
            if gap_detected:
                available = False
                rc = "HORIZON_FUTURE_GAP"
            elif roster_missing:
                available = False
                rc = "HORIZON_FUTURE_MISSING_ROSTER"
            elif not valid_ball:
                available = False
                rc = "BALL_POSITION_MISSING_OR_CONFLICT"
            else:
                available = True
                rc = "HORIZON_AVAILABLE"

        availability[h_label] = {
            "available": available,
            "step_offset": step_offset,
            "actual_dt_s": actual_dt,
            "period_truncated": period_truncated,
            "future_gap_detected": gap_detected,
            "paired_complete_roster": not roster_missing,
            "paired_valid_ball": valid_ball,
            "reason_code": rc,
        }

    # Return fresh updated copy without mutating sealed online decision fields
    updated = dict(sealed_ledger_record)
    updated["horizon_check_stage"] = "offline_posthoc_checked"
    updated["horizon_availability"] = availability
    return updated
