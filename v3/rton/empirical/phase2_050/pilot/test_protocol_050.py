import hashlib

import pytest

from v3.rton.empirical.phase2_050.pilot.protocol_050 import (
    Anchor, Blocked, candidate_grid, freeze_selection, rank_digest, verify_prefix,
)


def test_rank_grid_and_roles():
    clocks = [Anchor(1, i * 5_000_000, 3 * i) for i in range(25)]
    assert candidate_grid(clocks) == tuple(clocks)
    assert rank_digest("synthetic", clocks[1]) == hashlib.sha256(b"3504|synthetic|1|3").hexdigest()
    first = freeze_selection("synthetic", clocks, lambda anchor: ("eligible", 4, "a"), 1000)
    second = freeze_selection("synthetic", reversed(clocks), lambda anchor: ("eligible", 4, "a"), 1000)
    assert first == second
    assert len(first["primary"]) == len(first["reserve"]) == 10
    assert first["checked"] == 25 and first["eligible"] == 25
    assert len(set(first["primary"]) & set(first["reserve"])) == 0


def test_incomplete_and_excluded_ledgers():
    anchors = [Anchor(1, n * 5_000_000, n) for n in range(3)]
    empty = freeze_selection("synthetic", anchors, lambda _: ("ambiguous", 4, None), 1000)
    assert empty["eligible"] == 0 and empty["deficit"] == 10
    partial = freeze_selection("synthetic", anchors, lambda _: ("eligible", 4, "a"), 3)
    assert partial["eligible"] is None and not partial["complete"]
    assert len(partial["primary"]) == 1
    with pytest.raises(Blocked):
        freeze_selection("synthetic", anchors * 2, lambda _: ("eligible", 4, "a"), 1000)


@pytest.mark.parametrize("malformed", [
    {"period": 2, "source_frame_id": 9, "t_s": "1/1"},
    {"period": 1, "source_frame_id": 11, "t_s": "1/1"},
    {"period": 1, "source_frame_id": 10, "t_s": "11/10"},
    {"period": 1, "source_frame_id": 10, "t_s": "1/1", "events": []},
])
def test_dual_cutoff(malformed):
    with pytest.raises(Blocked):
        verify_prefix(Anchor(1, 1_000_000, 10), [malformed])
