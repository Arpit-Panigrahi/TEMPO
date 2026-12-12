"""Synthetic CV trajectory proposal and 9-world sensitivity builder (RTON-toy.1.1).

Consumes an R08-B ``rton.empirical.prefix.v1`` synthetic prefix handoff and a
positive canonical rational horizon ``horizon_s``, validates all structural,
causal, roster, holder, context, and frozen kinematics quality boundaries
fail-closed, extracts exact rational constant-velocity (CV) proposals via
signed ties-even lattice quantization, and emits an ``rton.empirical.world_bundle.v1``
JSON-safe mapping.

Epistemic boundaries:
- Synthetic fixtures only; real tracking sources return ``BLOCKED_EVALUATION``.
- CV trajectories are measurement-derived proposals (``proposal_origin =
  "prefix_measurement_derived"``, ``inferred_from_measurements = True``), NOT
  independently declared ground-truth paths and never passed off as
  ``inferred_from_measurements = False``.
- Quantization bounds are relative to the unquantized affine proposal only,
  not sensor error, estimator bias, or forecast uncertainty.
- All focal-team paths are fixed and shared across all 9 sensitivity worlds;
  only common opponent shifts (+/- 1/4 m position, +/- 1/4 m/s velocity) are
  applied to avoid the 1 cm focal-perturbation hold-equality collapse.
"""

from __future__ import annotations

import hashlib
import json
import math
import re
from fractions import Fraction
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

from v3.rton.empirical.eligibility.rationals import (
    format_canonical_rational,
    is_canonical_rational_str,
)
from v3.rton.kinematics.quality import (
    QUALITY_API_VERSION,
    PositionSample,
    QualityConfig,
    evaluate_world_prefix,
)

WORLD_BUNDLE_SCHEMA_VERSION = "rton.empirical.world_bundle.v1"
PREFIX_SCHEMA_VERSION = "rton.empirical.prefix.v1"
SPEC_VERSION = "measurement-scenario.0.1"

STATUS_READY = "PROPOSALS_READY"
STATUS_BLOCKED = "BLOCKED_EVALUATION"

# Toy configuration constants (RTON-toy.1.1 / measurement-scenario.0.1)
CONTACT_RADIUS = Fraction(1, 2)
CAPTURE_SPEED_LIMIT = Fraction(12, 1)
MIN_DWELL = Fraction(1, 5)
MAX_PAIR_CHECKS = 576  # 64 plans * 9 worlds

# Quantization and CV extraction grid constants
POS_GRID_M = Fraction(1, 100)
VEL_GRID_MPS = Fraction(1, 100)
TIME_GRID_S = Fraction(1, 20)
CV_LOOKBACK_TARGET_S = Fraction(1, 5)
CV_SAMPLE_TOLERANCE_S = Fraction(1, 25)
OPPONENT_SHIFT_POS_M = Fraction(1, 4)
OPPONENT_SHIFT_VEL_MPS = Fraction(1, 4)

_CANONICAL_STRICT_RE = re.compile(r"^(?:0|-?[1-9][0-9]*)/[1-9][0-9]*$", re.ASCII)
_FORBIDDEN_KEY_CHARS = frozenset(("|", "\n", "\r", "\x00"))
_FORBIDDEN_REAL_MATCH_IDS = frozenset({"DFL-MAT-J03WMX", "metrica_game_1"})
_FORBIDDEN_FUTURE_FIELDS = frozenset(
    {"events", "future_frames", "chosen_action", "shot_outcome", "ground_truth", "posthoc_horizon"}
)
_VALID_COHORTS = frozenset({"strict_context_confirmed", "assumption_conditional_context_unknown"})

# Ordered 9 sensitivity worlds: nominal, 4 opponent position shifts, 4 opponent velocity shifts
NINE_WORLD_SCHEDULE: Tuple[Tuple[str, Fraction, Fraction, Fraction, Fraction], ...] = (
    ("nominal", Fraction(0, 1), Fraction(0, 1), Fraction(0, 1), Fraction(0, 1)),
    ("pos_px", OPPONENT_SHIFT_POS_M, Fraction(0, 1), Fraction(0, 1), Fraction(0, 1)),
    ("pos_nx", -OPPONENT_SHIFT_POS_M, Fraction(0, 1), Fraction(0, 1), Fraction(0, 1)),
    ("pos_py", Fraction(0, 1), OPPONENT_SHIFT_POS_M, Fraction(0, 1), Fraction(0, 1)),
    ("pos_ny", Fraction(0, 1), -OPPONENT_SHIFT_POS_M, Fraction(0, 1), Fraction(0, 1)),
    ("vel_px", Fraction(0, 1), Fraction(0, 1), OPPONENT_SHIFT_VEL_MPS, Fraction(0, 1)),
    ("vel_nx", Fraction(0, 1), Fraction(0, 1), -OPPONENT_SHIFT_VEL_MPS, Fraction(0, 1)),
    ("vel_py", Fraction(0, 1), Fraction(0, 1), Fraction(0, 1), OPPONENT_SHIFT_VEL_MPS),
    ("vel_ny", Fraction(0, 1), Fraction(0, 1), Fraction(0, 1), -OPPONENT_SHIFT_VEL_MPS),
)


def parse_canonical_rational(value: Any, *, field_name: str = "value") -> Fraction:
    """Parse a strict canonical reduced rational string ``'n/d'`` (rejects floats, bools, ``-0/1``)."""
    if type(value) is not str:
        raise ValueError(f"{field_name}_MUST_BE_CANONICAL_STR")
    if not _CANONICAL_STRICT_RE.fullmatch(value) or not is_canonical_rational_str(value):
        raise ValueError(f"{field_name}_NONCANONICAL_RATIONAL")
    parsed = Fraction(value)
    if value != f"{parsed.numerator}/{parsed.denominator}":
        raise ValueError(f"{field_name}_NONCANONICAL_RATIONAL")
    return parsed


def round_ties_even(value: Fraction) -> int:
    """Round an exact ``Fraction`` to nearest integer with ties to even (including negative ties)."""
    if type(value) is not Fraction:
        raise TypeError(f"Expected Fraction, got {type(value).__name__}")
    quo, rem = divmod(value.numerator, value.denominator)
    twice_rem = 2 * rem
    if twice_rem < value.denominator:
        return quo
    if twice_rem > value.denominator:
        return quo + 1
    return quo if (quo % 2 == 0) else quo + 1


def quantize_lattice(value: Fraction, grid_step: Fraction) -> Fraction:
    """Compute ``Q_g(z) = g * round_ties_even(z / g)`` in pure exact ``Fraction`` arithmetic."""
    if type(value) is not Fraction or type(grid_step) is not Fraction:
        raise TypeError("value and grid_step must be Fraction")
    if grid_step <= 0:
        raise ValueError("grid_step must be > 0")
    return grid_step * round_ties_even(value / grid_step)


def encode_anchor_key(match_id: str, period: str, source_frame_id: str) -> str:
    """Encode ``match_id|period|source_frame_id`` unambiguously by rejecting delimiter/control chars."""
    for label, part in (("match_id", match_id), ("period", period), ("source_frame_id", source_frame_id)):
        if type(part) is not str or not part:
            raise ValueError(f"INVALID_{label.upper()}")
        if any(ch in _FORBIDDEN_KEY_CHARS for ch in part):
            raise ValueError(f"ANCHOR_KEY_DELIMITER_REJECTED:{label}")
    return f"{match_id}|{period}|{source_frame_id}"


def _normalize_for_json_digest(obj: Any) -> Any:
    """Normalize nested MappingProxyType/tuples to deterministic JSON-safe Python structures."""
    if obj is None or type(obj) in (bool, int, str):
        return obj
    if type(obj) is float:
        if not math.isfinite(obj):
            raise ValueError("NONFINITE_FLOAT_IN_PREFIX")
        return obj
    if isinstance(obj, Mapping):
        out: Dict[str, Any] = {}
        for k, v in obj.items():
            if type(k) is not str:
                raise ValueError("NON_STRING_KEY_IN_PREFIX")
            out[k] = _normalize_for_json_digest(v)
        return out
    if isinstance(obj, (list, tuple)):
        return [_normalize_for_json_digest(item) for item in obj]
    raise ValueError(f"UNSUPPORTED_TYPE_IN_PREFIX:{type(obj).__name__}")


def compute_prefix_digest(prefix: Mapping[str, Any]) -> str:
    """Compute permutation-invariant SHA-256 over normalized sorted canonical JSON."""
    normalized = _normalize_for_json_digest(prefix)
    canonical = json.dumps(normalized, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _append_unique(items: List[str], code: str) -> None:
    if code not in items:
        items.append(code)


def _blocked_result(
    reasons: Sequence[str],
    *,
    anchor_key: Optional[str] = None,
    horizon_str: Optional[str] = None,
    source_kind: Optional[Any] = None,
    prefix_digest: Optional[str] = None,
) -> Dict[str, Any]:
    """Build fail-closed ``BLOCKED_EVALUATION`` output with honest provenance and no proposal fields."""
    reason_list = list(reasons) if reasons else ["BLOCKED_EVALUATION"]
    if "BLOCKED_EVALUATION" not in reason_list:
        reason_list = ["BLOCKED_EVALUATION", *reason_list]
    return {
        "schema_version": WORLD_BUNDLE_SCHEMA_VERSION,
        "status": STATUS_BLOCKED,
        "reason_codes": reason_list,
        "anchor_key": anchor_key,
        "horizon_s": horizon_str,
        "worlds": [],
        "provenance": {
            "schema_version": WORLD_BUNDLE_SCHEMA_VERSION,
            "spec_version": SPEC_VERSION,
            "proposal_origin": "prefix_measurement_derived",
            "inferred_from_measurements": True,
            "measurement_exact": False,
            "quantization_only": True,
            "scenario_semantics": "hypothetical_assumption",
            "admission_review": "pending",
            "real_data_certified": False,
            "blocked": True,
            "source_kind": source_kind if type(source_kind) is str else None,
            "source_prefix_digest": prefix_digest,
        },
    }


def _validate_provenance_and_source(prefix: Mapping[str, Any], reasons: List[str]) -> bool:
    """Validate synthetic-only origin and absence of real-source or future/event flags."""
    if prefix.get("schema_version") != PREFIX_SCHEMA_VERSION:
        _append_unique(reasons, "UNSUPPORTED_SCHEMA_VERSION")

    source_kind = prefix.get("source_kind")
    if source_kind != "synthetic_fixture":
        _append_unique(reasons, "BLOCKED_REAL_OR_UNSUPPORTED_SOURCE")

    match_id = prefix.get("match_id")
    if type(match_id) is str and match_id in _FORBIDDEN_REAL_MATCH_IDS:
        _append_unique(reasons, "BLOCKED_REAL_MATCH_ID")

    for forbidden_key in sorted(_FORBIDDEN_FUTURE_FIELDS):
        if forbidden_key in prefix:
            _append_unique(reasons, f"FORBIDDEN_FUTURE_OR_EVENT_FIELD:{forbidden_key}")

    prov = prefix.get("source_provenance")
    if not isinstance(prov, Mapping):
        _append_unique(reasons, "MISSING_SOURCE_PROVENANCE")
    else:
        if "source_kind" in prov and prov.get("source_kind") != "synthetic_fixture":
            _append_unique(reasons, "BLOCKED_REAL_SOURCE_PROVENANCE")
        if prov.get("derived_from_real_match") is True:
            _append_unique(reasons, "BLOCKED_DERIVED_FROM_REAL_MATCH")
        if prov.get("blocked") is True:
            _append_unique(reasons, "UPSTREAM_SOURCE_PROVENANCE_BLOCKED")
        if prov.get("future_information_used") is not False:
            _append_unique(reasons, "FUTURE_INFORMATION_FLAG_INVALID")
        if prov.get("events_exposed") is not False:
            _append_unique(reasons, "EVENTS_EXPOSED_FLAG_INVALID")
        if "observation_encoding_is_physical_truth" in prov and prov.get("observation_encoding_is_physical_truth") is not False:
            _append_unique(reasons, "PHYSICAL_TRUTH_FLAG_INVALID")

    return len(reasons) == 0


def _validate_roster_and_holder(
    prefix: Mapping[str, Any], reasons: List[str]
) -> Tuple[Dict[str, str], Optional[str]]:
    """Validate non-empty exact two-team roster and explicit holder membership."""
    raw_roster = prefix.get("roster")
    if not isinstance(raw_roster, Mapping) or len(raw_roster) == 0:
        _append_unique(reasons, "MISSING_OR_EMPTY_ROSTER")
        return {}, None

    clean_roster: Dict[str, str] = {}
    teams = set()
    for pid in sorted(raw_roster.keys(), key=repr):
        tid = raw_roster[pid]
        if type(pid) is not str or not pid or type(tid) is not str or not tid:
            _append_unique(reasons, "INVALID_ROSTER_ENTRY")
            return {}, None
        clean_roster[pid] = tid
        teams.add(tid)

    if len(teams) != 2:
        _append_unique(reasons, "ROSTER_REQUIRES_EXACTLY_TWO_TEAMS")
        return {}, None

    holder_id = prefix.get("holder_id")
    if type(holder_id) is not str or not holder_id or holder_id not in clean_roster:
        _append_unique(reasons, "MISSING_OR_INVALID_HOLDER")
        return clean_roster, None

    return clean_roster, holder_id


def _validate_context_and_eligibility(
    prefix: Mapping[str, Any],
    roster: Mapping[str, str],
    holder_id: Optional[str],
    reasons: List[str],
) -> None:
    """Validate eligibility, cohort consistency, explicit context, and upstream quality flags."""
    eligibility = prefix.get("eligibility")
    cohort = prefix.get("cohort")
    if eligibility != "ELIGIBLE":
        _append_unique(reasons, f"PREFIX_NOT_ELIGIBLE:{eligibility!r}")
    if cohort not in _VALID_COHORTS:
        _append_unique(reasons, f"INVALID_COHORT:{cohort!r}")

    rc_list = prefix.get("reason_codes")
    if (
        not isinstance(rc_list, (list, tuple))
        or len(rc_list) == 0
        or any(type(r) is not str or not r for r in rc_list)
    ):
        _append_unique(reasons, "INVALID_PREFIX_REASON_CODES")

    ctx = prefix.get("context")
    if not isinstance(ctx, Mapping) or len(ctx) == 0:
        _append_unique(reasons, "MISSING_CONTEXT")
        return

    if ctx.get("real_source_blocked") is True or ctx.get("blocked") is True:
        _append_unique(reasons, "CONTEXT_BLOCKED")

    state_map = ctx.get("state") if "state" in ctx else ctx
    if not isinstance(state_map, Mapping):
        _append_unique(reasons, "INVALID_CONTEXT_STATE")
        return

    if state_map.get("pitch_status") != "provider_documented":
        _append_unique(reasons, "CONTEXT_PITCH_STATUS_UNSUPPORTED")
    if state_map.get("ball_in_play_status") != "active":
        _append_unique(reasons, "CONTEXT_BALL_NOT_ACTIVE")
    if state_map.get("ball_z_status") != "ground_confirmed":
        _append_unique(reasons, "CONTEXT_BALL_NOT_GROUND_CONFIRMED")

    if "state" in ctx:
        if state_map.get("ball_xy_valid") is not True:
            _append_unique(reasons, "CONTEXT_BALL_XY_INVALID")
        if state_map.get("prefix_identity_stable") is not True:
            _append_unique(reasons, "CONTEXT_IDENTITY_UNSTABLE")
        if state_map.get("substitution_or_overlap_flag") is not False:
            _append_unique(reasons, "CONTEXT_SUBSTITUTION_OR_OVERLAP")
        vis_h = state_map.get("visible_home_count")
        vis_a = state_map.get("visible_away_count")
        if type(vis_h) is int and type(vis_a) is int and roster:
            counts: Dict[str, int] = {}
            for tid in roster.values():
                counts[tid] = counts.get(tid, 0) + 1
            if "home" in counts and "away" in counts:
                if counts["home"] != vis_h or counts["away"] != vis_a:
                    _append_unique(reasons, "CONTEXT_ROSTER_COUNT_MISMATCH")

    roster_status = state_map.get("roster_membership_status")
    dir_status = state_map.get("attack_direction_status")
    if cohort == "strict_context_confirmed":
        if roster_status != "provider_documented":
            _append_unique(reasons, "STRICT_COHORT_REQUIRES_PROVIDER_ROSTER")
        if dir_status not in ("provider_documented", "user_confirmed"):
            _append_unique(reasons, "STRICT_COHORT_REQUIRES_CONFIRMED_DIRECTION")
    elif cohort == "assumption_conditional_context_unknown":
        exp_assump = ctx.get("explicit_assumptions")
        cond_flag = ctx.get("assumption_conditional") is True or (
            isinstance(exp_assump, Mapping) and exp_assump.get("assumption_conditional") is True
        )
        if not cond_flag:
            _append_unique(reasons, "CONDITIONAL_COHORT_MISSING_ASSUMPTION_FLAG")
        if roster_status not in ("unknown", "provider_documented"):
            _append_unique(reasons, "INVALID_ROSTER_MEMBERSHIP_STATUS")
        if dir_status not in ("unknown", "provider_documented", "user_confirmed"):
            _append_unique(reasons, "INVALID_ATTACK_DIRECTION_STATUS")

    if "prefix_quality" in ctx:
        pq = ctx.get("prefix_quality")
        if not isinstance(pq, Mapping):
            _append_unique(reasons, "INVALID_PREFIX_QUALITY")
        else:
            if pq.get("diagnostic_only") is not True or pq.get("certified_trajectory") is not False:
                _append_unique(reasons, "PREFIX_QUALITY_DIAGNOSTIC_BOUNDARY_INVALID")
            if pq.get("prefix_complete") is not True:
                _append_unique(reasons, "UPSTREAM_PREFIX_INCOMPLETE")
            if pq.get("prefix_quality_ok") is not True:
                _append_unique(reasons, "UPSTREAM_PREFIX_QUALITY_NOT_OK")
            if pq.get("gross_step_flagged") is not False:
                _append_unique(reasons, "UPSTREAM_GROSS_STEP_FLAGGED")
            if pq.get("silent_opponent_drop_occurred") is not False:
                _append_unique(reasons, "UPSTREAM_SILENT_OPPONENT_DROP")

    if "holder_evidence" in ctx:
        hev = ctx.get("holder_evidence")
        if not isinstance(hev, Mapping):
            _append_unique(reasons, "INVALID_HOLDER_EVIDENCE")
        else:
            if holder_id is not None and hev.get("candidate_player_id") != holder_id:
                _append_unique(reasons, "HOLDER_EVIDENCE_PLAYER_MISMATCH")
            if holder_id is not None and holder_id in roster and hev.get("candidate_team_id") != roster[holder_id]:
                _append_unique(reasons, "HOLDER_EVIDENCE_TEAM_MISMATCH")
            if hev.get("leakage_free") is not True:
                _append_unique(reasons, "HOLDER_EVIDENCE_LEAKAGE_FLAG_INVALID")
            if hev.get("assumption_status") == "no_holder_evidence":
                _append_unique(reasons, "HOLDER_EVIDENCE_ABSENT")
    else:
        has = ctx.get("holder_assumption_status")
        if type(has) is not str or not has or has == "no_holder_evidence":
            _append_unique(reasons, "MISSING_HOLDER_ASSUMPTION_STATUS")


def _parse_and_validate_frames(
    prefix: Mapping[str, Any],
    roster: Mapping[str, str],
    cutoff_q: Fraction,
    reasons: List[str],
) -> List[Tuple[Fraction, Dict[str, Tuple[Fraction, Fraction]]]]:
    """Validate chronological frames <= cutoff, full roster, valid bools, and exact coordinates."""
    frames = prefix.get("frames")
    if not isinstance(frames, (list, tuple)) or len(frames) == 0:
        _append_unique(reasons, "MISSING_OR_EMPTY_FRAMES")
        return []

    period_expected = prefix.get("period")
    anchor_fid = prefix.get("source_frame_id")
    roster_keys = set(roster.keys())
    parsed_frames: List[Tuple[Fraction, Dict[str, Tuple[Fraction, Fraction]]]] = []

    prev_t: Optional[Fraction] = None
    prev_fid_int: Optional[int] = None
    seen_fids = set()

    for idx, frame in enumerate(frames):
        if not isinstance(frame, Mapping):
            _append_unique(reasons, f"FRAME_{idx}_NOT_MAPPING")
            continue
        for bad_k in _FORBIDDEN_FUTURE_FIELDS:
            if bad_k in frame:
                _append_unique(reasons, f"FRAME_{idx}_FORBIDDEN_FIELD:{bad_k}")

        for req_k in ("source_frame_id", "period", "t_s", "players", "ball"):
            if req_k not in frame:
                _append_unique(reasons, f"FRAME_{idx}_MISSING_{req_k.upper()}")

        if frame.get("period") != period_expected:
            _append_unique(reasons, "FRAME_PERIOD_MISMATCH")

        fid = frame.get("source_frame_id")
        if type(fid) is not str or not fid or any(ch in _FORBIDDEN_KEY_CHARS for ch in fid):
            _append_unique(reasons, "INVALID_FRAME_SOURCE_ID")
        elif fid in seen_fids:
            _append_unique(reasons, "DUPLICATE_FRAME_SOURCE_ID")
        else:
            seen_fids.add(fid)
            if fid.isdigit():
                fid_int = int(fid)
                if prev_fid_int is not None and fid_int <= prev_fid_int:
                    _append_unique(reasons, "NON_INCREASING_SOURCE_FRAME_ID")
                prev_fid_int = fid_int

        try:
            t_q = parse_canonical_rational(frame.get("t_s"), field_name="t_s")
        except ValueError:
            _append_unique(reasons, "INVALID_FRAME_TIMESTAMP")
            t_q = None

        if t_q is not None:
            if t_q > cutoff_q:
                _append_unique(reasons, "FUTURE_INPUT_DETECTED")
            if prev_t is not None and t_q <= prev_t:
                _append_unique(reasons, "NON_CHRONOLOGICAL_TIMESTAMP")
            prev_t = t_q

        ball = frame.get("ball")
        if not isinstance(ball, Mapping):
            _append_unique(reasons, "INVALID_BALL_RECORD")
        else:
            if ball.get("xy_valid") is not True:
                _append_unique(reasons, "BALL_XY_INVALID")
            else:
                try:
                    parse_canonical_rational(ball.get("x_m"), field_name="ball.x_m")
                    parse_canonical_rational(ball.get("y_m"), field_name="ball.y_m")
                except ValueError:
                    _append_unique(reasons, "BALL_COORDS_NONCANONICAL")
            if ball.get("in_play") not in (True, "active"):
                _append_unique(reasons, "BALL_NOT_IN_PLAY")
            if ball.get("conflict") is not False:
                _append_unique(reasons, "BALL_CONFLICT_OR_INVALID_FLAG")
            if "z_valid" in ball:
                if ball.get("z_valid") is not True:
                    _append_unique(reasons, "BALL_Z_INVALID")
                else:
                    try:
                        z_q = parse_canonical_rational(ball.get("z_m"), field_name="ball.z_m")
                        if z_q > Fraction(3, 10):
                            _append_unique(reasons, "BALL_AIRBORNE_ABOVE_MAX_Z")
                    except ValueError:
                        _append_unique(reasons, "BALL_Z_NONCANONICAL")
            elif "z_m" in ball:
                try:
                    z_q = parse_canonical_rational(ball.get("z_m"), field_name="ball.z_m")
                    if z_q > Fraction(3, 10):
                        _append_unique(reasons, "BALL_AIRBORNE_ABOVE_MAX_Z")
                except ValueError:
                    _append_unique(reasons, "BALL_Z_NONCANONICAL")

        players = frame.get("players")
        frame_coords: Dict[str, Tuple[Fraction, Fraction]] = {}
        if not isinstance(players, Mapping):
            _append_unique(reasons, "INVALID_FRAME_PLAYERS")
        else:
            if roster_keys and set(players.keys()) != roster_keys:
                _append_unique(reasons, "FRAME_ROSTER_MISMATCH")
            for pid in sorted(roster_keys):
                p_obs = players.get(pid)
                if not isinstance(p_obs, Mapping):
                    _append_unique(reasons, "PLAYER_OBS_NOT_MAPPING")
                    continue
                if p_obs.get("xy_valid") is not True:
                    _append_unique(reasons, "PLAYER_XY_INVALID")
                    continue
                try:
                    xq = parse_canonical_rational(p_obs.get("x_m"), field_name=f"{pid}.x_m")
                    yq = parse_canonical_rational(p_obs.get("y_m"), field_name=f"{pid}.y_m")
                    frame_coords[pid] = (xq, yq)
                except ValueError:
                    _append_unique(reasons, "PLAYER_COORDS_NONCANONICAL")

        if t_q is not None and len(frame_coords) == len(roster_keys) and roster_keys:
            parsed_frames.append((t_q, frame_coords))

    if frames and isinstance(frames[-1], Mapping) and frames[-1].get("source_frame_id") != anchor_fid:
        _append_unique(reasons, "ANCHOR_SOURCE_FRAME_ID_MISMATCH")

    return parsed_frames


def _run_frozen_quality_diagnostics(
    parsed_frames: Sequence[Tuple[Fraction, Dict[str, Tuple[Fraction, Fraction]]]],
    roster: Mapping[str, str],
    period_str: str,
    reasons: List[str],
) -> Optional[Dict[str, Any]]:
    """Run frozen ``v3.rton.kinematics.quality`` diagnostics without forcing flags."""
    period_int = int(period_str) if period_str.isdigit() and int(period_str) >= 1 else 1
    player_samples: Dict[str, List[PositionSample]] = {pid: [] for pid in sorted(roster.keys())}
    for t_q, coords in parsed_frames:
        for pid in player_samples:
            x_q, y_q = coords[pid]
            player_samples[pid].append(
                PositionSample(
                    timestamp_sec=t_q,
                    x=x_q,
                    y=y_q,
                    period=period_int,
                    xy_valid=True,
                )
            )

    kin_eval = evaluate_world_prefix(player_samples, roster=dict(roster), config=QualityConfig())
    if kin_eval.get("diagnostic_only") is not True or kin_eval.get("certified_trajectory") is not False:
        _append_unique(reasons, "KINEMATICS_DIAGNOSTIC_BOUNDARY_VIOLATED")
        return None

    gross_step_flagged = False
    for pf_list in kin_eval.get("players", {}).values():
        if any(f["backward_diff"]["gross_step_flagged"] for f in pf_list):
            gross_step_flagged = True
            break

    if kin_eval.get("world_complete") is not True or kin_eval.get("world_quality_ok") is not True or gross_step_flagged:
        _append_unique(reasons, "KINEMATICS_QUALITY_NOT_OK")
        for rc in kin_eval.get("reasons", ()):
            if rc != "OK":
                _append_unique(reasons, f"KINEMATICS:{rc}")
        return None

    return {
        "kinematics_api_version": QUALITY_API_VERSION,
        "diagnostic_only": True,
        "certified_trajectory": False,
        "world_complete": True,
        "world_quality_ok": True,
        "gross_step_flagged": False,
        "reasons": list(kin_eval.get("reasons", ["OK"])),
    }


def _select_cv_frame_pair(
    parsed_frames: Sequence[Tuple[Fraction, Dict[str, Tuple[Fraction, Fraction]]]],
    anchor_t: Fraction,
    reasons: List[str],
) -> Optional[Tuple[int, int, Fraction, Fraction, Fraction]]:
    """Select exact ``(idx0, idx1, t0, t1, dt)`` without future interpolation or timestamp rounding."""
    target_t0 = anchor_t - CV_LOOKBACK_TARGET_S
    idx1: Optional[int] = None
    idx0: Optional[int] = None
    for idx, (t_q, _) in enumerate(parsed_frames):
        if t_q <= anchor_t:
            idx1 = idx
        if t_q <= target_t0:
            idx0 = idx

    if idx1 is None:
        _append_unique(reasons, "MISSING_ANCHOR_SAMPLE")
        return None
    if idx0 is None:
        _append_unique(reasons, "MISSING_PRIOR_FIFTH_SEC_SAMPLE")
        return None

    t1 = parsed_frames[idx1][0]
    t0 = parsed_frames[idx0][0]
    if (anchor_t - t1) > CV_SAMPLE_TOLERANCE_S:
        _append_unique(reasons, "ANCHOR_SAMPLE_LAG_EXCEEDED")
        return None
    if (target_t0 - t0) > CV_SAMPLE_TOLERANCE_S:
        _append_unique(reasons, "PRIOR_SAMPLE_LAG_EXCEEDED")
        return None
    dt = t1 - t0
    if dt <= 0:
        _append_unique(reasons, "NONPOSITIVE_ELAPSED_DT")
        return None

    return idx0, idx1, t0, t1, dt


def build_worlds(prefix: Any, horizon_s: Any = "1/1") -> Dict[str, Any]:
    """Build exact 9-world CV sensitivity bundle from an ``rton.empirical.prefix.v1`` handoff."""
    reasons: List[str] = []

    try:
        horizon_q = parse_canonical_rational(horizon_s, field_name="horizon_s")
        if horizon_q <= 0:
            _append_unique(reasons, "NONPOSITIVE_HORIZON")
            horizon_str: Optional[str] = None
        else:
            horizon_str = format_canonical_rational(horizon_q)
    except ValueError as exc:
        _append_unique(reasons, str(exc))
        horizon_q = Fraction(0, 1)
        horizon_str = None

    if not isinstance(prefix, Mapping):
        _append_unique(reasons, "PREFIX_NOT_MAPPING")
        return _blocked_result(reasons, horizon_str=horizon_str)

    source_kind = prefix.get("source_kind")
    try:
        prefix_digest: Optional[str] = compute_prefix_digest(prefix)
    except ValueError as exc:
        _append_unique(reasons, str(exc))
        prefix_digest = None

    anchor_key: Optional[str] = None
    try:
        anchor_key = encode_anchor_key(
            prefix.get("match_id"),
            prefix.get("period"),
            prefix.get("source_frame_id"),
        )
    except ValueError as exc:
        _append_unique(reasons, str(exc))

    try:
        cutoff_q = parse_canonical_rational(prefix.get("cutoff_s"), field_name="cutoff_s")
        if cutoff_q < 0:
            _append_unique(reasons, "NEGATIVE_CUTOFF_S")
    except ValueError as exc:
        _append_unique(reasons, str(exc))
        cutoff_q = Fraction(-1, 1)

    _validate_provenance_and_source(prefix, reasons)
    roster, holder_id = _validate_roster_and_holder(prefix, reasons)
    _validate_context_and_eligibility(prefix, roster, holder_id, reasons)

    if reasons or cutoff_q < 0 or horizon_q <= 0 or holder_id is None or anchor_key is None or prefix_digest is None:
        return _blocked_result(
            reasons,
            anchor_key=anchor_key,
            horizon_str=horizon_str,
            source_kind=source_kind,
            prefix_digest=prefix_digest,
        )

    parsed_frames = _parse_and_validate_frames(prefix, roster, cutoff_q, reasons)
    if reasons:
        return _blocked_result(
            reasons,
            anchor_key=anchor_key,
            horizon_str=horizon_str,
            source_kind=source_kind,
            prefix_digest=prefix_digest,
        )

    kin_diag = _run_frozen_quality_diagnostics(parsed_frames, roster, prefix["period"], reasons)
    cv_pair = _select_cv_frame_pair(parsed_frames, cutoff_q, reasons)
    if reasons or kin_diag is None or cv_pair is None:
        return _blocked_result(
            reasons,
            anchor_key=anchor_key,
            horizon_str=horizon_str,
            source_kind=source_kind,
            prefix_digest=prefix_digest,
        )

    idx0, idx1, t0, t1, dt = cv_pair
    coords0 = parsed_frames[idx0][1]
    coords1 = parsed_frames[idx1][1]

    # Exact CV state extraction and signed ties-even lattice quantization
    nominal_states_q: Dict[str, Tuple[Fraction, Fraction, Fraction, Fraction]] = {}
    nominal_states_out: Dict[str, Dict[str, str]] = {}
    residuals_out: Dict[str, Dict[str, str]] = {}

    for pid in sorted(roster.keys()):
        x1, y1 = coords1[pid]
        x0, y0 = coords0[pid]
        vx_raw = (x1 - x0) / dt
        vy_raw = (y1 - y0) / dt

        qx = quantize_lattice(x1, POS_GRID_M)
        qy = quantize_lattice(y1, POS_GRID_M)
        qvx = quantize_lattice(vx_raw, VEL_GRID_MPS)
        qvy = quantize_lattice(vy_raw, VEL_GRID_MPS)

        nominal_states_q[pid] = (qx, qy, qvx, qvy)
        nominal_states_out[pid] = {
            "x_m": format_canonical_rational(qx),
            "y_m": format_canonical_rational(qy),
            "vx_mps": format_canonical_rational(qvx),
            "vy_mps": format_canonical_rational(qvy),
        }
        residuals_out[pid] = {
            "dx_m": format_canonical_rational(qx - x1),
            "dy_m": format_canonical_rational(qy - y1),
            "dvx_mps": format_canonical_rational(qvx - vx_raw),
            "dvy_mps": format_canonical_rational(qvy - vy_raw),
        }

    # Build 9 ordered sensitivity worlds: shared focal paths, opponent-only shifts
    focal_team = roster[holder_id]
    assert horizon_str is not None
    worlds_out: List[Dict[str, Any]] = []

    for wid, dx_shift, dy_shift, dvx_shift, dvy_shift in NINE_WORLD_SCHEDULE:
        player_paths: Dict[str, List[List[str]]] = {}
        for pid in sorted(roster.keys()):
            qx, qy, qvx, qvy = nominal_states_q[pid]
            if roster[pid] == focal_team:
                x0_w, y0_w, vx_w, vy_w = qx, qy, qvx, qvy
            else:
                x0_w = qx + dx_shift
                y0_w = qy + dy_shift
                vx_w = qvx + dvx_shift
                vy_w = qvy + dvy_shift
            x_end = x0_w + vx_w * horizon_q
            y_end = y0_w + vy_w * horizon_q
            player_paths[pid] = [
                ["0/1", format_canonical_rational(x0_w), format_canonical_rational(y0_w)],
                [horizon_str, format_canonical_rational(x_end), format_canonical_rational(y_end)],
            ]
        worlds_out.append(
            {
                "id": wid,
                "complete": True,
                "quality_ok": True,
                "player_paths": player_paths,
            }
        )

    propagated_bound = (Fraction(1, 1) + horizon_q) / 200
    target_t0 = cutoff_q - CV_LOOKBACK_TARGET_S

    return {
        "schema_version": WORLD_BUNDLE_SCHEMA_VERSION,
        "status": STATUS_READY,
        "reason_codes": ["PROPOSALS_READY", "SYNTHETIC_CV_WORLDS_BUILT"],
        "anchor_key": anchor_key,
        "horizon_s": horizon_str,
        "holder_id": holder_id,
        "config": {
            "horizon": horizon_str,
            "contact_radius": format_canonical_rational(CONTACT_RADIUS),
            "capture_speed_limit": format_canonical_rational(CAPTURE_SPEED_LIMIT),
            "min_dwell": format_canonical_rational(MIN_DWELL),
            "roster": dict(sorted(roster.items())),
            "max_pair_checks": MAX_PAIR_CHECKS,
        },
        "worlds": worlds_out,
        "provenance": {
            "schema_version": WORLD_BUNDLE_SCHEMA_VERSION,
            "spec_version": SPEC_VERSION,
            "proposal_origin": "prefix_measurement_derived",
            "inferred_from_measurements": True,
            "measurement_exact": False,
            "quantization_only": True,
            "scenario_semantics": "hypothetical_assumption",
            "admission_review": "pending",
            "real_data_certified": False,
            "toy_flags_meaning": (
                "Toy declaration eligibility for honest synthetic fixtures only; "
                "not real measurement truth."
            ),
            "source_kind": "synthetic_fixture",
            "source_prefix_digest": prefix_digest,
            "anchor_key": anchor_key,
            "anchor_key_encoding": "canonical_pipe_delimited_with_delimiter_rejection",
            "cohort": prefix["cohort"],
            "cutoff_s": format_canonical_rational(cutoff_q),
            "estimator_regime": "exact_rational_cv",
            "estimator_sample_times": {
                "t0_s": format_canonical_rational(t0),
                "t1_s": format_canonical_rational(t1),
                "dt_s": format_canonical_rational(dt),
                "target_t0_s": format_canonical_rational(target_t0),
                "lag_t1_s": format_canonical_rational(cutoff_q - t1),
                "lag_t0_s": format_canonical_rational(target_t0 - t0),
            },
            "quantization": {
                "p_grid_m": format_canonical_rational(POS_GRID_M),
                "v_grid_mps": format_canonical_rational(VEL_GRID_MPS),
                "t_grid_s": format_canonical_rational(TIME_GRID_S),
                "rounding": "ties_to_even",
                "component_pos_bound_m": "1/200",
                "component_vel_bound_mps": "1/200",
                "propagated_horizon_bound_m": format_canonical_rational(propagated_bound),
                "bound_scope": (
                    "relative_to_unquantized_affine_proposal_only_not_sensor_or_forecast_error"
                ),
                "per_player_residuals": residuals_out,
            },
            "sensitivity_design": {
                "world_count": 9,
                "world_order": [w[0] for w in NINE_WORLD_SCHEDULE],
                "focal_team": focal_team,
                "focal_paths_shared": True,
                "opponent_only_shifts": True,
                "shift_magnitude_pos_m": format_canonical_rational(OPPONENT_SHIFT_POS_M),
                "shift_magnitude_vel_mps": format_canonical_rational(OPPONENT_SHIFT_VEL_MPS),
                "limitations": [
                    "correlated_axis_stresses_not_cartesian_uncertainty_box",
                    "1cm_focal_perturbation_collapse_avoided_by_focal_sharing_not_empirical_robustness",
                ],
            },
            "diagnostics": kin_diag,
        },
        "nominal_states": nominal_states_out,
    }
