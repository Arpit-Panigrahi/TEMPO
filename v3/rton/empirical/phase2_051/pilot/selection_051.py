"""Outcome-blind five-second grid and deterministic ranked prefix checks."""
from ...phase2_050.pilot.protocol_050 import IO_LIMIT, freeze_selection, grid_entries


def freeze(match_id, clocks, check, *, deadline, byte_limit, append=None, window_limit=IO_LIMIT):
    grid = tuple(grid_entries(clocks))
    spent = 0

    def bounded(anchor):
        nonlocal spent
        reason, cost, prefix_hash = check(anchor, min(window_limit, byte_limit - spent))
        spent += cost
        return reason, cost, prefix_hash

    result = freeze_selection(match_id, (a for _, a in grid if a is not None), bounded,
                              byte_limit=byte_limit, deadline=deadline, append=append)
    result["missing_snaps"] = [key for key, anchor in grid if anchor is None]
    result["nominal_grid_count"] = len(grid)
    if not result["complete"]:
        result.update(primary=[], reserve=[], untested_tail="unknown")
    return result

