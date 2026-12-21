"""Leakage via the core harness: moments, eligibility, B, RD and D unchanged by any future row or event."""
import numpy as np
import pytest

from experiments.core import possession as Po
from experiments.core import tracking as Tr
from experiments.core.guards import leakage as Lk
from experiments.p6_breakdowns.tests import synth6

from .. import features as F
from .. import paths as P
from .. import rd as RD

FZ = P.frozen()
PICK = (100, 600, 800)                    # home in possession (twice) and away in possession


def pipeline(trk, status, m):
    """Everything the module computes before outcomes, recomputed from (possibly mutated) tracking."""
    p = F.prepare(trk, status, FZ, 0)
    mm = next(x for x in p['eligible'] if x.idx == m.idx)
    return {'moment': mm, 'states': p['states'][:m.idx + 1], 'eligible_upto_t': [x.key() for x in p['eligible'] if x.idx <= m.idx],
            'features': F.feature_row(trk, mm, p['states'], FZ)}


@pytest.fixture(scope='module')
def base():
    trk = synth6.match()
    st = synth6.status(trk)
    p = F.prepare(trk, st, FZ, 0)
    ms = [m for m in p['eligible'] if m.idx in PICK]
    assert [m.idx for m in ms] == list(PICK) and {m.team for m in ms} == {'home', 'away'}
    return trk, st, ms, p


def test_features_are_complete_on_the_synthetic_match(base):
    trk, st, ms, p = base
    for m in ms:
        f = F.feature_row(trk, m, p['states'], FZ)
        assert f is not None and set(f) == set(F.FEATURES) and all(np.isfinite(list(f.values())))


def test_no_future_leak(base):
    trk, st, ms, _ = base
    assert Lk.check_future_mutation(trk, st, ms, pipeline, seeds=(0, 1))['mutations'] == 6


def test_no_event_leak(base):
    trk, st, ms, _ = base
    assert Lk.check_event_mutation(trk, st, ms, pipeline, synth6.events(0))['takes_events'] is False


def test_harness_catches_an_rd_feature_that_reads_row_t_plus_5(base):
    trk, st, ms, _ = base

    def leaky(trk, status, m):
        return RD.rd_at(trk, m.idx + 5, m.team, m.direction, m.holder_col, 4)
    with pytest.raises(Lk.LeakageError):
        Lk.check_future_mutation(trk, st, ms, leaky, seeds=(0,))


def test_harness_catches_a_carrier_taken_from_look_ahead_possession(base):
    trk, st, ms, _ = base

    def leaky(trk, status, m):
        states = Po.possession(trk, Tr.in_play(trk, status), F.possession_config(FZ))
        carrier = RD.carrier_at(trk, states, m.idx + 25, m.team)   # the holder 1 s later
        return RD.rd_at(trk, m.idx, m.team, m.direction, carrier, 4)
    with pytest.raises(Lk.LeakageError):
        Lk.check_future_mutation(trk, st, ms, leaky, seeds=(0, 1))


def test_eligibility_order_and_census(base):
    trk, st, ms, p = base
    assert F.moment_spec(FZ).order() == F.ELIGIBILITY_ORDER
    assert F.ELIGIBILITY_ORDER[-2:] == ('structure_unavailable', 'rest_defence_unavailable')
    assert 'ball_in_box' not in p['exclusions']                    # switched off
    assert p['sampled'] == p['eligible']                            # census: every eligible moment
