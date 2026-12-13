"""turnover_3s and completion on synthetic event streams."""
import numpy as np

from experiments.p3b_moments import outcomes as O
from experiments.p3b_moments.tests import synth

EVENTS = [
    {'event_id': 'p', 'period': 1, 'team': 'home', 'row': 10},
    {'event_id': 'a', 'period': 1, 'team': 'home', 'row': 20},
    {'event_id': 'c', 'period': 1, 'team': None, 'row': 30},     # challenge: not possession
    {'event_id': 'x', 'period': 1, 'team': 'away', 'row': 40},
    {'event_id': 'q', 'period': 2, 'team': 'away', 'row': 50},
]


def _label(times, outcome='complete', end=None, later=(), tstar=10.0, pend=100.0, events=EVENTS, team='home'):
    return O.turnover_label(pass_event_id='p', team=team, period=1, outcome=outcome, end_time=end,
                            tstar_time=tstar, period_end_time=pend, events=events, event_time=times,
                            later_own_incomplete_end_times=later)


def test_opponent_event_within_3s_is_turnover():
    assert _label({'x': 12.9})[:2] == (1, 'loss_within_horizon')


def test_opponent_event_after_3s_is_not():
    assert _label({'x': 13.1})[:2] == (0, 'no_loss_within_horizon')


def test_boundary_is_inclusive():
    assert _label({'x': 13.0})[0] == 1


def test_non_possession_and_own_events_are_ignored():
    ev = [e if e['event_id'] != 'x' else {**e, 'team': 'home'} for e in EVENTS]
    assert _label({'a': 11.0, 'c': 11.5, 'x': 12.0}, events=ev)[0] == 0


def test_incomplete_pass_end_counts():
    assert _label({'x': 20.0}, outcome='incomplete', end=11.5)[:2] == (1, 'loss_within_horizon')
    assert _label({'x': 20.0}, outcome='incomplete', end=14.0)[0] == 0


def test_end_time_ignored_for_complete_pass():
    assert _label({'x': 20.0}, outcome='complete', end=11.5)[0] == 0


def test_later_own_incomplete_pass_counts():
    assert _label({'x': 20.0}, later=[12.0])[0] == 1


def test_events_in_another_period_do_not_count():
    ev = [e for e in EVENTS if e['event_id'] != 'x']
    assert _label({'q': 11.0}, events=ev)[0] == 0


def test_period_end_is_excluded():
    assert _label({'x': 20.0}, pend=12.0)[:2] == (None, 'period_end')
    assert _label({'x': 11.0}, pend=12.0)[0] == 1     # loss seen before the period ended


def test_unknown_outcome_without_loss_is_excluded():
    assert _label({'x': 20.0}, outcome='unknown')[:2] == (None, 'outcome_unknown')
    assert _label({'x': 12.0}, outcome='unknown')[0] == 1


def test_unsynced_opponent_event_is_skipped_not_used():
    assert _label({}, events=EVENTS)[0] == 0


def test_completion_label():
    assert [O.completion_label(o) for o in ('complete', 'incomplete', 'unknown')] == [1, 0, None]


def test_possession_team_rules():
    assert O.metrica_possession_team({'Type': 'RECOVERY', 'Team': 'Away'}) == 'away'
    assert O.metrica_possession_team({'Type': 'CHALLENGE', 'Team': 'Away'}) is None
    assert O.metrica_possession_team({'Type': 'SET PIECE', 'Subtype': 'KICK OFF', 'Team': 'Home'}) is None
    role = {'T1': 'home', 'T2': 'away'}
    assert O.idsse_possession_team({'__child_tag__': 'Play', 'Play.Team': 'T2'}, role) == 'away'
    assert O.idsse_possession_team({'__child_tag__': 'ThrowIn', 'ThrowIn.Team': 'T1'}, role) == 'home'
    assert O.idsse_possession_team({'__child_tag__': 'KickOff'}, role) is None
    tg = {'__child_tag__': 'TacklingGame', 'TacklingGame.WinnerTeam': 'T2'}
    assert O.idsse_possession_team({**tg, 'TacklingGame.PossessionChange': 'true'}, role) == 'away'
    assert O.idsse_possession_team({**tg, 'TacklingGame.PossessionChange': 'false'}, role) is None


def test_join_reads_outcomes_and_uses_offset_clock():
    from experiments.p3b_moments import dataset as D
    trk = synth.match()
    rows = synth.pass_rows()
    moments, _, _, diag = D.build_match(trk, rows)
    m1 = moments[0]
    ev = [{'event_id': 'e1', 'period': 1, 'team': 'home', 'row': 90},
          {'event_id': 'z', 'period': 1, 'team': 'away', 'row': m1.tstar_idx + 60},   # 2.4 s later
          {'event_id': 'e2', 'period': 1, 'team': 'home', 'row': 227}]
    out = O.join(trk, moments, rows, ev, {1: 0.0})
    assert out[m1.key()]['turnover_3s'] == 1 and out[m1.key()]['completion'] == 1
    assert np.isclose(out[m1.key()]['loss_after_tstar_s'], 2.4)
    late = O.join(trk, moments, rows, ev, {1: 1.0})          # offset pushes it to 3.4 s
    assert late[m1.key()]['turnover_3s'] == 0
    assert out[moments[1].key()]['completion'] is None
