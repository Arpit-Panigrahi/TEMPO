import json

import pytest

from v3.rton.empirical.phase1_042.runtime.test_events_042 import sample
from v3.rton.empirical.phase1_043.runtime.batch_043 import EventMapper, encode_batch, parse_ack


def test_failed_batch_leaves_mapper_unchanged():
    fixture, events, _ = sample()
    sources = json.loads(json.dumps(events))
    mapper = EventMapper(fixture["plans"], [w["id"] for w in fixture["worlds"]])
    with pytest.raises(ValueError):
        mapper.preview([sources[0], {**sources[1], "block_index": 99}])
    assert mapper.sequence == 0 and not mapper.started
    trial, mapped = mapper.preview(sources)
    assert trial.done and mapper.sequence == 0
    assert [event["source"] for event in mapped] == sources


def test_ack_binds_exact_frame():
    frame = encode_batch("1/1", 1, [b'{}'])
    with pytest.raises(ValueError):
        parse_ack(b'{"ack":1}', frame, 1)

from v3.rton.empirical.phase1_041.runtime.ledger_041 import EXPECTED_WORLD_IDS, IpcTamperError
from v3.rton.empirical.phase1_043.runtime.batch_043 import ack_bytes, encode
from v3.rton.empirical.phase1_043.runtime.ledger_043 import CheckpointLedger, replay_journal


def make_ledger(path, ledger_type=CheckpointLedger):
    ledger = ledger_type(journal_path=path, allowed_horizons=("1/1",))
    controls = [
        {"type": "worker_started", "pid": 1},
        {"type": "plans_universe", "horizon_s": "1/1", "plans": [{"id": "plan_north", "pass_count": 2}]},
        {"type": "stage", "horizon_s": "1/1", "stage": "stage4_admission", "admitted": True},
        {"type": "stage", "horizon_s": "1/1", "stage": "stage5_evaluation", "status": "started"},
    ]
    for event in controls:
        ledger.append_raw_line(encode(event))
    return ledger


def early_events():
    _, events, _ = sample()
    worlds = list(EXPECTED_WORLD_IDS)
    start = {
        **events[0], "plan_ids": ["plan_north"], "plan_count": 1, "world_ids": worlds,
        "world_count": len(worlds), "baseline_world_keys": [["id", wid] for wid in worlds],
    }
    block = {**events[1], "world_id": worlds[0], "baseline_world_key": ["id", worlds[0]]}
    return start, block


def frame(first, *events):
    return encode_batch("1/1", first, [encode(e) for e in events])


@pytest.mark.parametrize("fault", ["order", "duplicate_key", "float", "bool", "bad_status"])
def test_bad_second_event_has_no_phantom_progress(tmp_path, fault):
    path = tmp_path / "checkpoint.log"
    ledger = make_ledger(path)
    start, block = early_events()
    first = frame(1, start)
    sent = []
    ledger.acknowledge = sent.append
    ledger.append_raw_line(first)
    good_prefix = path.read_bytes()
    bad = {
        "order": {**block, "block_index": 2},
        "float": {**block, "second_terminal_coordinate": [1.0, 2]},
        "bool": {**block, "world_index": False},
        "bad_status": {**block, "block_result": {"status": "DONE", "reason": ""}},
    }
    other = {**block, "block_index": 1, "blocks_attempted": 2}
    encoded = frame(2, block, bad.get(fault, other))
    if fault == "duplicate_key":
        encoded = encoded.replace(b'"block_index":1', b'"block_index":1,"block_index":1')
    with pytest.raises(IpcTamperError):
        ledger.append_raw_line(encoded)
    assert sent == [ack_bytes(first, 1)]
    assert ledger.mappers["1/1"].sequence == 1
    assert not ledger.horizons_state["1/1"]["block_results"]
    assert path.read_bytes() == good_prefix
    for invalid in (first, frame(3, block), encode({"type": "horizon_complete", "horizon_s": "1/1", "result": {}})):
        with pytest.raises(IpcTamperError):
            ledger.append_raw_line(invalid)
    ledger.append_raw_line(frame(2, block))
    assert len(ledger.horizons_state["1/1"]["block_results"]) == 1


def test_crash_before_persistence_leaves_no_ack_or_progress(tmp_path):
    class CrashBeforeWrite(CheckpointLedger):
        def _persist(self, payload, event_count):
            if self.acknowledge is not None:
                raise OSError("simulated writer failure before persistence")
            super()._persist(payload, event_count)

    path = tmp_path / "checkpoint.log"
    ledger = make_ledger(path, CrashBeforeWrite)
    sent = []
    ledger.acknowledge = sent.append
    with pytest.raises(OSError):
        ledger.append_raw_line(frame(1, *early_events()))
    assert not sent and not ledger.mappers
    _, sources = replay_journal(path, ledger.summary()["durable_journal_sha256"], allowed_horizons=("1/1",))
    assert sources["1/1"] == []


def test_lost_ack_after_persistence_and_torn_tail(tmp_path):
    path = tmp_path / "checkpoint.log"
    ledger = make_ledger(path)

    def lost(_):
        raise BrokenPipeError("simulated interruption after persistence")

    ledger.acknowledge = lost
    events = early_events()
    with pytest.raises(BrokenPipeError):
        ledger.append_raw_line(frame(1, *events))
    digest = ledger.summary()["durable_journal_sha256"]
    replay, sources = replay_journal(path, digest, allowed_horizons=("1/1",))
    assert sources["1/1"] == json.loads(json.dumps(events))
    assert replay.head_sha256 == ledger.head_sha256
    assert replay.horizons_state["1/1"]["block_results"] == ledger.horizons_state["1/1"]["block_results"]
    with path.open("ab") as stream:
        stream.write(b"interrupted")
    with pytest.raises(ValueError, match="Torn"):
        replay_journal(path, None, allowed_horizons=("1/1",))
    with pytest.raises(ValueError, match="Stale"):
        replay_journal(path, digest, recover_torn_tail=True, allowed_horizons=("1/1",))
    replay, sources = replay_journal(path, None, recover_torn_tail=True, allowed_horizons=("1/1",))
    assert replay.head_sha256 == ledger.head_sha256 and len(sources["1/1"]) == 2


def test_duplicate_acks_cannot_advance_next_frame():
    first = frame(1, early_events()[0])
    second = frame(2, early_events()[1])
    parse_ack(ack_bytes(first, 1) + b"\n", first, 1)
    with pytest.raises(ValueError):
        parse_ack(ack_bytes(first, 1) + b"\n", second, 2)


@pytest.mark.parametrize("caps", [(0, 0), (1, 0), (2, 1)])
def test_exact_cap_events_are_retained_without_computation(caps):
    from v3.rton.empirical.phase1_041.evaluation.optimized_041 import evaluate_matched

    fixture, _, _ = sample()
    events = []
    finished = evaluate_matched(
        fixture["plans"], fixture["worlds"], fixture["config"],
        max_pair_checks=caps[0], max_block_checks=caps[1], emit=events.append,
    )
    mapper = EventMapper(fixture["plans"], [world["id"] for world in fixture["worlds"]])
    trial, mapped = mapper.preview(json.loads(json.dumps(events)))
    assert trial.done
    assert sum(event["type"] == "pair_result" for event in mapped) == finished["joint"]["pairs_checked"]
    assert sum(event["type"] == "block_result" for event in mapped) == finished["baseline"]["blocks_attempted"]
    assert all(event["computed"] is False for event in mapped if event["source"].get("capped"))
