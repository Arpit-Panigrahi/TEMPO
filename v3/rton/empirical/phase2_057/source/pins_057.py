"""Verify retained evidence and the new independent, single-use grant."""
from datetime import datetime, timezone
from pathlib import Path

from ...phase2_051.source.positions_051 import LIMIT, MATCH, TRACKING, digest, file_digest
from ...phase2_052.source.launch_052 import ROOT, checked_file
from ...phase2_056.source.policy_056 import HOME as PRIOR, POLICY_SHA, TYPE, TYPE_SHA

HOME = Path(__file__).resolve().parent
ACCEPTANCE = HOME.parent / 'acceptance'
SOURCE_SHA = 'd3dd92e509421a6466acb0a083c009035f1751bc5fd9ef42ffa8f20d01cf7d49'
READY_056 = 'aba980ef71d2d37646fc64ad15f9cccb7eb2c23854b8c9f74862a94caf4ac66c'
ROSTER_056 = '9a490a0d47c6e9e79878b41398c7f7ba1f7f3e9baf34ace441cd71b4285a194f'
DIAGNOSTIC_055 = '2d68ff6bce6cf8b96129fb78201c8e4789c78e58cdab1faf0298afb9b4c6a5ed'
SOURCE_BYTES = 418524833
JOIN = 'static_attempt_056/offline_join.json'
ATTEMPT = 'index_attempt_057'
INDEX_NAME = ATTEMPT + '/index'
CODE = ('pins_057.py', 'launch_057.py', 'ingest_057.py', 'release_057.py', 'test_source_057.py',
        'preflight_057.py', 'finish_057.py', '../pilot/admission_057.py', '../pilot/cli_057.py', '../pilot/worker_057.py')


def evidence():
    checked_file(PRIOR / 'READY_056.json', READY_056)
    roster = checked_file(PRIOR / 'ROSTER_READY_056.json', ROSTER_056)
    if (roster['status'], roster['counts'], roster['pitch_m'], roster['outcome_fields_admitted']) != (
            'ROSTER_READY', {'away': 20, 'home': 20}, [105, 68], False):
        raise ValueError('RETAINED_ROSTER_SCOPE')
    for name in ('static_attempt_056/scan.json', 'static_attempt_056/job.json'):
        checked_file(PRIOR / name, roster['files_sha256'][name])
    checked_file(TYPE.parents[1] / 'DIAGNOSTIC_READY_055.json', DIAGNOSTIC_055)
    with TYPE.open('rb') as stream:
        literal = stream.read(11)
    if len(literal) != 10 or digest(literal) != TYPE_SHA or roster['type_fixture_sha256'] != TYPE_SHA:
        raise ValueError('RETAINED_TYPE_FIXTURE')
    join = checked_file(PRIOR / JOIN, roster['files_sha256'][JOIN])
    policy = checked_file(PRIOR.parent / 'acceptance' / 'EARLY_POLICY_056.json', POLICY_SHA)
    entry, = policy['tracking_allowlist']
    if (entry['path'], entry['prior_local_sha256'], entry['stat_fingerprint'][2], policy['match_id']) != (
            str(ROOT / TRACKING), SOURCE_SHA, SOURCE_BYTES, MATCH):
        raise ValueError('TRACKING_SCOPE')
    pins = {'source_ready_056_sha256': READY_056, 'roster_ready_056_sha256': ROSTER_056,
            'join_sha256': roster['files_sha256'][JOIN], 'type_fixture_sha256': TYPE_SHA,
            'diagnostic_ready_055_sha256': DIAGNOSTIC_055}
    return entry, join, literal, pins


def verify_preflight(expected_sha):
    current = checked_file(HOME / 'PREFLIGHT_READY_057.json', expected_sha)
    entry, join, literal, pins = evidence()
    files = current['code_sha256']
    if (current['status'] != 'PREFLIGHT_READY' or current['retained'] != pins
            or current['tracking_sha256'] != SOURCE_SHA or current['tracking_stat_fingerprint'] != entry['stat_fingerprint']
            or files.keys() != set(CODE) or any(file_digest(HOME / name) != sha for name, sha in files.items())):
        raise ValueError('PREFLIGHT_PIN')
    verification = current['verification']
    for name in ('fixture_tests.txt', 'fixture_trace.json'):
        if file_digest(HOME / name) != verification['files_sha256'][name]:
            raise ValueError('PREFLIGHT_TEST_PIN')
    if verification['test_exit'] != 0 or verification['line_percent'] < 80:
        raise ValueError('PREFLIGHT_TEST_GATE')
    return entry, join, literal


def index_grant(grant_sha, preflight_sha):
    approval = checked_file(ACCEPTANCE / 'INDEX_APPROVAL_057.json', grant_sha)
    entry, join, literal = verify_preflight(preflight_sha)
    required = {
        'schema': 'rton.empirical.index_approval.v057', 'status': 'APPROVED',
        'preflight_sha256': preflight_sha, 'tracking_sha256': SOURCE_SHA,
        'tracking_stat_fingerprint': entry['stat_fingerprint'], 'max_source_opens': 1,
        'max_input_bytes': LIMIT, 'monotonic_seconds': 600, 'win32_job_memory_bytes': LIMIT,
        'retries': 0, 'event_xml_opens': 0, 'static_metadata_opens': 0,
        'new_tracking_diagnostic_opens': 0, 'latch': 'source/one_index_057.lock',
    }
    verified_grant(approval, required)
    return entry, join, literal


def verified_grant(approval, required):
    if approval.keys() != required.keys() | {'expires_utc'} or any(approval[k] != v for k, v in required.items()):
        raise ValueError('APPROVAL_SCOPE')
    expiry = datetime.fromisoformat(approval['expires_utc'])
    if expiry.tzinfo is None or datetime.now(timezone.utc) >= expiry:
        raise ValueError('APPROVAL_EXPIRED')


