"""Fail-closed admission adapter for RTON-toy.1 synthetic observed prefixes.

Epistemic & architectural boundaries:
1. Diagnostics vs. eligibility vs. exact certification:
   - ``v3.rton.kinematics.quality`` runs in floating-point tracking space and
     produces non-certifying diagnostics (``diagnostic_only=True``,
     ``certified_trajectory=False``) plus causal frame eligibility.
   - This adapter gates admission using those causal diagnostics and strict
     structural/state-flag checks, and NEVER converts floating-point measurements
     or Theil-Sen estimates into ``fractions.Fraction`` certified paths.
2. Hypothetical scenario paths vs. observed future:
   - Inspecting a separately declared complete ``[0, H]`` exact rational
     ``scenario_world["player_paths"]`` validates a counterfactual toy rollout
     hypothesis supplied independently by the caller.
   - That is fundamentally different from looking at observed future tracking
     measurements or future ground truth. Admission uses ONLY the causal
     observed prefix (up to ``prefix_cutoff_sec`` / ``evaluation_frame_index``)
     and NEVER accepts or inspects future ground truth.
3. Zero sibling production coupling:
   - Imports only ``v3.rton.kinematics.quality`` and the Python standard library.
"""

from __future__ import annotations

import copy
import math
import re
from decimal import Decimal
from fractions import Fraction
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple, Union

from v3.rton.kinematics.quality import (
    QUALITY_API_VERSION,
    REASON_INVALID_TIMESTAMP,
    PositionSample,
    QualityConfig,
    _coerce_exact_real,
    assess_toy_world_flags,
)

QUALITY_GATE_CONTRACT_VERSION = "rton.quality_gate.v1"

GATE_REASON_ADMITTED = "ADMITTED"
GATE_REASON_MISSING_ROSTER = "MISSING_ROSTER"
GATE_REASON_INVALID_ROSTER = "INVALID_ROSTER"
GATE_REASON_MISSING_WORLD = "MISSING_WORLD"
GATE_REASON_INVALID_WORLD_ID = "INVALID_WORLD_ID"
GATE_REASON_MISSING_OBSERVED_PREFIX = "MISSING_OBSERVED_PREFIX"
GATE_REASON_IDENTITY_MISMATCH = "IDENTITY_MISMATCH"
GATE_REASON_CORRUPT_STATE_FLAG = "CORRUPT_STATE_FLAG"
GATE_REASON_MISSING_STATE_FLAG = "MISSING_STATE_FLAG"
GATE_REASON_EXTRA_STATE_FLAG = "EXTRA_STATE_FLAG"
GATE_REASON_EXISTING_FALSE_FLAG = "EXISTING_FALSE_FLAG"
GATE_REASON_STALE_QUALITY_FLAGS = "STALE_QUALITY_FLAGS"
GATE_REASON_INFERRED_PATH_FORBIDDEN = "INFERRED_PATH_FORBIDDEN"
GATE_REASON_UNSUPPORTED_FLOAT_PATH = "UNSUPPORTED_FLOAT_PATH"
GATE_REASON_CORRUPT_SCENARIO_PATH = "CORRUPT_SCENARIO_PATH"
GATE_REASON_NON_CV_SCENARIO_PATH = "NON_CV_SCENARIO_PATH"
GATE_REASON_FUTURE_INPUT_DETECTED = "FUTURE_INPUT_DETECTED"
GATE_REASON_INVALID_TIMESTAMP = "INVALID_TIMESTAMP"
GATE_REASON_QUALITY_NOT_OK = "QUALITY_NOT_OK"
GATE_REASON_WORLD_INCOMPLETE = "WORLD_INCOMPLETE"

_ALLOWED_WORLD_KEYS = frozenset({"id", "player_paths", "complete", "quality_ok"})
_EXACT_PATH_ORIGIN = "explicit_rational_declaration"
_STRICT_RATIONAL_RE = re.compile(
    r"^[+-]?(?:\d+/\d+|(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?)$",
    re.ASCII,
)

ADAPTER_CONTRACT: Dict[str, Any] = {
    "contract_version": QUALITY_GATE_CONTRACT_VERSION,
    "quality_api_version": QUALITY_API_VERSION,
    "target_schema": "RTON-toy.1",
    "inputs": {
        "observed_prefix": "Mapping[player_id, Sequence[PositionSample | Mapping]] (causal prefix only)",
        "scenario_world": "Mapping{id, player_paths, [complete, quality_ok]} (independently declared exact [0,H] paths)",
        "roster": "Mapping[player_id, team_id] with non-empty str IDs and exactly 2 distinct teams",
        "horizon": "Exact rational > 0 (int | str | Fraction; floats/bools forbidden)",
    },
    "outputs": {
        "admitted": "strict bool; True iff prefix completeness, prefix quality, roster/flags, and scenario paths all pass",
        "complete": "strict bool; fail-closed world completeness flag",
        "quality_ok": "strict bool; fail-closed world quality flag",
        "world": "RTON-toy.1 world dict {id, complete, quality_ok, player_paths} with copied paths and preserved id",
        "diagnostics": "Separated float-space prefix diagnostics (diagnostic_only=True, certified_trajectory=False)",
        "eligibility": "Separated admission gate decisions and reason codes",
        "provenance": "JSON-safe provenance asserting no float->Fraction inference and no future GT use",
    },
    "epistemic_boundaries": {
        "hypothetical_path_vs_observed_future": (
            "Inspecting a complete [0, H] hypothetical scenario_world['player_paths'] checks "
            "an independently declared counterfactual rollout; it is never observed future data "
            "and never licenses lookahead into future measurements or ground truth."
        ),
        "no_automatic_float_to_fraction_inference": True,
        "never_use_future_ground_truth_for_admission": True,
        "no_opponent_dropping": True,
        "strict_bool_state_flags": True,
        "cannot_override_existing_false_flags": True,
    },
}


class _FloatInExactInputError(ValueError):
    """Raised internally when a float appears in an exact rational scenario path."""


def _append_unique(items: List[str], value: str) -> None:
    if value not in items:
        items.append(value)


def _parse_exact_rational(value: Any, *, name: str) -> Fraction:
    """Parse exact rational (int | strict str | Fraction), rejecting bool, float, underscores, and embedded whitespace."""
    if isinstance(value, bool):
        raise ValueError(f"{name} must be an exact rational, got bool")
    if isinstance(value, float):
        raise _FloatInExactInputError(f"{name} contains unsupported float {value!r}")
    if isinstance(value, Fraction):
        return value
    if isinstance(value, int):
        return Fraction(value)
    if isinstance(value, str):
        stripped = value.strip()
        if not stripped or not _STRICT_RATIONAL_RE.fullmatch(stripped):
            raise ValueError(f"{name} is malformed rational {value!r}")
        try:
            return Fraction(stripped)
        except ZeroDivisionError as exc:
            raise ValueError(f"{name} is malformed rational {value!r}") from exc
    raise ValueError(f"{name} must be an exact rational (int|str|Fraction), got {type(value).__name__}")


def _validate_two_team_roster(roster: Any) -> Tuple[bool, Optional[str], Dict[str, str]]:
    """Validate explicit two-team non-empty roster."""
    if roster is None or not isinstance(roster, Mapping) or len(roster) == 0:
        return False, GATE_REASON_MISSING_ROSTER, {}
    clean: Dict[str, str] = {}
    teams = set()
    for pid, tid in roster.items():
        if not isinstance(pid, str) or not pid or not isinstance(tid, str) or not tid:
            return False, GATE_REASON_INVALID_ROSTER, {}
        clean[pid] = tid
        teams.add(tid)
    if len(teams) != 2:
        return False, GATE_REASON_INVALID_ROSTER, {}
    return True, None, clean


def _copy_sample(sample: Union[PositionSample, Mapping[str, Any]]) -> Union[PositionSample, Dict[str, Any]]:
    """Copy a sample without mutating the caller's object."""
    if isinstance(sample, PositionSample):
        return PositionSample(
            timestamp_sec=sample.timestamp_sec,
            x=sample.x,
            y=sample.y,
            period=sample.period,
            xy_valid=sample.xy_valid,
        )
    if isinstance(sample, Mapping):
        return copy.deepcopy(dict(sample))
    raise TypeError(f"Expected PositionSample or Mapping, got {type(sample).__name__}")


def _copy_observed_prefix(
    player_samples: Mapping[str, Sequence[Union[PositionSample, Mapping[str, Any]]]],
) -> Dict[Any, Any]:
    """Deep-copy observed prefix mapping without mutating inputs."""
    copied: Dict[Any, Any] = {}
    for pid, seq in player_samples.items():
        if isinstance(seq, (str, bytes, Mapping)) or not isinstance(seq, Sequence):
            copied[pid] = copy.deepcopy(seq)
        else:
            copied[pid] = [_copy_sample(item) for item in seq]
    return copied


def _extract_mapping_timestamps(sample: Mapping[str, Any]) -> Tuple[Optional[Fraction], Tuple[Optional[Fraction], ...], bool]:
    """Return (canonical_ts_or_none, all_present_parsed_ts, had_invalid_ts)."""
    present: List[Any] = []
    if "timestamp_sec" in sample:
        present.append(sample["timestamp_sec"])
    if "t" in sample:
        present.append(sample["t"])
    if not present:
        return None, (), True
    parsed = tuple(_coerce_exact_real(raw) for raw in present)
    if any(p is None for p in parsed):
        return None, parsed, True
    if len(parsed) == 2:
        raw_a, raw_b = present[0], present[1]
        if isinstance(raw_a, Decimal) and isinstance(raw_b, Decimal):
            if raw_a != raw_b:
                return None, parsed, True
        elif parsed[0] != parsed[1]:
            return None, parsed, True
    return parsed[0], parsed, False


def _extract_sample_timestamp(sample: Union[PositionSample, Mapping[str, Any]]) -> Optional[Fraction]:
    """Extract exact finite numeric timestamp from PositionSample or Mapping, else None."""
    if isinstance(sample, PositionSample):
        return _coerce_exact_real(sample.timestamp_sec)
    if isinstance(sample, Mapping):
        ts, _, _ = _extract_mapping_timestamps(sample)
        return ts
    return None


def _parse_cutoff_timestamp(value: Any, *, name: str) -> Fraction:
    """Parse finite non-bool numeric cutoff into exact Fraction."""
    parsed = _coerce_exact_real(value)
    if parsed is None:
        raise ValueError(f"{name} must be a finite real number")
    return parsed


def slice_observed_prefix(
    player_samples: Mapping[str, Sequence[Union[PositionSample, Mapping[str, Any]]]],
    *,
    max_timestamp_sec: Optional[Union[int, float, Decimal, Fraction]] = None,
    max_frames: Optional[int] = None,
) -> Dict[str, List[Union[PositionSample, Dict[str, Any]]]]:
    """Explicitly extract an immutable causal prefix copy from observed tracking samples.

    Stops before any observation exceeding ``max_timestamp_sec`` (using exact
    comparison without float rounding) or with an invalid/unsupported timestamp,
    and/or truncates to ``max_frames`` without mutating the source mapping or samples.
    """
    if not isinstance(player_samples, Mapping):
        raise ValueError("player_samples must be a Mapping")
    cutoff = _parse_cutoff_timestamp(max_timestamp_sec, name="max_timestamp_sec") if max_timestamp_sec is not None else None

    if max_frames is not None:
        if isinstance(max_frames, bool) or not isinstance(max_frames, int) or max_frames <= 0:
            raise ValueError("max_frames must be a positive int")

    out: Dict[str, List[Union[PositionSample, Dict[str, Any]]]] = {}
    for pid, seq in player_samples.items():
        if not isinstance(pid, str) or not pid:
            raise ValueError(f"player_samples keys must be non-empty str, got {pid!r}")
        if isinstance(seq, (str, bytes, Mapping)) or not isinstance(seq, Sequence):
            raise ValueError(f"player_samples[{pid!r}] must be a Sequence")
        kept: List[Union[PositionSample, Dict[str, Any]]] = []
        for idx, item in enumerate(seq):
            if max_frames is not None and idx >= max_frames:
                break
            if cutoff is not None:
                t_val = _extract_sample_timestamp(item)
                if t_val is None or t_val > cutoff:
                    break
            kept.append(_copy_sample(item))
        out[pid] = kept
    return out


def _copy_player_paths(raw_paths: Any) -> Any:
    """Deep-copy raw player_paths preserving exact rational types and float values."""
    if not isinstance(raw_paths, Mapping):
        return copy.deepcopy(raw_paths)
    copied: Dict[Any, Any] = {}
    for pid, path in raw_paths.items():
        if isinstance(path, tuple):
            copied[pid] = [list(k) if isinstance(k, (list, tuple)) else copy.deepcopy(k) for k in path]
        elif isinstance(path, list):
            copied[pid] = [list(k) if isinstance(k, (list, tuple)) else copy.deepcopy(k) for k in path]
        else:
            copied[pid] = copy.deepcopy(path)
    return copied


def _validate_rational_cv_path(
    raw_path: Any,
    *,
    horizon: Fraction,
    player_id: str,
) -> Tuple[bool, Optional[str], Optional[str]]:
    """Validate one player's exact rational [0, H] CV scenario path without float coercion."""
    if not isinstance(raw_path, (list, tuple)) or len(raw_path) < 2:
        return False, GATE_REASON_CORRUPT_SCENARIO_PATH, f"{player_id}: path requires >= 2 knots"

    parsed_knots: List[Tuple[Fraction, Fraction, Fraction]] = []
    for k_idx, knot in enumerate(raw_path):
        if not isinstance(knot, (list, tuple)) or len(knot) != 3:
            return False, GATE_REASON_CORRUPT_SCENARIO_PATH, f"{player_id}: knot[{k_idx}] must have 3 elements"
        try:
            t_q = _parse_exact_rational(knot[0], name=f"{player_id}.knots[{k_idx}].t")
            x_q = _parse_exact_rational(knot[1], name=f"{player_id}.knots[{k_idx}].x")
            y_q = _parse_exact_rational(knot[2], name=f"{player_id}.knots[{k_idx}].y")
        except _FloatInExactInputError as exc:
            return False, GATE_REASON_UNSUPPORTED_FLOAT_PATH, str(exc)
        except ValueError as exc:
            return False, GATE_REASON_CORRUPT_SCENARIO_PATH, str(exc)
        parsed_knots.append((t_q, x_q, y_q))

    if parsed_knots[0][0] != 0 or parsed_knots[-1][0] != horizon:
        return (
            False,
            GATE_REASON_CORRUPT_SCENARIO_PATH,
            f"{player_id}: path must cover [0, {horizon}], got [{parsed_knots[0][0]}, {parsed_knots[-1][0]}]",
        )
    if any(a[0] >= b[0] for a, b in zip(parsed_knots, parsed_knots[1:])):
        return False, GATE_REASON_CORRUPT_SCENARIO_PATH, f"{player_id}: knot times must strictly increase"

    velocities = {
        ((b[1] - a[1]) / (b[0] - a[0]), (b[2] - a[2]) / (b[0] - a[0]))
        for a, b in zip(parsed_knots, parsed_knots[1:])
    }
    if len(velocities) != 1:
        return (
            False,
            GATE_REASON_NON_CV_SCENARIO_PATH,
            f"{player_id}: non-constant-velocity piecewise bend unsupported in RTON-toy.1",
        )
    return True, None, None


def validate_exact_scenario_world(
    scenario_world: Any,
    *,
    roster: Mapping[str, str],
    horizon: Union[int, str, Fraction],
    require_explicit_flags: bool = False,
) -> Dict[str, Any]:
    """Validate separately supplied exact toy world paths and state flags.

    Never mutates ``scenario_world``, never converts floats to ``Fraction``, and
    never overrides existing ``False`` state flags.
    """
    reasons: List[str] = []
    details: List[str] = []

    try:
        horizon_q = _parse_exact_rational(horizon, name="horizon")
        if horizon_q <= 0:
            raise ValueError("horizon must be > 0")
    except ValueError as exc:
        return {
            "valid": False,
            "world_id": None,
            "reasons": [GATE_REASON_CORRUPT_SCENARIO_PATH],
            "details": [str(exc)],
            "existing_complete": False,
            "existing_quality_ok": False,
            "has_existing_false_flag": True,
            "copied_player_paths": {},
        }

    roster_ok, roster_reason, clean_roster = _validate_two_team_roster(roster)
    if not roster_ok:
        assert roster_reason is not None
        _append_unique(reasons, roster_reason)

    if not isinstance(scenario_world, Mapping):
        _append_unique(reasons, GATE_REASON_MISSING_WORLD)
        return {
            "valid": False,
            "world_id": None,
            "reasons": reasons,
            "details": ["scenario_world must be a mapping"],
            "existing_complete": False,
            "existing_quality_ok": False,
            "has_existing_false_flag": True,
            "copied_player_paths": {},
        }

    world_id = scenario_world.get("id")
    if not isinstance(world_id, str) or not world_id:
        _append_unique(reasons, GATE_REASON_INVALID_WORLD_ID)
        details.append(f"invalid world id: {world_id!r}")

    extra_keys = sorted(str(k) for k in scenario_world.keys() if k not in _ALLOWED_WORLD_KEYS)
    if extra_keys:
        _append_unique(reasons, GATE_REASON_EXTRA_STATE_FLAG)
        details.append(f"unexpected scenario_world keys: {extra_keys}")

    has_complete = "complete" in scenario_world
    has_quality = "quality_ok" in scenario_world
    if require_explicit_flags and (not has_complete or not has_quality):
        _append_unique(reasons, GATE_REASON_MISSING_STATE_FLAG)
        details.append("explicit complete and quality_ok flags required")
    elif has_complete != has_quality:
        _append_unique(reasons, GATE_REASON_MISSING_STATE_FLAG)
        details.append("partial state flags: both complete and quality_ok must be present or omitted together")

    existing_complete: Optional[bool] = None
    existing_quality_ok: Optional[bool] = None
    has_existing_false_flag = False

    if has_complete:
        c_val = scenario_world["complete"]
        if type(c_val) is not bool:
            _append_unique(reasons, GATE_REASON_CORRUPT_STATE_FLAG)
            details.append(f"complete must be strict bool, got {c_val!r}")
        else:
            existing_complete = c_val
            if c_val is False:
                has_existing_false_flag = True
                _append_unique(reasons, GATE_REASON_EXISTING_FALSE_FLAG)

    if has_quality:
        q_val = scenario_world["quality_ok"]
        if type(q_val) is not bool:
            _append_unique(reasons, GATE_REASON_CORRUPT_STATE_FLAG)
            details.append(f"quality_ok must be strict bool, got {q_val!r}")
        else:
            existing_quality_ok = q_val
            if q_val is False:
                has_existing_false_flag = True
                _append_unique(reasons, GATE_REASON_EXISTING_FALSE_FLAG)

    raw_paths = scenario_world.get("player_paths")
    copied_paths = _copy_player_paths(raw_paths) if raw_paths is not None else {}

    if not isinstance(raw_paths, Mapping):
        _append_unique(reasons, GATE_REASON_CORRUPT_SCENARIO_PATH)
        details.append("scenario_world.player_paths must be a mapping")
    else:
        invalid_path_keys = [k for k in raw_paths.keys() if not isinstance(k, str) or not k]
        if invalid_path_keys:
            _append_unique(reasons, GATE_REASON_IDENTITY_MISMATCH)
            details.append(f"invalid player_paths keys: {[repr(k) for k in invalid_path_keys]}")

        if roster_ok:
            expected_ids = set(clean_roster.keys())
            valid_path_ids = {k for k in raw_paths.keys() if isinstance(k, str) and k}
            missing = sorted(expected_ids - valid_path_ids)
            extra = sorted(valid_path_ids - expected_ids)
            if missing or extra:
                _append_unique(reasons, GATE_REASON_IDENTITY_MISMATCH)
                details.append(f"identity mismatch in player_paths: missing={missing}, extra={extra}")

            for pid in sorted(expected_ids & valid_path_ids):
                ok, p_reason, p_detail = _validate_rational_cv_path(
                    raw_paths[pid], horizon=horizon_q, player_id=pid
                )
                if not ok:
                    assert p_reason is not None
                    _append_unique(reasons, p_reason)
                    if p_detail:
                        details.append(p_detail)

    valid = len(reasons) == 0
    return {
        "valid": valid,
        "world_id": world_id,
        "reasons": reasons,
        "details": details,
        "existing_complete": existing_complete,
        "existing_quality_ok": existing_quality_ok,
        "has_existing_false_flag": has_existing_false_flag,
        "copied_player_paths": copied_paths,
    }


def _validate_precomputed_flags(
    precomputed: Any,
    *,
    world_id: Any,
    roster_ids: set[str],
    fresh_flags: Mapping[str, Any],
) -> Tuple[bool, List[str]]:
    """Reject stale, mismatched, or corrupt precomputed quality flags."""
    reasons: List[str] = []
    if not isinstance(precomputed, Mapping):
        return False, [GATE_REASON_STALE_QUALITY_FLAGS]
    if precomputed.get("api_version") != QUALITY_API_VERSION:
        _append_unique(reasons, GATE_REASON_STALE_QUALITY_FLAGS)
    if precomputed.get("world_id") != world_id:
        _append_unique(reasons, GATE_REASON_STALE_QUALITY_FLAGS)
    if precomputed.get("diagnostic_only") is not True or precomputed.get("certified_trajectory") is not False:
        _append_unique(reasons, GATE_REASON_STALE_QUALITY_FLAGS)

    p_comp = precomputed.get("complete")
    p_qual = precomputed.get("quality_ok")
    if type(p_comp) is not bool or type(p_qual) is not bool:
        _append_unique(reasons, GATE_REASON_CORRUPT_STATE_FLAG)
        _append_unique(reasons, GATE_REASON_STALE_QUALITY_FLAGS)
    else:
        if p_comp is not bool(fresh_flags["complete"]) or p_qual is not bool(fresh_flags["quality_ok"]):
            _append_unique(reasons, GATE_REASON_STALE_QUALITY_FLAGS)
        if p_comp is False or p_qual is False:
            _append_unique(reasons, GATE_REASON_EXISTING_FALSE_FLAG)

    p_players = precomputed.get("player_flags")
    if not isinstance(p_players, Mapping) or set(p_players.keys()) != roster_ids:
        _append_unique(reasons, GATE_REASON_STALE_QUALITY_FLAGS)
    else:
        for pid in roster_ids:
            pf = p_players.get(pid)
            ff = fresh_flags["player_flags"].get(pid, {})
            if not isinstance(pf, Mapping):
                _append_unique(reasons, GATE_REASON_STALE_QUALITY_FLAGS)
                break
            if type(pf.get("complete")) is not bool or type(pf.get("quality_ok")) is not bool:
                _append_unique(reasons, GATE_REASON_CORRUPT_STATE_FLAG)
                _append_unique(reasons, GATE_REASON_STALE_QUALITY_FLAGS)
                break
            if pf["complete"] != ff.get("complete") or pf["quality_ok"] != ff.get("quality_ok"):
                _append_unique(reasons, GATE_REASON_STALE_QUALITY_FLAGS)
                break

    return len(reasons) == 0, reasons


def _check_prefix_timestamps(
    observed_prefix: Mapping[str, Any],
    *,
    prefix_cutoff_exact: Optional[Fraction],
) -> Tuple[bool, bool]:
    """Return (future_leak, invalid_timestamp) across all samples in observed_prefix."""
    future_leak = False
    invalid_ts = False
    for seq in observed_prefix.values():
        if isinstance(seq, (str, bytes, Mapping)) or not isinstance(seq, Sequence):
            continue
        for item in seq:
            if isinstance(item, Mapping):
                _, parsed_all, item_invalid = _extract_mapping_timestamps(item)
                if item_invalid:
                    invalid_ts = True
                if prefix_cutoff_exact is not None and any(
                    p is not None and p > prefix_cutoff_exact for p in parsed_all
                ):
                    future_leak = True
            else:
                t_val = _extract_sample_timestamp(item)
                if t_val is None:
                    invalid_ts = True
                elif prefix_cutoff_exact is not None and t_val > prefix_cutoff_exact:
                    future_leak = True
    return future_leak, invalid_ts


def _json_safe_value(value: Any) -> Any:
    """Convert Fraction/Decimal values to exact strings; reject non-finite floats/Decimals."""
    if isinstance(value, Fraction):
        return str(value)
    if isinstance(value, Decimal):
        return str(value) if value.is_finite() else None
    if isinstance(value, float) and not math.isfinite(value):
        return None
    if value is None or isinstance(value, (bool, int, float, str)):
        return value
    if isinstance(value, Mapping):
        return {str(k): _json_safe_value(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_json_safe_value(item) for item in value]
    return repr(value)


def to_json_safe_admission(admission: Mapping[str, Any]) -> Dict[str, Any]:
    """Return a strict JSON-safe copy of an admission record (Fractions -> str)."""
    return _json_safe_value(dict(admission))  # type: ignore[return-value]


def admit_toy_world(
    *,
    observed_prefix: Mapping[str, Sequence[Union[PositionSample, Mapping[str, Any]]]],
    scenario_world: Mapping[str, Any],
    roster: Mapping[str, str],
    horizon: Union[int, str, Fraction],
    config: QualityConfig = QualityConfig(),
    prefix_cutoff_sec: Optional[Union[int, float, Decimal, Fraction]] = None,
    evaluation_frame_index: int = -1,
    require_explicit_world_flags: bool = False,
    precomputed_quality_flags: Optional[Mapping[str, Any]] = None,
    path_origin: str = _EXACT_PATH_ORIGIN,
) -> Dict[str, Any]:
    """Fail-closed admission adapter combining causal prefix quality and exact scenario paths.

    Does NOT infer or convert float measurements into exact rational paths, and
    never inspects future ground truth or observed frames past the prefix cutoff.
    """
    reasons: List[str] = []

    if path_origin != _EXACT_PATH_ORIGIN:
        _append_unique(reasons, GATE_REASON_INFERRED_PATH_FORBIDDEN)

    if prefix_cutoff_sec is not None:
        cutoff_exact: Optional[Fraction] = _parse_cutoff_timestamp(prefix_cutoff_sec, name="prefix_cutoff_sec")
        cutoff_val: Optional[float] = float(cutoff_exact)
    else:
        cutoff_exact = None
        cutoff_val = None

    roster_ok, roster_reason, clean_roster = _validate_two_team_roster(roster)
    if not roster_ok:
        assert roster_reason is not None
        _append_unique(reasons, roster_reason)

    scenario_check = validate_exact_scenario_world(
        scenario_world,
        roster=roster,
        horizon=horizon,
        require_explicit_flags=require_explicit_world_flags,
    )
    for r in scenario_check["reasons"]:
        _append_unique(reasons, r)

    world_id = scenario_check["world_id"]
    diag_world_id = world_id if isinstance(world_id, str) and world_id else "__invalid_world_id__"

    observed_ok = isinstance(observed_prefix, Mapping) and len(observed_prefix) > 0
    if not observed_ok:
        _append_unique(reasons, GATE_REASON_MISSING_OBSERVED_PREFIX)
        prefix_copy: Dict[Any, Any] = {}
        future_leak = False
        invalid_ts_detected = False
    else:
        prefix_copy = _copy_observed_prefix(observed_prefix)
        future_leak, invalid_ts_detected = _check_prefix_timestamps(
            prefix_copy, prefix_cutoff_exact=cutoff_exact
        )
        if future_leak:
            _append_unique(reasons, GATE_REASON_FUTURE_INPUT_DETECTED)
        if invalid_ts_detected:
            _append_unique(reasons, GATE_REASON_INVALID_TIMESTAMP)

    if observed_ok and roster_ok:
        obs_invalid_keys = [k for k in prefix_copy.keys() if not isinstance(k, str) or not k]
        obs_valid_ids = {k for k in prefix_copy.keys() if isinstance(k, str) and k}
        if obs_invalid_keys or obs_valid_ids != set(clean_roster.keys()):
            _append_unique(reasons, GATE_REASON_IDENTITY_MISMATCH)

    if observed_ok:
        quality_flags = assess_toy_world_flags(
            prefix_copy,
            roster=clean_roster if roster_ok else roster,
            config=config,
            world_id=diag_world_id,
            evaluation_frame_index=evaluation_frame_index,
        )
    else:
        quality_flags = {
            "api_version": QUALITY_API_VERSION,
            "world_id": diag_world_id,
            "complete": False,
            "quality_ok": False,
            "reasons": [GATE_REASON_MISSING_OBSERVED_PREFIX],
            "player_flags": {},
            "diagnostic_only": True,
            "certified_trajectory": False,
        }

    # Strict bool enforcement on quality_flags output from kinematics
    qf_complete = quality_flags.get("complete")
    qf_quality_ok = quality_flags.get("quality_ok")
    if (
        type(qf_complete) is not bool
        or type(qf_quality_ok) is not bool
        or quality_flags.get("diagnostic_only") is not True
        or quality_flags.get("certified_trajectory") is not False
    ):
        _append_unique(reasons, GATE_REASON_CORRUPT_STATE_FLAG)
        obs_complete = False
        obs_quality_ok = False
    else:
        obs_complete = qf_complete
        obs_quality_ok = qf_quality_ok

    if not obs_complete:
        _append_unique(reasons, GATE_REASON_WORLD_INCOMPLETE)
    if not obs_quality_ok:
        _append_unique(reasons, GATE_REASON_QUALITY_NOT_OK)
    if REASON_INVALID_TIMESTAMP in quality_flags["reasons"]:
        _append_unique(reasons, GATE_REASON_INVALID_TIMESTAMP)

    stale_ok = True
    if precomputed_quality_flags is not None:
        stale_ok, stale_reasons = _validate_precomputed_flags(
            precomputed_quality_flags,
            world_id=world_id,
            roster_ids=set(clean_roster.keys()) if roster_ok else set(),
            fresh_flags=quality_flags,
        )
        for r in stale_reasons:
            _append_unique(reasons, r)

    existing_complete_allows = scenario_check["existing_complete"] is not False
    existing_quality_allows = scenario_check["existing_quality_ok"] is not False
    no_corrupt_or_extra_flags = (
        GATE_REASON_CORRUPT_STATE_FLAG not in reasons
        and GATE_REASON_MISSING_STATE_FLAG not in reasons
        and GATE_REASON_EXTRA_STATE_FLAG not in reasons
    )

    final_complete = bool(
        roster_ok
        and observed_ok
        and obs_complete
        and existing_complete_allows
        and no_corrupt_or_extra_flags
        and not future_leak
        and not invalid_ts_detected
        and GATE_REASON_IDENTITY_MISMATCH not in reasons
        and GATE_REASON_INVALID_WORLD_ID not in reasons
        and GATE_REASON_MISSING_WORLD not in reasons
        and GATE_REASON_CORRUPT_SCENARIO_PATH not in reasons
        and GATE_REASON_UNSUPPORTED_FLOAT_PATH not in reasons
    )

    final_quality_ok = bool(
        final_complete
        and obs_quality_ok
        and existing_quality_allows
        and stale_ok
        and path_origin == _EXACT_PATH_ORIGIN
        and scenario_check["valid"]
    )

    admitted = bool(final_complete and final_quality_ok and scenario_check["valid"])
    if admitted and not reasons:
        reasons.append(GATE_REASON_ADMITTED)

    emitted_world: Dict[str, Any] = {
        "id": world_id,
        "complete": final_complete,
        "quality_ok": final_quality_ok,
        "player_paths": scenario_check["copied_player_paths"],
    }

    diagnostics_payload: Dict[str, Any] = {
        "api_version": QUALITY_API_VERSION,
        "diagnostic_only": True,
        "certified_trajectory": False,
        "observed_prefix_complete": obs_complete,
        "observed_prefix_quality_ok": obs_quality_ok,
        "kinematics_reasons": list(quality_flags["reasons"]),
        "player_flags": copy.deepcopy(quality_flags["player_flags"]),
        "scenario_validation_details": list(scenario_check["details"]),
    }

    eligibility_payload: Dict[str, Any] = {
        "admitted": admitted,
        "complete": final_complete,
        "quality_ok": final_quality_ok,
        "scenario_world_valid": bool(scenario_check["valid"]),
        "stale_flags_valid": stale_ok,
        "future_input_detected": future_leak,
        "invalid_timestamp_detected": invalid_ts_detected,
        "reasons": list(reasons),
    }

    provenance_payload: Dict[str, Any] = {
        "contract_version": QUALITY_GATE_CONTRACT_VERSION,
        "quality_api_version": QUALITY_API_VERSION,
        "world_id": world_id if isinstance(world_id, str) else repr(world_id),
        "path_origin": path_origin,
        "inferred_from_measurements": False,
        "auto_float_to_fraction_conversion": False,
        "hypothetical_path_distinct_from_observed_future": True,
        "future_ground_truth_used": False,
        "epistemic_note": (
            "Evaluating complete [0, H] hypothetical scenario_world paths validates an "
            "independently declared counterfactual trajectory, distinct from inspecting "
            "observed future measurements or future ground truth."
        ),
        "roster_ids": sorted(clean_roster.keys()) if roster_ok else [],
        "prefix_cutoff_sec": cutoff_val,
        "prefix_cutoff_exact": str(cutoff_exact) if cutoff_exact is not None else None,
        "evaluation_frame_index": evaluation_frame_index,
        "input_mutated": False,
    }

    return {
        "contract_version": QUALITY_GATE_CONTRACT_VERSION,
        "admitted": admitted,
        "complete": final_complete,
        "quality_ok": final_quality_ok,
        "world": emitted_world,
        "diagnostics": diagnostics_payload,
        "eligibility": eligibility_payload,
        "provenance": provenance_payload,
        "reasons": list(reasons),
    }


def admit_toy_worlds(
    *,
    observed_prefixes: Union[
        Mapping[str, Mapping[str, Sequence[Union[PositionSample, Mapping[str, Any]]]]],
        Sequence[Mapping[str, Sequence[Union[PositionSample, Mapping[str, Any]]]]],
    ],
    scenario_worlds: Sequence[Mapping[str, Any]],
    roster: Mapping[str, str],
    horizon: Union[int, str, Fraction],
    config: QualityConfig = QualityConfig(),
    prefix_cutoff_sec: Optional[Union[int, float, Decimal, Fraction]] = None,
    evaluation_frame_index: int = -1,
    require_explicit_world_flags: bool = False,
) -> Dict[str, Any]:
    """Batch fail-closed admission across an ordered nonempty sequence of toy worlds.

    Preserves world order and world IDs; rejects duplicate world IDs fail-closed.
    """
    if not isinstance(scenario_worlds, Sequence) or isinstance(scenario_worlds, (str, bytes)) or not scenario_worlds:
        raise ValueError("nonempty scenario_worlds sequence required")

    if isinstance(observed_prefixes, Sequence) and not isinstance(observed_prefixes, (str, bytes)):
        if len(observed_prefixes) != len(scenario_worlds):
            raise ValueError("observed_prefixes sequence length must match scenario_worlds length")
        prefix_list: List[Optional[Mapping[str, Any]]] = list(observed_prefixes)
    elif isinstance(observed_prefixes, Mapping):
        prefix_list = []
        for w in scenario_worlds:
            wid_key = w.get("id") if isinstance(w, Mapping) else None
            prefix_list.append(
                observed_prefixes.get(wid_key) if isinstance(wid_key, str) and wid_key else None
            )
    else:
        raise ValueError("observed_prefixes must be a Mapping[world_id, prefix] or Sequence[prefix]")

    id_counts: Dict[str, int] = {}
    admissions: List[Dict[str, Any]] = []
    worlds_out: List[Dict[str, Any]] = []
    for w_spec, obs_prefix in zip(scenario_worlds, prefix_list):
        adm = admit_toy_world(
            observed_prefix=obs_prefix if obs_prefix is not None else {},
            scenario_world=w_spec,
            roster=roster,
            horizon=horizon,
            config=config,
            prefix_cutoff_sec=prefix_cutoff_sec,
            evaluation_frame_index=evaluation_frame_index,
            require_explicit_world_flags=require_explicit_world_flags,
        )
        wid = adm["world"]["id"]
        if isinstance(wid, str) and wid:
            id_counts[wid] = id_counts.get(wid, 0) + 1
        admissions.append(adm)
        worlds_out.append(adm["world"])

    duplicate_world_ids = sorted(wid for wid, cnt in id_counts.items() if cnt > 1)
    if duplicate_world_ids:
        dup_set = set(duplicate_world_ids)
        for adm in admissions:
            if adm["world"]["id"] in dup_set:
                adm["admitted"] = False
                adm["complete"] = False
                adm["quality_ok"] = False
                adm["world"]["complete"] = False
                adm["world"]["quality_ok"] = False
                adm["eligibility"]["admitted"] = False
                adm["eligibility"]["complete"] = False
                adm["eligibility"]["quality_ok"] = False
                if GATE_REASON_ADMITTED in adm["reasons"]:
                    adm["reasons"].remove(GATE_REASON_ADMITTED)
                if GATE_REASON_ADMITTED in adm["eligibility"]["reasons"]:
                    adm["eligibility"]["reasons"].remove(GATE_REASON_ADMITTED)
                _append_unique(adm["reasons"], GATE_REASON_INVALID_WORLD_ID)
                _append_unique(adm["eligibility"]["reasons"], GATE_REASON_INVALID_WORLD_ID)

    admitted_count = sum(1 for a in admissions if a["admitted"])
    return {
        "contract_version": QUALITY_GATE_CONTRACT_VERSION,
        "world_order": [w["id"] for w in worlds_out],
        "worlds": worlds_out,
        "admissions": admissions,
        "all_admitted": admitted_count == len(admissions) and not duplicate_world_ids,
        "admitted_count": admitted_count,
        "rejected_count": len(admissions) - admitted_count,
        "duplicate_world_ids": duplicate_world_ids,
    }
