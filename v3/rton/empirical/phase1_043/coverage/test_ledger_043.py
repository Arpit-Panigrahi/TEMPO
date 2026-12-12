"""Exercise the durable receiver at the actual R11/R12 evaluation boundary."""

import hashlib
from importlib import import_module
import json

import pytest

from v3.rton.baselines.production_adapter import compare_production
from v3.rton.empirical.acceptance.provenance_039 import compute_canonical_sha256
from v3.rton.empirical.phase1_041.candidates.optimized_041 import build_candidates
from v3.rton.empirical.phase1_041.evaluation.optimized_041 import evaluate_matched
from v3.rton.empirical.phase1_041.runtime.ledger_041 import IpcBudgetExceededError, IpcTamperError
from v3.rton.empirical.phase1_042.acceptance.fixtures_042 import build_synthetic_world_bundle
from v3.rton.empirical.phase1_042.acceptance.parity_042 import verify_partial_ledger_against_frozen
from v3.rton.empirical.phase1_042.acceptance.test_acceptance_042 import _plans_meta_from_bundle
from v3.rton.empirical.phase1_043.coverage.test_runtime_043 import PREFIX, batch, verified_release
from v3.rton.integration.certified_v1_1 import evaluate_network


HORIZON = "2/5"


@pytest.fixture
def receiver(verified_release):
    return import_module(PREFIX + "ledger_043")


@pytest.fixture(scope="module")
def universe():
    roster = {"home_01": "home", "home_02": "home", "away_01": "away"}
    positions = {"home_01": "0/1", "home_02": "2/1", "away_01": "15/1"}
    states = {pid: {"x_m": x, "y_m": "0/1", "vx_mps": "0/1", "vy_mps": "0/1"}
              for pid, x in positions.items()}
    bundle = build_synthetic_world_bundle(
        roster=roster, nominal_states=states, horizon_s=HORIZON,
    )
    candidates = build_candidates(bundle, max_candidates=2)
    inputs = candidates["plans"], bundle["worlds"], bundle["config"]
    assert inputs[0]
    events = []
    evaluate_matched(*inputs, emit=events.append)
    controls = [
        {"type": "worker_started", "pid": 1, "anchor_key": bundle["anchor_key"]},
        {"type": "plans_universe", "horizon_s": HORIZON,
         "plans": _plans_meta_from_bundle(candidates["plans"], bundle),
         "candidate_ledger": candidates["ledger"],
         "candidate_bundle_digest_sha256": compute_canonical_sha256(candidates)},
        {"type": "stage", "horizon_s": HORIZON, "stage": "stage4_admission",
         "status": "completed", "admitted": True, "admission": {"admitted": True}},
        {"type": "stage", "horizon_s": HORIZON, "stage": "stage5_evaluation", "status": "started"},
    ]
    return inputs, json.loads(json.dumps(events)), controls


def new_receiver(receiver, batch, tmp_path, controls=(), **kwargs):
    journal = tmp_path / "journal"
    ledger = receiver.CheckpointLedger(journal_path=journal, allowed_horizons=(HORIZON,), **kwargs)
    for row in controls:
        ledger.append_raw_line(batch.encode(row))
    return ledger, journal


def frame(batch, first, events):
    return batch.encode_batch(HORIZON, first, [batch.encode(event) for event in events])


@pytest.mark.parametrize("error", ["truncated", "duplicate_key", "list", "delimiter",
                                  "empty", "out_of_order", "partial_transaction", "float",
                                  "bool_counter", "wrong_horizon", "premature_complete"])
def test_malformed_receiver_frame_never_commits(receiver, batch, universe, tmp_path, error):
    _, events, controls = universe
    ledger, journal = new_receiver(receiver, batch, tmp_path, controls)
    acks = []
    ledger.acknowledge = acks.append
    start = frame(batch, 1, events[:1])
    malformed = {
        "truncated": start[:-1],
        "duplicate_key": start.replace(b'"first":1', b'"first":1,"first":1'),
        "list": b"[]",
        "delimiter": start + b"\n",
        "empty": frame(batch, 1, []),
        "out_of_order": frame(batch, 2, events[:1]),
        "partial_transaction": frame(batch, 1, [events[0], {**events[1], "block_index": 99}]),
        "float": frame(batch, 1, [{**events[0], "plan_count": 1.0}]),
        "bool_counter": frame(batch, 1, [{**events[0], "plan_count": True}]),
        "wrong_horizon": start.replace(b"2/5", b"1/1", 1),
        "premature_complete": batch.encode({"type": "horizon_complete", "horizon_s": HORIZON}),
    }[error]
    before = ledger.summary(), journal.read_bytes()
    with pytest.raises(IpcTamperError):
        ledger.append_raw_line(malformed)
    assert not acks and (ledger.summary(), journal.read_bytes()) == before
    ledger.append_raw_line(start)
    assert acks == [batch.ack_bytes(start, 1)]
    with pytest.raises(IpcTamperError):
        ledger.append_raw_line(start)
    assert acks == [batch.ack_bytes(start, 1)]


def test_receiver_rejects_unadmitted_and_capped_frames(receiver, batch, universe, tmp_path):
    _, events, controls = universe
    ledger, _ = new_receiver(receiver, batch, tmp_path, controls[:2], expected_caps=(99, 99))
    start = frame(batch, 1, events[:1])
    with pytest.raises(IpcTamperError, match="admitted"):
        ledger.append_raw_line(start)
    for row in controls[2:]:
        ledger.append_raw_line(batch.encode(row))
    with pytest.raises(IpcTamperError, match="caps"):
        ledger.append_raw_line(start)
    assert not ledger.mappers


def test_receiver_budgets_count_sources_not_frames(receiver, batch, universe, tmp_path):
    _, events, controls = universe
    ledger, _ = new_receiver(receiver, batch, tmp_path, controls, max_events=len(controls) + 1)
    with pytest.raises(IpcBudgetExceededError, match="event budget"):
        ledger.append_raw_line(frame(batch, 1, events[:2]))
    with pytest.raises(IpcBudgetExceededError, match="byte budget"):
        ledger.append_raw_line(b" " * (ledger.max_line_bytes + 1))
    assert ledger.entry_count == len(controls)


def test_caps_preserve_unknown_source_without_inventing_counts(receiver, batch, universe, tmp_path):
    inputs, _, controls = universe
    events = []
    evaluate_matched(*inputs, max_pair_checks=1, max_block_checks=1, emit=events.append)
    events = json.loads(json.dumps(events))
    ledger, journal = new_receiver(receiver, batch, tmp_path, controls, expected_caps=(1, 1))
    for begin in range(0, len(events), batch.MAX_BATCH_EVENTS):
        ledger.append_raw_line(frame(batch, begin + 1, events[begin:begin + batch.MAX_BATCH_EVENTS]))
    summary = ledger.summary()
    recovered, sources = receiver.replay_journal(
        journal, summary["durable_journal_sha256"],
        allowed_horizons=(HORIZON,), expected_caps=(1, 1),
    )
    assert recovered.mappers[HORIZON].done and sources[HORIZON] == events
    capped = [event for event in sources[HORIZON] if event.get("capped")]
    assert capped
    for event in capped:
        payload = event["block_result"] if event["event_type"] == "block_completed" else event["joint_pair"]
        assert payload["status"] == "UNKNOWN"
        assert "cap" in payload["reason"]
    matrix = recovered.materialize_partial_evaluation(HORIZON, stop_reason="TEST_CAP_EVIDENCE")
    assert matrix["ledger"]["matrix_parity"]["certified_pairs_checked"] == 1
    assert matrix["ledger"]["matrix_parity"]["baseline_blocks_attempted"] == 1


def test_ack_transport_loss_leaves_durable_partial_and_exact_bounds(receiver, batch, universe, tmp_path):
    inputs, events, controls = universe
    ledger, journal = new_receiver(receiver, batch, tmp_path, controls)
    first = frame(batch, 1, events[:2])

    def disconnected(ack):
        assert ack == batch.ack_bytes(first, 2)
        assert journal.read_bytes().endswith(first + b"\n")
        raise BrokenPipeError("synthetic ACK transport outage")

    ledger.acknowledge = disconnected
    with pytest.raises(BrokenPipeError):
        ledger.append_raw_line(first)
    digest = hashlib.sha256(journal.read_bytes()).hexdigest()
    recovered, sources = receiver.replay_journal(journal, digest, allowed_horizons=(HORIZON,))
    assert recovered.head_sha256 == ledger.head_sha256
    assert sources[HORIZON] == events[:2]
    stop = "PER_ANCHOR_WALLTIME_CAP_EXCEEDED"
    partial = recovered.materialize_partial_evaluation(HORIZON, stop_reason=stop)
    matrix = partial["ledger"]["matrix_parity"]
    assert matrix["baseline_blocks_attempted"] == 1
    assert matrix["certified_pairs_checked"] == 0
    assert verify_partial_ledger_against_frozen(
        partial, plans=inputs[0], worlds=inputs[1],
        frozen_joint=evaluate_network(*inputs), frozen_baseline=compare_production(*inputs),
        stop_reason=stop,
    )["bounds_sound"]


def test_replay_rejects_torn_chain_and_stale_digest(receiver, batch, universe, tmp_path):
    _, events, controls = universe
    ledger, journal = new_receiver(receiver, batch, tmp_path, controls)
    ledger.append_raw_line(frame(batch, 1, events[:2]))
    raw = journal.read_bytes()
    torn = tmp_path / "torn"
    torn.write_bytes(raw + b"0" * 32)
    with pytest.raises(ValueError, match="Torn"):
        receiver.replay_journal(torn, None, allowed_horizons=(HORIZON,))
    recovered, events_by_horizon = receiver.replay_journal(
        torn, None, allowed_horizons=(HORIZON,), recover_torn_tail=True,
    )
    assert recovered.head_sha256 == ledger.head_sha256
    assert events_by_horizon[HORIZON] == events[:2]
    bad = tmp_path / "bad_chain"
    bad.write_bytes(b"Z" + raw[1:])
    with pytest.raises(ValueError, match="chain"):
        receiver.replay_journal(bad, None, allowed_horizons=(HORIZON,))
    with pytest.raises(ValueError, match="Stale"):
        receiver.replay_journal(journal, "0" * 64, allowed_horizons=(HORIZON,))


def test_journal_creation_failure_is_terminal_and_never_acknowledged(receiver, batch, universe, tmp_path):
    _, _, controls = universe
    ledger, journal = new_receiver(receiver, batch, tmp_path)
    journal.write_bytes(b"existing owner evidence")
    acks = []
    ledger.acknowledge = acks.append
    with pytest.raises(FileExistsError):
        ledger.append_raw_line(batch.encode(controls[0]))
    with pytest.raises(OSError, match="no longer writable"):
        ledger.append_raw_line(batch.encode(controls[0]))
    assert ledger.entry_count == 0 and ledger.worker_started is None and not acks
    assert journal.read_bytes() == b"existing owner evidence"
