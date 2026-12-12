"""R10 enumeration body for the Phase 2 source-aware validated entry point.

The frozen R10 entry point couples its validation and enumeration. This additive
copy reuses the R10 plan, schedule, witness and rank primitives and preserves the
enumeration body so no real input passes through its synthetic admission gate.
"""

import hashlib
import heapq
import json
from fractions import Fraction as F
from typing import Any, Dict, List, Optional, Tuple

from v3.rton.empirical.scenarios.candidates_040 import (
    EXCLUSION_WITNESS_CAP, PROPOSAL_ORIGIN_MEASUREMENT_DERIVED,
    RANKING_SEED, SPEC_VERSION, _WorstTopEntry, _flight_with_witness,
    _to_json_native, canonical, canonical_first_action_key, digest, fmt,
    make_plan, position, q, schedules,
)

CANDIDATE_SCHEMA = "rton.empirical.candidate_bundle.v050"


def enumerate_candidates(bundle, h, a, roster, states, *, max_candidates, checkpoint):
    """Enumerate over a canonical world built from a validated Phase 2 prefix."""
    provenance = bundle["provenance"]
    pref_digest = provenance["source_prefix_digest"]
    regime = provenance["estimator_regime"]
    admission_review = provenance["admission_review"]
    anchor_key = bundle["anchor_key"]
    config_native = _to_json_native(bundle["config"])
    config_digest_sha256 = digest(canonical(config_native))
    world_bundle_digest_sha256 = digest(canonical(bundle))
    horizon_str = fmt(h)

    n = int(h * 20)
    actors = sorted(k for k in roster if roster[k] == roster[a])
    t_fracs = [F(idx, 20) for idx in range(n + 1)]
    t_strs = [fmt(tf) for tf in t_fracs]
    pos_grid: Dict[str, List[Tuple[F, F]]] = {
        actor: [position(states[actor], tf) for tf in t_fracs] for actor in actors
    }
    vel_map: Dict[str, Tuple[F, F]] = {actor: states[actor][2:] for actor in actors}

    flight_cache: Dict[Tuple[str, str, int, int], Optional[Tuple[str, Dict[str, Any], str]]] = {}
    dwell_witness_cache: Dict[Tuple[str, int, int], Tuple[Dict[str, Any], str]] = {}
    chain_json_cache: Dict[Tuple[str, ...], str] = {}

    def _get_chain_json(chain: Tuple[str, ...]) -> str:
        cached = chain_json_cache.get(chain)
        if cached is None:
            cached = canonical(list(chain))
            chain_json_cache[chain] = cached
        return cached

    def _eval_flight(sender: str, receiver: str, ti: int, ui: int, pass_idx: int) -> Optional[Tuple[str, Dict[str, Any], str]]:
        ck = (sender, receiver, ti, ui)
        if ck in flight_cache:
            cached = flight_cache[ck]
            if cached is None:
                return None
            reason_c, wit_c, _ = cached
            if wit_c["pass_index"] == pass_idx:
                return cached
            wit_adj = {**wit_c, "pass_index": pass_idx}
            return reason_c, wit_adj, canonical(wit_adj)
        res = _flight_with_witness(
            pos_grid[sender][ti],
            pos_grid[receiver][ui],
            vel_map[receiver],
            t_fracs[ui] - t_fracs[ti],
            pass_index=pass_idx,
            passer=sender,
            receiver=receiver,
            release_str=t_strs[ti],
            receive_str=t_strs[ui],
        )
        if res is None:
            flight_cache[ck] = None
            return None
        reason_f, wit_f = res
        packed = (reason_f, wit_f, canonical(wit_f))
        flight_cache[ck] = packed
        return packed

    def _get_final_dwell_witness(u_last_i: int) -> Tuple[Dict[str, Any], str]:
        dk = ("FINAL_DWELL", u_last_i, n)
        cached = dwell_witness_cache.get(dk)
        if cached is None:
            wit = {
                "h": horizon_str,
                "lhs": t_strs[n - u_last_i],
                "predicate": "h - u_last >= min_dwell",
                "relation": "<",
                "rhs": "1/5",
                "u_last": t_strs[u_last_i],
            }
            cached = (wit, canonical(wit))
            dwell_witness_cache[dk] = cached
        return cached

    def _get_mid_dwell_witness(u1_i: int, t2_i: int) -> Tuple[Dict[str, Any], str]:
        dk = ("MID_DWELL", u1_i, t2_i)
        cached = dwell_witness_cache.get(dk)
        if cached is None:
            wit = {
                "lhs": t_strs[t2_i - u1_i],
                "predicate": "t2 - u1 >= min_dwell",
                "relation": "<",
                "rhs": "1/5",
                "t2": t_strs[t2_i],
                "u1": t_strs[u1_i],
            }
            cached = (wit, canonical(wit))
            dwell_witness_cache[dk] = cached
        return cached

    heap: List[_WorstTopEntry] = []
    considered = 0
    eligible = 0
    duplicates = 0
    duplicate_aliases: List[Dict[str, str]] = []
    seen_plan_ids: set[str] = set()
    exclusions: Dict[str, int] = {}
    exclusion_witnesses: Dict[str, List[Dict[str, Any]]] = {}
    exclusion_hasher = hashlib.sha256()

    for chain, idx_times in schedules(a, actors, n):
        if checkpoint is not None:
            checkpoint()
        considered += 1
        excl_reason: Optional[str] = None
        wit_obj: Optional[Dict[str, Any]] = None
        wit_json: Optional[str] = None

        if n - idx_times[-1][1] < 4:
            excl_reason = "FINAL_DWELL"
            wit_obj, wit_json = _get_final_dwell_witness(idx_times[-1][1])
        elif len(idx_times) == 2 and idx_times[1][0] - idx_times[0][1] < 4:
            excl_reason = "MID_DWELL"
            wit_obj, wit_json = _get_mid_dwell_witness(idx_times[0][1], idx_times[1][0])
        else:
            for p_idx, ((sender, receiver), (ti, ui)) in enumerate(zip(zip(chain, chain[1:]), idx_times)):
                f_res = _eval_flight(sender, receiver, ti, ui, p_idx)
                if f_res is not None:
                    excl_reason, wit_obj, wit_json = f_res
                    break

        if excl_reason is not None:
            exclusions[excl_reason] = exclusions.get(excl_reason, 0) + 1
            chain_json = _get_chain_json(chain)
            if len(idx_times) == 1:
                times_json = f'[["{t_strs[idx_times[0][0]]}","{t_strs[idx_times[0][1]]}"]]'
            else:
                times_json = (
                    f'[["{t_strs[idx_times[0][0]]}","{t_strs[idx_times[0][1]]}"],'
                    f'["{t_strs[idx_times[1][0]]}","{t_strs[idx_times[1][1]]}"]]'
                )
            line = f'{{"chain":{chain_json},"reason":"{excl_reason}","times":{times_json},"witness":{wit_json}}}\n'
            exclusion_hasher.update(line.encode("utf-8"))

            need_wit = len(exclusion_witnesses.get(excl_reason, [])) < EXCLUSION_WITNESS_CAP
            if need_wit:
                rec = {
                    "chain": list(chain),
                    "times": [[t_strs[ti], t_strs[ui]] for ti, ui in idx_times],
                    "reason": excl_reason,
                    "witness": wit_obj,
                }
                exclusion_witnesses.setdefault(excl_reason, []).append(rec)
            continue

        times_q = tuple((t_fracs[ti], t_fracs[ui]) for ti, ui in idx_times)
        plan = make_plan(
            a,
            chain,
            times_q,
            states,
            h,
            regime=regime,
            horizon_str=horizon_str,
            config_digest_sha256=config_digest_sha256,
        )
        serial = json.dumps(plan, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False)
        ident = digest(serial)
        eligible += 1
        if ident in seen_plan_ids:
            duplicates += 1
            if len(duplicate_aliases) < 64:
                duplicate_aliases.append({"id": ident, "chain": ",".join(chain)})
            continue
        seen_plan_ids.add(ident)

        if max_candidates == 0:
            continue
        rank_hex = digest(f"{RANKING_SEED}|{anchor_key}|{serial}")
        rank_int = int(rank_hex, 16)
        entry = _WorstTopEntry(rank_int, serial, ident, plan)
        if len(heap) < max_candidates:
            heapq.heappush(heap, entry)
        elif entry.sort_key() < heap[0].sort_key():
            heapq.heapreplace(heap, entry)

    selected = sorted(heap, key=lambda item: item.sort_key())
    plans = [{"id": item.ident, **item.plan} for item in selected]

    groups: Dict[str, Dict[str, Any]] = {}
    group_terminal_sets: Dict[str, set[Tuple[F, F]]] = {}
    for plan in plans:
        key_id, key = canonical_first_action_key(plan, config_native)
        grp = groups.get(key_id)
        if grp is None:
            grp = {
                "first_action_key": key,
                "plan_ids": [],
                "one_pass_plan_ids": [],
                "two_pass_plan_ids": [],
                "terminal_coordinates": [],
                "distinct_terminal_coordinate_count": 0,
            }
            groups[key_id] = grp
            group_terminal_sets[key_id] = set()
        grp["plan_ids"].append(plan["id"])
        if len(plan["passes"]) == 1:
            grp["one_pass_plan_ids"].append(plan["id"])
        else:
            grp["two_pass_plan_ids"].append(plan["id"])
            last_p = plan["passes"][-1]
            term_xy = position(states[last_p["receiver"]], q(last_p["receive"]))
            group_terminal_sets[key_id].add(term_xy)

    for key_id, grp in groups.items():
        sorted_coords = sorted(group_terminal_sets[key_id])
        grp["terminal_coordinates"] = [[fmt(cx), fmt(cy)] for cx, cy in sorted_coords]
        grp["distinct_terminal_coordinate_count"] = len(sorted_coords)

    sorted_exclusions = {k: exclusions[k] for k in sorted(exclusions)}
    sorted_witnesses = {k: exclusion_witnesses[k] for k in sorted(exclusion_witnesses)}
    excluded_count = sum(sorted_exclusions.values())

    return {
        "schema_version": CANDIDATE_SCHEMA,
        "status": "PROPOSALS_READY",
        "reason_codes": [],
        "plans": plans,
        "ledger": {
            "anchor_key": anchor_key,
            "horizon_s": horizon_str,
            "considered": considered,
            "eligible": eligible,
            "retained_count": len(plans),
            "excluded_count": excluded_count,
            "exclusions": sorted_exclusions,
            "exclusion_witness_cap_per_reason": EXCLUSION_WITNESS_CAP,
            "exclusion_witnesses": sorted_witnesses,
            "exclusion_stream_digest_sha256": exclusion_hasher.hexdigest(),
            "exclusion_log_contract": (
                "Compact bounded ledger: counts + up to 3 exact rational inequality witnesses "
                "per exclusion reason + deterministic SHA-256 stream digest over compact canonical "
                "JSON lines ({chain,reason,times,witness}); full per-tuple stream committed without retaining an unbounded log."
            ),
            "cap_omissions": (eligible - duplicates) - len(plans),
            "duplicates": duplicates,
            "duplicate_aliases": duplicate_aliases,
            "enumeration": "exhaustive ordered distinct-adjacent focal actors and strictly ordered 1/20 s grid timings",
            "groups": groups,
        },
        "provenance": {
            "schema_version": CANDIDATE_SCHEMA,
            "spec_version": SPEC_VERSION,
            "source_kind": bundle["provenance"]["source_kind"],
            "derived_from_real_match": bundle["provenance"]["derived_from_real_match"],
            "proposal_origin": PROPOSAL_ORIGIN_MEASUREMENT_DERIVED,
            "inferred_from_measurements": True,
            "measurement_exact": False,
            "proposed_trajectories_are_actual_observations": False,
            "future_information_used": False,
            "events_exposed": False,
            "evaluation_performed": False,
            "source": bundle["provenance"]["source"],
            "admission_review": admission_review,
            "real_data_certified": False,
            "estimator_regime": regime,
            "anchor_key": anchor_key,
            "horizon_s": horizon_str,
            "source_prefix_digest_sha256": pref_digest,
            "config_digest_sha256": config_digest_sha256,
            "world_bundle_digest_sha256": world_bundle_digest_sha256,
            "plans_digest_sha256": digest(canonical(plans)),
            "ranking_seed": RANKING_SEED,
        },
    }
