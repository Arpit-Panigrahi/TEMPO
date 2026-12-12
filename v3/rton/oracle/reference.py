"""Independent exact rational reference oracle for RTON-toy.1.

Implements primitive flight/control checks, single-world sequence execution,
finite-world network aggregation (E/R 3-valued quantifiers, deterministic pair cap,
distinct second-terminal-coordinate bounds, worldwise bounds), and an independent-edge
comparison helper without importing or adapting sibling modules.
"""

from __future__ import annotations

from dataclasses import dataclass
from fractions import Fraction
import json
from typing import Mapping, Sequence

from v3.rton.oracle.geometry import check_interval_opponents
from v3.rton.oracle.rational import (
    Knot,
    Point2D,
    canonical_affine_segment_knots,
    covers_interval,
    eval_path,
    format_point,
    format_rational,
    incoming_velocity,
    is_constant_velocity_path,
    parse_path,
    parse_positive_int,
    parse_rational,
    paths_equal_on_interval,
)

STATUS_VALID = "VALID"
STATUS_INVALID = "INVALID"
STATUS_UNKNOWN = "UNKNOWN"


@dataclass(frozen=True)
class ParsedConfig:
    """Validated frozen RTON-toy.1 configuration."""

    horizon: Fraction
    roster: dict[str, str]
    teams: tuple[str, str]
    contact_radius: Fraction
    capture_speed_limit: Fraction
    min_dwell: Fraction
    max_pair_checks: int


@dataclass(frozen=True)
class ParsedPass:
    """Validated pass specification."""

    passer: str
    receiver: str
    release: Fraction
    receive: Fraction


@dataclass(frozen=True)
class ParsedPlan:
    """Validated plan specification."""

    plan_id: str
    initial_holder: str
    ball_knots: tuple[Knot, ...]
    passes: tuple[ParsedPass, ...]


def _parse_opponent_paths(
    opponent_paths: object,
    start: Fraction,
    end: Fraction,
) -> dict[str, tuple[Knot, ...]]:
    if not isinstance(opponent_paths, Mapping):
        raise ValueError("opponent_paths must be a mapping of player_id -> path")
    parsed: dict[str, tuple[Knot, ...]] = {}
    for opp_id, raw_path in opponent_paths.items():
        if not isinstance(opp_id, str) or not opp_id:
            raise ValueError("opponent_paths keys must be non-empty strings")
        knots = parse_path(raw_path, name=f"opponent_paths[{opp_id!r}]")
        if not covers_interval(knots, start, end):
            raise ValueError(
                f"opponent_paths[{opp_id!r}] must cover [{start}, {end}], "
                f"got [{knots[0][0]}, {knots[-1][0]}]"
            )
        parsed[opp_id] = knots
    return parsed


def _check_single_affine_flight(
    ball_knots: Sequence[Knot],
    release: Fraction,
    receive: Fraction,
) -> tuple[bool, Point2D, Point2D, Point2D]:
    """Verify ball trajectory over [release, receive] is single affine with nonzero displacement."""
    p_rel = eval_path(ball_knots, release)
    p_rec = eval_path(ball_knots, receive)
    dt = receive - release
    v_ball = ((p_rec[0] - p_rel[0]) / dt, (p_rec[1] - p_rel[1]) / dt)

    canonical = canonical_affine_segment_knots(ball_knots, release, receive)
    is_single_affine = len(canonical) == 2
    return (is_single_affine, p_rel, p_rec, v_ball)


def _check_flight_parsed(
    ball_knots: Sequence[Knot],
    receiver_knots: Sequence[Knot],
    opponent_knots: Mapping[str, Sequence[Knot]],
    release: Fraction,
    receive: Fraction,
    contact_radius: Fraction,
    capture_speed_limit: Fraction,
) -> dict[str, object]:
    is_affine, p_rel, p_rec, v_ball = _check_single_affine_flight(
        ball_knots, release, receive
    )
    dx = p_rec[0] - p_rel[0]
    dy = p_rec[1] - p_rel[1]
    nonzero_disp = (dx * dx + dy * dy) > 0

    rec_pos = eval_path(receiver_knots, receive)
    center_match = p_rec == rec_pos

    v_rec = incoming_velocity(receiver_knots, receive)
    dvx = v_ball[0] - v_rec[0]
    dvy = v_ball[1] - v_rec[1]
    rel_speed_sq = dvx * dvx + dvy * dvy
    cap_sq = capture_speed_limit * capture_speed_limit
    speed_ok = rel_speed_sq <= cap_sq

    opp_res = check_interval_opponents(
        ball_knots, opponent_knots, release, receive, contact_radius
    )
    opp_cleared = bool(opp_res["cleared"])

    evidence: dict[str, object] = {
        "release": format_rational(release),
        "receive": format_rational(receive),
        "ball_release": list(format_point(p_rel)),
        "ball_receive": list(format_point(p_rec)),
        "receiver_receive": list(format_point(rec_pos)),
        "single_affine_flight": is_affine,
        "nonzero_displacement": nonzero_disp,
        "v_ball": list(format_point(v_ball)),
        "v_receiver_incoming": list(format_point(v_rec)),
        "relative_speed_sq": format_rational(rel_speed_sq),
        "capture_speed_limit_sq": format_rational(cap_sq),
        "opponents": opp_res,
    }

    if not is_affine:
        return {"status": STATUS_INVALID, "reason": "non_affine_ball_flight", "evidence": evidence}
    if not nonzero_disp:
        return {"status": STATUS_INVALID, "reason": "zero_displacement_flight", "evidence": evidence}
    if not center_match:
        return {"status": STATUS_INVALID, "reason": "reception_position_mismatch", "evidence": evidence}
    if not speed_ok:
        return {"status": STATUS_INVALID, "reason": "capture_speed_exceeded", "evidence": evidence}
    if not opp_cleared:
        return {"status": STATUS_INVALID, "reason": "opponent_contact_in_flight", "evidence": evidence}
    return {"status": STATUS_VALID, "reason": "flight_valid", "evidence": evidence}


def _check_control_parsed(
    ball_knots: Sequence[Knot],
    holder_knots: Sequence[Knot],
    opponent_knots: Mapping[str, Sequence[Knot]],
    start: Fraction,
    end: Fraction,
    contact_radius: Fraction,
) -> dict[str, object]:
    equal_ok, mismatch_t = paths_equal_on_interval(ball_knots, holder_knots, start, end)
    # Check opponent contact against ball trajectory (and holder matches when equal_ok).
    opp_res = check_interval_opponents(
        ball_knots, opponent_knots, start, end, contact_radius
    )
    opp_cleared = bool(opp_res["cleared"])

    evidence: dict[str, object] = {
        "start": format_rational(start),
        "end": format_rational(end),
        "ball_equals_holder": equal_ok,
        "mismatch_t": None if mismatch_t is None else format_rational(mismatch_t),
        "opponents": opp_res,
    }

    if not equal_ok:
        return {"status": STATUS_INVALID, "reason": "held_ball_mismatch", "evidence": evidence}
    if not opp_cleared:
        return {"status": STATUS_INVALID, "reason": "opponent_contact_in_control", "evidence": evidence}
    return {"status": STATUS_VALID, "reason": "control_valid", "evidence": evidence}


def oracle_check_flight(
    ball_path: object,
    receiver_path: object,
    opponent_paths: object,
    release: object,
    receive: object,
    contact_radius: object,
    capture_speed_limit: object,
) -> dict[str, object]:
    """Reference primitive check for a ball flight over [release, receive]."""
    rel_q = parse_rational(release, name="release")
    rec_q = parse_rational(receive, name="receive")
    if rec_q <= rel_q:
        raise ValueError(f"receive ({rec_q}) must be strictly greater than release ({rel_q})")

    radius_q = parse_rational(contact_radius, name="contact_radius")
    if radius_q < 0:
        raise ValueError(f"contact_radius must be >= 0, got {radius_q}")

    cap_q = parse_rational(capture_speed_limit, name="capture_speed_limit")
    if cap_q < 0:
        raise ValueError(f"capture_speed_limit must be >= 0, got {cap_q}")

    ball_knots = parse_path(ball_path, name="ball_path")
    if not covers_interval(ball_knots, rel_q, rec_q):
        raise ValueError("ball_path does not cover [release, receive]")

    receiver_knots = parse_path(receiver_path, name="receiver_path")
    if not covers_interval(receiver_knots, rel_q, rec_q):
        raise ValueError("receiver_path does not cover [release, receive]")

    opp_knots = _parse_opponent_paths(opponent_paths, rel_q, rec_q)
    return _check_flight_parsed(
        ball_knots, receiver_knots, opp_knots, rel_q, rec_q, radius_q, cap_q
    )


def oracle_check_control(
    ball_path: object,
    holder_path: object,
    opponent_paths: object,
    start: object,
    end: object,
    contact_radius: object,
) -> dict[str, object]:
    """Reference primitive check for held control over [start, end] (incl start == end)."""
    start_q = parse_rational(start, name="start")
    end_q = parse_rational(end, name="end")
    if end_q < start_q:
        raise ValueError(f"end ({end_q}) must be >= start ({start_q})")

    radius_q = parse_rational(contact_radius, name="contact_radius")
    if radius_q < 0:
        raise ValueError(f"contact_radius must be >= 0, got {radius_q}")

    ball_knots = parse_path(ball_path, name="ball_path")
    if not covers_interval(ball_knots, start_q, end_q):
        raise ValueError("ball_path does not cover [start, end]")

    holder_knots = parse_path(holder_path, name="holder_path")
    if not covers_interval(holder_knots, start_q, end_q):
        raise ValueError("holder_path does not cover [start, end]")

    opp_knots = _parse_opponent_paths(opponent_paths, start_q, end_q)
    return _check_control_parsed(
        ball_knots, holder_knots, opp_knots, start_q, end_q, radius_q
    )


def parse_config(config: object) -> ParsedConfig:
    """Validate and parse frozen RTON-toy.1 config dictionary."""
    if not isinstance(config, Mapping):
        raise ValueError("config must be a mapping")
    required = {
        "horizon",
        "roster",
        "contact_radius",
        "capture_speed_limit",
        "min_dwell",
        "max_pair_checks",
    }
    missing = sorted(required - set(config.keys()))
    if missing:
        raise ValueError(f"config missing required keys: {missing}")

    horizon = parse_rational(config["horizon"], name="config.horizon")
    if horizon <= 0:
        raise ValueError(f"config.horizon must be > 0, got {horizon}")

    contact_radius = parse_rational(config["contact_radius"], name="config.contact_radius")
    if contact_radius < 0:
        raise ValueError(f"config.contact_radius must be >= 0, got {contact_radius}")

    capture_speed_limit = parse_rational(
        config["capture_speed_limit"], name="config.capture_speed_limit"
    )
    if capture_speed_limit < 0:
        raise ValueError(
            f"config.capture_speed_limit must be >= 0, got {capture_speed_limit}"
        )

    min_dwell = parse_rational(config["min_dwell"], name="config.min_dwell")
    if min_dwell <= 0:
        raise ValueError(f"config.min_dwell must be > 0, got {min_dwell}")

    max_pair_checks = parse_positive_int(
        config["max_pair_checks"], name="config.max_pair_checks"
    )

    raw_roster = config["roster"]
    if not isinstance(raw_roster, Mapping) or not raw_roster:
        raise ValueError("config.roster must be a non-empty mapping")

    roster: dict[str, str] = {}
    for pid, tid in raw_roster.items():
        if not isinstance(pid, str) or not pid:
            raise ValueError(f"config.roster player id must be non-empty str, got {pid!r}")
        if not isinstance(tid, str) or not tid:
            raise ValueError(f"config.roster team id for {pid!r} must be non-empty str")
        roster[pid] = tid

    teams = tuple(sorted(set(roster.values())))
    if len(teams) != 2:
        raise ValueError(f"config.roster must define exactly 2 teams, got {teams}")

    return ParsedConfig(
        horizon=horizon,
        roster=roster,
        teams=(teams[0], teams[1]),
        contact_radius=contact_radius,
        capture_speed_limit=capture_speed_limit,
        min_dwell=min_dwell,
        max_pair_checks=max_pair_checks,
    )


def parse_plan(plan: object, cfg: ParsedConfig) -> ParsedPlan:
    """Validate and parse frozen RTON-toy.1 plan dictionary."""
    if not isinstance(plan, Mapping):
        raise ValueError("plan must be a mapping")
    required = {"id", "initial_holder", "ball_path", "passes"}
    missing = sorted(required - set(plan.keys()))
    if missing:
        raise ValueError(f"plan missing required keys: {missing}")

    plan_id = plan["id"]
    if not isinstance(plan_id, str) or not plan_id:
        raise ValueError("plan.id must be a non-empty string")

    initial_holder = plan["initial_holder"]
    if not isinstance(initial_holder, str) or initial_holder not in cfg.roster:
        raise ValueError(f"plan.initial_holder {initial_holder!r} not in config.roster")

    ball_knots = parse_path(
        plan["ball_path"], name=f"plan[{plan_id!r}].ball_path", require_horizon=cfg.horizon
    )

    raw_passes = plan["passes"]
    if not isinstance(raw_passes, (list, tuple)) or len(raw_passes) not in (1, 2):
        raise ValueError(f"plan[{plan_id!r}].passes must contain 1 or 2 passes")

    parsed_passes: list[ParsedPass] = []
    for idx, raw_pass in enumerate(raw_passes):
        if not isinstance(raw_pass, Mapping):
            raise ValueError(f"plan[{plan_id!r}].passes[{idx}] must be a mapping")
        p_req = {"passer", "receiver", "release", "receive"}
        p_missing = sorted(p_req - set(raw_pass.keys()))
        if p_missing:
            raise ValueError(
                f"plan[{plan_id!r}].passes[{idx}] missing required keys: {p_missing}"
            )
        passer = raw_pass["passer"]
        receiver = raw_pass["receiver"]
        if not isinstance(passer, str) or passer not in cfg.roster:
            raise ValueError(
                f"plan[{plan_id!r}].passes[{idx}].passer {passer!r} not in config.roster"
            )
        if not isinstance(receiver, str) or receiver not in cfg.roster:
            raise ValueError(
                f"plan[{plan_id!r}].passes[{idx}].receiver {receiver!r} not in config.roster"
            )
        if passer == receiver:
            raise ValueError(
                f"plan[{plan_id!r}].passes[{idx}]: passer and receiver must be distinct"
            )

        release = parse_rational(
            raw_pass["release"], name=f"plan[{plan_id!r}].passes[{idx}].release"
        )
        receive = parse_rational(
            raw_pass["receive"], name=f"plan[{plan_id!r}].passes[{idx}].receive"
        )
        if release < 0 or receive > cfg.horizon or receive <= release:
            raise ValueError(
                f"plan[{plan_id!r}].passes[{idx}]: invalid times [{release}, {receive}] in [0, {cfg.horizon}]"
            )
        parsed_passes.append(
            ParsedPass(passer=passer, receiver=receiver, release=release, receive=receive)
        )

    if len(parsed_passes) == 2:
        if parsed_passes[1].passer != parsed_passes[0].receiver:
            raise ValueError(
                f"plan[{plan_id!r}]: second pass passer must equal first pass receiver"
            )
        if parsed_passes[1].release < parsed_passes[0].receive:
            raise ValueError(
                f"plan[{plan_id!r}]: second pass release ({parsed_passes[1].release}) "
                f"< first pass receive ({parsed_passes[0].receive})"
            )

    return ParsedPlan(
        plan_id=plan_id,
        initial_holder=initial_holder,
        ball_knots=ball_knots,
        passes=tuple(parsed_passes),
    )


def _validate_and_parse_world(
    world: object,
    cfg: ParsedConfig,
    *,
    require_cv_player_paths: bool,
) -> tuple[dict[str, tuple[Knot, ...]] | None, dict[str, object] | None]:
    """Validate world state; return (parsed_paths, None) or (None, UNKNOWN_result)."""
    if not isinstance(world, Mapping):
        return (
            None,
            {
                "status": STATUS_UNKNOWN,
                "reason": "corrupt_world_object",
                "evidence": {"world_type": type(world).__name__},
            },
        )

    world_id = world.get("id")
    if not isinstance(world_id, str) or not world_id:
        return (
            None,
            {
                "status": STATUS_UNKNOWN,
                "reason": "corrupt_world_id",
                "evidence": {"world_id": repr(world_id)},
            },
        )

    if world.get("complete") is not True:
        return (
            None,
            {
                "status": STATUS_UNKNOWN,
                "reason": "world_incomplete",
                "evidence": {"world_id": world_id, "complete": world.get("complete")},
            },
        )

    if world.get("quality_ok") is not True:
        return (
            None,
            {
                "status": STATUS_UNKNOWN,
                "reason": "world_quality_not_ok",
                "evidence": {"world_id": world_id, "quality_ok": world.get("quality_ok")},
            },
        )

    raw_paths = world.get("player_paths")
    if not isinstance(raw_paths, Mapping):
        return (
            None,
            {
                "status": STATUS_UNKNOWN,
                "reason": "corrupt_player_paths",
                "evidence": {"world_id": world_id},
            },
        )

    roster_ids = set(cfg.roster.keys())
    path_ids = set(raw_paths.keys())
    missing_players = sorted(roster_ids - path_ids)
    if missing_players:
        return (
            None,
            {
                "status": STATUS_UNKNOWN,
                "reason": "missing_player_paths",
                "evidence": {"world_id": world_id, "missing_players": missing_players},
            },
        )

    extra_players = sorted(str(p) for p in path_ids if p not in roster_ids)
    if extra_players:
        return (
            None,
            {
                "status": STATUS_UNKNOWN,
                "reason": "extra_player_paths",
                "evidence": {"world_id": world_id, "extra_players": extra_players},
            },
        )

    parsed_paths: dict[str, tuple[Knot, ...]] = {}
    for pid in sorted(cfg.roster.keys()):
        try:
            knots = parse_path(
                raw_paths[pid], name=f"world[{world_id!r}].player_paths[{pid!r}]",
                require_horizon=cfg.horizon,
            )
        except ValueError as exc:
            return (
                None,
                {
                    "status": STATUS_UNKNOWN,
                    "reason": "corrupt_or_incomplete_player_path",
                    "evidence": {"world_id": world_id, "player_id": pid, "detail": str(exc)},
                },
            )
        if require_cv_player_paths and not is_constant_velocity_path(knots):
            return (
                None,
                {
                    "status": STATUS_UNKNOWN,
                    "reason": "unsupported_piecewise_velocity",
                    "evidence": {"world_id": world_id, "player_id": pid},
                },
            )
        parsed_paths[pid] = knots

    return (parsed_paths, None)


def _evaluate_execution_parsed(
    parsed_plan: ParsedPlan,
    world: object,
    cfg: ParsedConfig,
    *,
    require_cv_player_paths: bool,
    flight_check: object | None = None,
    control_check: object | None = None,
) -> dict[str, object]:
    player_paths, unknown_res = _validate_and_parse_world(
        world, cfg, require_cv_player_paths=require_cv_player_paths
    )
    if unknown_res is not None:
        return unknown_res
    assert player_paths is not None

    p0 = parsed_plan.passes[0]
    active_team = cfg.roster[parsed_plan.initial_holder]
    opponents = {
        pid: knots
        for pid, knots in player_paths.items()
        if cfg.roster[pid] != active_team
    }

    def run_control(holder_id: str, start: Fraction, end: Fraction) -> dict[str, object]:
        if control_check is not None:
            return control_check(  # type: ignore[operator]
                parsed_plan.ball_knots,
                player_paths[holder_id],
                opponents,
                start,
                end,
                cfg.contact_radius,
            )
        return _check_control_parsed(
            parsed_plan.ball_knots,
            player_paths[holder_id],
            opponents,
            start,
            end,
            cfg.contact_radius,
        )

    def run_flight(receiver_id: str, release: Fraction, receive: Fraction) -> dict[str, object]:
        if flight_check is not None:
            return flight_check(  # type: ignore[operator]
                parsed_plan.ball_knots,
                player_paths[receiver_id],
                opponents,
                release,
                receive,
                cfg.contact_radius,
                cfg.capture_speed_limit,
            )
        return _check_flight_parsed(
            parsed_plan.ball_knots,
            player_paths[receiver_id],
            opponents,
            release,
            receive,
            cfg.contact_radius,
            cfg.capture_speed_limit,
        )

    # Pre-check structural / team / dwell invariants and collect all interval evidence.
    if p0.passer != parsed_plan.initial_holder:
        return {
            "status": STATUS_INVALID,
            "reason": "initial_holder_mismatch",
            "evidence": {
                "initial_holder": parsed_plan.initial_holder,
                "first_passer": p0.passer,
            },
        }

    for idx, p in enumerate(parsed_plan.passes):
        if cfg.roster[p.passer] != active_team or cfg.roster[p.receiver] != active_team:
            return {
                "status": STATUS_INVALID,
                "reason": "cross_team_pass",
                "evidence": {
                    "pass_index": idx,
                    "passer": p.passer,
                    "passer_team": cfg.roster[p.passer],
                    "receiver": p.receiver,
                    "receiver_team": cfg.roster[p.receiver],
                },
            }

    intervals: list[dict[str, object]] = []
    first_failure: tuple[str, dict[str, object]] | None = None

    # 1. Initial hold [0, p0.release] (includes zero-duration [0, 0])
    init_hold = run_control(parsed_plan.initial_holder, Fraction(0), p0.release)
    intervals.append({"kind": "initial_hold", "holder": parsed_plan.initial_holder, "result": init_hold})
    if init_hold["status"] != STATUS_VALID and first_failure is None:
        first_failure = (str(init_hold["reason"]), init_hold)

    # 2. First flight [p0.release, p0.receive]
    flight_0 = run_flight(p0.receiver, p0.release, p0.receive)
    intervals.append({"kind": "flight_0", "passer": p0.passer, "receiver": p0.receiver, "result": flight_0})
    if flight_0["status"] != STATUS_VALID and first_failure is None:
        first_failure = (str(flight_0["reason"]), flight_0)

    if len(parsed_plan.passes) == 2:
        p1 = parsed_plan.passes[1]
        mid_dwell = p1.release - p0.receive
        if mid_dwell < cfg.min_dwell and first_failure is None:
            first_failure = (
                "insufficient_dwell",
                {
                    "dwell": format_rational(mid_dwell),
                    "min_dwell": format_rational(cfg.min_dwell),
                },
            )
        mid_hold = run_control(p0.receiver, p0.receive, p1.release)
        intervals.append({"kind": "mid_hold", "holder": p0.receiver, "result": mid_hold})
        if mid_hold["status"] != STATUS_VALID and first_failure is None:
            first_failure = (str(mid_hold["reason"]), mid_hold)

        flight_1 = run_flight(p1.receiver, p1.release, p1.receive)
        intervals.append({"kind": "flight_1", "passer": p1.passer, "receiver": p1.receiver, "result": flight_1})
        if flight_1["status"] != STATUS_VALID and first_failure is None:
            first_failure = (str(flight_1["reason"]), flight_1)

        final_receiver = p1.receiver
        final_receive = p1.receive
    else:
        final_receiver = p0.receiver
        final_receive = p0.receive

    final_dwell = cfg.horizon - final_receive
    if final_dwell < cfg.min_dwell and first_failure is None:
        first_failure = (
            "insufficient_final_dwell",
            {
                "final_dwell": format_rational(final_dwell),
                "min_dwell": format_rational(cfg.min_dwell),
            },
        )

    final_hold = run_control(final_receiver, final_receive, cfg.horizon)
    intervals.append({"kind": "final_hold", "holder": final_receiver, "result": final_hold})
    if final_hold["status"] != STATUS_VALID and first_failure is None:
        first_failure = (str(final_hold["reason"]), final_hold)

    evidence = {
        "plan_id": parsed_plan.plan_id,
        "world_id": world["id"],  # type: ignore[index]
        "intervals": intervals,
    }
    if first_failure is not None:
        reason, detail = first_failure
        evidence["failure_detail"] = detail
        return {"status": STATUS_INVALID, "reason": reason, "evidence": evidence}
    return {"status": STATUS_VALID, "reason": "execution_valid", "evidence": evidence}


def oracle_evaluate_execution(
    plan: object,
    world: object,
    config: object,
    *,
    require_cv_player_paths: bool = True,
    flight_check: object | None = None,
    control_check: object | None = None,
) -> dict[str, object]:
    """Reference evaluation of a single plan against a single world under RTON-toy.1."""
    cfg = parse_config(config)
    parsed_plan = parse_plan(plan, cfg)
    return _evaluate_execution_parsed(
        parsed_plan,
        world,
        cfg,
        require_cv_player_paths=require_cv_player_paths,
        flight_check=flight_check,
        control_check=control_check,
    )


def canonical_first_action_key(plan: object, config: object) -> dict[str, object]:
    """Compute the canonical first-action key dict and canonical string ID for a plan."""
    cfg = parse_config(config)
    parsed_plan = parse_plan(plan, cfg)
    return _canonical_first_action_from_parsed(parsed_plan)


def _canonical_first_action_from_parsed(parsed_plan: ParsedPlan) -> dict[str, object]:
    p0 = parsed_plan.passes[0]
    p_rel = eval_path(parsed_plan.ball_knots, p0.release)
    p_rec = eval_path(parsed_plan.ball_knots, p0.receive)
    seg_knots = canonical_affine_segment_knots(parsed_plan.ball_knots, p0.release, p0.receive)
    if len(seg_knots) == 2:
        dt = p0.receive - p0.release
        v_ball = ((p_rec[0] - p_rel[0]) / dt, (p_rec[1] - p_rel[1]) / dt)
        flight_law: dict[str, object] = {
            "single_affine": True,
            "velocity": list(format_point(v_ball)),
            "knots": [
                [format_rational(t), format_rational(x), format_rational(y)]
                for t, x, y in seg_knots
            ],
        }
    else:
        flight_law = {
            "single_affine": False,
            "velocity": None,
            "knots": [
                [format_rational(t), format_rational(x), format_rational(y)]
                for t, x, y in seg_knots
            ],
        }

    key_obj: dict[str, object] = {
        "passer": p0.passer,
        "receiver": p0.receiver,
        "release": format_rational(p0.release),
        "receive": format_rational(p0.receive),
        "release_point": list(format_point(p_rel)),
        "reception_point": list(format_point(p_rec)),
        "flight_law": flight_law,
    }
    key_id = json.dumps(key_obj, sort_keys=True, separators=(",", ":"))
    return {"key_id": key_id, "key": key_obj}


def second_terminal_coordinate(plan: object, config: object) -> tuple[str, str] | None:
    """Return canonical exact rational (x, y) of second pass reception, or None for 1-pass plans."""
    cfg = parse_config(config)
    parsed_plan = parse_plan(plan, cfg)
    return _second_terminal_coordinate_from_parsed(parsed_plan)


def _second_terminal_coordinate_from_parsed(
    parsed_plan: ParsedPlan,
) -> tuple[str, str] | None:
    if len(parsed_plan.passes) < 2:
        return None
    p1 = parsed_plan.passes[1]
    pt = eval_path(parsed_plan.ball_knots, p1.receive)
    return format_point(pt)


def _quantifier_e(statuses: Sequence[str]) -> str:
    """Existential 3-valued quantifier: VALID if any VALID, INVALID if all INVALID, else UNKNOWN."""
    if any(s == STATUS_VALID for s in statuses):
        return STATUS_VALID
    if all(s == STATUS_INVALID for s in statuses):
        return STATUS_INVALID
    return STATUS_UNKNOWN


def _quantifier_r(statuses: Sequence[str]) -> str:
    """Universal/Robust 3-valued quantifier: VALID if all VALID, INVALID if any INVALID, else UNKNOWN."""
    if all(s == STATUS_VALID for s in statuses):
        return STATUS_VALID
    if any(s == STATUS_INVALID for s in statuses):
        return STATUS_INVALID
    return STATUS_UNKNOWN


def _world_label(world: object, idx: int) -> str:
    if isinstance(world, Mapping):
        wid = world.get("id")
        if isinstance(wid, str) and wid:
            return wid
    return f"__invalid_world_{idx}"


def oracle_evaluate_network(
    plans: object,
    worlds: object,
    config: object,
    *,
    require_cv_player_paths: bool = True,
    flight_check: object | None = None,
    control_check: object | None = None,
) -> dict[str, object]:
    """Reference finite-world network evaluation with E/R quantifiers, cap, and endpoint bounds."""
    cfg = parse_config(config)
    if not isinstance(plans, (list, tuple)) or not plans:
        raise ValueError("plans must be a non-empty list or tuple")
    if not isinstance(worlds, (list, tuple)) or not worlds:
        raise ValueError("worlds must be a non-empty list or tuple")

    parsed_plans: list[ParsedPlan] = []
    seen_plan_ids: set[str] = set()
    for p in plans:
        pp = parse_plan(p, cfg)
        if pp.plan_id in seen_plan_ids:
            raise ValueError(f"duplicate plan id: {pp.plan_id!r}")
        seen_plan_ids.add(pp.plan_id)
        parsed_plans.append(pp)

    world_labels: list[str] = []
    seen_world_ids: set[str] = set()
    for idx, w in enumerate(worlds):
        label = _world_label(w, idx)
        if label in seen_world_ids:
            raise ValueError(f"duplicate world id: {label!r}")
        seen_world_ids.add(label)
        world_labels.append(label)

    pair_checks_used = 0
    capped_pairs = 0
    pair_results: dict[str, dict[str, dict[str, object]]] = {}
    per_plan: dict[str, dict[str, object]] = {}

    for pp in parsed_plans:
        pair_results[pp.plan_id] = {}
        statuses: list[str] = []
        for w_idx, world in enumerate(worlds):
            w_label = world_labels[w_idx]
            if pair_checks_used < cfg.max_pair_checks:
                res = _evaluate_execution_parsed(
                    pp,
                    world,
                    cfg,
                    require_cv_player_paths=require_cv_player_paths,
                    flight_check=flight_check,
                    control_check=control_check,
                )
                pair_checks_used += 1
            else:
                capped_pairs += 1
                res = {
                    "status": STATUS_UNKNOWN,
                    "reason": "pair_check_cap_exceeded",
                    "evidence": {
                        "plan_id": pp.plan_id,
                        "world_id": w_label,
                        "max_pair_checks": cfg.max_pair_checks,
                    },
                }
            pair_results[pp.plan_id][w_label] = res
            statuses.append(str(res["status"]))

        fa = _canonical_first_action_from_parsed(pp)
        term_coord = _second_terminal_coordinate_from_parsed(pp)
        per_plan[pp.plan_id] = {
            "plan_id": pp.plan_id,
            "first_action_key_id": fa["key_id"],
            "first_action_key": fa["key"],
            "second_terminal_coordinate": None if term_coord is None else list(term_coord),
            "E_status": _quantifier_e(statuses),
            "R_status": _quantifier_r(statuses),
            "world_statuses": {
                world_labels[i]: statuses[i] for i in range(len(world_labels))
            },
        }

    # Aggregate endpoint bounds per canonical first-action key (deduplicated by exact rational coord).
    groups: dict[str, dict[str, object]] = {}
    for pp in parsed_plans:
        p_entry = per_plan[pp.plan_id]
        key_id = str(p_entry["first_action_key_id"])
        if key_id not in groups:
            groups[key_id] = {
                "key_id": key_id,
                "key": p_entry["first_action_key"],
                "plan_ids": [],
                "single_pass_plan_ids": [],
                "_e_cert": set(),
                "_e_non_excl": set(),
                "_r_cert": set(),
                "_r_non_excl": set(),
                "_world_cert": {wl: set() for wl in world_labels},
                "_world_non_excl": {wl: set() for wl in world_labels},
            }
        grp = groups[key_id]
        grp["plan_ids"].append(pp.plan_id)  # type: ignore[union-attr]

        term_coord = _second_terminal_coordinate_from_parsed(pp)
        if term_coord is None:
            grp["single_pass_plan_ids"].append(pp.plan_id)  # type: ignore[union-attr]
            continue

        e_st = str(p_entry["E_status"])
        r_st = str(p_entry["R_status"])
        if e_st == STATUS_VALID:
            grp["_e_cert"].add(term_coord)  # type: ignore[union-attr]
        if e_st != STATUS_INVALID:
            grp["_e_non_excl"].add(term_coord)  # type: ignore[union-attr]
        if r_st == STATUS_VALID:
            grp["_r_cert"].add(term_coord)  # type: ignore[union-attr]
        if r_st != STATUS_INVALID:
            grp["_r_non_excl"].add(term_coord)  # type: ignore[union-attr]

        w_statuses = p_entry["world_statuses"]
        assert isinstance(w_statuses, dict)
        for wl in world_labels:
            ws = w_statuses[wl]
            if ws == STATUS_VALID:
                grp["_world_cert"][wl].add(term_coord)  # type: ignore[index]
            if ws != STATUS_INVALID:
                grp["_world_non_excl"][wl].add(term_coord)  # type: ignore[index]

    first_action_bounds: dict[str, dict[str, object]] = {}
    for key_id in sorted(groups):
        grp = groups[key_id]
        e_cert = sorted(grp["_e_cert"])  # type: ignore[arg-type]
        e_non_excl = sorted(grp["_e_non_excl"])  # type: ignore[arg-type]
        r_cert = sorted(grp["_r_cert"])  # type: ignore[arg-type]
        r_non_excl = sorted(grp["_r_non_excl"])  # type: ignore[arg-type]
        worldwise = {
            wl: {
                "certified_in_count": len(grp["_world_cert"][wl]),  # type: ignore[index]
                "certified_in_coords": [list(c) for c in sorted(grp["_world_cert"][wl])],  # type: ignore[index]
                "non_excluded_count": len(grp["_world_non_excl"][wl]),  # type: ignore[index]
                "non_excluded_coords": [list(c) for c in sorted(grp["_world_non_excl"][wl])],  # type: ignore[index]
            }
            for wl in world_labels
        }
        first_action_bounds[key_id] = {
            "key_id": key_id,
            "key": grp["key"],
            "plan_ids": grp["plan_ids"],
            "single_pass_plan_ids": grp["single_pass_plan_ids"],
            "E_certified_in_count": len(e_cert),
            "E_certified_in_coords": [list(c) for c in e_cert],
            "E_non_excluded_count": len(e_non_excl),
            "E_non_excluded_coords": [list(c) for c in e_non_excl],
            "R_certified_in_count": len(r_cert),
            "R_certified_in_coords": [list(c) for c in r_cert],
            "R_non_excluded_count": len(r_non_excl),
            "R_non_excluded_coords": [list(c) for c in r_non_excl],
            "worldwise": worldwise,
        }

    return {
        "pair_checks_used": pair_checks_used,
        "capped_pairs": capped_pairs,
        "max_pair_checks": cfg.max_pair_checks,
        "world_ids": world_labels,
        "per_plan": per_plan,
        "pair_results": pair_results,
        "first_action_bounds": first_action_bounds,
    }


def _combine_independent_edge_statuses(edge_statuses: Sequence[str]) -> str:
    """Combine independent per-edge quantifier statuses (conjunction over edges)."""
    if any(s == STATUS_INVALID for s in edge_statuses):
        return STATUS_INVALID
    if all(s == STATUS_VALID for s in edge_statuses):
        return STATUS_VALID
    return STATUS_UNKNOWN


def oracle_evaluate_independent_edges(
    plans: object,
    worlds: object,
    config: object,
    *,
    require_cv_player_paths: bool = True,
) -> dict[str, object]:
    """Independent-edge comparison dropping shared-world conjunction while keeping exact dynamics.

    For a 2-pass plan, Edge 0 covers [0, p0.receive] (initial hold + flight 0) and Edge 1
    covers [p0.receive, H] (mid hold/dwell + flight 1 + final hold). Each edge is quantified
    across worlds independently, demonstrating the false-positive gap vs coupled single-world
    evaluation when no single world satisfies both edges simultaneously.
    """
    cfg = parse_config(config)
    if not isinstance(plans, (list, tuple)) or not plans:
        raise ValueError("plans must be a non-empty list or tuple")
    if not isinstance(worlds, (list, tuple)) or not worlds:
        raise ValueError("worlds must be a non-empty list or tuple")

    parsed_plans = [parse_plan(p, cfg) for p in plans]
    per_plan: dict[str, dict[str, object]] = {}

    for pp in parsed_plans:
        p0 = pp.passes[0]
        edge0_world_statuses: list[str] = []
        edge1_world_statuses: list[str] = []

        for world in worlds:
            player_paths, unknown_res = _validate_and_parse_world(
                world, cfg, require_cv_player_paths=require_cv_player_paths
            )
            if unknown_res is not None:
                edge0_world_statuses.append(STATUS_UNKNOWN)
                if len(pp.passes) == 2:
                    edge1_world_statuses.append(STATUS_UNKNOWN)
                continue

            assert player_paths is not None
            active_team = cfg.roster[pp.initial_holder]
            opponents = {
                pid: knots
                for pid, knots in player_paths.items()
                if cfg.roster[pid] != active_team
            }

            # Edge 0: [0, p0.receive] (or [0, H] if 1 pass)
            e0_ok = True
            if p0.passer != pp.initial_holder:
                e0_ok = False
            elif cfg.roster[p0.passer] != active_team or cfg.roster[p0.receiver] != active_team:
                e0_ok = False
            else:
                ih = _check_control_parsed(
                    pp.ball_knots,
                    player_paths[pp.initial_holder],
                    opponents,
                    Fraction(0),
                    p0.release,
                    cfg.contact_radius,
                )
                f0 = _check_flight_parsed(
                    pp.ball_knots,
                    player_paths[p0.receiver],
                    opponents,
                    p0.release,
                    p0.receive,
                    cfg.contact_radius,
                    cfg.capture_speed_limit,
                )
                e0_ok = ih["status"] == STATUS_VALID and f0["status"] == STATUS_VALID
                if len(pp.passes) == 1:
                    if cfg.horizon - p0.receive < cfg.min_dwell:
                        e0_ok = False
                    else:
                        fh = _check_control_parsed(
                            pp.ball_knots,
                            player_paths[p0.receiver],
                            opponents,
                            p0.receive,
                            cfg.horizon,
                            cfg.contact_radius,
                        )
                        e0_ok = e0_ok and fh["status"] == STATUS_VALID
            edge0_world_statuses.append(STATUS_VALID if e0_ok else STATUS_INVALID)

            if len(pp.passes) == 2:
                p1 = pp.passes[1]
                e1_ok = True
                if cfg.roster[p1.passer] != active_team or cfg.roster[p1.receiver] != active_team:
                    e1_ok = False
                elif p1.release - p0.receive < cfg.min_dwell or cfg.horizon - p1.receive < cfg.min_dwell:
                    e1_ok = False
                else:
                    mh = _check_control_parsed(
                        pp.ball_knots,
                        player_paths[p0.receiver],
                        opponents,
                        p0.receive,
                        p1.release,
                        cfg.contact_radius,
                    )
                    f1 = _check_flight_parsed(
                        pp.ball_knots,
                        player_paths[p1.receiver],
                        opponents,
                        p1.release,
                        p1.receive,
                        cfg.contact_radius,
                        cfg.capture_speed_limit,
                    )
                    fh = _check_control_parsed(
                        pp.ball_knots,
                        player_paths[p1.receiver],
                        opponents,
                        p1.receive,
                        cfg.horizon,
                        cfg.contact_radius,
                    )
                    e1_ok = (
                        mh["status"] == STATUS_VALID
                        and f1["status"] == STATUS_VALID
                        and fh["status"] == STATUS_VALID
                    )
                edge1_world_statuses.append(STATUS_VALID if e1_ok else STATUS_INVALID)

        if len(pp.passes) == 1:
            e_ind = _quantifier_e(edge0_world_statuses)
            r_ind = _quantifier_r(edge0_world_statuses)
        else:
            e_ind = _combine_independent_edge_statuses(
                [_quantifier_e(edge0_world_statuses), _quantifier_e(edge1_world_statuses)]
            )
            r_ind = _combine_independent_edge_statuses(
                [_quantifier_r(edge0_world_statuses), _quantifier_r(edge1_world_statuses)]
            )

        per_plan[pp.plan_id] = {
            "plan_id": pp.plan_id,
            "E_independent_edge": e_ind,
            "R_independent_edge": r_ind,
            "edge0_world_statuses": edge0_world_statuses,
            "edge1_world_statuses": edge1_world_statuses if len(pp.passes) == 2 else None,
        }

    return {"per_plan": per_plan}
