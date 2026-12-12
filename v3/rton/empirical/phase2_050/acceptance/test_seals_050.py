"""Test acceptance tooling against deliberately damaged local evidence."""
import json

import pytest

import preservation_050
from seals_050 import sha, snapshots, verify


def test_manifest_and_tamper(tmp_path):
    marker = tmp_path / "READY_050.json"
    assert verify(marker)["reason"] == "MISSING_MARKER"
    unit = tmp_path / "unit.py"
    unit.write_bytes(b"# sealed\n")
    digest = sha(unit)
    marker.write_text(json.dumps({"status": "READY", "owned_files_sha256": {"unit.py": digest}}))
    assert verify(marker)["status"] == "PASS"
    unit.write_bytes(b"# changed\n")
    assert verify(marker)["mismatches"] == ["unit.py"]
    unit.unlink()
    (tmp_path / "other.py").touch()
    assert "all owner Python" in verify(marker)["reason"]


@pytest.mark.parametrize(("raw", "expected"), [
    ('{"files_sha256":{}}', "Empty"),
    ('{"files_sha256":{"../a":"' + "a" * 64 + '"}}', "Unsafe"),
    ('{"files_sha256":{"a":"a"}}', "Invalid manifest digest"),
    ('{"files_sha256":{},"files_sha256":{}}', "Duplicate"),
])
def test_untrusted_manifest(tmp_path, raw, expected):
    marker = tmp_path / "READY_050.json"
    marker.write_text(raw)
    result = verify(marker)
    assert result["status"] == "FAIL" and expected in result["reason"]


def test_historical_manifest_evidence():
    records = snapshots()
    assert sum(value["files_checked"] for name, value in records.items() if "phase1_" in name) == 955
    assert all(value["status"] == "PASS" for name, value in records.items() if "phase1_" in name)


def test_historical_preservation_snapshot(capsys):
    preservation_050.main()
    result = json.loads(capsys.readouterr().out)
    assert result["head"] == result["expected_head"]
    assert result["historical_code_protocol_expected"] == len(result["historical_code_protocol_current"])
    assert not result["historical_code_protocol_mismatches"]
    assert not result["historical_code_protocol_missing"]
    assert result["gitignore"]["handoff_sha256"] != result["gitignore"]["worktree_sha256"]
    assert result["gitignore"]["head_sha256"] == result["gitignore"]["worktree_sha256"]
