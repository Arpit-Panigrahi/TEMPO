"""RTON option labels on synthetic scenes; early stop must equal the exhaustive network call."""
import pytest

from experiments.p3_pass_robustness import labels as L
from experiments.p3_pass_robustness.tests.synth import scene

FAR = [(90.0, 5.0), (90.0, 60.0)]
SETTINGS = L.RtonSettings()  # contact 1/2 m, capture 12 m/s, shifts 1/4


@pytest.mark.parametrize('opponents, expected', [
    (FAR, 'robust'),                                  # open lane
    (FAR + [(37.5, 34.0)], 'closed'),                 # opponent on the line in every world
    (FAR + [(37.5, 34.6)], 'fragile'),                # 0.6 m off the line: clear nominally, blocked by a 1/4 m shift
])
def test_player_target_labels_match_exhaustive(opponents, expected):
    trk = scene(opponents)
    fast = L.label_option(trk, 10, 'home:0', ('player', 'home:1'), SETTINGS)
    full = L.label_option(trk, 10, 'home:0', ('player', 'home:1'), SETTINGS, exhaustive=True)
    assert fast.label == full.label == expected
    assert fast.n_plans == full.n_plans > 0


def test_point_target_uses_virtual_teammate():
    trk = scene(FAR + [(37.5, 34.0)])
    res = L.label_option(trk, 10, 'home:0', ('point', (45.0, 34.0)), SETTINGS)
    assert res.label == 'closed'
    open_res = L.label_option(scene(FAR), 10, 'home:0', ('point', (45.0, 50.0)), SETTINGS)
    assert open_res.label == L.label_option(scene(FAR), 10, 'home:0', ('point', (45.0, 50.0)),
                                            SETTINGS, exhaustive=True).label


def test_exclusions_are_reported_not_labelled():
    trk = scene(FAR)
    assert L.label_option(trk, 10, 'home:0', ('player', 'away:0'), SETTINGS).reason == 'receiver_not_teammate'
    assert L.label_option(trk, 10, 'home:0', ('point', (30.5, 34.0)), SETTINGS).reason == 'target_too_close'
    assert L.label_option(trk, 10, 'nobody', ('player', 'home:1'), SETTINGS).reason == 'passer_not_tracked_at_release'


def test_horizon_is_flight_bound_plus_dwell():
    trk = scene(FAR)
    plans, worlds, config, meta = L.build_problem(trk, 10, 'home:0', ('player', 'home:1'), SETTINGS)
    # 15 m: receive times from ceil(15/30 / 0.1)*0.1 = 0.5 to floor(15/4 / 0.1)*0.1 = 3.7 s
    assert [p['passes'][0]['receive'] for p in plans][0] == L.F(1, 2)
    assert config['horizon'] == L.F(37, 10) + L.F(1, 5)
    assert len(worlds) == 9 and len(plans) == 33


def test_classify_rules():
    assert L.classify({'a': ('VALID', 'VALID'), 'b': ('INVALID', 'INVALID')}) == 'robust'
    assert L.classify({'a': ('VALID', 'INVALID')}) == 'fragile'
    assert L.classify({'a': ('INVALID', 'INVALID')}) == 'closed'
    assert L.classify({'a': ('UNKNOWN', 'UNKNOWN'), 'b': ('INVALID', 'INVALID')}) is None
