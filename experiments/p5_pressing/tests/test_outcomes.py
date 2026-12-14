"""regain_5s / regain_3s: strict lower bound and possession-change logic (plan tests 3 and 4)."""
import pytest

from experiments.p3b_moments.tests import synth
from experiments.p5_pressing import dataset as D
from experiments.p5_pressing import outcomes as O

EVENTS = [
    {'event_id': 'b', 'period': 1, 'team': 'away', 'row': 5},      # before the pass in stream order
    {'event_id': 'p', 'period': 1, 'team': 'home', 'row': 10},     # the pass
    {'event_id': 'a', 'period': 1, 'team': 'home', 'row': 20},
    {'event_id': 'c', 'period': 1, 'team': None, 'row': 30},       # not a possession event
    {'event_id': 'x', 'period': 1, 'team': 'away', 'row': 40},
    {'event_id': 'q', 'period': 2, 'team': 'away', 'row': 50},
]
TAU = 10.0
EPS = 1e-6


def _cands(times, outcome='complete', end=None, later=(), events=EVENTS, team='home'):
    return O.candidates(pass_event_id='p', team=team, period=1, outcome=outcome, end_time=end, events=events,
                        event_time=times, later_own_incomplete_end_times=later)


def _label(times, outcome='complete', end=None, later=(), h=5.0, pend=100.0, **kw):
    return O.regain_label(_cands(times, outcome, end, later, **kw), tstar_time=TAU, horizon_s=h,
                          period_end_time=pend, outcome=outcome)


# ---- strict lower bound ----

def test_candidate_exactly_at_tstar_excludes_the_moment():
    assert _label({'x': TAU})[:2] == (None, O.PRE_TSTAR)


def test_candidate_just_after_tstar_counts():
    assert _label({'x': TAU + EPS})[:2] == (1, 'regain_within_horizon')


def test_upper_bound_inclusive_and_just_past_is_zero():
    assert _label({'x': TAU + 5.0})[0] == 1
    assert _label({'x': TAU + 5.0 + EPS})[:2] == (0, 'no_regain_within_horizon')


def test_candidate_before_tstar_excludes_even_with_a_later_regain():
    assert _label({'x': TAU - 0.4}, outcome='incomplete', end=TAU + 1.0)[:2] == (None, O.PRE_TSTAR)


def test_sensitivity_keeps_pre_tstar_moments_with_the_strict_label():
    c = _cands({'x': TAU - 0.4}, outcome='incomplete', end=TAU + 1.0)
    lab = O.regain_label(c, tstar_time=TAU, horizon_s=5.0, period_end_time=100.0, outcome='incomplete',
                         drop_pre_tstar=False)
    assert lab[:2] == (1, 'regain_within_horizon') and lab[2] == TAU + 1.0
    c2 = _cands({'x': TAU - 0.4})
    assert O.regain_label(c2, tstar_time=TAU, horizon_s=5.0, period_end_time=100.0, outcome='complete',
                          drop_pre_tstar=False)[0] == 0


# ---- possession-change logic ----

def test_opponent_possession_event_is_a_regain():
    assert _label({'x': 13.0})[0] == 1


def test_three_second_horizon_is_shorter():
    assert _label({'x': 14.0}, h=3.0)[0] == 0 and _label({'x': 14.0}, h=5.0)[0] == 1


def test_pass_itself_incomplete_counts():
    assert _label({}, outcome='incomplete', end=11.5)[:2] == (1, 'regain_within_horizon')


def test_later_own_incomplete_pass_counts():
    assert _label({}, later=(12.0,))[0] == 1


def test_own_and_non_possession_events_give_zero():
    ev = [e if e['event_id'] != 'x' else {**e, 'team': 'home'} for e in EVENTS]
    assert _label({'a': 11.0, 'c': 11.5, 'x': 12.0}, events=ev)[:2] == (0, 'no_regain_within_horizon')


def test_other_period_ignored():
    assert _label({'q': 11.0})[0] == 0


def test_event_before_the_pass_in_stream_order_ignored():
    assert _label({'b': 11.0})[0] == 0
    assert _cands({'b': 11.0}) == []


def test_unsynced_opponent_event_ignored():
    assert _label({'a': 11.0})[0] == 0                         # 'x' has no clock time


def test_earliest_candidate_wins():
    assert _label({'x': 14.0}, later=(11.0,))[2] == 11.0


def test_period_end_censoring_and_regain_before_end_still_counts():
    assert _label({}, pend=TAU + 4.0)[:2] == (None, 'period_end')
    assert _label({'x': 12.0}, pend=TAU + 4.0)[0] == 1


def test_unknown_outcome_excluded_without_regain():
    assert _label({}, outcome='unknown')[:2] == (None, 'outcome_unknown')
    assert _label({'x': 12.0}, outcome='unknown')[0] == 1


def test_join_on_synthetic_match():
    trk = synth.match()
    rows = synth.pass_rows()
    sel = D.select(trk, rows, 0)
    m1 = sel['eligible'][0]
    t1 = float(trk.t[m1.tstar_idx])
    events = [{'event_id': 'e1', 'period': 1, 'team': 'home', 'row': 90},
              {'event_id': 'z', 'period': 1, 'team': 'away', 'row': m1.tstar_idx + 50},   # +2 s
              {'event_id': 'e2', 'period': 1, 'team': 'home', 'row': 227}]
    y = O.join(trk, sel['eligible'], rows, events, {1: 0.0})
    r1 = y[m1.key()]
    assert r1['regain_5s'] == 1 and r1['regain_3s'] == 1
    assert r1['regain_after_tstar_s'] == pytest.approx(float(trk.t[m1.tstar_idx + 50]) - t1)
    # moment 2: outcome unknown, no later opponent event, window inside the period -> excluded
    r2 = y[sel['eligible'][1].key()]
    assert r2['regain_5s'] is None and r2['regain_5s_reason'] in ('outcome_unknown', 'period_end')
