import sqlite3
from time import monotonic

import pytest

from ...phase2_051.source.positions_051 import encode, file_digest
from . import offline_057 as repair
from .ingest_057 import STAGE

SLOTS = [f'{side}{i:02}' for side in ('home', 'away') for i in range(20)]


def test_static_inventory_distinguishes_unobserved():
    observed = SLOTS[:16] + SLOTS[20:36]
    assert repair.validate_inventory(SLOTS, observed) == {'home': 20, 'away': 20}


@pytest.mark.parametrize('slots,observed', [(SLOTS[:-1], SLOTS), (SLOTS, ['away20']), (SLOTS + SLOTS, SLOTS)])
def test_inventory_denial(slots, observed):
    with pytest.raises(ValueError, match='OFFLINE_STATIC_ROSTER_SCOPE'):
        repair.validate_inventory(slots, observed)


def test_summary_refuses_historical_disagreement():
    with sqlite3.connect(':memory:') as db:
        db.execute('CREATE TABLE rows(payload BLOB)')
        audit = {}
        with pytest.raises(ValueError, match='OFFLINE_HISTORICAL_MEASUREMENTS'):
            repair.summarize(db, audit)
        db.execute('INSERT INTO rows VALUES(?)', (encode({'players': {}, 'ball': {}}),))
        with pytest.raises(ValueError, match='OFFLINE_HISTORICAL_VALID_PLAYERS'):
            repair.summarize(db, audit)


def test_stage_only_build(tmp_path, monkeypatch):
    stage = tmp_path / 'stage.sqlite'
    with sqlite3.connect(stage) as db:
        db.executescript(STAGE)
        db.executemany('INSERT INTO groups VALUES(?,1,NULL,NULL,?,?,0,1,NULL)',
                       [(1, 'roster_player', SLOTS[0]), (2, 'ball', 'ball')])
        db.executemany('INSERT INTO frames VALUES(?,?,10000,0,?,NULL)',
                       [(3, 1, encode(['1/1', '2/1', None, None])),
                        (4, 2, encode(['1/1', '2/1', '0/1', True]))])
    before = file_digest(stage)
    audit = {'historical_sha_matched': True, 'structural_complete': True,
             'quarantined_groups': 0, 'global_structural_error': False,
             'nonroster_exclusions': 6, 'categories': {'ball': {'count': 2}},
             'measured_ball_frames': 1, 'active_ball_frames': 1, 'stage_sha256': before, 'source_bytes': 50}
    static = {'players': {str(i): [None, slot] for i, slot in enumerate(SLOTS)}}
    monkeypatch.setattr(repair, 'EXPECTED_COUNTS', {'1': 1})
    monkeypatch.setattr(repair, 'EXPECTED_SPANS', [(1, 10000, 10000, 0, 0)])
    monkeypatch.setattr(repair, 'summarize', lambda *_: None)
    destination = tmp_path / 'index'
    repair.rebuild(stage, destination, {'stat_fingerprint': []}, static, audit, monotonic() + 10)
    assert audit['tracked_slots'] == {'home': 1, 'away': 0}
    assert audit['static_slots'] == {'home': 20, 'away': 20}
    assert file_digest(stage) == before
    with sqlite3.connect(destination / 'rows.sqlite') as db:
        assert db.execute("SELECT json_array_length(json_array(json_extract(payload,'$.players.home00'))) FROM rows").fetchone() == (1,)

