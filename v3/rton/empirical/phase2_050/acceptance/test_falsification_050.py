"""Independent exact fixtures for quantifiers, block ownership and cap censoring."""
import pytest

from v3.rton.baselines.production_adapter import compare_production
from v3.rton.empirical.phase1_041.evaluation.optimized_041 import evaluate_matched
from v3.rton.integration.certified_v1_1 import evaluate_network
from v3.rton.oracle.fixtures import build_dwell_and_hold_failure_fixtures


@pytest.mark.parametrize(("order", "first_block", "second_block"), [
    (("world_contact_during_dwell", "world_contact_during_final_hold"), "INVALID", "VALID"),
    (("world_contact_during_final_hold", "world_contact_during_dwell"), "VALID", "INVALID"),
])
def test_disjoint_block_witnesses_and_fixed_world_extension(order, first_block, second_block):
    fixture = build_dwell_and_hold_failure_fixtures()
    plan = fixture["plan_valid_2pass"]
    worlds = [fixture[key] for key in order]
    config = fixture["config"]
    one = compare_production([plan], worlds[:1], config)["plans"][plan["id"]]
    assert one["block_E"] == (first_block, second_block)
    two = compare_production([plan], worlds, config)["plans"][plan["id"]]
    assert (two["joint_E"], two["relaxed_E"]) == ("INVALID", "VALID")
    assert two["block_E"] == ("VALID", "VALID")
    three = worlds + [fixture["world_clean"]]
    result = evaluate_matched([plan], three, config)
    assert result["joint"] == evaluate_network([plan], three, config)
    assert result["baseline"] == compare_production([plan], three, config)
    row = result["baseline"]["plans"][plan["id"]]
    assert (row["joint_E"], row["relaxed_E"]) == ("VALID", "VALID")
    joint = result["joint"]["plans"][0]
    assert joint["E"] == "VALID" and joint["R"] == "INVALID"


@pytest.mark.parametrize("budget", [1, 2, 3])
def test_incomplete_matched_pairs_remain_unknown(budget):
    fixture = build_dwell_and_hold_failure_fixtures()
    plan = fixture["plan_valid_2pass"]
    worlds = [fixture[key] for key in (
        "world_contact_during_dwell", "world_contact_during_final_hold", "world_clean"
    )]
    config = {**fixture["config"], "max_pair_checks": budget}
    result = evaluate_matched([plan], worlds, config, max_pair_checks=budget, max_block_checks=budget * 2)
    assert result["joint"] == evaluate_network([plan], worlds, config)
    assert result["baseline"] == compare_production(
        [plan], worlds, config, max_pair_checks=budget, max_block_checks=budget * 2
    )
    assert result["joint"]["pairs_checked"] == budget
    assert result["joint"]["capped_pairs"] == 3 - budget
    assert sorted(pair["status"] for pair in result["joint"]["plans"][0]["pairs"]) == sorted(
        ["INVALID"] * min(budget, 2) + ["VALID"] * (budget == 3) + ["UNKNOWN"] * (3 - budget)
    )

