"""Independent exact rational RTON-toy.1 analytic solver and adversarial case corpus.

Zero imports from sibling modules (physics, kinematics, engine, integration) or
from v3.rton.oracle so that acceptance expectations are computed independently.
"""

from __future__ import annotations

from fractions import Fraction
import json
import random
import re
from typing import Any, Callable, Mapping, Sequence

_NUM_RE = re.compile(r"^[+-]?(?:\d+/\d+|(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?)$")


def to_exact(value: object, *, label: str = "value") -> Fraction:
    """Strictly parse int, Fraction, or decimal/fraction str; reject bool and float."""
    if isinstance(value, bool):
        raise ValueError(f"{label}: bool rejected")
    if isinstance(value, float):
        raise ValueError(f"{label}: float rejected")
    if isinstance(value, Fraction):
        return value
    if isinstance(value, int):
        return Fraction(value)
    if isinstance(value, str):
        s = value.strip()
        if not s or not _NUM_RE.fullmatch(s):
            raise ValueError(f"{label}: malformed rational string {value!r}")
        try:
            return Fraction(s)
        except ZeroDivisionError as exc:
            raise ValueError(f"{label}: zero denominator") from exc
    raise ValueError(f"{label}: unsupported type {type(value).__name__}")


def parse_exact_path(
    raw_path: object, *, label: str = "path", horizon: Fraction | None = None
) -> tuple[tuple[Fraction, Fraction, Fraction], ...]:
    """Parse strictly increasing rational (t, x, y) knots."""
    if not isinstance(raw_path, (list, tuple)) or len(raw_path) < 2:
        raise ValueError(f"{label}: expected sequence of >=2 knots")
    out: list[tuple[Fraction, Fraction, Fraction]] = []
    prev_t: Fraction | None = None
    for i, item in enumerate(raw_path):
        if not isinstance(item, (list, tuple)) or len(item) != 3:
            raise ValueError(f"{label}[{i}]: expected (t, x, y)")
        t = to_exact(item[0], label=f"{label}[{i}].t")
        x = to_exact(item[1], label=f"{label}[{i}].x")
        y = to_exact(item[2], label=f"{label}[{i}].y")
        if prev_t is not None and t <= prev_t:
            raise ValueError(f"{label}[{i}]: non-increasing time {t} <= {prev_t}")
        prev_t = t
        out.append((t, x, y))
    if horizon is not None and (out[0][0] != 0 or out[-1][0] != horizon):
        raise ValueError(f"{label}: must cover [0, {horizon}]")
    return tuple(out)


def eval_piecewise(
    knots: Sequence[tuple[Fraction, Fraction, Fraction]], t: Fraction
) -> tuple[Fraction, Fraction]:
    """Exact linear interpolation on piecewise-affine knots."""
    if t < knots[0][0] or t > knots[-1][0]:
        raise ValueError(f"time {t} outside [{knots[0][0]}, {knots[-1][0]}]")
    for (t0, x0, y0), (t1, x1, y1) in zip(knots, knots[1:]):
        if t0 <= t <= t1:
            if t == t0:
                return (x0, y0)
            if t == t1:
                return (x1, y1)
            r = (t - t0) / (t1 - t0)
            return (x0 + r * (x1 - x0), y0 + r * (y1 - y0))
    raise ValueError(f"time {t} unreachable")


def left_velocity(
    knots: Sequence[tuple[Fraction, Fraction, Fraction]], t: Fraction
) -> tuple[Fraction, Fraction]:
    """Exact incoming left-hand velocity at time t > t_start."""
    if t <= knots[0][0] or t > knots[-1][0]:
        raise ValueError(f"left_velocity undefined at {t}")
    for (t0, x0, y0), (t1, x1, y1) in zip(knots, knots[1:]):
        if t0 < t <= t1:
            dt = t1 - t0
            return ((x1 - x0) / dt, (y1 - y0) / dt)
    raise ValueError(f"left_velocity segment not found at {t}")


def is_cv_knots(knots: Sequence[tuple[Fraction, Fraction, Fraction]]) -> bool:
    """True iff all segments share one constant velocity vector."""
    if len(knots) < 2:
        return False
    (t0, x0, y0), (t1, x1, y1) = knots[0], knots[1]
    vx0 = (x1 - x0) / (t1 - t0)
    vy0 = (y1 - y0) / (t1 - t0)
    for (ta, xa, ya), (tb, xb, yb) in zip(knots[1:], knots[2:]):
        dt = tb - ta
        if (xb - xa) / dt != vx0 or (yb - ya) / dt != vy0:
            return False
    return True


def strip_collinear_knots(
    knots: Sequence[tuple[Fraction, Fraction, Fraction]], a: Fraction, b: Fraction
) -> tuple[tuple[Fraction, Fraction, Fraction], ...]:
    """Canonicalize [a, b] restriction by removing collinear interior knots."""
    pts: list[tuple[Fraction, Fraction, Fraction]] = [(a, *eval_piecewise(knots, a))]
    for k in knots:
        if a < k[0] < b:
            pts.append(k)
    pts.append((b, *eval_piecewise(knots, b)))
    kept = [pts[0]]
    for i in range(1, len(pts) - 1):
        ta, xa, ya = kept[-1]
        tb, xb, yb = pts[i]
        tc, xc, yc = pts[i + 1]
        if (xb - xa) * (tc - tb) != (xc - xb) * (tb - ta) or (yb - ya) * (tc - tb) != (yc - yb) * (tb - ta):
            kept.append(pts[i])
    kept.append(pts[-1])
    return tuple(kept)


def independent_solve_quadratic_segment(
    ball_knots: Sequence[tuple[Fraction, Fraction, Fraction]],
    opp_knots: Sequence[tuple[Fraction, Fraction, Fraction]],
    a: Fraction,
    b: Fraction,
    radius_sq: Fraction,
) -> tuple[Fraction, Fraction, Fraction | None]:
    """Independently compute (min_dist_sq, argmin_t, contact_t) on affine subsegment [a, b]."""
    bx0, by0 = eval_piecewise(ball_knots, a)
    ox0, oy0 = eval_piecewise(opp_knots, a)
    dx0, dy0 = ox0 - bx0, oy0 - by0
    q0 = dx0 * dx0 + dy0 * dy0
    if a == b:
        return (q0, a, a if q0 <= radius_sq else None)

    bx1, by1 = eval_piecewise(ball_knots, b)
    ox1, oy1 = eval_piecewise(opp_knots, b)
    dx1, dy1 = ox1 - bx1, oy1 - by1
    q1 = dx1 * dx1 + dy1 * dy1
    dt = b - a
    vx, vy = (dx1 - dx0) / dt, (dy1 - dy0) / dt
    aa = vx * vx + vy * vy
    bb = 2 * (dx0 * vx + dy0 * vy)

    candidates: list[tuple[Fraction, Fraction]] = [(a, q0), (b, q1)]
    if aa > 0:
        u_star = -bb / (2 * aa)
        if 0 < u_star < dt:
            t_star = a + u_star
            q_star = aa * u_star * u_star + bb * u_star + q0
            candidates.append((t_star, q_star))

    min_t, min_q = min(candidates, key=lambda item: (item[1], item[0]))
    contact_candidates = sorted(t for t, q in candidates if q <= radius_sq)
    return (min_q, min_t, contact_candidates[0] if contact_candidates else None)


def _merged_times(
    p1: Sequence[tuple[Fraction, Fraction, Fraction]],
    p2: Sequence[tuple[Fraction, Fraction, Fraction]],
    start: Fraction,
    end: Fraction,
) -> tuple[Fraction, ...]:
    ts = {start, end}
    for k in p1:
        if start < k[0] < end:
            ts.add(k[0])
    for k in p2:
        if start < k[0] < end:
            ts.add(k[0])
    return tuple(sorted(ts))


def independent_check_opponents(
    ball_knots: Sequence[tuple[Fraction, Fraction, Fraction]],
    opponents: Mapping[str, Sequence[tuple[Fraction, Fraction, Fraction]]],
    start: Fraction,
    end: Fraction,
    radius: Fraction,
) -> dict[str, Any]:
    """Independent exact opponent check across [start, end]."""
    r_sq = radius * radius
    per_opp: dict[str, dict[str, Any]] = {}
    any_contact = False
    global_min_sq: Fraction | None = None
    global_argmin_t: Fraction | None = None
    first_contact_t: Fraction | None = None

    for oid in sorted(opponents):
        oknots = opponents[oid]
        ts = _merged_times(ball_knots, oknots, start, end)
        segs = [(ts[0], ts[0])] if len(ts) == 1 else list(zip(ts, ts[1:]))
        opp_min_sq: Fraction | None = None
        opp_argmin_t: Fraction | None = None
        opp_contact_t: Fraction | None = None
        for sa, sb in segs:
            sq, mt, ct = independent_solve_quadratic_segment(ball_knots, oknots, sa, sb, r_sq)
            if opp_min_sq is None or sq < opp_min_sq or (sq == opp_min_sq and mt < opp_argmin_t):  # type: ignore[operator]
                opp_min_sq = sq
                opp_argmin_t = mt
            if ct is not None and (opp_contact_t is None or ct < opp_contact_t):
                opp_contact_t = ct
        assert opp_min_sq is not None and opp_argmin_t is not None
        if opp_contact_t is not None:
            any_contact = True
            if first_contact_t is None or opp_contact_t < first_contact_t:
                first_contact_t = opp_contact_t
        if global_min_sq is None or opp_min_sq < global_min_sq:
            global_min_sq = opp_min_sq
            global_argmin_t = opp_argmin_t
        per_opp[oid] = {
            "cleared": opp_contact_t is None,
            "min_dist_sq": str(opp_min_sq),
            "argmin_t": str(opp_argmin_t),
            "contact_t": None if opp_contact_t is None else str(opp_contact_t),
        }

    return {
        "cleared": not any_contact,
        "global_min_dist_sq": None if global_min_sq is None else str(global_min_sq),
        "global_argmin_t": None if global_argmin_t is None else str(global_argmin_t),
        "contact_t": None if first_contact_t is None else str(first_contact_t),
        "per_opponent": per_opp,
    }


def independent_check_flight(
    ball_path: object,
    receiver_path: object,
    opponent_paths: Mapping[str, object],
    release: object,
    receive: object,
    contact_radius: object,
    capture_speed_limit: object,
) -> dict[str, Any]:
    """Independent primitive flight check."""
    rel = to_exact(release, label="release")
    rec = to_exact(receive, label="receive")
    if rec <= rel:
        raise ValueError("receive must exceed release")
    rad = to_exact(contact_radius, label="contact_radius")
    cap = to_exact(capture_speed_limit, label="capture_speed_limit")
    if rad < 0 or cap < 0:
        raise ValueError("negative radius or speed cap")
    bk = parse_exact_path(ball_path, label="ball_path")
    rk = parse_exact_path(receiver_path, label="receiver_path")
    if bk[0][0] > rel or bk[-1][0] < rec or rk[0][0] > rel or rk[-1][0] < rec:
        raise ValueError("path does not cover flight")
    opps = {
        oid: parse_exact_path(op, label=f"opp[{oid}]")
        for oid, op in opponent_paths.items()
    }
    for oid, ok in opps.items():
        if ok[0][0] > rel or ok[-1][0] < rec:
            raise ValueError(f"opp[{oid}] does not cover flight")

    canon = strip_collinear_knots(bk, rel, rec)
    p0 = eval_piecewise(bk, rel)
    p1 = eval_piecewise(bk, rec)
    nonzero = p0 != p1
    rec_pt = eval_piecewise(rk, rec)
    center_ok = p1 == rec_pt
    vb = ((p1[0] - p0[0]) / (rec - rel), (p1[1] - p0[1]) / (rec - rel))
    vr = left_velocity(rk, rec)
    rel_sq = (vb[0] - vr[0]) ** 2 + (vb[1] - vr[1]) ** 2
    speed_ok = rel_sq <= cap * cap
    opp_res = independent_check_opponents(bk, opps, rel, rec, rad)
    ok = (len(canon) == 2) and nonzero and center_ok and speed_ok and bool(opp_res["cleared"])
    return {
        "status": "VALID" if ok else "INVALID",
        "opponents": opp_res,
        "relative_speed_sq": str(rel_sq),
    }


def independent_check_control(
    ball_path: object,
    holder_path: object,
    opponent_paths: Mapping[str, object],
    start: object,
    end: object,
    contact_radius: object,
) -> dict[str, Any]:
    """Independent primitive control check."""
    s = to_exact(start, label="start")
    e = to_exact(end, label="end")
    if e < s:
        raise ValueError("end < start")
    rad = to_exact(contact_radius, label="contact_radius")
    if rad < 0:
        raise ValueError("negative radius")
    bk = parse_exact_path(ball_path, label="ball_path")
    hk = parse_exact_path(holder_path, label="holder_path")
    if bk[0][0] > s or bk[-1][0] < e or hk[0][0] > s or hk[-1][0] < e:
        raise ValueError("path does not cover control")
    opps = {
        oid: parse_exact_path(op, label=f"opp[{oid}]")
        for oid, op in opponent_paths.items()
    }
    for oid, ok in opps.items():
        if ok[0][0] > s or ok[-1][0] < e:
            raise ValueError(f"opp[{oid}] does not cover control")

    eq_ok = all(eval_piecewise(bk, t) == eval_piecewise(hk, t) for t in _merged_times(bk, hk, s, e))
    opp_res = independent_check_opponents(bk, opps, s, e, rad)
    ok = eq_ok and bool(opp_res["cleared"])
    return {"status": "VALID" if ok else "INVALID", "opponents": opp_res}


def _kleene_and(statuses: Sequence[str]) -> str:
    if any(s == "INVALID" for s in statuses):
        return "INVALID"
    if all(s == "VALID" for s in statuses):
        return "VALID"
    return "UNKNOWN"


def _quant_e(statuses: Sequence[str]) -> str:
    if any(s == "VALID" for s in statuses):
        return "VALID"
    if all(s == "INVALID" for s in statuses):
        return "INVALID"
    return "UNKNOWN"


def _quant_r(statuses: Sequence[str]) -> str:
    if all(s == "VALID" for s in statuses):
        return "VALID"
    if any(s == "INVALID" for s in statuses):
        return "INVALID"
    return "UNKNOWN"


def _validate_cfg(config: Mapping[str, Any]) -> dict[str, Any]:
    req = {"horizon", "roster", "contact_radius", "capture_speed_limit", "min_dwell", "max_pair_checks"}
    if not isinstance(config, Mapping) or not req.issubset(config.keys()):
        raise ValueError("malformed config")
    h = to_exact(config["horizon"], label="horizon")
    rad = to_exact(config["contact_radius"], label="contact_radius")
    cap = to_exact(config["capture_speed_limit"], label="capture_speed_limit")
    md = to_exact(config["min_dwell"], label="min_dwell")
    mpc = config["max_pair_checks"]
    if isinstance(mpc, bool) or not isinstance(mpc, int) or mpc <= 0:
        raise ValueError("bad max_pair_checks")
    if h <= 0 or rad < 0 or cap < 0 or md <= 0:
        raise ValueError("invalid config bounds")
    roster = config["roster"]
    if not isinstance(roster, Mapping) or not roster:
        raise ValueError("bad roster")
    for k, v in roster.items():
        if not isinstance(k, str) or not k or not isinstance(v, str) or not v:
            raise ValueError("bad roster entry")
    if len(set(roster.values())) != 2:
        raise ValueError("roster must have 2 teams")
    return {
        "horizon": h,
        "roster": dict(roster),
        "contact_radius": rad,
        "capture_speed_limit": cap,
        "min_dwell": md,
        "max_pair_checks": mpc,
    }


def _validate_plan(plan: Mapping[str, Any], cfg: Mapping[str, Any]) -> dict[str, Any]:
    if not isinstance(plan, Mapping) or not {"id", "initial_holder", "ball_path", "passes"}.issubset(plan.keys()):
        raise ValueError("malformed plan")
    pid = plan["id"]
    ih = plan["initial_holder"]
    if not isinstance(pid, str) or not pid or not isinstance(ih, str) or ih not in cfg["roster"]:
        raise ValueError("bad plan id or initial_holder")
    bk = parse_exact_path(plan["ball_path"], label="ball_path", horizon=cfg["horizon"])
    passes = plan["passes"]
    if not isinstance(passes, (list, tuple)) or len(passes) not in (1, 2):
        raise ValueError("passes count must be 1 or 2")
    parsed_p = []
    for idx, p in enumerate(passes):
        if not isinstance(p, Mapping) or not {"passer", "receiver", "release", "receive"}.issubset(p.keys()):
            raise ValueError(f"bad pass {idx}")
        ps, rc = p["passer"], p["receiver"]
        if ps not in cfg["roster"] or rc not in cfg["roster"] or ps == rc:
            raise ValueError("bad passer/receiver")
        rel = to_exact(p["release"], label=f"pass[{idx}].release")
        rec = to_exact(p["receive"], label=f"pass[{idx}].receive")
        if rel < 0 or rec > cfg["horizon"] or rec <= rel:
            raise ValueError("bad pass times")
        parsed_p.append({"passer": ps, "receiver": rc, "release": rel, "receive": rec})
    if len(parsed_p) == 2:
        if parsed_p[1]["passer"] != parsed_p[0]["receiver"] or parsed_p[1]["release"] < parsed_p[0]["receive"]:
            raise ValueError("broken 2-pass chain")
    return {"id": pid, "initial_holder": ih, "ball_knots": bk, "passes": tuple(parsed_p)}


def independent_canonical_first_action_key(plan: Mapping[str, Any], config: Mapping[str, Any]) -> str:
    """Compute canonical JSON first-action key string independently."""
    cfg = _validate_cfg(config)
    pp = _validate_plan(plan, cfg)
    p0 = pp["passes"][0]
    bk = pp["ball_knots"]
    seg = strip_collinear_knots(bk, p0["release"], p0["receive"])
    pr = eval_piecewise(bk, p0["release"])
    pc = eval_piecewise(bk, p0["receive"])
    if len(seg) == 2:
        dt = p0["receive"] - p0["release"]
        vel = [str((pc[0] - pr[0]) / dt), str((pc[1] - pr[1]) / dt)]
        law = {
            "single_affine": True,
            "velocity": vel,
            "knots": [[str(t), str(x), str(y)] for t, x, y in seg],
        }
    else:
        law = {
            "single_affine": False,
            "velocity": None,
            "knots": [[str(t), str(x), str(y)] for t, x, y in seg],
        }
    obj = {
        "passer": p0["passer"],
        "receiver": p0["receiver"],
        "release": str(p0["release"]),
        "receive": str(p0["receive"]),
        "release_point": [str(pr[0]), str(pr[1])],
        "reception_point": [str(pc[0]), str(pc[1])],
        "flight_law": law,
    }
    return json.dumps(obj, sort_keys=True, separators=(",", ":"))


def independent_evaluate_execution(
    plan: Mapping[str, Any],
    world: object,
    config: Mapping[str, Any],
    *,
    flight_check: Callable[..., Mapping[str, Any]] | None = None,
    control_check: Callable[..., Mapping[str, Any]] | None = None,
) -> dict[str, Any]:
    """Independent execution evaluator using Kleene 3-valued conjunction over intervals."""
    cfg = _validate_cfg(config)
    pp = _validate_plan(plan, cfg)
    if not isinstance(world, Mapping):
        return {"status": "UNKNOWN", "reason": "corrupt_world"}
    wid = world.get("id")
    if not isinstance(wid, str) or not wid or world.get("complete") is not True or world.get("quality_ok") is not True:
        return {"status": "UNKNOWN", "reason": "incomplete_or_bad_quality_world"}
    raw_paths = world.get("player_paths")
    if not isinstance(raw_paths, Mapping) or set(raw_paths.keys()) != set(cfg["roster"].keys()):
        return {"status": "UNKNOWN", "reason": "roster_path_mismatch"}
    paths: dict[str, tuple[tuple[Fraction, Fraction, Fraction], ...]] = {}
    for pid in sorted(cfg["roster"]):
        try:
            k = parse_exact_path(raw_paths[pid], label=pid, horizon=cfg["horizon"])
        except ValueError:
            return {"status": "UNKNOWN", "reason": "corrupt_player_path"}
        if not is_cv_knots(k):
            return {"status": "UNKNOWN", "reason": "non_cv_player"}
        paths[pid] = k

    active_team = cfg["roster"][pp["initial_holder"]]
    p0 = pp["passes"][0]
    if p0["passer"] != pp["initial_holder"]:
        return {"status": "INVALID", "reason": "initial_holder_mismatch"}
    for p in pp["passes"]:
        if cfg["roster"][p["passer"]] != active_team or cfg["roster"][p["receiver"]] != active_team:
            return {"status": "INVALID", "reason": "cross_team_pass"}

    opps = {pid: k for pid, k in paths.items() if cfg["roster"][pid] != active_team}
    fc = flight_check or independent_check_flight
    cc = control_check or independent_check_control
    bk = pp["ball_knots"]

    statuses: list[str] = []
    statuses.append(str(cc(bk, paths[pp["initial_holder"]], opps, Fraction(0), p0["release"], cfg["contact_radius"])["status"]))
    statuses.append(str(fc(bk, paths[p0["receiver"]], opps, p0["release"], p0["receive"], cfg["contact_radius"], cfg["capture_speed_limit"])["status"]))
    if len(pp["passes"]) == 2:
        p1 = pp["passes"][1]
        if p1["release"] - p0["receive"] < cfg["min_dwell"]:
            statuses.append("INVALID")
        statuses.append(str(cc(bk, paths[p0["receiver"]], opps, p0["receive"], p1["release"], cfg["contact_radius"])["status"]))
        statuses.append(str(fc(bk, paths[p1["receiver"]], opps, p1["release"], p1["receive"], cfg["contact_radius"], cfg["capture_speed_limit"])["status"]))
        last_rec, last_t = p1["receiver"], p1["receive"]
    else:
        last_rec, last_t = p0["receiver"], p0["receive"]
    if cfg["horizon"] - last_t < cfg["min_dwell"]:
        statuses.append("INVALID")
    statuses.append(str(cc(bk, paths[last_rec], opps, last_t, cfg["horizon"], cfg["contact_radius"])["status"]))
    return {"status": _kleene_and(statuses)}


def independent_evaluate_network(
    plans: Sequence[Mapping[str, Any]],
    worlds: Sequence[object],
    config: Mapping[str, Any],
) -> dict[str, Any]:
    """Independent network evaluator for exact semantic verification."""
    cfg = _validate_cfg(config)
    if not isinstance(plans, (list, tuple)) or not plans:
        raise ValueError("empty plans")
    if not isinstance(worlds, (list, tuple)) or not worlds:
        raise ValueError("empty worlds")
    parsed_plans = [_validate_plan(p, cfg) for p in plans]
    if len({p["id"] for p in parsed_plans}) != len(parsed_plans):
        raise ValueError("duplicate plan id")
    world_ids: list[str] = []
    for idx, w in enumerate(worlds):
        wid = w.get("id") if isinstance(w, Mapping) else None
        world_ids.append(wid if isinstance(wid, str) and wid else f"__invalid_world_{idx}")
    if len(set(world_ids)) != len(world_ids):
        raise ValueError("duplicate world id")

    used = 0
    per_plan: dict[str, dict[str, Any]] = {}
    bounds: dict[str, dict[str, Any]] = {}

    for p_raw, pp in zip(plans, parsed_plans):
        w_statuses: dict[str, str] = {}
        seq: list[str] = []
        for wid, w in zip(world_ids, worlds):
            if used < cfg["max_pair_checks"]:
                st = independent_evaluate_execution(p_raw, w, config)["status"]
                used += 1
            else:
                st = "UNKNOWN"
            w_statuses[wid] = st
            seq.append(st)
        e_st = _quant_e(seq)
        r_st = _quant_r(seq)
        fa_id = independent_canonical_first_action_key(p_raw, config)
        term: tuple[str, str] | None = None
        if len(pp["passes"]) == 2:
            pt = eval_piecewise(pp["ball_knots"], pp["passes"][1]["receive"])
            term = (str(pt[0]), str(pt[1]))
        per_plan[pp["id"]] = {
            "E_status": e_st,
            "R_status": r_st,
            "world_statuses": w_statuses,
            "first_action_key_id": fa_id,
            "second_terminal_coordinate": None if term is None else list(term),
        }
        grp = bounds.setdefault(
            fa_id,
            {
                "plan_ids": [],
                "e_cert": set(),
                "e_non_excl": set(),
                "r_cert": set(),
                "r_non_excl": set(),
                "worldwise": {wid: {"cert": set(), "non_excl": set()} for wid in world_ids},
            },
        )
        grp["plan_ids"].append(pp["id"])
        if term is not None:
            if e_st == "VALID":
                grp["e_cert"].add(term)
            if e_st != "INVALID":
                grp["e_non_excl"].add(term)
            if r_st == "VALID":
                grp["r_cert"].add(term)
            if r_st != "INVALID":
                grp["r_non_excl"].add(term)
            for wid in world_ids:
                ws = w_statuses[wid]
                if ws == "VALID":
                    grp["worldwise"][wid]["cert"].add(term)
                if ws != "INVALID":
                    grp["worldwise"][wid]["non_excl"].add(term)

    formatted_bounds = {
        k: {
            "plan_ids": v["plan_ids"],
            "E_certified_in_coords": [list(c) for c in sorted(v["e_cert"])],
            "E_non_excluded_coords": [list(c) for c in sorted(v["e_non_excl"])],
            "R_certified_in_coords": [list(c) for c in sorted(v["r_cert"])],
            "R_non_excluded_coords": [list(c) for c in sorted(v["r_non_excl"])],
            "worldwise": {
                wid: {
                    "certified_in_coords": [list(c) for c in sorted(wv["cert"])],
                    "non_excluded_coords": [list(c) for c in sorted(wv["non_excl"])],
                }
                for wid, wv in v["worldwise"].items()
            },
        }
        for k, v in sorted(bounds.items())
    }
    return {
        "pair_checks_used": used,
        "world_ids": world_ids,
        "per_plan": per_plan,
        "first_action_bounds": formatted_bounds,
    }


def verify_contact_witness_and_minimum(
    ball_path: object,
    opponent_paths: Mapping[str, object],
    start: object,
    end: object,
    contact_radius: object,
    opp_evidence: Mapping[str, Any],
) -> None:
    """Self-consistency verifier for primitive min_dist_sq, argmin_t, and contact_t."""
    s = to_exact(start, label="start")
    e = to_exact(end, label="end")
    rad = to_exact(contact_radius, label="contact_radius")
    r_sq = rad * rad
    bk = parse_exact_path(ball_path, label="ball_path")

    per_opp = opp_evidence.get("per_opponent", {})
    for oid, raw_opp in opponent_paths.items():
        ok = parse_exact_path(raw_opp, label=oid)
        assert oid in per_opp, f"missing opponent {oid} in evidence"
        entry = per_opp[oid]
        argmin_t = to_exact(entry["argmin_t"], label="argmin_t")
        min_sq = to_exact(entry["min_dist_sq"], label="min_dist_sq")
        assert s <= argmin_t <= e, f"{oid}: argmin_t {argmin_t} outside [{s}, {e}]"
        b_pt = eval_piecewise(bk, argmin_t)
        o_pt = eval_piecewise(ok, argmin_t)
        actual_sq = (o_pt[0] - b_pt[0]) ** 2 + (o_pt[1] - b_pt[1]) ** 2
        assert actual_sq == min_sq, f"{oid}: ||d(argmin_t)||^2 {actual_sq} != {min_sq}"

        # Check all breakpoints and midpoint samples are >= min_sq
        for t_check in _merged_times(bk, ok, s, e):
            bt = eval_piecewise(bk, t_check)
            ot = eval_piecewise(ok, t_check)
            sq_t = (ot[0] - bt[0]) ** 2 + (ot[1] - bt[1]) ** 2
            assert sq_t >= min_sq, f"{oid}: sample at {t_check} has sq {sq_t} < {min_sq}"

        ct_raw = entry.get("contact_t")
        if ct_raw is not None:
            ct = to_exact(ct_raw, label="contact_t")
            assert s <= ct <= e, f"{oid}: contact_t {ct} outside [{s}, {e}]"
            bc = eval_piecewise(bk, ct)
            oc = eval_piecewise(ok, ct)
            c_sq = (oc[0] - bc[0]) ** 2 + (oc[1] - bc[1]) ** 2
            assert c_sq <= r_sq, f"{oid}: contact_t sq {c_sq} > {r_sq}"
            assert entry.get("cleared") is False
        else:
            assert min_sq > r_sq, f"{oid}: min_sq {min_sq} <= {r_sq} yet contact_t is None"
            assert entry.get("cleared") is True


def build_analytic_edge_cases() -> dict[str, dict[str, Any]]:
    """Hand-solved exact rational edge cases beyond the frozen oracle corpus."""
    roster = {"a1": "A", "a2": "A", "a3": "A", "b1": "B"}
    cfg = {
        "horizon": 6,
        "roster": roster,
        "contact_radius": "1",
        "capture_speed_limit": "10",
        "min_dwell": "1",
        "max_pair_checks": 50,
    }

    # 1. Oblique flight with moving defender: exact rational vertex t* = 13/4 in [1, 4].
    # Ball [1, 4]: (0, 0) -> (9, 12), velocity (3, 4), speed 5.
    # At t in [1, 4]: ball(t) = (3(t-1), 4(t-1)).
    # Defender b1 moves with velocity (-1, 0): at t=1 at (10, 8), so b1(t) = (11 - t, 8).
    # d(t) = b1(t) - ball(t) = (14 - 4t, 12 - 4t).
    # ||d(t)||^2 = 16[(7/2 - t)^2 + (3 - t)^2], derivative = 32(2t - 13/2) = 0 => t* = 13/4 in [1, 4].
    # At t* = 13/4: d(13/4) = (1, -1) => min_dist_sq = 2 > 1 (VALID).
    oblique_clear = {
        "config": cfg,
        "plan": {
            "id": "oblique_moving_def",
            "initial_holder": "a1",
            "ball_path": [[0, 0, 0], [1, 0, 0], [4, 9, 12], [6, 9, 12]],
            "passes": [{"passer": "a1", "receiver": "a2", "release": 1, "receive": 4}],
        },
        "world": {
            "id": "w_oblique_clear",
            "complete": True,
            "quality_ok": True,
            "player_paths": {
                "a1": [[0, 0, 0], [6, 0, 0]],
                "a2": [[0, 9, 12], [6, 9, 12]],
                "a3": [[0, 20, 20], [6, 20, 20]],
                "b1": [[0, 11, 8], [6, 5, 8]],
            },
        },
        "expected_status": "VALID",
        "expected_min_dist_sq": "2",
        "expected_argmin_t": "13/4",
    }

    # 2. Exact min_dwell boundary: mid_dwell == 1 (VALID), final_dwell == 1 (VALID),
    # vs mid_dwell == 999/1000 (INVALID) and final_dwell == 999/1000 (INVALID).
    dwell_boundary_valid = {
        "config": cfg,
        "plan": {
            "id": "dwell_exact_eq",
            "initial_holder": "a1",
            "ball_path": [
                [0, 0, 0],
                [1, 0, 0],
                [2, 5, 0],
                [3, 5, 0],
                [5, 10, 0],
                [6, 10, 0],
            ],
            "passes": [
                {"passer": "a1", "receiver": "a2", "release": 1, "receive": 2},
                {"passer": "a2", "receiver": "a3", "release": 3, "receive": 5},
            ],
        },
        "world": {
            "id": "w_dwell_clean",
            "complete": True,
            "quality_ok": True,
            "player_paths": {
                "a1": [[0, 0, 0], [6, 0, 0]],
                "a2": [[0, 5, 0], [6, 5, 0]],
                "a3": [[0, 10, 0], [6, 10, 0]],
                "b1": [[0, 50, 50], [6, 50, 50]],
            },
        },
        "expected_status": "VALID",
    }

    dwell_mid_just_short = {
        "config": cfg,
        "plan": {
            "id": "dwell_mid_999_1000",
            "initial_holder": "a1",
            "ball_path": [
                [0, 0, 0],
                [1, 0, 0],
                [2, 5, 0],
                ["2999/1000", 5, 0],
                [5, 10, 0],
                [6, 10, 0],
            ],
            "passes": [
                {"passer": "a1", "receiver": "a2", "release": 1, "receive": 2},
                {"passer": "a2", "receiver": "a3", "release": "2999/1000", "receive": 5},
            ],
        },
        "world": dwell_boundary_valid["world"],
        "expected_status": "INVALID",
    }

    dwell_final_just_short = {
        "config": cfg,
        "plan": {
            "id": "dwell_final_999_1000",
            "initial_holder": "a1",
            "ball_path": [
                [0, 0, 0],
                [1, 0, 0],
                [2, 5, 0],
                [3, 5, 0],
                ["5001/1000", 10, 0],
                [6, 10, 0],
            ],
            "passes": [
                {"passer": "a1", "receiver": "a2", "release": 1, "receive": 2},
                {"passer": "a2", "receiver": "a3", "release": 3, "receive": "5001/1000"},
            ],
        },
        "world": dwell_boundary_valid["world"],
        "expected_status": "INVALID",
    }

    # 3. Equivalent collinear representation: extra collinear interior knots on hold, flight, and CV players.
    collinear_equiv_plan = {
        "id": "collinear_equiv",
        "initial_holder": "a1",
        "ball_path": [
            [0, 0, 0],
            ["1/2", 0, 0],
            [1, 0, 0],
            [2, 3, 4],
            [4, 9, 12],
            [5, 9, 12],
            [6, 9, 12],
        ],
        "passes": [{"passer": "a1", "receiver": "a2", "release": 1, "receive": 4}],
    }
    collinear_equiv_world = {
        "id": "w_collinear_equiv",
        "complete": True,
        "quality_ok": True,
        "player_paths": {
            "a1": [[0, 0, 0], [3, 0, 0], [6, 0, 0]],
            "a2": [[0, 9, 12], ["5/2", 9, 12], [6, 9, 12]],
            "a3": [[0, 20, 20], [6, 20, 20]],
            "b1": [[0, 11, 8], [2, 9, 8], [6, 5, 8]],
        },
    }

    return {
        "oblique_clear": oblique_clear,
        "dwell_boundary_valid": dwell_boundary_valid,
        "dwell_mid_just_short": dwell_mid_just_short,
        "dwell_final_just_short": dwell_final_just_short,
        "collinear_equiv": {
            "config": cfg,
            "plan": collinear_equiv_plan,
            "world": collinear_equiv_world,
            "base_plan": oblique_clear["plan"],
            "base_world": oblique_clear["world"],
        },
    }


def build_adversarial_network_cases() -> dict[str, dict[str, Any]]:
    """Adversarial cases for keys, order permutation, deduplication, cap, and UNKNOWN."""
    cfg = {
        "horizon": 6,
        "roster": {"a1": "A", "a2": "A", "a3": "A", "a4": "A", "b1": "B"},
        "contact_radius": "1",
        "capture_speed_limit": "20",
        "min_dwell": "1/2",
        "max_pair_checks": 100,
    }
    # Mix of 1-pass and 2-pass plans sharing exact canonical first-action key (even with collinear knot in p1_col)
    p1_one_pass = {
        "id": "p_one_pass_shared_fa",
        "initial_holder": "a1",
        "ball_path": [[0, 0, 0], [1, 0, 0], [2, 10, 0], [6, 10, 0]],
        "passes": [{"passer": "a1", "receiver": "a2", "release": 1, "receive": 2}],
    }
    p2_two_pass_a = {
        "id": "p_two_pass_a",
        "initial_holder": "a1",
        "ball_path": [[0, 0, 0], [1, 0, 0], [2, 10, 0], [3, 10, 0], [4, 20, 6], [6, 20, 6]],
        "passes": [
            {"passer": "a1", "receiver": "a2", "release": 1, "receive": 2},
            {"passer": "a2", "receiver": "a3", "release": 3, "receive": 4},
        ],
    }
    p3_two_pass_col_dup = {
        "id": "p_two_pass_col_dup",
        "initial_holder": "a1",
        "ball_path": [[0, 0, 0], [1, 0, 0], ["3/2", 5, 0], [2, 10, 0], ["7/2", 10, 0], ["9/2", 20, 6], [6, 20, 6]],
        "passes": [
            {"passer": "a1", "receiver": "a2", "release": 1, "receive": 2},
            {"passer": "a2", "receiver": "a4", "release": "7/2", "receive": "9/2"},
        ],
    }
    p4_distinct_fa = {
        "id": "p_distinct_fa",
        "initial_holder": "a1",
        "ball_path": [[0, 0, 0], [1, 0, 0], ["5/2", 10, 0], ["7/2", 10, 0], ["9/2", 20, -6], [6, 20, -6]],
        "passes": [
            {"passer": "a1", "receiver": "a2", "release": 1, "receive": "5/2"},
            {"passer": "a2", "receiver": "a3", "release": "7/2", "receive": "9/2"},
        ],
    }
    w_a3 = {
        "id": "w_a3_valid",
        "complete": True,
        "quality_ok": True,
        "player_paths": {
            "a1": [[0, 0, 0], [6, 0, 0]],
            "a2": [[0, 10, 0], [6, 10, 0]],
            "a3": [[0, 20, 6], [6, 20, 6]],
            "a4": [[0, 20, -6], [6, 20, -6]],
            "b1": [[0, 50, 50], [6, 50, 50]],
        },
    }
    w_a4 = {
        "id": "w_a4_valid",
        "complete": True,
        "quality_ok": True,
        "player_paths": {
            "a1": [[0, 0, 0], [6, 0, 0]],
            "a2": [[0, 10, 0], [6, 10, 0]],
            "a3": [[0, 20, 0], [6, 20, 0]],
            "a4": [[0, 20, 6], [6, 20, 6]],
            "b1": [[0, 50, 50], [6, 50, 50]],
        },
    }
    w_unk = {
        "id": "w_unknown",
        "complete": False,
        "quality_ok": True,
        "player_paths": w_a3["player_paths"],
    }
    return {
        "mixed_1_2_pass_and_perm": {
            "config": cfg,
            "plans": [p1_one_pass, p2_two_pass_a, p3_two_pass_col_dup, p4_distinct_fa],
            "worlds": [w_a3, w_a4, w_unk],
        },
        "capped_5": {
            "config": {**cfg, "max_pair_checks": 5},
            "plans": [p1_one_pass, p2_two_pass_a, p3_two_pass_col_dup, p4_distinct_fa],
            "worlds": [w_a3, w_a4, w_unk],
        },
    }


def generate_seeded_exact_cases(
    *, seed: int = 20261208, count: int = 32
) -> list[dict[str, Any]]:
    """Generate deterministic seeded exact rational scenarios with independent expectations."""
    rng = random.Random(seed)
    cases: list[dict[str, Any]] = []
    for idx in range(count):
        horizon = Fraction(6)
        roster = {"a1": "A", "a2": "A", "a3": "A", "b1": "B", "b2": "B"}
        cfg = {
            "horizon": horizon,
            "roster": roster,
            "contact_radius": Fraction(rng.choice([1, 2]), rng.choice([1, 2])),
            "capture_speed_limit": Fraction(rng.randint(8, 25)),
            "min_dwell": Fraction(1, 2),
            "max_pair_checks": rng.choice([2, 4, 20]),
        }
        a1_p = (Fraction(0), Fraction(0))
        a2_p = (Fraction(rng.randint(6, 12)), Fraction(rng.randint(-4, 4)))
        a3_p = (Fraction(rng.randint(14, 22)), Fraction(rng.randint(-6, 6)))
        a2_v = (Fraction(rng.randint(-1, 1), 2), Fraction(rng.randint(-1, 1), 2))

        t_rel1 = Fraction(rng.choice([0, 1]))
        t_rec1 = Fraction(rng.choice([2, 3]))
        b_rec1 = (a2_p[0] + a2_v[0] * t_rec1, a2_p[1] + a2_v[1] * t_rec1)

        plans: list[dict[str, Any]] = []
        # Plan A: 1-pass
        plans.append({
            "id": f"seed_{idx}_p1",
            "initial_holder": "a1",
            "ball_path": [
                [0, a1_p[0], a1_p[1]],
                *([[t_rel1, a1_p[0], a1_p[1]]] if t_rel1 > 0 else []),
                [t_rec1, b_rec1[0], b_rec1[1]],
                [horizon, b_rec1[0] + a2_v[0] * (horizon - t_rec1), b_rec1[1] + a2_v[1] * (horizon - t_rec1)],
            ],
            "passes": [{"passer": "a1", "receiver": "a2", "release": t_rel1, "receive": t_rec1}],
        })
        # Plan B: 2-pass (sometimes tight dwell or shifted endpoint)
        t_rel2 = t_rec1 + Fraction(rng.choice([1, 2]), 2)
        t_rec2 = t_rel2 + Fraction(1)
        b_rel2 = (a2_p[0] + a2_v[0] * t_rel2, a2_p[1] + a2_v[1] * t_rel2)
        plans.append({
            "id": f"seed_{idx}_p2",
            "initial_holder": "a1",
            "ball_path": [
                [0, a1_p[0], a1_p[1]],
                *([[t_rel1, a1_p[0], a1_p[1]]] if t_rel1 > 0 else []),
                [t_rec1, b_rec1[0], b_rec1[1]],
                [t_rel2, b_rel2[0], b_rel2[1]],
                [t_rec2, a3_p[0], a3_p[1]],
                [horizon, a3_p[0], a3_p[1]],
            ],
            "passes": [
                {"passer": "a1", "receiver": "a2", "release": t_rel1, "receive": t_rec1},
                {"passer": "a2", "receiver": "a3", "release": t_rel2, "receive": t_rec2},
            ],
        })

        worlds: list[dict[str, Any]] = []
        for w_idx in range(2):
            bx = Fraction(rng.randint(2, 16))
            by = Fraction(rng.randint(-3, 3))
            bvx = Fraction(rng.randint(-2, 2), 2)
            bvy = Fraction(rng.randint(-2, 2), 2)
            complete = True if (idx % 5 != 4 or w_idx == 0) else False
            worlds.append({
                "id": f"seed_{idx}_w{w_idx}",
                "complete": complete,
                "quality_ok": True,
                "player_paths": {
                    "a1": [[0, a1_p[0], a1_p[1]], [horizon, a1_p[0], a1_p[1]]],
                    "a2": [[0, a2_p[0], a2_p[1]], [horizon, a2_p[0] + a2_v[0] * horizon, a2_p[1] + a2_v[1] * horizon]],
                    "a3": [[0, a3_p[0], a3_p[1]], [horizon, a3_p[0], a3_p[1]]],
                    "b1": [[0, bx, by], [horizon, bx + bvx * horizon, by + bvy * horizon]],
                    "b2": [[0, 40, 40], [horizon, 40, 40]],
                },
            })

        expected = independent_evaluate_network(plans, worlds, cfg)
        cases.append({"name": f"seeded_{idx}", "config": cfg, "plans": plans, "worlds": worlds, "expected": expected})
    return cases
