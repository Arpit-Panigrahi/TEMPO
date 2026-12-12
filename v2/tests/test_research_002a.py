"""V2-002A tests: geometry invariances, past-only prefix invariance, outcome-blind sampling & annotation contract."""
from __future__ import annotations

from dataclasses import FrozenInstanceError
import math
from types import MappingProxyType

import numpy as np
import pytest

from v2.contracts.events import Anchor, Event
from v2.contracts.features import OUTPUT_CLASS
from v2.contracts.labels import AnnotationRecord, LABEL_SCHEMA_VERSION
from v2.contracts.tracking import Match, Player
from v2.features.geometry import convex_hull_2d, shoelace_area_m2, summarize_point_cloud
from v2.features.kinematics import backward_velocity
from v2.features.structure import compute_frame_descriptive_features
from v2.research.annotation import compute_two_reviewer_agreement, parse_annotation_records
from v2.research.sampling import SamplingPolicy, sample_match_exposures, select_pilot_tasks


def _make_synthetic_match(
    *,
    n_p1: int = 325,
    n_p2: int = 325,
    drop_ball_after_idx: int | None = None,
    scramble_after_idx: int | None = None,
    gap_at_p1_idx: int | None = None,
    ball_in_play_p1_inactive_after: int | None = None,
    include_ball_in_play: bool = True,
    with_events: bool = True,
) -> Match:
    players = tuple(
        [Player(f'syn:m1:home:p{i}', 'home', f'H{i}', str(i + 1)) for i in range(11)]
        + [Player(f'syn:m1:away:p{i}', 'away', f'A{i}', str(i + 1)) for i in range(11)]
    )
    keys = [(1, 100 + i) for i in range(n_p1)] + [(2, 1000 + i) for i in range(n_p2)]
    n = len(keys)
    ts = np.empty(n, dtype=float)
    t = 0.0
    for i in range(n_p1):
        ts[i] = t
        t += 0.40 if (gap_at_p1_idx is not None and i == gap_at_p1_idx) else 0.04
    t2 = 3000.0
    for i in range(n_p2):
        ts[n_p1 + i] = t2
        t2 += 0.04

    xy = np.zeros((n, 23, 2), dtype=float)
    for i in range(n):
        phase = 0.02 * i
        for j in range(11):
            xy[i, j, 0] = 20.0 + (j % 4) * 8.0 + math.sin(phase + j)
            xy[i, j, 1] = 10.0 + (j // 4) * 18.0 + math.cos(phase + j)
            xy[i, 11 + j, 0] = 55.0 + (j % 4) * 8.0 - math.sin(phase + j)
            xy[i, 11 + j, 1] = 12.0 + (j // 4) * 18.0 + math.cos(phase + j)
        xy[i, 22, 0] = 52.5 + 10.0 * math.sin(phase)
        xy[i, 22, 1] = 34.0 + 5.0 * math.cos(phase)

    valid = np.ones((n, 23), dtype=bool)
    if scramble_after_idx is not None:
        xy[scramble_after_idx + 1 :, :, :] += 19.3
        valid[scramble_after_idx + 1 :, 0] = False
        xy[scramble_after_idx + 1 :, 0, :] = np.nan
    if drop_ball_after_idx is not None:
        valid[drop_ball_after_idx + 1 :, 22] = False
        xy[drop_ball_after_idx + 1 :, 22, :] = np.nan

    periods = np.array([k[0] for k in keys], dtype=int)
    vel, vmask = backward_velocity(xy, valid, periods, ts)

    row_present = np.ones((n, 1), dtype=bool)
    src_ts = ts[:, None].copy()
    ball_conflict = np.zeros(n, dtype=bool)
    on_pitch = np.full((n, 22), -1, dtype=int)
    ball_in_play = None
    if include_ball_in_play:
        ball_in_play = np.ones(n, dtype=int)
        if ball_in_play_p1_inactive_after is not None:
            ball_in_play[ball_in_play_p1_inactive_after:n_p1] = 0

    events = ()
    if with_events:
        events = (
            Event(
                event_id='ev_shot_1',
                raw=(('type', 'SHOT'), ('outcome', 'GOAL')),
                start=Anchor('exact', 1, keys[min(n_p1 - 1, 200)][1], float(ts[min(n_p1 - 1, 200)]), min(n_p1 - 1, 200), 0.0),
                end=Anchor('exact', 1, keys[min(n_p1 - 1, 220)][1], float(ts[min(n_p1 - 1, 220)]), min(n_p1 - 1, 220), 0.0),
            ),
        )

    prov = {
        'raw_sha256': (('syn.xml', 'a' * 64),),
        'units': ('m', 's', 'm/s'),
        'source_convention': 'synthetic_test',
        'transform_version': 'v2_002a_test',
        'kinematics': 'backward_difference_past_only',
        'pitch_source': 'synthetic',
        'pitch_status': 'assumed',
        'direction_sources': ((1, 'home', 'unknown', None), (1, 'away', 'unknown', None),
                              (2, 'home', 'unknown', None), (2, 'away', 'unknown', None)),
    }
    return Match(
        provider='synthetic',
        match_id='syn_match_1',
        pitch_length_m=105.0,
        pitch_width_m=68.0,
        keys=tuple(keys),
        timestamps=ts,
        source_timestamps=src_ts,
        players=players,
        xy=xy,
        valid=valid,
        row_present=row_present,
        ball_conflict=ball_conflict,
        on_pitch=on_pitch,
        velocity=vel,
        velocity_valid=vmask,
        events=events,
        directions={(1, 'home'): 'unknown', (1, 'away'): 'unknown', (2, 'home'): 'unknown', (2, 'away'): 'unknown'},
        provenance=MappingProxyType(prov),
        ball_in_play=ball_in_play,
    )


def test_analytic_rectangle_and_degenerate_shapes():
    # Hand-computed 10x20 rectangle + interior point? No, 4 corners -> area = 200.0 m^2
    rect = np.array([[10.0, 10.0], [20.0, 10.0], [20.0, 30.0], [10.0, 30.0]])
    s = summarize_point_cloud(rect)
    assert s.shape_valid is True
    assert s.hull_valid is True
    assert s.hull_degenerate is False
    assert s.longitudinal_span_m == pytest.approx(10.0)
    assert s.lateral_width_m == pytest.approx(20.0)
    assert s.centroid_xy_m == pytest.approx((15.0, 20.0))
    assert s.convex_hull_area_m2 == pytest.approx(200.0)
    assert s.centroid_dispersion_rms_m == pytest.approx(math.sqrt(5.0 ** 2 + 10.0 ** 2))
    assert s.nn_min_m == pytest.approx(10.0)
    assert s.nn_max_m == pytest.approx(10.0)

    # 3 distinct collinear points -> degenerate valid hull with area 0.0
    collinear = np.array([[0.0, 0.0], [4.0, 3.0], [8.0, 6.0]])
    sc = summarize_point_cloud(collinear)
    assert sc.shape_valid is True
    assert sc.hull_valid is True
    assert sc.hull_degenerate is True
    assert sc.convex_hull_area_m2 == pytest.approx(0.0)
    assert sc.nn_min_m == pytest.approx(5.0)
    assert sc.nn_max_m == pytest.approx(5.0)

    # Duplicate among 3 observed points -> nn_min = 0.0, area = 0.0
    dups = np.array([[2.0, 2.0], [2.0, 2.0], [6.0, 2.0]])
    sd = summarize_point_cloud(dups)
    assert sd.observed_count == 3
    assert sd.unique_observed_count == 2
    assert sd.hull_valid is True
    assert sd.hull_degenerate is True
    assert sd.convex_hull_area_m2 == pytest.approx(0.0)
    assert sd.nn_min_m == pytest.approx(0.0)
    assert sd.nn_max_m == pytest.approx(4.0)

    # < 3 observed points -> hull unavailable
    s0 = summarize_point_cloud(np.empty((0, 2)))
    assert not s0.shape_valid and not s0.hull_valid and s0.convex_hull_area_m2 is None
    s1 = summarize_point_cloud(np.array([[5.0, 5.0]]))
    assert not s1.shape_valid and s1.centroid_xy_m == pytest.approx((5.0, 5.0)) and s1.centroid_dispersion_rms_m == pytest.approx(0.0)
    s2 = summarize_point_cloud(np.array([[0.0, 0.0], [3.0, 4.0]]))
    assert not s2.shape_valid and not s2.hull_valid and s2.nn_min_m == pytest.approx(5.0)

    # Out-of-bounds preserved without clamping
    oob = np.array([[-5.0, -2.0], [110.0, -2.0], [110.0, 72.0], [-5.0, 72.0]])
    so = summarize_point_cloud(oob)
    assert so.longitudinal_span_m == pytest.approx(115.0)
    assert so.lateral_width_m == pytest.approx(74.0)
    assert so.convex_hull_area_m2 == pytest.approx(115.0 * 74.0)

    with pytest.raises(ValueError):
        summarize_point_cloud(np.array([[1.0, 2.0], [np.nan, 3.0], [4.0, 5.0]]))


def test_permutation_translation_rotation_reflection_and_scaling_invariances():
    pts = np.array([
        [12.0, 14.0], [28.0, 11.0], [35.0, 29.0], [22.0, 45.0],
        [9.0, 38.0], [19.0, 24.0], [30.0, 20.0],
    ])
    base = summarize_point_cloud(pts)

    # 1. Permutation invariance
    perm = summarize_point_cloud(pts[[4, 1, 6, 0, 5, 2, 3]])
    assert perm == base

    # 2. Translation invariance
    shifted = summarize_point_cloud(pts + np.array([17.5, -9.2]))
    assert shifted.convex_hull_area_m2 == pytest.approx(base.convex_hull_area_m2, rel=1e-12)
    assert shifted.centroid_dispersion_rms_m == pytest.approx(base.centroid_dispersion_rms_m, rel=1e-12)
    assert shifted.lateral_width_m == pytest.approx(base.lateral_width_m, rel=1e-12)
    assert shifted.longitudinal_span_m == pytest.approx(base.longitudinal_span_m, rel=1e-12)
    assert shifted.nn_max_m == pytest.approx(base.nn_max_m, rel=1e-12)

    # 3. 37-degree rotation invariance (area/dispersion/nn) & 90-degree width/span swap
    theta = math.radians(37.0)
    rot37 = np.array([[math.cos(theta), -math.sin(theta)], [math.sin(theta), math.cos(theta)]])
    r37 = summarize_point_cloud(pts @ rot37.T)
    assert r37.convex_hull_area_m2 == pytest.approx(base.convex_hull_area_m2, rel=1e-9)
    assert r37.centroid_dispersion_rms_m == pytest.approx(base.centroid_dispersion_rms_m, rel=1e-9)
    assert r37.nn_min_m == pytest.approx(base.nn_min_m, rel=1e-9)
    assert r37.nn_max_m == pytest.approx(base.nn_max_m, rel=1e-9)

    rot90 = np.array([[0.0, -1.0], [1.0, 0.0]])
    r90 = summarize_point_cloud(pts @ rot90.T)
    assert r90.lateral_width_m == pytest.approx(base.longitudinal_span_m, rel=1e-12)
    assert r90.longitudinal_span_m == pytest.approx(base.lateral_width_m, rel=1e-12)
    assert r90.convex_hull_area_m2 == pytest.approx(base.convex_hull_area_m2, rel=1e-12)

    # 4. Reflection invariance
    ref = summarize_point_cloud(np.column_stack([105.0 - pts[:, 0], 68.0 - pts[:, 1]]))
    assert ref.convex_hull_area_m2 == pytest.approx(base.convex_hull_area_m2, rel=1e-12)
    assert ref.lateral_width_m == pytest.approx(base.lateral_width_m, rel=1e-12)
    assert ref.longitudinal_span_m == pytest.approx(base.longitudinal_span_m, rel=1e-12)

    # 5. Unit scaling by 2.5
    k = 2.5
    scaled = summarize_point_cloud(pts * k)
    assert scaled.lateral_width_m == pytest.approx(base.lateral_width_m * k, rel=1e-12)
    assert scaled.centroid_dispersion_rms_m == pytest.approx(base.centroid_dispersion_rms_m * k, rel=1e-12)
    assert scaled.nn_max_m == pytest.approx(base.nn_max_m * k, rel=1e-12)
    assert scaled.convex_hull_area_m2 == pytest.approx(base.convex_hull_area_m2 * (k ** 2), rel=1e-12)


def test_prefix_invariance_period_boundary_and_gap_isolation():
    m_base = _make_synthetic_match()
    m_fut = _make_synthetic_match(scramble_after_idx=150, with_events=False)

    # At index 150 (t=6.00 s), every feature must be bit-identical regardless of future changes
    f_base = compute_frame_descriptive_features(m_base, 150)
    f_fut = compute_frame_descriptive_features(m_fut, 150)
    assert f_base.to_dict() == f_fut.to_dict()
    assert f_base.output_class == OUTPUT_CLASS
    assert f_base.future_information_used is False

    with pytest.raises(FrozenInstanceError):
        f_base.teams[0].observed_count = 0  # type: ignore[misc]

    # Period 2 start frame cannot look back into Period 1
    p2_start_idx = 325
    f_p2 = compute_frame_descriptive_features(m_base, p2_start_idx)
    assert all(t.delta_status == 'period_start_no_prior' and t.delta_convex_hull_area_m2 is None for t in f_p2.teams)

    # Tracking gap > 0.25 s right before index 105 prevents invalid lookback delta
    m_gap = _make_synthetic_match(gap_at_p1_idx=100)
    f_gap = compute_frame_descriptive_features(m_gap, 105)
    assert all(t.delta_status == 'prior_tracking_gap' and t.delta_lateral_width_m is None for t in f_gap.teams)


def test_outcome_blind_sampling_invariant_to_events_and_future_positions():
    policy = SamplingPolicy(pilot_per_period=2)
    m_events = _make_synthetic_match(with_events=True)
    m_no_events = _make_synthetic_match(with_events=False)
    m_fut_corrupt = _make_synthetic_match(scramble_after_idx=130, drop_ball_after_idx=130, with_events=False)

    l1, f1, _ = sample_match_exposures(m_events, policy)
    l2, f2, _ = sample_match_exposures(m_no_events, policy)
    l3, f3, _ = sample_match_exposures(m_fut_corrupt, policy)

    # Removing shot/goal events changes zero anchors, zero features, and zero pilot tasks
    assert l1 == l2
    assert [x.to_dict() for x in f1] == [x.to_dict() for x in f2]
    t1 = select_pilot_tasks(m_events, l1, policy)
    t2 = select_pilot_tasks(m_no_events, l2, policy)
    assert [t.to_dict() for t in t1] == [t.to_dict() for t in t2]
    assert all(t.label_status == 'UNLABELLED' for t in t1)

    # Anchors strictly at or before scrambled frame 130 (t <= 5.2 s -> t_nom = 0.0, 5.0 s) stay identical
    early_1 = [r for r in l1 if r['period'] == 1 and r['nominal_time_s'] <= 5.0]
    early_3 = [r for r in l3 if r['period'] == 1 and r['nominal_time_s'] <= 5.0]
    assert early_1 == early_3
    early_f1 = [x.to_dict() for x in f1 if x.period == 1 and x.canonical_index <= 130]
    early_f3 = [x.to_dict() for x in f3 if x.period == 1 and x.canonical_index <= 130]
    assert early_f1 == early_f3

    # Missing ball_in_play (Metrica) stays context_unknown; inactive ball is excluded explicitly
    m_unk = _make_synthetic_match(include_ball_in_play=False)
    l_unk, _, ov_unk = sample_match_exposures(m_unk, policy)
    assert ov_unk['eligible_tracking_only_context_unknown_total'] > 0
    assert ov_unk['eligible_tracking_only_total'] == 0
    assert all(
        r['ball_in_play_status'] == 'unknown' and r['candidate_status'] == 'eligible_tracking_only_context_unknown'
        for r in l_unk if r['tracking_eligible']
    )

    m_inact = _make_synthetic_match(ball_in_play_p1_inactive_after=150)
    _, _, ov_inact = sample_match_exposures(m_inact, policy)
    assert ov_inact['excluded_inactive_ball_total'] > 0


def test_annotation_contract_and_two_reviewer_agreement():
    blocked = compute_two_reviewer_agreement([], [])
    assert blocked['status'] == 'BLOCKED'
    assert blocked['cohens_kappa'] is None

    with pytest.raises(ValueError):
        parse_annotation_records([{
            'task_id': 't_1', 'reviewer_id': 'r1', 'schema_version': LABEL_SCHEMA_VERSION,
            'recorded_at_utc': '2026-12-03T00:00:00Z', 'label': 'breakdown',
            'onset_start_s': 10.0, 'onset_end_s': 11.0,
            'mechanism_tags': ['inter_player_or_inter_line_spacing'],
            'affected_team_id': 'home', 'affected_unit': 'back_line',
            'confidence': 'high', 'justification': 'Gap opened.',
            'alternative_interpretation': 'No clear alternative.', 'outcome_blinded': False,
        }])

    rev_a = parse_annotation_records([
        {
            'task_id': 't_1', 'reviewer_id': 'rA', 'schema_version': LABEL_SCHEMA_VERSION,
            'recorded_at_utc': '2026-12-03T00:00:00Z', 'label': 'breakdown',
            'onset_start_s': 10.0, 'onset_end_s': 11.0,
            'mechanism_tags': ['inter_player_or_inter_line_spacing'],
            'affected_team_id': 'home', 'affected_unit': 'back_line',
            'confidence': 'high', 'justification': 'Line stretched.', 'alternative_interpretation': 'Normal shift.',
            'outcome_blinded': True,
        },
        {
            'task_id': 't_2', 'reviewer_id': 'rA', 'schema_version': LABEL_SCHEMA_VERSION,
            'recorded_at_utc': '2026-12-03T00:00:00Z', 'label': 'no_breakdown',
            'onset_start_s': None, 'onset_end_s': None, 'mechanism_tags': [],
            'affected_team_id': 'unknown', 'affected_unit': 'unknown',
            'confidence': 'medium', 'justification': 'Compact shape.', 'alternative_interpretation': 'Minor drag.',
            'outcome_blinded': True,
        },
        {
            'task_id': 't_3', 'reviewer_id': 'rA', 'schema_version': LABEL_SCHEMA_VERSION,
            'recorded_at_utc': '2026-12-03T00:00:00Z', 'label': 'breakdown',
            'onset_start_s': 20.0, 'onset_end_s': 21.0,
            'mechanism_tags': ['cover_missing_or_delayed'],
            'affected_team_id': 'away', 'affected_unit': 'midfield_screen',
            'confidence': 'medium', 'justification': 'Late cover.', 'alternative_interpretation': 'Intentional press.',
            'outcome_blinded': True,
        },
        {
            'task_id': 't_4', 'reviewer_id': 'rA', 'schema_version': LABEL_SCHEMA_VERSION,
            'recorded_at_utc': '2026-12-03T00:00:00Z', 'label': 'no_breakdown',
            'onset_start_s': None, 'onset_end_s': None, 'mechanism_tags': [],
            'affected_team_id': 'home', 'affected_unit': 'whole_team_compactness',
            'confidence': 'high', 'justification': 'Cohesive block.', 'alternative_interpretation': 'Slow tempo.',
            'outcome_blinded': True,
        },
    ])
    rev_b = parse_annotation_records([
        {
            'task_id': 't_1', 'reviewer_id': 'rB', 'schema_version': LABEL_SCHEMA_VERSION,
            'recorded_at_utc': '2026-12-03T00:00:00Z', 'label': 'breakdown',
            'onset_start_s': 10.4, 'onset_end_s': 11.4,
            'mechanism_tags': ['inter_player_or_inter_line_spacing'],
            'affected_team_id': 'home', 'affected_unit': 'back_line',
            'confidence': 'high', 'justification': 'Gap visible.', 'alternative_interpretation': 'Possible offside trap.',
            'outcome_blinded': True,
        },
        {
            'task_id': 't_2', 'reviewer_id': 'rB', 'schema_version': LABEL_SCHEMA_VERSION,
            'recorded_at_utc': '2026-12-03T00:00:00Z', 'label': 'no_breakdown',
            'onset_start_s': None, 'onset_end_s': None, 'mechanism_tags': [],
            'affected_team_id': 'unknown', 'affected_unit': 'unknown',
            'confidence': 'medium', 'justification': 'Maintained balance.', 'alternative_interpretation': 'Minor width.',
            'outcome_blinded': True,
        },
        {
            'task_id': 't_3', 'reviewer_id': 'rB', 'schema_version': LABEL_SCHEMA_VERSION,
            'recorded_at_utc': '2026-12-03T00:00:00Z', 'label': 'no_breakdown',
            'onset_start_s': None, 'onset_end_s': None, 'mechanism_tags': [],
            'affected_team_id': 'away', 'affected_unit': 'midfield_screen',
            'confidence': 'low', 'justification': 'Recovered fast.', 'alternative_interpretation': 'Momentary slip.',
            'outcome_blinded': True,
        },
        {
            'task_id': 't_4', 'reviewer_id': 'rB', 'schema_version': LABEL_SCHEMA_VERSION,
            'recorded_at_utc': '2026-12-03T00:00:00Z', 'label': 'no_breakdown',
            'onset_start_s': None, 'onset_end_s': None, 'mechanism_tags': [],
            'affected_team_id': 'home', 'affected_unit': 'whole_team_compactness',
            'confidence': 'high', 'justification': 'Organized.', 'alternative_interpretation': 'None major.',
            'outcome_blinded': True,
        },
    ])
    ag = compute_two_reviewer_agreement(rev_a, rev_b)
    # 3/4 agree = 0.75; p_A = (0.5, 0.5), p_B = (0.25, 0.75) -> p_e = 0.125 + 0.375 = 0.5 -> kappa = (0.75 - 0.5)/(1 - 0.5) = 0.5
    assert ag['status'] == 'COMPUTED'
    assert ag['raw_agreement'] == pytest.approx(0.75)
    assert ag['cohens_kappa'] == pytest.approx(0.50)
    assert ag['median_onset_diff_s'] == pytest.approx(0.4)
