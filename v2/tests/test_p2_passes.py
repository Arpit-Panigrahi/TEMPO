"""P2 pass-table unit tests on small synthetic fixtures; never empirical evidence."""
from __future__ import annotations

import csv
from types import MappingProxyType

import numpy as np
import pytest

from v2.contracts.tracking import Match, Player
from v2.data import passes as P
from v2.data.providers.idsse import load_match as load_idsse
from v2.data.providers.metrica import load_match as load_metrica

L, W = 105.0, 68.0
FPS = 25.0


def build_match(frames_per_period=None, home_x=None, away_x=None, n_per_team=7,
                directions=None, ball=None):
    """Frames at 25 Hz; period 2 starts after a 900 s gap. Teams sit at home_x/away_x per period."""
    frames_per_period = frames_per_period or {1: 50, 2: 50}
    home_x = home_x or {1: 30.0, 2: 75.0}
    away_x = away_x or {1: 75.0, 2: 30.0}
    keys, times = [], []
    fid = 0
    for p, n in sorted(frames_per_period.items()):
        t0 = 0.0 if p == 1 else 2700.0 + 900.0 * (p - 1)
        for i in range(n):
            fid += 1
            keys.append((p, fid))
            times.append(t0 + i / FPS)
    players = tuple(Player(f'syn:{t}:{i}', t, f'{t}{i}', str(i))
                    for t in ('home', 'away') for i in range(n_per_team))
    n = len(keys)
    xy = np.full((n, len(players) + 1, 2), np.nan)
    for r, (p, _) in enumerate(keys):
        for j, pl in enumerate(players):
            x = home_x[p] if pl.team_id == 'home' else away_x[p]
            xy[r, j] = (x + (j % n_per_team) * 0.5, 10.0 + 6.0 * (j % n_per_team))
        xy[r, -1] = ball(r) if ball else (52.5, 34.0)
    valid = np.isfinite(xy).all(axis=2)
    times = np.array(times)
    directions = dict(directions or {})
    sources = tuple((p, t, 'manual', 'test declaration') for (p, t) in directions)
    return Match('synthetic', 'SYN', L, W, tuple(keys), times, times[:, None].copy(), players, xy, valid,
                 np.ones((n, 1), dtype=bool), np.zeros(n, dtype=bool),
                 np.full((n, len(players)), -1, dtype=np.int8),
                 np.full_like(xy, np.nan), np.zeros_like(valid), (), MappingProxyType(directions),
                 MappingProxyType({'source_convention': 'test', 'transform_version': 'test',
                                   'kinematics': 'none', 'pitch_source': 'test', 'pitch_status': 'assumed',
                                   'direction_sources': sources}))


def cand(**kw):
    base = dict(event_id='e1', period=1, team='home', passer_id='syn:home:0', outcome='complete',
                outcome_source='test', kind='pass', pass_evidence='explicit', start_time_s=0.4)
    base.update(kw)
    return P.PassCandidate(**base)


# ---- sync tolerance ---------------------------------------------------------------------------

def test_sync_exact_by_frame_id_and_by_time():
    m = build_match()
    clock = P.FrameClock.from_match(m.keys, m.timestamps)
    r = clock.sync(1, 0.4, frame_id=11)
    assert (r.status, r.index, r.frame_id) == ('exact', 10, 11)
    r = clock.sync(1, 0.4)
    assert (r.status, r.index, r.frame_id) == ('exact', 10, 11)
    r = clock.sync(1, None, frame_id=11)
    assert r.status == 'exact' and r.delta_s is None


def test_sync_nearest_within_tolerance_and_failed_beyond():
    m = build_match()
    clock = P.FrameClock.from_match(m.keys, m.timestamps)
    near = clock.sync(1, 0.415, tolerance_s=0.02)
    assert near.status == 'nearest_within_tolerance' and near.index == 10
    assert near.delta_s == pytest.approx(-0.015)
    # A frame id whose clock disagrees falls back to time-based matching.
    assert clock.sync(1, 0.415, frame_id=30, tolerance_s=0.02).index == 10
    far = clock.sync(1, 0.415, tolerance_s=0.01)
    assert far.status == 'failed' and far.index is None and far.frame_id is None
    assert far.delta_s == pytest.approx(-0.015)
    with pytest.raises(ValueError):
        clock.sync(1, 0.4, tolerance_s=0)


def test_sync_thresholds_are_inclusive():
    m = build_match()
    clock = P.FrameClock.from_match(m.keys, m.timestamps)
    t = float(m.timestamps[10])
    # Exactly at the exact threshold (1 ms) and exactly at the nearest tolerance: both inclusive,
    # despite float rounding in the clock arithmetic.
    assert clock.sync(1, t + P.EXACT_TOLERANCE_S).status == 'exact'
    assert clock.sync(1, t - P.EXACT_TOLERANCE_S).status == 'exact'
    assert clock.sync(1, t + P.EXACT_TOLERANCE_S + 1e-6).status == 'nearest_within_tolerance'
    assert clock.sync(1, t + 0.015, tolerance_s=0.015).status == 'nearest_within_tolerance'
    assert clock.sync(1, t - 0.015, tolerance_s=0.015).status == 'nearest_within_tolerance'
    assert clock.sync(1, t + 0.015 + 1e-6, tolerance_s=0.015).status == 'failed'
    # Frame-id path uses the same inclusive exact threshold.
    assert clock.sync(1, t + P.EXACT_TOLERANCE_S, frame_id=11).status == 'exact'


def test_sync_never_crosses_period_boundary():
    m = build_match()
    clock = P.FrameClock.from_match(m.keys, m.timestamps)
    p1_end = float(m.timestamps[49])
    # Inside period 1's clock range but labelled period 2: no period-2 frame is close.
    assert clock.sync(2, p1_end).status == 'failed'
    # Just after the last period-1 frame: the last period-1 frame within tolerance, never period 2.
    r = clock.sync(1, p1_end + 0.01, tolerance_s=0.02)
    assert r.status == 'nearest_within_tolerance' and m.keys[r.index][0] == 1 and r.index == 49
    assert clock.sync(1, p1_end + 0.5).status == 'failed'
    # Unknown period.
    assert clock.sync(3, 10.0).status == 'failed'
    # Frame ids are keyed by period: period-1 frame id 51 does not exist (51 is period 2).
    assert clock.sync(1, None, frame_id=51).status == 'failed'
    assert clock.sync(2, None, frame_id=51).index == 50


def test_end_before_release_is_failed_and_missing_end_is_failed():
    m = build_match()
    rows = P.build_pass_table(m, [cand(start_time_s=1.0, end_time_s=0.5),
                                  cand(event_id='e2', start_time_s=1.0)])
    assert rows[0].sync_quality == 'exact' and rows[0].end_sync == 'failed' and rows[0].end_frame is None
    assert rows[1].end_sync == 'failed' and rows[1].end_xy is None


def test_end_xy_from_tracked_ball_when_provider_has_none():
    m = build_match(ball=lambda r: (10.0 + r, 20.0))
    row, = P.build_pass_table(m, [cand(start_time_s=0.0, end_time_s=0.4, end_source='next_event',
                                       start_xy=(10.0, 20.0))])
    assert row.end_index == 10 and row.end_xy == (20.0, 20.0)
    assert row.end_source == 'next_event+tracked_ball'
    assert row.release_ball_dist_m == pytest.approx(0.0)


# ---- unknown outcomes -------------------------------------------------------------------------

def test_unknown_outcome_stays_unknown():
    m = build_match()
    rows = P.build_pass_table(m, [cand(outcome='unknown', intended_receiver_id='syn:home:3'),
                                  cand(event_id='e2', outcome='incomplete'),
                                  cand(event_id='e3', receiver_id='syn:home:2')])
    assert [r.outcome for r in rows] == ['unknown', 'incomplete', 'complete']
    assert rows[0].receiver_id is None and rows[0].intended_receiver_id == 'syn:home:3'
    s = P.summarize(rows)
    assert (s['complete'], s['incomplete'], s['unknown']) == (1, 1, 1)


def test_receiver_only_for_complete_and_outcome_vocabulary():
    with pytest.raises(ValueError):
        cand(outcome='unknown', receiver_id='syn:home:1')
    with pytest.raises(ValueError):
        cand(outcome='failed')
    with pytest.raises(ValueError):
        cand(team='neutral')


# ---- attacking directions ---------------------------------------------------------------------

def test_directions_inferred_for_both_halves():
    m = build_match()
    d = P.infer_directions(m)
    assert d[(1, 'home')] == ('left_to_right', 'inferred_period_start_centroid')
    assert d[(1, 'away')][0] == 'right_to_left'
    assert d[(2, 'home')][0] == 'right_to_left' and d[(2, 'away')][0] == 'left_to_right'


def test_att_coordinates_rotate_for_right_to_left_attack():
    m = build_match()
    rows = P.build_pass_table(m, [
        cand(start_xy=(20.0, 10.0), end_xy=(40.0, 30.0), end_time_s=0.8),            # home, p1, l2r
        cand(event_id='e2', period=2, start_time_s=3600.4, end_time_s=3600.8,           # home, p2, r2l
             start_xy=(20.0, 10.0), end_xy=(40.0, 30.0)),
        cand(event_id='e3', team='away', start_xy=(20.0, 10.0), end_xy=(40.0, 30.0)),  # away, p1, r2l
    ])
    assert rows[0].attack_direction == 'left_to_right'
    assert rows[0].start_xy_att == (20.0, 10.0) and rows[0].end_xy_att == (40.0, 30.0)
    assert rows[1].attack_direction == 'right_to_left'
    assert rows[1].start_xy_att == (85.0, 58.0) and rows[1].end_xy_att == (65.0, 38.0)
    assert rows[1].start_xy == (20.0, 10.0)  # fixed-frame coordinates are untouched
    assert rows[2].attack_direction == 'right_to_left' and rows[2].start_xy_att == (85.0, 58.0)


def test_declared_directions_win_over_inference():
    m = build_match(directions={(1, 'home'): 'right_to_left', (1, 'away'): 'left_to_right'})
    d = P.infer_directions(m)
    assert d[(1, 'home')] == ('right_to_left', 'declared')
    assert d[(2, 'home')][1] == 'inferred_period_start_centroid'


def test_partial_declaration_derives_opponent_never_centroid():
    # Centroids say home attacks left to right in period 1; the single declaration says otherwise.
    m = build_match(directions={(1, 'home'): 'right_to_left'})
    d = P.infer_directions(m)
    assert d[(1, 'home')] == ('right_to_left', 'declared')
    assert d[(1, 'away')] == ('left_to_right', 'derived_from_declared_opponent')
    m = build_match(directions={(2, 'away'): 'right_to_left'})
    d = P.infer_directions(m)
    assert d[(2, 'away')] == ('right_to_left', 'declared')
    assert d[(2, 'home')] == ('left_to_right', 'derived_from_declared_opponent')
    assert d[(1, 'home')] == ('left_to_right', 'inferred_period_start_centroid')


def test_direction_unknown_without_enough_players():
    m = build_match(n_per_team=3)
    row, = P.build_pass_table(m, [cand(start_xy=(20.0, 10.0))])
    assert row.attack_direction == 'unknown' and row.start_xy_att is None and row.start_xy == (20.0, 10.0)


# ---- Metrica classification -------------------------------------------------------------------

@pytest.mark.parametrize('type_,sub,expected', [
    ('PASS', '', ('complete', 'explicit', 'pass')),
    ('PASS', 'HEAD', ('complete', 'explicit', 'head')),
    ('BALL LOST', 'INTERCEPTION', ('incomplete', 'explicit', 'interception')),
    ('BALL LOST', 'CROSS-INTERCEPTION', ('incomplete', 'explicit', 'cross-interception')),
    ('BALL LOST', 'HEAD-INTERCEPTION', ('incomplete', 'explicit', 'head-interception')),
    ('BALL OUT', 'CROSS', ('incomplete', 'explicit', 'cross')),
    ('BALL LOST', 'GOAL KICK', ('incomplete', 'explicit', 'goal_kick')),
    # No affirmative pass label: excluded, never inferred from ball travel.
    ('BALL LOST', '', None),
    ('BALL OUT', '', None),
    ('BALL LOST', 'HEAD', None),
    ('BALL OUT', 'HEAD', None),
    ('BALL LOST', 'THEFT', None),
    ('BALL LOST', 'CLEARANCE-INTERCEPTION', None),
    ('BALL OUT', 'HEAD-CLEARANCE', None),
    ('SHOT', 'ON TARGET-GOAL', None),
    ('RECOVERY', 'INTERCEPTION', None),
])
def test_classify_metrica_requires_affirmative_pass_label(type_, sub, expected):
    assert P.classify_metrica(type_, sub) == expected


def _write_metrica(path, game, events):
    rows = [[1, 1, .04], [1, 2, .08], [1, 3, .12], [1, 4, .16], [2, 5, .20], [2, 6, .24]]
    for team in ('Home', 'Away'):
        with (path / f'Sample_Game_{game}_RawTrackingData_{team}_Team.csv').open('w', newline='') as f:
            w = csv.writer(f)
            w.writerows([['', '', '', team, '', '', ''], ['', '', '', '7', '', '', ''],
                         ['Period', 'Frame', 'Time [s]', 'Player7', '', 'Ball', '']])
            w.writerows([r + [.2, .3, .5, .5] for r in rows])
    with (path / f'Sample_Game_{game}_RawEventsData.csv').open('w', newline='') as f:
        w = csv.writer(f)
        w.writerow(['Team', 'Type', 'Subtype', 'Period', 'Start Frame', 'Start Time [s]', 'End Frame',
                    'End Time [s]', 'From', 'To', 'Start X', 'Start Y', 'End X', 'End Y'])
        w.writerows(events)


def test_metrica_csv_game_2_pass_table(tmp_path):
    _write_metrica(tmp_path, 2, [
        ['Home', 'SET PIECE', 'FREE KICK', 1, 1, .04, 0, 0, 'Player7', '', 'NaN', 'NaN', 'NaN', 'NaN'],
        ['Home', 'PASS', '', 1, 1, .04, 2, .08, 'Player7', 'Player9', .5, .5, .6, .5],
        ['Away', 'BALL LOST', 'INTERCEPTION', 1, 2, .08, 3, .12, 'Player7', '', .5, .5, .4, .5],
        ['Away', 'BALL LOST', 'THEFT', 1, 3, .12, 3, .12, 'Player7', '', .5, .5, .5, .5],
        ['Home', 'BALL OUT', '', 2, 5, .20, 6, .24, 'Player7', '', .5, .5, .9, .1],  # unlabelled: excluded
        ['Home', 'BALL OUT', 'CROSS', 2, 5, .20, 6, .24, 'Player7', '', .5, .5, .9, .1],
        ['Home', 'PASS', '', 2, 6, .24, 9, .36, 'Player7', 'Player9', .5, .5, .6, .5],
    ])
    m = load_metrica(tmp_path, game=2)
    assert m.match_id == 'metrica_game_2'
    assert m.players[0].player_id == 'metrica:metrica_game_2:home:Player7'
    rows = P.build_pass_table(m, P.metrica_candidates(m))
    assert [r.outcome for r in rows] == ['complete', 'incomplete', 'incomplete', 'complete']
    assert all(r.pass_evidence == 'explicit' for r in rows)
    a, b, c, d = rows
    assert a.kind == 'free_kick' and a.receiver_id == 'metrica:metrica_game_2:home:Player9'
    assert (a.release_frame, a.end_frame, a.sync_quality, a.end_sync) == (1, 2, 'exact', 'exact')
    assert a.start_xy == pytest.approx((52.5, 34.0)) and a.end_xy == pytest.approx((63.0, 34.0))
    assert b.team == 'away' and b.receiver_id is None and b.pass_evidence == 'explicit'
    assert c.period == 2 and c.kind == 'cross' and c.release_frame == 5
    assert d.end_sync == 'failed'  # end frame 9 does not exist in period 2
    with pytest.raises(FileNotFoundError):
        load_metrica(tmp_path, match_id='metrica_game_1')  # game 1 files are absent


# ---- IDSSE extraction on a synthetic DFL trio ---------------------------------------------------

def _write_idsse(base):
    mid = 'DFL-MAT-SYNP2'
    (base / f'DFL_02_01_matchinformation_X_{mid}.xml').write_text(
        '<?xml version="1.0" encoding="utf-8"?><PutDataRequest><MatchInformation>'
        f'<General MatchId="{mid}" HomeTeamId="H" AwayTeamId="A"/><Environment PitchX="105" PitchY="68"/>'
        '<Teams><Team TeamId="H" TeamName="Home"><Players><Player PersonId="H1" ShirtNumber="1"/>'
        '<Player PersonId="H2" ShirtNumber="2"/></Players></Team>'
        '<Team TeamId="A" TeamName="Away"><Players><Player PersonId="A1" ShirtNumber="3"/></Players></Team>'
        '</Teams></MatchInformation></PutDataRequest>', encoding='utf-8')

    def frames(start_n, hh, x0):
        return ''.join(f'<Frame N="{start_n + i}" T="2023-05-27T{hh}:{i // 25:02d}.{(i % 25) * 40:03d}+02:00" '
                       f'X="{x0 + i * 0.1:.2f}" Y="0.00"/>' for i in range(100))
    sets = ''
    for pid, team, x0 in (('H1', 'H', -20.0), ('H2', 'H', -10.0), ('A1', 'A', 20.0), ('BALL', 'BALL', 0.0)):
        sets += (f'<FrameSet GameSection="firstHalf" TeamId="{team}" PersonId="{pid}">{frames(10000, "15:30", x0)}</FrameSet>'
                 f'<FrameSet GameSection="secondHalf" TeamId="{team}" PersonId="{pid}">{frames(100000, "16:30", -x0)}</FrameSet>')
    (base / f'DFL_04_03_positions_raw_observed_X_{mid}.xml').write_text(
        f'<?xml version="1.0" encoding="utf-8"?><PutDataRequest><Positions>{sets}</Positions></PutDataRequest>',
        encoding='utf-8')

    def ev(eid, t, body, x='52.50', y='34.00'):
        return (f'<Event EventId="{eid}" EventTime="2023-05-27T{t}+02:00" X-Position="{x}" Y-Position="{y}" '
                f'X-Source-Position="{x}" Y-Source-Position="{y}">{body}</Event>')
    events = ''.join([
        ev('1', '15:30:00.000', '<KickOff GameSection="firstHalf"><Play Player="H1" Team="H" Recipient="H2" '
                                'Evaluation="successfullyCompleted"><Pass/></Play></KickOff>'),
        ev('2', '15:30:01.010', '<Play Player="H2" Team="H" Recipient="H1" Evaluation="unsuccessful"><Pass/></Play>'),
        ev('3', '15:30:02.000', '<Play Player="A1" Team="A" Evaluation="successful"><Cross/></Play>'),
        ev('4', '15:30:03.000', '<Play Player="A1" Team="A"><Pass/></Play>'),
        ev('D1', '15:30:00.500', '<Delete/>'),
        ev('D2', '15:30:03.200', '<Delete/>'),
        ev('0', '15:29:58.000', '<Play Player="H1" Team="H" Recipient="H2" Evaluation="successfullyCompleted">'
                                '<Pass/></Play>'),
        ev('00', '15:29:59.000', '<TacklingGame Winner="A1"/>'),  # before tracking: cannot sync
        ev('5', '15:30:03.520', '<TacklingGame Winner="H1"/>'),
        ev('6', '15:30:30.000', '<Play Player="H1" Team="H" Evaluation="unsuccessful"><Pass/></Play>'),
        ev('7', '16:30:00.000', '<KickOff GameSection="secondHalf"><Play Player="A1" Team="A" '
                                'Evaluation="successfullyCompleted"><Pass/></Play></KickOff>'),
    ])
    (base / f'DFL_03_02_events_raw_X_{mid}.xml').write_text(
        f'<?xml version="1.0" encoding="utf-8"?><PutDataRequest>{events}</PutDataRequest>', encoding='utf-8')
    return mid


def test_idsse_candidates_outcomes_receivers_and_sync(tmp_path):
    mid = _write_idsse(tmp_path)
    m = load_idsse(tmp_path, match_id=mid)
    rows = {r.event_id: r for r in P.build_pass_table(m, P.idsse_candidates(m, {'home': 'H', 'away': 'A'}))}
    assert set(rows) == {'0', '1', '2', '3', '4', '6', '7'}  # tackles and deletes are not passes
    # End events skip <Delete/> records and events that do not sync within tolerance.
    assert rows['0'].sync_quality == 'failed' and rows['0'].end_frame == 10000
    assert rows['4'].end_frame == 10088 and rows['4'].end_sync == 'exact'
    k = rows['1']
    assert (k.kind, k.outcome, k.team) == ('KickOff', 'complete', 'home')
    assert k.receiver_id == f'idsse:{mid}:home:H2' and k.sync_quality == 'exact'
    assert k.end_frame == 10025 and k.end_source == 'next_event+tracked_ball'  # next event at +1.01 s
    u = rows['2']
    assert u.outcome == 'incomplete' and u.receiver_id is None and u.intended_receiver_id == f'idsse:{mid}:home:H1'
    assert u.sync_quality == 'nearest_within_tolerance' and u.release_frame == 10025
    assert rows['3'].outcome == 'unknown' and rows['3'].kind == 'cross'   # 'successful' is not coerced
    assert rows['4'].outcome == 'unknown' and rows['4'].outcome_source == 'Evaluation=<absent>'
    assert rows['6'].sync_quality == 'failed' and rows['6'].release_frame is None  # beyond tracked frames
    s = rows['7']
    assert s.period == 2 and s.team == 'away' and s.release_frame == 100000 and s.end_sync == 'failed'
    assert rows['1'].attack_direction == 'unknown'  # only 2 home players tracked: not inferable
