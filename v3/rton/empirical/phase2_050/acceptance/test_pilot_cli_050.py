"""Independent CLI smoke through sealed source, model and integrated worker."""
import hashlib
import json
import subprocess
import sys
from threading import Event
from time import monotonic

from seals_050 import PHASE, ROOT, sha, verify


def test_governed_pilot_and_paired_forecast(tmp_path):
    for owner in ("source", "model", "pilot"):
        seal = verify(PHASE / owner / "READY_050.json")
        assert seal["status"] == "PASS", seal

    from v3.rton.empirical.phase2_050.source import adapter_050 as source

    cmd = [sys.executable, "-B", "-m", "v3.rton.empirical.phase2_050.pilot.cli_050"]
    absent = tmp_path / "absent"
    real = subprocess.run([*cmd, "--real", "--source-root", str(absent),
                           "--output", str(absent)], cwd=ROOT, capture_output=True, timeout=10)
    assert real.returncode == 2, real.stderr
    assert b"REAL_SOURCE_ADMISSION_BLOCKED" in real.stderr
    assert not absent.exists()

    root = tmp_path / "fixture"
    root.mkdir()
    match = "synthetic_independent_pilot"
    tracking = root / "tracking_050.bin"
    with tracking.open("wb") as stream:
        stream.write(source.HEADER)
        for i in range(185):
            x = i / 25 - 5
            coords = tuple(value for team in (0, 1) for slot in range(20) for value in (
                x if team == 0 and slot == 0 else (1.75 if team == 0 and slot == 1 else 45),
                24 if team else (slot if slot > 1 else 0),
            ))
            stream.write(source.ROW.pack(1, 600 + i * 3, 40_000 * i, 2047, 2047, 1, *coords, x, 0, 0))
    (root / "events.xml").write_bytes(b"UNREAD_INDEPENDENT_EVENT_CANARY")
    raw_sha = sha(tracking)
    contents, io = source.build_index_050(root, match, expected_source_sha256=raw_sha, kind="synthetic_fixture")
    assert io.logical_bytes == tracking.stat().st_size
    (root / "index_050.json").write_bytes(contents)
    output = tmp_path / "output"
    result = subprocess.run([*cmd, "--synthetic", "--match-id", match, "--source-root", str(root),
                             "--source-sha256", raw_sha, "--index-sha256", sha(root / "index_050.json"),
                             "--output", str(output)], cwd=ROOT, capture_output=True, timeout=95)
    assert result.returncode == 0, (result.stdout, result.stderr)

    report = json.loads((output / "report.json").read_bytes())
    assert report["mode"] == "synthetic_fixture" and report["real_data_certified"] is False
    assert report["all_horizon_complete_anchors"] == report["nonempty_all_horizon_complete_anchors"] == 1
    assert report["eligible"] == 1 and report["primary_deficit"] == 9 and report["checked"] == 2
    entry, = report["cases"]
    assert entry["anchor"] == [1, 5_000_000, 975]
    expected_rank = hashlib.sha256(f"3504|{match}|1|975".encode()).hexdigest()
    assert entry["rank_sha256"] == expected_rank
    decision_path = output / expected_rank / "decision.json"
    assert sha(decision_path) == entry["decision_sha256"]
    assert sha(output / "online_freeze.json") == report["online_sha256"]
    decision = json.loads(decision_path.read_bytes())
    assert set(decision["horizons"]) == {"2/5", "1/1", "2/1"}
    assert decision["runtime"]["wall_s"] <= 60
    for runtime in (report["prep"], decision["runtime"], report["posthoc_runtime"]):
        assert runtime["job_stats"]["active_processes"] == 0
        assert 0 < runtime["job_stats"]["peak_job_memory_bytes"] <= 2**31
    assert report["posthoc"]["expected_windows"] == 3
    for window in report["posthoc"]["windows"]:
        assert window["missing_player_time_slots"] == 0
        for metric in ("ADE", "FDE"):
            assert window[metric]["paired_players"] == 22
            assert abs(window[metric]["cv_m"]) < 1e-10
            assert window[metric]["stationary_m"] > 0


    from v3.rton.empirical.phase1_041.runtime.policy_041 import RuntimeLimits
    from v3.rton.empirical.phase1_043.runtime.ledger_043 import CheckpointLedger, replay_journal
    from v3.rton.empirical.phase2_050.pilot.watchdog_050 import run_worker_subprocess

    horizons = ("2/5", "1/1", "2/1")
    partial = tmp_path / "partial"
    partial.mkdir()
    start = monotonic()
    deadline = start + 10

    class StallAfterFirstDurableBatch(CheckpointLedger):
        def append_raw_line(self, raw_line, **kwargs):
            result = super().append_raw_line(raw_line, **kwargs)
            if json.loads(raw_line).get("type") == "evaluation_batch":
                Event().wait(max(0, deadline + 0.1 - monotonic()))
            return result

    journal = partial / "tactics.journal"
    ledger = StallAfterFirstDurableBatch(journal_path=journal, allowed_horizons=horizons,
                                         expected_caps=(576, 1152))
    request = {
        "mode": "synthetic", "match_id": match, "source_root": str(root), "source_sha256": raw_sha,
        "index_sha256": sha(root / "index_050.json"), "dependencies": report["dependencies"],
        "out": str(partial), "task": "tactics", "anchor": entry["anchor"],
        "prefix_sha256": entry["prefix_sha256"], "rank_sha256": expected_rank,
    }
    run = run_worker_subprocess(worker_request=request, ledger=ledger, limits=RuntimeLimits(),
                                anchor_start_monotonic=start, anchor_deadline_monotonic=deadline,
                                total_deadline_monotonic=deadline)
    assert run["cap_reason"] == "PER_ANCHOR_WALLTIME_CAP_EXCEEDED", run
    assert run["terminated_by_watchdog"] and run["job_stats"]["active_processes"] == 0
    replayed, sources = replay_journal(journal, sha(journal), allowed_horizons=horizons,
                                       expected_caps=(576, 1152))
    assert sources[horizons[0]]
    assert not replayed.horizons_state[horizons[0]]["horizon_complete_payload"]
    metrics = replayed.materialize_partial_evaluation(horizons[0], stop_reason=run["cap_reason"])
    assert metrics["ledger"]["matrix_parity"]["certified_pairs_unfinished"] > 0
    (partial / "acceptance_metrics.json").write_text(json.dumps({
        "runtime": run, "journal_sha256": sha(journal), "horizon": horizons[0],
        "durable_source_events": len(sources[horizons[0]]),
        "matrix_parity": metrics["ledger"]["matrix_parity"],
    }, indent=2), encoding="utf-8")
