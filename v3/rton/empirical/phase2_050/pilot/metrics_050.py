"""Summarize only acknowledged 043 evidence."""
from collections import Counter

from .protocol_050 import Blocked, HZ


def _witness_metrics(rows):
    strict = []
    hold_failures = perturbed_checks = comparable = 0
    for plan in rows:
        shared = set(plan["joint_witnesses"])
        if any(not shared.issubset(block) for block in plan["block_witnesses"]):
            raise Blocked("JOINT_WITNESS_PARITY_FAILURE")
        if plan["E"] == "VALID" and plan["relaxed_E"] != "VALID":
            raise Blocked("CERTIFIED_WITNESS_PARITY_FAILURE")
        if plan["E"] == "INVALID" and plan["relaxed_E"] == "VALID" and plan["pass_count"] == 2:
            strict.append({"plan_id": plan["plan_id"], "block_witnesses": plan["block_witnesses"]})
        for pair in plan["pairs"]:
            comparable += (pair["certified_status"] != "UNKNOWN" and
                           all(b["status"] != "UNKNOWN" for b in pair["blocks"]))
            if pair["world_id"] != "nominal" and pair["certified_evaluation_phase"] == "EVALUATED":
                perturbed_checks += 1
                reason = str(pair["certified_reason"]).lower()
                hold_failures += ("ball does not equal holder" in reason or "reception centres differ" in reason)
    return {"strict_witnesses": strict, "comparable_complete_pairs": comparable,
            "joint_and_relaxed_decisive_plans": sum(
                row["E"] != "UNKNOWN" and row["relaxed_E"] != "UNKNOWN" for row in rows),
            "nonempty_universe": bool(rows), "perturbed_pairs_evaluated": perturbed_checks,
            "hold_or_reception_equality_failures": hold_failures,
            "equality_degeneracy_over_95_percent": hold_failures * 100 > 95 * perturbed_checks}


def horizon_reports(ledger, stop_reason):
    reports = {}
    for horizon in HZ:
        state = ledger.horizons_state[horizon]
        result = ledger.materialize_partial_evaluation(horizon, stop_reason=stop_reason)
        complete = state["horizon_complete_payload"] is not None
        report = {
            "complete": complete, "universe_state": state["plan_universe_state"],
            "admitted": state["admitted"], "candidates": state["candidate_ledger"],
            "admission": state["admission"], "stage_timings_s": state["stage_timings_s"],
            "interrupted_enumeration_counts": None if state["plan_universe_complete"] else
            {"considered_observed": state["enum_considered"], "eligible_observed": state["enum_eligible"]},
            "evaluation": None,
        }
        if result is not None:
            evidence = result["ledger"]
            if complete:
                final = state["horizon_complete_payload"]["matched_metrics"]
                counts = evidence["matrix_parity"]
                if (final["joint_pairs_checked"], final["baseline_pairs_attempted"],
                    final["baseline_blocks_attempted"]) != (
                        counts["certified_pairs_checked"], counts["baseline_pairs_attempted"],
                        counts["baseline_blocks_attempted"]):
                    raise Blocked("FINAL_MATRIX_COUNT_MISMATCH")
                report["matched_metrics"] = final
            report["partial"] = not complete
            report["evaluation"] = evidence
            rows = evidence["per_plan_witness_ledger"]
            report["status_counts"] = {key: dict(Counter(row[key] for row in rows))
                                       for key in ("E", "R", "joint_E", "relaxed_E")}
            report.update(_witness_metrics(rows))
        reports[horizon] = report
    return reports


def aggregate_caps(anchors):
    totals = Counter()
    for anchor in anchors:
        for horizon in anchor["horizons"].values():
            if horizon["evaluation"] is None:
                continue
            matrix = horizon["evaluation"]["matrix_parity"]
            for key in ("certified_pairs_checked", "baseline_pairs_attempted", "baseline_blocks_attempted"):
                totals[key] += matrix[key]
            if matrix["expected_scheduled_pairs"] > 576 or matrix["expected_relaxed_blocks"] > 1152:
                raise Blocked("HORIZON_COMPARISON_CAP_VIOLATION")
    if (len(anchors) > 10 or totals["certified_pairs_checked"] > 17_280 or
            totals["baseline_pairs_attempted"] > 17_280 or totals["baseline_blocks_attempted"] > 34_560):
        raise Blocked("AGGREGATE_COMPARISON_CAP_VIOLATION")
    return dict(totals)
