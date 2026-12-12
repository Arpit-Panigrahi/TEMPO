"""Single-worker synthetic pilot coordinator and sealed report writer."""
from dataclasses import asdict
from pathlib import Path
from time import monotonic

from v3.rton.empirical.phase1_041.runtime.policy_041 import RuntimeLimits
from v3.rton.empirical.phase1_043.runtime.ledger_043 import CheckpointLedger

from .admission_050 import validate_request
from .dependencies_050 import verify_dependencies
from .metrics_050 import aggregate_caps, horizon_reports
from .protocol_050 import (
    ATTRIBUTION, Blocked, HZ, MEMORY, append_record, digest, read_seal, seal, strict_json,
)
from .watchdog_050 import run_worker_subprocess

LIMITS = RuntimeLimits()


def run_stage(spec, root, task, start, deadline, total, **custom):
    ledger = CheckpointLedger(journal_path=root / f"{task}.journal", allowed_horizons=HZ,
                              expected_caps=(576, 1152))
    runtime = run_worker_subprocess(
        worker_request={**spec, **custom, "out": str(root), "task": task},
        ledger=ledger, limits=LIMITS, anchor_start_monotonic=start,
        anchor_deadline_monotonic=deadline, total_deadline_monotonic=total,
    )
    runtime.update(wall_s=monotonic() - start, checkpoint=ledger.summary(),
                   worker_error=ledger.worker_error)
    return ledger, runtime


def read_stage(root, ledger, name):
    summary = ledger.prefix_summary
    if summary is None or summary.get("name") != name:
        raise Blocked(f"MISSING_SEALED_WORKER_RESULT:{name}")
    sha = summary["sha256"]
    payload, _ = read_seal(root / name, sha)
    return payload, sha


def completed_records(path):
    if not path.is_file():
        return []
    with path.open("rb") as stream:
        records = []
        while line := stream.readline(4097):
            if len(line) > 4096:
                raise Blocked("ELIGIBILITY_JOURNAL_LINE_CAP")
            if not line.endswith(b"\n"):
                break
            records.append(strict_json(line))
    return records


def run_online(spec, root, selection):
    pilot_start = monotonic()
    total = pilot_start + 1800
    entries, reports = [], []
    (root / "online.jsonl").touch(exist_ok=False)
    by_rank = {row["rank_sha256"]: row for row in selection["records"]}
    if len(by_rank) != len(selection["records"]) or len(selection["primary"]) > 10:
        raise Blocked("FROZEN_SELECTION_INVALID")
    for rank in selection["primary"]:
        start = monotonic()
        anchor_root = root / rank
        anchor_root.mkdir()
        row = by_rank[rank]
        ledger, runtime = run_stage(spec, anchor_root, "tactics", start, start + 60, total,
                                    anchor=row["anchor"], prefix_sha256=row["prefix_sha256"],
                                    rank_sha256=rank)
        horizons = horizon_reports(ledger, runtime["cap_reason"] or "worker_incomplete")
        report = {"rank_sha256": rank, "anchor": row["anchor"], "horizons": horizons,
                  "runtime": runtime, "logical_bytes_read": ledger.logical_bytes_read,
                  "storage_io_stats": ledger.storage_io_stats}
        summary = (ledger.prefix_summary or {}).get("forecast", {})
        entries.append({"rank_sha256": rank, "anchor": row["anchor"], "prefix_sha256": row["prefix_sha256"],
                        "forecast_sha256": summary.get("sha256"),
                        "journal_sha256": ledger.summary()["durable_journal_sha256"],
                        "decision_sha256": seal(anchor_root / "decision.json", report)})
        append_record(root / "online.jsonl", entries[-1])
        reports.append(report)
        if ledger.tamper_error or (ledger.worker_error or {}).get("detail") == "FROZEN_PREFIX_MISMATCH":
            raise Blocked("ONLINE_INTEGRITY_FAILURE")
    return entries, reports, monotonic() - pilot_start


def run_pilot(spec, output):
    """Run the synthetic-only reader/model integration in a fresh output directory."""
    validate_request(spec)
    dependencies = verify_dependencies()
    root = Path(output).resolve()
    source_root = Path(spec["source_root"]).resolve()
    if root.is_relative_to(source_root) or source_root.is_relative_to(root):
        raise Blocked("OUTPUT_MUST_BE_DISJOINT_FROM_SOURCE")
    root.mkdir(exist_ok=False)
    request = {**spec, "dependencies": dependencies}
    start = monotonic()
    ledger, prep = run_stage(request, root, "selection", start, start + 1200, start + 1200)
    base = {"schema_version": "rton.empirical.phase2_050.pilot.v1", "mode": "synthetic_fixture",
            "attribution": ATTRIBUTION, "source": {k: spec[k] for k in ("source_sha256", "index_sha256", "match_id")},
            "strict_context_available": False, "real_data_certified": False, "limits": asdict(LIMITS),
            "prep_walltime_cap_s": 1200, "posthoc_walltime_cap_s": 300, "retries": 0,
            "prep_memory_cap_bytes": MEMORY, "prep": prep, "dependencies": dependencies}
    if prep["cap_reason"]:
        records = completed_records(root / "eligibility.jsonl")
        eligible = [row["rank_sha256"] for row in records if row["reason"] == "eligible"]
        interrupted = {"complete": False, "eligible": None, "checked": len(records),
                       "eligible_checked": len(eligible), "primary": eligible[:10],
                       "reserve": eligible[10:20], "records": records, "untested_tail": "unknown"}
        freeze = seal(root / "interrupted_selection.json", interrupted)
        report = {**base, "status": "SELECTION_INCOMPLETE", "checked": len(records),
                  "eligible": None, "interrupted_selection_sha256": freeze}
    else:
        selection, selection_sha = read_stage(root, ledger, "selection.json")
        entries, attempts, elapsed = run_online(request, root, selection)
        aggregate = aggregate_caps(attempts)
        online = {"selection_sha256": selection_sha, "anchors": entries, "source": selection["source"],
                  "primary": selection["primary"], "reserve": selection["reserve"],
                  "online_decision_ledger_sha256": digest((root / "online.jsonl").read_bytes())}
        online_sha = seal(root / "online_freeze.json", online)
        post_start = monotonic()
        post_ledger, post_run = run_stage(request, root, "posthoc", post_start, post_start + 300,
                                          post_start + 300, online_sha256=online_sha)
        forecasts = None
        if not post_run["cap_reason"]:
            forecasts, _ = read_stage(root, post_ledger, "posthoc.json")
        else:
            forecasts = {"incomplete": True, "windows": completed_records(root / "posthoc.jsonl"),
                         "expected_windows": 3 * len(entries)}
        complete = sum(all(h["complete"] for h in a["horizons"].values()) for a in attempts)
        nonempty = sum(all(h["complete"] for h in a["horizons"].values()) and
                       any(h.get("nonempty_universe", False) for h in a["horizons"].values()) for a in attempts)
        report = {**base, "status": "SYNTHETIC_ONLY", "selection_sha256": selection_sha,
                  "online_sha256": online_sha, "online_wall_s": elapsed, "cases": entries,
                  "aggregate_comparisons": aggregate, "all_horizon_complete_anchors": complete,
                  "nonempty_all_horizon_complete_anchors": nonempty, "posthoc_runtime": post_run,
                  "posthoc": forecasts, "eligible": selection["eligible"], "checked": selection["checked"],
                  "primary_deficit": selection["deficit"]}
    seal(root / "report.json", report)
    return report
