import copy
import pytest
from v3.rton.oracle import fixtures
from v3.rton.empirical.phase1_041.evaluation.optimized_041 import evaluate_matched
from v3.rton.empirical.phase1_042.runtime.events_042 import EventMapper


def sample():
    f = fixtures.build_hidden_info_two_plans_fixture()
    events = []
    result = evaluate_matched(f["plans"], f["worlds"], f["config"], emit=events.append)
    return f, events, result


def test_actual_optimized_events_lossless():
    f, events, result = sample()
    mapper = EventMapper(f["plans"], [w["id"] for w in f["worlds"]])
    mapped = [mapper.accept(e) for e in events]
    assert len(mapped) == len(events)
    assert [m["source"] for m in mapped] == events
    assert sum(m["type"] == "pair_result" for m in mapped) == result["joint"]["pairs_checked"]
    assert sum(m["type"] == "block_result" for m in mapped) == result["baseline"]["blocks_attempted"]


@pytest.mark.parametrize("mutation", ["unknown", "order", "identity", "status", "duplicate"])
def test_fail_closed(mutation):
    f, events, _ = sample()
    mapper = EventMapper(f["plans"], [w["id"] for w in f["worlds"]])
    mapper.accept(events[0])
    e = copy.deepcopy(events[1])
    if mutation == "unknown": e["event_type"] = "mystery"
    if mutation == "order": e["block_index"] = 1
    if mutation == "identity": e["plan_id"] = "fake"
    if mutation == "status": e["block_result"]["status"] = "SUCCESS"
    if mutation == "duplicate": mapper.accept(e)
    with pytest.raises(ValueError): mapper.accept(e)


@pytest.mark.parametrize("pair_cap,block_cap", [(0,0),(1,0),(1,1),(1,2),(100,0),(100,None)])
def test_caps_and_lost_final_event(pair_cap, block_cap):
    from v3.rton.empirical.phase1_041.evaluation.optimized_041 import reconstruct_partial_results
    f = fixtures.build_hidden_info_two_plans_fixture()
    events = []
    result = evaluate_matched(f["plans"], f["worlds"], f["config"], max_pair_checks=pair_cap, max_block_checks=block_cap, emit=events.append)
    mapper = EventMapper(f["plans"], [w["id"] for w in f["worlds"]])
    mapped = [mapper.accept(e) for e in events]
    assert sum(e["type"] == "pair_result" for e in mapped) == result["joint"]["pairs_checked"]
    assert sum(e["type"] == "block_result" for e in mapped) == result["baseline"]["blocks_attempted"]
    reconstructed = reconstruct_partial_results(events[:-1], f["plans"], f["worlds"], f["config"], max_pair_checks=pair_cap, max_block_checks=block_cap)
    assert reconstructed["incomplete"] is True
    assert mapper.done is True
    partial = EventMapper(f["plans"], [w["id"] for w in f["worlds"]])
    for event in events[:-1]: partial.accept(event)
    assert partial.done is False


def test_journal_stale_tamper_and_malformed(tmp_path):
    import hashlib
    from v3.rton.empirical.phase1_042.runtime.ledger_042 import verify_journal, CheckpointLedger
    from v3.rton.empirical.phase1_041.runtime.ledger_041 import IpcTamperError
    path = tmp_path / "journal.jsonl"
    path.write_bytes(b'{"type":"worker_started","pid":1}\n')
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    assert len(verify_journal(path, digest)) == 1
    path.write_bytes(path.read_bytes() + b'{}\n')
    with pytest.raises(ValueError): verify_journal(path, digest)
    ledger = CheckpointLedger(journal_path=tmp_path / "fresh", allowed_horizons=("1/1",))
    for raw in (b'{bad', b'[]', b'{"type":"x","type":"worker_started"}'):
        with pytest.raises(IpcTamperError): ledger.append_raw_line(raw, elapsed_s=0)
