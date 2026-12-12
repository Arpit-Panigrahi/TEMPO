import json
from time import monotonic

import pytest

from v3.rton.empirical.phase1_043.runtime.ledger_043 import CheckpointLedger, replay_journal
from v3.rton.empirical.phase2_050.pilot import cli_050, forecast_050, runner_050
from v3.rton.empirical.phase2_050.pilot.dependencies_050 import (
    ROOT, load_dependencies, verify_dependencies, verify_manifest,
)
from v3.rton.empirical.phase2_050.pilot.metrics_050 import _witness_metrics, aggregate_caps, horizon_reports
from v3.rton.empirical.phase2_050.pilot.protocol_050 import (
    Anchor, Blocked, HZ, digest, encode, read_seal, seal, strict_json,
)


def test_manifest_binding(tmp_path):
    artifact = tmp_path / "module.py"
    artifact.write_bytes(b"# inert")
    marker = tmp_path / "READY_050.json"
    with pytest.raises(Blocked, match="NOT_READY"):
        verify_manifest(tmp_path, "module")
    sha = seal(marker, {"owned_files_sha256": {artifact.name: digest(artifact.read_bytes())}})
    assert verify_manifest(tmp_path, "module", sha) == sha
    with pytest.raises(Blocked, match="MARKER_CHANGED"):
        verify_manifest(tmp_path, "module", "0" * 64)
    artifact.write_bytes(b"# changed")
    with pytest.raises(Blocked, match="ARTIFACT_MISMATCH"):
        verify_manifest(tmp_path, "module", sha)


def test_real_stops_before_synthetic_dependencies_or_output(tmp_path, monkeypatch, capsys):
    def reject():
        pytest.fail("dependency check after real rejection")
    monkeypatch.setattr(runner_050, "verify_dependencies", reject)
    output = tmp_path / "absent"
    assert cli_050.main(["--real", "--source-root", str(output), "--output", str(output)]) == 2
    assert "REAL_SOURCE_ADMISSION_BLOCKED" in capsys.readouterr().err
    assert not output.exists()


def test_canonical_seal_duplicate_and_tamper(tmp_path):
    path = tmp_path / "record"
    sha = seal(path, {"a": 1})
    assert read_seal(path, sha)[0] == {"a": 1}
    with pytest.raises(FileExistsError):
        seal(path, {"a": 1})
    path.write_bytes(b'{"a":1,"a":2}')
    with pytest.raises(Blocked, match="DUPLICATE_JSON_KEY"):
        read_seal(path, digest(path.read_bytes()))
    with pytest.raises(Blocked, match="DIGEST_MISMATCH"):
        read_seal(path, sha)
    with pytest.raises(Blocked, match="NONFINITE_JSON"):
        strict_json(b'{"a":NaN}')
    path.write_bytes(b'{"a": 1}')
    with pytest.raises(Blocked, match="NONCANONICAL"):
        read_seal(path, digest(path.read_bytes()))


def test_paired_forecast_missingness():
    anchor = Anchor(2, 100_000, 20)
    states = {"home00": ["0", "0", "1", "0"], "away00": ["0", "0", "0", "0"]}
    rows = [(21, 140_000, 2, {"home00": (0.04, 0)}),
            (22, 180_000, 2, {"home00": (0.08, 0), "away00": (0.08, 0)})]
    score = forecast_050.forecast_scores(anchor, 80_000, states, rows)
    assert score["ADE"]["paired_players"] == 1
    assert score["FDE"]["paired_players"] == 2
    assert score["missing_player_time_slots"] == 1
    assert score["ADE"]["cv_m"] < 1e-10
    assert score["ADE"]["stationary_m"] == pytest.approx(0.06)
    assert forecast_050.distribution([1, 2, 3])["median"] == 2
    assert forecast_050.distribution([1])["iqr"] == 0
    assert forecast_050.distribution([]) is None
    with pytest.raises(Blocked, match="CUTOFF"):
        forecast_050.forecast_scores(anchor, 80_000, states, rows[::-1])


def test_incomplete_universe_and_partial_unknown(tmp_path):
    ledger = CheckpointLedger(journal_path=tmp_path / "journal", allowed_horizons=HZ)
    ledger.append_event({"type": "stage", "horizon_s": HZ[0], "stage": "stage3_candidates", "status": "started"})
    assert horizon_reports(ledger, "time")[HZ[0]]["evaluation"] is None
    ledger.append_event({"type": "plans_universe", "horizon_s": HZ[0], "plans": [{"id": "p", "pass_count": 2}]})
    report = horizon_reports(ledger, "time")[HZ[0]]
    assert report["partial"] and report["status_counts"]["R"] == {"UNKNOWN": 1}
    assert report["evaluation"]["matrix_parity"]["certified_pairs_unfinished"] == 9
    assert aggregate_caps([{"horizons": {HZ[0]: report}}])["certified_pairs_checked"] == 0
    with pytest.raises(Blocked, match="AGGREGATE"):
        aggregate_caps([{"horizons": {}}] * 11)


def test_strict_witness_and_inconsistent_evidence():
    synthetic = {"plan_id": "p", "joint_witnesses": [], "block_witnesses": [["w0"], ["w1"]],
                 "E": "INVALID", "relaxed_E": "VALID", "pass_count": 2, "pairs": []}
    assert _witness_metrics([synthetic])["strict_witnesses"] == [
        {"plan_id": "p", "block_witnesses": [["w0"], ["w1"]]},
    ]
    with pytest.raises(Blocked, match="WITNESS_PARITY"):
        _witness_metrics([{**synthetic, "joint_witnesses": ["w0"]}])


@pytest.fixture
def source_fixture(tmp_path):
    if not (ROOT / "model" / "READY_050.json").is_file():
        pytest.skip("model handoff marker pending")
    source, _ = load_dependencies(verify_dependencies())
    root = tmp_path / "synthetic_fixture"
    root.mkdir()
    locations = tuple(value for side in (0, 24) for slot in range(20)
                      for value in (0 if slot == 0 else 1 if slot == 1 else 45, side + (slot if slot else 0)))
    raw = source.HEADER + b"".join(
        source.ROW.pack(1, 300 + 3 * i, 40_000 * i, 2047, 2047, 1, *locations, 0, 0, 0)
        for i in range(190)
    )
    (root / "tracking_050.bin").write_bytes(raw)
    (root / "events.xml").write_bytes(b"unread event sentinel")
    index, _ = source.build_index_050(root, "synthetic_pilot", expected_source_sha256=digest(raw),
                                      kind="synthetic_fixture")
    (root / "index_050.json").write_bytes(index)
    return {"mode": "synthetic", "match_id": "synthetic_pilot", "source_root": str(root),
            "source_sha256": digest(raw), "index_sha256": digest(index)}


def run_fixture(spec, output):
    report = runner_050.run_pilot(spec, output)
    assert report["status"] == "SYNTHETIC_ONLY"
    assert report["prep"]["job_stats"]["active_processes"] == 0
    assert report["prep"]["job_stats"]["peak_job_memory_bytes"] <= 2**31
    assert report["eligible"] == 1
    assert report["all_horizon_complete_anchors"] == 1, report["cases"]
    assert report["primary_deficit"] == 9
    assert report["posthoc"]["expected_windows"] == 3
    assert all(w["ADE"]["paired_players"] == 22 for w in report["posthoc"]["windows"])
    case = report["cases"][0]
    directory = output / case["rank_sha256"]
    decision, _ = read_seal(directory / "decision.json", case["decision_sha256"])
    replay, _ = replay_journal(directory / "tactics.journal", case["journal_sha256"],
                               allowed_horizons=HZ, expected_caps=(576, 1152))
    assert all(state["horizon_complete_payload"] for state in replay.horizons_state.values())
    assert decision["runtime"]["job_stats"]["active_processes"] == 0
    return report, decision


def test_actual_job_worker_and_repeatable_science(source_fixture, tmp_path):
    first, a = run_fixture(source_fixture, tmp_path / "one")
    second, b = run_fixture(source_fixture, tmp_path / "two")
    assert a["rank_sha256"] == b["rank_sha256"]
    for horizon in HZ:
        assert a["horizons"][horizon]["evaluation"] == b["horizons"][horizon]["evaluation"]
    assert first["posthoc"]["windows"] == second["posthoc"]["windows"]
    assert first["checked"] == second["checked"]
    assert first["aggregate_comparisons"]["certified_pairs_checked"] > 0


def test_actual_job_expired_does_not_spawn(tmp_path):
    now = monotonic()
    _, run = runner_050.run_stage({}, tmp_path, "selection", now, now, now)
    assert not run["worker_spawned"]
    assert run["cap_reason"] == "PER_ANCHOR_WALLTIME_CAP_EXCEEDED"

@pytest.fixture(autouse=True)
def collect_child_lines(monkeypatch):
    """Coverage-only launch wrapper, gated in the synthetic test process."""
    import os
    import subprocess
    import sys
    from pathlib import Path
    from uuid import uuid4

    location = os.environ.get("TEMPO_PILOT_050_VERIFICATION_DIR")
    if not location:
        return
    original = subprocess.Popen

    def popen(args, *positional, **options):
        if args[-1] == "v3.rton.empirical.phase2_050.pilot.worker_050":
            trace = Path(location) / f"lines_{uuid4().hex}.json"
            script = Path(__file__).with_name("verify_050.py")
            args = [sys.executable, "-B", "-u", str(script), "--worker", str(trace)]
        return original(args, *positional, **options)

    from v3.rton.empirical.phase2_050.pilot import watchdog_050
    from types import SimpleNamespace
    monkeypatch.setattr(watchdog_050, "subprocess", SimpleNamespace(
        Popen=popen, CREATE_NO_WINDOW=subprocess.CREATE_NO_WINDOW,
        PIPE=subprocess.PIPE, TimeoutExpired=subprocess.TimeoutExpired))

def test_tampered_posthoc_freeze_prevents_all_future_calls(tmp_path):
    from v3.rton.empirical.phase2_050.pilot.worker_050 import posthoc

    class FutureSentinel:
        def future(self, *_args):
            pytest.fail("forecast read after invalid freeze")

    path = tmp_path / "online_freeze.json"
    expected = seal(path, {"anchors": []})
    path.write_bytes(encode({"anchors": [{"rank_sha256": "changed"}]}))
    with pytest.raises(Blocked, match="SEALED_ARTIFACT_DIGEST_MISMATCH"):
        posthoc({"online_sha256": expected}, FutureSentinel(), tmp_path, lambda: None)


def test_actual_worker_memory_enforcement(tmp_path):
    from dataclasses import replace
    from v3.rton.empirical.phase2_050.pilot.watchdog_050 import run_worker_subprocess

    now = monotonic()
    limits = replace(runner_050.LIMITS, peak_memory_cap_bytes=16 * 2**20)
    ledger = CheckpointLedger(journal_path=tmp_path / "job", allowed_horizons=HZ)
    result = run_worker_subprocess(
        worker_request={}, ledger=ledger, limits=limits, anchor_start_monotonic=now,
        anchor_deadline_monotonic=now + 2, total_deadline_monotonic=now + 2,
    )
    assert result["job_stats"]["active_processes"] == 0
    assert result["job_stats"]["peak_job_memory_bytes"] <= limits.peak_memory_cap_bytes
    assert result["exit_code"] != 0
