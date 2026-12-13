"""Integration on real data; skipped when the data is absent so CI stays data-free.

By default this loads Metrica games 1-3 and IDSSE DFL-MAT-J03WMX when present (about 1.5 min).
Set TEMPO_P2_ALL_MATCHES=1 to load all ten matches.
"""
from __future__ import annotations

import os

import pytest

from v2.data import matches as M
from v2.data import passes as P
from v2.data.sources import MATCHES, data_dir

DEFAULT = {'metrica_game_1', 'metrica_game_2', 'metrica_game_3', 'DFL-MAT-J03WMX'}
ALL = os.environ.get('TEMPO_P2_ALL_MATCHES') == '1'


@pytest.mark.parametrize('source', MATCHES, ids=[m.match_id for m in MATCHES])
def test_real_match_pass_table(source):
    if not source.present(data_dir()):
        pytest.skip(f'{source.match_id} data absent (run python scripts/get_data.py)')
    if source.match_id not in DEFAULT and not ALL:
        pytest.skip('set TEMPO_P2_ALL_MATCHES=1 to load every match')
    match, rows = M.pass_table(source)
    s = P.summarize(rows)
    assert len(match.keys) > 100_000 and len(rows) > 500
    assert s['complete'] + s['incomplete'] + s['unknown'] == len(rows)
    assert s['sync_failure_rate'] < 0.02
    assert len({r.event_id for r in rows}) == len(rows)
    for r in rows:
        assert r.outcome in P.OUTCOMES and r.sync_quality in P.SYNC_STATES
        assert (r.release_frame is None) == (r.sync_quality == 'failed')
        if r.release_index is not None:
            assert match.keys[r.release_index] == (r.period, r.release_frame)
        if r.end_index is not None and r.release_index is not None:
            assert r.end_index >= r.release_index and match.keys[r.end_index][0] == r.period
        if r.receiver_id is not None:
            assert r.outcome == 'complete'
    # Event start locations agree with the tracked ball (Metrica within a metre at the median).
    if source.provider != 'idsse':
        assert s['median_release_ball_dist_m'] < 2.0
    assert M.direction_check(match) in (None, True)
    assert s['direction_unknown'] == 0
