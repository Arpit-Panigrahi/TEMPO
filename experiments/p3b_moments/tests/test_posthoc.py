"""POST-HOC B1+ features stay target- and outcome-free; the report keeps the hand-written review."""
from experiments.p3b_moments import dataset as D
from experiments.p3b_moments import features as Fe
from experiments.p3b_moments import posthoc as PH
from experiments.p3b_moments import report as R
from experiments.p3b_moments.tests import synth


def _plus(trk, m):
    return PH.plus_features(Fe.snapshot(trk, m.tstar_idx), m.carrier_id, m.direction)


def test_plus_features_invariant_to_rows_after_tstar_and_event_fields():
    trk = synth.match()
    moments, _, _, _ = D.build_match(trk, synth.pass_rows())
    m2, _, _, _ = D.build_match(trk, synth.mutate_events(synth.pass_rows(), 3))
    assert m2 == moments
    for m in moments:
        ref = _plus(trk, m)
        assert set(PH.PLUS_FEATURES) <= set(ref) and 'carrier_ball_m' in ref
        for seed in range(3):
            assert _plus(synth.mutate_after(trk, m.tstar_idx, seed), m) == ref


def test_plus_counts_are_consistent():
    trk = synth.match()
    moments, _, _, _ = D.build_match(trk, synth.pass_rows())
    f = _plus(trk, moments[0])
    assert f['pc_n_above_70'] >= f['pc_n_above_80'] >= f['pc_n_above_90'] >= f['pc_n_above_95'] >= f['pc_n_above_99']
    assert f['n_mates_open_3m'] >= f['n_mates_open_5m']
    assert f['pc_min'] <= f['pc_median'] <= max(1.0, f['pc_mean'] + 1)
    assert f['carrier_ball_m'] < PH.BALL_NEAR_M        # ball at the carrier's feet before the kick


def test_posthoc_models_extend_registered_ones():
    assert PH.MODELS['B1'] == PH.V.MODELS['B1'] and PH.MODELS['R'] == PH.V.MODELS['R']
    assert set(PH.MODELS['Rp']) - set(PH.MODELS['B1p']) == set(Fe.RTON_FEATURES)
    assert not set(PH.PLUS_FEATURES) & set(PH.V.MODELS['R'])


def test_report_embeds_review_section_verbatim():
    text = R.REVIEW.read_text(encoding='utf-8')
    body = text.split(R.REVIEW_START, 1)[1].split(R.REVIEW_END, 1)[0].strip()
    assert R.review_top()[0] == body
    assert 'SUPPORTED-WEAKER' in body
