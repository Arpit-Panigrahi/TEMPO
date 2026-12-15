"""Outcome labels (plan test 4): strict bounds, possession-maintained logic, regain, shots, censoring."""
import numpy as np
import pytest

from experiments.p3_pass_robustness.extract import Tracking
from experiments.p6_breakdowns import moments as Mo
from experiments.p6_breakdowns import outcomes as Out
from experiments.p6_breakdowns import possession as Po

OUT_BOX, IN_BOX = (60.0, 34.0), (95.0, 34.0)
EPS = 0.04
TAU = 1.0


def track(times, ball, period=None):
    """Rows at ``times``; home:0 and away:0 parked; the ball at ``ball`` per row."""
    n = len(times)
    xy = np.zeros((n, 3, 2), dtype=np.float32)
    xy[:, 0] = (30.0, 10.0)
    xy[:, 1] = (30.0, 60.0)
    xy[:, 2] = np.asarray(ball, dtype=np.float32)
    v = np.ones((n, 3), dtype=bool)
    return Tracking(match_id='o', provider='synthetic', xy=xy, valid=v, vel=np.zeros_like(xy), vel_valid=v.copy(),
                    t=np.asarray(times, dtype=float), period=np.ones(n, dtype=np.int16) if period is None else np.asarray(period, dtype=np.int16),
                    player_ids=('home:0', 'away:0'), player_team=('home', 'away'), pitch=(105.0, 68.0))


def moment(trk):
    return Mo.Moment('o', 0, 0, 0, int(trk.period[0]), float(trk.t[0]), 0, 'home:0', 'home', 'away', 'left_to_right', 'middle')


def label(times, ball, states, in_play=None, shots=(), period=None):
    trk = track(times, ball, period)
    ip = np.ones(len(times), dtype=bool) if in_play is None else np.asarray(in_play)
    return Out.labels_for(trk, moment(trk), ip, np.asarray(states, dtype=np.int32), list(shots), Out.period_ends(trk))


def series(events, end=TAU + 12.0):
    """Rows at TAU, the event times, and a last row at ``end``; event rows carry (ball, state)."""
    times = [TAU] + [t for t, _, _ in events] + [end]
    ball = [OUT_BOX] + [b for _, b, _ in events] + [OUT_BOX]
    st = [0] + [s for _, _, s in events] + [Po.LOOSE]
    return times, ball, st


@pytest.mark.parametrize('t_entry, expected', [
    (TAU, 0),               # exactly at tau: not after t
    (TAU + EPS, 1),
    (TAU + 10.0, 1),        # exactly at tau + 10 s: inside (tau, tau + 10]
    (TAU + 10.0 + EPS, 0),
])
def test_box_entry_strict_bounds(t_entry, expected):
    lab = label(*series([(t_entry, IN_BOX, 0)]))
    assert lab['box_entry_10s'] == expected


def test_entry_requires_possession_maintained():
    before = label(*series([(TAU + 2.0, OUT_BOX, 1), (TAU + 4.0, IN_BOX, 0)]))
    after = label(*series([(TAU + 2.0, IN_BOX, Po.LOOSE), (TAU + 4.0, OUT_BOX, 1)]))
    same = label(*series([(TAU + 2.0, IN_BOX, 1)]))
    assert (before['box_entry_10s'], before['box_entry_reason']) == (0, 'entry_after_defending_holder')
    assert (after['box_entry_10s'], after['entry_after_s']) == (1, pytest.approx(2.0))
    assert same['box_entry_10s'] == 0
    attacking_hold = label(*series([(TAU + 2.0, OUT_BOX, 0), (TAU + 3.0, IN_BOX, Po.CONTESTED)]))
    assert attacking_hold['box_entry_10s'] == 1


def test_entry_must_be_in_play_and_tracked():
    times, ball, st = series([(TAU + 2.0, IN_BOX, 0)])
    assert label(times, ball, st, in_play=[True, False, True])['box_entry_10s'] == 0


@pytest.mark.parametrize('t_hold, expected', [(TAU, 0), (TAU + EPS, 1), (TAU + 5.0, 1), (TAU + 5.0 + EPS, 0)])
def test_regain_strict_bounds(t_hold, expected):
    assert label(*series([(t_hold, OUT_BOX, 1)]))['regain_5s'] == expected


def test_own_team_holders_are_not_a_regain():
    assert label(*series([(TAU + 1.0, OUT_BOX, 0), (TAU + 2.0, OUT_BOX, Po.CONTESTED)]))['regain_5s'] == 0


def test_period_end_censoring_is_per_outcome_and_ignores_what_happened():
    lab = label(*series([(TAU + 1.0, IN_BOX, 0)], end=TAU + 7.0))
    assert lab['box_entry_10s'] is None and lab['box_entry_reason'] == 'period_end'
    assert lab['shot_10s'] is None and lab['regain_5s'] == 0
    lab2 = label(*series([], end=TAU + 4.0))
    assert lab2['regain_5s'] is None and lab2['regain_reason'] == 'period_end'


def test_rows_of_the_next_period_are_never_read():
    times = [TAU, TAU + 9.0, 0.5, 20.0]
    lab = label(times, [OUT_BOX, OUT_BOX, IN_BOX, OUT_BOX], [0, 0, 1, 1], period=[1, 1, 2, 2])
    assert lab['box_entry_10s'] is None      # period 1 ends at tau + 9 < tau + 10: censored, not a label from period 2


@pytest.mark.parametrize('ts, team, per, expected', [
    (TAU, 'home', 1, 0), (TAU + EPS, 'home', 1, 1), (TAU + 10.0, 'home', 1, 1), (TAU + 10.0 + EPS, 'home', 1, 0),
    (TAU + 3.0, 'away', 1, 0), (TAU + 3.0, 'home', 2, 0)])
def test_shot_window_team_and_period(ts, team, per, expected):
    assert label(*series([]), shots=[(per, ts, team)])['shot_10s'] == expected


def test_shot_events_use_the_synced_clock_and_drop_unsynced():
    trk = track([0.0, 1.0, 2.0], [OUT_BOX] * 3)
    evs = [{'event_id': 'a', 'period': 1, 'row': 1, 'kind': 'ShotAtGoal', 'team': 'home'},
           {'event_id': 'b', 'period': 1, 'row': 2, 'kind': 'SHOT/ON TARGET', 'team': 'away'},
           {'event_id': 'c', 'period': 1, 'row': None, 'kind': 'SHOT/GOAL', 'team': 'home'},
           {'event_id': 'd', 'period': 1, 'row': 1, 'kind': 'PASS/', 'team': 'home'},
           {'event_id': 'e', 'period': 1, 'row': 1, 'kind': 'ShotAtGoal', 'team': None}]
    shots, dropped = Out.shot_times(trk, evs, {1: 0.25})
    assert shots == [(1, 1.25, 'home'), (1, 2.25, 'away')] and dropped == 1


def test_box_entry_label_function():
    assert Out.box_entry_label(5, None, False) == (1, 'entry_with_possession')
    assert Out.box_entry_label(5, 6, False) == (1, 'entry_with_possession')
    assert Out.box_entry_label(5, 5, False) == (0, 'entry_after_defending_holder')
    assert Out.box_entry_label(None, 3, False) == (0, 'no_entry')
    assert Out.box_entry_label(5, None, True) == (None, 'period_end')
