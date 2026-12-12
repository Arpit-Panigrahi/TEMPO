"""Governed single-worker coordinator for three separately sealed pilot stages."""
from dataclasses import asdict
from pathlib import Path
from time import monotonic
from uuid import uuid4

from ...phase1_041.runtime.policy_041 import RuntimeLimits
from ...phase1_043.runtime.ledger_043 import CheckpointLedger
from ...phase2_050.pilot.metrics_050 import aggregate_caps, horizon_reports
from ...phase2_050.pilot.protocol_050 import (
    ATTRIBUTION, Anchor, Blocked, HZ, append_record, digest, rank_digest, read_seal, seal,
)
from ...phase2_050.pilot.runner_050 import completed_records, read_stage
from .adapter_051 import access_spec
from .admission_051 import verify_admission, verify_model
from .watchdog_051 import WORKER_MODULE, run_worker_subprocess

LIMITS = RuntimeLimits()
CLAIM = ("Single reused match. Finite conditional geometry and paired descriptive forecast errors. "
         "Strict membership and direction unavailable. Holder is a proximal scenario assumption.")


def run_stage(request, root, start, deadline, total, *, worker_module=WORKER_MODULE):
    task = request["task"]
    ledger = CheckpointLedger(journal_path=root / f"{task}.journal", allowed_horizons=HZ,
                              expected_caps=(576, 1152))
    runtime = run_worker_subprocess(
        worker_request={**request, "out": str(root)}, ledger=ledger, limits=LIMITS,
        anchor_start_monotonic=start, anchor_deadline_monotonic=deadline, total_deadline_monotonic=total, worker_module=worker_module,
    )
    runtime.update(wall_s=monotonic() - start, checkpoint=ledger.summary(), worker_error=ledger.worker_error)
    return ledger, runtime


def run_selection(request, root, admission, start, *, stage_runner=run_stage):
    root.mkdir(exist_ok=False)
    remaining = 1200 - admission["index_wall_s"] - admission["offline_wall_s"]
    deadline = start + remaining
    ledger, run = stage_runner(request, root, start, deadline, deadline)
    status = "SELECTION_INCOMPLETE"
    result = {"status": status, "runtime": run, "source": admission["source_binding"],
              "index_wall_s": admission["index_wall_s"], "offline_wall_s": admission["offline_wall_s"],
              "index_source_bytes": admission["index_source_bytes"]}
    if not run["cap_reason"]:
        selected, sha = read_stage(root, ledger, "selection.json")
        if selected["complete"]:
            result = {**result, "status": "SELECTION_FROZEN", "selection_sha256": sha,
                      "eligible": selected["eligible"], "primary": selected["primary"],
                      "reserve": selected["reserve"], "logical_payload_bytes": selected["logical_bytes"]}
    if result["status"] == status:
        records = completed_records(root / "eligibility.jsonl")
        result = {**result, "checked": len(records),
                  "eligible_checked": sum(row["reason"] == "eligible" for row in records),
                  "untested_tail": "unknown"}
    seal(root / "selection_status.json", result)
    return result


def frozen_selection(request, root, admission):
    selected, _ = read_seal(root / "selection.json", request["selection_sha256"])
    if (not selected["complete"] or selected["source"] != admission["source_binding"]
            or selected["admission_sha256"] != request["admission_sha256"]):
        raise Blocked("SELECTION_ADMISSION_MISMATCH")
    rows = selected["records"]
    ranks = [row["rank_sha256"] for row in rows]
    eligible = [row["rank_sha256"] for row in rows if row["reason"] == "eligible"]
    if (ranks != sorted(set(ranks)) or selected["eligible"] != len(eligible)
            or selected["checked"] != selected["candidate_count"] or selected["checked"] != len(rows)
            or selected["primary"] != eligible[:10] or selected["reserve"] != eligible[10:20]):
        raise Blocked("FROZEN_SELECTION_INVALID")
    for row in rows:
        if rank_digest(admission["match_id"], Anchor(*row["anchor"])) != row["rank_sha256"]:
            raise Blocked("FROZEN_RANK_MISMATCH")
    return selected, {row["rank_sha256"]: row for row in rows}


def online_case(request, root, row, total, stage_runner):
    start = monotonic()
    rank = row["rank_sha256"]
    anchor_root = root / rank
    anchor_root.mkdir()
    ledger, run = stage_runner({**request, "anchor": row["anchor"], "prefix_sha256": row["prefix_sha256"],
                             "rank_sha256": rank}, anchor_root, start, start + 60, total)
    if ledger.tamper_error or ledger.worker_error or run["cap_reason"] in {
        "WORKER_EXIT_UNVERIFIED", "WORKER_NONZERO_EXIT", "CHECKPOINT_IO_FAILED",
    }:
        seal(anchor_root / "integrity_failure.json", run)
        raise Blocked("ONLINE_INTEGRITY_FAILURE")
    horizons = horizon_reports(ledger, run["cap_reason"] or "worker_incomplete")
    report = {"rank_sha256": rank, "anchor": row["anchor"], "horizons": horizons, "runtime": run,
              "logical_bytes_read": ledger.logical_bytes_read, "storage_io_stats": ledger.storage_io_stats}
    forecast = (ledger.prefix_summary or {}).get("forecast", {})
    entry = {"rank_sha256": rank, "anchor": row["anchor"], "prefix_sha256": row["prefix_sha256"],
             "forecast_sha256": forecast.get("sha256"),
             "journal_sha256": ledger.summary()["durable_journal_sha256"],
             "decision_sha256": seal(anchor_root / "decision.json", report)}
    append_record(root / "online.jsonl", entry)
    return entry, report


def run_online(request, root, admission, start, *, stage_runner=run_stage):
    selection, rows = frozen_selection(request, root, admission)
    request = {**request, "run_id": uuid4().hex}
    (root / "online.jsonl").touch(exist_ok=False)
    entries, reports = [], []
    for rank in selection["primary"]:
        entry, report = online_case(request, root, rows[rank], start + 1800, stage_runner)
        entries.append(entry)
        reports.append(report)
    online = {"selection_sha256": request["selection_sha256"], "anchors": entries,
              "source": selection["source"], "primary": selection["primary"], "reserve": selection["reserve"],
              "online_decision_ledger_sha256": digest((root / "online.jsonl").read_bytes())}
    aggregate = aggregate_caps(reports)
    sha = seal(root / "online_freeze.json", online)
    complete = sum(all(h["complete"] for h in row["horizons"].values()) for row in reports)
    nonempty = sum(all(h["complete"] for h in row["horizons"].values()) and
                   any(h.get("nonempty_universe", False) for h in row["horizons"].values()) for row in reports)
    result = {"status": "ONLINE_SEALED" if nonempty else "ONLINE_SEALED_WITHOUT_COMPLETE_NONEMPTY_ANCHOR",
              "online_sha256": sha, "selection_sha256": request["selection_sha256"],
              "source": selection["source"], "wall_s": monotonic() - start, "limits": asdict(LIMITS),
              "primary_deficit": selection["deficit"], "strict_count": 0, "attribution": ATTRIBUTION,
              "interpretation": CLAIM, "retries": 0, "reserve_promotions": 0, "cases": entries,
              "aggregate_comparisons": aggregate, "complete_anchors": complete,
              "complete_nonempty_anchors": nonempty}
    seal(root / "online_report.json", result)
    return result


def run_posthoc(request, root, admission, start, *, stage_runner=run_stage):
    online, _ = read_seal(root / "online_freeze.json", request["online_sha256"])
    if online["source"] != admission["source_binding"]:
        raise Blocked("POSTHOC_SOURCE_MISMATCH")
    (root / "posthoc.initiated").touch(exist_ok=False)
    ledger, run = stage_runner(request, root, start, start + 300, start + 300)
    result = {"runtime": run, "online_sha256": request["online_sha256"],
              "expected_windows": 3 * len(online["anchors"])}
    if run["cap_reason"]:
        result["status"] = "POSTHOC_INCOMPLETE"
    else:
        _, sha = read_stage(root, ledger, "posthoc.json")
        result.update(status="POSTHOC_SEALED", posthoc_sha256=sha)
    seal(root / "posthoc_status.json", result)
    return result


def run(request, output):
    start = monotonic()
    admission = verify_admission(request)
    verify_model()
    access_spec(request)
    root = Path(output).resolve()
    index = Path(request["index"]).resolve()
    disjoint(root, index)
    task = request["task"]
    if task == "tactics":
        exchange = Path(request["exchange"])
        if not exchange.is_absolute() or not exchange.is_dir() or exchange.is_symlink():
            raise Blocked("D_APPROVAL_EXCHANGE_REQUIRED")
        disjoint(root, exchange.resolve())
        disjoint(index, exchange.resolve())
    dispatch = {"selection": run_selection, "tactics": run_online, "posthoc": run_posthoc}
    return dispatch[task](request, root, admission, start)


def disjoint(left, right):
    if left.is_relative_to(right) or right.is_relative_to(left):
        raise Blocked("OUTPUT_INDEX_EXCHANGE_MUST_BE_DISJOINT")


