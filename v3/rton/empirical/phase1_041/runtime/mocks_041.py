"""Independently derived mock A/B implementations for local orchestration selftests only."""

from __future__ import annotations

import copy
from typing import Any, Callable, Dict, Mapping, Optional, Sequence

from v3.rton.baselines.production_adapter import block_check, compare_production
from v3.rton.empirical.phase1_041.runtime.resolver_041 import (
    legacy_build_candidates_adapter,
)
from v3.rton.engine import contract_v1_1 as engine_contract
from v3.rton.integration.certified_v1_1 import evaluate_execution, evaluate_network


def mock_build_candidates(
    bundle: Mapping[str, Any],
    *,
    max_candidates: int = 64,
    exclusion_sink: Optional[Callable[[Dict[str, Any]], None]] = None,
    rank_fn: Optional[Callable[[str, str], str]] = None,
    checkpoint: Optional[Callable[..., None]] = None,
) -> Dict[str, Any]:
    """Mock B calling checkpoint on schedules via legacy_build_candidates_adapter."""
    if checkpoint is not None:
        checkpoint(stage="enum", count=0)
    res = legacy_build_candidates_adapter(
        bundle,
        max_candidates=max_candidates,
        exclusion_sink=exclusion_sink,
        rank_fn=rank_fn,
        checkpoint=checkpoint,
    )
    return res


def mock_evaluate_matched(
    plans: Sequence[Mapping[str, Any]],
    worlds: Sequence[Mapping[str, Any]],
    config: Mapping[str, Any],
    *,
    max_pair_checks: Optional[int] = None,
    max_block_checks: Optional[int] = None,
    checkpoint: Optional[Callable[..., None]] = None,
    emit: Optional[Callable[[Dict[str, Any]], None]] = None,
) -> Dict[str, Any]:
    """Mock A evaluating pair-by-pair and streaming emit() events for interruption tests."""
    plans_list = copy.deepcopy(list(plans))
    worlds_list = copy.deepcopy(list(worlds))
    cfg = copy.deepcopy(dict(config))
    if max_pair_checks is not None and max_pair_checks != cfg.get("max_pair_checks"):
        cfg["max_pair_checks"] = max(1, int(max_pair_checks))

    # Stream per-pair certified and per-block baseline results incrementally BEFORE final assembly
    pairs_used = 0
    blocks_used = 0
    eff_mpc = cfg["max_pair_checks"] if max_pair_checks is None else max_pair_checks

    for p in plans_list:
        for w in worlds_list:
            if checkpoint is not None:
                checkpoint(stage="eval_pair", plan_id=p["id"], world_id=w["id"])
            if pairs_used >= eff_mpc:
                c_res = {"status": "UNKNOWN", "reason": "pair cap reached", "evidence": {}}
            else:
                from v3.rton.physics.certified_v1_1 import check_control, check_flight

                c_res = evaluate_execution(p, w, cfg, flight_check=check_flight, control_check=check_control)
                pairs_used += 1
            if emit is not None:
                emit(
                    {
                        "type": "pair_result",
                        "plan_id": p["id"],
                        "world_id": w["id"],
                        "status": c_res["status"],
                        "reason": c_res.get("reason", ""),
                    }
                )
            for bi in range(len(p["passes"])):
                if checkpoint is not None:
                    checkpoint(stage="eval_block", plan_id=p["id"], world_id=w["id"], block_index=bi)
                if pairs_used > eff_mpc or (max_block_checks is not None and blocks_used >= max_block_checks):
                    b_res = {"status": "UNKNOWN", "reason": "cap"}
                else:
                    blocks_used += 1
                    b_res = block_check(p, w, cfg, bi)
                if emit is not None:
                    emit(
                        {
                            "type": "block_result",
                            "plan_id": p["id"],
                            "world_id": w["id"],
                            "block_index": bi,
                            "status": b_res["status"],
                            "reason": b_res.get("reason", ""),
                        }
                    )

    joint = evaluate_network(copy.deepcopy(plans_list), copy.deepcopy(worlds_list), copy.deepcopy(cfg))
    baseline = compare_production(
        copy.deepcopy(plans_list),
        copy.deepcopy(worlds_list),
        copy.deepcopy(cfg),
        max_pair_checks=eff_mpc,
        max_block_checks=max_block_checks,
    )
    engine_contract.validate_config(cfg)
    return {
        "joint": joint,
        "baseline": baseline,
        "metrics": {
            "adapter": "mock_041",
            "certified_pairs_checked": joint["pairs_checked"],
            "baseline_pairs_attempted": baseline["pairs_attempted"],
            "baseline_blocks_attempted": baseline["blocks_attempted"],
        },
    }


__all__ = ["mock_build_candidates", "mock_evaluate_matched"]
