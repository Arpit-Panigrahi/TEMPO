"""Additive exact optimized dual evaluator (joint + relaxed baseline) for R11 / 041.

Preserves exact mathematical semantics, witness/counterexample selection,
UNKNOWN reasons, world-ID precedence, callback-failure isolation, canonical
first-action/endpoint bounds, and plan-major/world-minor cap order of:
- ``v3.rton.integration.certified_v1_1.evaluate_network`` (joint)
- ``v3.rton.baselines.production_adapter.compare_production`` (baseline)

Optimizations (strictly per-run, zero global caching, zero input mutation):
1. Parse and validate ``config``, ``plans``, and ``worlds`` once per call instead
   of per-pair / per-block.
2. Eliminate redundant ``copy.deepcopy`` and repeated ``exact_json`` / ``json.dumps``
   serialization inside inner loops.
3. Deduplicate interval checks (``primitives.check_control`` and
   ``primitives.check_flight``) across both methods (joint and baseline) AND across
   plans within the same run using per-run immutable canonical interval keys.
4. Support bounded incremental ``checkpoint()`` resource guards and ``emit(event)``
   telemetry for independently reconstructible partial bounds.
"""

from __future__ import annotations

import copy
import time
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from fractions import Fraction
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

from v3.rton.baselines.comparator import conjunction, existential
from v3.rton.baselines.production_adapter import _rational as _baseline_rational
from v3.rton.engine import contract_v1_1 as contract
from v3.rton.engine import network_v1_1 as network
from v3.rton.engine import sequence as legacy
from v3.rton.physics import exact_v1_1 as strict
from v3.rton.physics import primitives

EVALUATION_SCHEMA_VERSION = "rton.empirical.phase1_evaluation.041.v1"
JOINT_RAW_SCHEMA_TYPE = "frozen_evaluate_network_json_safe_dict"
BASELINE_RAW_SCHEMA_TYPE = "frozen_compare_production_raw_mapping"

_OUTSIDE_CONTROL = {"status": "VALID", "reason": "outside this block", "evidence": {}, "kind": "control"}
_OUTSIDE_FLIGHT = {"status": "VALID", "reason": "outside this block", "evidence": {}, "kind": "flight"}
_VALID_STATUSES = ("VALID", "INVALID", "UNKNOWN")


@dataclass(frozen=True)
class _ParsedPlan:
    plan_id: str
    initial_holder: str
    passes_raw: Tuple[Mapping[str, Any], ...]
    passes_q: Tuple[Tuple[str, str, Fraction, Fraction], ...]
    ball_q: Tuple[Tuple[Fraction, Fraction, Fraction], ...]
    chain_reason: Optional[str]
    intervals: Tuple[Tuple[str, ...], ...]  # (kind, actor, start, end, sub_ball, kind_tag)
    first_action_key_id: Optional[str]
    terminal_coord: Optional[Tuple[str, ...]]
    option_key: Any
    option_terminal: Any


@dataclass(frozen=True)
class _ParsedWorld:
    index: int
    joint_wid: str
    baseline_wid: Tuple[Any, ...]
    joint_error: Optional[Tuple[str, str]]
    baseline_error: Optional[Tuple[str, ...]]
    players: Optional[Dict[str, Tuple[Tuple[Fraction, Fraction, Fraction], ...]]]
    opponents_by_team: Optional[Dict[str, Dict[str, Tuple[Tuple[Fraction, Fraction, Fraction], ...]]]]


def _copy_evidence(evidence: Mapping[str, Any]) -> Dict[str, Any]:
    """Create a fresh independent copy of primitive check evidence without copy.deepcopy."""
    out: Dict[str, Any] = {}
    for k, v in evidence.items():
        if k == "opponents" and isinstance(v, Mapping):
            out["opponents"] = {oid: dict(row) for oid, row in v.items()}
        elif isinstance(v, Mapping):
            out[k] = dict(v)
        elif isinstance(v, list):
            out[k] = list(v)
        else:
            out[k] = v
    return out


def _copy_check(check_res: Mapping[str, Any], *, include_kind: bool = True) -> Dict[str, Any]:
    out = {
        "status": check_res["status"],
        "reason": check_res["reason"],
        "evidence": _copy_evidence(check_res["evidence"]),
    }
    if include_kind and "kind" in check_res:
        out["kind"] = check_res["kind"]
    return out


def _copy_joint_pair(pair: Mapping[str, Any]) -> Dict[str, Any]:
    ev = pair.get("evidence") or {}
    if isinstance(ev, Mapping) and "checks" in ev:
        ev_copy: Dict[str, Any] = {"checks": [_copy_check(c) for c in ev["checks"]]}
    else:
        ev_copy = _copy_evidence(ev) if isinstance(ev, Mapping) else {}
    return {
        "status": pair["status"],
        "reason": pair["reason"],
        "evidence": ev_copy,
        "plan_id": pair["plan_id"],
        "world_id": pair["world_id"],
        "world_index": pair["world_index"],
    }


def _copy_baseline_block(blk: Mapping[str, Any]) -> Dict[str, Any]:
    out: Dict[str, Any] = {
        "status": blk["status"],
        "reason": blk["reason"],
    }
    if "evidence" in blk:
        ev = blk["evidence"]
        if isinstance(ev, Mapping) and "checks" in ev:
            out["evidence"] = {"checks": [_copy_check(c) for c in ev["checks"]]}
        elif isinstance(ev, Mapping):
            out["evidence"] = _copy_evidence(ev)
        else:
            out["evidence"] = {}
    if "exception_type" in blk:
        out["exception_type"] = blk["exception_type"]
    return out


def _ball_position(ball_q: Tuple[Tuple[Fraction, Fraction, Fraction], ...], t: Fraction) -> Tuple[Fraction, Fraction]:
    for a, b in zip(ball_q, ball_q[1:]):
        if a[0] <= t <= b[0]:
            dt = b[0] - a[0]
            s = (t - a[0]) / dt
            return a[1] + (b[1] - a[1]) * s, a[2] + (b[2] - a[2]) * s
    raise ValueError("time outside path")


def _restrict_ball_for_control(
    ball_q: Tuple[Tuple[Fraction, Fraction, Fraction], ...],
    start: Fraction,
    end: Fraction,
    horizon_q: Fraction,
) -> Tuple[Tuple[Fraction, Fraction, Fraction], ...]:
    """Return canonical minimal ball subpath preserving exact check_control semantics on [start, end]."""
    p_start = _ball_position(ball_q, start)
    if start == end:
        # Zero-duration control [t, t] only queries position(ball, t); two-knot constant stub
        # on [0, H] satisfies _path (>=2 knots, strictly increasing, covers [start, end]).
        return ((Fraction(0), p_start[0], p_start[1]), (horizon_q, p_start[0], p_start[1]))
    p_end = _ball_position(ball_q, end)
    interior = tuple(k for k in ball_q if start < k[0] < end)
    return ((start, p_start[0], p_start[1]), *interior, (end, p_end[0], p_end[1]))


def _restrict_ball_for_flight(
    ball_q: Tuple[Tuple[Fraction, Fraction, Fraction], ...],
    release: Fraction,
    receive: Fraction,
) -> Tuple[Tuple[Fraction, Fraction, Fraction], ...]:
    """Return canonical minimal ball subpath preserving exact check_flight semantics on [release, receive]."""
    p_rel = _ball_position(ball_q, release)
    p_rec = _ball_position(ball_q, receive)
    interior = tuple(k for k in ball_q if release < k[0] < receive)
    return ((release, p_rel[0], p_rel[1]), *interior, (receive, p_rec[0], p_rec[1]))


def _validate_and_parse_inputs(
    plans: Any,
    worlds: Any,
    config: Any,
    *,
    max_pair_checks: Optional[int],
    max_block_checks: Optional[int],
) -> Tuple[
    Fraction,
    Fraction,
    Fraction,
    Fraction,
    Dict[str, str],
    int,
    List[_ParsedPlan],
    List[_ParsedWorld],
    List[str],
    Tuple[Tuple[Any, ...], ...],
]:
    if not isinstance(plans, (list, tuple)) or not isinstance(worlds, (list, tuple)) or not worlds:
        raise ValueError("finite plans and nonempty worlds required")
    for cap in (max_pair_checks, max_block_checks):
        if cap is not None and (type(cap) is not int or cap < 0):
            raise ValueError("caps must be nonnegative integers or None")

    contract.validate_config(config)
    for key in ("horizon", "contact_radius", "capture_speed_limit", "min_dwell"):
        _baseline_rational(config[key])

    h_q = strict.rational(config["horizon"])
    r_q = strict.rational(config["contact_radius"])
    s_q = strict.rational(config["capture_speed_limit"])
    d_q = strict.rational(config["min_dwell"])
    roster = dict(config["roster"])
    eff_pair_cap = config["max_pair_checks"] if max_pair_checks is None else max_pair_checks

    pids: List[str] = []
    parsed_plans: List[_ParsedPlan] = []
    for plan in plans:
        contract.validate_plan(plan, config)
        for knot in plan["ball_path"]:
            for val in knot:
                _baseline_rational(val)
        for item in plan["passes"]:
            _baseline_rational(item["release"])
            _baseline_rational(item["receive"])

        pid = plan["id"]
        pids.append(pid)
        ball_q = tuple(tuple(strict.rational(x) for x in k) for k in plan["ball_path"])
        passes_q = tuple(
            (item["passer"], item["receiver"], strict.rational(item["release"]), strict.rational(item["receive"]))
            for item in plan["passes"]
        )

        prev_t = Fraction(0)
        holder = plan["initial_holder"]
        chain_reason: Optional[str] = None
        for idx, (pa, pb, rel, rec) in enumerate(passes_q):
            if (
                pa != holder
                or pa == pb
                or roster[pa] != roster[pb]
                or not (prev_t <= rel < rec <= h_q)
                or (idx and rel - prev_t < d_q)
            ):
                chain_reason = "chain, team, timing or dwell violation"
                break
            prev_t = rec
            holder = pb
        if chain_reason is None and h_q - prev_t < d_q:
            chain_reason = "final dwell too short"

        intervals: List[Tuple[Any, ...]] = []
        if chain_reason is None:
            prev_t = Fraction(0)
            holder = plan["initial_holder"]
            for _pa, pb, rel, rec in passes_q:
                sub_c = _restrict_ball_for_control(ball_q, prev_t, rel, h_q)
                intervals.append(("control", holder, prev_t, rel, sub_c))
                sub_f = _restrict_ball_for_flight(ball_q, rel, rec)
                intervals.append(("flight", pb, rel, rec, sub_f))
                prev_t = rec
                holder = pb
            sub_final = _restrict_ball_for_control(ball_q, prev_t, h_q, h_q)
            intervals.append(("control", holder, prev_t, h_q, sub_final))

        key_id, _ = network.action(plan, config)
        opt_key, opt_term = legacy.option(plan, config)
        term_coord = None if opt_term is None else tuple(str(x) for x in opt_term)

        parsed_plans.append(
            _ParsedPlan(
                plan_id=pid,
                initial_holder=plan["initial_holder"],
                passes_raw=tuple(plan["passes"]),
                passes_q=passes_q,
                ball_q=ball_q,
                chain_reason=chain_reason,
                intervals=tuple(intervals),
                first_action_key_id=key_id,
                terminal_coord=term_coord,
                option_key=opt_key,
                option_terminal=opt_term,
            )
        )

    if len(set(pids)) != len(pids):
        raise ValueError("duplicate plan ID")

    # World ID validation matching contract_v1_1 (joint) and comparator (baseline)
    raw_wids = [w.get("id") if isinstance(w, dict) else None for w in worlds]
    valid_ids = [i for i in raw_wids if isinstance(i, str) and i]
    if len(set(valid_ids)) != len(valid_ids):
        raise ValueError("duplicate world ID")
    joint_wids = list(raw_wids)
    for i, wid in enumerate(raw_wids):
        if not isinstance(wid, str) or not wid:
            label = f"unknown-world-{i}"
            while label in valid_ids:
                label += "-"
            joint_wids[i] = label

    baseline_wids = tuple(
        ("id", w["id"]) if isinstance(w, Mapping) and isinstance(w.get("id"), str) and w["id"] else ("missing", i)
        for i, w in enumerate(worlds)
    )
    if len(set(baseline_wids)) != len(baseline_wids):
        raise ValueError("duplicate plan/world ID")

    roster_keys = set(roster.keys())
    teams = sorted(set(roster.values()))

    parsed_worlds: List[_ParsedWorld] = []
    for wi, w in enumerate(worlds):
        # Joint world parsing
        safe_w = (
            w
            if isinstance(w, dict) and isinstance(w.get("id"), str) and w["id"]
            else {"id": joint_wids[wi], "complete": False}
        )
        strict_w = strict.world(safe_w)
        joint_error: Optional[Tuple[str, str]] = None
        players: Optional[Dict[str, Tuple[Tuple[Fraction, Fraction, Fraction], ...]]] = None

        if (
            not isinstance(strict_w.get("id"), str)
            or strict_w.get("complete") is not True
            or strict_w.get("quality_ok") is not True
            or set(strict_w.get("player_paths", ())) != roster_keys
        ):
            joint_error = ("UNKNOWN", "incomplete or corrupt world")
        else:
            try:
                players = {k: legacy.path(v, h_q) for k, v in strict_w["player_paths"].items()}
            except (ValueError, KeyError, TypeError, AttributeError):
                joint_error = ("UNKNOWN", "missing or corrupt world paths")
            else:
                if any(len({legacy.velocity(a, b) for a, b in zip(p, p[1:])}) != 1 for p in players.values()):
                    joint_error = ("UNKNOWN", "unsupported changing player velocity")
                    players = None

        # Baseline world parsing (production_adapter.block_check checks _path first, then contract.evaluate_execution)
        baseline_error: Optional[Tuple[str, ...]] = None
        if type(w) is not dict and w is not None:
            try:
                copy.deepcopy(w)
            except Exception as exc:
                baseline_error = ("UNKNOWN", "callback_exception", type(exc).__name__)
        if baseline_error is None:
            try:
                for p_raw in w["player_paths"].values():
                    for knot in p_raw:
                        for val in knot:
                            _baseline_rational(val)
            except (ValueError, TypeError, KeyError, AttributeError):
                baseline_error = ("UNKNOWN", "nonexact or corrupt world")

        if baseline_error is None:
            if not isinstance(w, dict) or not isinstance(w.get("id"), str) or not w["id"]:
                baseline_error = ("UNKNOWN", "missing or corrupt world identity")
            else:
                baseline_error = joint_error

        opponents_by_team: Optional[Dict[str, Dict[str, Tuple[Tuple[Fraction, Fraction, Fraction], ...]]]] = None
        if players is not None:
            opponents_by_team = {
                team: {k: v for k, v in players.items() if roster[k] != team}
                for team in teams
            }

        parsed_worlds.append(
            _ParsedWorld(
                index=wi,
                joint_wid=joint_wids[wi],
                baseline_wid=baseline_wids[wi],
                joint_error=joint_error,
                baseline_error=baseline_error,
                players=players,
                opponents_by_team=opponents_by_team,
            )
        )

    return (
        h_q,
        r_q,
        s_q,
        d_q,
        roster,
        eff_pair_cap,
        parsed_plans,
        parsed_worlds,
        joint_wids,
        baseline_wids,
    )


def _run_primitive_interval(
    kind: str,
    actor: str,
    start: Fraction,
    end: Fraction,
    sub_ball: Tuple[Tuple[Fraction, Fraction, Fraction], ...],
    world_info: _ParsedWorld,
    roster: Dict[str, str],
    r_q: Fraction,
    s_q: Fraction,
    ctrl_cache: Dict[Tuple[Any, ...], Dict[str, Any]],
    flt_cache: Dict[Tuple[Any, ...], Dict[str, Any]],
    stats: Dict[str, int],
) -> Dict[str, Any]:
    assert world_info.players is not None and world_info.opponents_by_team is not None
    team = roster[actor]
    if kind == "control":
        key = (world_info.index, actor, start, end, sub_ball)
        cached = ctrl_cache.get(key)
        if cached is not None:
            stats["ctrl_hits"] += 1
            return _copy_check(cached)
        stats["ctrl_misses"] += 1
        try:
            raw = primitives.check_control(
                sub_ball,
                world_info.players[actor],
                world_info.opponents_by_team[team],
                start,
                end,
                r_q,
            )
            if (
                not isinstance(raw, dict)
                or raw.get("status") not in _VALID_STATUSES
                or not isinstance(raw.get("reason"), str)
                or not isinstance(raw.get("evidence"), dict)
            ):
                raise ValueError("malformed callback response")
            entry = {
                "status": raw["status"],
                "reason": raw["reason"],
                "evidence": _copy_evidence(raw["evidence"]),
                "kind": "control",
            }
        except (ValueError, TypeError, KeyError, MemoryError, TimeoutError):
            entry = {
                "status": "UNKNOWN",
                "reason": "callback input/resource failure",
                "evidence": {"kind": "control"},
                "kind": "control",
            }
        ctrl_cache[key] = entry
        return _copy_check(entry)

    key = (world_info.index, actor, start, end, sub_ball)
    cached = flt_cache.get(key)
    if cached is not None:
        stats["flt_hits"] += 1
        return _copy_check(cached)
    stats["flt_misses"] += 1
    try:
        raw = primitives.check_flight(
            sub_ball,
            world_info.players[actor],
            world_info.opponents_by_team[team],
            start,
            end,
            r_q,
            s_q,
        )
        if (
            not isinstance(raw, dict)
            or raw.get("status") not in _VALID_STATUSES
            or not isinstance(raw.get("reason"), str)
            or not isinstance(raw.get("evidence"), dict)
        ):
            raise ValueError("malformed callback response")
        entry = {
            "status": raw["status"],
            "reason": raw["reason"],
            "evidence": _copy_evidence(raw["evidence"]),
            "kind": "flight",
        }
    except (ValueError, TypeError, KeyError, MemoryError, TimeoutError):
        entry = {
            "status": "UNKNOWN",
            "reason": "callback input/resource failure",
            "evidence": {"kind": "flight"},
            "kind": "flight",
        }
    flt_cache[key] = entry
    return _copy_check(entry)


def _build_joint_output_with_action_keys(
    *,
    plans: Sequence[Mapping[str, Any]],
    config: Mapping[str, Any],
    parsed_plans: Sequence[_ParsedPlan],
    joint_wids: Sequence[str],
    pair_rows_by_plan: Sequence[List[Dict[str, Any]]],
    pairs_checked: int,
) -> Dict[str, Any]:
    """Assemble exact raw ``evaluate_network`` schema using frozen ``network.action`` keys."""
    records: List[Dict[str, Any]] = []
    per_plan: Dict[str, Dict[str, Any]] = {}
    ep_groups: Dict[Any, List[Tuple[Any, str, str, List[str]]]] = {}
    fa_groups: Dict[str, List[Tuple[_ParsedPlan, Dict[str, Any], Optional[Tuple[str, ...]], Any]]] = {}

    for raw_plan, pinfo, pairs in zip(plans, parsed_plans, pair_rows_by_plan):
        states = [x["status"] for x in pairs]
        e_status, r_status = legacy.quantify(states)
        witness_idx = next((i for i, s in enumerate(states) if s == "VALID"), None)
        counter_idx = next((i for i, s in enumerate(states) if s == "INVALID"), None)
        witness = None if witness_idx is None else joint_wids[witness_idx]
        counterexample = None if counter_idx is None else joint_wids[counter_idx]

        row = {
            "id": pinfo.plan_id,
            "E": e_status,
            "R": r_status,
            "pairs": pairs,
            "witness": witness,
            "counterexample": counterexample,
        }
        records.append(row)

        if pinfo.option_key is not None and pinfo.option_terminal is not None:
            ep_groups.setdefault(pinfo.option_key, []).append(
                (pinfo.option_terminal, e_status, r_status, states)
            )

        term_coord_list = None if pinfo.terminal_coord is None else list(pinfo.terminal_coord)
        per_plan[pinfo.plan_id] = {
            "E_status": e_status,
            "R_status": r_status,
            "first_action_key_id": pinfo.first_action_key_id,
            "second_terminal_coordinate": term_coord_list,
            "world_statuses": {w: p["status"] for w, p in zip(joint_wids, pairs)},
            "witness": witness,
            "counterexample": counterexample,
        }
        if pinfo.first_action_key_id is not None:
            if pinfo.first_action_key_id not in fa_groups:
                _, key_dict = network.action(raw_plan, config)
            else:
                key_dict = fa_groups[pinfo.first_action_key_id][0][3]
            fa_groups.setdefault(pinfo.first_action_key_id, []).append(
                (pinfo, row, pinfo.terminal_coord, key_dict)
            )

    endpoint_bounds: List[Dict[str, Any]] = []

    def _ep_count(rows: List[Tuple[Any, ...]], idx: int) -> Dict[str, int]:
        return {
            "lower": len({x[0] for x in rows if x[idx] == "VALID"}),
            "upper": len({x[0] for x in rows if x[idx] != "INVALID"}),
        }

    for opt_key, rows in ep_groups.items():
        worldwise = [
            _ep_count([(x[0], x[3][i]) for x in rows], 1)
            for i in range(len(joint_wids))
        ]
        endpoint_bounds.append(
            {
                "first_action": legacy.json_safe(opt_key),
                "E": _ep_count(rows, 1),
                "R": _ep_count(rows, 2),
                "worldwise": worldwise,
            }
        )

    first_action_bounds: Dict[str, Any] = {}

    def _fa_coords(
        rows: List[Tuple[_ParsedPlan, Dict[str, Any], Optional[Tuple[str, ...]], Any]],
        pred: Callable[[Dict[str, Any]], bool],
    ) -> List[List[str]]:
        return [list(c) for c in sorted({coord for _, row, coord, _ in rows if coord is not None and pred(row)})]

    for key_id, rows in fa_groups.items():
        bound: Dict[str, Any] = {
            "key": legacy.json_safe(rows[0][3]),
            "key_id": key_id,
            "plan_ids": [p.plan_id for p, _, _, _ in rows],
            "worldwise": {},
        }
        for quant in ("E", "R"):
            for label, pred_fn in (
                ("certified_in", lambda s: s == "VALID"),
                ("non_excluded", lambda s: s != "INVALID"),
            ):
                values = _fa_coords(rows, lambda row, q=quant, pf=pred_fn: pf(row[q]))
                bound[f"{quant}_{label}_coords"] = values
                bound[f"{quant}_{label}_count"] = len(values)
        for i, w in enumerate(joint_wids):
            lo = _fa_coords(rows, lambda row, idx=i: row["pairs"][idx]["status"] == "VALID")
            hi = _fa_coords(rows, lambda row, idx=i: row["pairs"][idx]["status"] != "INVALID")
            bound["worldwise"][w] = {
                "certified_in_coords": lo,
                "non_excluded_coords": hi,
                "certified_in_count": len(lo),
                "non_excluded_count": len(hi),
            }
        first_action_bounds[key_id] = bound

    return {
        "contract": "RTON-toy.1.1",
        "plans": records,
        "per_plan": per_plan,
        "first_action_bounds": first_action_bounds,
        "endpoint_bounds": endpoint_bounds,
        "pairs_checked": pairs_checked,
        "pair_checks_used": pairs_checked,
        "capped_pairs": len(parsed_plans) * len(joint_wids) - pairs_checked,
        "world_order": list(joint_wids),
        "world_ids": list(joint_wids),
    }


def _assemble_baseline_result(
    *,
    parsed_plans: Sequence[_ParsedPlan],
    baseline_world_rows_by_plan: Sequence[Dict[Tuple[Any, ...], Dict[str, Any]]],
    pairs_attempted: int,
    blocks_attempted: int,
) -> Dict[str, Any]:
    """Assemble exact raw ``compare_production`` schema."""
    output: Dict[str, Any] = {}
    for pinfo, rows in zip(parsed_plans, baseline_world_rows_by_plan):
        num_passes = len(pinfo.passes_q)
        block_e = tuple(
            existential(row["blocks"][i]["status"] for row in rows.values())
            for i in range(num_passes)
        )
        output[pinfo.plan_id] = {
            "worlds": rows,
            "joint_E": existential(row["joint"] for row in rows.values()),
            "relaxed_E": conjunction(block_e),
            "block_E": block_e,
            "joint_witnesses": tuple(w for w, r in rows.items() if r["joint"] == "VALID"),
            "block_witnesses": tuple(
                tuple(w for w, r in rows.items() if r["blocks"][i]["status"] == "VALID")
                for i in range(num_passes)
            ),
        }
    return {
        "plans": output,
        "pairs_attempted": pairs_attempted,
        "blocks_attempted": blocks_attempted,
    }


def evaluate_matched(
    plans: Sequence[Mapping[str, Any]],
    worlds: Sequence[Mapping[str, Any]],
    config: Mapping[str, Any],
    *,
    max_pair_checks: Optional[int] = None,
    max_block_checks: Optional[int] = None,
    checkpoint: Optional[Callable[[], Any]] = None,
    emit: Optional[Callable[[Dict[str, Any]], Any]] = None,
) -> Dict[str, Any]:
    """Evaluate matched joint + baseline matrices with exact semantic parity.

    Returns ``{"joint": <evaluate_network raw schema>, "baseline": <compare_production raw schema>, "metrics": {...}}``.
    All interval caching is strictly per-run and never shared across calls.
    """
    if checkpoint is not None and not callable(checkpoint):
        raise TypeError("checkpoint must be callable or None")
    if emit is not None and not callable(emit):
        raise TypeError("emit must be callable or None")

    t0 = time.perf_counter()
    (
        _h_q,
        r_q,
        s_q,
        _d_q,
        roster,
        eff_pair_cap,
        parsed_plans,
        parsed_worlds,
        joint_wids,
        baseline_wids,
    ) = _validate_and_parse_inputs(
        plans,
        worlds,
        config,
        max_pair_checks=max_pair_checks,
        max_block_checks=max_block_checks,
    )

    if checkpoint is not None:
        checkpoint()

    if emit is not None:
        emit(
            {
                "event_type": "matrix_started",
                "plan_count": len(parsed_plans),
                "world_count": len(parsed_worlds),
                "max_pair_checks": eff_pair_cap,
                "max_block_checks": max_block_checks,
                "plan_ids": [p.plan_id for p in parsed_plans],
                "world_ids": list(joint_wids),
                "baseline_world_keys": list(baseline_wids),
            }
        )

    # Strictly per-run caches (garbage-collected on return)
    ctrl_cache: Dict[Tuple[Any, ...], Dict[str, Any]] = {}
    flt_cache: Dict[Tuple[Any, ...], Dict[str, Any]] = {}
    cache_stats = {"ctrl_hits": 0, "ctrl_misses": 0, "flt_hits": 0, "flt_misses": 0}

    joint_pairs_used = 0
    base_pairs_used = 0
    base_blocks_used = 0

    pair_rows_by_plan: List[List[Dict[str, Any]]] = []
    baseline_world_rows_by_plan: List[Dict[Tuple[Any, ...], Dict[str, Any]]] = []

    for pi, pinfo in enumerate(parsed_plans):
        plan_joint_pairs: List[Dict[str, Any]] = []
        plan_base_worlds: Dict[Tuple[Any, ...], Dict[str, Any]] = {}
        num_passes = len(pinfo.passes_q)

        for wi, winfo in enumerate(parsed_worlds):
            if checkpoint is not None:
                checkpoint()

            pair_allowed = joint_pairs_used < eff_pair_cap
            if pair_allowed:
                joint_pairs_used += 1
                base_pairs_used += 1

            # Evaluate blocks in deterministic order (0, then 1 if 2-pass)
            # While computing interval checks once for both baseline blocks and joint pair.
            block_results: List[Dict[str, Any]] = []
            interval_results: Optional[List[Dict[str, Any]]] = None

            if pair_allowed and winfo.joint_error is None and pinfo.chain_reason is None:
                interval_results = [None] * len(pinfo.intervals)  # type: ignore[list-item]

            for bi in range(num_passes):
                if bi > 0 and checkpoint is not None:
                    checkpoint()

                block_allowed = pair_allowed and (max_block_checks is None or base_blocks_used < max_block_checks)
                if not block_allowed:
                    blk_res: Dict[str, Any] = {"status": "UNKNOWN", "reason": "cap"}
                else:
                    base_blocks_used += 1
                    if winfo.baseline_error is not None:
                        if len(winfo.baseline_error) == 3:
                            blk_res = {
                                "status": winfo.baseline_error[0],
                                "reason": winfo.baseline_error[1],
                                "exception_type": winfo.baseline_error[2],
                            }
                        else:
                            blk_res = {
                                "status": winfo.baseline_error[0],
                                "reason": winfo.baseline_error[1],
                                "evidence": {},
                            }
                    elif pinfo.chain_reason is not None:
                        blk_res = {
                            "status": "INVALID",
                            "reason": pinfo.chain_reason,
                            "evidence": {},
                        }
                    else:
                        assert interval_results is not None
                        if num_passes == 1:
                            # Block 0 covers all 3 intervals
                            for idx in range(3):
                                if interval_results[idx] is None:
                                    kind, actor, st, en, sb = pinfo.intervals[idx]
                                    interval_results[idx] = _run_primitive_interval(
                                        kind, actor, st, en, sb, winfo, roster, r_q, s_q, ctrl_cache, flt_cache, cache_stats
                                    )
                            blk_checks = [_copy_check(c) for c in interval_results]
                        elif bi == 0:
                            # Block 0 covers intervals 0, 1, 2; stubs for 3, 4
                            for idx in (0, 1, 2):
                                if interval_results[idx] is None:
                                    kind, actor, st, en, sb = pinfo.intervals[idx]
                                    interval_results[idx] = _run_primitive_interval(
                                        kind, actor, st, en, sb, winfo, roster, r_q, s_q, ctrl_cache, flt_cache, cache_stats
                                    )
                            blk_checks = [
                                _copy_check(interval_results[0]),
                                _copy_check(interval_results[1]),
                                _copy_check(interval_results[2]),
                                dict(_OUTSIDE_FLIGHT, evidence={}),
                                dict(_OUTSIDE_CONTROL, evidence={}),
                            ]
                        else:
                            # Block 1 covers intervals 3, 4; stubs for 0, 1, 2
                            for idx in (3, 4):
                                if interval_results[idx] is None:
                                    kind, actor, st, en, sb = pinfo.intervals[idx]
                                    interval_results[idx] = _run_primitive_interval(
                                        kind, actor, st, en, sb, winfo, roster, r_q, s_q, ctrl_cache, flt_cache, cache_stats
                                    )
                            blk_checks = [
                                dict(_OUTSIDE_CONTROL, evidence={}),
                                dict(_OUTSIDE_FLIGHT, evidence={}),
                                dict(_OUTSIDE_CONTROL, evidence={}),
                                _copy_check(interval_results[3]),
                                _copy_check(interval_results[4]),
                            ]

                        blk_states = [c["status"] for c in blk_checks]
                        blk_status = (
                            "INVALID"
                            if "INVALID" in blk_states
                            else ("UNKNOWN" if "UNKNOWN" in blk_states else "VALID")
                        )
                        blk_res = {
                            "status": blk_status,
                            "reason": "conjunction of closed-interval checks",
                            "evidence": {"checks": blk_checks},
                        }

                block_results.append(blk_res)
                if emit is not None:
                    emit(
                        {
                            "event_type": "block_completed",
                            "plan_index": pi,
                            "plan_id": pinfo.plan_id,
                            "pass_count": num_passes,
                            "world_index": wi,
                            "world_id": winfo.joint_wid,
                            "baseline_world_key": winfo.baseline_wid,
                            "block_index": bi,
                            "block_result": _copy_baseline_block(blk_res),
                            "blocks_attempted": base_blocks_used,
                            "capped": not block_allowed,
                            "first_action_key_id": pinfo.first_action_key_id,
                            "second_terminal_coordinate": list(pinfo.terminal_coord)
                            if pinfo.terminal_coord is not None
                            else None,
                        }
                    )

            # Build joint pair result (completing any intervals skipped by block cap)
            if not pair_allowed:
                joint_pair: Dict[str, Any] = {
                    "status": "UNKNOWN",
                    "reason": "pair cap reached",
                    "evidence": {},
                    "plan_id": pinfo.plan_id,
                    "world_id": winfo.joint_wid,
                    "world_index": wi,
                }
            elif winfo.joint_error is not None:
                joint_pair = {
                    "status": winfo.joint_error[0],
                    "reason": winfo.joint_error[1],
                    "evidence": {},
                    "plan_id": pinfo.plan_id,
                    "world_id": winfo.joint_wid,
                    "world_index": wi,
                }
            elif pinfo.chain_reason is not None:
                joint_pair = {
                    "status": "INVALID",
                    "reason": pinfo.chain_reason,
                    "evidence": {},
                    "plan_id": pinfo.plan_id,
                    "world_id": winfo.joint_wid,
                    "world_index": wi,
                }
            else:
                assert interval_results is not None
                for idx in range(len(pinfo.intervals)):
                    if interval_results[idx] is None:
                        kind, actor, st, en, sb = pinfo.intervals[idx]
                        interval_results[idx] = _run_primitive_interval(
                            kind, actor, st, en, sb, winfo, roster, r_q, s_q, ctrl_cache, flt_cache, cache_stats
                        )
                j_checks = [_copy_check(c) for c in interval_results]
                j_states = [c["status"] for c in j_checks]
                j_status = (
                    "INVALID"
                    if "INVALID" in j_states
                    else ("UNKNOWN" if "UNKNOWN" in j_states else "VALID")
                )
                joint_pair = {
                    "status": j_status,
                    "reason": "conjunction of closed-interval checks",
                    "evidence": {"checks": j_checks},
                    "plan_id": pinfo.plan_id,
                    "world_id": winfo.joint_wid,
                    "world_index": wi,
                }

            plan_joint_pairs.append(joint_pair)
            base_world_rec = {
                "blocks": tuple(block_results),
                "joint": conjunction(r["status"] for r in block_results),
            }
            plan_base_worlds[winfo.baseline_wid] = base_world_rec

            if emit is not None:
                emit(
                    {
                        "event_type": "pair_completed",
                        "plan_index": pi,
                        "plan_id": pinfo.plan_id,
                        "pass_count": num_passes,
                        "world_index": wi,
                        "world_id": winfo.joint_wid,
                        "baseline_world_key": winfo.baseline_wid,
                        "joint_pair": _copy_joint_pair(joint_pair),
                        "baseline_world": {
                            "blocks": tuple(_copy_baseline_block(b) for b in block_results),
                            "joint": base_world_rec["joint"],
                        },
                        "pairs_checked": joint_pairs_used,
                        "pairs_attempted": base_pairs_used,
                        "blocks_attempted": base_blocks_used,
                        "capped": not pair_allowed,
                        "first_action_key_id": pinfo.first_action_key_id,
                        "second_terminal_coordinate": list(pinfo.terminal_coord)
                        if pinfo.terminal_coord is not None
                        else None,
                    }
                )

        pair_rows_by_plan.append(plan_joint_pairs)
        baseline_world_rows_by_plan.append(plan_base_worlds)

    joint_out = _build_joint_output_with_action_keys(
        plans=plans,
        config=config,
        parsed_plans=parsed_plans,
        joint_wids=joint_wids,
        pair_rows_by_plan=pair_rows_by_plan,
        pairs_checked=joint_pairs_used,
    )
    baseline_out = _assemble_baseline_result(
        parsed_plans=parsed_plans,
        baseline_world_rows_by_plan=baseline_world_rows_by_plan,
        pairs_attempted=base_pairs_used,
        blocks_attempted=base_blocks_used,
    )
    elapsed_s = time.perf_counter() - t0

    if emit is not None:
        emit(
            {
                "event_type": "matrix_completed",
                "complete": True,
                "plan_count": len(parsed_plans),
                "world_count": len(parsed_worlds),
                "pairs_checked": joint_pairs_used,
                "pairs_attempted": base_pairs_used,
                "blocks_attempted": base_blocks_used,
            }
        )

    return {
        "joint": joint_out,
        "baseline": baseline_out,
        "metrics": {
            "schema_version": EVALUATION_SCHEMA_VERSION,
            "joint_schema_type": JOINT_RAW_SCHEMA_TYPE,
            "baseline_schema_type": BASELINE_RAW_SCHEMA_TYPE,
            "plan_count": len(parsed_plans),
            "world_count": len(parsed_worlds),
            "total_pairs": len(parsed_plans) * len(parsed_worlds),
            "effective_max_pair_checks": eff_pair_cap,
            "max_block_checks": max_block_checks,
            "joint_pairs_checked": joint_pairs_used,
            "joint_capped_pairs": len(parsed_plans) * len(parsed_worlds) - joint_pairs_used,
            "baseline_pairs_attempted": base_pairs_used,
            "baseline_blocks_attempted": base_blocks_used,
            "unique_control_intervals_evaluated": cache_stats["ctrl_misses"],
            "control_interval_cache_hits": cache_stats["ctrl_hits"],
            "unique_flight_intervals_evaluated": cache_stats["flt_misses"],
            "flight_interval_cache_hits": cache_stats["flt_hits"],
            "elapsed_s": elapsed_s,
            "complete": True,
        },
    }


def reconstruct_partial_results(
    events: Iterable[Mapping[str, Any]],
    plans: Sequence[Mapping[str, Any]],
    worlds: Sequence[Mapping[str, Any]],
    config: Mapping[str, Any],
    *,
    max_pair_checks: Optional[int] = None,
    max_block_checks: Optional[int] = None,
) -> Dict[str, Any]:
    """Independently reconstruct full or partial joint + baseline bounds from emitted events.

    Uncomputed pairs/blocks remain explicit ``UNKNOWN`` (never invented).
    """
    (
        _h_q,
        _r_q,
        _s_q,
        _d_q,
        _roster,
        eff_pair_cap,
        parsed_plans,
        parsed_worlds,
        joint_wids,
        baseline_wids,
    ) = _validate_and_parse_inputs(
        plans,
        worlds,
        config,
        max_pair_checks=max_pair_checks,
        max_block_checks=max_block_checks,
    )

    pair_events: Dict[Tuple[int, int], Mapping[str, Any]] = {}
    block_events: Dict[Tuple[int, int, int], Mapping[str, Any]] = {}
    matrix_completed_seen = False

    for ev in events:
        etype = ev.get("event_type")
        if etype == "block_completed":
            block_events[(int(ev["plan_index"]), int(ev["world_index"]), int(ev["block_index"]))] = ev
        elif etype == "pair_completed":
            pair_events[(int(ev["plan_index"]), int(ev["world_index"]))] = ev
        elif etype == "matrix_completed" and ev.get("complete") is True:
            matrix_completed_seen = True

    pair_rows_by_plan: List[List[Dict[str, Any]]] = []
    baseline_world_rows_by_plan: List[Dict[Tuple[Any, ...], Dict[str, Any]]] = []
    pairs_checked = 0
    pairs_attempted = 0
    blocks_attempted = 0

    for pi, pinfo in enumerate(parsed_plans):
        num_passes = len(pinfo.passes_q)
        plan_joint_pairs: List[Dict[str, Any]] = []
        plan_base_worlds: Dict[Tuple[Any, ...], Dict[str, Any]] = {}

        for wi, winfo in enumerate(parsed_worlds):
            pev = pair_events.get((pi, wi))
            if pev is not None:
                jp = _copy_joint_pair(pev["joint_pair"])
                if not pev.get("capped", False):
                    pairs_checked += 1
                    pairs_attempted += 1
                bw_raw = pev["baseline_world"]
                blocks_tup = tuple(_copy_baseline_block(b) for b in bw_raw["blocks"])
                for bi in range(num_passes):
                    bev = block_events.get((pi, wi, bi))
                    if bev is not None and not bev.get("capped", False):
                        blocks_attempted += 1
                plan_joint_pairs.append(jp)
                plan_base_worlds[winfo.baseline_wid] = {
                    "blocks": blocks_tup,
                    "joint": bw_raw["joint"],
                }
            else:
                # Partial/interrupted pair: preserve any completed blocks, fill missing as UNKNOWN
                plan_joint_pairs.append(
                    {
                        "status": "UNKNOWN",
                        "reason": "incomplete_checkpoint",
                        "evidence": {},
                        "plan_id": pinfo.plan_id,
                        "world_id": winfo.joint_wid,
                        "world_index": wi,
                    }
                )
                blocks_list: List[Dict[str, Any]] = []
                any_block_present = False
                for bi in range(num_passes):
                    bev = block_events.get((pi, wi, bi))
                    if bev is not None:
                        any_block_present = True
                        if not bev.get("capped", False):
                            blocks_attempted += 1
                        blocks_list.append(_copy_baseline_block(bev["block_result"]))
                    else:
                        blocks_list.append({"status": "UNKNOWN", "reason": "incomplete_checkpoint"})
                if any_block_present and pairs_attempted < eff_pair_cap:
                    pairs_attempted += 1
                plan_base_worlds[winfo.baseline_wid] = {
                    "blocks": tuple(blocks_list),
                    "joint": conjunction(b["status"] for b in blocks_list),
                }

        pair_rows_by_plan.append(plan_joint_pairs)
        baseline_world_rows_by_plan.append(plan_base_worlds)

    joint_out = _build_joint_output_with_action_keys(
        plans=plans,
        config=config,
        parsed_plans=parsed_plans,
        joint_wids=joint_wids,
        pair_rows_by_plan=pair_rows_by_plan,
        pairs_checked=pairs_checked,
    )
    baseline_out = _assemble_baseline_result(
        parsed_plans=parsed_plans,
        baseline_world_rows_by_plan=baseline_world_rows_by_plan,
        pairs_attempted=pairs_attempted,
        blocks_attempted=blocks_attempted,
    )
    total_pairs = len(parsed_plans) * len(parsed_worlds)
    total_blocks = sum(len(p.passes_q) for p in parsed_plans) * len(parsed_worlds)
    all_pairs_done = len(pair_events) == total_pairs

    return {
        "joint": joint_out,
        "baseline": baseline_out,
        "incomplete": not (all_pairs_done and matrix_completed_seen),
        "completed_pairs": len(pair_events),
        "completed_blocks": len(block_events),
        "total_pairs": total_pairs,
        "total_blocks": total_blocks,
        "matrix_completed_emitted": matrix_completed_seen,
    }


def normalize_for_parity(result: Mapping[str, Any]) -> Dict[str, Any]:
    """Normalize evaluation output only for transport and non-semantic timing/counter wrappers.

    Preserves all semantic fields: statuses, reasons, witnesses, counterexamples,
    evidence, world IDs, plan IDs, bounds, and pair/block counts inside ``joint``
    and ``baseline``.
    """
    from v3.rton.baselines.production_adapter import to_json_safe as prod_to_json_safe

    return {
        "joint": legacy.json_safe(result["joint"]),
        "baseline": prod_to_json_safe(result["baseline"]),
    }


__all__ = [
    "BASELINE_RAW_SCHEMA_TYPE",
    "EVALUATION_SCHEMA_VERSION",
    "JOINT_RAW_SCHEMA_TYPE",
    "evaluate_matched",
    "normalize_for_parity",
    "reconstruct_partial_results",
]
