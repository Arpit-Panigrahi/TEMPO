"""Frozen RTON-toy.1 synthetic fixture corpus for the independent reference oracle.

All coordinates, times, and parameters are exact rationals (int, str rational/decimal,
or Fraction). Zero external datasets, zero floats, zero imports from sibling modules.
"""

from __future__ import annotations

from fractions import Fraction
from typing import Callable


def _base_config(
    *,
    horizon: object = 4,
    roster: dict[str, str] | None = None,
    contact_radius: object = 1,
    capture_speed_limit: object = 10,
    min_dwell: object = "1/2",
    max_pair_checks: int = 100,
) -> dict[str, object]:
    return {
        "horizon": horizon,
        "roster": roster
        or {
            "a1": "A",
            "a2": "A",
            "a3": "A",
            "b1": "B",
        },
        "contact_radius": contact_radius,
        "capture_speed_limit": capture_speed_limit,
        "min_dwell": min_dwell,
        "max_pair_checks": max_pair_checks,
    }


def _cv_path(x0: object, y0: object, vx: object, vy: object, horizon: object) -> list[list[object]]:
    h = Fraction(horizon) if not isinstance(horizon, Fraction) else horizon
    x0_q = Fraction(x0) if not isinstance(x0, Fraction) else x0
    y0_q = Fraction(y0) if not isinstance(y0, Fraction) else y0
    vx_q = Fraction(vx) if not isinstance(vx, Fraction) else vx
    vy_q = Fraction(vy) if not isinstance(vy, Fraction) else vy
    return [
        [0, x0_q, y0_q],
        [h, x0_q + vx_q * h, y0_q + vy_q * h],
    ]


def _stationary(x: object, y: object, horizon: object) -> list[list[object]]:
    return [[0, x, y], [horizon, x, y]]


def _transform_path(
    path: list[list[object]],
    coord_fn: Callable[[object, object], tuple[object, object]],
) -> list[list[object]]:
    out: list[list[object]] = []
    for t, x, y in path:
        nx, ny = coord_fn(x, y)
        out.append([t, nx, ny])
    return out


def transform_scenario(
    plan: dict[str, object],
    world: dict[str, object],
    config: dict[str, object],
    *,
    coord_fn: Callable[[object, object], tuple[object, object]],
    team_swap: bool = False,
) -> tuple[dict[str, object], dict[str, object], dict[str, object]]:
    """Apply an exact coordinate symmetry (e.g. reflection/axis swap) and optional team swap."""
    new_plan = dict(plan)
    new_plan["ball_path"] = _transform_path(plan["ball_path"], coord_fn)  # type: ignore[arg-type]

    new_world = dict(world)
    new_world["player_paths"] = {
        pid: _transform_path(p, coord_fn)
        for pid, p in world["player_paths"].items()  # type: ignore[union-attr]
    }

    new_cfg = dict(config)
    if team_swap:
        teams = sorted(set(config["roster"].values()))  # type: ignore[union-attr]
        swap_map = {teams[0]: teams[1], teams[1]: teams[0]}
        new_cfg["roster"] = {
            pid: swap_map[tid]
            for pid, tid in config["roster"].items()  # type: ignore[union-attr]
        }
    return (new_plan, new_world, new_cfg)


def build_c1_fixture() -> dict[str, object]:
    """C1: stationary defender at (2, 0), ball x(t) = 12t -> exact vertex t* = 1/6."""
    return {
        "name": "C1_stationary_defender_at_2_ball_12t_exact_1_6",
        "primitive_flight": {
            "ball_path": [[0, 0, 0], [1, 12, 0]],
            "receiver_path": [[0, 12, 0], [1, 12, 0]],
            "opponent_paths": {"b1": [[0, 2, 0], [1, 2, 0]]},
            "release": 0,
            "receive": 1,
            "contact_radius": "1/2",
            "capture_speed_limit": 20,
        },
        "expected": {
            "status": "INVALID",
            "reason": "opponent_contact_in_flight",
            "argmin_t": "1/6",
            "contact_t": "1/6",
            "min_dist_sq": "0",
        },
    }


def build_c2_fixture() -> dict[str, object]:
    """C2: stationary defender at (16.25, 0), ball x(t) = 12t on [0, 2] -> exact t* = 65/48."""
    return {
        "name": "C2_midpoint_16_25_exact_65_48",
        "primitive_flight": {
            "ball_path": [[0, 0, 0], [2, 24, 0]],
            "receiver_path": [[0, 24, 0], [2, 24, 0]],
            "opponent_paths": {"b1": [[0, "16.25", 0], [2, "16.25", 0]]},
            "release": 0,
            "receive": 2,
            "contact_radius": "1/2",
            "capture_speed_limit": 20,
        },
        "expected": {
            "status": "INVALID",
            "reason": "opponent_contact_in_flight",
            "argmin_t": "65/48",
            "contact_t": "65/48",
            "min_dist_sq": "0",
        },
    }


def build_tangent_endpoint_zero_rel_vel_fixtures() -> dict[str, object]:
    """Tangent (dist == R), endpoint contact, and zero relative velocity (A == 0) cases."""
    tangent_blocked = {
        "ball_path": [[0, 0, 0], [2, 20, 0]],
        "receiver_path": [[0, 20, 0], [2, 20, 0]],
        "opponent_paths": {"b1": [[0, 10, 1], [2, 10, 1]]},
        "release": 0,
        "receive": 2,
        "contact_radius": 1,
        "capture_speed_limit": 15,
    }
    endpoint_end_blocked = {
        "ball_path": [[0, 0, 0], [2, 20, 0]],
        "receiver_path": [[0, 20, 0], [2, 20, 0]],
        "opponent_paths": {"b1": [[0, 21, 0], [2, 21, 0]]},
        "release": 0,
        "receive": 2,
        "contact_radius": 1,
        "capture_speed_limit": 15,
    }
    endpoint_start_blocked = {
        "ball_path": [[0, 0, 0], [2, 20, 0]],
        "receiver_path": [[0, 20, 0], [2, 20, 0]],
        "opponent_paths": {"b1": [[0, -1, 0], [2, -1, 0]]},
        "release": 0,
        "receive": 2,
        "contact_radius": 1,
        "capture_speed_limit": 15,
    }
    zero_rel_vel_blocked = {
        "ball_path": [[0, 0, 0], [2, 10, 0]],
        "receiver_path": [[0, 10, 0], [2, 10, 0]],
        "opponent_paths": {"b1": [[0, 0, 1], [2, 10, 1]]},
        "release": 0,
        "receive": 2,
        "contact_radius": 1,
        "capture_speed_limit": 15,
    }
    zero_rel_vel_clear = {
        "ball_path": [[0, 0, 0], [2, 10, 0]],
        "receiver_path": [[0, 10, 0], [2, 10, 0]],
        "opponent_paths": {"b1": [[0, 0, 1], [2, 10, 1]]},
        "release": 0,
        "receive": 2,
        "contact_radius": "1/2",
        "capture_speed_limit": 15,
    }
    return {
        "tangent_blocked": tangent_blocked,
        "endpoint_end_blocked": endpoint_end_blocked,
        "endpoint_start_blocked": endpoint_start_blocked,
        "zero_rel_vel_blocked": zero_rel_vel_blocked,
        "zero_rel_vel_clear": zero_rel_vel_clear,
    }


def build_immediate_release_fixture() -> dict[str, object]:
    """Immediate release at t=0: zero-duration initial hold [0,0] must detect contact < 1m."""
    cfg = _base_config(
        horizon=3,
        roster={"a1": "A", "a2": "A", "b1": "B"},
        contact_radius=1,
        capture_speed_limit=15,
        min_dwell="1/2",
    )
    plan = {
        "id": "immediate_release_plan",
        "initial_holder": "a1",
        "ball_path": [[0, 0, 0], [2, 20, 0], [3, 20, 0]],
        "passes": [{"passer": "a1", "receiver": "a2", "release": 0, "receive": 2}],
    }
    world_blocked = {
        "id": "w_contact_at_t0",
        "complete": True,
        "quality_ok": True,
        "player_paths": {
            "a1": _stationary(0, 0, 3),
            "a2": _stationary(20, 0, 3),
            # Within < 1m at t=0 (distance 1/2), then moves far away.
            "b1": [[0, "1/2", 0], [3, "1/2", 30]],
        },
    }
    world_clear = {
        "id": "w_clear_at_t0",
        "complete": True,
        "quality_ok": True,
        "player_paths": {
            "a1": _stationary(0, 0, 3),
            "a2": _stationary(20, 0, 3),
            "b1": _stationary(0, 5, 3),
        },
    }
    return {"config": cfg, "plan": plan, "world_blocked": world_blocked, "world_clear": world_clear}


def build_earlier_arrival_not_simultaneous_fixture() -> dict[str, object]:
    """Defender crosses ball line early at t=1/5, well before ball reaches (10, 0) at t=1."""
    cfg = _base_config(
        horizon=3,
        roster={"a1": "A", "a2": "A", "b1": "B"},
        contact_radius=1,
        capture_speed_limit=15,
        min_dwell="1/2",
    )
    plan = {
        "id": "earlier_arrival_plan",
        "initial_holder": "a1",
        "ball_path": [[0, 0, 0], [2, 20, 0], [3, 20, 0]],
        "passes": [{"passer": "a1", "receiver": "a2", "release": 0, "receive": 2}],
    }
    world = {
        "id": "w_early_cross",
        "complete": True,
        "quality_ok": True,
        "player_paths": {
            "a1": _stationary(0, 0, 3),
            "a2": _stationary(20, 0, 3),
            # y(t) = -2 + 10t -> at t=1/5 defender is at (10, 0); at t=1 defender is at (10, 8).
            "b1": [[0, 10, -2], [3, 10, 28]],
        },
    }
    return {"config": cfg, "plan": plan, "world": world, "expected_min_dist_sq": "32", "expected_argmin_t": "3/5"}


def build_lead_reception_fixture() -> dict[str, object]:
    """Moving receiver lead reception: exact center match + relative speed <= limit."""
    cfg = _base_config(
        horizon=4,
        roster={"a1": "A", "a2": "A", "b1": "B"},
        contact_radius=1,
        capture_speed_limit=5,
        min_dwell="1/2",
    )
    # Receiver a2 moves (10, 0) -> (10, 16), velocity (0, 4). At t=2, a2 is at (10, 8).
    # Ball starts held by a1 at (0,0), flies to (10, 8) at t=2 (v=(5,4)), then held by a2 to (10, 16).
    # Relative velocity = (5, 4) - (0, 4) = (5, 0) -> speed = 5 == capture_speed_limit.
    plan = {
        "id": "lead_reception_plan",
        "initial_holder": "a1",
        "ball_path": [[0, 0, 0], [2, 10, 8], [4, 10, 16]],
        "passes": [{"passer": "a1", "receiver": "a2", "release": 0, "receive": 2}],
    }
    world_valid = {
        "id": "w_lead_valid",
        "complete": True,
        "quality_ok": True,
        "player_paths": {
            "a1": _stationary(0, 0, 4),
            "a2": [[0, 10, 0], [4, 10, 16]],
            "b1": _stationary(50, 50, 4),
        },
    }
    world_center_miss = {
        "id": "w_lead_center_miss",
        "complete": True,
        "quality_ok": True,
        "player_paths": {
            "a1": _stationary(0, 0, 4),
            "a2": [[0, 10, 1], [4, 10, 17]],
            "b1": _stationary(50, 50, 4),
        },
    }
    cfg_too_fast = _base_config(
        horizon=4,
        roster={"a1": "A", "a2": "A", "b1": "B"},
        contact_radius=1,
        capture_speed_limit="4",
        min_dwell="1/2",
    )
    return {
        "config": cfg,
        "config_speed_tight": cfg_too_fast,
        "plan": plan,
        "world_valid": world_valid,
        "world_center_miss": world_center_miss,
    }


def build_dwell_and_hold_failure_fixtures() -> dict[str, object]:
    """Insufficient dwell, held ball drift, contact during dwell, contact during final hold."""
    cfg = _base_config(
        horizon=5,
        roster={"a1": "A", "a2": "A", "a3": "A", "b1": "B"},
        contact_radius=1,
        capture_speed_limit=20,
        min_dwell="1/2",
    )
    world_clean = {
        "id": "w_clean",
        "complete": True,
        "quality_ok": True,
        "player_paths": {
            "a1": _stationary(0, 0, 5),
            "a2": _stationary(10, 0, 5),
            "a3": _stationary(20, 0, 5),
            "b1": _stationary(0, 20, 5),
        },
    }
    plan_insufficient_mid_dwell = {
        "id": "p_bad_mid_dwell",
        "initial_holder": "a1",
        "ball_path": [
            [0, 0, 0],
            [1, 0, 0],
            [2, 10, 0],
            ["9/4", 10, 0],
            [3, 20, 0],
            [5, 20, 0],
        ],
        "passes": [
            {"passer": "a1", "receiver": "a2", "release": 1, "receive": 2},
            {"passer": "a2", "receiver": "a3", "release": "9/4", "receive": 3},
        ],
    }
    plan_insufficient_final_dwell = {
        "id": "p_bad_final_dwell",
        "initial_holder": "a1",
        "ball_path": [[0, 0, 0], [1, 0, 0], ["19/4", 10, 0], [5, 10, 0]],
        "passes": [{"passer": "a1", "receiver": "a2", "release": 1, "receive": "19/4"}],
    }
    plan_ball_drifts_in_hold = {
        "id": "p_ball_drift",
        "initial_holder": "a1",
        # During initial hold [0, 1], ball drifts to (1, 0) while a1 is at (0, 0),
        # then during [1, 2] flies to (10, 0).
        "ball_path": [[0, 0, 0], [1, 1, 0], [2, 10, 0], [5, 10, 0]],
        "passes": [{"passer": "a1", "receiver": "a2", "release": 1, "receive": 2}],
    }
    plan_valid_2pass = {
        "id": "p_valid_2pass",
        "initial_holder": "a1",
        "ball_path": [[0, 0, 0], [1, 0, 0], [2, 10, 0], [3, 10, 0], [4, 20, 0], [5, 20, 0]],
        "passes": [
            {"passer": "a1", "receiver": "a2", "release": 1, "receive": 2},
            {"passer": "a2", "receiver": "a3", "release": 3, "receive": 4},
        ],
    }
    world_contact_during_dwell = {
        "id": "w_contact_dwell",
        "complete": True,
        "quality_ok": True,
        "player_paths": {
            "a1": _stationary(0, 0, 5),
            "a2": _stationary(10, 0, 5),
            "a3": _stationary(20, 0, 5),
            # Defender sits at (10, 1) during [2, 3] dwell? Put moving path crossing (10, 0) at t=5/2:
            # At t=0: (10, -25), at t=5: (10, 25) -> at t=5/2, y=0 (contacts a2 during mid_hold [2, 3])!
            # At t=2, y=-5 (clear of reception); at t=3, y=5 (clear of release 2).
            "b1": [[0, 10, -25], [5, 10, 25]],
        },
    }
    world_contact_during_final_hold = {
        "id": "w_contact_final_hold",
        "complete": True,
        "quality_ok": True,
        "player_paths": {
            "a1": _stationary(0, 0, 5),
            "a2": _stationary(10, 0, 5),
            "a3": _stationary(20, 0, 5),
            # Defender crosses (20, 0) at t=9/2 during final hold [4, 5].
            # y(t) = -45 + 10t -> at t=4: y=-5; at t=9/2: y=0; at t=5: y=5.
            "b1": [[0, 20, -45], [5, 20, 5]],
        },
    }
    return {
        "config": cfg,
        "world_clean": world_clean,
        "plan_insufficient_mid_dwell": plan_insufficient_mid_dwell,
        "plan_insufficient_final_dwell": plan_insufficient_final_dwell,
        "plan_ball_drifts_in_hold": plan_ball_drifts_in_hold,
        "plan_valid_2pass": plan_valid_2pass,
        "world_contact_during_dwell": world_contact_during_dwell,
        "world_contact_during_final_hold": world_contact_during_final_hold,
    }


def build_latent_incompatibility_fixture() -> dict[str, object]:
    """Latent incompatibility: pass 1 valid only in World_L, pass 2 valid only in World_R.

    Coupled single-world execution: INVALID in both worlds (E=INVALID, R=INVALID).
    Independent-edge evaluation: E_independent_edge=VALID (false positive from cross-world mix).
    """
    cfg = _base_config(
        horizon=5,
        roster={"a1": "A", "a2": "A", "a3": "A", "b1": "B"},
        contact_radius=1,
        capture_speed_limit=20,
        min_dwell="1/2",
    )
    plan = {
        "id": "p_latent_incompat",
        "initial_holder": "a1",
        "ball_path": [
            [0, 0, 0],
            [1, 0, 0],
            [2, 10, 0],
            [3, 10, 0],
            [4, 20, 0],
            [5, 20, 0],
        ],
        "passes": [
            {"passer": "a1", "receiver": "a2", "release": 1, "receive": 2},
            {"passer": "a2", "receiver": "a3", "release": 3, "receive": 4},
        ],
    }
    # World_L: b1 blocks flight 2 at (15, 0) around t=7/2, clear of flight 1.
    world_l = {
        "id": "World_L",
        "complete": True,
        "quality_ok": True,
        "player_paths": {
            "a1": _stationary(0, 0, 5),
            "a2": _stationary(10, 0, 5),
            "a3": _stationary(20, 0, 5),
            "b1": _stationary(15, 0, 5),
        },
    }
    # World_R: b1 blocks flight 1 at (5, 0) around t=3/2, clear of flight 2.
    world_r = {
        "id": "World_R",
        "complete": True,
        "quality_ok": True,
        "player_paths": {
            "a1": _stationary(0, 0, 5),
            "a2": _stationary(10, 0, 5),
            "a3": _stationary(20, 0, 5),
            "b1": _stationary(5, 0, 5),
        },
    }
    return {"config": cfg, "plan": plan, "worlds": [world_l, world_r]}


def boolean_coupling_oracle(
    world_edge_outcomes: list[tuple[bool, bool]],
) -> dict[str, bool]:
    """Explicit standalone Boolean oracle contrasting independent-edge vs coupled-world E."""
    independent_e = any(p1 for p1, _ in world_edge_outcomes) and any(
        p2 for _, p2 in world_edge_outcomes
    )
    coupled_e = any(p1 and p2 for p1, p2 in world_edge_outcomes)
    coupled_r = all(p1 and p2 for p1, p2 in world_edge_outcomes)
    return {
        "independent_E": independent_e,
        "coupled_E": coupled_e,
        "coupled_R": coupled_r,
    }


def build_hidden_info_two_plans_fixture() -> dict[str, object]:
    """Two fixed plans sharing first-action key; each valid in one world, neither universal."""
    cfg = _base_config(
        horizon=5,
        roster={"a1": "A", "a2": "A", "a3": "A", "b1": "B"},
        contact_radius=1,
        capture_speed_limit=20,
        min_dwell="1/2",
    )
    plan_north = {
        "id": "plan_north",
        "initial_holder": "a1",
        "ball_path": [[0, 0, 0], [1, 0, 0], [2, 10, 0], [3, 10, 0], [4, 20, 10], [5, 20, 10]],
        "passes": [
            {"passer": "a1", "receiver": "a2", "release": 1, "receive": 2},
            {"passer": "a2", "receiver": "a3", "release": 3, "receive": 4},
        ],
    }
    plan_south = {
        "id": "plan_south",
        "initial_holder": "a1",
        "ball_path": [[0, 0, 0], [1, 0, 0], [2, 10, 0], [3, 10, 0], [4, 20, -10], [5, 20, -10]],
        "passes": [
            {"passer": "a1", "receiver": "a2", "release": 1, "receive": 2},
            {"passer": "a2", "receiver": "a3", "release": 3, "receive": 4},
        ],
    }
    # In W_north_clear: a3 runs to (20, 10), b1 stays away.
    w_north_clear = {
        "id": "W_north_clear",
        "complete": True,
        "quality_ok": True,
        "player_paths": {
            "a1": _stationary(0, 0, 5),
            "a2": _stationary(10, 0, 5),
            "a3": _stationary(20, 10, 5),
            "b1": _stationary(50, 50, 5),
        },
    }
    # In W_south_clear: a3 runs to (20, -10), b1 stays away.
    w_south_clear = {
        "id": "W_south_clear",
        "complete": True,
        "quality_ok": True,
        "player_paths": {
            "a1": _stationary(0, 0, 5),
            "a2": _stationary(10, 0, 5),
            "a3": _stationary(20, -10, 5),
            "b1": _stationary(50, 50, 5),
        },
    }
    return {
        "config": cfg,
        "plans": [plan_north, plan_south],
        "worlds": [w_north_clear, w_south_clear],
    }


def build_malformed_vs_unknown_fixtures() -> dict[str, object]:
    """Distinguish malformed declarations (ValueError) from incomplete/corrupt worlds (UNKNOWN)."""
    cfg = _base_config(
        horizon=4,
        roster={"a1": "A", "a2": "A", "b1": "B"},
        contact_radius=1,
        capture_speed_limit=15,
        min_dwell="1/2",
    )
    valid_plan = {
        "id": "p_valid",
        "initial_holder": "a1",
        "ball_path": [[0, 0, 0], [1, 0, 0], [2, 10, 0], [4, 10, 0]],
        "passes": [{"passer": "a1", "receiver": "a2", "release": 1, "receive": 2}],
    }
    valid_world = {
        "id": "w_valid",
        "complete": True,
        "quality_ok": True,
        "player_paths": {
            "a1": _stationary(0, 0, 4),
            "a2": _stationary(10, 0, 4),
            "b1": _stationary(50, 50, 4),
        },
    }

    malformed_plans = [
        # Float coordinate
        {**valid_plan, "id": "m_float", "ball_path": [[0, 0.0, 0], [1, 0, 0], [2, 10, 0], [4, 10, 0]]},
        # Bool time
        {**valid_plan, "id": "m_bool", "passes": [{"passer": "a1", "receiver": "a2", "release": True, "receive": 2}]},
        # Non-increasing ball knots
        {**valid_plan, "id": "m_noninc", "ball_path": [[0, 0, 0], [2, 10, 0], [2, 10, 0], [4, 10, 0]]},
        # Self pass
        {**valid_plan, "id": "m_self", "passes": [{"passer": "a1", "receiver": "a1", "release": 1, "receive": 2}]},
        # Zero passes
        {**valid_plan, "id": "m_empty_passes", "passes": []},
        # Second passer != first receiver
        {
            **valid_plan,
            "id": "m_chain",
            "passes": [
                {"passer": "a1", "receiver": "a2", "release": 1, "receive": 2},
                {"passer": "a1", "receiver": "a2", "release": 3, "receive": "7/2"},
            ],
        },
    ]

    unknown_worlds = [
        {"id": "u_incomplete", "complete": False, "quality_ok": True, "player_paths": valid_world["player_paths"]},
        {"id": "u_bad_quality", "complete": True, "quality_ok": False, "player_paths": valid_world["player_paths"]},
        {
            "id": "u_missing_opp",
            "complete": True,
            "quality_ok": True,
            "player_paths": {"a1": _stationary(0, 0, 4), "a2": _stationary(10, 0, 4)},
        },
        {
            "id": "u_extra_player",
            "complete": True,
            "quality_ok": True,
            "player_paths": {**valid_world["player_paths"], "ghost": _stationary(0, 0, 4)},  # type: ignore[dict-item]
        },
        {
            "id": "u_corrupt_float",
            "complete": True,
            "quality_ok": True,
            "player_paths": {**valid_world["player_paths"], "b1": [[0, 50.0, 50], [4, 50, 50]]},  # type: ignore[dict-item]
        },
        {
            "id": "u_short_horizon",
            "complete": True,
            "quality_ok": True,
            "player_paths": {**valid_world["player_paths"], "b1": [[0, 50, 50], [3, 50, 50]]},  # type: ignore[dict-item]
        },
        {
            "id": "u_piecewise_vel",
            "complete": True,
            "quality_ok": True,
            "player_paths": {
                **valid_world["player_paths"],  # type: ignore[dict-item]
                "b1": [[0, 50, 50], [2, 50, 40], [4, 52, 40]],
            },
        },
    ]
    return {
        "config": cfg,
        "valid_plan": valid_plan,
        "valid_world": valid_world,
        "malformed_plans": malformed_plans,
        "unknown_worlds": unknown_worlds,
    }


def build_cv_consistency_fixture() -> dict[str, object]:
    """Collinear multi-knot CV path (valid) vs slope-changing piecewise path (UNKNOWN in CV mode)."""
    cfg = _base_config(
        horizon=4,
        roster={"a1": "A", "a2": "A", "b1": "B"},
        contact_radius=1,
        capture_speed_limit=15,
        min_dwell="1/2",
    )
    plan = {
        "id": "cv_test_plan",
        "initial_holder": "a1",
        "ball_path": [[0, 0, 0], [1, 2, 1], [2, 10, 0], [4, 10, 0]],
        "passes": [{"passer": "a1", "receiver": "a2", "release": 1, "receive": 2}],
    }
    world_collinear_cv = {
        "id": "w_collinear_cv",
        "complete": True,
        "quality_ok": True,
        "player_paths": {
            # Velocity (2, 1) throughout [0, 4] with an interior collinear knot at t=1.
            "a1": [[0, 0, 0], [1, 2, 1], [4, 8, 4]],
            "a2": _stationary(10, 0, 4),
            "b1": [[0, 30, 30], [2, 32, 30], [4, 34, 30]],
        },
    }
    world_piecewise_bend = {
        "id": "w_piecewise_bend",
        "complete": True,
        "quality_ok": True,
        "player_paths": {
            "a1": [[0, 0, 0], [1, 2, 1], [4, 8, 4]],
            "a2": _stationary(10, 0, 4),
            "b1": [[0, 30, 30], [2, 32, 30], [4, 32, 35]],
        },
    }
    return {
        "config": cfg,
        "plan": plan,
        "world_collinear_cv": world_collinear_cv,
        "world_piecewise_bend": world_piecewise_bend,
    }


def build_near_boundary_fixture() -> dict[str, object]:
    """Exact 10^-12 boundary sensitivity: no float tolerance overriding truth."""
    cfg = _base_config(
        horizon=4,
        roster={"a1": "A", "a2": "A", "b1": "B"},
        contact_radius=1,
        capture_speed_limit=5,
        min_dwell="1/2",
    )
    plan_clear_flight = {
        "id": "p_boundary",
        "initial_holder": "a1",
        "ball_path": [[0, 0, 0], [1, 0, 0], [3, 10, 0], [4, 10, 0]],
        "passes": [{"passer": "a1", "receiver": "a2", "release": 1, "receive": 3}],
    }
    world_exact_tangent = {
        "id": "w_dist_eq_1",
        "complete": True,
        "quality_ok": True,
        "player_paths": {
            "a1": _stationary(0, 0, 4),
            "a2": _stationary(10, 0, 4),
            "b1": _stationary(5, 1, 4),
        },
    }
    world_just_outside = {
        "id": "w_dist_gt_1",
        "complete": True,
        "quality_ok": True,
        "player_paths": {
            "a1": _stationary(0, 0, 4),
            "a2": _stationary(10, 0, 4),
            "b1": _stationary(5, "1.000000000001", 4),
        },
    }
    return {
        "config": cfg,
        "plan": plan_clear_flight,
        "world_exact_tangent": world_exact_tangent,
        "world_just_outside": world_just_outside,
    }


def build_duplicate_endpoint_and_cap_fixtures() -> dict[str, object]:
    """Duplicate 2nd terminal coordinates across plans + deterministic max_pair_checks cap."""
    cfg = _base_config(
        horizon=5,
        roster={"a1": "A", "a2": "A", "a3": "A", "a4": "A", "b1": "B"},
        contact_radius=1,
        capture_speed_limit=20,
        min_dwell="1/2",
        max_pair_checks=10,
    )
    # All 3 plans share the exact same first-action key (a1 -> a2, [1, 2], (0,0)->(10,0))
    # and all 3 terminate pass 2 at (20, 5), via different receivers or timings.
    p1 = {
        "id": "dup_p1",
        "initial_holder": "a1",
        "ball_path": [[0, 0, 0], [1, 0, 0], [2, 10, 0], [3, 10, 0], [4, 20, 5], [5, 20, 5]],
        "passes": [
            {"passer": "a1", "receiver": "a2", "release": 1, "receive": 2},
            {"passer": "a2", "receiver": "a3", "release": 3, "receive": 4},
        ],
    }
    p2 = {
        "id": "dup_p2_timing",
        "initial_holder": "a1",
        "ball_path": [[0, 0, 0], [1, 0, 0], [2, 10, 0], ["7/2", 10, 0], ["9/2", 20, 5], [5, 20, 5]],
        "passes": [
            {"passer": "a1", "receiver": "a2", "release": 1, "receive": 2},
            {"passer": "a2", "receiver": "a3", "release": "7/2", "receive": "9/2"},
        ],
    }
    p3 = {
        "id": "dup_p3_receiver",
        "initial_holder": "a1",
        "ball_path": [[0, 0, 0], [1, 0, 0], [2, 10, 0], [3, 10, 0], [4, 20, 5], [5, 20, 5]],
        "passes": [
            {"passer": "a1", "receiver": "a2", "release": 1, "receive": 2},
            {"passer": "a2", "receiver": "a4", "release": 3, "receive": 4},
        ],
    }
    world = {
        "id": "w_dup",
        "complete": True,
        "quality_ok": True,
        "player_paths": {
            "a1": _stationary(0, 0, 5),
            "a2": _stationary(10, 0, 5),
            "a3": _stationary(20, 5, 5),
            "a4": _stationary(20, 5, 5),
            "b1": _stationary(50, 50, 5),
        },
    }
    cfg_capped = dict(cfg)
    cfg_capped["max_pair_checks"] = 3
    world_2 = {
        "id": "w_dup_2",
        "complete": True,
        "quality_ok": True,
        "player_paths": dict(world["player_paths"]),  # type: ignore[arg-type]
    }
    return {
        "config": cfg,
        "config_capped_3": cfg_capped,
        "plans": [p1, p2, p3],
        "worlds": [world, world_2],
    }


def build_all_quantifier_states_fixture() -> dict[str, object]:
    """Covers all 6 reachable 3-valued (E, R) quantifier outcomes across finite worlds."""
    cfg = _base_config(
        horizon=4,
        roster={"a1": "A", "a2": "A", "b1": "B"},
        contact_radius=1,
        capture_speed_limit=15,
        min_dwell="1/2",
    )
    # Worlds: W_pos10 (a2 at (10,0)), W_pos20 (a2 at (20,0)), W_unk (incomplete)
    w_pos10 = {
        "id": "W_pos10",
        "complete": True,
        "quality_ok": True,
        "player_paths": {
            "a1": _stationary(0, 0, 4),
            "a2": _stationary(10, 0, 4),
            "b1": _stationary(50, 50, 4),
        },
    }
    w_pos20 = {
        "id": "W_pos20",
        "complete": True,
        "quality_ok": True,
        "player_paths": {
            "a1": _stationary(0, 0, 4),
            "a2": _stationary(20, 0, 4),
            "b1": _stationary(50, 50, 4),
        },
    }
    w_unk = {
        "id": "W_unk",
        "complete": False,
        "quality_ok": True,
        "player_paths": w_pos10["player_paths"],
    }

    def _plan(pid: str, tx: object) -> dict[str, object]:
        return {
            "id": pid,
            "initial_holder": "a1",
            "ball_path": [[0, 0, 0], [1, 0, 0], [2, tx, 0], [4, tx, 0]],
            "passes": [{"passer": "a1", "receiver": "a2", "release": 1, "receive": 2}],
        }

    # On [W_pos10, W_pos20]: p10 -> [VALID, INVALID] => (E=VALID, R=INVALID)
    # On [W_pos10, W_unk]: p10 -> [VALID, UNKNOWN] => (E=VALID, R=UNKNOWN)
    # On [W_pos10, W_pos20]: p30 -> [INVALID, INVALID] => (E=INVALID, R=INVALID)
    # On [W_pos20, W_unk]: p10 -> [INVALID, UNKNOWN] => (E=UNKNOWN, R=INVALID)
    # On [W_unk]: p10 -> [UNKNOWN] => (E=UNKNOWN, R=UNKNOWN)
    # On [W_pos10]: p10 -> [VALID] => (E=VALID, R=VALID)
    return {
        "config": cfg,
        "plans": {
            "p10": _plan("p10", 10),
            "p30": _plan("p30", 30),
        },
        "worlds": {
            "W_pos10": w_pos10,
            "W_pos20": w_pos20,
            "W_unk": w_unk,
        },
    }


def build_r03d_audit_rejection_fixtures() -> dict[str, object]:
    """Recomputed expectations rejecting R03-D's earlier unproven F03 control & F04(b) spatial claims."""
    cfg = _base_config(
        horizon=4,
        roster={"a1": "A", "a2": "A", "b1": "B"},
        contact_radius=1,
        capture_speed_limit=15,
        min_dwell="1/2",
    )
    # F03 rejection: elapsed dwell = 1 >= min_dwell=1/2, but opponent contacts holder mid-hold [0, 1].
    f03_plan = {
        "id": "f03_recomputed",
        "initial_holder": "a1",
        "ball_path": [[0, 0, 0], [1, 0, 0], [2, 10, 0], [4, 10, 0]],
        "passes": [{"passer": "a1", "receiver": "a2", "release": 1, "receive": 2}],
    }
    f03_world = {
        "id": "f03_world",
        "complete": True,
        "quality_ok": True,
        "player_paths": {
            "a1": _stationary(0, 0, 4),
            "a2": _stationary(10, 0, 4),
            # At t=0: (0, -2), at t=1/2: (0, 0) -> contacts a1 during initial hold [0, 1]!
            "b1": [[0, 0, -2], [4, 0, 14]],
        },
    }

    # F04(b) rejection: endpoints at release (0,0) and receive (10,0) are >1m from defender at (5, 1/2),
    # yet quadratic vertex t* = 3/2 has min_dist_sq = 1/4 <= 1 -> INVALID (rejects endpoint-only spatial claim).
    f04b_plan = {
        "id": "f04b_recomputed",
        "initial_holder": "a1",
        "ball_path": [[0, 0, 0], [1, 0, 0], [2, 10, 0], [4, 10, 0]],
        "passes": [{"passer": "a1", "receiver": "a2", "release": 1, "receive": 2}],
    }
    f04b_world = {
        "id": "f04b_world",
        "complete": True,
        "quality_ok": True,
        "player_paths": {
            "a1": _stationary(0, 0, 4),
            "a2": _stationary(10, 0, 4),
            "b1": _stationary(5, "1/2", 4),
        },
    }
    return {
        "config": cfg,
        "f03": {"plan": f03_plan, "world": f03_world},
        "f04b": {"plan": f04b_plan, "world": f04b_world},
    }
