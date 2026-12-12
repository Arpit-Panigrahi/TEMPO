"""Frozen schema and scientific parity reference for the checkpoint tests."""

from copy import deepcopy

import pytest

from v3.rton.baselines.production_adapter import compare_production
from v3.rton.empirical.phase1_041.evaluation.optimized_041 import (
    evaluate_matched,
    reconstruct_partial_results,
)
from v3.rton.empirical.phase1_042.acceptance.parity_042 import (
    assert_baseline_parity,
    assert_joint_parity,
    verify_event_stream_order_and_semantics,
)
from v3.rton.integration.certified_v1_1 import evaluate_network
from v3.rton.oracle.fixtures import build_hidden_info_two_plans_fixture


@pytest.fixture(scope="module")
def reference():
    fixture = build_hidden_info_two_plans_fixture()
    inputs = tuple(fixture[key] for key in ("plans", "worlds", "config"))
    events = []
    result = evaluate_matched(*deepcopy(inputs), emit=events.append)
    return inputs, events, result


def test_frozen_witness_results_and_order(reference):
    inputs, events, optimized = reference
    joint = evaluate_network(*deepcopy(inputs))
    baseline = compare_production(*deepcopy(inputs))
    assert_joint_parity(joint, optimized["joint"])
    assert_baseline_parity(baseline, optimized["baseline"])
    verify_event_stream_order_and_semantics(
        events, plans=inputs[0], worlds=inputs[1], frozen_joint=joint,
        frozen_baseline=baseline,
    )


def test_crash_after_block_keeps_pair_unknown(reference):
    inputs, events, optimized = reference
    assert [e["event_type"] for e in events[:2]] == ["matrix_started", "block_completed"]
    partial = reconstruct_partial_results(events[:2], *deepcopy(inputs))
    assert partial["incomplete"] and partial["completed_pairs"] == 0
    assert partial["completed_blocks"] == partial["baseline"]["blocks_attempted"] == 1
    assert partial["joint"]["pairs_checked"] == 0 < optimized["joint"]["pairs_checked"]


def test_last_record_is_required_for_matrix_completion(reference):
    inputs, events, optimized = reference
    assert events[-1]["event_type"] == "matrix_completed"
    uncommitted = reconstruct_partial_results(events[:-1], *deepcopy(inputs))
    committed = reconstruct_partial_results(events, *deepcopy(inputs))
    assert uncommitted["incomplete"] and not committed["incomplete"]
    assert uncommitted["joint"] == committed["joint"]
    assert_joint_parity(optimized["joint"], committed["joint"])
    assert_baseline_parity(optimized["baseline"], committed["baseline"])


def test_capped_records_cannot_count_as_computed(reference):
    inputs, _, _ = reference
    events = []
    evaluate_matched(*deepcopy(inputs), max_pair_checks=0, max_block_checks=0, emit=events.append)
    capped_pairs = [event for event in events if event["event_type"] == "pair_completed"]
    assert capped_pairs and all(event["capped"] for event in capped_pairs)
    assert {event["joint_pair"]["status"] for event in capped_pairs} == {"UNKNOWN"}
    result = reconstruct_partial_results(
        events[:-1], *deepcopy(inputs), max_pair_checks=0, max_block_checks=0,
    )
    assert result["incomplete"]
    assert result["joint"]["pairs_checked"] == result["baseline"]["blocks_attempted"] == 0
