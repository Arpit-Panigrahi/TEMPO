"""Seal the final source disposition and preserve the consumed attempt."""
import json

from .launch_056 import atomic
from .policy_056 import ACCEPTANCE, DIAGNOSTIC_SEALS, HOME, OLD, POLICY_SHA, ROOT, TYPE_SHA
from ...phase2_051.source.positions_051 import file_digest

APPROVAL_SHA = '73c86b39c535cc8652788d22c338e5ebd2091490682b73d1924350332c07461a'
ROSTER_SHA = '9a490a0d47c6e9e79878b41398c7f7ba1f7f3e9baf34ace441cd71b4285a194f'
TRACKING_SHA = 'd3dd92e509421a6466acb0a083c009035f1751bc5fd9ef42ffa8f20d01cf7d49'
COVERAGE = 'verification_complete_056/coverage_056.json'
INDEX = HOME / 'index_attempt_056'


def seal():
    scan = json.loads((INDEX / 'scan.json').read_bytes())
    job = json.loads((INDEX / 'job.json').read_bytes())
    coverage = json.loads((HOME / COVERAGE).read_bytes())
    prior = json.loads((ACCEPTANCE / 'EARLY_POLICY_056.json').read_bytes())
    pinned = {
        ACCEPTANCE / 'EARLY_POLICY_056.json': POLICY_SHA,
        ACCEPTANCE / 'INDEX_APPROVAL_056.json': APPROVAL_SHA,
        HOME / 'ROSTER_READY_056.json': ROSTER_SHA,
        **{OLD / 'source' / name: sha for name, sha in DIAGNOSTIC_SEALS.items()},
        **{ROOT / name: sha for name, sha in prior['prior_evidence']['historical_sha256'].items()},
    }
    if any(file_digest(path) != sha for path, sha in pinned.items()):
        raise ValueError('HISTORICAL_EVIDENCE_CHANGED')
    if ((scan['source_opens'], scan['source_bytes'], scan['stream_sha256'], scan['reason'],
         scan['historical_sha_matched'], job['exit'], coverage['test_exit']) !=
            (1, 418524833, TRACKING_SHA, 'UNVERIFIED_TRACKING_ROLE', True, 1, 0)
            or job['timed_out'] or (INDEX / 'index' / 'manifest.json').exists()):
        raise ValueError('FINAL_SOURCE_DISPOSITION_MISMATCH')
    files = ('ROSTER_READY_056.json', 'one_static_056.lock', 'one_index_056.lock',
             'static_attempt_056/scan.json', 'static_attempt_056/job.json',
             'index_attempt_056/scan.json', 'index_attempt_056/job.json',
             'index_attempt_056/worker.stdout', 'index_attempt_056/worker.stderr',
             'index_attempt_056/scan.pending', 'index_attempt_056/index/rows.sqlite',
             'policy_056.py', 'roster_056.py', 'tracking_056.py', 'launch_056.py',
             'seal_roster_056.py', 'seal_source_056.py', 'test_source_056.py',
             'test_retained_056.py', 'verify_056.py', COVERAGE,
             '../pilot/admission_056.py', '../pilot/cli_056.py', '../pilot/worker_056.py')
    atomic(HOME / 'READY_056.json', {
        'schema_version': 'rton.empirical.source_ready.v056', 'status': 'BLOCKED',
        'blocked_reason': scan['reason'], 'structural_errors': scan['structural_errors'],
        'policy_sha256': POLICY_SHA, 'index_approval_sha256': APPROVAL_SHA,
        'roster_ready_sha256': ROSTER_SHA, 'index_manifest_sha256': None,
        'tracking_sha256': TRACKING_SHA, 'historical_tracking_sha_matched': True,
        'index_source_bytes': scan['source_bytes'], 'index_wall_s': job['wall_seconds'],
        'index_source_opens': scan['source_opens'], 'index_source_reads': scan['source_reads'],
        'index_job': job, 'static_metadata_opens': 1, 'event_xml_opens': 0,
        'new_tracking_diagnostic_opens': 0, 'raw_source_retries': 0,
        'complete_real_primary': 0, 'planned_real_primary': 10, 'tactical_attempts': 0,
        'source_kind': 'idsse_tracking_measurement', 'publisher_checksum_verified': False,
        'rights': prior['rights'], 'diagnostic_seals_sha256': DIAGNOSTIC_SEALS,
        'type_fixture_sha256': TYPE_SHA, 'phase1_formal_status': 'PASS',
        'historical_files_sha256': prior['prior_evidence']['historical_sha256'],
        'prior_scope_lapse': prior['prior_evidence']['prior_scope_lapse'],
        'files_sha256': {name: file_digest(HOME / name) for name in files},
        'tests': {'passed': 21, 'exit': 0, 'coverage': coverage},
        'retained_evidence_limitation': (
            'V2 confirms a PersonId roster join and six exclusions in total. The R19 receipt records '
            'the rejected FrameSet offset only. It cannot distinguish an unlisted person from a '
            'competing TeamId mismatch. Remaining bytes were hashed with further parsing disabled, '
            'so retained staging cannot reconstruct the rows. The one-open grant is consumed.'),
        'fixture_artifact_note': (
            'The initial invalid-approval subprocess test left scan.pending alongside the existing '
            'sealed attempt receipt. It has zero source opens. Later tests isolated subprocess '
            'receipts in owned fixture directories. The actual attempt scan and Job files are unchanged.'),
        'policy_loader_note': (
            'Approval handler was implemented after the roster seal. The independent reviewer '
            'permitted this sole change. The final loader digest appears in this file map.'),
        'claim_scope': 'No online selection, tactical evaluation or posthoc forecast validation ran.',
    })


if __name__ == '__main__':
    seal()
