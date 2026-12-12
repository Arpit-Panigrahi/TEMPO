"""V2-002G tests: outcome-blind B0-B3 baselines, label validation, AP/F1/lead-lag, split guards, and blind preservation."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest

from v2.research.evaluation import (
    EvaluationConfig,
    compute_brier_score,
    compute_window_ranking_ap,
    evaluate_precursor_predictions,
    match_events_to_alerts_one_to_one,
    validate_and_import_annotations,
    validate_match_grouped_splits,
)
from v2.research.precursor_baselines import (
    PrecursorBaselineConfig,
    compute_symmetric_baseline_candidates,
    deterministic_b0_score,
)


def test_b0_independence_symmetric_candidates_and_causal_refractory():
    # B0 is strictly invariant to match features/events (depends only on seed/match/period/frame/team)
    s1 = deterministic_b0_score(42, 'm1', 1, 100, 'home')
    s2 = deterministic_b0_score(42, 'm1', 1, 100, 'home')
    s3 = deterministic_b0_score(42, 'm1', 1, 100, 'away')
    assert s1 == s2 and s1 != s3 and 0.0 <= s1 < 1.0

    exposure = [
        {'match_id': 'm1', 'period': 1, 'anchor_source_frame_id': 10, 'anchor_canonical_index': 10, 'anchor_time_s': 5.0, 'tracking_eligible': True, 'ball_in_play_status': 'active'},
        {'match_id': 'm1', 'period': 1, 'anchor_source_frame_id': 20, 'anchor_canonical_index': 20, 'anchor_time_s': 10.0, 'tracking_eligible': True, 'ball_in_play_status': 'active'},
        {'match_id': 'm1', 'period': 1, 'anchor_source_frame_id': 30, 'anchor_canonical_index': 30, 'anchor_time_s': 25.0, 'tracking_eligible': True, 'ball_in_play_status': 'inactive'},
        {'match_id': 'm1', 'period': 1, 'anchor_source_frame_id': 40, 'anchor_canonical_index': 40, 'anchor_time_s': 30.0, 'tracking_eligible': False, 'ball_in_play_status': 'unknown'},
    ]
    temporal = {
        ('m1', 1, 10, 10): {'horizons': {'1s': {
            'matched_team_geometry': {
                'home': {'comparable': True, 'delta_convex_hull_area_m2': 200.0, 'delta_nn_max_m': 5.0},
                'away': {'comparable': True, 'delta_convex_hull_area_m2': -50.0, 'delta_nn_max_m': 1.0},
            },
            'reachability_fixed_anchor_query_delta': {'comparable': True, 'delta_midpoint_s': -0.5, 'delta_interval_s': [-0.7, -0.3]},
        }}},
        ('m1', 1, 20, 20): {'horizons': {'1s': {
            'matched_team_geometry': {
                'home': {'comparable': True, 'delta_convex_hull_area_m2': 250.0, 'delta_nn_max_m': 6.0},
                'away': {'comparable': True, 'delta_convex_hull_area_m2': 10.0, 'delta_nn_max_m': 0.5},
            },
            'reachability_fixed_anchor_query_delta': {'comparable': True, 'delta_midpoint_s': 0.4, 'delta_interval_s': [0.2, 0.6]},
        }}},
    }
    cfg = PrecursorBaselineConfig(causal_refractory_s=10.0)
    out = compute_symmetric_baseline_candidates(exposure, temporal, cfg)
    assert out['evaluation_status'] == 'EVALUATION_BLOCKED_NO_LABELS'
    assert out['exposure_denominators']['nominal_anchors_total'] == 4
    assert out['exposure_denominators']['excluded_inactive_ball_anchors'] == 1
    assert out['exposure_denominators']['excluded_quality_anchors'] == 1
    assert out['exposure_denominators']['tactical_candidate_anchors_active_or_unknown'] == 2
    assert len(out['candidates']) == 4  # 2 active anchors * 2 teams

    # B1 triggers for home at t=5.0s (200 >= 150) and refractory suppresses t=10.0s (dt=5.0 < 10.0)
    home_cands = sorted([c for c in out['candidates'] if c['team_id'] == 'home'], key=lambda c: c['source_timestamp_s'])
    assert home_cands[0]['causal_alert_B1_hull_pos_expansion_m2'] is True
    assert home_cands[1]['causal_alert_B1_hull_pos_expansion_m2'] is False
    # For 'home', M_delta = -0.5 -> opposing ('away') advantage increase is +0.5 -> positive interval [0.3, 0.7]
    assert home_cands[0]['b3_opp_arrival_adv_delta_s'] == pytest.approx(0.5)
    assert home_cands[0]['b3_opp_arrival_adv_interval_s'] == [0.3, 0.7]


def test_synthetic_evaluation_guards_matching_ap_brier_and_pilot_blinding():
    # 1. Blocked when 0 human labels
    blocked = evaluate_precursor_predictions([], [], eligible_active_minutes=45.0)
    assert blocked['status'] == 'EVALUATION_BLOCKED_NO_LABELS'

    # 2. Reject shot-derived labels & same-match split leakage & raw Brier score
    with pytest.raises(ValueError, match='refusing non-human/outcome-derived'):
        validate_and_import_annotations([], task_map={}, source_type='shot_proxy')
    with pytest.raises(ValueError, match='same-match split contamination'):
        validate_match_grouped_splits(['M1', 'M2'], ['M2', 'M3'])
    with pytest.raises(ValueError, match='uncalibrated/raw'):
        compute_brier_score([1, 0], [150.0, 12.0], is_calibrated_probability=False)
    assert compute_brier_score([1, 0], [0.8, 0.2], is_calibrated_probability=True)['brier_score'] == pytest.approx(0.04)

    # 3. Hand-computed AP and impossible cases
    # Scores [0.9(1), 0.7(0), 0.5(1)] -> ranks 1 (prec 1/1), 3 (prec 2/3) -> AP = (1 + 2/3)/2 = 5/6
    ap_res = compute_window_ranking_ap([1, 0, 1], [0.9, 0.7, 0.5])
    assert ap_res['average_precision'] == pytest.approx(5.0 / 6.0, abs=1e-5)
    assert compute_window_ranking_ap([0, 0], [0.5, 0.4])['status'] == 'IMPOSSIBLE_NO_POSITIVES'
    assert compute_window_ranking_ap([1, 1], [0.5, 0.4])['status'] == 'IMPOSSIBLE_ALL_POSITIVES'

    # 4. 1-to-1 matching with early/late, duplicate events, and unknown-context FP exclusion
    events = [
        {'match_id': 'm1', 'period': 1, 'team_id': 'home', 'onset_start_s': 10.0, 'onset_end_s': 10.0},
        {'match_id': 'm1', 'period': 1, 'team_id': 'home', 'onset_start_s': 10.0, 'onset_end_s': 10.0},  # duplicate
        {'match_id': 'm1', 'period': 1, 'team_id': 'home', 'onset_start_s': 50.0, 'onset_end_s': 50.0},  # missed
    ]
    alerts = [
        {'match_id': 'm1', 'period': 1, 'team_id': 'home', 'alert_time_s': 8.5, 'context_status': 'active'},    # lead -1.5s
        {'match_id': 'm1', 'period': 1, 'team_id': 'home', 'alert_time_s': 25.0, 'context_status': 'active'},   # FP active
        {'match_id': 'm1', 'period': 1, 'team_id': 'home', 'alert_time_s': 35.0, 'context_status': 'context_unknown'},  # excluded FP
    ]
    m_res = match_events_to_alerts_one_to_one(events, alerts, tolerance_s=2.0)
    assert m_res['tp'] == 1
    assert m_res['fn'] == 1
    assert m_res['fp_known_active'] == 1
    assert m_res['fp_excluded_unknown_context'] == 1
    assert m_res['precision'] == pytest.approx(0.5)
    assert m_res['recall'] == pytest.approx(0.5)
    assert m_res['median_lead_lag_s'] == pytest.approx(-1.5)

    # 5. Verify existing 24 pilot_tasks_v0_1.jsonl remain blind and unlabelled
    pilot_p = Path('v2/experiments/reports/v2_002a/pilot_tasks_v0_1.jsonl')
    if pilot_p.exists():
        lines = [json.loads(ln) for ln in pilot_p.read_text(encoding='utf-8').splitlines() if ln.strip()]
        assert len(lines) == 24
        assert all(t['label_status'] == 'UNLABELLED' for t in lines)
        assert all('b0_random_priority' not in t and 'b1_hull_pos_expansion_m2' not in t for t in lines)
