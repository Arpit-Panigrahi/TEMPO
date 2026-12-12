"""Exact, outcome-blind synthetic candidate proposals (R10 / RTON-toy.1.1).

Reconciled with ``trajectories_039.build_worlds`` (``proposal_origin="prefix_measurement_derived"``,
``inferred_from_measurements=True``, ``measurement_exact=False``) and
``provenance_039.validate_candidate_bundle_provenance``.

Epistemic & Operational Separation:
- Accepts ONLY validated synthetic ``rton.empirical.world_bundle.v1`` proposal bundles.
- Never relabels measurement-derived proposals as ``explicit_rational_declaration`` or
  ``inferred_from_measurements=False``.
- Outcome-blind: never reads defender coordinates/outcomes for ranking or filtering.
- No engine evaluation, no admission approval, and no football realism/success claims.
"""

from __future__ import annotations

import hashlib
import heapq
import json
import re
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

    # Enforce strict JSON-native / no-float across entire input bundle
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

    __slots__ = ("rank_int", "serial", "ident", "plan")

    def __init__(self, rank_int: int, serial: str, ident: str, plan: Dict[str, Any]) -> None:
        self.rank_int = rank_int
        self.serial = serial
        self.ident = ident
        self.plan = plan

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


def build_candidates(
    bundle: Any,
    *,
    max_candidates: int = 64,
    exclusion_sink: Optional[Callable[[Dict[str, Any]], None]] = None,
    rank_fn: Optional[Callable[[str, str], str]] = None,
) -> Dict[str, Any]:
    """Enumerate exact rational one/two-pass candidate plans over a synthetic 9-world bundle."""
    try:
        if type(max_candidates) is not int or not 0 <= max_candidates <= 64:
            raise ValueError("CANDIDATE_CAP")
        if exclusion_sink is not None and not callable(exclusion_sink):
            raise ValueError("INVALID_EXCLUSION_SINK")
        if rank_fn is not None and not callable(rank_fn):
            raise ValueError("INVALID_RANK_FN")
        h, a, roster, states, pref_digest, regime, admission_review, anchor_key = validate(bundle)
    except (KeyError, TypeError, ValueError, AttributeError) as exc:
        return _blocked_output([str(exc)])

    config_native = _to_json_native(bundle["config"])
    config_digest_sha256 = digest(canonical(config_native))
    world_bundle_digest_sha256 = digest(canonical(bundle))
    horizon_str = fmt(h)

    n = int(h * 20)
    actors = sorted(k for k in roster if roster[k] == roster[a])
    t_fracs = [F(idx, 20) for idx in range(n + 1)]
    t_strs = [fmt(tf) for tf in t_fracs]
    pos_grid: Dict[str, List[Tuple[F, F]]] = {
        actor: [position(states[actor], tf) for tf in t_fracs] for actor in actors
    }
    vel_map: Dict[str, Tuple[F, F]] = {actor: states[actor][2:] for actor in actors}

    flight_cache: Dict[Tuple[str, str, int, int], Optional[Tuple[str, Dict[str, Any], str]]] = {}
    dwell_witness_cache: Dict[Tuple[str, int, int], Tuple[Dict[str, Any], str]] = {}
    chain_json_cache: Dict[Tuple[str, ...], str] = {}

    def _get_chain_json(chain: Tuple[str, ...]) -> str:
        cached = chain_json_cache.get(chain)
        if cached is None:
            cached = canonical(list(chain))
            chain_json_cache[chain] = cached
        return cached

    def _eval_flight(sender: str, receiver: str, ti: int, ui: int, pass_idx: int) -> Optional[Tuple[str, Dict[str, Any], str]]:
        ck = (sender, receiver, ti, ui)
        if ck in flight_cache:
            cached = flight_cache[ck]
            if cached is None:
                return None
            reason_c, wit_c, _ = cached
            if wit_c["pass_index"] == pass_idx:
                return cached
            wit_adj = {**wit_c, "pass_index": pass_idx}
            return reason_c, wit_adj, canonical(wit_adj)
        res = _flight_with_witness(
            pos_grid[sender][ti],
            pos_grid[receiver][ui],
            vel_map[receiver],
            t_fracs[ui] - t_fracs[ti],
            pass_index=pass_idx,
            passer=sender,
            receiver=receiver,
            release_str=t_strs[ti],
            receive_str=t_strs[ui],
        )
        if res is None:
            flight_cache[ck] = None
            return None
        reason_f, wit_f = res
        packed = (reason_f, wit_f, canonical(wit_f))
        flight_cache[ck] = packed
        return packed

    def _get_final_dwell_witness(u_last_i: int) -> Tuple[Dict[str, Any], str]:
        dk = ("FINAL_DWELL", u_last_i, n)
        cached = dwell_witness_cache.get(dk)
        if cached is None:
            wit = {
                "h": horizon_str,
                "lhs": t_strs[n - u_last_i],
                "predicate": "h - u_last >= min_dwell",
                "relation": "<",
                "rhs": "1/5",
                "u_last": t_strs[u_last_i],
            }
            cached = (wit, canonical(wit))
            dwell_witness_cache[dk] = cached
        return cached

    def _get_mid_dwell_witness(u1_i: int, t2_i: int) -> Tuple[Dict[str, Any], str]:
        dk = ("MID_DWELL", u1_i, t2_i)
        cached = dwell_witness_cache.get(dk)
        if cached is None:
            wit = {
                "lhs": t_strs[t2_i - u1_i],
                "predicate": "t2 - u1 >= min_dwell",
                "relation": "<",
                "rhs": "1/5",
                "t2": t_strs[t2_i],
                "u1": t_strs[u1_i],
            }
            cached = (wit, canonical(wit))
            dwell_witness_cache[dk] = cached
        return cached

    heap: List[_WorstTopEntry] = []
    considered = 0
    eligible = 0
    duplicates = 0
    duplicate_aliases: List[Dict[str, str]] = []
    seen_plan_ids: set[str] = set()
    exclusions: Dict[str, int] = {}
    exclusion_witnesses: Dict[str, List[Dict[str, Any]]] = {}
    exclusion_hasher = hashlib.sha256()

    for chain, idx_times in schedules(a, actors, n):
        considered += 1
        excl_reason: Optional[str] = None
        wit_obj: Optional[Dict[str, Any]] = None
        wit_json: Optional[str] = None

        if n - idx_times[-1][1] < 4:
            excl_reason = "FINAL_DWELL"
            wit_obj, wit_json = _get_final_dwell_witness(idx_times[-1][1])
        elif len(idx_times) == 2 and idx_times[1][0] - idx_times[0][1] < 4:
            excl_reason = "MID_DWELL"
            wit_obj, wit_json = _get_mid_dwell_witness(idx_times[0][1], idx_times[1][0])
        else:
            for p_idx, ((sender, receiver), (ti, ui)) in enumerate(zip(zip(chain, chain[1:]), idx_times)):
                f_res = _eval_flight(sender, receiver, ti, ui, p_idx)
                if f_res is not None:
                    excl_reason, wit_obj, wit_json = f_res
                    break

        if excl_reason is not None:
            exclusions[excl_reason] = exclusions.get(excl_reason, 0) + 1
            chain_json = _get_chain_json(chain)
            if len(idx_times) == 1:
                times_json = f'[["{t_strs[idx_times[0][0]]}","{t_strs[idx_times[0][1]]}"]]'
            else:
                times_json = (
                    f'[["{t_strs[idx_times[0][0]]}","{t_strs[idx_times[0][1]]}"],'
                    f'["{t_strs[idx_times[1][0]]}","{t_strs[idx_times[1][1]]}"]]'
                )
            line = f'{{"chain":{chain_json},"reason":"{excl_reason}","times":{times_json},"witness":{wit_json}}}\n'
            exclusion_hasher.update(line.encode("utf-8"))

            need_wit = len(exclusion_witnesses.get(excl_reason, [])) < EXCLUSION_WITNESS_CAP
            if need_wit or exclusion_sink is not None:
                rec = {
                    "chain": list(chain),
                    "times": [[t_strs[ti], t_strs[ui]] for ti, ui in idx_times],
                    "reason": excl_reason,
                    "witness": wit_obj,
                }
                if need_wit:
                    exclusion_witnesses.setdefault(excl_reason, []).append(rec)
                if exclusion_sink is not None:
                    exclusion_sink(rec)
            continue

        times_q = tuple((t_fracs[ti], t_fracs[ui]) for ti, ui in idx_times)
        plan = make_plan(
            a,
            chain,
            times_q,
            states,
            h,
            regime=regime,
            horizon_str=horizon_str,
            config_digest_sha256=config_digest_sha256,
        )
        serial = json.dumps(plan, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False)
        ident = digest(serial)
        eligible += 1
        if ident in seen_plan_ids:
            duplicates += 1
            if len(duplicate_aliases) < 64:
                duplicate_aliases.append({"id": ident, "chain": ",".join(chain)})
            continue
        seen_plan_ids.add(ident)

        if max_candidates == 0:
            continue
        rank_hex = rank_fn(anchor_key, serial) if rank_fn is not None else digest(f"{RANKING_SEED}|{anchor_key}|{serial}")
        rank_int = int(rank_hex, 16)
        entry = _WorstTopEntry(rank_int, serial, ident, plan)
        if len(heap) < max_candidates:
            heapq.heappush(heap, entry)
        elif entry.sort_key() < heap[0].sort_key():
            heapq.heapreplace(heap, entry)

    selected = sorted(heap, key=lambda item: item.sort_key())
    plans = [{"id": item.ident, **item.plan} for item in selected]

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

    return {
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
