"""Independent exact validators, lattice quantizer, and hand-math reference.

No imports from concurrent/moving R08-B or R08-C modules.
Uses pure exact ``fractions.Fraction`` arithmetic and strict canonicalization.
"""

from __future__ import annotations

import hashlib
import json
import math
import re
from fractions import Fraction
from typing import Any, Dict, Iterable, List, Mapping, Optional, Sequence, Tuple

from v3.rton.empirical.acceptance import ADDITIVE_PREFIX_SCHEMA_VERSION

_CANONICAL_RATIONAL_RE = re.compile(r"^(?:0|-?[1-9][0-9]*)/[1-9][0-9]*$", re.ASCII)

VALID_COHORTS = frozenset(
    {
        "strict_context_confirmed",
        "assumption_conditional_context_unknown",
        "excluded_ineligible",
    }
)
VALID_ELIGIBILITY = frozenset({"ELIGIBLE", "EXCLUDED", "BLOCKED"})

# Provisional minimal pilot config & ceilings (IDSSE-only conditional pilot)
PROVISIONAL_TOY_CONFIG_RATIONALS = {
    "contact_radius": Fraction(1, 2),
    "capture_speed_limit": Fraction(12, 1),
    "min_dwell": Fraction(1, 5),
    "gen_max_flight_speed": Fraction(15, 1),
    "first_release": Fraction(0, 1),
    "horizons": (Fraction(2, 5), Fraction(1, 1), Fraction(2, 1)),
}

NARROWER_PILOT_CEILINGS = {
    "allowed_match_id": "DFL-MAT-J03WMX",
    "max_anchors": 10,
    "max_plans_per_anchor": 64,
    "worlds_per_anchor": 9,
    "horizons_count": 3,
    "max_pairs_per_method": 17280,
    "max_block_checks_baseline": 34560,
    "workers": 1,
    "max_ram_gib": 2.0,
    "max_seconds_per_anchor": 60.0,
    "max_total_minutes": 30.0,
}

# Frozen 9-world opponent-only perturbation schedule: (label, kind, dx, dy)
EXPECTED_NINE_WORLD_SHIFTS: Tuple[Tuple[str, str, Fraction, Fraction], ...] = (
    ("nominal", "nominal", Fraction(0), Fraction(0)),
    ("pos_+x", "position", Fraction(1, 4), Fraction(0)),
    ("pos_-x", "position", Fraction(-1, 4), Fraction(0)),
    ("pos_+y", "position", Fraction(0), Fraction(1, 4)),
    ("pos_-y", "position", Fraction(0), Fraction(-1, 4)),
    ("vel_+x", "velocity", Fraction(1, 4), Fraction(0)),
    ("vel_-x", "velocity", Fraction(-1, 4), Fraction(0)),
    ("vel_+y", "velocity", Fraction(0), Fraction(1, 4)),
    ("vel_-y", "velocity", Fraction(0), Fraction(-1, 4)),
)


def is_canonical_rational_str(value: Any) -> bool:
    """Return True iff value is a strict reduced canonical rational string 'n/d' (d>0, gcd=1)."""
    if type(value) is not str:
        return False
    if not _CANONICAL_RATIONAL_RE.fullmatch(value):
        return False
    num_s, den_s = value.split("/")
    num = int(num_s)
    den = int(den_s)
    return den > 0 and math.gcd(abs(num), den) == 1


def parse_canonical_rational_str(value: Any, *, field_name: str = "value") -> Fraction:
    """Parse a strict canonical rational string, rejecting floats, bools, and unreduced strings."""
    if not is_canonical_rational_str(value):
        raise ValueError(f"{field_name} must be canonical reduced rational string 'n/d', got {value!r}")
    return Fraction(value)


def format_canonical_rational(value: Fraction) -> str:
    """Format an exact Fraction as canonical reduced 'n/d' string (integers as 'n/1')."""
    if not isinstance(value, Fraction):
        raise TypeError(f"Expected Fraction, got {type(value).__name__}")
    return f"{value.numerator}/{value.denominator}"


def round_ties_even(value: Fraction) -> int:
    """Exact round-to-nearest-integer with ties to even integer (including negative ties)."""
    if not isinstance(value, Fraction):
        raise TypeError(f"Expected Fraction, got {type(value).__name__}")
    quo, rem = divmod(value.numerator, value.denominator)
    twice_rem = 2 * rem
    if twice_rem < value.denominator:
        return quo
    if twice_rem > value.denominator:
        return quo + 1
    return quo if (quo % 2 == 0) else quo + 1


def quantize_lattice(value: Fraction, grid_step: Fraction) -> Fraction:
    """Compute Q_g(z) = g * round_ties_even(z / g) exactly in Fraction arithmetic."""
    if not isinstance(value, Fraction) or not isinstance(grid_step, Fraction):
        raise TypeError("value and grid_step must be Fractions")
    if grid_step <= 0:
        raise ValueError("grid_step must be > 0")
    return grid_step * round_ties_even(value / grid_step)


def compute_anchor_rank_sha256(
    match_id: str,
    period: str,
    source_frame_id: str,
    *,
    seed: int = 3504,
) -> Tuple[str, str]:
    """Compute deterministic UTF-8 SHA-256 anchor rank key over source_frame_id."""
    if any(not isinstance(x, str) or not x for x in (match_id, period, source_frame_id)):
        raise ValueError("match_id, period, and source_frame_id must be non-empty strings")
    payload = f"{seed}|{match_id}|{period}|{source_frame_id}"
    return payload, hashlib.sha256(payload.encode("utf-8")).hexdigest()


def canonicalize_json(obj: Any) -> str:
    """Deterministic UTF-8 canonical JSON serialization (sorted keys, no whitespace)."""
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False)


def compute_canonical_plan_id(plan_without_id: Mapping[str, Any]) -> Tuple[str, str]:
    """Return (canonical_json, sha256_hex) for a plan payload excluding 'id'."""
    if "id" in plan_without_id:
        payload = {k: v for k, v in plan_without_id.items() if k != "id"}
    else:
        payload = dict(plan_without_id)
    canon = canonicalize_json(payload)
    return canon, hashlib.sha256(canon.encode("utf-8")).hexdigest()


def compute_plan_rank_sha256(
    anchor_key: str,
    canonical_plan_json: str,
    *,
    seed: int = 3504,
) -> str:
    """Compute deterministic SHA-256 ranking key for plan selection (top-64 bounded)."""
    if not isinstance(anchor_key, str) or not anchor_key:
        raise ValueError("anchor_key must be non-empty str")
    payload = f"{seed}|{anchor_key}|{canonical_plan_json}"
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def validate_two_team_roster(roster: Any) -> Tuple[bool, List[str]]:
    """Validate {player_id: team_id} with non-empty str IDs and exactly 2 distinct teams."""
    errors: List[str] = []
    if not isinstance(roster, Mapping) or len(roster) == 0:
        return False, ["ROSTER_MISSING_OR_EMPTY"]
    teams = set()
    for pid, tid in roster.items():
        if type(pid) is not str or not pid or type(tid) is not str or not tid:
            errors.append(f"INVALID_ROSTER_ENTRY:{pid!r}->{tid!r}")
        else:
            teams.add(tid)
    if len(teams) != 2:
        errors.append(f"ROSTER_REQUIRES_EXACTLY_2_TEAMS:found_{len(teams)}")
    return len(errors) == 0, errors


def _validate_numeric_coord_pair(
    obj: Mapping[str, Any],
    *,
    label: str,
    require_valid_coords: bool,
) -> Tuple[bool, List[str]]:
    errors: List[str] = []
    xy_valid = obj.get("xy_valid")
    if type(xy_valid) is not bool:
        errors.append(f"{label}:xy_valid_must_be_strict_bool")
        return False, errors

    x_m = obj.get("x_m")
    y_m = obj.get("y_m")
    if xy_valid:
        if not is_canonical_rational_str(x_m):
            errors.append(f"{label}:x_m_non_canonical:{x_m!r}")
        if not is_canonical_rational_str(y_m):
            errors.append(f"{label}:y_m_non_canonical:{y_m!r}")
    else:
        if require_valid_coords:
            errors.append(f"{label}:xy_valid_false_on_eligible")
        for coord_name, coord_val in (("x_m", x_m), ("y_m", y_m)):
            if coord_val is not None and not is_canonical_rational_str(coord_val):
                errors.append(f"{label}:{coord_name}_must_be_null_or_canonical:{coord_val!r}")
    return len(errors) == 0, errors


def validate_prefix_handoff_v1(
    record: Any,
    *,
    require_full_11v11: bool = False,
) -> Tuple[bool, List[str]]:
    """Full semantic validator for the additive ``rton.empirical.prefix.v1`` contract.

    Goes beyond JSON Schema parsing: enforces strict canonical rational strings,
    chronological monotonic frames <= cutoff_s, exact source_frame_id consistency,
    zero omitted required roster players, zero event leakage, and strict cohort/
    eligibility/provenance invariants.
    """
    errors: List[str] = []
    if not isinstance(record, Mapping):
        return False, ["RECORD_NOT_MAPPING"]

    required_keys = (
        "schema_version",
        "source_kind",
        "match_id",
        "period",
        "source_frame_id",
        "cutoff_s",
        "roster",
        "holder_id",
        "cohort",
        "eligibility",
        "context",
        "frames",
        "source_provenance",
        "reason_codes",
    )
    for key in required_keys:
        if key not in record:
            errors.append(f"MISSING_REQUIRED_KEY:{key}")
    if "events" in record:
        errors.append("EVENT_LEAKAGE_FORBIDDEN:top_level_events_present")

    if record.get("schema_version") != ADDITIVE_PREFIX_SCHEMA_VERSION:
        errors.append(f"UNSUPPORTED_SCHEMA_VERSION:{record.get('schema_version')!r}")

    source_kind = record.get("source_kind")
    if source_kind != "synthetic_fixture":
        errors.append(f"UNSUPPORTED_OR_BLOCKED_SOURCE_KIND:{source_kind!r}")

    for s_key in ("match_id", "period", "source_frame_id"):
        val = record.get(s_key)
        if type(val) is not str or not val:
            errors.append(f"INVALID_STRING_FIELD:{s_key}")

    cutoff_q: Optional[Fraction] = None
    try:
        cutoff_q = parse_canonical_rational_str(record.get("cutoff_s"), field_name="cutoff_s")
        if cutoff_q < 0:
            errors.append("NEGATIVE_CUTOFF_S")
    except ValueError as exc:
        errors.append(f"INVALID_CUTOFF_S:{exc}")

    roster = record.get("roster")
    roster_ok, roster_errs = validate_two_team_roster(roster)
    errors.extend(roster_errs)
    roster_ids = set(roster.keys()) if roster_ok and isinstance(roster, Mapping) else set()

    if require_full_11v11 and roster_ok and isinstance(roster, Mapping):
        team_counts: Dict[str, int] = {}
        for tid in roster.values():
            team_counts[tid] = team_counts.get(tid, 0) + 1
        if sorted(team_counts.values()) != [11, 11]:
            errors.append(f"ROSTER_NOT_11V11:{sorted(team_counts.values())}")

    holder_id = record.get("holder_id")
    if holder_id is not None and (type(holder_id) is not str or not holder_id or (roster_ok and holder_id not in roster_ids)):
        errors.append(f"INVALID_HOLDER_ID:{holder_id!r}")

    cohort = record.get("cohort")
    eligibility = record.get("eligibility")
    if cohort not in VALID_COHORTS:
        errors.append(f"INVALID_COHORT:{cohort!r}")
    if eligibility not in VALID_ELIGIBILITY:
        errors.append(f"INVALID_ELIGIBILITY:{eligibility!r}")

    reason_codes = record.get("reason_codes")
    if not isinstance(reason_codes, list) or not reason_codes or any(type(r) is not str or not r for r in reason_codes):
        errors.append("INVALID_REASON_CODES")
        reason_list: List[str] = []
    else:
        reason_list = list(reason_codes)

    if eligibility == "ELIGIBLE" and cohort == "excluded_ineligible":
        errors.append("INCONSISTENT_ELIGIBLE_WITH_EXCLUDED_COHORT")
    if eligibility == "EXCLUDED" and cohort != "excluded_ineligible":
        errors.append("INCONSISTENT_EXCLUDED_WITH_NON_EXCLUDED_COHORT")
    if eligibility == "BLOCKED" and not any("BLOCKED" in r for r in reason_list):
        errors.append("BLOCKED_REQUIRES_BLOCKED_REASON_CODE")

    context = record.get("context")
    if not isinstance(context, Mapping):
        errors.append("CONTEXT_NOT_MAPPING")
    else:
        if cohort == "strict_context_confirmed" and eligibility == "ELIGIBLE":
            if context.get("roster_membership_status") != "provider_documented":
                errors.append("STRICT_COHORT_REQUIRES_PROVIDER_ROSTER")
            if context.get("attack_direction_status") not in ("provider_documented", "user_confirmed"):
                errors.append("STRICT_COHORT_REQUIRES_CONFIRMED_DIRECTION")
            if context.get("ball_z_status") != "ground_confirmed":
                errors.append("STRICT_COHORT_REQUIRES_GROUND_BALL")
            if context.get("ball_in_play_status") != "active":
                errors.append("STRICT_COHORT_REQUIRES_ACTIVE_BALL")
            if context.get("pitch_status") != "provider_documented":
                errors.append("STRICT_COHORT_REQUIRES_DOCUMENTED_PITCH")
        if cohort == "assumption_conditional_context_unknown":
            if context.get("assumption_conditional") is not True:
                errors.append("CONDITIONAL_COHORT_MUST_LABEL_ASSUMPTION_CONDITIONAL")

    provenance = record.get("source_provenance")
    if not isinstance(provenance, Mapping):
        errors.append("SOURCE_PROVENANCE_NOT_MAPPING")
    else:
        if provenance.get("future_information_used") is True:
            errors.append("FUTURE_INFORMATION_USED_FORBIDDEN")
        if provenance.get("events_exposed") is True:
            errors.append("EVENT_LEAKAGE_FORBIDDEN:provenance_events_exposed")

    frames = record.get("frames")
    if not isinstance(frames, list):
        errors.append("FRAMES_NOT_LIST")
    else:
        if eligibility == "ELIGIBLE" and len(frames) == 0:
            errors.append("ELIGIBLE_REQUIRES_NONEMPTY_FRAMES")
        prev_t: Optional[Fraction] = None
        seen_frame_ids = set()
        for idx, frame in enumerate(frames):
            if not isinstance(frame, Mapping):
                errors.append(f"FRAME_{idx}_NOT_MAPPING")
                continue
            if "events" in frame:
                errors.append(f"EVENT_LEAKAGE_FORBIDDEN:frame_{idx}_events")
            fid = frame.get("source_frame_id")
            if type(fid) is not str or not fid:
                errors.append(f"FRAME_{idx}_INVALID_SOURCE_FRAME_ID")
            elif fid in seen_frame_ids:
                errors.append(f"FRAME_{idx}_DUPLICATE_SOURCE_FRAME_ID:{fid}")
            else:
                seen_frame_ids.add(fid)

            if frame.get("period") != record.get("period"):
                errors.append(f"FRAME_{idx}_PERIOD_MISMATCH:{frame.get('period')!r}")

            try:
                t_q = parse_canonical_rational_str(frame.get("t_s"), field_name=f"frames[{idx}].t_s")
            except ValueError as exc:
                errors.append(f"FRAME_{idx}_INVALID_TS:{exc}")
                t_q = None

            if t_q is not None:
                if cutoff_q is not None and t_q > cutoff_q:
                    errors.append(f"FUTURE_INPUT_DETECTED:frame_{idx}_t_s={t_q}>cutoff={cutoff_q}")
                if prev_t is not None and t_q <= prev_t:
                    errors.append(f"PREFIX_NON_CHRONOLOGICAL:frame_{idx}_t_s={t_q}<=prev={prev_t}")
                prev_t = t_q

            players = frame.get("players")
            if not isinstance(players, Mapping):
                errors.append(f"FRAME_{idx}_PLAYERS_NOT_MAPPING")
            else:
                if roster_ok:
                    obs_keys = set(players.keys())
                    missing = sorted(roster_ids - obs_keys)
                    extra = sorted(obs_keys - roster_ids)
                    if missing:
                        errors.append(f"FRAME_{idx}_OMITTED_REQUIRED_PLAYERS:{missing}")
                    if extra:
                        errors.append(f"FRAME_{idx}_EXTRA_UNDECLARED_PLAYERS:{extra}")
                for pid, p_obs in players.items():
                    if not isinstance(p_obs, Mapping):
                        errors.append(f"FRAME_{idx}_PLAYER_{pid}_NOT_MAPPING")
                    else:
                        _, p_errs = _validate_numeric_coord_pair(
                            p_obs,
                            label=f"frame_{idx}_player_{pid}",
                            require_valid_coords=(eligibility == "ELIGIBLE"),
                        )
                        errors.extend(p_errs)

            ball = frame.get("ball")
            if not isinstance(ball, Mapping):
                errors.append(f"FRAME_{idx}_BALL_NOT_MAPPING")
            else:
                _, b_errs = _validate_numeric_coord_pair(
                    ball,
                    label=f"frame_{idx}_ball",
                    require_valid_coords=(eligibility == "ELIGIBLE"),
                )
                errors.extend(b_errs)

        if frames and eligibility == "ELIGIBLE":
            last_frame = frames[-1]
            if isinstance(last_frame, Mapping) and last_frame.get("source_frame_id") != record.get("source_frame_id"):
                errors.append("ANCHOR_SOURCE_FRAME_ID_MISMATCH_LAST_FRAME")

    return len(errors) == 0, errors


def handoff_to_quality_prefix(
    handoff: Mapping[str, Any],
) -> Dict[str, List[Dict[str, Any]]]:
    """Convert valid ``rton.empirical.prefix.v1`` frames to Fraction-backed prefix samples.

    Parses canonical rational strings to exact ``fractions.Fraction`` values for
    ``v3.rton.quality_gate.adapter`` diagnostics ONLY, preserving original data.
    """
    ok, errs = validate_prefix_handoff_v1(handoff)
    if not ok:
        raise ValueError(f"Cannot convert invalid prefix handoff: {errs}")
    roster = handoff["roster"]
    out: Dict[str, List[Dict[str, Any]]] = {pid: [] for pid in roster}
    period_raw = handoff["period"]
    period_int = int(period_raw) if period_raw.isdigit() else 1
    for frame in handoff["frames"]:
        t_q = parse_canonical_rational_str(frame["t_s"], field_name="t_s")
        for pid in roster:
            p_obs = frame["players"][pid]
            x_q = parse_canonical_rational_str(p_obs["x_m"], field_name="x_m") if p_obs["x_m"] is not None else None
            y_q = parse_canonical_rational_str(p_obs["y_m"], field_name="y_m") if p_obs["y_m"] is not None else None
            out[pid].append(
                {
                    "timestamp_sec": t_q,
                    "x": x_q,
                    "y": y_q,
                    "period": period_int,
                    "xy_valid": p_obs["xy_valid"],
                }
            )
    return out


def validate_cv_sample_selection(
    sample_times: Sequence[Fraction],
    anchor_t: Fraction,
) -> Tuple[bool, Optional[Tuple[Fraction, Fraction]], List[str]]:
    """Verify CV proposal sample selection rule against raw exact timestamps.

    Requires latest valid sample <= anchor_t and latest valid sample <= anchor_t - 1/5,
    both within <= 1/25 s of their targets, with actual dt > 0, no future interpolation.
    """
    errors: List[str] = []
    if any(t > anchor_t for t in sample_times):
        errors.append("FUTURE_SAMPLE_IN_ESTIMATOR_INPUT")
        return False, None, errors

    le_anchor = [t for t in sample_times if t <= anchor_t]
    target_prev = anchor_t - Fraction(1, 5)
    le_prev = [t for t in sample_times if t <= target_prev]

    if not le_anchor:
        errors.append("MISSING_ANCHOR_SAMPLE")
        return False, None, errors
    if not le_prev:
        errors.append("MISSING_PRIOR_FIFTH_SEC_SAMPLE")
        return False, None, errors

    t1 = max(le_anchor)
    t0 = max(le_prev)
    tol = Fraction(1, 25)
    if (anchor_t - t1) > tol:
        errors.append(f"ANCHOR_SAMPLE_LAG_EXCEEDED:{anchor_t - t1}")
    if (target_prev - t0) > tol:
        errors.append(f"PRIOR_SAMPLE_LAG_EXCEEDED:{target_prev - t0}")
    if t1 <= t0:
        errors.append(f"NONPOSITIVE_ELAPSED_DT:{t1 - t0}")

    return len(errors) == 0, (t0, t1), errors


def validate_sensitivity_worlds(
    worlds: Sequence[Mapping[str, Any]],
    *,
    roster: Mapping[str, str],
    focal_team: str,
    horizon: Fraction,
) -> Tuple[bool, List[str]]:
    """Verify frozen 9-world sensitivity structure: shared focal paths + opponent-only shifts."""
    errors: List[str] = []
    if len(worlds) != 9:
        return False, [f"EXPECTED_9_WORLDS_GOT_{len(worlds)}"]

    focal_ids = sorted(pid for pid, tid in roster.items() if tid == focal_team)
    opp_ids = sorted(pid for pid, tid in roster.items() if tid != focal_team)
    if not focal_ids or not opp_ids:
        return False, ["ROSTER_MISSING_FOCAL_OR_OPPONENT_PLAYERS"]

    nom_paths = worlds[0].get("player_paths", {})
    if set(nom_paths.keys()) != set(roster.keys()):
        return False, ["WORLD_0_ROSTER_MISMATCH"]

    def _extract_cv(path: Any) -> Tuple[Fraction, Fraction, Fraction, Fraction]:
        k0, k1 = path[0], path[-1]
        t0, x0, y0 = Fraction(k0[0]), Fraction(k0[1]), Fraction(k0[2])
        t1, x1, y1 = Fraction(k1[0]), Fraction(k1[1]), Fraction(k1[2])
        if t0 != 0 or t1 != horizon:
            raise ValueError(f"path must span [0, {horizon}], got [{t0}, {t1}]")
        vx = (x1 - x0) / (t1 - t0)
        vy = (y1 - y0) / (t1 - t0)
        return x0, y0, vx, vy

    nom_cv = {pid: _extract_cv(nom_paths[pid]) for pid in roster}

    for idx, (world, (exp_label, shift_kind, dx_shift, dy_shift)) in enumerate(
        zip(worlds, EXPECTED_NINE_WORLD_SHIFTS)
    ):
        wid = world.get("id", "")
        if not isinstance(wid, str) or not wid:
            errors.append(f"WORLD_{idx}_INVALID_ID")
        paths = world.get("player_paths", {})
        if set(paths.keys()) != set(roster.keys()):
            errors.append(f"WORLD_{idx}_ROSTER_MISMATCH")
            continue
        for pid in focal_ids:
            if _extract_cv(paths[pid]) != nom_cv[pid]:
                errors.append(f"WORLD_{idx}_({exp_label})_FOCAL_PATH_NOT_SHARED:{pid}")
        for pid in opp_ids:
            nx, ny, nvx, nvy = nom_cv[pid]
            wx, wy, wvx, wvy = _extract_cv(paths[pid])
            if shift_kind == "nominal":
                expected = (nx, ny, nvx, nvy)
            elif shift_kind == "position":
                expected = (nx + dx_shift, ny + dy_shift, nvx, nvy)
            else:
                expected = (nx, ny, nvx + dx_shift, nvy + dy_shift)
            if (wx, wy, wvx, wvy) != expected:
                errors.append(f"WORLD_{idx}_({exp_label})_OPPONENT_SHIFT_MISMATCH:{pid}")

    return len(errors) == 0, errors


def validate_proposal_admission_boundary(
    proposal_metadata: Mapping[str, Any],
    *,
    path_origin_passed_to_frozen_gate: Optional[str] = None,
) -> Tuple[bool, str, List[str]]:
    """Enforce provenance boundary: measurement-derived proposals cannot masquerade as independent."""
    reasons: List[str] = []
    source_kind = proposal_metadata.get("source_kind")
    proposal_origin = proposal_metadata.get("proposal_origin")
    admission_status = proposal_metadata.get("admission_status")

    if source_kind != "synthetic_fixture":
        reasons.append("BLOCKED_EVALUATION")
        if admission_status != "BLOCKED_EVALUATION":
            reasons.append("REAL_SOURCE_MUST_EMIT_BLOCKED_EVALUATION")
        return False, "BLOCKED_EVALUATION", reasons

    if proposal_origin == "prefix_measurement_derived":
        if path_origin_passed_to_frozen_gate == "explicit_rational_declaration":
            reasons.append("FORBIDDEN_RELABELING_MEASUREMENT_AS_INDEPENDENT")
            return False, "REJECTED_PROVENANCE_RELABEL", reasons
        if admission_status != "BLOCKED_EVALUATION":
            reasons.append("MEASUREMENT_DERIVED_PROPOSAL_PENDING_NEW_POLICY")
            return False, "BLOCKED_EVALUATION", reasons
        return True, "BLOCKED_EVALUATION", ["BLOCKED_EVALUATION"]

    if proposal_origin == "explicit_rational_declaration":
        return True, "ALLOWED_SYNTHETIC_DECLARATION", ["EXPLICIT_SYNTHETIC_DECLARATION"]

    reasons.append(f"UNKNOWN_PROPOSAL_ORIGIN:{proposal_origin!r}")
    return False, "REJECTED_UNKNOWN_ORIGIN", reasons


def validate_pilot_ceilings(summary: Mapping[str, Any]) -> Tuple[bool, List[str]]:
    """Verify narrower IDSSE-only pilot ceiling compliance."""
    errors: List[str] = []
    match_id = summary.get("match_id")
    if match_id != NARROWER_PILOT_CEILINGS["allowed_match_id"]:
        errors.append(f"PILOT_MATCH_MUST_BE_IDSSE_ONLY:got_{match_id!r}")
    if summary.get("anchors_count", 0) > NARROWER_PILOT_CEILINGS["max_anchors"]:
        errors.append("ANCHOR_CEILING_EXCEEDED")
    if summary.get("scheduled_pairs_per_method", 0) > NARROWER_PILOT_CEILINGS["max_pairs_per_method"]:
        errors.append("PAIR_CEILING_EXCEEDED_17280")
    if summary.get("scheduled_baseline_blocks", 0) > NARROWER_PILOT_CEILINGS["max_block_checks_baseline"]:
        errors.append("BASELINE_BLOCK_CEILING_EXCEEDED_34560")
    if summary.get("workers", 0) != NARROWER_PILOT_CEILINGS["workers"]:
        errors.append("WORKERS_MUST_BE_1")
    if summary.get("peak_ram_gib", 0.0) > NARROWER_PILOT_CEILINGS["max_ram_gib"]:
        errors.append("RAM_CEILING_EXCEEDED_2GIB")
    if summary.get("max_anchor_seconds", 0.0) > NARROWER_PILOT_CEILINGS["max_seconds_per_anchor"]:
        errors.append("ANCHOR_TIME_CEILING_EXCEEDED_60S")
    if summary.get("total_minutes", 0.0) > NARROWER_PILOT_CEILINGS["max_total_minutes"]:
        errors.append("TOTAL_TIME_CEILING_EXCEEDED_30MIN")
    return len(errors) == 0, errors


# ---------------------------------------------------------------------------
# Independent Hand-Math Exact Reference Verifier (No production code imports)
# ---------------------------------------------------------------------------

def _q(val: Any) -> Fraction:
    if isinstance(val, bool) or not isinstance(val, (int, str, Fraction)):
        raise ValueError(f"Expected exact rational, got {val!r}")
    return Fraction(val)


def _eval_piecewise_linear(path: Sequence[Tuple[Fraction, Fraction, Fraction]], t: Fraction) -> Tuple[Fraction, Fraction]:
    for (t0, x0, y0), (t1, x1, y1) in zip(path, path[1:]):
        if t0 <= t <= t1:
            frac = (t - t0) / (t1 - t0)
            return x0 + frac * (x1 - x0), y0 + frac * (y1 - y0)
    raise ValueError(f"Time {t} outside path [{path[0][0]}, {path[-1][0]}]")


def _min_sq_dist_closed(
    path_a: Sequence[Tuple[Fraction, Fraction, Fraction]],
    path_b: Sequence[Tuple[Fraction, Fraction, Fraction]],
    start: Fraction,
    end: Fraction,
) -> Tuple[Fraction, Fraction]:
    """Independent exact piecewise-quadratic minimum of ||A(t) - B(t)||^2 on [start, end]."""
    knots = sorted({start, end} | {k[0] for p in (path_a, path_b) for k in p if start < k[0] < end})
    best_t: Optional[Fraction] = None
    best_d2: Optional[Fraction] = None

    def _consider(t_cand: Fraction) -> None:
        nonlocal best_t, best_d2
        ax, ay = _eval_piecewise_linear(path_a, t_cand)
        bx, by = _eval_piecewise_linear(path_b, t_cand)
        dx, dy = ax - bx, ay - by
        d2 = dx * dx + dy * dy
        if best_d2 is None or d2 < best_d2 or (d2 == best_d2 and t_cand < best_t):  # type: ignore[operator]
            best_d2 = d2
            best_t = t_cand

    for t_k in knots:
        _consider(t_k)

    for lo, hi in zip(knots, knots[1:]):
        ax0, ay0 = _eval_piecewise_linear(path_a, lo)
        bx0, by0 = _eval_piecewise_linear(path_b, lo)
        ax1, ay1 = _eval_piecewise_linear(path_a, hi)
        bx1, by1 = _eval_piecewise_linear(path_b, hi)
        dx0, dy0 = ax0 - bx0, ay0 - by0
        vx = ((ax1 - bx1) - dx0) / (hi - lo)
        vy = ((ay1 - by1) - dy0) / (hi - lo)
        v2 = vx * vx + vy * vy
        if v2 > 0:
            tau = -(dx0 * vx + dy0 * vy) / v2
            if 0 < tau < (hi - lo):
                _consider(lo + tau)

    assert best_t is not None and best_d2 is not None
    return best_t, best_d2


def independent_check_control(
    ball_path: Sequence[Sequence[Any]],
    holder_path: Sequence[Sequence[Any]],
    opponent_paths: Mapping[str, Sequence[Sequence[Any]]],
    start: Any,
    end: Any,
    contact_radius: Any,
) -> Dict[str, Any]:
    """Independent reference exact control check on [start, end]."""
    s_q, e_q, r_q = _q(start), _q(end), _q(contact_radius)
    bp = tuple((_q(k[0]), _q(k[1]), _q(k[2])) for k in ball_path)
    hp = tuple((_q(k[0]), _q(k[1]), _q(k[2])) for k in holder_path)
    opps = {oid: tuple((_q(k[0]), _q(k[1]), _q(k[2])) for k in p) for oid, p in opponent_paths.items()}

    knots = sorted({s_q, e_q} | {k[0] for p in (bp, hp) for k in p if s_q < k[0] < e_q})
    for t_k in knots:
        if _eval_piecewise_linear(bp, t_k) != _eval_piecewise_linear(hp, t_k):
            return {"status": "INVALID", "reason": "Ball does not equal holder throughout control", "mismatch_time": str(t_k)}

    r2 = r_q * r_q
    for oid, op in sorted(opps.items()):
        t_min, d2_min = _min_sq_dist_closed(bp, op, s_q, e_q)
        if d2_min <= r2:
            return {"status": "INVALID", "reason": "Opponent contact blocks uncontested control", "opponent": oid, "time": str(t_min)}

    return {"status": "VALID", "reason": "Exact control clear"}


def independent_check_flight(
    ball_path: Sequence[Sequence[Any]],
    receiver_path: Sequence[Sequence[Any]],
    opponent_paths: Mapping[str, Sequence[Sequence[Any]]],
    release: Any,
    receive: Any,
    contact_radius: Any,
    capture_speed_limit: Any,
) -> Dict[str, Any]:
    """Independent reference exact flight check on [release, receive]."""
    s_q, e_q, r_q, cap_q = _q(release), _q(receive), _q(contact_radius), _q(capture_speed_limit)
    bp = tuple((_q(k[0]), _q(k[1]), _q(k[2])) for k in ball_path)
    rp = tuple((_q(k[0]), _q(k[1]), _q(k[2])) for k in receiver_path)
    opps = {oid: tuple((_q(k[0]), _q(k[1]), _q(k[2])) for k in p) for oid, p in opponent_paths.items()}

    if e_q <= s_q:
        return {"status": "INVALID", "reason": "Non-positive flight duration"}
    p_start = _eval_piecewise_linear(bp, s_q)
    p_end = _eval_piecewise_linear(bp, e_q)
    if p_start == p_end:
        return {"status": "INVALID", "reason": "Zero displacement flight"}

    vx = (p_end[0] - p_start[0]) / (e_q - s_q)
    vy = (p_end[1] - p_start[1]) / (e_q - s_q)
    for k in bp:
        if s_q < k[0] < e_q:
            exp_x = p_start[0] + vx * (k[0] - s_q)
            exp_y = p_start[1] + vy * (k[0] - s_q)
            if (k[1], k[2]) != (exp_x, exp_y):
                return {"status": "INVALID", "reason": "Non-affine interior bend"}

    if p_end != _eval_piecewise_linear(rp, e_q):
        return {"status": "INVALID", "reason": "Reception centres differ"}

    # Incoming left-limit velocity of receiver at e_q
    left_t = max(k[0] for k in rp if k[0] < e_q)
    rp_left = _eval_piecewise_linear(rp, left_t)
    rp_end = _eval_piecewise_linear(rp, e_q)
    rvx = (rp_end[0] - rp_left[0]) / (e_q - left_t)
    rvy = (rp_end[1] - rp_left[1]) / (e_q - left_t)
    rel_vx, rel_vy = vx - rvx, vy - rvy
    rel_speed_sq = rel_vx * rel_vx + rel_vy * rel_vy
    if rel_speed_sq > cap_q * cap_q:
        return {"status": "INVALID", "reason": "Incoming relative speed exceeds capture limit", "relative_speed_squared": str(rel_speed_sq)}

    r2 = r_q * r_q
    for oid, op in sorted(opps.items()):
        t_min, d2_min = _min_sq_dist_closed(bp, op, s_q, e_q)
        if d2_min <= r2:
            return {"status": "INVALID", "reason": "Opponent contact during flight", "opponent": oid, "time": str(t_min)}

    return {"status": "VALID", "reason": "Exact flight clear", "relative_speed_squared": str(rel_speed_sq)}


def enumerate_two_pass_timing_grid(
    horizon: Fraction,
    *,
    time_step: Fraction = Fraction(1, 20),
    min_dwell: Fraction = Fraction(1, 5),
    first_release: Fraction = Fraction(0, 1),
) -> List[Tuple[Fraction, Fraction, Fraction, Fraction]]:
    """Enumerate valid two-pass timing tuples (r1, c1, r2, c2) on time_step grid."""
    if horizon <= 0:
        return []
    steps: List[Fraction] = []
    cur = Fraction(0)
    while cur <= horizon:
        steps.append(cur)
        cur += time_step

    valid: List[Tuple[Fraction, Fraction, Fraction, Fraction]] = []
    r1 = first_release
    for c1 in steps:
        if c1 <= r1:
            continue
        for r2 in steps:
            if r2 - c1 < min_dwell:
                continue
            for c2 in steps:
                if c2 <= r2 or horizon - c2 < min_dwell:
                    continue
                valid.append((r1, c1, r2, c2))
    return valid
