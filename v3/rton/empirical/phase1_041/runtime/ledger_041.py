"""Append-only bounded checkpoint ledger, strict IPC validation, and deterministic partial-matrix builder."""

from __future__ import annotations

import hashlib
import json
import math
from collections.abc import Mapping, Sequence
from typing import Any, Dict, List, Optional, Tuple

from v3.rton.empirical.acceptance.provenance_039 import (
    EXPECTED_WORLD_IDS,
    compute_canonical_sha256,
    load_json_no_duplicate_keys,
)

VALID_STATUSES = frozenset({"VALID", "INVALID", "UNKNOWN"})
ALLOWED_EVENT_TYPES = frozenset(
    {
        "worker_started",
        "stage",
        "enum_progress",
        "plans_universe",
        "pair_result",
        "block_result",
        "horizon_complete",
        "worker_cap_abort",
        "worker_error",
    }
)


class IpcTamperError(ValueError):
    """Raised fail-closed when worker IPC is malformed, conflicting, or out of contract."""

    def __init__(self, reason_code: str, detail: str) -> None:
        super().__init__(f"{reason_code}: {detail}")
        self.reason_code = reason_code
        self.detail = detail


class IpcBudgetExceededError(RuntimeError):
    """Raised fail-closed when worker IPC exceeds bounded line/event/byte limits."""

    def __init__(self, reason_code: str, detail: str) -> None:
        super().__init__(f"{reason_code}: {detail}")
        self.reason_code = reason_code
        self.detail = detail


def _validate_json_no_nan(obj: Any) -> None:
    if obj is None or type(obj) in (bool, int, str):
        return
    if type(obj) is float:
        if not math.isfinite(obj):
            raise IpcTamperError("TAMPERED_OR_INVALID_IPC", f"Non-finite float in IPC: {obj!r}")
        return
    if isinstance(obj, Mapping):
        for k, v in obj.items():
            if type(k) is not str:
                raise IpcTamperError("TAMPERED_OR_INVALID_IPC", "Non-string JSON key in IPC")
            _validate_json_no_nan(v)
        return
    if isinstance(obj, list):
        for item in obj:
            _validate_json_no_nan(item)
        return
    raise IpcTamperError("TAMPERED_OR_INVALID_IPC", f"Unsupported IPC type {type(obj).__name__}")


def _quantify_e_r(statuses: Sequence[str]) -> Tuple[str, str]:
    e_val = "VALID" if "VALID" in statuses else ("INVALID" if all(s == "INVALID" for s in statuses) else "UNKNOWN")
    r_val = "INVALID" if "INVALID" in statuses else ("VALID" if all(s == "VALID" for s in statuses) else "UNKNOWN")
    return e_val, r_val


def _conjunction(statuses: Sequence[str]) -> str:
    if "INVALID" in statuses:
        return "INVALID"
    if all(s == "VALID" for s in statuses):
        return "VALID"
    return "UNKNOWN"


def _existential(statuses: Sequence[str]) -> str:
    if "VALID" in statuses:
        return "VALID"
    if all(s == "INVALID" for s in statuses):
        return "INVALID"
    return "UNKNOWN"


class CheckpointLedger:
    """Supervisory parent's append-only bounded hash-chained IPC checkpoint ledger."""

    def __init__(
        self,
        *,
        allowed_horizons: Sequence[str],
        max_candidates: int = 64,
        max_line_bytes: int = 1_048_576,
        max_events: int = 100_000,
        max_total_bytes: int = 64 * 1024 * 1024,
    ) -> None:
        self.allowed_horizons = tuple(allowed_horizons)
        self.max_candidates = max_candidates
        self.max_line_bytes = max_line_bytes
        self.max_events = max_events
        self.max_total_bytes = max_total_bytes

        self._entries: List[Dict[str, Any]] = []
        self._total_bytes: int = 0
        self._head_sha256: str = "0" * 64

        self.worker_started: Optional[Dict[str, Any]] = None
        self.anchor_key: Optional[str] = None
        self.prefix_summary: Optional[Dict[str, Any]] = None
        self.logical_bytes_read: Optional[int] = None
        self.storage_io_stats: Optional[Dict[str, Any]] = None
        self.worker_abort: Optional[Dict[str, Any]] = None
        self.worker_error: Optional[Dict[str, Any]] = None
        self.tamper_error: Optional[Dict[str, str]] = None

        self.horizons_state: Dict[str, Dict[str, Any]] = {
            hz: {
                "horizon_s": hz,
                "stages": {},
                "stage_timings_s": {},
                "enum_considered": 0,
                "enum_eligible": 0,
                "enum_started": False,
                "plan_universe_complete": False,
                "plan_universe_state": "NOT_YET_GENERATED",
                "plans_meta": None,
                "plan_order": [],
                "plans_by_id": {},
                "candidate_ledger": None,
                "candidate_bundle_digest_sha256": None,
                "raw_world_bundle_digest_sha256": None,
                "normalized_world_bundle_digest_sha256": None,
                "translation_manifest": None,
                "admission": None,
                "admitted": False,
                "rejected_or_blocked_result": None,
                "eval_started": False,
                "pair_results": {},   # (plan_id, world_id) -> {status, reason}
                "block_results": {},  # (plan_id, world_id, block_index) -> {status, reason}
                "horizon_complete_payload": None,
            }
            for hz in self.allowed_horizons
        }

    @property
    def entry_count(self) -> int:
        return len(self._entries)

    @property
    def total_bytes(self) -> int:
        return self._total_bytes

    @property
    def head_sha256(self) -> str:
        return self._head_sha256

    def summary(self) -> Dict[str, Any]:
        return {
            "entry_count": len(self._entries),
            "total_bytes": self._total_bytes,
            "head_sha256": self._head_sha256,
            "max_events": self.max_events,
            "max_total_bytes": self.max_total_bytes,
            "max_line_bytes": self.max_line_bytes,
            "tamper_detected": self.tamper_error is not None,
            "tamper_error": self.tamper_error,
        }

    def append_raw_line(self, raw_line: bytes, *, elapsed_s: float) -> Dict[str, Any]:
        """Decode, validate, chain, and append one bounded JSONL IPC line from worker."""
        line_len = len(raw_line)
        if line_len > self.max_line_bytes:
            raise IpcBudgetExceededError(
                "IPC_LINE_BUDGET_EXCEEDED",
                f"Worker IPC line {line_len} bytes > max_line_bytes {self.max_line_bytes}",
            )
        if len(self._entries) >= self.max_events:
            raise IpcBudgetExceededError(
                "IPC_EVENT_COUNT_EXCEEDED",
                f"Worker IPC event count reached max_events={self.max_events}",
            )
        if self._total_bytes + line_len > self.max_total_bytes:
            raise IpcBudgetExceededError(
                "IPC_TOTAL_BYTES_EXCEEDED",
                f"Worker IPC total bytes {self._total_bytes + line_len} > max_total_bytes {self.max_total_bytes}",
            )

        try:
            text = raw_line.decode("utf-8")
            obj = load_json_no_duplicate_keys(text)
        except Exception as exc:
            raise IpcTamperError("TAMPERED_OR_INVALID_IPC", f"Malformed IPC JSON line: {exc}") from exc

        if not isinstance(obj, dict):
            raise IpcTamperError("TAMPERED_OR_INVALID_IPC", "IPC line must be a JSON object")
        _validate_json_no_nan(obj)
        return self.append_event(obj, raw_bytes_len=line_len, elapsed_s=elapsed_s)

    def append_event(
        self,
        event: Mapping[str, Any],
        *,
        raw_bytes_len: Optional[int] = None,
        elapsed_s: float = 0.0,
    ) -> Dict[str, Any]:
        """Validate and append one parsed event to the hash-chained ledger."""
        ev_type = event.get("type")
        if type(ev_type) is not str or ev_type not in ALLOWED_EVENT_TYPES:
            raise IpcTamperError("TAMPERED_OR_INVALID_IPC", f"Unknown IPC event type: {ev_type!r}")

        hz = event.get("horizon_s")
        if hz is not None and (type(hz) is not str or hz not in self.horizons_state):
            raise IpcTamperError("TAMPERED_OR_INVALID_IPC", f"Unexpected horizon_s {hz!r} in {ev_type}")

        # Validate event-type semantics before mutating ledger state
        self._apply_event(ev_type, event, hz)

        canon = json.dumps(event, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False)
        byte_cost = raw_bytes_len if raw_bytes_len is not None else len(canon.encode("utf-8"))
        ev_hash = hashlib.sha256(f"{self._head_sha256}|{len(self._entries)}|{canon}".encode("utf-8")).hexdigest()

        # Store lightweight audit record (never duplicate huge payloads in _entries)
        audit_rec = {
            "seq": len(self._entries),
            "type": ev_type,
            "horizon_s": hz,
            "elapsed_s": round(float(elapsed_s), 6),
            "prev_sha256": self._head_sha256,
            "event_sha256": ev_hash,
        }
        self._entries.append(audit_rec)
        self._head_sha256 = ev_hash
        self._total_bytes += byte_cost
        return audit_rec

    def _apply_event(self, ev_type: str, event: Mapping[str, Any], hz: Optional[str]) -> None:
        if ev_type == "worker_started":
            if self.worker_started is not None:
                raise IpcTamperError("TAMPERED_OR_INVALID_IPC", "Duplicate worker_started event")
            self.worker_started = dict(event)
            if isinstance(event.get("anchor_key"), str):
                self.anchor_key = event["anchor_key"]
            return

        if ev_type == "worker_cap_abort":
            self.worker_abort = {
                "reason_code": str(event.get("reason_code", "RESOURCE_CAP_EXCEEDED")),
                "detail": str(event.get("detail", "")),
                "horizon_s": hz,
            }
            return

        if ev_type == "worker_error":
            self.worker_error = {
                "reason_code": str(event.get("reason_code", "WORKER_ERROR")),
                "detail": str(event.get("detail", "")),
                "horizon_s": hz,
            }
            return

        if ev_type == "stage":
            stage_name = event.get("stage")
            if type(stage_name) is not str or not stage_name:
                raise IpcTamperError("TAMPERED_OR_INVALID_IPC", "Missing stage name in stage event")
            if stage_name == "stage1_prefix_bridge_and_eligibility":
                if isinstance(event.get("anchor_key"), str):
                    self.anchor_key = event["anchor_key"]
                if "logical_bytes_read" in event and event["logical_bytes_read"] is not None:
                    self.logical_bytes_read = int(event["logical_bytes_read"])
                if isinstance(event.get("storage_io_stats"), Mapping):
                    self.storage_io_stats = dict(event["storage_io_stats"])
                if isinstance(event.get("prefix_summary"), Mapping):
                    self.prefix_summary = dict(event["prefix_summary"])
                if event.get("status") in ("blocked", "rejected") and isinstance(event.get("result"), Mapping):
                    # Anchor-level stage 0/1 block or rejection applies across horizons
                    for h_state in self.horizons_state.values():
                        h_state["rejected_or_blocked_result"] = dict(event["result"])
                return

            if hz is None:
                raise IpcTamperError("TAMPERED_OR_INVALID_IPC", f"Stage {stage_name!r} requires horizon_s")
            hs = self.horizons_state[hz]
            hs["stages"][stage_name] = str(event.get("status", "unknown"))
            if "elapsed_s" in event and type(event["elapsed_s"]) in (int, float):
                hs["stage_timings_s"][stage_name] = float(event["elapsed_s"])
            if stage_name == "stage3_candidates" and event.get("status") == "started":
                hs["enum_started"] = True
                if not hs["plan_universe_complete"]:
                    hs["plan_universe_state"] = "INTERRUPTED_NOT_GENERATED"
            elif stage_name == "stage2_worlds_and_translation" and event.get("status") == "completed":
                hs["raw_world_bundle_digest_sha256"] = event.get("raw_world_bundle_digest_sha256")
                hs["normalized_world_bundle_digest_sha256"] = event.get("normalized_world_bundle_digest_sha256")
                hs["translation_manifest"] = event.get("translation_manifest")
            elif stage_name == "stage4_admission":
                hs["admission"] = event.get("admission")
                hs["admitted"] = bool(event.get("admitted", False))
            elif stage_name == "stage5_evaluation" and event.get("status") == "started":
                hs["eval_started"] = True
            if event.get("status") in ("blocked", "rejected") and isinstance(event.get("result"), Mapping):
                hs["rejected_or_blocked_result"] = dict(event["result"])
            return

        if ev_type == "enum_progress":
            if hz is None:
                raise IpcTamperError("TAMPERED_OR_INVALID_IPC", "enum_progress requires horizon_s")
            hs = self.horizons_state[hz]
            if hs["plan_universe_complete"]:
                raise IpcTamperError("TAMPERED_OR_INVALID_IPC", f"enum_progress after plans_universe for {hz}")
            considered = event.get("considered")
            eligible = event.get("eligible")
            if type(considered) is not int or considered < hs["enum_considered"]:
                raise IpcTamperError("TAMPERED_OR_INVALID_IPC", f"Non-monotonic considered count: {considered!r}")
            if type(eligible) is not int or eligible < hs["enum_eligible"]:
                raise IpcTamperError("TAMPERED_OR_INVALID_IPC", f"Non-monotonic eligible count: {eligible!r}")
            hs["enum_started"] = True
            hs["enum_considered"] = considered
            hs["enum_eligible"] = eligible
            hs["plan_universe_state"] = "INTERRUPTED_NOT_GENERATED"
            return

        if ev_type == "plans_universe":
            if hz is None:
                raise IpcTamperError("TAMPERED_OR_INVALID_IPC", "plans_universe requires horizon_s")
            hs = self.horizons_state[hz]
            if hs["plan_universe_complete"]:
                raise IpcTamperError("TAMPERED_OR_INVALID_IPC", f"Duplicate plans_universe for {hz}")
            plans_meta = event.get("plans")
            if not isinstance(plans_meta, list) or len(plans_meta) > self.max_candidates:
                raise IpcTamperError(
                    "TAMPERED_OR_INVALID_IPC",
                    f"Invalid plans_universe list length for {hz}",
                )
            seen_ids: set[str] = set()
            order: List[str] = []
            by_id: Dict[str, Dict[str, Any]] = {}
            for pm in plans_meta:
                if not isinstance(pm, Mapping):
                    raise IpcTamperError("TAMPERED_OR_INVALID_IPC", "Plan metadata entry must be object")
                pid = pm.get("id")
                pass_count = pm.get("pass_count")
                if type(pid) is not str or not pid or pid in seen_ids:
                    raise IpcTamperError("TAMPERED_OR_INVALID_IPC", f"Invalid or duplicate plan_id {pid!r}")
                if type(pass_count) is not int or pass_count not in (1, 2):
                    raise IpcTamperError("TAMPERED_OR_INVALID_IPC", f"Invalid pass_count {pass_count!r} for {pid!r}")
                seen_ids.add(pid)
                order.append(pid)
                by_id[pid] = dict(pm)

            hs["plan_universe_complete"] = True
            hs["plan_universe_state"] = "GENERATED"
            hs["plans_meta"] = [by_id[pid] for pid in order]
            hs["plan_order"] = order
            hs["plans_by_id"] = by_id
            hs["candidate_ledger"] = dict(event["candidate_ledger"]) if isinstance(event.get("candidate_ledger"), Mapping) else None
            hs["candidate_bundle_digest_sha256"] = event.get("candidate_bundle_digest_sha256")
            return

        if ev_type == "pair_result":
            if hz is None:
                raise IpcTamperError("TAMPERED_OR_INVALID_IPC", "pair_result requires horizon_s")
            hs = self.horizons_state[hz]
            if not hs["plan_universe_complete"]:
                raise IpcTamperError("TAMPERED_OR_INVALID_IPC", f"pair_result before plans_universe for {hz}")
            pid = event.get("plan_id")
            wid = event.get("world_id")
            status = event.get("status")
            if pid not in hs["plans_by_id"]:
                raise IpcTamperError("TAMPERED_OR_INVALID_IPC", f"Unknown plan_id {pid!r} in pair_result")
            if wid not in EXPECTED_WORLD_IDS:
                raise IpcTamperError("TAMPERED_OR_INVALID_IPC", f"Unknown world_id {wid!r} in pair_result")
            if status not in VALID_STATUSES:
                raise IpcTamperError("TAMPERED_OR_INVALID_IPC", f"Invalid pair status {status!r}")
            key = (pid, wid)
            prev = hs["pair_results"].get(key)
            val = {"status": status, "reason": str(event.get("reason", ""))}
            if prev is not None and prev["status"] != val["status"]:
                raise IpcTamperError(
                    "TAMPERED_OR_INVALID_IPC",
                    f"Conflicting duplicate pair_result for {hz} {key}: {prev['status']} vs {val['status']}",
                )
            hs["pair_results"][key] = val
            return

        if ev_type == "block_result":
            if hz is None:
                raise IpcTamperError("TAMPERED_OR_INVALID_IPC", "block_result requires horizon_s")
            hs = self.horizons_state[hz]
            if not hs["plan_universe_complete"]:
                raise IpcTamperError("TAMPERED_OR_INVALID_IPC", f"block_result before plans_universe for {hz}")
            pid = event.get("plan_id")
            wid = event.get("world_id")
            bidx = event.get("block_index")
            status = event.get("status")
            if pid not in hs["plans_by_id"]:
                raise IpcTamperError("TAMPERED_OR_INVALID_IPC", f"Unknown plan_id {pid!r} in block_result")
            if wid not in EXPECTED_WORLD_IDS:
                raise IpcTamperError("TAMPERED_OR_INVALID_IPC", f"Unknown world_id {wid!r} in block_result")
            pass_count = hs["plans_by_id"][pid]["pass_count"]
            if type(bidx) is not int or not (0 <= bidx < pass_count):
                raise IpcTamperError("TAMPERED_OR_INVALID_IPC", f"Invalid block_index {bidx!r} for {pid!r}")
            if status not in VALID_STATUSES:
                raise IpcTamperError("TAMPERED_OR_INVALID_IPC", f"Invalid block status {status!r}")
            key = (pid, wid, bidx)
            prev = hs["block_results"].get(key)
            val = {"status": status, "reason": str(event.get("reason", ""))}
            if prev is not None and prev["status"] != val["status"]:
                raise IpcTamperError(
                    "TAMPERED_OR_INVALID_IPC",
                    f"Conflicting duplicate block_result for {hz} {key}: {prev['status']} vs {val['status']}",
                )
            hs["block_results"][key] = val
            return

        if ev_type == "horizon_complete":
            if hz is None:
                raise IpcTamperError("TAMPERED_OR_INVALID_IPC", "horizon_complete requires horizon_s")
            hs = self.horizons_state[hz]
            if hs["horizon_complete_payload"] is not None:
                raise IpcTamperError("TAMPERED_OR_INVALID_IPC", f"Duplicate horizon_complete for {hz}")
            payload = event.get("result")
            if not isinstance(payload, Mapping):
                raise IpcTamperError("TAMPERED_OR_INVALID_IPC", "horizon_complete requires result mapping")
            # Cross-check committed streamed pair/block outcomes against final payload if evaluated
            eval_block = payload.get("evaluation")
            if isinstance(eval_block, Mapping) and isinstance(eval_block.get("ledger"), Mapping):
                per_plan = eval_block["ledger"].get("per_plan_witness_ledger")
                if isinstance(per_plan, list):
                    for prow in per_plan:
                        pid = prow.get("plan_id")
                        for pair_rec in prow.get("pairs", []):
                            wid = pair_rec.get("world_id")
                            prev_p = hs["pair_results"].get((pid, wid))
                            if prev_p is not None and prev_p["status"] != pair_rec.get("certified_status"):
                                raise IpcTamperError(
                                    "TAMPERED_OR_INVALID_IPC",
                                    f"horizon_complete certified mismatch on ({pid}, {wid})",
                                )
                            for blk in pair_rec.get("blocks", []):
                                bidx = blk.get("block_index")
                                prev_b = hs["block_results"].get((pid, wid, bidx))
                                if prev_b is not None and prev_b["status"] != blk.get("status"):
                                    raise IpcTamperError(
                                        "TAMPERED_OR_INVALID_IPC",
                                        f"horizon_complete block mismatch on ({pid}, {wid}, {bidx})",
                                    )
            hs["horizon_complete_payload"] = dict(payload)
            return

    def materialize_partial_evaluation(
        self,
        horizon_s: str,
        *,
        stop_reason: str,
    ) -> Optional[Dict[str, Any]]:
        """Build deterministic partial matrix & exact UNKNOWN bounds from committed ledger events."""
        hs = self.horizons_state[horizon_s]
        if not hs["plan_universe_complete"]:
            return None

        plan_order: List[str] = hs["plan_order"]
        plans_by_id: Dict[str, Dict[str, Any]] = hs["plans_by_id"]
        pair_results = hs["pair_results"]
        block_results = hs["block_results"]
        unfinished_reason = f"incomplete:{stop_reason}"

        per_plan_ledger: List[Dict[str, Any]] = []
        cert_unknown_pairs: List[Dict[str, Any]] = []
        base_unknown_blocks: List[Dict[str, Any]] = []
        cert_unknown_counts: Dict[str, int] = {}
        base_unknown_counts: Dict[str, int] = {}
        joint_vs_relaxed_diff_plan_ids: List[str] = []

        completed_cert_pairs = 0
        unfinished_cert_pairs = 0
        completed_base_blocks = 0
        unfinished_base_blocks = 0
        completed_base_pairs = 0

        # Group structures for first_action_bounds
        fa_groups: Dict[str, Dict[str, Any]] = {}
        cand_groups = (hs["candidate_ledger"] or {}).get("groups", {})
        for key_id, grp in cand_groups.items():
            fa_groups[key_id] = {
                "key": grp.get("first_action_key"),
                "plan_ids": list(grp.get("plan_ids", [])),
                "one_pass_plan_ids": list(grp.get("one_pass_plan_ids", [])),
                "two_pass_plan_ids": list(grp.get("two_pass_plan_ids", [])),
                "terminal_coordinates": list(grp.get("terminal_coordinates", [])),
                "distinct_terminal_coordinate_count": grp.get("distinct_terminal_coordinate_count", 0),
                "_rows": [],
            }

        for pid in plan_order:
            pm = plans_by_id[pid]
            pass_count = int(pm["pass_count"])
            key_id = pm.get("first_action_key_id")
            term_coord = pm.get("second_terminal_coordinate")
            term_tuple = tuple(term_coord) if isinstance(term_coord, list) and len(term_coord) == 2 else None

            cert_statuses: List[str] = []
            joint_statuses: List[str] = []
            per_world_block_statuses: List[List[str]] = [[] for _ in range(pass_count)]
            joint_witnesses: List[str] = []
            block_witnesses: List[List[str]] = [[] for _ in range(pass_count)]
            pair_records: List[Dict[str, Any]] = []

            for wid in EXPECTED_WORLD_IDS:
                pr = pair_results.get((pid, wid))
                if pr is not None:
                    c_status = pr["status"]
                    c_reason = pr["reason"]
                    c_phase = "EVALUATED"
                    completed_cert_pairs += 1
                else:
                    c_status = "UNKNOWN"
                    c_reason = unfinished_reason
                    c_phase = "GENERATED_UNEVALUATED"
                    unfinished_cert_pairs += 1
                cert_statuses.append(c_status)
                if c_status == "UNKNOWN":
                    cert_unknown_pairs.append({"plan_id": pid, "world_id": wid, "reason": c_reason})
                    cert_unknown_counts[c_reason] = cert_unknown_counts.get(c_reason, 0) + 1

                block_records: List[Dict[str, Any]] = []
                w_blk_statuses: List[str] = []
                w_all_blocks_evaluated = True
                for bi in range(pass_count):
                    br = block_results.get((pid, wid, bi))
                    if br is not None:
                        b_status = br["status"]
                        b_reason = br["reason"]
                        b_phase = "EVALUATED"
                        completed_base_blocks += 1
                    else:
                        b_status = "UNKNOWN"
                        b_reason = unfinished_reason
                        b_phase = "GENERATED_UNEVALUATED"
                        unfinished_base_blocks += 1
                        w_all_blocks_evaluated = False
                    w_blk_statuses.append(b_status)
                    per_world_block_statuses[bi].append(b_status)
                    if b_status == "VALID":
                        block_witnesses[bi].append(wid)
                    elif b_status == "UNKNOWN":
                        base_unknown_blocks.append(
                            {"plan_id": pid, "world_id": wid, "block_index": bi, "reason": b_reason}
                        )
                        base_unknown_counts[b_reason] = base_unknown_counts.get(b_reason, 0) + 1
                    block_records.append(
                        {
                            "block_index": bi,
                            "status": b_status,
                            "reason": b_reason,
                            "evaluation_phase": b_phase,
                        }
                    )
                if w_all_blocks_evaluated:
                    completed_base_pairs += 1

                w_joint = _conjunction(w_blk_statuses)
                joint_statuses.append(w_joint)
                if w_joint == "VALID":
                    joint_witnesses.append(wid)

                pair_records.append(
                    {
                        "world_id": wid,
                        "certified_status": c_status,
                        "certified_reason": c_reason,
                        "certified_evaluation_phase": c_phase,
                        "baseline_joint_status": w_joint,
                        "blocks": block_records,
                    }
                )

            e_val, r_val = _quantify_e_r(cert_statuses)
            witness = next((wid for wid, s in zip(EXPECTED_WORLD_IDS, cert_statuses) if s == "VALID"), None)
            counterexample = next((wid for wid, s in zip(EXPECTED_WORLD_IDS, cert_statuses) if s == "INVALID"), None)
            joint_e = _existential(joint_statuses)
            block_e = [_existential(per_world_block_statuses[bi]) for bi in range(pass_count)]
            relaxed_e = _conjunction(block_e)
            diff = joint_e != relaxed_e
            if diff:
                joint_vs_relaxed_diff_plan_ids.append(pid)

            per_plan_ledger.append(
                {
                    "plan_id": pid,
                    "pass_count": pass_count,
                    "first_action_key_id": key_id,
                    "second_terminal_coordinate": term_coord,
                    "E": e_val,
                    "R": r_val,
                    "joint_E": joint_e,
                    "relaxed_E": relaxed_e,
                    "block_E": block_e,
                    "joint_vs_relaxed_diff": diff,
                    "witness": witness,
                    "counterexample": counterexample,
                    "joint_witnesses": joint_witnesses,
                    "block_witnesses": block_witnesses,
                    "pairs": pair_records,
                }
            )
            if key_id is not None and key_id in fa_groups:
                fa_groups[key_id]["_rows"].append((term_tuple, e_val, r_val, cert_statuses))

        first_action_summary: Dict[str, Any] = {}
        endpoint_bounds: List[Dict[str, Any]] = []
        for key_id, grp in fa_groups.items():
            rows = grp.pop("_rows")
            two_pass_rows = [r for r in rows if r[0] is not None]

            def _coords(idx: int, pred: Any) -> List[List[str]]:
                uniq = sorted({r[0] for r in two_pass_rows if pred(r[idx])})
                return [list(c) for c in uniq]

            e_cert = _coords(1, lambda s: s == "VALID")
            e_non_excl = _coords(1, lambda s: s != "INVALID")
            r_cert = _coords(2, lambda s: s == "VALID")
            r_non_excl = _coords(2, lambda s: s != "INVALID")
            first_action_summary[key_id] = {
                **grp,
                "E_certified_in_coords": e_cert,
                "E_certified_in_count": len(e_cert),
                "E_non_excluded_coords": e_non_excl,
                "E_non_excluded_count": len(e_non_excl),
                "R_certified_in_coords": r_cert,
                "R_certified_in_count": len(r_cert),
                "R_non_excluded_coords": r_non_excl,
                "R_non_excluded_count": len(r_non_excl),
            }
            if two_pass_rows:
                worldwise_eb = []
                for wi in range(len(EXPECTED_WORLD_IDS)):
                    lo_w = len({r[0] for r in two_pass_rows if r[3][wi] == "VALID"})
                    hi_w = len({r[0] for r in two_pass_rows if r[3][wi] != "INVALID"})
                    worldwise_eb.append({"lower": lo_w, "upper": hi_w})
                endpoint_bounds.append(
                    {
                        "first_action_key_id": key_id,
                        "E": {"lower": len(e_cert), "upper": len(e_non_excl)},
                        "R": {"lower": len(r_cert), "upper": len(r_non_excl)},
                        "worldwise": worldwise_eb,
                    }
                )

        expected_pairs = len(plan_order) * len(EXPECTED_WORLD_IDS)
        expected_blocks = sum(int(plans_by_id[pid]["pass_count"]) for pid in plan_order) * len(EXPECTED_WORLD_IDS)

        return {
            "partial": True,
            "ledger": {
                "matrix_parity": {
                    "plan_count": len(plan_order),
                    "world_count": len(EXPECTED_WORLD_IDS),
                    "expected_scheduled_pairs": expected_pairs,
                    "expected_relaxed_blocks": expected_blocks,
                    "certified_pairs_checked": completed_cert_pairs,
                    "certified_pairs_unfinished": unfinished_cert_pairs,
                    "certified_capped_pairs": unfinished_cert_pairs,
                    "baseline_pairs_attempted": completed_base_pairs,
                    "baseline_blocks_attempted": completed_base_blocks,
                    "baseline_blocks_unfinished": unfinished_base_blocks,
                    "plan_ids_identical_and_ordered": True,
                    "world_ids_identical_and_ordered": True,
                },
                "per_plan_witness_ledger": per_plan_ledger,
                "joint_vs_relaxed_diff_plan_ids": joint_vs_relaxed_diff_plan_ids,
                "first_action_and_endpoint_summary": first_action_summary,
                "endpoint_bounds": endpoint_bounds,
                "distinct_first_action_count": len(first_action_summary),
                "unknown_reasons_preserved": {
                    "certified_unknown_pairs": cert_unknown_pairs,
                    "baseline_unknown_blocks": base_unknown_blocks,
                    "unknown_reason_counts_certified": cert_unknown_counts,
                    "unknown_reason_counts_baseline": base_unknown_counts,
                },
            },
        }


__all__ = [
    "ALLOWED_EVENT_TYPES",
    "CheckpointLedger",
    "IpcBudgetExceededError",
    "IpcTamperError",
    "VALID_STATUSES",
]
