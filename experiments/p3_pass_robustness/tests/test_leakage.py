"""Labels and features must not depend on anything after the release frame."""
import numpy as np
import pytest

from experiments.p3_pass_robustness import features as Fe
from experiments.p3_pass_robustness import labels as L
from experiments.p3_pass_robustness.tests.synth import scene, with_arrays

IDX = 20
SCENES = {
    'open': [(90.0, 5.0), (90.0, 60.0)],
    'blocked': [(90.0, 5.0), (37.5, 34.0)],
    'marginal': [(90.0, 5.0), (37.5, 34.6)],
}


def _mutate_future(trk, seed):
    rng = np.random.default_rng(seed)
    xy, vel = trk.xy.copy(), trk.vel.copy()
    valid, vok = trk.valid.copy(), trk.vel_valid.copy()
    xy[IDX + 1:] = rng.uniform(0, 100, size=xy[IDX + 1:].shape)
    vel[IDX + 1:] = rng.normal(0, 8, size=vel[IDX + 1:].shape)
    valid[IDX + 1:] = rng.random(valid[IDX + 1:].shape) < 0.5
    vok[IDX + 1:] = rng.random(vok[IDX + 1:].shape) < 0.5
    return with_arrays(trk, xy=xy, vel=vel, valid=valid, vel_valid=vok)


@pytest.mark.parametrize('name', sorted(SCENES))
@pytest.mark.parametrize('target', [('player', 'home:1'), ('point', (45.0, 40.0))])
def test_label_invariant_to_post_release_frames(name, target):
    base = scene(SCENES[name])
    st = L.RtonSettings()
    ref = L.label_option(base, IDX, 'home:0', target, st, exhaustive=True)
    for seed in range(3):
        got = L.label_option(_mutate_future(base, seed), IDX, 'home:0', target, st, exhaustive=True)
        assert got.label == ref.label
        assert got.per_plan == ref.per_plan  # every RTON cell identical


def test_label_changes_when_release_frame_changes():
    """Control: the test above would catch reading the release row itself."""
    base = scene(SCENES['open'])
    xy = base.xy.copy()
    xy[IDX, 3] = (37.5, 34.0)  # move an opponent onto the line at the release row only
    moved = with_arrays(base, xy=xy)
    st = L.RtonSettings()
    assert L.label_option(base, IDX, 'home:0', ('player', 'home:1'), st).label == 'robust'
    assert L.label_option(moved, IDX, 'home:0', ('player', 'home:1'), st).label == 'closed'


def test_features_invariant_to_post_release_frames():
    base = scene(SCENES['marginal'])
    mutated = _mutate_future(base, 7)
    for trk in (base, mutated):
        assert Fe.start_point(trk, IDX, 0) == Fe.start_point(base, IDX, 0)
        assert Fe.ppcf_attack(trk, IDX, 'home', (45.0, 40.0)) == Fe.ppcf_attack(base, IDX, 'home', (45.0, 40.0))
