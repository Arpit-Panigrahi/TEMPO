"""Turnover-then-danger labels: strict bounds, conditioning, censoring, episodes (results/p8_plan.md, "Outcomes")."""
import numpy as np
import pytest

from experiments.core.config import EVAL_MATCHES
from experiments.core.guards import devmode as Dm

from .. import outcomes as Out
from . import synth8 as S

N = 750                                   # 30 s at 25 Hz; last row t = 29.96 s
A_HOLD, B_HOLD = S.CARRIER, len(S.A0) + 3
MID = (50.0, 34.0)                        # ball outside both boxes
IN_A_BOX = (8.0, 34.0)                    # A attacks left to right: its own box is x <= 16.5


def trk_with_ball(ball_rows=None, n=N):
    frames = [(S.A0, S.B0, MID)] * n
    for r, b in (ball_rows or {}).items():
        frames[r] = (S.A0, S.B0, b)
    return S.tracking(frames)


def states(b_rows=(), a_rows=(), n=N, default=A_HOLD, b_from=None):
    s = np.full(n, default, dtype=np.int32)
    if b_from is not None:
        s[b_from:] = B_HOLD
    for r in b_rows:
        s[r] = B_HOLD
    for r in a_rows:
        s[r] = A_HOLD
    return s


def run(trk, st, idxs=(0,), events=(), in_play=None):
    ms = [S.moment(trk, i) for i in idxs]
    ip = np.ones(len(trk.t), dtype=bool) if in_play is None else in_play
    lab, info = Out.label(trk, ms, ip, st, Dm.dev_access('p8-test'), events=list(events), offsets={1: 0.0})
    return [lab[m.key()] for m in ms], info


def test_turnover_window_is_strict_at_tau_and_closed_at_tau_plus_5s():
    trk = trk_with_ball()
    assert run(trk, states(b_rows=[0]))[0][0][Out.TURNOVER] == 0          # opponent holder at tau itself
    got = run(trk, states(b_rows=[125]))[0][0]                            # t = 5.00 s exactly
    assert got[Out.TURNOVER] == 1 and got['turnover_row'] == 125 and got['turnover_after_s'] == pytest.approx(5.0)
    assert run(trk, states(b_rows=[126]))[0][0][Out.TURNOVER] == 0        # t = 5.04 s


def test_danger_window_is_strict_at_tau_d_and_closed_at_tau_d_plus_10s():
    st = states(b_from=50)                                                # turnover at row 50 (tau_D = 2 s)
    at_d = run(trk_with_ball({50: IN_A_BOX}), st)[0][0]
    assert at_d[Out.TURNOVER] == 1 and at_d[Out.PRIMARY] == 0
    assert run(trk_with_ball({300: IN_A_BOX}), st)[0][0][Out.PRIMARY] == 1   # tau_D + 10 s exactly
    assert run(trk_with_ball({301: IN_A_BOX}), st)[0][0][Out.PRIMARY] == 0


def test_box_entry_needs_the_opponent_to_keep_possession():
    st = states(b_from=50, a_rows=[100])                                  # A wins it back before the entry
    got = run(trk_with_ball({200: IN_A_BOX}), st)[0][0]
    assert got[Out.TURNOVER] == 1 and got[Out.PRIMARY] == 0 and got['danger_box_entry'] == 0
    st2 = states(b_from=50, a_rows=[250])                                 # A holder only after the entry
    assert run(trk_with_ball({200: IN_A_BOX}), st2)[0][0][Out.PRIMARY] == 1


def test_only_an_opponent_shot_in_the_same_period_counts():
    st = states(b_from=50)
    trk = trk_with_ball()
    shot = {'event_id': 's', 'period': 1, 'row': 200, 'kind': 'SHOT/ON TARGET', 'team': 'away'}
    assert run(trk, st, events=[shot])[0][0][Out.PRIMARY] == 1
    assert run(trk, st, events=[{**shot, 'team': 'home'}])[0][0][Out.PRIMARY] == 0
    assert run(trk, st, events=[{**shot, 'period': 2}])[0][0][Out.PRIMARY] == 0
    assert run(trk, st, events=[{**shot, 'row': 50}])[0][0][Out.PRIMARY] == 0      # at tau_D: strict
    got = run(trk, st, events=[shot])[0][0]
    assert got['danger_shot'] == 1 and got['danger_box_entry'] == 0


def test_danger_is_undefined_without_a_turnover_and_the_joint_event_is_their_product():
    trk = trk_with_ball({200: IN_A_BOX})
    none = run(trk, states())[0][0]
    assert none[Out.TURNOVER] == 0 and none[Out.PRIMARY] is None and none[Out.JOINT] == 0
    yes = run(trk, states(b_from=50))[0][0]
    assert yes[Out.TURNOVER] == 1 and yes[Out.PRIMARY] == 1 and yes[Out.JOINT] == 1
    no = run(trk_with_ball(), states(b_from=50))[0][0]
    assert no[Out.TURNOVER] == 1 and no[Out.PRIMARY] == 0 and no[Out.JOINT] == 0


def test_censoring_depends_on_tau_only_and_excludes_every_outcome():
    trk = trk_with_ball()
    st = states(b_from=380)                                               # turnover at 15.2 s
    labs, info = run(trk, st, idxs=(0, 373, 375, 376))                    # tau = 0, 14.92, 15.00, 15.04 s
    assert [x[Out.TURNOVER] for x in labs] == [0, 1, None, None]          # 15.00 + 15 = 30.0 > 29.96
    for x in labs[2:]:
        assert x[Out.PRIMARY] is None and x[Out.JOINT] is None and x['censor_reason'] == 'period_end'
    assert info['accounting']['excluded:period_end'] == 2 and info['accounting']['uncensored'] == 2


def test_moments_sharing_a_turnover_row_share_one_episode():
    trk = trk_with_ball({200: IN_A_BOX})
    labs, info = run(trk, states(b_from=100), idxs=(0, 25, 50, 75))
    assert {x['episode'] for x in labs} == {f'{trk.match_id}|100'}
    assert info['accounting']['danger'] == 4 and info['accounting']['danger_episodes'] == 1
    assert info['distinct_turnovers'] == 1


def test_turnover_via_a_dead_ball_is_flagged():
    ip = np.ones(N, dtype=bool)
    ip[30:45] = False
    got = run(trk_with_ball(), states(b_from=60), in_play=ip)[0][0]
    assert got[Out.TURNOVER] == 1 and got['turnover_via_dead'] is True
    assert run(trk_with_ball(), states(b_from=60))[0][0]['turnover_via_dead'] is False


def test_outcomes_and_the_exploratory_stage_are_refused_on_evaluation_matches_in_dev_mode():
    dev = Dm.dev_access('p8-test')
    for mid in EVAL_MATCHES:
        trk = S.tracking([(S.A0, S.B0, MID)] * 10, match_id=mid)
        ms = [S.moment(trk, 0)]
        st = np.full(10, A_HOLD)
        with pytest.raises(Dm.OutcomeAccessError):
            Out.label(trk, ms, np.ones(10, bool), st, dev, events=[], offsets={1: 0.0})
        with pytest.raises(Dm.OutcomeAccessError):
            Out.exploratory_tasks(trk, {}, st, dev)
        with pytest.raises(Dm.OutcomeAccessError):
            Out.exploratory(trk, ms, {}, st, lambda d, h: {}, dev)
    with pytest.raises(Dm.OutcomeAccessError):
        Out.label(S.tracking([(S.A0, S.B0, MID)] * 10), [], np.ones(10, bool), np.full(10, A_HOLD), None,
                  events=[], offsets={1: 0.0})
