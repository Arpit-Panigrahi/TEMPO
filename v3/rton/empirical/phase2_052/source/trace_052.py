"""Trace the exact fixture suite without adding a dependency."""
import dis
import json
import sys
import types
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[4]))
MODULES = ('diagnostic_052.py', 'launch_052.py', 'positions_052.py', 'index_052.py')
hits = {str(HERE / module): set() for module in MODULES}


def trace(frame, event, _):
    name = frame.f_code.co_filename
    if event == 'call':
        return trace if name in hits else None
    if event == 'line':
        hits[name].add(frame.f_lineno)
    return trace


def lines(code):
    active = {line for _, line in dis.findlinestarts(code) if line and line > 0}
    for const in code.co_consts:
        if isinstance(const, types.CodeType):
            active |= lines(const)
    return active


sys.settrace(trace)
try:
    status = pytest.main(['-q', '-p', 'no:cacheprovider', '--basetemp', sys.argv[1],
                          *map(str, sorted(HERE.glob('test_*_052.py')))])
finally:
    sys.settrace(None)
report = {}
for name, executed in hits.items():
    active = lines(compile(Path(name).read_bytes(), name, 'exec'))
    report[Path(name).name] = {'covered': len(executed & active), 'executable': len(active),
                              'missing': sorted(active - executed)}
covered = sum(row['covered'] for row in report.values())
total = sum(row['executable'] for row in report.values())
percent = 100 * covered / total
with (HERE / 'coverage_final.json').open('x', encoding='ascii') as stream:
    json.dump({'files': report, 'percent': percent, 'covered': covered, 'executable': total}, stream, indent=2)
sys.exit(int(status != 0 or percent < 80))
