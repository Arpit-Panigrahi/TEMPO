"""Synthetic contract tests; never empirical evidence."""
import csv
from dataclasses import FrozenInstanceError

import numpy as np
import pytest

from v2.data.providers.metrica import load_match
from v2.contracts.tracking import transform_direction, transform_velocity


def fixture(path, home=None, away=None, events=None):
    path.mkdir(parents=True, exist_ok=True)
    base = [[1, 1, .04, .1, .2, .5, .5],
            [1, 2, .09, .2, .3, .6, .5],
            [1, 3, .13, 'NaN', 'NaN', 'NaN', 'NaN'],
            [2, 4, .04, .3, .4, .7, .5]]
    for team, rows in [('Home', home), ('Away', away)]:
        with (path / f'Sample_Game_1_RawTrackingData_{team}_Team.csv').open('w', newline='') as f:
            w = csv.writer(f)
            w.writerows([['', '', '', team, '', '', ''],
                         ['', '', '', '7', '', '', ''],
                         ['Period', 'Frame', 'Time [s]', 'Player7', '', 'Ball', '']])
            w.writerows(base if rows is None else rows)
    with (path / 'Sample_Game_1_RawEventsData.csv').open('w', newline='') as f:
        w = csv.writer(f)
        w.writerow(['Team', 'Type', 'Subtype', 'Period', 'Start Frame', 'Start Time [s]',
                    'End Frame', 'End Time [s]', 'From', 'To', 'Start X', 'Start Y', 'End X', 'End Y'])
        w.writerows(events or [['Home', 'PASS', '', 1, 1, .04, 2, .09, 'Player7', '', '', '', '', '']])
    return path


def test_full_join_masks_identity_immutable(tmp_path):
    m = load_match(fixture(tmp_path))
    assert len(m.keys) == 4
    assert m.players[0].player_id != m.players[1].player_id
    np.testing.assert_allclose(m.xy[0, 0], [10.5, 54.4])
    assert not m.valid[2].any()
    assert m.on_pitch[2, 0] == -1 and m.on_pitch[0, 0] == -1  # observation is not membership
    assert not m.velocity_valid[0].any() and not m.velocity_valid[3].any()
    np.testing.assert_allclose(m.velocity[1, 0], [210, -136])
    with pytest.raises(ValueError):
        m.xy[0, 0] = 0
    with pytest.raises(ValueError):
        m.xy.setflags(write=True)
    with pytest.raises(FrozenInstanceError):
        m.match_id = 'changed'
    for i in [-1, 4]:
        with pytest.raises(IndexError):
            m.frame(i)
    assert m.frame(0)['attacking_direction'] == {'home': 'unknown', 'away': 'unknown'}
    assert m.events[0].start.status == 'exact'


def test_shuffled_union_missing_rows_ball_conflict(tmp_path):
    h = [[1, 3, .12, .3, .2, .5, .5], [1, 1, .04, .1, .2, .5, .5]]
    a = [[1, 2, .08, .2, .2, .5, .5], [1, 1, .04, .1, .2, .9, .5]]
    m = load_match(fixture(tmp_path, h, a))
    assert m.keys == ((1, 1), (1, 2), (1, 3))
    assert m.row_present.tolist() == [[True, True], [False, True], [True, False]]
    assert m.ball_conflict.tolist() == [True, False, False]
    assert not m.valid[0, -1] and m.valid[1, -1]
    assert not m.valid[1, 0] and not m.velocity_valid[2, 0]


@pytest.mark.parametrize('rows,match', [
    ([[1, 1, .04, .1, .2, .5, .5]] * 2, 'duplicate'),
    ([[1, 1, .05, .1, .2, .5, .5]], 'clock'),
    ([[1, 1, 'NaN', .1, .2, .5, .5]], 'clock'),
    ([[1, 1, .04, .1, .2, .5, .5], [1, 2, .03, .1, .2, .5, .5]], 'clock'),
])
def test_bad_keys_clocks_fail(tmp_path, rows, match):
    with pytest.raises(ValueError, match=match):
        load_match(fixture(tmp_path, home=rows))


def test_direction_roundtrip():
    xy = np.array([[0., 68.], [105., 0.]])
    for direction in ['left_to_right', 'right_to_left']:
        np.testing.assert_array_equal(transform_direction(transform_direction(xy, direction, 105, 68), direction, 105, 68), xy)
    with pytest.raises(ValueError):
        transform_direction(xy, 'unknown', 105, 68)


def test_prefix_gap_events_and_translation(tmp_path):
    rows = [[1, i+1, t, .1+i*.01, .3, .5, .5] for i, t in enumerate([.04, .09, .5, .54])]
    a = load_match(fixture(tmp_path/'a', rows, rows))
    changed = rows[:2] + [[1, 3, .5, 'NaN', 'NaN', 'NaN', 'NaN'], [1, 4, .54, .99, .99, .99, .99]]
    ev = [['Away', 'SHOT', '', 1, 4, .54, 4, .54, 'Player7', '', '', '', '', '']]
    b = load_match(fixture(tmp_path/'b', changed, changed, events=[['Home', 'PASS', '', 1, 1, .04, 2, .09, 'Player7', '', '', '', '', '']] + ev))
    for name in ['xy', 'valid', 'velocity', 'velocity_valid', 'on_pitch']:
        np.testing.assert_array_equal(getattr(a, name)[:2], getattr(b, name)[:2])
    assert a.frame(1) == b.frame(1)
    assert not a.velocity_valid[2].any()
    shifted = [[p, f, t, x+.2, y+.1, bx+.2, by+.1] for p,f,t,x,y,bx,by in rows]
    c = load_match(fixture(tmp_path/'c', shifted, shifted))
    np.testing.assert_allclose(a.velocity, c.velocity, equal_nan=True, atol=1e-10)


def test_event_no_snap_and_period_guard(tmp_path):
    ev = [['Home', 'PASS', '', 2, 1, .04, 4, .05, 'Player7', '', '', '', '', '']]
    m = load_match(fixture(tmp_path, events=ev))
    assert m.events[0].start.status == 'missing_frame'
    assert m.events[0].end.status == 'clock_mismatch'


def test_ball_independent_of_player_and_direction_metadata(tmp_path):
    rows = [[1, 1, .04, 'NaN', 'NaN', .4, .5], [2, 2, .04, .3, .4, 'NaN', 'NaN']]
    directions = {(1, 'home'): 'left_to_right', (2, 'home'): 'right_to_left'}
    m = load_match(fixture(tmp_path, rows, rows), directions=directions)
    directions[(1, 'home')] = 'unknown'
    assert m.valid.tolist() == [[False, False, True], [True, True, False]]
    assert m.frame(0)['attacking_direction']['home'] == 'left_to_right'
    assert m.frame(1)['attacking_direction']['home'] == 'right_to_left'
    with pytest.raises(TypeError):
        m.provenance['units'] = 'bad'
    np.testing.assert_array_equal(transform_velocity([1, 2], 'right_to_left'), [-1, -2])
    with pytest.raises(ValueError):
        transform_velocity([1, 2], 'unknown')


def test_out_of_bounds_retained_and_partial_missing(tmp_path):
    rows = [[1, 1, .04, 1.1, -.1, '', .5]]
    m = load_match(fixture(tmp_path, rows, rows))
    np.testing.assert_allclose(m.xy[0, 0], [115.5, 74.8])
    assert not m.valid[0, -1]


def test_bad_metadata_and_source_headers(tmp_path):
    path = fixture(tmp_path)
    with pytest.raises(ValueError):
        load_match(path, length=0)
    with pytest.raises(ValueError):
        load_match(path, directions={(0, 'home'): 'left_to_right'})
    p = path/'Sample_Game_1_RawTrackingData_Home_Team.csv'
    p.write_text(p.read_text().replace('Player7', ''))
    with pytest.raises(ValueError, match='roster'):
        load_match(path)


def test_unknown_history_nan_events_rejected(tmp_path):
    from v2.features.kinematics import backward_velocity
    with pytest.raises(ValueError):
        backward_velocity(np.zeros((1, 1, 2)), np.ones((1, 1), bool), np.array([1]), np.array([0.]), max_gap_s=0)
    ev = [['Home', 'PASS', '', 1, 1, 'NaN', 2, .09, '', '', '', '', '', '']]
    with pytest.raises(ValueError, match='event'):
        load_match(fixture(tmp_path, events=ev))


def test_independent_oracle_detects_changed_output(tmp_path):
    from dataclasses import replace
    from v2.data.validate import parity, event_parity, quality
    path = fixture(tmp_path)
    m = load_match(path)
    assert not parity(m, path)[2]
    assert not event_parity(m, path)['failures']
    changed = m.xy.copy()
    changed[0, 0, 0] += 1
    assert 'coordinate tolerance' in parity(replace(m, xy=changed), path)[2]
    assert quality(m)['frames'] == 4


def test_prefix_reloading_truncated_source(tmp_path):
    rows = [[1, i+1, (i+1)*.04, .1+i*.01, .3, .5, .5] for i in range(6)]
    full = load_match(fixture(tmp_path/'full', rows, rows))
    prefix = load_match(fixture(tmp_path/'prefix', rows[:3], rows[:3]))
    for i in range(3):
        assert full.frame(i) == prefix.frame(i)
    np.testing.assert_array_equal(full.velocity[:3], prefix.velocity)
