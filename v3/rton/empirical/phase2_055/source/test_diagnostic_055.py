from pathlib import Path

import pytest

from .diagnostic_055 import inspect, verified_policy
from ...phase2_051.source.positions_051 import digest


def test_descriptive_type_without_vocabulary_gate():
    sample = (b'<PutDataRequest><Positions><MetaData Type="New-Marker" MatchId="hidden">'
              b'<PitchSize X="105.00" Y="68.00"/></MetaData>'
              b'<FrameSet GameSection="firstHalf" TeamId="hidden" PersonId="hidden">'
              b'<Frame N="42" T="hidden" X="123.45" Y="3"/>')
    audit = {}
    literal = inspect(sample, audit)
    assert literal == b"New-Marker"
    assert audit["markers"]["metadata_type"] == {
        "length": 10, "sha256": digest(literal), "local_fixture": "type.literal"
    }
    assert audit["markers"]["pitch"] == {"X": "105.00", "Y": "68.00"}
    assert audit["markers"]["periods"] == ["firstHalf"]
    assert audit["markers"]["frameset_classes"] == ["non_ball"]
    assert "hidden" not in str(audit)
    assert "123.45" not in str(audit)
    assert audit["structures"][-1]["attributes"] == ["N", "T", "X", "Y"]


@pytest.mark.parametrize("payload", [
    b'<!DOCTYPE PutDataRequest [<!ENTITY e SYSTEM "file:///hidden">]>',
    b'<?fetch external?>',
    b'<PutDataRequest><Positions><Events/>',
    b'<PutDataRequest xmlns="urn:other"><Positions/>',
    b'<PutDataRequest>unexpected text</PutDataRequest>',
    b'<PutDataRequest><Positions><MetaData Type="bad&#10;marker"/>',
])
def test_rejects_forbidden_or_unexpected_layout(payload):
    audit = {}
    with pytest.raises(ValueError):
        inspect(payload, audit)
    assert isinstance(audit["parser_offset"], int)


def test_policy_digest_mismatch_is_rejected():
    with pytest.raises(ValueError, match="POLICY_DIGEST"):
        verified_policy("0" * 64)


def test_pinned_policy_and_one_open_fixture(monkeypatch, tmp_path):
    from . import diagnostic_055 as diagnostic

    entry, limits = verified_policy(diagnostic.POLICY)
    assert entry["stat_fingerprint"][2] == 418524833
    data = (b'<PutDataRequest><Positions CoordinateUnit="m"><MetaData Type="new">'
            b'<PitchSize X="105.00" Y="68.00"/></MetaData></Positions></PutDataRequest>')
    source = tmp_path / "fixture.xml"
    source.write_bytes(data)
    from ...phase2_051.source.positions_051 import stamp
    info = source.stat()
    entry = dict(path=str(source), relative_path=source.name,
                 stat_fingerprint=stamp(info), hard_link_count=info.st_nlink,
                 file_attributes=info.st_file_attributes)
    limits = dict(max_input_bytes=len(data), partial_sha256=digest(data),
                  first_65536_sha256=digest(data))
    monkeypatch.setattr(diagnostic.prior, "ROOT", tmp_path)
    monkeypatch.setattr(diagnostic, "HOME", tmp_path)
    monkeypatch.setattr(diagnostic, "ATTEMPT", tmp_path)
    audit = {}
    from time import monotonic
    diagnostic.capture(entry, limits, monotonic() + 10, audit)
    assert (audit["source_opens"], audit["source_reads"], audit["source_bytes"]) == (1, 1, len(data))
    assert audit["markers"]["Positions.CoordinateUnit"] == "m"
    assert (tmp_path / "type.literal").read_bytes() == b"new"
    with pytest.raises(FileExistsError):
        diagnostic.capture(entry, limits, monotonic() + 10, {})
    with pytest.raises(ValueError, match="SOURCE_PATH_PIN"):
        diagnostic.capture({**entry, "hard_link_count": 99}, limits, monotonic() + 10, {})
    with pytest.raises(ValueError, match="SOURCE_PATH_SCOPE"):
        diagnostic.capture({**entry, "path": "elsewhere"}, limits, monotonic() + 10, {})
