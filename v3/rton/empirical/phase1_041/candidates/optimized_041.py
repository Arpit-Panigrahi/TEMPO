"""Optimized, exact, outcome-blind synthetic candidate proposals (Phase 1 R11 / 041).

Additive optimization over ``v3.rton.empirical.scenarios.candidates_040`` preserving:
- Exact candidate universe, production plan IDs, config digest, and ordering
- Exact ranking seed (``3504``) and canonical lexical tie-breaking
- Exact first-action grouping and two-pass terminal coordinate deduplication
- Exact exclusion counts, reason precedence, witness examples, stream SHA-256 digest,
  and full optional ``exclusion_sink`` semantics
- Exact fail-closed validation and provenance invariants (with optional explicitly
  versioned additive metrics exposed outside the hashed ``candidate_bundle`` payload)
- Deterministic bounded-interval ``checkpoint`` callbacks (without ever returning a
  partial candidate list as the final selected top-K if interrupted)
"""

from __future__ import annotations

import hashlib
import heapq
import inspect
import json
import re
import time
from collections.abc import Mapping
from fractions import Fraction as F
from typing import Any, Callable, Dict, Iterable, List, Optional, Sequence, Tuple

from v3.rton.engine.network_v1_1 import action as engine_first_action

SCHEMA_VERSION = "rton.empirical.candidate_bundle.v1"
PLAN_SCHEMA_VERSION = "rton.empirical.candidate_plan.v1"
WORLD_BUNDLE_SCHEMA_VERSION = "rton.empirical.world_bundle.v1"
SPEC_VERSION = "measurement-scenario.0.1"
PROPOSAL_ORIGIN_MEASUREMENT_DERIVED = "prefix_measurement_derived"
RANKING_SEED = "3504"
EXCLUSION_WITNESS_CAP = 3

METRICS_SCHEMA_VERSION_041 = "rton.empirical.candidate_metrics.041.v1"
INCOMPLETE_SCHEMA_VERSION_041 = "rton.empirical.candidate_incomplete.041.v1"

_CHECKPOINT_CONSIDERED_INTERVAL = 2048
_CHECKPOINT_ELIGIBLE_INTERVAL = 512
_HASH_FLUSH_LINES = 4096

WORLD_IDS: List[str] = [
    "nominal",
    "pos_px",
    "pos_nx",
    "pos_py",
    "pos_ny",
    "vel_px",
    "vel_nx",
    "vel_py",
    "vel_ny",
]

_NINE_WORLD_SHIFTS: Tuple[Tuple[str, str, F, F], ...] = (
    ("nominal", "nominal", F(0), F(0)),
    ("pos_px", "position", F(1, 4), F(0)),
    ("pos_nx", "position", F(-1, 4), F(0)),
    ("pos_py", "position", F(0), F(1, 4)),
    ("pos_ny", "position", F(0), F(-1, 4)),
    ("vel_px", "velocity", F(1, 4), F(0)),
    ("vel_nx", "velocity", F(-1, 4), F(0)),
    ("vel_py", "velocity", F(0), F(1, 4)),
    ("vel_ny", "velocity", F(0), F(-1, 4)),
)

_CANONICAL_RATIONAL_RE = re.compile(r"^-?(0|[1-9][0-9]*)/[1-9][0-9]*$", re.ASCII)
_HEX64_RE = re.compile(r"^[0-9a-f]{64}$", re.ASCII)
_FORBIDDEN_KEY_CHARS = frozenset({"|", "\r", "\n", "\t", "\0"})
_REAL_MATCH_IDS = frozenset({"DFL-MAT-J03WMX", "metrica_game_1"})
_FORBIDDEN_INDEPENDENT_ORIGINS = frozenset(
    {"explicit_rational_declaration", "independent_synthetic_fixture"}
)
_ALLOWED_HORIZONS = frozenset({F(2, 5), F(1), F(2)})
_MIN_DWELL = F(1, 5)
_MAX_FLIGHT_SPEED_SQ = F(225, 1)  # 15^2
_MAX_CAPTURE_SPEED_SQ = F(144, 1)  # 12^2
_ALLOWED_COHORTS = frozenset(
    {"strict_context_confirmed", "assumption_conditional_context_unknown"}
)
_REQUIRED_CONFIG_KEYS = frozenset(
    {"horizon", "contact_radius", "capture_speed_limit", "min_dwell", "roster", "max_pair_checks"}
)
_REQUIRED_STATE_KEYS = frozenset({"x_m", "y_m", "vx_mps", "vy_mps"})


def fmt(value: F) -> str:
    """Format an exact ``Fraction`` as canonical reduced ``'n/d'``."""
    if type(value) is not F:
        raise TypeError(f"Expected Fraction, got {type(value).__name__}")
    return f"{value.numerator}/{value.denominator}"


def q(value: Any) -> F:
    """Parse a strict canonical reduced rational string ``'n/d'`` (rejects floats/bools/ints)."""
    if type(value) is not str or not _CANONICAL_RATIONAL_RE.fullmatch(value):
        raise ValueError("NONCANONICAL_RATIONAL")
    result = F(value)
    if fmt(result) != value:
        raise ValueError("NONCANONICAL_RATIONAL")
    return result


def _to_json_native(value: Any) -> Any:
    """Convert nested Mapping/Sequence structures to JSON-safe dicts/lists, rejecting floats."""
    if value is None or type(value) in (bool, int, str):
        return value
    if type(value) is float:
        raise ValueError("FLOAT_FORBIDDEN")
    if isinstance(value, F):
        return fmt(value)
    if isinstance(value, Mapping):
        out: Dict[str, Any] = {}
        for k, v in value.items():
            if type(k) is not str:
                raise ValueError("NON_STRING_KEY")
            out[k] = _to_json_native(v)
        return out
    if isinstance(value, (list, tuple)):
        return [_to_json_native(item) for item in value]
    raise ValueError(f"UNSUPPORTED_TYPE:{type(value).__name__}")


def canonical(value: Any) -> str:
    """Serialize value to sorted compact UTF-8 canonical JSON (no floats)."""
    native = _to_json_native(value)
    return json.dumps(native, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False)


def digest(value: str) -> str:
    """Compute SHA-256 hex digest of UTF-8 string."""
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def _contains_events_key(obj: Any) -> bool:
    if isinstance(obj, Mapping):
        if "events" in obj:
            return True
        return any(_contains_events_key(v) for v in obj.values())
    if isinstance(obj, (list, tuple)):
        return any(_contains_events_key(item) for item in obj)
    return False


def _validate_anchor_key(anchor_key: Any) -> Tuple[str, str, str]:
    if type(anchor_key) is not str or not anchor_key:
        raise ValueError("AMBIGUOUS_ANCHOR")
    parts = anchor_key.split("|")
    if len(parts) != 3:
        raise ValueError("AMBIGUOUS_ANCHOR")
    for part in parts:
        if not part or part.strip() != part or any(ch in _FORBIDDEN_KEY_CHARS for ch in part):
            raise ValueError("AMBIGUOUS_ANCHOR")
    return parts[0], parts[1], parts[2]


def _validate_provenance(bundle: Mapping[str, Any], anchor_key: str) -> Tuple[str, str, str]:
    p = bundle.get("provenance")
    if not isinstance(p, Mapping):
        raise ValueError("MISSING_PROVENANCE")

    if p.get("source_kind") != "synthetic_fixture":
        raise ValueError("REAL_OR_UNSUPPORTED_SOURCE")
    if p.get("derived_from_real_match") is True or p.get("real_data_certified") is True:
        raise ValueError("REAL_SOURCE_BLOCKED")
    if p.get("blocked") is True:
        raise ValueError("UPSTREAM_PROVENANCE_BLOCKED")
    if p.get("future_information_used") is True:
        raise ValueError("FUTURE_INFORMATION_FORBIDDEN")
    if p.get("events_exposed") is True:
        raise ValueError("EVENTS_EXPOSED_FORBIDDEN")

    for origin_key in ("path_origin", "origin", "proposal_origin"):
        val = p.get(origin_key)
        if val in _FORBIDDEN_INDEPENDENT_ORIGINS:
            raise ValueError("FORBIDDEN_RELABELING_MEASUREMENT_AS_INDEPENDENT")

    p_origin = p.get("proposal_origin") or p.get("origin")
    if p_origin != PROPOSAL_ORIGIN_MEASUREMENT_DERIVED:
        raise ValueError("UNSUPPORTED_PROPOSAL_ORIGIN")
    if p.get("inferred_from_measurements") is not True:
        raise ValueError("INFERRED_FROM_MEASUREMENTS_MUST_BE_TRUE")
    if p.get("measurement_exact") is not False:
        raise ValueError("MEASUREMENT_EXACT_MUST_BE_FALSE")
    if "quantization_only" in p and p.get("quantization_only") is not True:
        raise ValueError("QUANTIZATION_ONLY_MUST_BE_TRUE")
    if "scenario_semantics" in p and p.get("scenario_semantics") != "hypothetical_assumption":
        raise ValueError("SCENARIO_SEMANTICS_INVALID")
    if "cohort" in p and p.get("cohort") not in _ALLOWED_COHORTS:
        raise ValueError("INVALID_OR_EXCLUDED_COHORT")
    if "anchor_key" in p and p.get("anchor_key") != anchor_key:
        raise ValueError("PROVENANCE_ANCHOR_KEY_MISMATCH")

    regime = p.get("estimator_regime")
    if type(regime) is not str or not regime or regime.strip() != regime or any(
        ch in _FORBIDDEN_KEY_CHARS for ch in regime
    ):
        raise ValueError("INVALID_ESTIMATOR_REGIME")

    diag = p.get("diagnostics")
    if not isinstance(diag, Mapping):
        raise ValueError("MISSING_DIAGNOSTICS")
    if diag.get("diagnostic_only") is not True or diag.get("certified_trajectory") is not False:
        raise ValueError("DIAGNOSTICS_MUST_BE_NON_CERTIFYING")
    if "gross_step_flagged" in diag and diag.get("gross_step_flagged") is not False:
        raise ValueError("DIAGNOSTICS_GROSS_STEP_FLAGGED")

    has_world_flags = "world_complete" in diag or "world_quality_ok" in diag
    has_plain_flags = "complete" in diag or "quality_ok" in diag
    if not (has_world_flags or has_plain_flags):
        raise ValueError("MISSING_DIAGNOSTIC_QUALITY_FLAGS")
    if has_world_flags and (diag.get("world_complete") is not True or diag.get("world_quality_ok") is not True):
        raise ValueError("DIAGNOSTICS_NOT_OK")
    if has_plain_flags and (diag.get("complete") is not True or diag.get("quality_ok") is not True):
        raise ValueError("DIAGNOSTICS_NOT_OK")

    pref_candidates = [
        p[k]
        for k in ("source_prefix_digest_sha256", "prefix_digest_sha256", "source_prefix_digest")
        if k in p and p[k] is not None
    ]
    if not pref_candidates:
        raise ValueError("MISSING_SOURCE_PREFIX_DIGEST")
    for cand in pref_candidates:
        if type(cand) is not str or not _HEX64_RE.fullmatch(cand):
            raise ValueError("INVALID_SOURCE_PREFIX_DIGEST")
    if len(set(pref_candidates)) != 1:
        raise ValueError("INCONSISTENT_SOURCE_PREFIX_DIGEST")

    admission_review = p.get("admission_review", "pending")
    if type(admission_review) is not str or not admission_review:
        raise ValueError("INVALID_ADMISSION_REVIEW")

    return pref_candidates[0], regime, admission_review


def validate(
    bundle: Any,
) -> Tuple[F, str, Dict[str, str], Dict[str, Tuple[F, F, F, F]], str, str, str, str]:
    """Validate synthetic ``rton.empirical.world_bundle.v1`` fail-closed and extract state."""
    if not isinstance(bundle, Mapping):
        raise ValueError("WORLD_BUNDLE_NOT_MAPPING")
    if _contains_events_key(bundle):
        raise ValueError("EVENT_LEAKAGE_FORBIDDEN")

    _to_json_native(bundle)

    if bundle.get("schema_version") != WORLD_BUNDLE_SCHEMA_VERSION:
        raise ValueError("UNSUPPORTED_WORLD_BUNDLE_SCHEMA")
    if bundle.get("status") != "PROPOSALS_READY":
        raise ValueError("NONREADY_BUNDLE")

    anchor_key = bundle.get("anchor_key")
    match_id, _, _ = _validate_anchor_key(anchor_key)
    if match_id in _REAL_MATCH_IDS:
        raise ValueError("REAL_MATCH_BLOCKED")

    pref_digest, regime, admission_review = _validate_provenance(bundle, anchor_key)

    h = q(bundle.get("horizon_s"))
    if h not in _ALLOWED_HORIZONS:
        raise ValueError("HORIZON")

    c = bundle.get("config")
    if not isinstance(c, Mapping) or set(c.keys()) != _REQUIRED_CONFIG_KEYS:
        raise ValueError("CONFIG")
    if c.get("horizon") != bundle.get("horizon_s") or q(c.get("horizon")) != h:
        raise ValueError("HORIZON")
    if (c.get("contact_radius"), c.get("capture_speed_limit"), c.get("min_dwell")) != ("1/2", "12/1", "1/5"):
        raise ValueError("CONFIG")
    mpc = c.get("max_pair_checks")
    if type(mpc) is not int or not 1 <= mpc <= 576:
        raise ValueError("CONFIG")

    raw_roster = c.get("roster")
    if not isinstance(raw_roster, Mapping) or not raw_roster:
        raise ValueError("ROSTER")
    roster: Dict[str, str] = {}
    for k, v in raw_roster.items():
        if type(k) is not str or not k or k.strip() != k or type(v) is not str or not v or v.strip() != v:
            raise ValueError("ROSTER")
        roster[k] = v
    if len(set(roster.values())) != 2:
        raise ValueError("ROSTER")

    holder_id = bundle.get("holder_id")
    if type(holder_id) is not str or holder_id not in roster:
        raise ValueError("ROSTER")

    raw_states = bundle.get("nominal_states")
    if not isinstance(raw_states, Mapping) or set(raw_states.keys()) != set(roster.keys()):
        raise ValueError("ROSTER")
    states: Dict[str, Tuple[F, F, F, F]] = {}
    for k in sorted(roster.keys()):
        st = raw_states[k]
        if not isinstance(st, Mapping) or set(st.keys()) != _REQUIRED_STATE_KEYS:
            raise ValueError("MALFORMED_STATE")
        states[k] = (q(st["x_m"]), q(st["y_m"]), q(st["vx_mps"]), q(st["vy_mps"]))

    worlds = bundle.get("worlds")
    if not isinstance(worlds, (list, tuple)) or len(worlds) != 9:
        raise ValueError("WORLD_ORDER")
    if [w.get("id") if isinstance(w, Mapping) else None for w in worlds] != WORLD_IDS:
        raise ValueError("WORLD_ORDER")

    focal_team = roster[holder_id]
    for idx, w in enumerate(worlds):
        if not isinstance(w, Mapping):
            raise ValueError("WORLD_QUALITY")
        if w.get("complete") is not True or w.get("quality_ok") is not True:
            raise ValueError("WORLD_QUALITY")
        pp = w.get("player_paths")
        if not isinstance(pp, Mapping) or set(pp.keys()) != set(roster.keys()):
            raise ValueError("WORLD_ROSTER_MISMATCH")

        _, shift_kind, dx_s, dy_s = _NINE_WORLD_SHIFTS[idx]
        for k in sorted(roster.keys()):
            path = pp[k]
            if not isinstance(path, (list, tuple)) or len(path) != 2:
                raise ValueError("PATH")
            parsed = []
            for knot in path:
                if not isinstance(knot, (list, tuple)) or len(knot) != 3:
                    raise ValueError("PATH")
                parsed.append([q(x) for x in knot])
            if [row[0] for row in parsed] != [F(0), h]:
                raise ValueError("PATH")

            x0, y0, vx, vy = states[k]
            if roster[k] == focal_team:
                expected = [[F(0), x0, y0], [h, x0 + vx * h, y0 + vy * h]]
                if parsed != expected:
                    raise ValueError("FOCAL_DRIFT")
            else:
                if shift_kind == "position":
                    wx0, wy0, wvx, wvy = x0 + dx_s, y0 + dy_s, vx, vy
                elif shift_kind == "velocity":
                    wx0, wy0, wvx, wvy = x0, y0, vx + dx_s, vy + dy_s
                else:
                    wx0, wy0, wvx, wvy = x0, y0, vx, vy
                expected = [[F(0), wx0, wy0], [h, wx0 + wvx * h, wy0 + wvy * h]]
                if parsed != expected:
                    raise ValueError("OPPONENT_SHIFT_MISMATCH")

    return h, holder_id, roster, states, pref_digest, regime, admission_review, anchor_key


def position(s: Tuple[F, F, F, F], t: F) -> Tuple[F, F]:
    """Evaluate exact affine CV position ``(x0 + vx*t, y0 + vy*t)``."""
    return (s[0] + s[2] * t, s[1] + s[3] * t)


def check_dwell(duration: F) -> Optional[str]:
    """Check exact ``duration >= 1/5`` dwell boundary."""
    if duration < _MIN_DWELL:
        return "DWELL_VIOLATION"
    return None


def _flight_with_witness(
    start: Tuple[F, F],
    end: Tuple[F, F],
    receiver_vel: Tuple[F, F],
    dt: F,
    *,
    pass_index: int,
    passer: str,
    receiver: str,
    release_str: str,
    receive_str: str,
) -> Optional[Tuple[str, Dict[str, Any]]]:
    if dt <= 0:
        return (
            "NONPOSITIVE_FLIGHT",
            {
                "pass_index": pass_index,
                "passer": passer,
                "receiver": receiver,
                "release": release_str,
                "receive": receive_str,
                "dt": fmt(dt),
                "relation": "<=",
                "limit": "0/1",
                "predicate": "dt > 0",
            },
        )
    if start == end:
        return (
            "ZERO_DISPLACEMENT",
            {
                "pass_index": pass_index,
                "passer": passer,
                "receiver": receiver,
                "release": release_str,
                "receive": receive_str,
                "start": [fmt(start[0]), fmt(start[1])],
                "end": [fmt(end[0]), fmt(end[1])],
                "displacement_sq": "0/1",
                "relation": "==",
                "limit": "0/1",
                "predicate": "displacement_sq > 0",
            },
        )
    vx = (end[0] - start[0]) / dt
    vy = (end[1] - start[1]) / dt
    speed_sq = vx * vx + vy * vy
    if speed_sq > _MAX_FLIGHT_SPEED_SQ:
        return (
            "GENERATOR_SPEED",
            {
                "pass_index": pass_index,
                "passer": passer,
                "receiver": receiver,
                "release": release_str,
                "receive": receive_str,
                "flight_speed_sq": fmt(speed_sq),
                "relation": ">",
                "limit_sq": "225/1",
                "predicate": "flight_speed_sq <= 225/1",
            },
        )
    rvx = vx - receiver_vel[0]
    rvy = vy - receiver_vel[1]
    rel_sq = rvx * rvx + rvy * rvy
    if rel_sq > _MAX_CAPTURE_SPEED_SQ:
        return (
            "CAPTURE_SPEED",
            {
                "pass_index": pass_index,
                "passer": passer,
                "receiver": receiver,
                "release": release_str,
                "receive": receive_str,
                "relative_speed_sq": fmt(rel_sq),
                "relation": ">",
                "limit_sq": "144/1",
                "predicate": "relative_speed_sq <= 144/1",
            },
        )
    return None


def flight(states: Mapping[str, Tuple[F, F, F, F]], a: str, b: str, t: F, u: F) -> Optional[str]:
    """Check exact nonzero affine flight speed <= 15 and capture relative speed <= 12."""
    dt = u - t
    start = position(states[a], t)
    end = position(states[b], u)
    res = _flight_with_witness(
        start,
        end,
        states[b][2:],
        dt,
        pass_index=0,
        passer=a,
        receiver=b,
        release_str=fmt(t) if type(t) is F else str(t),
        receive_str=fmt(u) if type(u) is F else str(u),
    )
    return None if res is None else res[0]


def _parse_knot(knot: Sequence[Any]) -> Tuple[F, F, F]:
    if len(knot) != 3:
        raise ValueError("KNOT_NOT_TRIPLE")
    return tuple(v if type(v) is F else q(v) for v in knot)  # type: ignore[return-value]


def _seg_velocity(a: Tuple[F, F, F], b: Tuple[F, F, F]) -> Tuple[F, F]:
    dt = b[0] - a[0]
    if dt <= 0:
        raise ValueError("NON_INCREASING_KNOT_TIME")
    return ((b[1] - a[1]) / dt, (b[2] - a[2]) / dt)


def _normalize_parsed_knots(parsed: Sequence[Tuple[F, F, F]]) -> List[List[str]]:
    reduced: List[Tuple[F, F, F]] = []
    for knot in parsed:
        while len(reduced) > 1 and _seg_velocity(reduced[-2], reduced[-1]) == _seg_velocity(reduced[-1], knot):
            reduced.pop()
        reduced.append(knot)
    return [[fmt(t_q), fmt(x_q), fmt(y_q)] for t_q, x_q, y_q in reduced]


def normalize_ball_path(knots: Sequence[Sequence[Any]]) -> List[List[str]]:
    """Remove redundant intermediate collinear knots while preserving exact piecewise-linear path."""
    if len(knots) < 2:
        raise ValueError("PATH_REQUIRES_TWO_KNOTS")
    return _normalize_parsed_knots([_parse_knot(k) for k in knots])


def canonical_plan_payload(plan: Mapping[str, Any]) -> Dict[str, Any]:
    """Return canonical plan mapping (excluding ``id``) with normalized collinear ``ball_path``."""
    native = _to_json_native(plan)
    payload = {k: v for k, v in native.items() if k != "id"}
    payload["ball_path"] = normalize_ball_path(payload["ball_path"])
    return payload


def compute_plan_id(plan: Mapping[str, Any]) -> str:
    """Compute canonical SHA-256 plan ID over envelope and normalized ``ball_path``."""
    return digest(canonical(canonical_plan_payload(plan)))


def canonical_first_action_key(
    plan: Mapping[str, Any], config: Mapping[str, Any]
) -> Tuple[str, Dict[str, Any]]:
    """Return frozen ``v3.rton.engine.network_v1_1.action(plan, config)`` key verbatim."""
    key_id, key = engine_first_action(_to_json_native(plan), _to_json_native(config))
    if key_id is None or key is None:
        raise ValueError("INVALID_FIRST_ACTION")
    return key_id, key


class _WorstTopEntry:
    """Max-heap adapter retaining the K smallest ``(rank_int, serial)`` entries."""

    __slots__ = ("rank_int", "serial", "ident", "chain", "idx_times")

    def __init__(
        self,
        rank_int: int,
        serial: str,
        ident: str,
        chain: Tuple[str, ...],
        idx_times: Tuple[Tuple[int, int], ...],
    ) -> None:
        self.rank_int = rank_int
        self.serial = serial
        self.ident = ident
        self.chain = chain
        self.idx_times = idx_times

    def sort_key(self) -> Tuple[int, str]:
        return (self.rank_int, self.serial)

    def __lt__(self, other: "_WorstTopEntry") -> bool:
        return (self.rank_int, self.serial) > (other.rank_int, other.serial)


def make_plan(
    a: str,
    chain: Sequence[str],
    times: Sequence[Tuple[F, F]],
    states: Mapping[str, Tuple[F, F, F, F]],
    h: F,
    *,
    regime: str,
    horizon_str: str,
    config_digest_sha256: str,
) -> Dict[str, Any]:
    """Build normalized canonical plan mapping (without ``id``) including identity envelope."""
    knots: List[Tuple[F, F, F]] = [(F(0), *position(states[a], F(0)))]
    passes: List[Dict[str, str]] = []
    for (sender, receiver), (t_q, u_q) in zip(zip(chain, chain[1:]), times):
        for time_q, actor in ((t_q, sender), (u_q, receiver)):
            knot = (time_q, *position(states[actor], time_q))
            if knot != knots[-1]:
                knots.append(knot)
        passes.append(
            {
                "passer": sender,
                "receiver": receiver,
                "release": fmt(t_q),
                "receive": fmt(u_q),
            }
        )
    end_knot = (h, *position(states[chain[-1]], h))
    if end_knot != knots[-1]:
        knots.append(end_knot)
    return {
        "schema_version": PLAN_SCHEMA_VERSION,
        "regime": regime,
        "horizon_s": horizon_str,
        "config_digest_sha256": config_digest_sha256,
        "initial_holder": a,
        "ball_path": _normalize_parsed_knots(knots),
        "passes": passes,
    }


def schedules(a: str, actors: Sequence[str], n: int) -> Iterable[Tuple[Tuple[str, ...], Tuple[Tuple[int, int], ...]]]:
    """Yield ordered one/two-pass schedules on 1/20 s grid ticks ``1..n`` (including C=A)."""
    for b in actors:
        if b == a:
            continue
        for i in range(1, n + 1):
            yield (a, b), ((0, i),)
            for c in actors:
                if c == b:
                    continue
                for j in range(i + 1, n + 1):
                    for k in range(j + 1, n + 1):
                        yield (a, b, c), ((0, i), (j, k))


def _blocked_output(reason_codes: Sequence[str]) -> Dict[str, Any]:
    return {
        "schema_version": SCHEMA_VERSION,
        "status": "BLOCKED_EVALUATION",
        "reason_codes": list(reason_codes),
        "plans": [],
        "provenance": {
            "schema_version": SCHEMA_VERSION,
            "spec_version": SPEC_VERSION,
            "source_kind": "synthetic_fixture",
            "proposal_origin": PROPOSAL_ORIGIN_MEASUREMENT_DERIVED,
            "inferred_from_measurements": True,
            "measurement_exact": False,
            "evaluation_performed": False,
            "blocked": True,
        },
    }


def build_incomplete_candidate_bundle(
    *,
    anchor_key: Optional[str],
    horizon_s: Optional[str],
    reason_codes: Sequence[str],
    considered: int = 0,
    eligible: int = 0,
    excluded_count: int = 0,
    stage: str = "checkpoint_interrupted",
) -> Dict[str, Any]:
    """Construct an explicit non-frozen incomplete result when enumeration stops early.

    Never returns a partial candidate list as a final top-K selection.
    """
    return {
        "schema_version": INCOMPLETE_SCHEMA_VERSION_041,
        "status": "INCOMPLETE_ENUMERATION",
        "incomplete": True,
        "enumeration_complete": False,
        "candidate_universe_frozen": False,
        "partial_plans_discarded": True,
        "reason_codes": list(reason_codes) if reason_codes else ["INCOMPLETE_ENUMERATION"],
        "anchor_key": anchor_key,
        "horizon_s": horizon_s,
        "stage": stage,
        "plans": [],
        "ledger": {
            "considered": considered,
            "eligible": eligible,
            "retained_count": 0,
            "excluded_count": excluded_count,
            "enumeration_complete": False,
        },
        "provenance": {
            "schema_version": SCHEMA_VERSION,
            "spec_version": SPEC_VERSION,
            "source_kind": "synthetic_fixture",
            "proposal_origin": PROPOSAL_ORIGIN_MEASUREMENT_DERIVED,
            "inferred_from_measurements": True,
            "measurement_exact": False,
            "evaluation_performed": False,
            "enumeration_complete": False,
            "real_data_certified": False,
        },
    }


def _resolve_checkpoint_invoker(checkpoint: Optional[Callable[..., Any]]) -> Optional[Callable[[Dict[str, Any]], None]]:
    if checkpoint is None:
        return None
    if not callable(checkpoint):
        raise ValueError("INVALID_CHECKPOINT")
    sig = inspect.signature(checkpoint)
    dummy: Dict[str, Any] = {}
    try:
        sig.bind(dummy)
        return lambda info: checkpoint(info)
    except TypeError:
        try:
            sig.bind()
            return lambda _info: checkpoint()
        except TypeError as exc:
            raise ValueError("INVALID_CHECKPOINT") from exc


def _eval_flight_exact_fast(
    sxn: int,
    sxd: int,
    syn: int,
    syd: int,
    exn: int,
    exd: int,
    eyn: int,
    eyd: int,
    rvxn: int,
    rvxd: int,
    rvyn: int,
    rvyd: int,
    svxn: int,
    svxd: int,
    svyn: int,
    svyd: int,
    dti: int,
    *,
    pass_index: int,
    passer: str,
    receiver: str,
    passer_json: str,
    receiver_json: str,
    release_str: str,
    receive_str: str,
    start_str_pair: Tuple[str, str],
    end_str_pair: Tuple[str, str],
) -> Tuple[Optional[Tuple[str, Dict[str, Any], bytes]], bool, bool]:
    """Evaluate exact rational flight constraints using cross-multiplied integers.

    Returns ``(failure_or_none, same_as_sender_vel, same_as_receiver_vel)``.
    Exact ``Fraction`` witnesses are constructed only when a flight fails.
    """
    if sxn == exn and sxd == exd and syn == eyn and syd == eyd:
        wit = {
            "pass_index": pass_index,
            "passer": passer,
            "receiver": receiver,
            "release": release_str,
            "receive": receive_str,
            "start": [start_str_pair[0], start_str_pair[1]],
            "end": [end_str_pair[0], end_str_pair[1]],
            "displacement_sq": "0/1",
            "relation": "==",
            "limit": "0/1",
            "predicate": "displacement_sq > 0",
        }
        wit_bytes = (
            f'{{"displacement_sq":"0/1","end":["{end_str_pair[0]}","{end_str_pair[1]}"],'
            f'"limit":"0/1","pass_index":{pass_index},"passer":{passer_json},'
            f'"predicate":"displacement_sq > 0","receive":"{receive_str}",'
            f'"receiver":{receiver_json},"relation":"==","release":"{release_str}",'
            f'"start":["{start_str_pair[0]}","{start_str_pair[1]}"]}}'
        ).encode("utf-8")
        return ("ZERO_DISPLACEMENT", wit, wit_bytes), False, False

    dx_n = exn * sxd - sxn * exd
    dx_d = exd * sxd
    dy_n = eyn * syd - syn * eyd
    dy_d = eyd * syd

    # Check (20*dx_n/(dti*dx_d))^2 + (20*dy_n/(dti*dy_d))^2 > 225
    # Divide both sides by 25 -> 16 * ((dx_n*dy_d)^2 + (dy_n*dx_d)^2) > 9 * (dti*dx_d*dy_d)^2
    cross_x = dx_n * dy_d
    cross_y = dy_n * dx_d
    den_xy = dti * dx_d * dy_d
    sq_sum_num = cross_x * cross_x + cross_y * cross_y
    den_xy_sq = den_xy * den_xy
    if 16 * sq_sum_num > 9 * den_xy_sq:
        speed_sq = F(400 * sq_sum_num, den_xy_sq)
        speed_str = fmt(speed_sq)
        wit = {
            "pass_index": pass_index,
            "passer": passer,
            "receiver": receiver,
            "release": release_str,
            "receive": receive_str,
            "flight_speed_sq": speed_str,
            "relation": ">",
            "limit_sq": "225/1",
            "predicate": "flight_speed_sq <= 225/1",
        }
        wit_bytes = (
            f'{{"flight_speed_sq":"{speed_str}","limit_sq":"225/1",'
            f'"pass_index":{pass_index},"passer":{passer_json},'
            f'"predicate":"flight_speed_sq <= 225/1","receive":"{receive_str}",'
            f'"receiver":{receiver_json},"relation":">","release":"{release_str}"}}'
        ).encode("utf-8")
        return ("GENERATOR_SPEED", wit, wit_bytes), False, False

    # Relative capture velocity: (20*dx_n/(dti*dx_d) - rvxn/rvxd, ...)
    rx_n = 20 * dx_n * rvxd - rvxn * dti * dx_d
    rx_d = dti * dx_d * rvxd
    ry_n = 20 * dy_n * rvyd - rvyn * dti * dy_d
    ry_d = dti * dy_d * rvyd

    rcross_x = rx_n * ry_d
    rcross_y = ry_n * rx_d
    rden_xy = rx_d * ry_d
    rsq_sum_num = rcross_x * rcross_x + rcross_y * rcross_y
    rden_xy_sq = rden_xy * rden_xy
    if rsq_sum_num > 144 * rden_xy_sq:
        rel_sq = F(rsq_sum_num, rden_xy_sq)
        rel_str = fmt(rel_sq)
        wit = {
            "pass_index": pass_index,
            "passer": passer,
            "receiver": receiver,
            "release": release_str,
            "receive": receive_str,
            "relative_speed_sq": rel_str,
            "relation": ">",
            "limit_sq": "144/1",
            "predicate": "relative_speed_sq <= 144/1",
        }
        wit_bytes = (
            f'{{"limit_sq":"144/1","pass_index":{pass_index},"passer":{passer_json},'
            f'"predicate":"relative_speed_sq <= 144/1","receive":"{receive_str}",'
            f'"receiver":{receiver_json},"relation":">","relative_speed_sq":"{rel_str}",'
            f'"release":"{release_str}"}}'
        ).encode("utf-8")
        return ("CAPTURE_SPEED", wit, wit_bytes), False, False

    same_sender = (
        20 * dx_n * svxd == svxn * dti * dx_d
        and 20 * dy_n * svyd == svyn * dti * dy_d
    )
    same_receiver = rx_n == 0 and ry_n == 0
    return None, same_sender, same_receiver


def _build_candidates_impl(
    bundle: Any,
    *,
    max_candidates: int = 64,
    exclusion_sink: Optional[Callable[[Dict[str, Any]], None]] = None,
    rank_fn: Optional[Callable[[str, str], str]] = None,
    checkpoint: Optional[Callable[..., Any]] = None,
) -> Tuple[Dict[str, Any], Optional[Dict[str, Any]]]:
    t_total_start = time.perf_counter()
    try:
        if type(max_candidates) is not int or not 0 <= max_candidates <= 64:
            raise ValueError("CANDIDATE_CAP")
        if exclusion_sink is not None and not callable(exclusion_sink):
            raise ValueError("INVALID_EXCLUSION_SINK")
        if rank_fn is not None and not callable(rank_fn):
            raise ValueError("INVALID_RANK_FN")
        checkpoint_fn = _resolve_checkpoint_invoker(checkpoint)
        h, a, roster, states, pref_digest, regime, admission_review, anchor_key = validate(bundle)
    except (KeyError, TypeError, ValueError, AttributeError) as exc:
        return _blocked_output([str(exc)]), None

    checkpoint_calls = 0
    if checkpoint_fn is not None:
        checkpoint_calls += 1
        checkpoint_fn(
            {
                "stage": "post_validate",
                "considered": 0,
                "eligible": 0,
                "excluded": 0,
                "retained": 0,
            }
        )

    t_precomp_start = time.perf_counter()
    config_native = _to_json_native(bundle["config"])
    config_digest_sha256 = digest(canonical(config_native))
    world_bundle_digest_sha256 = digest(canonical(bundle))
    horizon_str = fmt(h)

    n = int(h * 20)
    actors = sorted(k for k in roster if roster[k] == roster[a])
    actor_count = len(actors)
    t_fracs = [F(idx, 20) for idx in range(n + 1)]
    t_strs = [fmt(tf) for tf in t_fracs]
    t_bytes = [s.encode("utf-8") for s in t_strs]

    # Precompute exact grid positions as integer (xn, xd, yn, yd), formatted strings, and JSON knot strings
    pos_grid_ints: Dict[str, List[Tuple[int, int, int, int]]] = {}
    pos_grid_strs: Dict[str, List[Tuple[str, str]]] = {}
    knot_json_strs: Dict[str, List[str]] = {}
    vel_ints: Dict[str, Tuple[int, int, int, int]] = {}
    actor_json_strs: Dict[str, str] = {}
    actor_json_bytes: Dict[str, bytes] = {}

    for actor in actors:
        st = states[actor]
        vel_ints[actor] = (st[2].numerator, st[2].denominator, st[3].numerator, st[3].denominator)
        aj = json.dumps(actor, ensure_ascii=False)
        actor_json_strs[actor] = aj
        actor_json_bytes[actor] = aj.encode("utf-8")

        ints_row: List[Tuple[int, int, int, int]] = []
        strs_row: List[Tuple[str, str]] = []
        knots_row: List[str] = []
        for idx in range(n + 1):
            px, py = position(st, t_fracs[idx])
            px_s = fmt(px)
            py_s = fmt(py)
            ints_row.append((px.numerator, px.denominator, py.numerator, py.denominator))
            strs_row.append((px_s, py_s))
            knots_row.append(f'["{t_strs[idx]}","{px_s}","{py_s}"]')
        pos_grid_ints[actor] = ints_row
        pos_grid_strs[actor] = strs_row
        knot_json_strs[actor] = knots_row

    # Precompute constant JSON serialization fragments for fast canonical serial assembly
    a_json = actor_json_strs[a]
    knot_a0 = knot_json_strs[a][0]
    cfg_json = json.dumps(config_digest_sha256, ensure_ascii=False)
    h_json = json.dumps(horizon_str, ensure_ascii=False)
    reg_json = json.dumps(regime, ensure_ascii=False)
    sv_json = json.dumps(PLAN_SCHEMA_VERSION, ensure_ascii=False)
    serial_mid = f',"config_digest_sha256":{cfg_json},"horizon_s":{h_json},"initial_holder":{a_json},"passes":['
    serial_tail = f'],"regime":{reg_json},"schema_version":{sv_json}}}'

    # Precompute pass JSON fragments: pass_json[(sender, receiver)][ti][ui] is tiny?
    # Wait: only precompute pass0_json[b][i] (<= 400 strings) and lazily/per-b pass1_json[c][j][k]
    pass0_json_table: Dict[str, List[str]] = {}
    for b in actors:
        if b == a:
            continue
        bj = actor_json_strs[b]
        row = [""] * (n + 1)
        for i in range(1, n + 1):
            row[i] = f'{{"passer":{a_json},"receive":"{t_strs[i]}","receiver":{bj},"release":"0/1"}}'
        pass0_json_table[b] = row

    # Precompute dwell witnesses (bounded <= 4 + 3*(n+1) entries)
    final_dwell_wit: List[Optional[Tuple[Dict[str, Any], bytes]]] = [None] * (n + 1)
    for ui in range(max(1, n - 3), n + 1):
        wit = {
            "h": horizon_str,
            "lhs": t_strs[n - ui],
            "predicate": "h - u_last >= min_dwell",
            "relation": "<",
            "rhs": "1/5",
            "u_last": t_strs[ui],
        }
        final_dwell_wit[ui] = (wit, canonical(wit).encode("utf-8"))

    mid_dwell_wit: Dict[Tuple[int, int], Tuple[Dict[str, Any], bytes]] = {}
    for u1_i in range(1, n + 1):
        for t2_i in range(u1_i + 1, min(n + 1, u1_i + 4)):
            wit = {
                "lhs": t_strs[t2_i - u1_i],
                "predicate": "t2 - u1 >= min_dwell",
                "relation": "<",
                "rhs": "1/5",
                "t2": t_strs[t2_i],
                "u1": t_strs[u1_i],
            }
            mid_dwell_wit[(u1_i, t2_i)] = (wit, canonical(wit).encode("utf-8"))

    # Precompute 1-pass and 2-pass exclusion line middle parts for FINAL_DWELL and MID_DWELL
    # Line format: {"chain":<chain>,"reason":"<r>","times":<times>,"witness":<wit>}\n
    # Notice for FINAL_DWELL and MID_DWELL, the tail from ,"reason": onward depends ONLY on (i, j, k)!
    # Bounded size: for n<=40, at most ~7000 small byte strings (< 1 MB).
    fd_1pass_tail: List[Optional[bytes]] = [None] * (n + 1)
    for i in range(max(1, n - 3), n + 1):
        _, wb = final_dwell_wit[i]  # type: ignore[misc]
        fd_1pass_tail[i] = (
            b',"reason":"FINAL_DWELL","times":[["0/1","'
            + t_bytes[i]
            + b'"]],"witness":'
            + wb
            + b"}\n"
        )

    times_2p: List[List[List[bytes]]] = [[[] for _ in range(n + 1)] for _ in range(n + 1)]
    fd_2p: List[List[List[bytes]]] = [[[] for _ in range(n + 1)] for _ in range(n + 1)]
    md_2p: List[List[List[bytes]]] = [[[] for _ in range(n + 1)] for _ in range(n + 1)]
    n_fd_cutoff = n - 3  # k >= n_fd_cutoff => FINAL_DWELL
    empty_row: List[bytes] = [b""] * (n + 1)
    for i in range(1, n - 1):
        ti_b = t_bytes[i]
        for j in range(i + 1, n):
            tj_b = t_bytes[j]
            prefix_ij = b'[["0/1","' + ti_b + b'"],["' + tj_b + b'","'
            t_row = list(empty_row)
            fd_row = list(empty_row)
            md_row = list(empty_row)
            is_mid = (j - i) < 4
            for k in range(j + 1, n + 1):
                t2b = prefix_ij + t_bytes[k] + b'"]]'
                t_row[k] = t2b
                if k >= n_fd_cutoff:
                    _, wb = final_dwell_wit[k]  # type: ignore[misc]
                    fd_row[k] = b',"reason":"FINAL_DWELL","times":' + t2b + b',"witness":' + wb + b"}\n"
                elif is_mid:
                    _, wb = mid_dwell_wit[(i, j)]
                    md_row[k] = b',"reason":"MID_DWELL","times":' + t2b + b',"witness":' + wb + b"}\n"
            times_2p[i][j] = t_row
            fd_2p[i][j] = fd_row
            md_2p[i][j] = md_row

    reason_bytes_map = {
        "ZERO_DISPLACEMENT": b',"reason":"ZERO_DISPLACEMENT","times":',
        "GENERATOR_SPEED": b',"reason":"GENERATOR_SPEED","times":',
        "CAPTURE_SPEED": b',"reason":"CAPTURE_SPEED","times":',
        "NONPOSITIVE_FLIGHT": b',"reason":"NONPOSITIVE_FLIGHT","times":',
    }

    heap: List[_WorstTopEntry] = []
    considered = 0
    eligible = 0
    duplicates = 0
    duplicate_aliases: List[Dict[str, str]] = []
    seen_plan_digests: set[bytes] = set()
    exclusions: Dict[str, int] = {}
    exclusion_witnesses: Dict[str, List[Dict[str, Any]]] = {}
    witness_counts: Dict[str, int] = {}
    exclusion_hasher = hashlib.sha256()
    hash_chunk: List[bytes] = []
    chunk_append = hash_chunk.append

    rank_base_hasher = hashlib.sha256(f"{RANKING_SEED}|{anchor_key}|".encode("utf-8"))
    sha256_fn = hashlib.sha256
    heap_push = heapq.heappush
    heap_replace = heapq.heapreplace

    a_pos_0 = pos_grid_ints[a][0]
    a_pos_0_s = pos_grid_strs[a][0]
    a_vel = vel_ints[a]

    next_cp_considered = _CHECKPOINT_CONSIDERED_INTERVAL
    next_cp_eligible = _CHECKPOINT_ELIGIBLE_INTERVAL

    def _flush_hash_chunk() -> None:
        if hash_chunk:
            exclusion_hasher.update(b"".join(hash_chunk))
            hash_chunk.clear()

    def _record_exclusion(
        chain_list: List[str],
        chain_bytes_prefix: bytes,
        times_str_list: List[List[str]],
        reason: str,
        wit_obj: Dict[str, Any],
        line_bytes: bytes,
    ) -> None:
        exclusions[reason] = exclusions.get(reason, 0) + 1
        hash_chunk.append(line_bytes)
        if len(hash_chunk) >= _HASH_FLUSH_LINES:
            _flush_hash_chunk()
        w_cnt = witness_counts.get(reason, 0)
        if w_cnt < EXCLUSION_WITNESS_CAP or exclusion_sink is not None:
            rec = {
                "chain": chain_list,
                "times": times_str_list,
                "reason": reason,
                "witness": wit_obj,
            }
            if w_cnt < EXCLUSION_WITNESS_CAP:
                exclusion_witnesses.setdefault(reason, []).append(rec)
                witness_counts[reason] = w_cnt + 1
            if exclusion_sink is not None:
                exclusion_sink(rec)

    t_enum_start = time.perf_counter()
    if checkpoint_fn is not None:
        checkpoint_calls += 1
        checkpoint_fn(
            {
                "stage": "pre_enumeration",
                "considered": 0,
                "eligible": 0,
                "excluded": 0,
                "retained": 0,
            }
        )

    sink_is_none = exclusion_sink is None
    pass0_eval_count = 0
    pass1_eval_count = 0

    for b in actors:
        if b == a:
            continue

        b_pos_ints = pos_grid_ints[b]
        b_pos_strs = pos_grid_strs[b]
        b_vel = vel_ints[b]
        b_knots = knot_json_strs[b]
        bj_str = actor_json_strs[b]
        b_bytes = actor_json_bytes[b]
        a_bytes = actor_json_bytes[a]
        chain_ab_list = [a, b]
        chain_ab_prefix = b'{"chain":[' + a_bytes + b"," + b_bytes + b"]"
        knot_bn = b_knots[n]

        # Precompute Pass 0 (a -> b, 0 -> i) for i in 1..n_fd_cutoff-1 for current b ONLY (bounded O(n))
        pass0_table: List[Optional[Tuple[Optional[Tuple[str, Dict[str, Any], bytes]], bool, str]]] = [None] * (n + 1)
        any_pass0_ok = False
        for i in range(1, max(1, n_fd_cutoff)):
            fail_0, _same_a, same_b = _eval_flight_exact_fast(
                a_pos_0[0], a_pos_0[1], a_pos_0[2], a_pos_0[3],
                b_pos_ints[i][0], b_pos_ints[i][1], b_pos_ints[i][2], b_pos_ints[i][3],
                b_vel[0], b_vel[1], b_vel[2], b_vel[3],
                a_vel[0], a_vel[1], a_vel[2], a_vel[3],
                i,
                pass_index=0,
                passer=a,
                receiver=b,
                passer_json=a_json,
                receiver_json=bj_str,
                release_str="0/1",
                receive_str=t_strs[i],
                start_str_pair=a_pos_0_s,
                end_str_pair=b_pos_strs[i],
            )
            pass0_eval_count += 1
            if fail_0 is None:
                any_pass0_ok = True
            bp_prefix = f"[{knot_a0}" if same_b else f"[{knot_a0},{b_knots[i]}"
            pass0_table[i] = (fail_0, same_b, bp_prefix)

        c_actors = [c for c in actors if c != b]
        chain_abc_meta: Dict[str, Tuple[bytes, List[str]]] = {}
        for c in c_actors:
            chain_abc_meta[c] = (
                b'{"chain":[' + a_bytes + b"," + b_bytes + b"," + actor_json_bytes[c] + b"]",
                [a, b, c],
            )

        # Lazily precompute Pass 1 (b -> c, j -> k) ONLY if at least one Pass 0 succeeds for current b
        pass1_per_c: Dict[str, List[List[Any]]] = {}
        if any_pass0_ok:
            if checkpoint_fn is not None:
                checkpoint_calls += 1
                checkpoint_fn(
                    {
                        "stage": "pre_pass1_precompute",
                        "receiver_b": b,
                        "considered": considered,
                        "eligible": eligible,
                        "excluded": considered - eligible,
                        "retained": len(heap),
                    }
                )
            for c in c_actors:
                c_pos_ints = pos_grid_ints[c]
                c_pos_strs = pos_grid_strs[c]
                c_vel = vel_ints[c]
                c_knots = knot_json_strs[c]
                cj_str = actor_json_strs[c]
                knot_cn = c_knots[n]

                grid: List[List[Any]] = [[None] * (n + 1) for _ in range(n + 1)]
                for j in range(5, n_fd_cutoff - 1):
                    jb_int = b_pos_ints[j]
                    jb_str = b_pos_strs[j]
                    jb_knot = b_knots[j]
                    row_j = grid[j]
                    for k in range(j + 1, n_fd_cutoff):
                        fail_1, same_b1, same_c1 = _eval_flight_exact_fast(
                            jb_int[0], jb_int[1], jb_int[2], jb_int[3],
                            c_pos_ints[k][0], c_pos_ints[k][1], c_pos_ints[k][2], c_pos_ints[k][3],
                            c_vel[0], c_vel[1], c_vel[2], c_vel[3],
                            b_vel[0], b_vel[1], b_vel[2], b_vel[3],
                            k - j,
                            pass_index=1,
                            passer=b,
                            receiver=c,
                            passer_json=bj_str,
                            receiver_json=cj_str,
                            release_str=t_strs[j],
                            receive_str=t_strs[k],
                            start_str_pair=jb_str,
                            end_str_pair=c_pos_strs[k],
                        )
                        pass1_eval_count += 1
                        if fail_1 is not None:
                            r1, wit1_obj, wit1_bytes = fail_1
                            row_j[k] = (
                                False,
                                r1,
                                wit1_obj,
                                reason_bytes_map[r1],
                                b',"witness":' + wit1_bytes + b"}\n",
                            )
                        else:
                            if same_b1:
                                if same_c1:
                                    bp_tail = f",{knot_cn}]"
                                else:
                                    bp_tail = f",{c_knots[k]},{knot_cn}]"
                            else:
                                if same_c1:
                                    bp_tail = f",{jb_knot},{knot_cn}]"
                                else:
                                    bp_tail = f",{jb_knot},{c_knots[k]},{knot_cn}]"
                            p1_json = f'{{"passer":{bj_str},"receive":"{t_strs[k]}","receiver":{cj_str},"release":"{t_strs[j]}"}}'
                            row_j[k] = (True, bp_tail, p1_json)
                pass1_per_c[c] = grid

        for i in range(1, n + 1):
            pass0_str = pass0_json_table[b][i]

            # 1-pass: (a, b), ((0, i),)
            considered += 1
            if i >= n_fd_cutoff:
                fail_0 = None
                bp_prefix = ""
                wit_fd, _ = final_dwell_wit[i]  # type: ignore[misc]
                _record_exclusion(
                    chain_ab_list,
                    chain_ab_prefix,
                    [["0/1", t_strs[i]]],
                    "FINAL_DWELL",
                    wit_fd,
                    chain_ab_prefix + fd_1pass_tail[i],  # type: ignore[operator]
                )
            else:
                fail_0, _same_b0, bp_prefix = pass0_table[i]  # type: ignore[misc]
                if fail_0 is not None:
                    r0, wit0_obj, wit0_bytes = fail_0
                    line_1p = (
                        chain_ab_prefix
                        + reason_bytes_map[r0]
                        + b'[["0/1","'
                        + t_bytes[i]
                        + b'"]],"witness":'
                        + wit0_bytes
                        + b"}\n"
                    )
                    _record_exclusion(
                        chain_ab_list,
                        chain_ab_prefix,
                        [["0/1", t_strs[i]]],
                        r0,
                        wit0_obj,
                        line_1p,
                    )
                else:
                    serial = f'{{"ball_path":{bp_prefix},{knot_bn}]{serial_mid}{pass0_str}{serial_tail}'
                    serial_bytes = serial.encode("utf-8")
                    ident_bytes = sha256_fn(serial_bytes).digest()
                    eligible += 1
                    if ident_bytes in seen_plan_digests:
                        duplicates += 1
                        if len(duplicate_aliases) < 64:
                            duplicate_aliases.append({"id": ident_bytes.hex(), "chain": f"{a},{b}"})
                    else:
                        seen_plan_digests.add(ident_bytes)
                        if max_candidates > 0:
                            if rank_fn is not None:
                                rank_int = int(rank_fn(anchor_key, serial), 16)
                            else:
                                rh = rank_base_hasher.copy()
                                rh.update(serial_bytes)
                                rank_int = int.from_bytes(rh.digest(), "big")
                            if len(heap) < max_candidates:
                                heap_push(heap, _WorstTopEntry(rank_int, serial, ident_bytes.hex(), (a, b), ((0, i),)))
                            elif (rank_int, serial) < heap[0].sort_key():
                                heap_replace(heap, _WorstTopEntry(rank_int, serial, ident_bytes.hex(), (a, b), ((0, i),)))

            if checkpoint_fn is not None and (considered >= next_cp_considered or eligible >= next_cp_eligible):
                if considered >= next_cp_considered:
                    next_cp_considered = ((considered // _CHECKPOINT_CONSIDERED_INTERVAL) + 1) * _CHECKPOINT_CONSIDERED_INTERVAL
                if eligible >= next_cp_eligible:
                    next_cp_eligible = ((eligible // _CHECKPOINT_ELIGIBLE_INTERVAL) + 1) * _CHECKPOINT_ELIGIBLE_INTERVAL
                checkpoint_calls += 1
                checkpoint_fn(
                    {
                        "stage": "enumeration_loop",
                        "considered": considered,
                        "eligible": eligible,
                        "excluded": considered - eligible,
                        "retained": len(heap),
                    }
                )

            # 2-pass: (a, b, c), ((0, i), (j, k))
            if fail_0 is not None:
                r0, wit0_obj, wit0_bytes = fail_0
                r0_mid_bytes = reason_bytes_map[r0]
                r0_wit_suffix = b',"witness":' + wit0_bytes + b"}\n"
                need_r0_wit = not sink_is_none or witness_counts.get(r0, 0) < EXCLUSION_WITNESS_CAP
            else:
                r0 = ""
                wit0_obj = {}
                r0_mid_bytes = b""
                r0_wit_suffix = b""
                need_r0_wit = False

            ti_str = t_strs[i]
            j_mid_end = min(n, i + 4)
            need_md_wit = not sink_is_none or witness_counts.get("MID_DWELL", 0) < EXCLUSION_WITNESS_CAP
            need_fd_wit = not sink_is_none or witness_counts.get("FINAL_DWELL", 0) < EXCLUSION_WITNESS_CAP

            for c in c_actors:
                chain_abc_prefix, chain_abc_list = chain_abc_meta[c]
                grid_c = pass1_per_c[c] if (fail_0 is None and i < n_fd_cutoff) else None

                # Region 1: j in [i+1, min(n, i+4)) -> MID_DWELL (or FINAL_DWELL if k >= n_fd_cutoff)
                for j in range(i + 1, j_mid_end):
                    tj_str = t_strs[j]
                    md_row_ij = md_2p[i][j]
                    fd_row_ij = fd_2p[i][j]
                    k_md_end = n_fd_cutoff if n_fd_cutoff > j + 1 else j + 1
                    if k_md_end > j + 1:
                        if not need_md_wit:
                            count_md = k_md_end - (j + 1)
                            considered += count_md
                            exclusions["MID_DWELL"] = exclusions.get("MID_DWELL", 0) + count_md
                            for k in range(j + 1, k_md_end):
                                chunk_append(chain_abc_prefix)
                                chunk_append(md_row_ij[k])
                            if len(hash_chunk) >= _HASH_FLUSH_LINES:
                                _flush_hash_chunk()
                        else:
                            md_wit_obj, _ = mid_dwell_wit[(i, j)]
                            for k in range(j + 1, k_md_end):
                                considered += 1
                                _record_exclusion(
                                    chain_abc_list,
                                    chain_abc_prefix,
                                    [["0/1", ti_str], [tj_str, t_strs[k]]],
                                    "MID_DWELL",
                                    md_wit_obj,
                                    chain_abc_prefix + md_row_ij[k],
                                )
                            need_md_wit = not sink_is_none or witness_counts.get("MID_DWELL", 0) < EXCLUSION_WITNESS_CAP

                    for k in range(max(j + 1, n_fd_cutoff), n + 1):
                        considered += 1
                        if not need_fd_wit:
                            exclusions["FINAL_DWELL"] = exclusions.get("FINAL_DWELL", 0) + 1
                            chunk_append(chain_abc_prefix)
                            chunk_append(fd_row_ij[k])
                            if len(hash_chunk) >= _HASH_FLUSH_LINES:
                                _flush_hash_chunk()
                        else:
                            fd_wit_obj, _ = final_dwell_wit[k]  # type: ignore[misc]
                            _record_exclusion(
                                chain_abc_list,
                                chain_abc_prefix,
                                [["0/1", ti_str], [tj_str, t_strs[k]]],
                                "FINAL_DWELL",
                                fd_wit_obj,
                                chain_abc_prefix + fd_row_ij[k],
                            )
                            need_fd_wit = not sink_is_none or witness_counts.get("FINAL_DWELL", 0) < EXCLUSION_WITNESS_CAP

                # Region 2: j >= i + 4
                for j in range(i + 4, n + 1):
                    tj_str = t_strs[j]
                    t_row_ij = times_2p[i][j]
                    fd_row_ij = fd_2p[i][j]
                    k_split = n_fd_cutoff if n_fd_cutoff > j + 1 else j + 1

                    if k_split > j + 1:
                        if fail_0 is not None:
                            line_p0_prefix = chain_abc_prefix + r0_mid_bytes
                            if not need_r0_wit:
                                count_r0 = k_split - (j + 1)
                                considered += count_r0
                                exclusions[r0] = exclusions.get(r0, 0) + count_r0
                                for k in range(j + 1, k_split):
                                    chunk_append(line_p0_prefix)
                                    chunk_append(t_row_ij[k])
                                    chunk_append(r0_wit_suffix)
                                if len(hash_chunk) >= _HASH_FLUSH_LINES:
                                    _flush_hash_chunk()
                            else:
                                for k in range(j + 1, k_split):
                                    considered += 1
                                    _record_exclusion(
                                        chain_abc_list,
                                        chain_abc_prefix,
                                        [["0/1", ti_str], [tj_str, t_strs[k]]],
                                        r0,
                                        wit0_obj,
                                        line_p0_prefix + t_row_ij[k] + r0_wit_suffix,
                                    )
                                need_r0_wit = not sink_is_none or witness_counts.get(r0, 0) < EXCLUSION_WITNESS_CAP
                        else:
                            row_j = grid_c[j]  # type: ignore[index]
                            for k in range(j + 1, k_split):
                                considered += 1
                                p1_entry = row_j[k]
                                if not p1_entry[0]:
                                    _, r1, wit1_obj, r1_mid_bytes, r1_wit_suffix = p1_entry
                                    if sink_is_none and witness_counts.get(r1, 0) >= EXCLUSION_WITNESS_CAP:
                                        exclusions[r1] = exclusions.get(r1, 0) + 1
                                        chunk_append(chain_abc_prefix)
                                        chunk_append(r1_mid_bytes)
                                        chunk_append(t_row_ij[k])
                                        chunk_append(r1_wit_suffix)
                                        if len(hash_chunk) >= _HASH_FLUSH_LINES:
                                            _flush_hash_chunk()
                                    else:
                                        _record_exclusion(
                                            chain_abc_list,
                                            chain_abc_prefix,
                                            [["0/1", ti_str], [tj_str, t_strs[k]]],
                                            r1,
                                            wit1_obj,
                                            chain_abc_prefix
                                            + r1_mid_bytes
                                            + t_row_ij[k]
                                            + r1_wit_suffix,
                                        )
                                else:
                                    _, bp_tail, pass1_str = p1_entry
                                    serial = (
                                        f'{{"ball_path":{bp_prefix}{bp_tail}{serial_mid}'
                                        f"{pass0_str},{pass1_str}{serial_tail}"
                                    )
                                    serial_bytes = serial.encode("utf-8")
                                    ident_bytes = sha256_fn(serial_bytes).digest()
                                    eligible += 1
                                    if ident_bytes in seen_plan_digests:
                                        duplicates += 1
                                        if len(duplicate_aliases) < 64:
                                            duplicate_aliases.append(
                                                {"id": ident_bytes.hex(), "chain": f"{a},{b},{c}"}
                                            )
                                    else:
                                        seen_plan_digests.add(ident_bytes)
                                        if max_candidates > 0:
                                            if rank_fn is not None:
                                                rank_int = int(rank_fn(anchor_key, serial), 16)
                                            else:
                                                rh = rank_base_hasher.copy()
                                                rh.update(serial_bytes)
                                                rank_int = int.from_bytes(rh.digest(), "big")
                                            if len(heap) < max_candidates:
                                                heap_push(
                                                    heap,
                                                    _WorstTopEntry(
                                                        rank_int,
                                                        serial,
                                                        ident_bytes.hex(),
                                                        (a, b, c),
                                                        ((0, i), (j, k)),
                                                    ),
                                                )
                                            elif (rank_int, serial) < heap[0].sort_key():
                                                heap_replace(
                                                    heap,
                                                    _WorstTopEntry(
                                                        rank_int,
                                                        serial,
                                                        ident_bytes.hex(),
                                                        (a, b, c),
                                                        ((0, i), (j, k)),
                                                    ),
                                                )

                    # Final dwell tail k >= n_fd_cutoff
                    for k in range(max(j + 1, n_fd_cutoff), n + 1):
                        considered += 1
                        if not need_fd_wit:
                            exclusions["FINAL_DWELL"] = exclusions.get("FINAL_DWELL", 0) + 1
                            chunk_append(chain_abc_prefix)
                            chunk_append(fd_row_ij[k])
                            if len(hash_chunk) >= _HASH_FLUSH_LINES:
                                _flush_hash_chunk()
                        else:
                            fd_wit_obj, _ = final_dwell_wit[k]  # type: ignore[misc]
                            _record_exclusion(
                                chain_abc_list,
                                chain_abc_prefix,
                                [["0/1", ti_str], [tj_str, t_strs[k]]],
                                "FINAL_DWELL",
                                fd_wit_obj,
                                chain_abc_prefix + fd_row_ij[k],
                            )
                            need_fd_wit = not sink_is_none or witness_counts.get("FINAL_DWELL", 0) < EXCLUSION_WITNESS_CAP

                    if checkpoint_fn is not None and (considered >= next_cp_considered or eligible >= next_cp_eligible):
                        if considered >= next_cp_considered:
                            next_cp_considered = ((considered // _CHECKPOINT_CONSIDERED_INTERVAL) + 1) * _CHECKPOINT_CONSIDERED_INTERVAL
                        if eligible >= next_cp_eligible:
                            next_cp_eligible = ((eligible // _CHECKPOINT_ELIGIBLE_INTERVAL) + 1) * _CHECKPOINT_ELIGIBLE_INTERVAL
                        checkpoint_calls += 1
                        checkpoint_fn(
                            {
                                "stage": "enumeration_loop",
                                "considered": considered,
                                "eligible": eligible,
                                "excluded": considered - eligible,
                                "retained": len(heap),
                            }
                        )

    _flush_hash_chunk()
    t_enum_end = time.perf_counter()

    if checkpoint_fn is not None:
        checkpoint_calls += 1
        checkpoint_fn(
            {
                "stage": "post_enumeration",
                "considered": considered,
                "eligible": eligible,
                "excluded": considered - eligible,
                "retained": len(heap),
            }
        )

    selected = sorted(heap, key=lambda item: item.sort_key())
    plans: List[Dict[str, Any]] = []
    for item in selected:
        times_q = tuple((t_fracs[ti], t_fracs[ui]) for ti, ui in item.idx_times)
        plan_body = make_plan(
            a,
            item.chain,
            times_q,
            states,
            h,
            regime=regime,
            horizon_str=horizon_str,
            config_digest_sha256=config_digest_sha256,
        )
        plans.append({"id": item.ident, **plan_body})

    if checkpoint_fn is not None:
        checkpoint_calls += 1
        checkpoint_fn(
            {
                "stage": "pre_first_action_grouping",
                "considered": considered,
                "eligible": eligible,
                "excluded": considered - eligible,
                "retained": len(plans),
            }
        )

    groups: Dict[str, Dict[str, Any]] = {}
    group_terminal_sets: Dict[str, set[Tuple[F, F]]] = {}
    for plan in plans:
        key_id, key = canonical_first_action_key(plan, config_native)
        grp = groups.get(key_id)
        if grp is None:
            grp = {
                "first_action_key": key,
                "plan_ids": [],
                "one_pass_plan_ids": [],
                "two_pass_plan_ids": [],
                "terminal_coordinates": [],
                "distinct_terminal_coordinate_count": 0,
            }
            groups[key_id] = grp
            group_terminal_sets[key_id] = set()
        grp["plan_ids"].append(plan["id"])
        if len(plan["passes"]) == 1:
            grp["one_pass_plan_ids"].append(plan["id"])
        else:
            grp["two_pass_plan_ids"].append(plan["id"])
            last_p = plan["passes"][-1]
            term_xy = position(states[last_p["receiver"]], q(last_p["receive"]))
            group_terminal_sets[key_id].add(term_xy)

    for key_id, grp in groups.items():
        sorted_coords = sorted(group_terminal_sets[key_id])
        grp["terminal_coordinates"] = [[fmt(cx), fmt(cy)] for cx, cy in sorted_coords]
        grp["distinct_terminal_coordinate_count"] = len(sorted_coords)

    sorted_exclusions = {k: exclusions[k] for k in sorted(exclusions)}
    sorted_witnesses = {k: exclusion_witnesses[k] for k in sorted(exclusion_witnesses)}
    excluded_count = sum(sorted_exclusions.values())

    if checkpoint_fn is not None:
        checkpoint_calls += 1
        checkpoint_fn(
            {
                "stage": "pre_final_digest",
                "considered": considered,
                "eligible": eligible,
                "excluded": excluded_count,
                "retained": len(plans),
            }
        )

    result = {
        "schema_version": SCHEMA_VERSION,
        "status": "PROPOSALS_READY",
        "reason_codes": [],
        "plans": plans,
        "ledger": {
            "anchor_key": anchor_key,
            "horizon_s": horizon_str,
            "considered": considered,
            "eligible": eligible,
            "retained_count": len(plans),
            "excluded_count": excluded_count,
            "exclusions": sorted_exclusions,
            "exclusion_witness_cap_per_reason": EXCLUSION_WITNESS_CAP,
            "exclusion_witnesses": sorted_witnesses,
            "exclusion_stream_digest_sha256": exclusion_hasher.hexdigest(),
            "exclusion_log_contract": (
                "Compact bounded ledger: counts + up to 3 exact rational inequality witnesses "
                "per exclusion reason + deterministic SHA-256 stream digest over compact canonical "
                "JSON lines ({chain,reason,times,witness}); full per-tuple stream available via "
                "optional exclusion_sink without unbounded in-memory materialization."
            ),
            "cap_omissions": (eligible - duplicates) - len(plans),
            "duplicates": duplicates,
            "duplicate_aliases": duplicate_aliases,
            "enumeration": "exhaustive ordered distinct-adjacent focal actors and strictly ordered 1/20 s grid timings",
            "groups": groups,
        },
        "provenance": {
            "schema_version": SCHEMA_VERSION,
            "spec_version": SPEC_VERSION,
            "source_kind": "synthetic_fixture",
            "derived_from_real_match": False,
            "proposal_origin": PROPOSAL_ORIGIN_MEASUREMENT_DERIVED,
            "inferred_from_measurements": True,
            "measurement_exact": False,
            "proposed_trajectories_are_actual_observations": False,
            "future_information_used": False,
            "events_exposed": False,
            "evaluation_performed": False,
            "admission_review": admission_review,
            "real_data_certified": False,
            "estimator_regime": regime,
            "anchor_key": anchor_key,
            "horizon_s": horizon_str,
            "source_prefix_digest_sha256": pref_digest,
            "config_digest_sha256": config_digest_sha256,
            "world_bundle_digest_sha256": world_bundle_digest_sha256,
            "plans_digest_sha256": digest(canonical(plans)),
            "ranking_seed": RANKING_SEED,
        },
    }

    t_total_end = time.perf_counter()
    metrics = {
        "schema_version": METRICS_SCHEMA_VERSION_041,
        "outside_hashed_payload": True,
        "walltime_total_s": t_total_end - t_total_start,
        "walltime_precompute_s": t_enum_start - t_precomp_start,
        "walltime_enumeration_s": t_enum_end - t_enum_start,
        "considered": considered,
        "eligible": eligible,
        "excluded_count": excluded_count,
        "retained_count": len(plans),
        "actor_count": actor_count,
        "horizon_ticks": n,
        "unique_pass0_flight_evals": pass0_eval_count,
        "unique_pass1_flight_evals": pass1_eval_count,
        "checkpoint_calls": checkpoint_calls,
    }
    return result, metrics


def build_candidates(
    bundle: Any,
    *,
    max_candidates: int = 64,
    exclusion_sink: Optional[Callable[[Dict[str, Any]], None]] = None,
    rank_fn: Optional[Callable[[str, str], str]] = None,
    checkpoint: Optional[Callable[..., Any]] = None,
) -> Dict[str, Any]:
    """Enumerate exact rational one/two-pass candidate plans over a synthetic 9-world bundle."""
    result, _ = _build_candidates_impl(
        bundle,
        max_candidates=max_candidates,
        exclusion_sink=exclusion_sink,
        rank_fn=rank_fn,
        checkpoint=checkpoint,
    )
    return result


def build_candidates_with_metrics(
    bundle: Any,
    *,
    max_candidates: int = 64,
    exclusion_sink: Optional[Callable[[Dict[str, Any]], None]] = None,
    rank_fn: Optional[Callable[[str, str], str]] = None,
    checkpoint: Optional[Callable[..., Any]] = None,
) -> Dict[str, Any]:
    """Return ``candidate_bundle`` plus explicitly versioned additive metrics outside hashed payload."""
    result, metrics = _build_candidates_impl(
        bundle,
        max_candidates=max_candidates,
        exclusion_sink=exclusion_sink,
        rank_fn=rank_fn,
        checkpoint=checkpoint,
    )
    return {
        "candidate_bundle": result,
        "metrics_041": metrics,
    }
