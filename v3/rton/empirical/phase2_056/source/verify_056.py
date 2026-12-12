"""Trace scoped fixture paths with stdlib coverage, without writing bytecode."""
import json
import sys
import trace
from pathlib import Path

import pytest

source = Path(__file__).resolve().parent
root = source.parent
modules = [
    'source/roster_056.py', 'source/tracking_056.py', 'source/policy_056.py',
    'source/launch_056.py', 'source/seal_roster_056.py', 'pilot/admission_056.py',
    'pilot/cli_056.py', 'pilot/worker_056.py',
]
test_logs = root / 'source' / 'verification_complete_056'
test_logs.mkdir()
tracer = trace.Trace(count=True, trace=False)
status = int(tracer.runfunc(
    pytest.main, ['-q', '-p', 'no:cacheprovider', '--basetemp', str(test_logs / 'pytest_temp'),
                  str(source / 'test_source_056.py'), str(source / 'test_retained_056.py')],
))
hits = {}
for (name, line), count in tracer.results().counts.items():
    path = Path(name)
    if count and path.is_relative_to(root):
        hits.setdefault(path.relative_to(root).as_posix(), set()).add(line)
coverage = {}
for name in modules:
    path = root / name
    executable = {line for line in trace._find_executable_linenos(str(path)) if line and line > 0}
    covered = executable & hits.get(name, set())
    coverage[name] = {'covered': len(covered), 'executable': len(executable),
                      'uncovered': sorted(executable - covered)}
covered = sum(row['covered'] for row in coverage.values())
total = sum(row['executable'] for row in coverage.values())
result = {'test_exit': status, 'covered': covered, 'executable': total,
          'percent': round(100 * covered / total, 2), 'files': coverage,
          'source_percent': round(100 * sum(row['covered'] for name, row in coverage.items() if name.startswith('source/')) / sum(row['executable'] for name, row in coverage.items() if name.startswith('source/')), 2),
          'scope': 'Parent fixture trace of all added production modules; Windows child verified live outside trace.'}
(test_logs / 'coverage_056.json').write_text(json.dumps(result, sort_keys=True), encoding='utf-8')
print({k: result[k] for k in ('test_exit', 'covered', 'executable', 'percent')})
sys.exit(status)




