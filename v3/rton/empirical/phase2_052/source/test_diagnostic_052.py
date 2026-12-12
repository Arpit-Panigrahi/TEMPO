import pytest

from v3.rton.empirical.phase2_051.source.positions_051 import digest, stamp
from v3.rton.empirical.phase2_052.source.diagnostic_052 import capture, inspect


def test_structure_only(tmp_path):
    data = (b'<PutDataRequest xmlns:x="urn:test"><Positions><x:Envelope>'
            b'<FrameSet PersonId="PRIVATE"><Frame X="123.45"/></FrameSet>'
            b'</x:Envelope></Positions></PutDataRequest>')
    path = tmp_path / 'fixture.xml'
    path.write_bytes(data)
    audit = {}
    capture(path, stamp(path.stat()), 10**15, audit)
    assert audit['source_opens'] == audit['source_reads'] == 1
    assert audit['source_bytes'] == len(data)
    assert audit['partial_sha256'] == digest(data)
    assert audit['unexpected']['offset'] == data.index(b'<x:Envelope')
    assert audit['unexpected']['path'][-1] == ['urn:test', 'Envelope']
    assert 'PRIVATE' not in str(audit) and '123.45' not in str(audit)


@pytest.mark.parametrize('data, reason', [
    (b'<!DOCTYPE x><PutDataRequest/>', 'FORBIDDEN_XML_CONSTRUCT'),
    (b'<PutDataRequest><?i x?></PutDataRequest>', 'FORBIDDEN_XML_CONSTRUCT'),
    (b'<PutDataRequest><Events secret="private"/></PutDataRequest>', 'UNEXPECTED_PAYLOAD_ROLE'),
    (b'<PutDataRequest>private</PutDataRequest>', 'UNEXPECTED_XML_TEXT'),
    (b'<PutDataRequest><Positions></PutDataRequest>', 'MALFORMED_DIAGNOSTIC_XML'),
])
def test_rejection(data, reason):
    audit = {}
    with pytest.raises(ValueError, match=reason):
        inspect(data, audit)
    assert 'private' not in str(audit)


def test_one_read(tmp_path):
    path = tmp_path / 'fixture.xml'
    path.write_bytes(b'<PutDataRequest>' + b' ' * 100_000)
    audit = {}
    capture(path, stamp(path.stat()), 10**15, audit)
    assert audit['source_bytes'] == 65536
    assert audit['source_reads'] == 1


def test_stat_guard(tmp_path):
    path = tmp_path / 'fixture.xml'
    path.write_bytes(b'<PutDataRequest/>')
    expected = stamp(path.stat())
    path.write_bytes(b'bad input')
    audit = {}
    with pytest.raises(ValueError, match='SOURCE_STAT_CHANGED_BEFORE_DIAGNOSTIC'):
        capture(path, expected, 10**15, audit)
    assert audit['source_reads'] == 0
