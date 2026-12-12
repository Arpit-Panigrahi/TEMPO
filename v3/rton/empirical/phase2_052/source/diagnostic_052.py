"""Capture structural-only evidence from a single bounded tracking prefix."""
import os
from xml.parsers import expat

from v3.rton.empirical.phase2_051.source.positions_051 import checkpoint, digest, stamp

MAX_BYTES = 65536
OLD_PATH = ('PutDataRequest', 'Positions', 'FrameSet', 'Frame')


def qualified(name):
    namespace, _, local = name.rpartition(' ')
    return [namespace, local]


def inspect(data, audit):
    parser = expat.ParserCreate(namespace_separator=' ')
    path = []
    shapes = {}
    audit['structures'] = []

    def start(name, attrs):
        node = qualified(name)
        path.append(node)
        if len(path) > 8 or len(shapes) >= 64:
            raise ValueError('DIAGNOSTIC_STRUCTURE_LIMIT')
        record = {'offset': parser.CurrentByteIndex, 'path': list(path),
                  'attributes': [qualified(key) for key in sorted(attrs)]}
        signature = tuple(tuple(item) for item in path + record['attributes'])
        if signature not in shapes:
            shapes[signature] = True
            audit['structures'].append(record)
        expected = [['', tag] for tag in OLD_PATH[:len(path)]]
        if path != expected:
            audit.setdefault('unexpected', record)
        if any(token in node[1].lower() for token in ('event', 'matchinformation', 'lineup')):
            raise ValueError('UNEXPECTED_PAYLOAD_ROLE')
        if len(path) == 1 and node[1] != 'PutDataRequest':
            raise ValueError('UNEXPECTED_PAYLOAD_ROLE')

    def forbidden(*_):
        raise ValueError('FORBIDDEN_XML_CONSTRUCT')

    def text(value):
        if value.strip():
            raise ValueError('UNEXPECTED_XML_TEXT')

    parser.StartElementHandler = start
    parser.EndElementHandler = lambda _: path.pop()
    parser.CharacterDataHandler = text
    parser.StartDoctypeDeclHandler = forbidden
    parser.EntityDeclHandler = forbidden
    parser.ExternalEntityRefHandler = forbidden
    parser.ProcessingInstructionHandler = forbidden
    try:
        parser.Parse(data, False)
    except expat.ExpatError as exc:
        audit['parser_offset'] = parser.ErrorByteIndex
        raise ValueError('MALFORMED_DIAGNOSTIC_XML') from exc
    except ValueError:
        audit['parser_offset'] = parser.CurrentByteIndex
        raise


def capture(source, expected_stat, deadline, audit):
    audit.update(source_opens=0, source_reads=0, source_bytes=0)
    checkpoint(deadline)
    if stamp(source.lstat()) != expected_stat:
        raise ValueError('SOURCE_STAT_CHANGED_BEFORE_DIAGNOSTIC')
    with source.open('rb', buffering=0) as stream:
        audit['source_opens'] = 1
        info = os.fstat(stream.fileno())
        opened = stamp(info)
        if opened[:4] != expected_stat[:4] or info.st_nlink != 1:
            raise ValueError('SOURCE_STAT_CHANGED_BEFORE_DIAGNOSTIC')
        checkpoint(deadline)
        audit['source_reads'] = 1
        data = stream.read(MAX_BYTES)
        audit.update(source_bytes=len(data), partial_sha256=digest(data))
        if stamp(os.fstat(stream.fileno())) != opened or stamp(source.lstat()) != expected_stat:
            raise ValueError('SOURCE_STAT_CHANGED_AFTER_DIAGNOSTIC')
    if len(data) != min(MAX_BYTES, expected_stat[2]):
        raise ValueError('DIAGNOSTIC_SHORT_READ')
    inspect(data, audit)
    checkpoint(deadline)
