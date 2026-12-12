from .launch_056 import atomic
from .policy_056 import HOME, POLICY_SHA, DIAGNOSTIC_SEALS, TYPE_SHA
from ...phase2_051.source.positions_051 import file_digest

FILES = ('roster_056.py', 'tracking_056.py', 'test_source_056.py', 'policy_056.py',
         'launch_056.py', 'static_attempt_056/offline_join.json', 'static_attempt_056/scan.json',
         'static_attempt_056/job.json', 'one_static_056.lock')


def seal():
    import json

    scan = json.loads((HOME / FILES[-3]).read_bytes())
    job = json.loads((HOME / FILES[-2]).read_bytes())
    if (scan['status'], scan['historical_sha_matched'], scan['source_opens'], scan['source_reads'],
            scan['source_bytes'], job['exit'], job['timed_out']) != ('STATIC_PROJECTED', True, 1, 1, 11930, 0, False):
        raise ValueError('ROSTER_RECEIPT_INVALID')
    atomic(HOME / 'ROSTER_READY_056.json', {
        'schema_version': 1, 'status': 'ROSTER_READY', 'policy_sha256': POLICY_SHA,
        'historical_local_sha256': scan['stream_sha256'],
        'files_sha256': {name: file_digest(HOME / name) for name in FILES},
        'diagnostic_seals_sha256': DIAGNOSTIC_SEALS, 'type_fixture_sha256': TYPE_SHA,
        'counts': scan['counts'], 'pitch_m': scan['pitch_m'],
        'experimental_schema': ['anonymous_player_slot', 'competing_team_role', 'pitch_m'],
        'static_official_team_count': scan['official_team_count'],
        'official_exclusion': 'Explicit documented tracking official team role; competing roster exclusion required.',
        'ball_classification': 'V2 case-insensitive FrameSet TeamId ball',
        'event_opens': 0, 'static_metadata_opens': 1, 'new_tracking_diagnostic_opens': 0,
        'outcome_fields_admitted': False, 'authoritative_lineup': 'unknown', 'direction': 'unknown',
        'mutation_tests': ['test_roster_noninterference', 'test_causal_payload_noninterference'],
    })


if __name__ == '__main__':
    seal()
