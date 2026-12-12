"""Measure executable source lines without an external coverage dependency."""
import dis
import json
import sys
import types
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
TARGETS = {HERE / name for name in ('index_051.py', 'positions_051.py', 'launch_051.py')}
EXECUTED = {path: set() for path in TARGETS}


def trace(frame, event, arg):
    if event == 'call':
        path = Path(frame.f_code.co_filename)
        if path in EXECUTED:
            return trace
    if event == 'line':
        EXECUTED[Path(frame.f_code.co_filename)].add(frame.f_lineno)
    return trace if event == 'line' else None


def lines(code):
    result = {
        instruction.positions.lineno for instruction in dis.get_instructions(code)
        if instruction.opname not in {'RESUME', 'RETURN_GENERATOR', 'COPY_FREE_VARS'}
        and instruction.positions.lineno
    }
    for child in code.co_consts:
        if isinstance(child, types.CodeType):
            result.update(lines(child))
    return result


def main():
    sys.settrace(trace)
    try:
        result = pytest.main(['-q', '-p', 'no:cacheprovider', '--basetemp', sys.argv[1],
                              str(HERE / 'test_index_051.py')])
    finally:
        sys.settrace(None)
    report = {}
    for path, reached in sorted(EXECUTED.items()):
        executable = lines(compile(path.read_bytes(), str(path), 'exec'))
        report[path.name] = {'covered': len(executable & reached), 'total': len(executable),
                             'uncovered': sorted(executable - reached)}
    print(json.dumps(report, indent=2))
    return result


if __name__ == '__main__':
    raise SystemExit(main())
