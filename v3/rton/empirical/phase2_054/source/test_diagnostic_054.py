import json
import sys
import time
from io import BytesIO
from types import SimpleNamespace

import pytest

from . import diagnostic_054 as diag


def test_windows_job_canary():
    directory = diag.HOME / "canary_054"
    if not directory.exists():
        assert diag.launch("canary") == 0
    job = json.loads((directory / "job.json").read_bytes())
    assert job["exit"] == 0 and job["timed_out"] is False
    assert job["memory_limit_bytes"] == 2**31
    record = json.loads((directory / "scan.json").read_bytes())
    assert record["source_opens"] == 0
    assert record["latch_exclusive"] is True
    assert record["structures"][-1]["attributes"] == ["N", "T", "X", "Y"]
    assert record["markers"]["metadata_type"] == "Tracking"
    assert "SECRET-PLAYER" not in str(record)


@pytest.mark.parametrize("xml", [
    b'<!DOCTYPE PutDataRequest [<!ENTITY a "x">]><PutDataRequest>&a;</PutDataRequest>',
    b'<PutDataRequest><Events/></PutDataRequest>',
    b'<PutDataRequest>nonstructural text</PutDataRequest>',
])
def test_rejects_nonstructural_content(xml):
    with pytest.raises(ValueError):
        diag.inspect(xml, {})


def test_freeform_marker_is_redacted():
    record = {}
    diag.inspect(b'<PutDataRequest><Positions><MetaData Type="SECRET-PLAYER-123"/></Positions></PutDataRequest>', record)
    assert record["markers"]["metadata_type"]["redacted"] is True
    assert "SECRET-PLAYER" not in str(record)


@pytest.mark.parametrize("bad_prefix", [False, True])
def test_fixture_capture(tmp_path, monkeypatch, bad_prefix):
    payload = (b'<PutDataRequest xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance">'
               b'<Positions><MetaData Type="Tracking"/><MetaData><PitchSize X="105" Y="68" Unit="m"/>'
               b'</MetaData><FrameSet TeamId="Ball" GameSection="secondHalf">'
               b'<Frame N="4" T="private" Z="0" BallStatus="1"/>'
               b'</FrameSet></Positions></PutDataRequest>')
    source = tmp_path / "fixture.xml"
    source.write_bytes(payload)
    entry = {"stat_fingerprint": diag.stamp(source.stat())}
    monkeypatch.setattr(diag, "PREFIX", "" if bad_prefix else diag.digest(payload))
    record = {}
    if bad_prefix:
        with pytest.raises(ValueError, match="SOURCE_PREFIX_MISMATCH"):
            diag.capture(source, entry, time.monotonic() + 3, record)
    else:
        diag.capture(source, entry, time.monotonic() + 3, record)
        assert record["markers"]["pitch"] == {"X": "105", "Y": "68"}
        assert record["markers"]["PitchSize.Unit"] == "m"
        assert record["markers"]["ball_status"] == ["1"]
        assert record["namespaces"] == ["http://www.w3.org/2001/XMLSchema-instance"]
    assert (record["source_opens"], record["source_reads"], record["source_bytes"]) == (1, 1, len(payload))


@pytest.mark.parametrize("mode, expected", [("canary", 0), ("diagnostic", 1), ("invalid", 1)])
def test_worker_receipts(tmp_path, monkeypatch, mode, expected):
    closed = []
    monkeypatch.setattr(diag, "HOME", tmp_path)
    monkeypatch.setattr(diag, "OLD", tmp_path)
    monkeypatch.setattr(diag.prior, "require_job", lambda handle: None)
    monkeypatch.setattr(diag.prior, "_KERNEL32", SimpleNamespace(CloseHandle=closed.append))
    monkeypatch.setattr(sys, "stdin", SimpleNamespace(buffer=BytesIO(json.dumps(
        {"mode": mode, "deadline": time.monotonic() + 3}).encode())))
    if mode == "diagnostic":
        (tmp_path / "coordinator_receipt.json").write_bytes(b"mismatched fixture receipt")
    elif mode == "canary":
        (tmp_path / "canary_054").mkdir()
    assert diag.run_worker(111) == expected
    assert closed == [111]
    if mode == "diagnostic":
        record = json.loads((tmp_path / "DIAGNOSTIC_054.json").read_bytes())
        assert record["reason"] == "COORDINATOR_RECEIPT_PIN"
        assert record["source_opens"] == 0
