"""RD geometry on hand-placed synthetic frames with known answers (results/p8_plan.md, "RD")."""
import numpy as np
import pytest

from .. import paths as P
from .. import rd as RD
from . import synth8 as S

K = 4
EXPECTED = {'rd_n_behind': 5.0,            # rest x < 60.3: 20, 20, 30, 30, 45 (the carrier and x = 70 excluded)
            'rd_line_height_m': 25.0,      # rear block (20,20) (20,48) (30,20) (30,48)
            'rd_width_m': 28.0,
            'rd_hull_m2': 280.0,           # 10 m x 28 m rectangle
            'rd_space_behind_m': 20.0,     # the goalkeeper at x = 5 is not a rest player
            'rd_opp1_gap_m': 5.0,          # opp1 at x = 25
            'rd_2v1_margin': 0.0,          # two rest players goal-side of opp1
            'rd_3v2_margin': 1.0}          # four rest players goal-side of opp2 (x = 35)


def static(trk, row=0, carrier=S.CARRIER, direction='left_to_right'):
    return RD.rd_at(trk, row, 'home', direction, carrier, K)


def test_frozen_rear_block_k_is_four():
    assert P.frozen()['rd']['rear_block_k'] == K and P.frozen()['rd']['n_features'] == len(RD.rd_features())


def test_static_features_match_hand_computed_values():
    trk = S.tracking([(S.A0, S.B0, S.BALL0)])
    got = static(trk)
    assert set(got) == set(RD.STATIC)
    assert got == pytest.approx(EXPECTED)


def test_carrier_is_removed_only_when_committed_for_the_team():
    trk = S.tracking([(S.A0, S.B0, S.BALL0)])
    no_carrier = static(trk, carrier=None)                  # loose ball: nobody removed, carrier x = 60 < 60.3
    assert no_carrier['rd_n_behind'] == 6.0
    states = np.array([S.CARRIER])
    assert RD.carrier_at(trk, states, 0, 'home') == S.CARRIER
    assert RD.carrier_at(trk, states, 0, 'away') is None
    assert RD.carrier_at(trk, np.array([-1]), 0, 'home') is None


def test_goalkeeper_is_the_deepest_player_of_the_team_in_possession():
    a = list(S.A0)
    a[0] = (12, 34)                                         # keeper steps up, still the deepest A player
    got = static(S.tracking([(a, S.B0, S.BALL0)]))
    assert got['rd_space_behind_m'] == 20.0
    a[0] = (25, 34)                                         # now (20, 20) is the deepest: it becomes the "keeper"
    got = static(S.tracking([(a, S.B0, S.BALL0)]))
    assert got['rd_space_behind_m'] == 20.0 and got['rd_width_m'] == 28.0  # (20, 48) remains; (25, 34) joins the rest


def test_opponent_margins_and_gap_respond_to_the_most_advanced_opponents():
    b = list(S.B0)
    b[1] = (15, 34)                                         # opp1 runs in behind A's last line
    got = static(S.tracking([(S.A0, b, S.BALL0)]))
    assert got['rd_opp1_gap_m'] == -5.0 and got['rd_2v1_margin'] == -2.0
    b[2] = (21, 30)                                         # opp2 also beyond the 30 m pair: 3v2 margin -1
    got = static(S.tracking([(S.A0, b, S.BALL0)]))
    assert got['rd_3v2_margin'] == -1.0


def test_mirrored_direction_gives_the_same_values():
    trk = S.tracking([(S.mirror(S.A0), S.mirror(S.B0), S.mirror([S.BALL0])[0])])
    assert static(trk, direction='right_to_left') == pytest.approx(EXPECTED)


def test_deltas_at_one_and_two_seconds():
    c0 = (S.A0, S.B0, S.BALL0)
    a1 = list(S.A0)
    a1[6] = (65, 34)                                        # 1 s earlier one rest player was ahead of the ball
    a2 = [(x - 5, y) for x, y in S.A0]                     # 2 s earlier the whole team was 5 m deeper
    trk = S.tracking([(a2, S.B0, S.BALL0)] * 25 + [(a1, S.B0, S.BALL0)] * 25 + [c0])
    m = S.moment(trk, 50, lags=((1.0, 25), (2.0, 0)))
    got = RD.rest_defence(trk, m, np.full(51, S.CARRIER), K)
    assert set(got) == set(RD.rd_features())
    assert got['rd_n_behind_d1s'] == 1.0 and got['rd_n_behind_d2s'] == 0.0
    assert got['rd_space_behind_m_d1s'] == 0.0 and got['rd_space_behind_m_d2s'] == 5.0
    assert got['rd_hull_m2_d1s'] == 0.0 and got['rd_hull_m2_d2s'] == 0.0
    for f in RD.STATIC:
        assert got[f] == pytest.approx(EXPECTED[f])


def test_lag_uses_the_holder_committed_at_the_lag_row():
    trk = S.tracking([(S.A0, S.B0, S.BALL0)] * 26)
    m = S.moment(trk, 25, lags=((1.0, 0),))
    states = np.full(26, S.CARRIER)
    states[0] = -1                                          # loose at the lag: the carrier counts there
    got = RD.rest_defence(trk, m, states, K)
    assert got['rd_n_behind_d1s'] == -1.0


def test_untracked_ball_at_a_lag_row_uses_the_last_tracked_ball():
    far = (90.0, 34.0)                                      # ball far ahead before it went dead
    trk = S.tracking([(S.A0, S.B0, far)] * 10 + [(S.A0, S.B0, None)] * 16 + [(S.A0, S.B0, S.BALL0)])
    assert RD.ball_x_at(trk, 20, 'left_to_right') == 90.0
    assert RD.rd_at(trk, 20, 'home', 'left_to_right', S.CARRIER, K)['rd_n_behind'] == 6.0
    trk2 = S.tracking([(S.A0, S.B0, None)] * 26 + [(S.A0, S.B0, S.BALL0)])
    assert np.isnan(RD.ball_x_at(trk2, 20, 'left_to_right'))
    m = S.moment(trk2, 26, lags=((1.0, 1),))
    assert RD.rest_defence(trk2, m, np.full(27, S.CARRIER), K)['rd_n_behind_d1s'] == 0.0


def test_missing_ball_never_carries_across_a_period_start():
    """Amendment A3: the fallback stays in the row's period; no ball history there -> undefined, delta 0."""
    far = (90.0, 34.0)
    trk = S.tracking([(S.A0, S.B0, far)] * 10 + [(S.A0, S.B0, None)] * 16 + [(S.A0, S.B0, S.BALL0)])
    trk.period[10:] = trk.period[0] + 1                     # the tracked ball is in the previous period only
    assert np.isnan(RD.ball_x_at(trk, 20, 'left_to_right'))
    assert np.isnan(RD.rd_at(trk, 20, 'home', 'left_to_right', S.CARRIER, K)['rd_n_behind'])
    m = S.moment(trk, 26, lags=((1.0, 20),))
    got = RD.rest_defence(trk, m, np.full(27, S.CARRIER), K)
    assert np.isfinite(got['rd_n_behind']) and got['rd_n_behind_d1s'] == 0.0


def test_eligibility_check_needs_six_tracked_outfield_players_at_every_row():
    from experiments.core.moments import Candidate
    trk = S.tracking([(S.A0, S.B0, S.BALL0)] * 2)
    def cand(t):
        return Candidate(trk=t, idx=1, states=np.full(2, 1), holder_col=1, team='home', defending='away', period=1,
                         direction='left_to_right', lag_rows=((1.0, 0),), ball_att=S.BALL0)
    check = RD.rd_check(6)
    assert check(cand(trk))                                 # 7 outfield players
    valid = trk.valid.copy()
    valid[0, 2:4] = False                                   # lag row: only 5 outfield players tracked
    assert not check(cand(S.with_valid(trk, valid)))
