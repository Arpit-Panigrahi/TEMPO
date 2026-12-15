"""Game 1 only, outcome-free: the module reproduces the dev profile recorded in results/p7_frozen_config.json.

Skipped when the tracking cache is not available (CI without data).
"""
import pytest

from experiments.core import tracking as Tr
from experiments.core.config import DEV_INDEX, DEV_MATCH

from .. import features as F
from .. import paths as Pa


@pytest.fixture(scope='module')
def prof():
    try:
        trk = Tr.load(DEV_MATCH)
    except Exception as exc:  # pragma: no cover - data missing
        pytest.skip(f'tracking cache for {DEV_MATCH} unavailable: {exc}')
    d = F.design()
    return trk, F.prepare(trk, Tr.feed_status(trk), d, DEV_INDEX, d.n), Pa.frozen()['dev_profile']


def test_dev_profile_counts(prof):
    trk, p, exp = prof
    assert p['grid'] == exp['grid_moments'] and p['exclusions'] == exp['exclusions']
    assert len(p['eligible']) == exp['eligible'] and len(p['p6_population']) == exp['eligible_p6_population']
    assert p['allocation'] == exp['allocation_600']
    assert len(p['sampled']) == 600 and p['p6_sampled_in_sample'] == p['p6_sampled'] == 400


def test_dev_profile_option_demand_and_lag_holders(prof):
    from experiments.core.features import rton as Rb
    trk, p, exp = prof
    tasks = F.option_tasks(trk, p['sampled'], p['states'])
    assert len(tasks) == exp['option_tasks'] and len({(r, h) for _, _, r, h in tasks}) == exp['option_sets_unique']
    hs = [Rb.lag_holders(trk, m, p['states']) for m in p['sampled']]
    assert {k: sum(h[k] is not None for h in hs) for k in ('m1', 'm2')} == {
        k: exp['lag_holder_available'][k] for k in ('m1', 'm2')}
    assert {k: sum(h[k] is not None and h[k] != h['t'] for h in hs) for k in ('m1', 'm2')} == \
        exp['lag_holder_differs_from_holder_at_t']
