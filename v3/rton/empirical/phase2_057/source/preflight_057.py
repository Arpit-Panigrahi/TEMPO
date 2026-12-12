"""Run targeted fixture verification and create the immutable preflight marker."""
import contextlib
import dis
import json
import sys
from pathlib import Path

from types import CodeType

from ...phase2_051.source.positions_051 import file_digest
from ...phase2_056.source.launch_056 import atomic
HOME = Path(__file__).resolve().parent

TARGETS = ('ingest_057.py', 'release_057.py', 'pins_057.py')
SUPPLEMENTAL = ('launch_057.py', 'finish_057.py', 'preflight_057.py',
                '../pilot/admission_057.py', '../pilot/cli_057.py', '../pilot/worker_057.py')


def executable(code):
    own = {line for offset, line in dis.findlinestarts(code) if line and offset}
    for constant in code.co_consts:
        if isinstance(constant, CodeType):
            own.update(executable(constant))
    return own


def verify():
    import pytest

    paths = {str((HOME / name).resolve()): set() for name in TARGETS + SUPPLEMENTAL}

    def trace(frame, event, _):
        name = frame.f_code.co_filename
        if event == 'line' and name in paths:
            paths[name].add(frame.f_lineno)
        return trace if name in paths else None

    args = ('--import-mode=importlib', '-p', 'no:cacheprovider', '--basetemp',
            str(HOME / 'fixture_temp_03'), str(HOME / 'test_source_057.py'))
    with (HOME / 'fixture_tests.txt').open('x', encoding='utf-8') as log:
        with contextlib.redirect_stdout(log), contextlib.redirect_stderr(log):
            sys.settrace(trace)
            try:
                exit_code = int(pytest.main(list(args)))
            finally:
                sys.settrace(None)
    files = {}
    for name in TARGETS + SUPPLEMENTAL:
        path = (HOME / name).resolve()
        lines = executable(compile(path.read_text(encoding='ascii'), str(path), 'exec'))
        files[name] = {'covered': len(lines & paths[str(path)]), 'executable': len(lines),
                       'uncovered': sorted(lines - paths[str(path)])}
    totals = [sum(item[key] for name, item in files.items() if name in TARGETS) for key in ('covered', 'executable')]
    trace_report = {'scope': list(TARGETS), 'files': files, 'covered': totals[0], 'executable': totals[1],
                    'line_percent': round(100 * totals[0] / totals[1], 2), 'test_exit': exit_code,
                    'whole_production': {key: sum(item[key] for item in files.values()) for key in ('covered', 'executable')},
                    'outside_trace': ['live Windows Job child process', 'live pilot execution'],
                    'scope_note': 'Gate covers new parser, retained evidence/grant validation and offline index construction. Whole-file denominator includes copied 056 Windows launcher and bridge scaffolding as well as finalizer.'}
    atomic(HOME / 'fixture_trace.json', trace_report)
    return exit_code


def seal():
    from .pins_057 import CODE, SOURCE_SHA, evidence

    entry, _, _, pins = evidence()
    trace = json.loads((HOME / 'fixture_trace.json').read_bytes())
    if trace['test_exit'] or trace['line_percent'] < 80:
        raise ValueError('FIXTURE_GATE_FAILED')
    names = ('fixture_tests.txt', 'fixture_trace.json')
    verification = {**trace, 'files_sha256': {name: file_digest(HOME / name) for name in names}}
    atomic(HOME / 'PREFLIGHT_READY_057.json', {
        'schema': 'rton.empirical.preflight.v057', 'status': 'PREFLIGHT_READY',
        'tracking_sha256': SOURCE_SHA, 'tracking_stat_fingerprint': entry['stat_fingerprint'],
        'code_sha256': {name: file_digest(HOME / name) for name in CODE}, 'retained': pins,
        'verification': verification,
        'role_semantics': {'player_and_team': 'static PersonId join', 'roster_team_mismatch': 'audited, retained',
                           'ball': 'case-insensitive trimmed TeamId ball with role conflict checks',
                           'nonroster': 'excluded by PersonId, official only with affirmative marker',
                           'type': 'actual 055 fixture compared for audit, no descriptive Type gate'},
        'stage_plan': {'path': 'index_attempt_057/stage.sqlite', 'max_bytes': 2**30,
                       'projection': ['pseudonymous role keys', 'period', 'N', 'T', 'X', 'Y', 'Z',
                                      'BallStatus', 'source offsets', 'projected hashes'],
                       'disposition': 'quarantine blocks release; original stage retained for offline review',
                       'release': 'candidate built offline within Job; separate independent release approval'},
        'conditions': {'input_max_bytes': 2**31, 'job_memory_bytes': 2**31, 'seconds': 600,
                       'source_opens': 1, 'retries': 0},
    })


if __name__ == '__main__':
    raise SystemExit({'verify': verify, 'seal': seal}[sys.argv[1]]())




