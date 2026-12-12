"""Independently exercise the sealed offline worker handoff and its denial."""
import json
from pathlib import Path

import pytest

from v3.rton.empirical.phase2_051.source.positions_051 import LIMIT
from v3.rton.empirical.phase2_057.source import offline_057 as repair


@pytest.mark.parametrize("scan_reason,consistent_pins,expected_reason", [
    ("TRACKING_ROSTER_INVENTORY", True, None),
    ("UNRESOLVED_QUARANTINE", True, "OFFLINE_RECOVERY_BASIS"),
    ("TRACKING_ROSTER_INVENTORY", False, "OFFLINE_RECOVERY_PIN"),
])
def test_worker_uses_only_stage(tmp_path, monkeypatch, scan_reason, consistent_pins, expected_reason):
    request = {"preflight_sha": "preflight", "scan_sha": "scan", "prior_job_sha": "job",
               "offline_ready_sha": "offline-preflight", "deadline": 1000}
    stage = tmp_path / repair.ATTEMPT / "stage.sqlite"
    log_dir = tmp_path / repair.RUN
    log_dir.mkdir()
    entry = {"stat_fingerprint": [0, 0, 10]}
    scan = {"reason": scan_reason, "stream_sha256": repair.SOURCE_SHA,
            "source_opens": 1, "source_bytes": 10, "stage_sha256": "stage"}
    static = {}
    files = {name: "test-digest" for name in repair.REPAIR_CODE} if consistent_pins else {}
    pins = {"files_sha256": files, "bindings": {k: request[k] for k in
            ("preflight_sha", "scan_sha", "prior_job_sha")}, "stage_sha256": "stage"}
    sealed = {
        "scan": (stage.parent / "scan.json", scan),
        "job": (stage.parent / "job.json", {"timed_out": False, "memory_limit_bytes": LIMIT,
                                           "exit": 1, "wall_seconds": 90}),
        "offline-preflight": (tmp_path / "OFFLINE_READY_057.json", pins),
    }
    calls = []

    def checked_file(path, digest):
        expected_path, payload = sealed[digest]
        assert path == expected_path
        return payload

    def rebuild(path, output, allowed, roster, audit, deadline):
        assert (path, output, allowed, roster, deadline) == (
            stage, tmp_path / repair.INDEX, entry, static, request["deadline"])
        assert audit is scan
        calls.append(path)
        audit.update(static_slots={"home": 20, "away": 20}, tracked_slots={"home": 16, "away": 16},
                     historical_v2_mask_check={"valid_ball_xyz": 145967})
        return "manifest"

    monkeypatch.setattr(repair, "HOME", tmp_path)
    monkeypatch.setattr(repair, "verify_preflight", lambda _: (entry, {"roster": static}, None))
    monkeypatch.setattr(repair, "checked_file", checked_file)
    monkeypatch.setattr(repair, "file_digest", lambda _: "test-digest")
    monkeypatch.setattr(repair, "rebuild", rebuild)
    exit_code = repair.worker(request)
    receipt = json.loads((log_dir / "scan.json").read_bytes())
    assert receipt["source_opens"] == receipt["source_bytes"] == receipt["retries"] == 0
    assert receipt.get("reason") == expected_reason
    assert exit_code == int(expected_reason is not None)
    assert calls == ([stage] if expected_reason is None else [])
