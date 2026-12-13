"""Release snapping on synthetic ball trajectories."""
import numpy as np

from experiments.p3_pass_robustness import snap as S

HZ = 25.0


def trajectory(n=250, kick_t=4.0, speed=15.0, dribble=False, period_split=None):
    t = np.arange(n) / HZ
    passer = np.tile([50.0, 34.0], (n, 1))
    ball = passer.copy() + [0.3, 0.0]
    if dribble:  # passer and ball move together at 6 m/s: never a release
        passer[:, 0] += 6.0 * t
        ball = passer + [0.3, 0.0]
    else:
        after = t > kick_t
        ball[after, 0] += speed * (t[after] - kick_t)
    period = np.ones(n, dtype=np.int16)
    if period_split is not None:
        period[period_split:] = 2
    ok = np.ones(n, dtype=bool)
    return ball, ok, passer, ok.copy(), t, period


def test_snaps_to_kick_onset_from_early_event():
    ball, bok, pas, pok, t, per = trajectory(kick_t=4.0)
    mapped = int(round(3.5 * HZ))  # event clock 0.5 s early
    r = S.snap_release(ball, bok, pas, pok, t, per, mapped)
    assert r.reason == 'snapped'
    assert 4.0 - 0.2 <= t[r.index] <= 4.0  # onset fires up to j frames before the ball moves
    assert r.passer_ball_m <= S.NEAR_M


def test_snaps_from_late_event_too():
    ball, bok, pas, pok, t, per = trajectory(kick_t=4.0, speed=8.0)
    r = S.snap_release(ball, bok, pas, pok, t, per, int(round(6.5 * HZ)))
    assert r.reason == 'snapped' and abs(t[r.index] - 4.0) <= 0.2 and r.shift_s < 0


def test_dribble_is_not_a_release():
    ball, bok, pas, pok, t, per = trajectory(dribble=True)
    r = S.snap_release(ball, bok, pas, pok, t, per, 100)
    assert r.index is None and r.reason == 'no_release_candidate'


def test_kick_outside_window_is_unsnappable():
    ball, bok, pas, pok, t, per = trajectory(n=400, kick_t=12.0)
    r = S.snap_release(ball, bok, pas, pok, t, per, int(round(5.0 * HZ)))  # 7 s away
    assert r.index is None


def test_never_crosses_period_boundary():
    # Kick happens in period 2; the mapped frame is late in period 1 within 3 s of it.
    ball, bok, pas, pok, t, per = trajectory(n=250, kick_t=5.2, period_split=125)
    r = S.snap_release(ball, bok, pas, pok, t, per, 120)
    assert r.index is None or per[r.index] == per[120]


def test_untracked_ball_blocks_candidate():
    ball, bok, pas, pok, t, per = trajectory(kick_t=4.0)
    bok[90:115] = False
    r = S.snap_release(ball, bok, pas, pok, t, per, int(round(3.9 * HZ)))
    assert r.index is None


def test_nearest_candidate_wins():
    ball, bok, pas, pok, t, per = trajectory(n=300, kick_t=2.0)
    # Ball returns to the passer at 5 s and is kicked again at 6 s.
    back = (t >= 5.0)
    ball[back] = pas[back] + [0.3, 0.0]
    again = t > 6.0
    ball[again, 0] += 15.0 * (t[again] - 6.0)
    r = S.snap_release(ball, bok, pas, pok, t, per, int(round(5.5 * HZ)))
    assert abs(t[r.index] - 6.0) <= 0.2
