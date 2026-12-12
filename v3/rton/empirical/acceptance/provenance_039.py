"""Measurement-derived provenance & synthetic-only admission guard (R09 / Batch 04-II).

Resolves the measurement-derived proposal admission contract without modifying
the frozen quality gate (`v3.rton.quality_gate.adapter`) or any frozen
RTON-toy.1.1 modules.

Epistemic & Operational Separation:
1. Measured Prefix (`rton.empirical.prefix.v1`):
   Causal tracking observations (`<= cutoff_s`), never physical truth.
2. Diagnostics (`v3.rton.kinematics.quality`):
   Float-space causal diagnostics (`diagnostic_only=True`, `certified_trajectory=False`).
3. Explicit Rational Hypothetical Model Construction
   (`rton.empirical.world_bundle.v1` + `rton.empirical.candidate_bundle.v1`):
   Measurement-derived quantized CV lattice models (`prefix_measurement_derived`,
   `inferred_from_measurements=True`), strictly distinct from independently
   declared toy scenarios (`explicit_rational_declaration`).
4. Assumptions & Explicit Approval (`rton.empirical.admission_approval.v1`):
   Synthetic-only explicit hash-bound, time-bounded, commit-bound approval.
   Real tracking sources remain unconditionally `BLOCKED_EVALUATION`.
5. Exact Certification of Declared Scenario Only (`RTON-toy.1.1`):
   Admits ONLY synthetic scenario feasibility checks; never claims actual
   tracking truth, empirical validation, calibrated uncertainty, or real
   football pass/possession success.

Zero eager imports from concurrent/moving R08-B or R09-A/B modules.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import importlib
import json
import math
import re
from collections.abc import Mapping, Sequence
from fractions import Fraction
from typing import Any, Callable, Dict, List, Optional, Tuple, Union

from v3.rton.engine.contract_v1_1 import validate_plan as validate_frozen_production_plan
from v3.rton.kinematics.quality import (
    QUALITY_API_VERSION,
    QualityConfig,
    assess_toy_world_flags,
)

PROVENANCE_ADMISSION_SCHEMA_VERSION = "rton.empirical.provenance_admission.v1"
ADMISSION_APPROVAL_SCHEMA_VERSION = "rton.empirical.admission_approval.v1"
PREFIX_SCHEMA_VERSION = "rton.empirical.prefix.v1"
WORLD_BUNDLE_SCHEMA_VERSION = "rton.empirical.world_bundle.v1"
CANDIDATE_BUNDLE_SCHEMA_VERSION = "rton.empirical.candidate_bundle.v1"

PROPOSAL_ORIGIN_MEASUREMENT_DERIVED = "prefix_measurement_derived"
PROPOSAL_ORIGIN_EXPLICIT_DECLARATION = "explicit_rational_declaration"

EXPECTED_WORLD_IDS: Tuple[str, ...] = (
    "nominal",
    "pos_px",
    "pos_nx",
    "pos_py",
    "pos_ny",
    "vel_px",
    "vel_nx",
    "vel_py",
    "vel_ny",
)

EXPECTED_NINE_WORLD_SHIFTS: Tuple[Tuple[str, str, Fraction, Fraction], ...] = (
    ("nominal", "nominal", Fraction(0), Fraction(0)),
    ("pos_px", "position", Fraction(1, 4), Fraction(0)),
    ("pos_nx", "position", Fraction(-1, 4), Fraction(0)),
    ("pos_py", "position", Fraction(0), Fraction(1, 4)),
    ("pos_ny", "position", Fraction(0), Fraction(-1, 4)),
    ("vel_px", "velocity", Fraction(1, 4), Fraction(0)),
    ("vel_nx", "velocity", Fraction(-1, 4), Fraction(0)),
    ("vel_py", "velocity", Fraction(0), Fraction(1, 4)),
    ("vel_ny", "velocity", Fraction(0), Fraction(-1, 4)),
)

EXPECTED_TOY_CONFIG_RATIONALS: Dict[str, str] = {
    "contact_radius": "1/2",
    "capture_speed_limit": "12/1",
    "min_dwell": "1/5",
}

REAL_MATCH_IDS = frozenset({"DFL-MAT-J03WMX", "metrica_game_1"})
VALID_COHORTS = frozenset(
    {
        "strict_context_confirmed",
        "assumption_conditional_context_unknown",
        "excluded_ineligible",
    }
)
VALID_ELIGIBILITY = frozenset({"ELIGIBLE", "EXCLUDED", "BLOCKED"})

_CANONICAL_RATIONAL_RE = re.compile(r"^(?:0|-?[1-9][0-9]*)/[1-9][0-9]*$", re.ASCII)
_FORBIDDEN_ANCHOR_CHARS = frozenset({"|", "\r", "\n", "\t", "\0"})

FUTURE_REAL_DATA_REQUIREMENTS: Dict[str, Any] = {
    "real_data_status": "BLOCKED_EVALUATION",
    "r09_authorization": "synthetic_infrastructure_completion_only",
    "required_owner_signoffs": [
        "BL-1: Owner-approved versioned measurement-derived provenance admission contract",
        "BL-2: Authoritative source rights, stable declared 11v11 roster rule, hypothetical holder policy, Euclidean direction-neutrality",
        "BL-3: Verified bounded-window I/O proof on event-free .npy sidecar or verified ZIP_STORED offset reader (compressed .npz blocked)",
        "BL-4: Preregistered IDSSE-only pilot scope & parameter lock (<=10 anchors, <=17280 pairs/method, <=34560 baseline blocks, H in {2/5,1,2}, 1 worker, 2 GiB, 60s/anchor, 30 min)",
        "BL-5: Post-freeze cross-module acceptance gate pass across frozen R08-B and R09-A/B modules",
    ],
    "causal_anchor_requirements": [
        "ball_in_play == active",
        "ball_z_m <= 3/10 m (ground_confirmed)",
        "zero future frames (> cutoff_s) and zero event payload exposure",
    ],
}

LazyCallable = Union[Callable[..., Any], str]


def resolve_lazy_callable(target: LazyCallable) -> Callable[..., Any]:
    """Resolve a callable or ``'module.path:attr'`` target lazily without eager imports."""
    if callable(target):
        return target
    if type(target) is not str or ":" not in target:
        raise ValueError(f"Expected callable or 'module:attr', got {target!r}")
    mod_name, attr_name = target.split(":", 1)
    mod = importlib.import_module(mod_name.strip())
    fn = getattr(mod, attr_name.strip())
    if not callable(fn):
        raise TypeError(f"Resolved attribute {target!r} is not callable")
    return fn


def load_json_no_duplicate_keys(raw_json: str) -> Any:
    """Parse JSON string while rejecting any duplicate object keys fail-closed."""
    if type(raw_json) is not str:
        raise TypeError("raw_json must be str")

    def _reject_duplicates(pairs: List[Tuple[str, Any]]) -> Dict[str, Any]:
        obj: Dict[str, Any] = {}
        for key, val in pairs:
            if key in obj:
                raise ValueError(f"DUPLICATE_JSON_KEY:{key!r}")
            obj[key] = val
        return obj

    return json.loads(raw_json, object_pairs_hook=_reject_duplicates)


def _to_json_native(value: Any) -> Any:
    """Normalize read-only Mapping/tuple structures into canonical JSON-compatible values."""
    if value is None or type(value) in (bool, int, str):
        return value
    if type(value) is float:
        if not math.isfinite(value):
            raise ValueError(f"Non-finite float forbidden in canonical JSON: {value!r}")
        return value
    if isinstance(value, Fraction):
        return f"{value.numerator}/{value.denominator}"
    if isinstance(value, Mapping):
        out: Dict[str, Any] = {}
        for k, v in value.items():
            if type(k) is not str:
                raise ValueError(f"Canonical JSON requires str keys, got {type(k).__name__}")
            out[k] = _to_json_native(v)
        return out
    if isinstance(value, (list, tuple)):
        return [_to_json_native(item) for item in value]
    raise ValueError(f"Unsupported type in canonical JSON: {type(value).__name__}")


def canonical_json_str(obj: Any) -> str:
    """Serialize mapping/sequence to sorted compact UTF-8 canonical JSON."""
    native = _to_json_native(obj)
    return json.dumps(native, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False)


def compute_canonical_sha256(obj: Any) -> str:
    """Return SHA-256 hex digest of canonical JSON representation."""
    return hashlib.sha256(canonical_json_str(obj).encode("utf-8")).hexdigest()


def compute_canonical_plan_id(plan_without_id: Mapping[str, Any]) -> Tuple[str, str]:
    """Compute canonical JSON and SHA-256 plan ID excluding ``'id'``."""
    payload = {k: v for k, v in plan_without_id.items() if k != "id"}
    canon = canonical_json_str(payload)
    return canon, hashlib.sha256(canon.encode("utf-8")).hexdigest()


def is_canonical_rational_str(value: Any) -> bool:
    """Return True iff ``value`` is canonical reduced ``'n/d'`` (d > 0, gcd(|n|, d) == 1)."""
    if type(value) is not str:
        return False
    if not _CANONICAL_RATIONAL_RE.fullmatch(value):
        return False
    num_s, den_s = value.split("/")
    num = int(num_s)
    den = int(den_s)
    return den > 0 and math.gcd(abs(num), den) == 1


def parse_canonical_rational_str(value: Any, *, field_name: str = "value") -> Fraction:
    """Parse strict canonical reduced rational string, rejecting floats/bools/unreduced."""
    if not is_canonical_rational_str(value):
        raise ValueError(f"{field_name} must be canonical reduced 'n/d' string, got {value!r}")
    return Fraction(value)


def format_canonical_rational(value: Fraction) -> str:
    """Format exact Fraction as canonical reduced ``'n/d'`` string."""
    if not isinstance(value, Fraction):
        raise TypeError(f"Expected Fraction, got {type(value).__name__}")
    return f"{value.numerator}/{value.denominator}"


def _validate_anchor_component(value: Any, *, field_name: str) -> Optional[str]:
    if type(value) is not str or not value:
        return f"INVALID_{field_name.upper()}:must_be_nonempty_str"
    if value.strip() != value:
        return f"INVALID_{field_name.upper()}:leading_or_trailing_whitespace"
    if any(ch in _FORBIDDEN_ANCHOR_CHARS for ch in value):
        return f"DELIMITER_FORBIDDEN_IN_{field_name.upper()}:{value!r}"
    return None


def build_canonical_anchor_key(match_id: str, period: str, source_frame_id: str) -> str:
    """Build unambiguous ``match_id|period|source_frame_id`` rejecting delimiters/whitespace."""
    for fname, fval in (("match_id", match_id), ("period", period), ("source_frame_id", source_frame_id)):
        err = _validate_anchor_component(fval, field_name=fname)
        if err is not None:
            raise ValueError(err)
    return f"{match_id}|{period}|{source_frame_id}"


def parse_canonical_anchor_key(anchor_key: Any) -> Tuple[str, str, str]:
    """Parse and validate canonical ``match_id|period|source_frame_id`` key."""
    if type(anchor_key) is not str or not anchor_key:
        raise ValueError("INVALID_ANCHOR_KEY:must_be_nonempty_str")
    parts = anchor_key.split("|")
    if len(parts) != 3:
        raise ValueError(f"INVALID_ANCHOR_KEY:expected_3_pipe_delimited_parts:{anchor_key!r}")
    for fname, fval in zip(("match_id", "period", "source_frame_id"), parts):
        err = _validate_anchor_component(fval, field_name=fname)
        if err is not None:
            raise ValueError(err)
    return parts[0], parts[1], parts[2]


def _append_unique(items: List[str], code: str) -> None:
    if code not in items:
        items.append(code)


def _contains_events_key(obj: Any) -> bool:
    """Recursively detect forbidden ``'events'`` payload keys in prefix/bundles."""
    if isinstance(obj, Mapping):
        if "events" in obj:
            return True
        return any(_contains_events_key(v) for v in obj.values())
    if isinstance(obj, (list, tuple)):
        return any(_contains_events_key(item) for item in obj)
    return False


def _validate_roster_mapping(
    roster: Any,
    *,
    require_full_11v11: bool = False,
) -> Tuple[bool, List[str], Dict[str, str]]:
    errors: List[str] = []
    if not isinstance(roster, Mapping) or len(roster) == 0:
        return False, ["ROSTER_MISSING_OR_EMPTY"], {}

    clean: Dict[str, str] = {}
    normalized_seen: set[str] = set()
    teams: Dict[str, int] = {}

    for pid, tid in roster.items():
        if type(pid) is not str or not pid or type(tid) is not str or not tid:
            _append_unique(errors, f"INVALID_ROSTER_ENTRY:{pid!r}->{tid!r}")
            continue
        norm_pid = pid.strip()
        if not norm_pid or norm_pid != pid:
            _append_unique(errors, f"WHITESPACE_PLAYER_ID_FORBIDDEN:{pid!r}")
            continue
        if norm_pid in normalized_seen:
            _append_unique(errors, f"DUPLICATE_PLAYER_ID:{pid!r}")
            continue
        if tid.strip() != tid:
            _append_unique(errors, f"WHITESPACE_TEAM_ID_FORBIDDEN:{tid!r}")
            continue
        normalized_seen.add(norm_pid)
        clean[pid] = tid
        teams[tid] = teams.get(tid, 0) + 1

    if len(teams) != 2:
        _append_unique(errors, f"ROSTER_REQUIRES_EXACTLY_2_TEAMS:found_{len(teams)}")
    if require_full_11v11 and sorted(teams.values()) != [11, 11]:
        _append_unique(errors, f"ROSTER_NOT_11V11:{sorted(teams.values())}")
    return len(errors) == 0, errors, clean


def _extract_context_fields(context: Mapping[str, Any]) -> Dict[str, Any]:
    """Extract normalized context fields across R08-B nested and R08-D flat layouts."""
    state = context.get("state") if isinstance(context.get("state"), Mapping) else {}
    exp_assump = (
        context.get("explicit_assumptions")
        if isinstance(context.get("explicit_assumptions"), Mapping)
        else {}
    )
    obs_ev = context.get("observed_evidence") if isinstance(context.get("observed_evidence"), Mapping) else {}
    pref_qual = context.get("prefix_quality") if isinstance(context.get("prefix_quality"), Mapping) else {}
    holder_ev = context.get("holder_evidence") if isinstance(context.get("holder_evidence"), Mapping) else {}

    def _pick(key: str, *sources: Mapping[str, Any]) -> Any:
        for src in sources:
            if key in src:
                return src[key]
        return None

    return {
        "assumption_conditional": _pick("assumption_conditional", exp_assump, context),
        "roster_membership_status": _pick("roster_membership_status", state, context),
        "attack_direction_status": _pick("attack_direction_status", state, context),
        "ball_z_status": _pick("ball_z_status", state, obs_ev, context),
        "ball_in_play_status": _pick("ball_in_play_status", state, obs_ev, context),
        "pitch_status": _pick("pitch_status", state, obs_ev, context),
        "prefix_quality": pref_qual,
        "holder_evidence": holder_ev,
        "observed_evidence": obs_ev,
        "explicit_assumptions": exp_assump,
        "state": state,
    }


def _prefix_frames_to_quality_samples(
    frames: Sequence[Mapping[str, Any]],
    roster: Mapping[str, str],
    period_str: str,
) -> Dict[str, List[Dict[str, Any]]]:
    period_int = int(period_str) if period_str.isdigit() else 1
    out: Dict[str, List[Dict[str, Any]]] = {pid: [] for pid in roster}
    for fr in frames:
        t_q = parse_canonical_rational_str(fr["t_s"], field_name="t_s")
        players = fr["players"]
        for pid in roster:
            p_obs = players[pid]
            x_raw = p_obs.get("x_m")
            y_raw = p_obs.get("y_m")
            x_q = parse_canonical_rational_str(x_raw, field_name="x_m") if x_raw is not None else None
            y_q = parse_canonical_rational_str(y_raw, field_name="y_m") if y_raw is not None else None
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


def guard_frozen_quality_gate_handoff(
    proposal_origin: Any,
    *,
    inferred_from_measurements: Optional[bool] = None,
) -> Tuple[bool, str]:
    """Ensure measurement-derived proposals never masquerade as independent declarations."""
    if proposal_origin == PROPOSAL_ORIGIN_MEASUREMENT_DERIVED:
        if inferred_from_measurements is False:
            return False, "PROVENANCE_MASQUERADE_INFERRED_FALSE"
        return False, "FORBIDDEN_RELABELING_MEASUREMENT_AS_INDEPENDENT"
    if proposal_origin == PROPOSAL_ORIGIN_EXPLICIT_DECLARATION:
        if inferred_from_measurements is True:
            return False, "INCONSISTENT_EXPLICIT_DECLARATION_INFERRED_TRUE"
        return True, "ALLOWED_EXPLICIT_RATIONAL_DECLARATION"
    return False, f"UNSUPPORTED_PROPOSAL_ORIGIN:{proposal_origin!r}"


def validate_prefix_for_admission(
    prefix: Any,
    *,
    require_full_11v11: bool = False,
    run_fresh_kinematics: bool = True,
) -> Dict[str, Any]:
    """Validate an ``rton.empirical.prefix.v1`` handoff for synthetic-only admission.

    Does NOT mutate ``prefix``. Blocks real sources and never forces ``quality_ok``.
    """
    reasons: List[str] = []
    if not isinstance(prefix, Mapping):
        return {
            "valid": False,
            "status": "REJECTED_INVALID_INPUT",
            "blocked": True,
            "reason_codes": ["PREFIX_NOT_MAPPING"],
            "anchor_key": None,
            "prefix_digest_sha256": None,
        }

    if _contains_events_key(prefix):
        _append_unique(reasons, "EVENT_LEAKAGE_FORBIDDEN")

    if prefix.get("schema_version") != PREFIX_SCHEMA_VERSION:
        _append_unique(reasons, f"UNSUPPORTED_SCHEMA_VERSION:{prefix.get('schema_version')!r}")

    source_kind = prefix.get("source_kind")
    match_id = prefix.get("match_id")
    period = prefix.get("period")
    source_frame_id = prefix.get("source_frame_id")

    provenance = prefix.get("source_provenance")
    if not isinstance(provenance, Mapping):
        _append_unique(reasons, "MISSING_SOURCE_PROVENANCE")
        prov_map: Mapping[str, Any] = {}
    else:
        prov_map = provenance
        if provenance.get("future_information_used") is True:
            _append_unique(reasons, "FUTURE_INFORMATION_USED_FORBIDDEN")
        if provenance.get("events_exposed") is True:
            _append_unique(reasons, "EVENT_LEAKAGE_FORBIDDEN")
        if provenance.get("observation_encoding_is_physical_truth") is True:
            _append_unique(reasons, "OBSERVATION_CANNOT_CLAIM_PHYSICAL_TRUTH")
        if provenance.get("source_kind") is not None and provenance.get("source_kind") != source_kind:
            _append_unique(reasons, "SOURCE_KIND_PROVENANCE_MISMATCH")

    real_source_detected = (
        source_kind != "synthetic_fixture"
        or match_id in REAL_MATCH_IDS
        or prov_map.get("derived_from_real_match") is True
    )
    if real_source_detected:
        _append_unique(reasons, "BLOCKED_EVALUATION")
        _append_unique(reasons, "REAL_SOURCE_BLOCKED_IN_R09")

    eligibility = prefix.get("eligibility")
    cohort = prefix.get("cohort")
    if eligibility not in VALID_ELIGIBILITY:
        _append_unique(reasons, f"INVALID_ELIGIBILITY:{eligibility!r}")
    if cohort not in VALID_COHORTS:
        _append_unique(reasons, f"INVALID_COHORT:{cohort!r}")

    if eligibility == "BLOCKED":
        _append_unique(reasons, "BLOCKED_EVALUATION")
        _append_unique(reasons, "PREFIX_ELIGIBILITY_BLOCKED")
    elif eligibility == "EXCLUDED" or cohort == "excluded_ineligible":
        _append_unique(reasons, "PREFIX_EXCLUDED_INELIGIBLE")

    anchor_key: Optional[str] = None
    try:
        anchor_key = build_canonical_anchor_key(match_id, period, source_frame_id)  # type: ignore[arg-type]
    except ValueError as exc:
        _append_unique(reasons, str(exc))

    try:
        prefix_digest = compute_canonical_sha256(prefix)
    except ValueError as exc:
        _append_unique(reasons, f"NON_CANONICAL_PREFIX_PAYLOAD:{exc}")
        prefix_digest = None

    if real_source_detected or eligibility == "BLOCKED":
        return {
            "valid": False,
            "status": "BLOCKED_EVALUATION",
            "blocked": True,
            "reason_codes": reasons,
            "anchor_key": anchor_key,
            "prefix_digest_sha256": prefix_digest,
        }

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
    for req in required_keys:
        if req not in prefix:
            _append_unique(reasons, f"MISSING_REQUIRED_KEY:{req}")

    cutoff_q: Optional[Fraction] = None
    try:
        cutoff_q = parse_canonical_rational_str(prefix.get("cutoff_s"), field_name="cutoff_s")
        if cutoff_q < 0:
            _append_unique(reasons, "NEGATIVE_CUTOFF_S")
    except ValueError:
        _append_unique(reasons, f"INVALID_CUTOFF_S:{prefix.get('cutoff_s')!r}")

    roster_ok, roster_errs, clean_roster = _validate_roster_mapping(
        prefix.get("roster"), require_full_11v11=require_full_11v11
    )
    for err in roster_errs:
        _append_unique(reasons, err)

    holder_id = prefix.get("holder_id")
    if eligibility == "ELIGIBLE":
        if type(holder_id) is not str or not holder_id or (roster_ok and holder_id not in clean_roster):
            _append_unique(reasons, f"INVALID_HOLDER_ID:{holder_id!r}")
    elif holder_id is not None and (type(holder_id) is not str or not holder_id or (roster_ok and holder_id not in clean_roster)):
        _append_unique(reasons, f"INVALID_HOLDER_ID:{holder_id!r}")

    rc = prefix.get("reason_codes")
    if not isinstance(rc, (list, tuple)) or len(rc) == 0 or any(type(x) is not str or not x for x in rc):
        _append_unique(reasons, "INVALID_REASON_CODES")

    context = prefix.get("context")
    if not isinstance(context, Mapping):
        _append_unique(reasons, "MISSING_OR_INVALID_CONTEXT")
    else:
        ctx = _extract_context_fields(context)
        if cohort == "assumption_conditional_context_unknown":
            if ctx["assumption_conditional"] is not True:
                _append_unique(reasons, "CONDITIONAL_COHORT_REQUIRES_ASSUMPTION_CONDITIONAL")
        elif cohort == "strict_context_confirmed" and eligibility == "ELIGIBLE":
            if ctx["roster_membership_status"] != "provider_documented":
                _append_unique(reasons, "STRICT_COHORT_REQUIRES_PROVIDER_ROSTER")
            if ctx["attack_direction_status"] not in ("provider_documented", "user_confirmed"):
                _append_unique(reasons, "STRICT_COHORT_REQUIRES_CONFIRMED_DIRECTION")
            if ctx["ball_z_status"] != "ground_confirmed":
                _append_unique(reasons, "STRICT_COHORT_REQUIRES_GROUND_BALL")
            if ctx["ball_in_play_status"] != "active":
                _append_unique(reasons, "STRICT_COHORT_REQUIRES_ACTIVE_BALL")
            if ctx["pitch_status"] != "provider_documented":
                _append_unique(reasons, "STRICT_COHORT_REQUIRES_DOCUMENTED_PITCH")

        pq = ctx["prefix_quality"]
        if pq:
            if pq.get("diagnostic_only") is not True or pq.get("certified_trajectory") is not False:
                _append_unique(reasons, "PREFIX_QUALITY_MUST_BE_DIAGNOSTIC_ONLY")
            if pq.get("prefix_complete") is not True:
                _append_unique(reasons, "PREFIX_QUALITY_NOT_COMPLETE")
            if pq.get("prefix_quality_ok") is not True:
                _append_unique(reasons, "PREFIX_QUALITY_NOT_OK")
            if pq.get("gross_step_flagged") is True:
                _append_unique(reasons, "PREFIX_GROSS_STEP_FLAGGED")
        elif not run_fresh_kinematics:
            _append_unique(reasons, "MISSING_PREFIX_QUALITY_DIAGNOSTICS")

    frames = prefix.get("frames")
    frames_struct_ok = True
    if not isinstance(frames, (list, tuple)):
        _append_unique(reasons, "FRAMES_NOT_SEQUENCE")
        frames_struct_ok = False
    else:
        if eligibility == "ELIGIBLE" and len(frames) == 0:
            _append_unique(reasons, "ELIGIBLE_REQUIRES_NONEMPTY_FRAMES")
            frames_struct_ok = False
        seen_fids: set[str] = set()
        prev_t: Optional[Fraction] = None
        for idx, fr in enumerate(frames):
            if not isinstance(fr, Mapping):
                _append_unique(reasons, f"FRAME_{idx}_NOT_MAPPING")
                frames_struct_ok = False
                continue
            fid = fr.get("source_frame_id")
            if type(fid) is not str or not fid or fid.strip() != fid:
                _append_unique(reasons, f"FRAME_{idx}_INVALID_SOURCE_FRAME_ID")
                frames_struct_ok = False
            elif fid in seen_fids:
                _append_unique(reasons, f"DUPLICATE_SOURCE_FRAME_ID:{fid}")
            else:
                seen_fids.add(fid)

            if fr.get("period") != period:
                _append_unique(reasons, f"FRAME_{idx}_PERIOD_MISMATCH")

            try:
                t_q = parse_canonical_rational_str(fr.get("t_s"), field_name=f"frames[{idx}].t_s")
            except ValueError:
                _append_unique(reasons, f"FRAME_{idx}_INVALID_T_S")
                frames_struct_ok = False
                t_q = None

            if t_q is not None:
                if cutoff_q is not None and t_q > cutoff_q:
                    _append_unique(reasons, "FUTURE_INPUT_DETECTED")
                if prev_t is not None and t_q <= prev_t:
                    _append_unique(reasons, "PREFIX_NON_CHRONOLOGICAL")
                prev_t = t_q

            fplayers = fr.get("players")
            if not isinstance(fplayers, Mapping):
                _append_unique(reasons, f"FRAME_{idx}_PLAYERS_NOT_MAPPING")
                frames_struct_ok = False
            else:
                if roster_ok:
                    obs_keys = set(fplayers.keys())
                    missing = sorted(set(clean_roster.keys()) - obs_keys)
                    extra = sorted(obs_keys - set(clean_roster.keys()))
                    if missing:
                        _append_unique(reasons, f"INCOMPLETE_ROSTER_IN_FRAME_{idx}:{missing}")
                        frames_struct_ok = False
                    if extra:
                        _append_unique(reasons, f"UNDECLARED_PLAYER_IN_FRAME_{idx}:{extra}")
                        frames_struct_ok = False
                for pid, pobs in fplayers.items():
                    if not isinstance(pobs, Mapping):
                        _append_unique(reasons, f"FRAME_{idx}_PLAYER_{pid}_NOT_MAPPING")
                        frames_struct_ok = False
                        continue
                    xy_valid = pobs.get("xy_valid")
                    if type(xy_valid) is not bool:
                        _append_unique(reasons, f"FRAME_{idx}_PLAYER_{pid}_CORRUPT_XY_VALID")
                        frames_struct_ok = False
                    elif xy_valid:
                        if not is_canonical_rational_str(pobs.get("x_m")) or not is_canonical_rational_str(pobs.get("y_m")):
                            _append_unique(reasons, f"FRAME_{idx}_PLAYER_{pid}_NON_CANONICAL_COORDS")
                            frames_struct_ok = False
                    elif eligibility == "ELIGIBLE":
                        _append_unique(reasons, f"FRAME_{idx}_PLAYER_{pid}_XY_INVALID_ON_ELIGIBLE")

            ball = fr.get("ball")
            if not isinstance(ball, Mapping):
                _append_unique(reasons, f"FRAME_{idx}_BALL_NOT_MAPPING")
                frames_struct_ok = False
            else:
                b_valid = ball.get("xy_valid")
                if type(b_valid) is not bool:
                    _append_unique(reasons, f"FRAME_{idx}_BALL_CORRUPT_XY_VALID")
                elif b_valid:
                    if not is_canonical_rational_str(ball.get("x_m")) or not is_canonical_rational_str(ball.get("y_m")):
                        _append_unique(reasons, f"FRAME_{idx}_BALL_NON_CANONICAL_COORDS")
                elif eligibility == "ELIGIBLE":
                    _append_unique(reasons, f"FRAME_{idx}_BALL_XY_INVALID_ON_ELIGIBLE")
                in_play = ball.get("in_play")
                if eligibility == "ELIGIBLE" and in_play not in (True, "active"):
                    _append_unique(reasons, f"FRAME_{idx}_BALL_NOT_IN_PLAY")

        if frames and eligibility == "ELIGIBLE" and isinstance(frames[-1], Mapping):
            if frames[-1].get("source_frame_id") != source_frame_id:
                _append_unique(reasons, "ANCHOR_SOURCE_FRAME_ID_MISMATCH_LAST_FRAME")

    kinematics_flags: Optional[Dict[str, Any]] = None
    if run_fresh_kinematics and roster_ok and frames_struct_ok and isinstance(frames, (list, tuple)) and len(frames) > 0:
        samples = _prefix_frames_to_quality_samples(frames, clean_roster, str(period))
        kinematics_flags = assess_toy_world_flags(
            samples,
            roster=clean_roster,
            config=QualityConfig(),
            world_id=anchor_key or "__invalid_anchor__",
            evaluation_frame_index=-1,
        )
        if (
            kinematics_flags.get("api_version") != QUALITY_API_VERSION
            or kinematics_flags.get("diagnostic_only") is not True
            or kinematics_flags.get("certified_trajectory") is not False
        ):
            _append_unique(reasons, "CORRUPT_KINEMATICS_DIAGNOSTICS")
        if kinematics_flags.get("complete") is not True:
            _append_unique(reasons, "FRESH_KINEMATICS_INCOMPLETE")
        if kinematics_flags.get("quality_ok") is not True:
            _append_unique(reasons, "FRESH_KINEMATICS_QUALITY_NOT_OK")

    valid = len(reasons) == 0
    return {
        "valid": valid,
        "status": "PREFIX_READY" if valid else "REJECTED_PREFIX",
        "blocked": not valid,
        "reason_codes": reasons if reasons else ["OK"],
        "anchor_key": anchor_key,
        "prefix_digest_sha256": prefix_digest,
        "roster": clean_roster,
        "holder_id": holder_id,
        "kinematics_diagnostics": kinematics_flags,
    }


def _extract_exact_cv_segment(
    raw_path: Any,
    *,
    horizon: Fraction,
    player_id: str,
) -> Tuple[Optional[Tuple[Fraction, Fraction, Fraction, Fraction]], List[str]]:
    errors: List[str] = []
    if not isinstance(raw_path, (list, tuple)) or len(raw_path) != 2:
        return None, [f"PATH_MUST_HAVE_2_KNOTS:{player_id}"]
    parsed: List[Tuple[Fraction, Fraction, Fraction]] = []
    for k_idx, knot in enumerate(raw_path):
        if not isinstance(knot, (list, tuple)) or len(knot) != 3:
            return None, [f"PATH_KNOT_NOT_TRIPLE:{player_id}[{k_idx}]"]
        try:
            t_q = parse_canonical_rational_str(knot[0], field_name=f"{player_id}[{k_idx}].t")
            x_q = parse_canonical_rational_str(knot[1], field_name=f"{player_id}[{k_idx}].x")
            y_q = parse_canonical_rational_str(knot[2], field_name=f"{player_id}[{k_idx}].y")
        except ValueError as exc:
            return None, [f"NON_CANONICAL_PATH_COORD:{exc}"]
        parsed.append((t_q, x_q, y_q))

    (t0, x0, y0), (t1, x1, y1) = parsed
    if t0 != 0 or t1 != horizon:
        errors.append(f"PATH_SPAN_MISMATCH:{player_id}:[{t0},{t1}]!=[0,{horizon}]")
        return None, errors
    vx = (x1 - x0) / horizon
    vy = (y1 - y0) / horizon
    return (x0, y0, vx, vy), errors


def validate_world_bundle_provenance(
    bundle: Any,
    *,
    prefix: Optional[Mapping[str, Any]] = None,
    prefix_validation: Optional[Mapping[str, Any]] = None,
    expected_horizon_s: Optional[str] = None,
) -> Dict[str, Any]:
    """Validate ``rton.empirical.world_bundle.v1`` provenance, manifests, flags, and 9-world CV invariants."""
    reasons: List[str] = []
    if not isinstance(bundle, Mapping):
        return {
            "valid": False,
            "status": "REJECTED_INVALID_INPUT",
            "blocked": True,
            "reason_codes": ["WORLD_BUNDLE_NOT_MAPPING"],
        }

    if _contains_events_key(bundle):
        _append_unique(reasons, "EVENT_LEAKAGE_FORBIDDEN")

    if bundle.get("schema_version") != WORLD_BUNDLE_SCHEMA_VERSION:
        _append_unique(reasons, f"UNSUPPORTED_WORLD_BUNDLE_SCHEMA:{bundle.get('schema_version')!r}")

    status = bundle.get("status")
    if status == "BLOCKED_EVALUATION":
        return {
            "valid": False,
            "status": "BLOCKED_EVALUATION",
            "blocked": True,
            "reason_codes": list(bundle.get("reason_codes", ["BLOCKED_EVALUATION"])),
        }
    if status != "PROPOSALS_READY":
        _append_unique(reasons, f"INVALID_WORLD_BUNDLE_STATUS:{status!r}")

    anchor_key = bundle.get("anchor_key")
    try:
        parse_canonical_anchor_key(anchor_key)
    except ValueError as exc:
        _append_unique(reasons, str(exc))

    if prefix_validation is not None and prefix_validation.get("anchor_key") is not None:
        if anchor_key != prefix_validation["anchor_key"]:
            _append_unique(reasons, "ANCHOR_KEY_MISMATCH_WITH_PREFIX")

    horizon_s = bundle.get("horizon_s")
    horizon_q: Optional[Fraction] = None
    try:
        horizon_q = parse_canonical_rational_str(horizon_s, field_name="horizon_s")
        if horizon_q <= 0:
            _append_unique(reasons, "NONPOSITIVE_HORIZON_S")
            horizon_q = None
    except ValueError:
        _append_unique(reasons, f"INVALID_HORIZON_S:{horizon_s!r}")

    if expected_horizon_s is not None and horizon_s != expected_horizon_s:
        _append_unique(reasons, f"HORIZON_S_MISMATCH:expected_{expected_horizon_s}_got_{horizon_s!r}")

    config = bundle.get("config")
    roster_ok = False
    clean_roster: Dict[str, str] = {}
    config_digest: Optional[str] = None
    if not isinstance(config, Mapping):
        _append_unique(reasons, "MISSING_OR_INVALID_CONFIG")
    else:
        for ck in ("horizon", "contact_radius", "capture_speed_limit", "min_dwell", "roster", "max_pair_checks"):
            if ck not in config:
                _append_unique(reasons, f"CONFIG_MISSING_KEY:{ck}")
        if config.get("horizon") != horizon_s:
            _append_unique(reasons, "CONFIG_HORIZON_MISMATCH")
        for tk, tval in EXPECTED_TOY_CONFIG_RATIONALS.items():
            if config.get(tk) != tval:
                _append_unique(reasons, f"CONFIG_TOY_PARAM_MISMATCH:{tk}={config.get(tk)!r}")
        mpc = config.get("max_pair_checks")
        if type(mpc) is not int or mpc <= 0 or mpc > 576:
            _append_unique(reasons, f"INVALID_MAX_PAIR_CHECKS:{mpc!r}")

        roster_ok, r_errs, clean_roster = _validate_roster_mapping(config.get("roster"))
        for err in r_errs:
            _append_unique(reasons, err)
        if prefix is not None and isinstance(prefix.get("roster"), Mapping) and roster_ok:
            if dict(clean_roster) != dict(prefix["roster"]):
                _append_unique(reasons, "WORLD_BUNDLE_ROSTER_MISMATCH_WITH_PREFIX")
        try:
            config_digest = compute_canonical_sha256(config)
        except ValueError as exc:
            _append_unique(reasons, f"NON_CANONICAL_CONFIG:{exc}")

    holder_id = bundle.get("holder_id")
    if type(holder_id) is not str or not holder_id or (roster_ok and holder_id not in clean_roster):
        _append_unique(reasons, f"INVALID_BUNDLE_HOLDER_ID:{holder_id!r}")
    if prefix is not None and prefix.get("holder_id") != holder_id:
        _append_unique(reasons, "HOLDER_ID_MISMATCH_WITH_PREFIX")

    prov = bundle.get("provenance")
    if not isinstance(prov, Mapping):
        _append_unique(reasons, "MISSING_WORLD_BUNDLE_PROVENANCE")
    else:
        if prov.get("source_kind") != "synthetic_fixture" or prov.get("derived_from_real_match") is True:
            _append_unique(reasons, "REAL_SOURCE_OR_UNSUPPORTED_PROVENANCE")
        if prov.get("future_information_used") is True:
            _append_unique(reasons, "FUTURE_INFORMATION_USED_FORBIDDEN")
        if prov.get("events_exposed") is True:
            _append_unique(reasons, "EVENT_LEAKAGE_FORBIDDEN")

        p_origin = prov.get("proposal_origin") or prov.get("origin")
        if p_origin != PROPOSAL_ORIGIN_MEASUREMENT_DERIVED:
            _append_unique(reasons, f"UNSUPPORTED_WORLD_PROPOSAL_ORIGIN:{p_origin!r}")
        else:
            if prov.get("inferred_from_measurements") is not True:
                _append_unique(reasons, "PROVENANCE_MASQUERADE_INFERRED_FROM_MEASUREMENTS_MUST_BE_TRUE")
            if prov.get("path_origin") == PROPOSAL_ORIGIN_EXPLICIT_DECLARATION:
                _append_unique(reasons, "FORBIDDEN_RELABELING_MEASUREMENT_AS_INDEPENDENT")

        diag = prov.get("diagnostics")
        if not isinstance(diag, Mapping):
            _append_unique(reasons, "MISSING_PROVENANCE_DIAGNOSTICS")
        else:
            if diag.get("diagnostic_only") is not True or diag.get("certified_trajectory") is not False:
                _append_unique(reasons, "DIAGNOSTICS_MUST_BE_NON_CERTIFYING")
            if diag.get("quality_ok") is not True or diag.get("complete") is not True:
                _append_unique(reasons, "PROVENANCE_DIAGNOSTICS_FAILED")

        bound_prefix_digest = prov.get("source_prefix_digest_sha256") or prov.get("prefix_digest_sha256")
        if type(bound_prefix_digest) is not str or len(bound_prefix_digest) != 64:
            _append_unique(reasons, "MISSING_SOURCE_PREFIX_DIGEST")
        elif prefix_validation is not None and prefix_validation.get("prefix_digest_sha256"):
            if bound_prefix_digest != prefix_validation["prefix_digest_sha256"]:
                _append_unique(reasons, "TAMPERED_OR_MISMATCHED_PREFIX_DIGEST")

    worlds = bundle.get("worlds")
    worlds_digest: Optional[str] = None
    nom_cv: Optional[Dict[str, Tuple[Fraction, Fraction, Fraction, Fraction]]] = None
    if not isinstance(worlds, (list, tuple)):
        _append_unique(reasons, "MISSING_OR_INVALID_WORLDS_LIST")
    else:
        try:
            worlds_digest = compute_canonical_sha256(worlds)
        except ValueError as exc:
            _append_unique(reasons, f"NON_CANONICAL_WORLDS:{exc}")
        if len(worlds) != 9:
            _append_unique(reasons, f"EXPECTED_9_WORLDS_GOT_{len(worlds)}")

        seen_wids: set[str] = set()
        focal_team = clean_roster.get(holder_id) if (roster_ok and isinstance(holder_id, str)) else None
        focal_ids = sorted(pid for pid, tid in clean_roster.items() if tid == focal_team) if focal_team else []
        opp_ids = sorted(pid for pid, tid in clean_roster.items() if tid != focal_team) if focal_team else []

        for idx, world in enumerate(worlds):
            if not isinstance(world, Mapping):
                _append_unique(reasons, f"WORLD_{idx}_NOT_MAPPING")
                continue
            wid = world.get("id")
            if type(wid) is not str or not wid:
                _append_unique(reasons, f"WORLD_{idx}_INVALID_ID")
            else:
                if wid in seen_wids:
                    _append_unique(reasons, f"DUPLICATE_WORLD_ID:{wid}")
                seen_wids.add(wid)
                if idx < len(EXPECTED_WORLD_IDS) and wid != EXPECTED_WORLD_IDS[idx]:
                    _append_unique(reasons, f"WORLD_{idx}_ORDER_MISMATCH:expected_{EXPECTED_WORLD_IDS[idx]}_got_{wid}")

            w_comp = world.get("complete")
            w_qual = world.get("quality_ok")
            if type(w_comp) is not bool or type(w_qual) is not bool:
                _append_unique(reasons, f"WORLD_{idx}_CORRUPT_STATE_FLAG")
            else:
                if w_comp is False:
                    _append_unique(reasons, f"WORLD_{idx}_COMPLETE_FALSE")
                if w_qual is False:
                    _append_unique(reasons, f"WORLD_{idx}_QUALITY_OK_FALSE")

            pp = world.get("player_paths")
            if not isinstance(pp, Mapping):
                _append_unique(reasons, f"WORLD_{idx}_PLAYER_PATHS_NOT_MAPPING")
                continue
            if roster_ok:
                obs_ids = set(pp.keys())
                exp_ids = set(clean_roster.keys())
                if obs_ids != exp_ids:
                    _append_unique(reasons, f"WORLD_{idx}_ROSTER_MISMATCH")
                    continue
                if horizon_q is not None:
                    cur_cv: Dict[str, Tuple[Fraction, Fraction, Fraction, Fraction]] = {}
                    path_ok = True
                    for pid in sorted(exp_ids):
                        seg, p_errs = _extract_exact_cv_segment(pp[pid], horizon=horizon_q, player_id=pid)
                        if seg is None:
                            for pe in p_errs:
                                _append_unique(reasons, pe)
                            path_ok = False
                        else:
                            cur_cv[pid] = seg
                    if path_ok:
                        if idx == 0:
                            nom_cv = cur_cv
                        elif nom_cv is not None and idx < len(EXPECTED_NINE_WORLD_SHIFTS):
                            _, shift_kind, dx_s, dy_s = EXPECTED_NINE_WORLD_SHIFTS[idx]
                            for pid in focal_ids:
                                if cur_cv[pid] != nom_cv[pid]:
                                    _append_unique(reasons, f"WORLD_{idx}_FOCAL_PATH_NOT_SHARED:{pid}")
                            for pid in opp_ids:
                                nx, ny, nvx, nvy = nom_cv[pid]
                                if shift_kind == "position":
                                    exp = (nx + dx_s, ny + dy_s, nvx, nvy)
                                elif shift_kind == "velocity":
                                    exp = (nx, ny, nvx + dx_s, nvy + dy_s)
                                else:
                                    exp = (nx, ny, nvx, nvy)
                                if cur_cv[pid] != exp:
                                    _append_unique(reasons, f"WORLD_{idx}_OPPONENT_SHIFT_MISMATCH:{pid}")

    nom_states = bundle.get("nominal_states")
    if not isinstance(nom_states, Mapping):
        _append_unique(reasons, "MISSING_OR_INVALID_NOMINAL_STATES")
    elif roster_ok:
        if set(nom_states.keys()) != set(clean_roster.keys()):
            _append_unique(reasons, "NOMINAL_STATES_ROSTER_MISMATCH")
        elif nom_cv is not None:
            for pid, st in nom_states.items():
                if not isinstance(st, Mapping):
                    _append_unique(reasons, f"NOMINAL_STATE_{pid}_NOT_MAPPING")
                    continue
                try:
                    sx = parse_canonical_rational_str(st.get("x_m"), field_name=f"nominal_states.{pid}.x_m")
                    sy = parse_canonical_rational_str(st.get("y_m"), field_name=f"nominal_states.{pid}.y_m")
                    svx = parse_canonical_rational_str(st.get("vx_mps"), field_name=f"nominal_states.{pid}.vx_mps")
                    svy = parse_canonical_rational_str(st.get("vy_mps"), field_name=f"nominal_states.{pid}.vy_mps")
                except ValueError as exc:
                    _append_unique(reasons, f"NOMINAL_STATE_INVALID_RATIONAL:{exc}")
                    continue
                if (sx, sy, svx, svy) != nom_cv[pid]:
                    _append_unique(reasons, f"NOMINAL_STATE_PATH_TAMPERED_OR_MISMATCHED:{pid}")

    try:
        world_bundle_digest = compute_canonical_sha256(bundle)
    except ValueError as exc:
        _append_unique(reasons, f"NON_CANONICAL_WORLD_BUNDLE:{exc}")
        world_bundle_digest = None

    valid = len(reasons) == 0
    return {
        "valid": valid,
        "status": "PROPOSALS_READY" if valid else "REJECTED_WORLD_BUNDLE",
        "blocked": not valid,
        "reason_codes": reasons if reasons else ["OK"],
        "anchor_key": anchor_key,
        "horizon_s": horizon_s,
        "holder_id": holder_id,
        "roster": clean_roster,
        "config_digest_sha256": config_digest,
        "worlds_digest_sha256": worlds_digest,
        "world_bundle_digest_sha256": world_bundle_digest,
    }


def validate_candidate_bundle_provenance(
    candidate_bundle: Any,
    *,
    world_bundle: Optional[Mapping[str, Any]] = None,
    world_validation: Optional[Mapping[str, Any]] = None,
    prefix_validation: Optional[Mapping[str, Any]] = None,
    max_candidates: int = 64,
) -> Dict[str, Any]:
    """Validate ``rton.empirical.candidate_bundle.v1`` manifests, provenance, and production plans."""
    reasons: List[str] = []
    if not isinstance(candidate_bundle, Mapping):
        return {
            "valid": False,
            "status": "REJECTED_INVALID_INPUT",
            "blocked": True,
            "reason_codes": ["CANDIDATE_BUNDLE_NOT_MAPPING"],
        }

    if _contains_events_key(candidate_bundle):
        _append_unique(reasons, "EVENT_LEAKAGE_FORBIDDEN")

    if candidate_bundle.get("schema_version") != CANDIDATE_BUNDLE_SCHEMA_VERSION:
        _append_unique(reasons, f"UNSUPPORTED_CANDIDATE_SCHEMA:{candidate_bundle.get('schema_version')!r}")

    status = candidate_bundle.get("status")
    if status == "BLOCKED_EVALUATION":
        return {
            "valid": False,
            "status": "BLOCKED_EVALUATION",
            "blocked": True,
            "reason_codes": list(candidate_bundle.get("reason_codes", ["BLOCKED_EVALUATION"])),
        }
    if status != "PROPOSALS_READY":
        _append_unique(reasons, f"INVALID_CANDIDATE_BUNDLE_STATUS:{status!r}")

    prov = candidate_bundle.get("provenance")
    if not isinstance(prov, Mapping):
        _append_unique(reasons, "MISSING_CANDIDATE_PROVENANCE")
        prov_map: Mapping[str, Any] = {}
    else:
        prov_map = prov
        if prov.get("source_kind") != "synthetic_fixture" or prov.get("derived_from_real_match") is True:
            _append_unique(reasons, "REAL_SOURCE_OR_UNSUPPORTED_PROVENANCE")
        if prov.get("proposed_trajectories_are_actual_observations") is True:
            _append_unique(reasons, "PROPOSED_TRAJECTORIES_CANNOT_BE_ACTUAL_OBSERVATIONS")
        if prov.get("future_information_used") is True:
            _append_unique(reasons, "FUTURE_INFORMATION_USED_FORBIDDEN")
        p_origin = prov.get("proposal_origin") or prov.get("origin")
        if p_origin != PROPOSAL_ORIGIN_MEASUREMENT_DERIVED:
            _append_unique(reasons, f"UNSUPPORTED_CANDIDATE_PROPOSAL_ORIGIN:{p_origin!r}")
        elif prov.get("inferred_from_measurements") is not True:
            _append_unique(reasons, "PROVENANCE_MASQUERADE_INFERRED_FROM_MEASUREMENTS_MUST_BE_TRUE")

    ledger = candidate_bundle.get("ledger")
    if not isinstance(ledger, Mapping):
        _append_unique(reasons, "MISSING_CANDIDATE_LEDGER")

    if world_validation is not None:
        exp_anchor = world_validation.get("anchor_key")
        exp_horizon = world_validation.get("horizon_s")
        exp_wb_digest = world_validation.get("world_bundle_digest_sha256")
        exp_cfg_digest = world_validation.get("config_digest_sha256")

        got_anchor = prov_map.get("anchor_key")
        if got_anchor != exp_anchor:
            _append_unique(reasons, "MANIFEST_MISMATCH_ANCHOR_KEY")
        if isinstance(ledger, Mapping) and "anchor_key" in ledger and ledger["anchor_key"] != exp_anchor:
            _append_unique(reasons, "LEDGER_MISMATCH_ANCHOR_KEY")

        got_horizon = prov_map.get("horizon_s")
        if got_horizon is not None and got_horizon != exp_horizon:
            _append_unique(reasons, "MANIFEST_MISMATCH_HORIZON_S")

        got_wb_digest = prov_map.get("world_bundle_digest_sha256") or prov_map.get("source_world_bundle_digest_sha256")
        if got_wb_digest != exp_wb_digest:
            _append_unique(reasons, "MANIFEST_MISMATCH_WORLD_BUNDLE_DIGEST")

        got_cfg_digest = prov_map.get("config_digest_sha256")
        if got_cfg_digest != exp_cfg_digest:
            _append_unique(reasons, "MANIFEST_MISMATCH_CONFIG_DIGEST")

        if prefix_validation is not None and prefix_validation.get("prefix_digest_sha256"):
            got_pref_digest = prov_map.get("source_prefix_digest_sha256") or prov_map.get("prefix_digest_sha256")
            if got_pref_digest is not None and got_pref_digest != prefix_validation["prefix_digest_sha256"]:
                _append_unique(reasons, "MANIFEST_MISMATCH_PREFIX_DIGEST")

    plans = candidate_bundle.get("plans")
    plans_digest: Optional[str] = None
    if not isinstance(plans, (list, tuple)):
        _append_unique(reasons, "CANDIDATE_PLANS_NOT_SEQUENCE")
    else:
        if len(plans) > max_candidates:
            _append_unique(reasons, f"CANDIDATE_COUNT_EXCEEDS_MAX:{len(plans)}>{max_candidates}")
        seen_pids: set[str] = set()
        cfg_for_plan = dict(world_bundle["config"]) if (isinstance(world_bundle, Mapping) and isinstance(world_bundle.get("config"), Mapping)) else None
        roster = world_validation.get("roster") if world_validation else {}
        holder_id = world_validation.get("holder_id") if world_validation else None
        focal_team = roster.get(holder_id) if (isinstance(roster, Mapping) and isinstance(holder_id, str)) else None
        horizon_s = world_validation.get("horizon_s") if world_validation else None

        for idx, plan in enumerate(plans):
            if not isinstance(plan, Mapping):
                _append_unique(reasons, f"PLAN_{idx}_NOT_MAPPING")
                continue
            pid = plan.get("id")
            if type(pid) is not str or not pid:
                _append_unique(reasons, f"PLAN_{idx}_INVALID_ID")
            elif pid in seen_pids:
                _append_unique(reasons, f"DUPLICATE_PLAN_ID:{pid}")
            else:
                seen_pids.add(pid)
                try:
                    _, expected_pid = compute_canonical_plan_id(plan)
                    if pid != expected_pid:
                        _append_unique(reasons, f"PLAN_{idx}_ID_HASH_MISMATCH")
                except ValueError as exc:
                    _append_unique(reasons, f"PLAN_{idx}_NON_CANONICAL:{exc}")

            if holder_id is not None and plan.get("initial_holder") != holder_id:
                _append_unique(reasons, f"PLAN_{idx}_INITIAL_HOLDER_MISMATCH")

            ball_path = plan.get("ball_path")
            if not isinstance(ball_path, (list, tuple)) or len(ball_path) < 2:
                _append_unique(reasons, f"PLAN_{idx}_INVALID_BALL_PATH")
            else:
                for k_idx, knot in enumerate(ball_path):
                    if not isinstance(knot, (list, tuple)) or len(knot) != 3:
                        _append_unique(reasons, f"PLAN_{idx}_BALL_KNOT_{k_idx}_NOT_TRIPLE")
                    elif not all(is_canonical_rational_str(c) for c in knot):
                        _append_unique(reasons, f"PLAN_{idx}_BALL_KNOT_{k_idx}_NON_CANONICAL_RATIONAL")
                if horizon_s is not None and len(ball_path[0]) == 3 and len(ball_path[-1]) == 3:
                    if ball_path[0][0] != "0/1" or ball_path[-1][0] != horizon_s:
                        _append_unique(reasons, f"PLAN_{idx}_BALL_PATH_HORIZON_MISMATCH")

            passes = plan.get("passes")
            if not isinstance(passes, (list, tuple)):
                _append_unique(reasons, f"PLAN_{idx}_PASSES_NOT_SEQUENCE")
            else:
                for p_idx, item in enumerate(passes):
                    if not isinstance(item, Mapping):
                        _append_unique(reasons, f"PLAN_{idx}_PASS_{p_idx}_NOT_MAPPING")
                        continue
                    passer = item.get("passer")
                    receiver = item.get("receiver")
                    if isinstance(roster, Mapping) and roster:
                        if passer not in roster or receiver not in roster:
                            _append_unique(reasons, f"PLAN_{idx}_PASS_{p_idx}_UNKNOWN_ACTOR")
                        elif focal_team is not None and (roster[passer] != focal_team or roster[receiver] != focal_team):
                            _append_unique(reasons, f"PLAN_{idx}_PASS_{p_idx}_NON_FOCAL_ACTOR")
                    if not is_canonical_rational_str(item.get("release")) or not is_canonical_rational_str(item.get("receive")):
                        _append_unique(reasons, f"PLAN_{idx}_PASS_{p_idx}_NON_CANONICAL_TIME")

            if cfg_for_plan is not None and "roster" in cfg_for_plan and "horizon" in cfg_for_plan:
                try:
                    validate_frozen_production_plan(_to_json_native(plan), _to_json_native(cfg_for_plan))
                except Exception as exc:
                    _append_unique(reasons, f"PLAN_{idx}_FROZEN_CONTRACT_REJECTED:{exc}")

        try:
            plans_digest = compute_canonical_sha256(plans)
        except ValueError as exc:
            _append_unique(reasons, f"NON_CANONICAL_PLANS:{exc}")

    try:
        candidate_bundle_digest = compute_canonical_sha256(candidate_bundle)
    except ValueError as exc:
        _append_unique(reasons, f"NON_CANONICAL_CANDIDATE_BUNDLE:{exc}")
        candidate_bundle_digest = None

    valid = len(reasons) == 0
    return {
        "valid": valid,
        "status": "PROPOSALS_READY" if valid else "REJECTED_CANDIDATE_BUNDLE",
        "blocked": not valid,
        "reason_codes": reasons if reasons else ["OK"],
        "plans_digest_sha256": plans_digest,
        "candidate_bundle_digest_sha256": candidate_bundle_digest,
    }


def _parse_utc_iso(ts: Any) -> dt.datetime:
    if type(ts) is not str or not ts:
        raise ValueError("UTC timestamp must be non-empty ISO-8601 string")
    normalized = ts[:-1] + "+00:00" if ts.endswith("Z") else ts
    parsed = dt.datetime.fromisoformat(normalized)
    if parsed.tzinfo is None:
        raise ValueError("UTC timestamp must include timezone offset")
    return parsed.astimezone(dt.timezone.utc)


def build_synthetic_admission_approval(
    *,
    prefix: Mapping[str, Any],
    world_bundle: Mapping[str, Any],
    candidate_bundle: Mapping[str, Any],
    approved_by: str,
    approved_git_head: str,
    issued_utc: str,
    expires_utc: str,
    assumption_conditional: bool = True,
) -> Dict[str, Any]:
    """Construct a hash-bound, time-bounded synthetic-only approval manifest."""
    if type(approved_by) is not str or not approved_by.strip():
        raise ValueError("approved_by must be non-empty string")
    if type(approved_git_head) is not str or not approved_git_head.strip():
        raise ValueError("approved_git_head must be non-empty string")
    issued_dt = _parse_utc_iso(issued_utc)
    expires_dt = _parse_utc_iso(expires_utc)
    if expires_dt <= issued_dt:
        raise ValueError("expires_utc must be strictly after issued_utc")

    return {
        "schema_version": ADMISSION_APPROVAL_SCHEMA_VERSION,
        "scope": "synthetic_infrastructure_only",
        "approved_by": approved_by,
        "approved_git_head": approved_git_head,
        "issued_utc": issued_utc,
        "expires_utc": expires_utc,
        "anchor_key": world_bundle["anchor_key"],
        "prefix_digest_sha256": compute_canonical_sha256(prefix),
        "config_digest_sha256": compute_canonical_sha256(world_bundle["config"]),
        "world_bundle_digest_sha256": compute_canonical_sha256(world_bundle),
        "candidate_bundle_digest_sha256": compute_canonical_sha256(candidate_bundle),
        "assumptions_acknowledged": {
            "assumption_conditional": bool(assumption_conditional),
            "toy_model_only": True,
            "not_empirical_validation": True,
            "not_physical_truth": True,
        },
    }


def validate_admission_approval(
    approval: Any,
    *,
    expected_prefix_sha256: Optional[str],
    expected_world_bundle_sha256: Optional[str],
    expected_candidate_bundle_sha256: Optional[str],
    expected_config_sha256: Optional[str],
    expected_anchor_key: Optional[str],
    expected_git_head: Optional[str] = None,
    evaluation_utc: Optional[str] = None,
    allow_real_data: bool = False,
) -> Dict[str, Any]:
    """Verify explicit hash-bound, commit-bound, and non-stale synthetic admission approval."""
    reasons: List[str] = []
    status_override: Optional[str] = None

    if allow_real_data:
        return {
            "valid": False,
            "status": "BLOCKED_EVALUATION",
            "blocked": True,
            "reason_codes": ["REAL_DATA_EXECUTION_BLOCKED_IN_R09"],
            "approval_digest_sha256": None,
        }

    if not isinstance(approval, Mapping):
        return {
            "valid": False,
            "status": "BLOCKED_EVALUATION",
            "blocked": True,
            "reason_codes": ["MISSING_ADMISSION_APPROVAL"],
            "approval_digest_sha256": None,
        }

    scope = approval.get("scope")
    if scope != "synthetic_infrastructure_only":
        _append_unique(reasons, f"UNSUPPORTED_OR_BLOCKED_APPROVAL_SCOPE:{scope!r}")
        status_override = "BLOCKED_EVALUATION"

    if approval.get("schema_version") != ADMISSION_APPROVAL_SCHEMA_VERSION:
        _append_unique(reasons, f"STALE_APPROVAL_SCHEMA:{approval.get('schema_version')!r}")
        status_override = status_override or "REJECTED_STALE_APPROVAL"

    if type(approval.get("approved_by")) is not str or not approval["approved_by"].strip():
        _append_unique(reasons, "MISSING_APPROVED_BY")

    if expected_git_head is not None and approval.get("approved_git_head") != expected_git_head:
        _append_unique(reasons, "STALE_APPROVAL_GIT_HEAD_MISMATCH")
        status_override = status_override or "REJECTED_STALE_APPROVAL"

    try:
        issued_dt = _parse_utc_iso(approval.get("issued_utc"))
        expires_dt = _parse_utc_iso(approval.get("expires_utc"))
        eval_dt = _parse_utc_iso(evaluation_utc) if evaluation_utc is not None else dt.datetime.now(dt.timezone.utc)
        if expires_dt <= issued_dt:
            _append_unique(reasons, "INVALID_APPROVAL_WINDOW")
            status_override = status_override or "REJECTED_STALE_APPROVAL"
        elif eval_dt < issued_dt:
            _append_unique(reasons, "APPROVAL_NOT_YET_EFFECTIVE")
            status_override = status_override or "REJECTED_STALE_APPROVAL"
        elif eval_dt >= expires_dt:
            _append_unique(reasons, "STALE_EXPIRED_APPROVAL")
            status_override = status_override or "REJECTED_STALE_APPROVAL"
    except ValueError as exc:
        _append_unique(reasons, f"INVALID_APPROVAL_TIMESTAMP:{exc}")
        status_override = status_override or "REJECTED_STALE_APPROVAL"

    if expected_anchor_key is not None and approval.get("anchor_key") != expected_anchor_key:
        _append_unique(reasons, "APPROVAL_ANCHOR_KEY_MISMATCH")
        status_override = status_override or "REJECTED_MANIFEST_MISMATCH"

    digest_checks = (
        ("prefix_digest_sha256", expected_prefix_sha256, "TAMPERED_OR_STALE_PREFIX_DIGEST"),
        ("config_digest_sha256", expected_config_sha256, "TAMPERED_OR_STALE_CONFIG_DIGEST"),
        ("world_bundle_digest_sha256", expected_world_bundle_sha256, "TAMPERED_OR_STALE_WORLD_BUNDLE_DIGEST"),
        ("candidate_bundle_digest_sha256", expected_candidate_bundle_sha256, "TAMPERED_OR_STALE_CANDIDATE_BUNDLE_DIGEST"),
    )
    for key, expected_hash, err_code in digest_checks:
        if expected_hash is None or approval.get(key) != expected_hash:
            _append_unique(reasons, err_code)
            status_override = status_override or "REJECTED_TAMPERING"

    ack = approval.get("assumptions_acknowledged")
    if not isinstance(ack, Mapping):
        _append_unique(reasons, "MISSING_ASSUMPTIONS_ACKNOWLEDGED")
    else:
        for req_true in ("toy_model_only", "not_empirical_validation", "not_physical_truth"):
            if ack.get(req_true) is not True:
                _append_unique(reasons, f"REQUIRED_EPISTEMIC_ACK_FALSE:{req_true}")

    try:
        approval_digest = compute_canonical_sha256(approval)
    except ValueError:
        approval_digest = None
        _append_unique(reasons, "NON_CANONICAL_APPROVAL_PAYLOAD")

    valid = len(reasons) == 0
    return {
        "valid": valid,
        "status": "APPROVAL_VALID" if valid else (status_override or "REJECTED_APPROVAL"),
        "blocked": not valid,
        "reason_codes": reasons if reasons else ["OK"],
        "approval_digest_sha256": approval_digest,
    }


def admit_synthetic_pipeline_bundles(
    *,
    prefix: Any,
    world_bundle: Any,
    candidate_bundle: Any,
    approval: Any,
    require_full_11v11: bool = False,
    run_fresh_kinematics: bool = True,
    expected_horizon_s: Optional[str] = None,
    max_candidates: int = 64,
    expected_git_head: Optional[str] = None,
    evaluation_utc: Optional[str] = None,
    allow_real_data: bool = False,
) -> Dict[str, Any]:
    """Fail-closed 5-layer provenance & synthetic-only admission gate for R09 pipeline bundles."""
    if allow_real_data:
        return {
            "schema_version": PROVENANCE_ADMISSION_SCHEMA_VERSION,
            "admitted": False,
            "status": "BLOCKED_EVALUATION",
            "real_source_blocked": True,
            "reason_codes": ["REAL_DATA_EXECUTION_BLOCKED_IN_R09"],
            "future_real_data_requirements": FUTURE_REAL_DATA_REQUIREMENTS,
        }

    pref_res = validate_prefix_for_admission(
        prefix,
        require_full_11v11=require_full_11v11,
        run_fresh_kinematics=run_fresh_kinematics,
    )
    if pref_res["status"] == "BLOCKED_EVALUATION":
        return {
            "schema_version": PROVENANCE_ADMISSION_SCHEMA_VERSION,
            "admitted": False,
            "status": "BLOCKED_EVALUATION",
            "real_source_blocked": True,
            "reason_codes": list(pref_res["reason_codes"]),
            "layers": {"prefix": pref_res},
            "future_real_data_requirements": FUTURE_REAL_DATA_REQUIREMENTS,
        }

    wb_res = validate_world_bundle_provenance(
        world_bundle,
        prefix=prefix if isinstance(prefix, Mapping) else None,
        prefix_validation=pref_res,
        expected_horizon_s=expected_horizon_s,
    )
    if wb_res["status"] == "BLOCKED_EVALUATION":
        return {
            "schema_version": PROVENANCE_ADMISSION_SCHEMA_VERSION,
            "admitted": False,
            "status": "BLOCKED_EVALUATION",
            "real_source_blocked": True,
            "reason_codes": list(wb_res["reason_codes"]),
            "layers": {"prefix": pref_res, "world_bundle": wb_res},
            "future_real_data_requirements": FUTURE_REAL_DATA_REQUIREMENTS,
        }

    cb_res = validate_candidate_bundle_provenance(
        candidate_bundle,
        world_bundle=world_bundle if isinstance(world_bundle, Mapping) else None,
        world_validation=wb_res,
        prefix_validation=pref_res,
        max_candidates=max_candidates,
    )
    if cb_res["status"] == "BLOCKED_EVALUATION":
        return {
            "schema_version": PROVENANCE_ADMISSION_SCHEMA_VERSION,
            "admitted": False,
            "status": "BLOCKED_EVALUATION",
            "real_source_blocked": True,
            "reason_codes": list(cb_res["reason_codes"]),
            "layers": {"prefix": pref_res, "world_bundle": wb_res, "candidate_bundle": cb_res},
            "future_real_data_requirements": FUTURE_REAL_DATA_REQUIREMENTS,
        }

    app_res = validate_admission_approval(
        approval,
        expected_prefix_sha256=pref_res.get("prefix_digest_sha256"),
        expected_world_bundle_sha256=wb_res.get("world_bundle_digest_sha256"),
        expected_candidate_bundle_sha256=cb_res.get("candidate_bundle_digest_sha256"),
        expected_config_sha256=wb_res.get("config_digest_sha256"),
        expected_anchor_key=wb_res.get("anchor_key"),
        expected_git_head=expected_git_head,
        evaluation_utc=evaluation_utc,
        allow_real_data=allow_real_data,
    )

    all_reasons: List[str] = []
    for layer_res in (pref_res, wb_res, cb_res, app_res):
        if not layer_res["valid"]:
            for rc in layer_res["reason_codes"]:
                _append_unique(all_reasons, rc)

    admitted = bool(pref_res["valid"] and wb_res["valid"] and cb_res["valid"] and app_res["valid"])
    if admitted:
        final_status = "ADMITTED_SYNTHETIC_SCENARIO_ONLY"
        all_reasons = ["ADMITTED_SYNTHETIC_SCENARIO_ONLY"]
    elif not app_res["valid"] and pref_res["valid"] and wb_res["valid"] and cb_res["valid"]:
        final_status = app_res["status"]
    elif not cb_res["valid"] and pref_res["valid"] and wb_res["valid"]:
        final_status = cb_res["status"]
    elif not wb_res["valid"] and pref_res["valid"]:
        final_status = wb_res["status"]
    else:
        final_status = pref_res["status"]

    return {
        "schema_version": PROVENANCE_ADMISSION_SCHEMA_VERSION,
        "admitted": admitted,
        "status": final_status,
        "real_source_blocked": True,
        "reason_codes": all_reasons,
        "anchor_key": wb_res.get("anchor_key") or pref_res.get("anchor_key"),
        "epistemic_scope": "exact_toy_conditional_feasibility_on_declared_hypothetical_scenario_only",
        "epistemic_non_claims": {
            "actual_tracking_truth": False,
            "empirical_validation": False,
            "calibrated_uncertainty": False,
            "football_pass_success": False,
            "real_possession": False,
            "inferred_from_measurements": True,
        },
        "frozen_quality_gate_separation": {
            "frozen_quality_gate_contract": "rton.quality_gate.v1",
            "requires_explicit_rational_declaration": True,
            "measurement_derived_proposals_never_relabeled": True,
        },
        "digests": {
            "prefix_digest_sha256": pref_res.get("prefix_digest_sha256"),
            "config_digest_sha256": wb_res.get("config_digest_sha256"),
            "worlds_digest_sha256": wb_res.get("worlds_digest_sha256"),
            "world_bundle_digest_sha256": wb_res.get("world_bundle_digest_sha256"),
            "plans_digest_sha256": cb_res.get("plans_digest_sha256"),
            "candidate_bundle_digest_sha256": cb_res.get("candidate_bundle_digest_sha256"),
            "approval_digest_sha256": app_res.get("approval_digest_sha256"),
        },
        "layers": {
            "prefix": pref_res,
            "world_bundle": wb_res,
            "candidate_bundle": cb_res,
            "approval": app_res,
        },
    }


def run_post_freeze_lazy_pipeline_gate(
    *,
    prefix: Mapping[str, Any],
    horizon_s: str,
    worlds_builder: LazyCallable,
    candidates_builder: LazyCallable,
    approval: Optional[Mapping[str, Any]] = None,
    max_candidates: int = 64,
    require_full_11v11: bool = False,
    expected_git_head: Optional[str] = None,
    evaluation_utc: Optional[str] = None,
    allow_real_data: bool = False,
) -> Dict[str, Any]:
    """Post-freeze lazy integration entrypoint combining trajectories, candidates, and provenance admission."""
    if allow_real_data:
        return {
            "schema_version": PROVENANCE_ADMISSION_SCHEMA_VERSION,
            "admitted": False,
            "status": "BLOCKED_EVALUATION",
            "real_source_blocked": True,
            "reason_codes": ["REAL_DATA_EXECUTION_BLOCKED_IN_R09"],
        }

    build_worlds_fn = resolve_lazy_callable(worlds_builder)
    build_candidates_fn = resolve_lazy_callable(candidates_builder)

    pre_digest = compute_canonical_sha256(prefix) if isinstance(prefix, Mapping) else None
    world_bundle = build_worlds_fn(prefix, horizon_s)
    if pre_digest is not None and compute_canonical_sha256(prefix) != pre_digest:
        return {
            "schema_version": PROVENANCE_ADMISSION_SCHEMA_VERSION,
            "admitted": False,
            "status": "REJECTED_TAMPERING",
            "real_source_blocked": True,
            "reason_codes": ["PREFIX_MUTATED_BY_WORLDS_BUILDER"],
        }

    wb_digest = compute_canonical_sha256(world_bundle) if isinstance(world_bundle, Mapping) else None
    candidate_bundle = build_candidates_fn(world_bundle, max_candidates=max_candidates)
    if wb_digest is not None and compute_canonical_sha256(world_bundle) != wb_digest:
        return {
            "schema_version": PROVENANCE_ADMISSION_SCHEMA_VERSION,
            "admitted": False,
            "status": "REJECTED_TAMPERING",
            "real_source_blocked": True,
            "reason_codes": ["WORLD_BUNDLE_MUTATED_BY_CANDIDATES_BUILDER"],
        }

    return admit_synthetic_pipeline_bundles(
        prefix=prefix,
        world_bundle=world_bundle,
        candidate_bundle=candidate_bundle,
        approval=approval,
        require_full_11v11=require_full_11v11,
        run_fresh_kinematics=True,
        expected_horizon_s=horizon_s,
        max_candidates=max_candidates,
        expected_git_head=expected_git_head,
        evaluation_utc=evaluation_utc,
        allow_real_data=allow_real_data,
    )
