"""File-backed canary using only independently created synthetic tracking."""
import hashlib
from dataclasses import replace

import pytest

from seals_050 import PHASE, verify


@pytest.fixture
def adapter():
    result = verify(PHASE / "source" / "READY_050.json")
    assert result["status"] == "PASS", result
    from v3.rton.empirical.phase2_050.source import adapter_050
    return adapter_050


def test_large_future_and_event_canary(adapter, tmp_path):
    anchor_ordinal = 5000
    frame_id = 100 + 3 * anchor_ordinal
    cutoff_us = anchor_ordinal * 40_000
    anchor = (1, cutoff_us, frame_id)
    source = tmp_path / "tracking_050.bin"
    index_path = tmp_path / "index_050.json"
    event = tmp_path / "events.xml"

    def make_fixture(future_x):
        with source.open("wb") as stream:
            stream.write(adapter.HEADER)
            for ordinal in range(10001):
                xy = [0.0 if ordinal <= anchor_ordinal else future_x] * 80
                stream.write(adapter.ROW.pack(
                    1, 100 + 3 * ordinal, ordinal * 40_000, 2047, 2047, 1, *xy, 0, 0, 0,
                ))
        with source.open("rb") as stream:
            raw_sha = hashlib.file_digest(stream, "sha256").hexdigest()
        raw, index_io = adapter.build_index_050(
            tmp_path, "synthetic_independent", expected_source_sha256=raw_sha, kind="synthetic_fixture",
        )
        assert index_io.logical_bytes == source.stat().st_size
        index_path.write_bytes(raw)
        approval = adapter.Approval("synthetic_fixture", hashlib.sha256(raw).hexdigest(), "prefix", anchor)
        return adapter.load_index_050(tmp_path, approval), approval

    def prefix(index, approval, source_frame=frame_id):
        return adapter.read_prefix_050(index, approval, period=1, cutoff_us=cutoff_us,
                                       source_frame_id=source_frame, lookback_us=280000)

    event.write_bytes(b"event canary")
    index, approval = make_fixture(21.0)
    original, audit = prefix(index, approval)
    assert len(original) == 8
    assert audit.ranges == tuple(
        (len(adapter.HEADER) + n * adapter.ROW.size, adapter.ROW.size)
        for n in range(anchor_ordinal - 7, anchor_ordinal + 1)
    )
    event.write_bytes(b"mutated event canary")
    changed, changed_approval = make_fixture(97.0)
    assert prefix(changed, changed_approval) == (original, audit)
    assert changed.source_sha256 != index.source_sha256
    identity = b"3504|synthetic_independent|1|" + str(frame_id).encode("ascii")
    assert adapter.rank_digest_050(changed.match_id, 1, frame_id) == hashlib.sha256(identity).hexdigest()
    with pytest.raises(adapter.SourceError, match="anchor mismatch"):
        prefix(changed, replace(changed_approval, anchor=(1, cutoff_us, frame_id + 3)), frame_id + 3)
    with pytest.raises(adapter.SourceError, match="BLOCKED"):
        adapter.load_index_050(tmp_path / "missing", replace(changed_approval, kind="idsse_tracking_measurement"))
    with pytest.raises(adapter.SourceError, match="unsupported synthetic match"):
        adapter.build_index_050(tmp_path / "missing", "DFL-MAT-J03WMX",
                                expected_source_sha256=index.source_sha256, kind="synthetic_fixture")
    with pytest.raises(adapter.SourceError, match="index approval mismatch"):
        adapter.load_index_050(tmp_path, approval)

    decisions = b"synthetic sealed online decisions"
    token = replace(changed_approval, purpose="posthoc", decision_sha256=hashlib.sha256(decisions).hexdigest())
    with pytest.raises(adapter.SourceError, match="invalid posthoc seal"):
        adapter.read_posthoc_050(changed, token, period=1, cutoff_us=cutoff_us,
                                 source_frame_id=frame_id, horizon_us=400000, decision=b"tampered")
    future, post_io = adapter.read_posthoc_050(changed, token, period=1, cutoff_us=cutoff_us,
                                               source_frame_id=frame_id, horizon_us=400000, decision=decisions)
    assert len(future) == 10 and all(row.time_us > cutoff_us for row in future)
    assert post_io.logical_bytes == 10 * adapter.ROW.size
