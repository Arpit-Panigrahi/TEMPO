"""Publish the final disposition and admit only an independently reviewed candidate."""
import json
import sys

from ...phase2_051.source.positions_051 import LIMIT, file_digest
from ...phase2_052.source.launch_052 import checked_file
from ...phase2_056.source.launch_056 import atomic
from .pins_057 import ACCEPTANCE, ATTEMPT, CODE, HOME, INDEX_NAME, SOURCE_SHA, verified_grant, verify_preflight


def finish(reason, index_approval_sha=None, release_sha=None):
    preflight = HOME / 'PREFLIGHT_READY_057.json'
    preflight_sha = file_digest(preflight) if preflight.is_file() else None
    hashes = {name: file_digest(HOME / name) for name in CODE}
    attempt_files = ('scan.json', 'job.json', 'structural.json', 'worker.stdout', 'worker.stderr')
    for name in attempt_files:
        relative = f'{ATTEMPT}/{name}'
        if (HOME / relative).is_file():
            hashes[relative] = file_digest(HOME / relative)

    scan_name, job_name = f'{ATTEMPT}/scan.json', f'{ATTEMPT}/job.json'
    audit = (checked_file(HOME / scan_name, hashes[scan_name]) if scan_name in hashes else {})
    job = (checked_file(HOME / job_name, hashes[job_name]) if job_name in hashes else None)
    latch = HOME / 'one_index_057.lock'
    if latch.is_file():
        hashes[latch.name] = file_digest(latch)
        latch_data = json.loads(latch.read_bytes())
        if index_approval_sha is None:
            index_approval_sha = latch_data['grant_sha']
    marker = {
        'schema': 'rton.empirical.source_ready.v057', 'status': 'BLOCKED',
        'reason': reason, 'policy_sha256': preflight_sha, 'index_approval_sha256': index_approval_sha,
        'files_sha256': hashes, 'structural_audit': audit, 'job': job,
        'index_source_opens': audit.get('source_opens', None if latch.is_file() else 0),
        'index_source_bytes': audit.get('source_bytes', None if latch.is_file() else 0),
        'index_wall_s': job['wall_seconds'] if job else None,
        'tracking_sha256': SOURCE_SHA if audit.get('historical_sha_matched') else None,
        'index_manifest_sha256': None, 'candidate_manifest_sha256': audit.get('index_manifest_sha256'),
        'source_kind': 'idsse_tracking_measurement', 'publisher_checksum_verified': False,
        'local_provenance': 'conditional', 'phase1_formal': 'PASS', 'complete_primary': 0, 'planned_primary': 10,
        'tactical_attempts': 0, 'event_xml_opens': 0, 'static_metadata_opens': 0, 'new_tracking_diagnostic_opens': 0,
        'disclosure': 'The R18 reviewer encountered published summary outcomes. R20 experimental inputs exclude outcomes.',
        'rights': {'license': 'CC BY 4.0', 'attribution': 'Bassek et al.; DFL / Sportec Solutions AG',
                   'paper_doi': '10.1038/s41597-025-04505-y', 'dataset_doi': '10.6084/m9.figshare.28196177'},
        'causal_read_limit': 'Same-period logical rows use frame ID and time cutoff. SQLite physical pages can include neighboring rows. Integrity verification is offline.',
    }
    if release_sha is not None:
        verify_preflight(preflight_sha)
        if (audit.get('status') != 'INDEX_CANDIDATE' or not audit.get('historical_sha_matched')
                or job['exit'] != 0 or job['timed_out'] or job['memory_limit_bytes'] != LIMIT
                or latch_data != {'grant_sha': index_approval_sha, 'preflight_sha': preflight_sha}
                or file_digest(ACCEPTANCE / 'INDEX_APPROVAL_057.json') != index_approval_sha):
            raise ValueError('RELEASE_CANDIDATE_NOT_VERIFIED')
        required = {
            'schema': 'rton.empirical.index_release.v057', 'status': 'APPROVED',
            'preflight_sha256': preflight_sha, 'index_approval_sha256': index_approval_sha,
            'scan_sha256': hashes[scan_name], 'job_sha256': hashes[job_name],
            'stage_sha256': audit['stage_sha256'], 'index_manifest_sha256': audit['index_manifest_sha256'],
        }
        approval = checked_file(ACCEPTANCE / 'INDEX_RELEASE_057.json', release_sha)
        verified_grant(approval, required)
        manifest_name = INDEX_NAME + '/manifest.json'
        manifest = checked_file(HOME / manifest_name, required['index_manifest_sha256'])
        if (manifest['tracking_sha256'] != SOURCE_SHA or manifest['source_bytes'] != audit['source_bytes']
                or manifest['events_read'] != 0
                or file_digest(HOME / INDEX_NAME / 'rows.sqlite') != manifest['database_sha256']
                or file_digest(HOME / ATTEMPT / 'stage.sqlite') != audit['stage_sha256']):
            raise ValueError('RELEASE_ARTIFACT_MISMATCH')
        hashes[manifest_name] = required['index_manifest_sha256']
        marker.update(status='READY', reason=None, index_manifest_sha256=required['index_manifest_sha256'],
                      index_release_sha256=release_sha,
                      pilot_module='v3.rton.empirical.phase2_057.pilot.cli_057')
    atomic(HOME / 'READY_057.json', marker)


if __name__ == '__main__':
    finish(*sys.argv[1:])

