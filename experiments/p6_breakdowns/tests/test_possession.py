"""Causal possession (plan test 1): raw states, hysteresis, and no dependence on later rows."""
import numpy as np
import pytest

from experiments.p3_pass_robustness.extract import Tracking
from experiments.p6_breakdowns import possession as Po
from experiments.p6_breakdowns.tests import synth6

CFG = Po.PossessionConfig(dwell_s=0.32, tie_margin_m=0.5)


def tiny(ball, home, away, valid_ball=True):
    xy = np.array([[home, away, ball]], dtype=np.float32)
    v = np.array([[True, True, valid_ball]])
    return Tracking(match_id='tiny', provider='synthetic', xy=xy, valid=v, vel=np.zeros_like(xy), vel_valid=v.copy(),
                    t=np.zeros(1), period=np.ones(1, dtype=np.int16), player_ids=('home:0', 'away:0'),
                    player_team=('home', 'away'), pitch=(105.0, 68.0))


@pytest.mark.parametrize('home, away, expected', [
    ((50.5, 34.0), (60.0, 34.0), 0),                      # home within 1.5 m, away far: holder home:0
    ((50.0, 35.2), (50.0, 33.4), 1),                      # away nearer (0.6 m vs 1.2 m, diff 0.6 > tie): away:0
    ((50.0, 35.0), (50.0, 32.7), Po.CONTESTED),           # both within 1.5 m and diff 0.3 m <= 0.5 m
    ((52.0, 34.0), (47.5, 34.0), Po.LOOSE),               # nearest at 2.0 m > 1.5 m
])
def test_raw_state_rules(home, away, expected):
    trk = tiny((50.0, 34.0), home, away)
    assert Po.raw_states(trk, np.array([True]), CFG)[0] == expected


def test_raw_state_dead_when_not_in_play():
    trk = tiny((50.0, 34.0), (50.5, 34.0), (60.0, 34.0))
    assert Po.raw_states(trk, np.array([False]), CFG)[0] == Po.DEAD


def test_hysteresis_ignores_flicker_shorter_than_dwell_and_adopts_at_dwell():
    t = np.arange(40) / 25.0
    raw = np.array([0] * 10 + [1] * 7 + [0] * 5 + [1] * 18, dtype=np.int32)   # 7 rows = 0.24 s < 0.32 s
    st = Po.commit(raw, t, np.ones(40, dtype=np.int16), 0.32)
    assert (st[:8] == Po.UNKNOWN).all() and st[8] == 0       # adopted on the row where 0.32 s have elapsed
    assert (st[10:22] == 0).all()                            # short flicker ignored
    assert st[22 + 7] == 0 and st[22 + 8] == 1               # adopted exactly when 0.32 s have elapsed


def test_dead_is_immediate_and_period_resets():
    t = np.arange(30) / 25.0
    raw = np.array([0] * 12 + [Po.DEAD] + [0] * 17, dtype=np.int32)
    per = np.array([1] * 20 + [2] * 10, dtype=np.int16)
    st = Po.commit(raw, t, per, 0.32)
    assert st[11] == 0 and st[12] == Po.DEAD and st[19] == Po.DEAD    # dead at once; 0 not re-adopted within 0.32 s
    assert st[20] == Po.UNKNOWN and st[27] == Po.UNKNOWN and st[28] == 0   # reset at the period start, then dwell
    raw2 = np.array([0] * 12 + [Po.DEAD] + [0] * 17, dtype=np.int32)
    st2 = Po.commit(raw2, t, np.ones(30, dtype=np.int16), 0.32)
    assert st2[20] == Po.DEAD and st2[21] == 0                          # re-adopted 0.32 s after the restart


@pytest.mark.parametrize('seed', range(5))
def test_committed_state_never_depends_on_later_rows(seed):
    rng = np.random.default_rng(seed)
    n = 400
    raw = rng.choice([0, 1, 2, Po.LOOSE, Po.CONTESTED, Po.DEAD], size=n, p=[.3, .3, .1, .15, .1, .05]).astype(np.int32)
    raw = np.repeat(raw[: n // 4], 4)                    # runs, so that some values persist past the dwell
    t = np.arange(n) / 25.0
    per = np.ones(n, dtype=np.int16)
    full = Po.commit(raw, t, per, 0.32)
    for i in rng.integers(0, n - 1, size=20):
        mutated = raw.copy()
        mutated[i + 1:] = rng.choice([0, 1, Po.LOOSE, Po.DEAD], size=n - i - 1)
        assert np.array_equal(Po.commit(mutated, t, per, 0.32)[:i + 1], full[:i + 1])
        assert np.array_equal(Po.commit(raw[:i + 1], t[:i + 1], per[:i + 1], 0.32), full[:i + 1])


@pytest.mark.parametrize('row', [120, 330, 705])
def test_possession_on_tracking_is_causal(row):
    trk = synth6.match()
    st0 = synth6.status(trk)
    from experiments.p6_breakdowns import inplay as IP
    base = Po.possession(trk, IP.in_play(trk, st0), CFG)
    mt, ms = synth6.mutate_after(trk, st0, row, seed=row)
    mut = Po.possession(mt, IP.in_play(mt, ms), CFG)
    assert np.array_equal(base[:row + 1], mut[:row + 1])
    assert not np.array_equal(base, mut)


def test_synthetic_possession_story():
    trk = synth6.match()
    from experiments.p6_breakdowns import inplay as IP
    st = Po.possession(trk, IP.in_play(trk, synth6.status(trk)), CFG)
    assert st[100] == 0 and st[320] == Po.LOOSE and st[400] == 1 and st[800] == trk.player_ids.index('away:3')
