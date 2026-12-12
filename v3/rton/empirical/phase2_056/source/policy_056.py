"""Check immutable reviewer policies and retained diagnostic evidence."""
import json
from datetime import datetime, timezone
from pathlib import Path

from ...phase2_051.source.positions_051 import LIMIT, file_digest
from ...phase2_052.source.launch_052 import HEAD, ROOT, checked_file

HOME = Path(__file__).resolve().parent
ACCEPTANCE = HOME.parent / 'acceptance'
OLD = HOME.parents[1] / 'phase2_055'
POLICY_SHA = '63e72a85091a7234d230e990b5f399b7d9e63c1ec5d4a602718722f05906fbdd'
OLD_POLICY_SHA = 'ab13920947ff520db4b8474c5fa05d52e03a275aa02f6f57f8d7bdc4ab91f582'
DIAGNOSTIC_SEALS = {
    'DIAGNOSTIC_READY_055.json': '2d68ff6bce6cf8b96129fb78201c8e4789c78e58cdab1faf0298afb9b4c6a5ed',
    'READY_055.json': '421f72ae805da848a9b05a18884ec444632a966a56721e9c3fb5f661a87783ea',
}
TYPE_SHA = 'd7aa4dd5d3e23ed5dba3d55020c9929424b764dfabd39cdf3a693b00abaf447a'
TYPE = OLD / 'source' / 'diagnostic_attempt' / 'type.literal'
TIMES = {'static': 30, 'index': 600}


def policy():
    current = checked_file(ACCEPTANCE / 'EARLY_POLICY_056.json', POLICY_SHA)
    old = checked_file(OLD / 'acceptance' / 'EARLY_POLICY_055.json', OLD_POLICY_SHA)
    if (current['git_head'] != HEAD or current['match_id'] != old['match_id']
            or current['deny_all_other_payload_paths'] is not True
            or current['new_tracking_diagnostic_opens'] != 0 or current['event_xml_opens'] != 0
            or current['tracking_allowlist'] != old['tracking_allowlist']
            or current['status'] != 'OFFLINE_STATIC_READ_AUTHORIZED_INDEX_CONDITIONAL'):
        raise ValueError('EARLY_POLICY_SCOPE')
    candidate = current['static_metadata_candidate']
    keys = ('path', 'stat_fingerprint', 'historical_local_sha256', 'role')
    if any(candidate[k] != old['static_metadata_candidate'][k] for k in keys):
        raise ValueError('STATIC_POLICY_IDENTITY')
    now = datetime.now(timezone.utc)
    if not datetime.fromisoformat(current['issued_utc']) <= now < datetime.fromisoformat(current['expires_utc']):
        raise ValueError('EARLY_POLICY_EXPIRED')
    for mode, field, cap in (('static', 'static_metadata', 2**24), ('index', 'index', LIMIT)):
        scope = current[field]
        if (scope['max_attempts'], scope['max_source_opens'], scope['max_input_bytes'], scope['monotonic_seconds'],
                scope['win32_job_memory_bytes'], scope['retries'], scope['latch_mode'], scope['latch']) != (
                1, 1, cap, TIMES[mode], LIMIT, 0, 'CREATE_NEW', f'source/one_{mode}_056.lock'):
            raise ValueError('EARLY_POLICY_LIMITS')
    if current['index']['prior_conditional_source_opens'] != 0:
        raise ValueError('INDEX_GRANT_CONSUMED')
    evidence = current['prior_evidence']
    if (evidence['source_seals_sha256'] != DIAGNOSTIC_SEALS or evidence['type_fixture_sha256'] != TYPE_SHA
            or evidence['type_fixture_path'] != str(TYPE) or evidence['type_fixture_bytes'] != 10):
        raise ValueError('DIAGNOSTIC_POLICY_PIN')
    for name, sha in DIAGNOSTIC_SEALS.items():
        if file_digest(OLD / 'source' / name) != sha:
            raise ValueError('DIAGNOSTIC_SEAL_PIN')
    if TYPE.stat().st_size != 10 or file_digest(TYPE) != TYPE_SHA:
        raise ValueError('DIAGNOSTIC_LITERAL_PIN')
    return current


def approval(expected_sha):
    current = policy()
    approved = checked_file(ACCEPTANCE / 'INDEX_APPROVAL_056.json', expected_sha)
    tracking, = current['tracking_allowlist']
    roster_sha = approved['roster_ready_sha256']
    required = {
        'schema_version': 1, 'status': 'APPROVED', 'policy_sha256': POLICY_SHA,
        'tracking_sha256': tracking['prior_local_sha256'],
        'tracking_stat_fingerprint': tracking['stat_fingerprint'],
        'max_source_opens': 1, 'max_input_bytes': LIMIT, 'monotonic_seconds': 600,
        'win32_job_memory_bytes': LIMIT, 'retries': 0, 'prior_conditional_source_opens': 0,
        'event_xml_opens': 0, 'new_tracking_diagnostic_opens': 0,
    }
    if approved.keys() != required.keys() | {'roster_ready_sha256', 'expires_utc', 'reviewed_files_sha256'}:
        raise ValueError('INDEX_APPROVAL_FIELDS')
    if any(approved[k] != v for k, v in required.items()):
        raise ValueError('INDEX_APPROVAL_SCOPE')
    expiry = datetime.fromisoformat(approved['expires_utc'])
    if not datetime.now(timezone.utc) < expiry <= datetime.fromisoformat(current['expires_utc']):
        raise ValueError('INDEX_APPROVAL_EXPIRED')
    roster = checked_file(HOME / 'ROSTER_READY_056.json', roster_sha)
    if (roster['status'] != 'ROSTER_READY' or roster['policy_sha256'] != POLICY_SHA
            or roster['historical_local_sha256'] != current['static_metadata_candidate']['historical_local_sha256']
            or roster['outcome_fields_admitted'] is not False
            or roster['diagnostic_seals_sha256'] != DIAGNOSTIC_SEALS):
        raise ValueError('ROSTER_APPROVAL_SCOPE')
    names = {'launch_056.py', 'roster_056.py', 'tracking_056.py', 'test_source_056.py',
             'static_attempt_056/job.json', 'static_attempt_056/scan.json'}
    hashes = approved['reviewed_files_sha256']
    if hashes.keys() != names or any(hashes[n] != roster['files_sha256'][n]
                                    or file_digest(HOME / n) != hashes[n] for n in names):
        raise ValueError('INDEX_APPROVAL_CODE_PIN')
    name = 'static_attempt_056/offline_join.json'
    join = checked_file(HOME / name, roster['files_sha256'][name])
    return roster_sha, join
