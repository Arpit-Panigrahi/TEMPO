"""Recover the index from the sealed projection, using the static roster universe."""
import json
import sqlite3
import sys
import time
from contextlib import closing

from ...phase2_051.source.positions_051 import LIMIT, MATCH, REAL, checkpoint, digest, encode, file_digest, merge, stamp
from ...phase2_052.source.index_052 import SCHEMA, publish_manifest
from ...phase2_052.source.launch_052 import checked_file
from ...phase2_056.source.launch_056 import atomic
from .pins_057 import ATTEMPT, HOME, ROSTER_056, SOURCE_SHA, evidence, verify_preflight
from .release_057 import EXPECTED_COUNTS, EXPECTED_SPANS, stage_gate, verify_shared_clock

INDEX = ATTEMPT + '/index_offline'
RUN = 'offline_attempt_057'
REPAIR_CODE = ('offline_057.py', 'offline_job_057.py', 'offline_release_057.py', 'test_offline_057.py',
               '../pilot/admission_offline_057.py', '../pilot/cli_offline_057.py', '../pilot/worker_offline_057.py')


def validate_inventory(slots, observed):
    counts = {side: sum(slot.startswith(side) for slot in slots) for side in ('home', 'away')}
    if len(slots) != len(set(slots)) or counts != {'home': 20, 'away': 20} or not set(observed) <= set(slots):
        raise ValueError('OFFLINE_STATIC_ROSTER_SCOPE')
    return counts


def summarize(db, audit):
    observations = 0
    valid_ball = active = 0
    for row, in db.execute('SELECT payload FROM rows'):
        value = json.loads(row)
        players, ball = value['players'], value['ball']
        if len(players) != 22:
            raise ValueError('OFFLINE_HISTORICAL_VALID_PLAYERS')
        if ball['active'] is not True and ball['active'] is not False:
            raise ValueError('OFFLINE_HISTORICAL_BALL_STATUS')
        observations += len(players)
        valid_ball += ball['xyz'] is not None
        active += ball['active'] is True
    summary = {'valid_player_xy': observations, 'valid_ball_xyz': valid_ball, 'active_ball': active,
               'inactive_ball': valid_ball - active}
    if summary != {'valid_player_xy': 3211274, 'valid_ball_xyz': 145967, 'active_ball': 85369, 'inactive_ball': 60598}:
        raise ValueError('OFFLINE_HISTORICAL_MEASUREMENTS')
    audit['historical_v2_mask_check'] = summary


def rebuild(stage, directory, entry, static, audit, deadline):
    stage_gate(audit)
    if file_digest(stage) != audit['stage_sha256']:
        raise ValueError('STAGE_DIGEST_MISMATCH')
    slots = sorted(record[1] for record in static['players'].values())
    directory.mkdir()
    path = directory / 'rows.sqlite'
    with closing(sqlite3.connect(path, uri=True)) as db:
        db.executescript(SCHEMA)
        db.execute('ATTACH DATABASE ? AS stage', (stage.as_uri() + '?mode=ro&immutable=1',))
        observed = [r[0] for r in db.execute("SELECT DISTINCT slot FROM stage.groups WHERE role='roster_player'")]
        static_counts = validate_inventory(slots, observed)
        if db.execute('SELECT count(*) FROM stage.groups WHERE quarantine<>0').fetchone() != (0,):
            raise ValueError('OFFLINE_STAGE_QUARANTINE')
        audit['static_slots'] = static_counts
        audit['tracked_slots'] = {side: sum(slot.startswith(side) for slot in observed) for side in static_counts}
        db.set_progress_handler(lambda: int(deadline <= time.monotonic()), 10000)
        inserted = db.execute('INSERT INTO samples SELECT g.period,f.n,g.slot,f.ts,f.offset,f.payload '
                              'FROM stage.frames f JOIN stage.groups g ON f.group_offset=g.offset '
                              'WHERE g.slot IS NOT NULL AND g.quarantine=0').rowcount
        verify_shared_clock(db, audit)
        counts, origin = merge(db, MATCH, deadline)
        spans = db.execute('SELECT period,min(frame),max(frame),min(ts),max(ts) FROM rows GROUP BY period').fetchall()
        if counts != EXPECTED_COUNTS or spans != EXPECTED_SPANS:
            raise ValueError('TRACKING_HISTORICAL_CLOCKS')
        summarize(db, audit)
        db.execute('DROP TABLE samples')
        db.execute('CREATE UNIQUE INDEX ranked ON rows(rank, period, frame, ts)')
        db.execute('CREATE UNIQUE INDEX clocked ON rows(period, ts, frame)')
        db.commit()
    checkpoint(deadline)
    semantics = {'pitch_m': [105, 68], 'coordinates': 'source_centred_metres', 'slots': slots,
                 'roster_ready_sha256': ROSTER_056, 'nonroster_exclusions': audit['nonroster_exclusions'],
                 'role_join': 'static_person_id', 'ball_role': 'case_insensitive_team_id_ball'}
    manifest = {
        'schema': 'rton.empirical.idsse_index.v051', 'kind': REAL, 'match_id': MATCH,
        'counts': counts, 'origin_utc_us': origin, 'source_bytes': audit['source_bytes'],
        'source_stat': entry['stat_fingerprint'], 'tracking_sha256': SOURCE_SHA,
        'match_fingerprint_sha256': digest(encode([MATCH, SOURCE_SHA, semantics])),
        'semantics_sha256': digest(encode(semantics)), 'events_read': 0,
        'indexed_observations': inserted, 'slots': slots, 'database_sha256': file_digest(path),
        'database_stat': stamp(path.stat()), 'official_checksum_verified': False,
    }
    return publish_manifest(directory, manifest, deadline)


def worker(request):
    start = time.monotonic()
    root = HOME / ATTEMPT
    audit = {'status': 'BLOCKED', 'source_opens': 0, 'source_bytes': 0, 'retries': 0,
             'basis': 'sealed static roster universe with only staged actual observations'}
    try:
        entry, join, _ = verify_preflight(request['preflight_sha'])
        scan = checked_file(root / 'scan.json', request['scan_sha'])
        prior_job = checked_file(root / 'job.json', request['prior_job_sha'])
        if (scan['reason'] != 'TRACKING_ROSTER_INVENTORY' or scan['stream_sha256'] != SOURCE_SHA
                or scan['source_opens'] != 1 or scan['source_bytes'] != entry['stat_fingerprint'][2]
                or prior_job['timed_out'] or prior_job['memory_limit_bytes'] != LIMIT
                or prior_job['exit'] != 1 or not 0 < prior_job['wall_seconds'] < 600):
            raise ValueError('OFFLINE_RECOVERY_BASIS')
        pinned = checked_file(HOME / 'OFFLINE_READY_057.json', request['offline_ready_sha'])
        if (pinned['files_sha256'] != {name: file_digest(HOME / name) for name in REPAIR_CODE}
                or pinned['bindings'] != {k: request[k] for k in ('preflight_sha', 'scan_sha', 'prior_job_sha')}
                or pinned['stage_sha256'] != scan['stage_sha256']):
            raise ValueError('OFFLINE_RECOVERY_PIN')
        manifest = rebuild(root / 'stage.sqlite', HOME / INDEX, entry, join['roster'], scan, request['deadline'])
        audit.update(status='INDEX_CANDIDATE', index_manifest_sha256=manifest,
                     stage_sha256=scan['stage_sha256'], static_slots=scan['static_slots'],
                     tracked_slots=scan['tracked_slots'], historical_v2_mask_check=scan['historical_v2_mask_check'])
    except Exception as exc:
        code = str(exc)
        audit['reason'] = code if type(exc) is ValueError and code.isidentifier() and code.isupper() else type(exc).__name__
    finally:
        audit['worker_seconds'] = time.monotonic() - start
        atomic(HOME / RUN / 'scan.json', audit)
    return int(audit['status'] != 'INDEX_CANDIDATE')


