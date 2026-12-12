"""Descriptive paired forecast metrics over measured future slots."""
from fractions import Fraction
from math import hypot, isfinite
from statistics import mean, median, quantiles

from .protocol_050 import Blocked


def forecast_scores(anchor, horizon_us, states, rows):
    """ADE uses complete player trajectories. FDE uses valid endpoint slots."""
    future = {}
    last_id = anchor.source_frame_id
    last_time = anchor.cutoff_us
    for frame_id, timestamp, period, players in rows:
        delta = timestamp - anchor.cutoff_us
        if (period != anchor.period or frame_id <= last_id or timestamp <= last_time
                or not 0 < delta <= horizon_us):
            raise Blocked("POSTHOC_WINDOW_CUTOFF_VIOLATION")
        future[delta] = players
        last_id, last_time = frame_id, timestamp

    grid = tuple(range(40_000, horizon_us + 1, 40_000))
    ades, fdes = [], []
    valid_slots = 0
    for player, state in states.items():
        x, y, vx, vy = map(Fraction, state)
        errors = {}
        for t in grid:
            measured = future.get(t, {}).get(player)
            if measured is None or not all(isfinite(n) for n in measured):
                continue
            mx, my = measured
            dt = Fraction(t, 1_000_000)
            errors[t] = (hypot(mx - x, my - y), hypot(mx - (x + vx * dt), my - (y + vy * dt)))
        valid_slots += len(errors)
        if len(errors) == len(grid):
            ades.append(tuple(map(mean, zip(*errors.values()))))
        if horizon_us in errors:
            fdes.append(errors[horizon_us])

    def pair(scores):
        stationary, cv = tuple(map(mean, zip(*scores))) if scores else (None, None)
        return {"paired_players": len(scores), "stationary_m": stationary, "cv_m": cv,
                "cv_minus_stationary_m": cv - stationary if scores else None}

    return {"expected_time_slots": len(grid), "observed_time_slots": len(future.keys() & set(grid)),
            "missing_time_slots": len(set(grid) - future.keys()),
            "expected_player_time_slots": len(grid) * len(states), "valid_player_time_slots": valid_slots,
            "missing_player_time_slots": len(grid) * len(states) - valid_slots,
            "ADE": pair(ades), "FDE": pair(fdes)}


def distribution(values):
    if not values:
        return None
    q1, _, q3 = quantiles(values, method="inclusive") if len(values) > 1 else values * 3
    return {"count": len(values), "median": median(values), "q1": q1, "q3": q3,
            "iqr": q3 - q1, "min": min(values), "max": max(values)}
