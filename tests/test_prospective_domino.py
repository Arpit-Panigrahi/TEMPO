"""
Phase 05 Verification Suite: Prospective Domino Detection & Mechanism Hypotheses (Gates D1–D5).

Tests:
- D1: Causal FeatureMode guard & strict prefix invariance (zero future/shot leakage).
- D2: Stable negative stream abstention (zero candidates), missing-ball abstention, and
      multiple disjoint candidate episodes cleanly detected without forced root blame.
- D3: Ranked transparent mechanism hypotheses & scoped IDs without causal overclaim.
- D4: Match split & window overlap guards + evaluation protocol (synthetic verification
      metrics vs explicit unavailable status when independent empirical labels are absent).
- D5: Real Metrica Game 1 `/api/prospective_domino/{id}` routes, threshold & feature-mode
      sensitivity, legacy retrospective compatibility, and error paths.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import numpy as np
import pytest
from fastapi.testclient import TestClient

from tempo.causal.domino_eval import (
    MatchSplitLeakageError,
    evaluate_prospective_detection,
    validate_match_splits,
    validate_non_overlapping_windows,
)
from tempo.causal.prospective_domino import (
    PROSPECTIVE_DOMINO_VERSION,
    ProspectiveDominoConfig,
    ProspectiveDominoDetector,
)
from tempo.data.world_state import EventReference, FeatureMode, TeamSide
from tempo.tactical import TacticalStateEngine
from test_tactical_state import _base_442_home, _base_away, _build_synthetic_ws


def _compact_defense_vs_home_attack(T: int) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    """Builds a steady compact Away 4-4-2 defending against Home L->R around midfield."""
    home_xy = _base_442_home(T)
    away_xy = _base_away(T)
    # Keep Away compact and pressed tightly near ball at (46, 28)
    away_xy[:, 9] = [46.8, 28.0]  # close presser (<1.0m from ball)
    ball_xy = np.tile([46.0, 28.0], (T, 1))
    # Ensure Home Player 7 holds clear closer distance ([45.6, 28.0]) than Away presser ([48.2, 28.0])
    home_xy[:, 6] = [45.6, 28.0]
    away_xy[:, 9] = [48.2, 28.0]  # dist = 2.2m vs 0.4m -> clear Home possession with close pressure
    ball_valid = np.ones(T, dtype=bool)
    return home_xy, away_xy, ball_xy, ball_valid


def test_prospective_domino_mode_guard_and_strict_prefix_invariance():
    T = 40
    home_xy_a, away_xy_a, ball_xy_a, ball_val = _compact_defense_vs_home_attack(T)
    home_xy_b, away_xy_b, ball_xy_b = home_xy_a.copy(), away_xy_a.copy(), ball_xy_a.copy()

    # Mutate future >= 20 into sudden breakdown + out-of-play
    away_xy_b[20:, 1:5] = [[96.0, 4.0], [96.0, 20.0], [96.0, 48.0], [96.0, 64.0]]
    away_xy_b[20:, 9] = [80.0, 60.0]
    ball_xy_b[20:] = [90.0, 34.0]

    ws_retro = _build_synthetic_ws(
        match_id="retro_chk", T=T, home_xy=home_xy_a, away_xy=away_xy_a,
        ball_xy=ball_xy_a, ball_valid=ball_val, feature_mode=FeatureMode.RETROSPECTIVE_CENTERED,
    )
    tl_retro = TacticalStateEngine().evaluate_world_state(ws_retro)
    det = ProspectiveDominoDetector()
    with pytest.raises(ValueError, match="PAST_ONLY_CAUSAL"):
        det.detect(tl_retro)

    ws_a = _build_synthetic_ws(match_id="p_a", T=T, home_xy=home_xy_a, away_xy=away_xy_a, ball_xy=ball_xy_a, ball_valid=ball_val)
    ws_b = _build_synthetic_ws(match_id="p_b", T=T, home_xy=home_xy_b, away_xy=away_xy_b, ball_xy=ball_xy_b, ball_valid=ball_val)

    ev_shot = EventReference(
        match_id="p_b", event_index=0, team=TeamSide.HOME, event_type="SHOT",
        subtype="ON TARGET-GOAL", period=1, start_frame_id=125, start_time_sec=25.0 / 25.0,
    )
    tl_a = TacticalStateEngine().evaluate_world_state(ws_a)
    tl_b = TacticalStateEngine().evaluate_world_state(ws_b, events=[ev_shot])

    r_a = det.detect(tl_a)
    r_b = det.detect(tl_b)
    assert r_a.schema_version == PROSPECTIVE_DOMINO_VERSION
    assert r_a.no_future_leakage_guaranteed is True
    for i in range(20):
        assert r_a.frame_signals[i] == r_b.frame_signals[i]


def test_prospective_positive_negative_zero_candidate_abstention_and_missing_ball():
    # 1. Negative steady possession: compact block & tight pressing -> zero candidates abstained
    T_neg = 45
    h_neg, a_neg, b_neg, bv_neg = _compact_defense_vs_home_attack(T_neg)
    # Keep defenders ultra-compact around midfield so raw risk stays well below 0.56
    a_neg[:, 1:5] = [[60.0, 22.0], [60.0, 28.0], [60.0, 34.0], [60.0, 40.0]]
    a_neg[:, 5:9] = [[54.0, 22.0], [54.0, 28.0], [54.0, 34.0], [54.0, 40.0]]
    a_neg[:, 10] = [50.0, 32.0]
    a_neg[:, 0] = [66.0, 34.0]
    ws_neg = _build_synthetic_ws(match_id="neg_steady", T=T_neg, home_xy=h_neg, away_xy=a_neg, ball_xy=b_neg, ball_valid=bv_neg)
    tl_neg = TacticalStateEngine().evaluate_world_state(ws_neg)
    res_neg = ProspectiveDominoDetector().detect(tl_neg)
    assert res_neg.status == "no_candidate_abstained"
    assert res_neg.candidates == ()

    # 2. Missing ball -> abstains cleanly
    ws_miss = _build_synthetic_ws(
        match_id="miss_ball", T=20, home_xy=h_neg[:20], away_xy=a_neg[:20],
        ball_xy=np.full((20, 2), np.nan), ball_valid=np.zeros(20, dtype=bool),
    )
    res_miss = ProspectiveDominoDetector().detect(TacticalStateEngine().evaluate_world_state(ws_miss))
    assert res_miss.status == "insufficient_valid_frames"
    assert res_miss.candidates == ()

    # 3. Positive two-peak stream separated by calm recovery -> two disjoint candidates
    T_pos = 90
    h_pos, a_pos, b_pos, bv_pos = _compact_defense_vs_home_attack(T_pos)
    # Compact baseline for warmup (frames 0..14) and recovery (frames 35..54)
    for seg in (slice(0, 15), slice(35, 55)):
        a_pos[seg, 1:5] = [[60.0, 22.0], [60.0, 28.0], [60.0, 34.0], [60.0, 40.0]]
        a_pos[seg, 5:9] = [[54.0, 22.0], [54.0, 28.0], [54.0, 34.0], [54.0, 40.0]]
        a_pos[seg, 10] = [50.0, 32.0]
        a_pos[seg, 0] = [66.0, 34.0]

    # Breakdown 1 (15..30) & Breakdown 2 (55..75): wide split + loss of press + home overload near ball
    for bd in (slice(15, 31), slice(55, 76)):
        h_pos[bd, 7:11] = [[48.0, 24.0], [52.0, 28.0], [72.0, 30.0], [75.0, 34.0]]
        a_pos[bd, 1:5] = [[96.0, 4.0], [92.0, 14.0], [68.0, 56.0], [65.0, 64.0]]
        a_pos[bd, 5:11] = [[62.0, 8.0], [62.0, 58.0], [60.0, 12.0], [60.0, 56.0], [60.0, 20.0], [62.0, 48.0]]
        b_pos[bd] = [46.0, 28.0]  # Home_7 at [45.6, 28] retains possession clearly while defenders split!

    ws_pos = _build_synthetic_ws(match_id="pos_multi", T=T_pos, home_xy=h_pos, away_xy=a_pos, ball_xy=b_pos, ball_valid=bv_pos)
    tl_pos = TacticalStateEngine().evaluate_world_state(ws_pos)
    res_pos = ProspectiveDominoDetector(
        ProspectiveDominoConfig(onset_threshold=0.52, release_threshold=0.40)
    ).detect(tl_pos)
    assert res_pos.status == "candidates_detected"
    assert len(res_pos.candidates) >= 2
    assert res_pos.candidates[0].end_frame_idx < res_pos.candidates[1].onset_frame_idx
    assert res_pos.candidates[0].peak_score >= res_pos.candidates[0].onset_score
    json.loads(res_pos.to_json_string())


def test_ranked_mechanism_hypotheses_and_stable_ids():
    T = 40
    h, a, b, bv = _compact_defense_vs_home_attack(T)
    for seg in (slice(0, 15),):
        a[seg, 1:5] = [[60.0, 22.0], [60.0, 28.0], [60.0, 34.0], [60.0, 40.0]]
        a[seg, 5:9] = [[54.0, 22.0], [54.0, 28.0], [54.0, 34.0], [54.0, 40.0]]
        a[seg, 10] = [50.0, 32.0]
        a[seg, 0] = [66.0, 34.0]
    a[15:, 1:5] = [[95.0, 3.0], [92.0, 18.0], [66.0, 52.0], [62.0, 64.0]]
    a[15:, 5:11] = [[62.0, 6.0], [62.0, 60.0], [60.0, 12.0], [60.0, 56.0], [60.0, 20.0], [62.0, 48.0]]
    h[15:, 7:11] = [[48.0, 24.0], [52.0, 28.0], [74.0, 30.0], [78.0, 34.0]]

    ws = _build_synthetic_ws(match_id="mech_chk", T=T, home_xy=h, away_xy=a, ball_xy=b, ball_valid=bv)
    res = ProspectiveDominoDetector(ProspectiveDominoConfig(onset_threshold=0.52)).detect(
        TacticalStateEngine().evaluate_world_state(ws)
    )
    assert len(res.candidates) >= 1
    cand = res.candidates[0]
    assert len(cand.hypotheses) == 4
    scores = [hyp.evidence_score for hyp in cand.hypotheses]
    assert scores == sorted(scores, reverse=True)
    assert all(hyp.claim_scope == "mechanism_hypothesis_evidenced_not_causal_proof" for hyp in cand.hypotheses)
    assert any(
        pid.startswith("mech_chk:")
        for hyp in cand.hypotheses
        for pid in hyp.involved_player_ids
    )


def test_evaluation_protocol_split_leakage_and_missing_empirical_labels():
    validate_match_splits({"train": ["m1", "m2"], "val": ["m3"], "test": ["m4"]})
    with pytest.raises(MatchSplitLeakageError):
        validate_match_splits({"train": ["m1", "m2"], "test": ["m2", "m3"]})

    validate_non_overlapping_windows([("m1", 1, 10, 50), ("m1", 1, 51, 100)])
    with pytest.raises(MatchSplitLeakageError):
        validate_non_overlapping_windows([("m1", 1, 10, 60), ("m1", 1, 50, 100)])

    T = 40
    h, a, b, bv = _compact_defense_vs_home_attack(T)
    for seg in (slice(0, 15),):
        a[seg, 1:5] = [[60.0, 22.0], [60.0, 28.0], [60.0, 34.0], [60.0, 40.0]]
        a[seg, 5:9] = [[54.0, 22.0], [54.0, 28.0], [54.0, 34.0], [54.0, 40.0]]
        a[seg, 10] = [50.0, 32.0]
        a[seg, 0] = [66.0, 34.0]
    a[15:, 1:5] = [[95.0, 3.0], [92.0, 18.0], [66.0, 52.0], [62.0, 64.0]]
    a[15:, 5:11] = [[62.0, 6.0], [62.0, 60.0], [60.0, 12.0], [60.0, 56.0], [60.0, 20.0], [62.0, 48.0]]
    h[15:, 7:11] = [[48.0, 24.0], [52.0, 28.0], [74.0, 30.0], [78.0, 34.0]]
    ws = _build_synthetic_ws(match_id="eval_chk", T=T, home_xy=h, away_xy=a, ball_xy=b, ball_valid=bv)
    res = ProspectiveDominoDetector(ProspectiveDominoConfig(onset_threshold=0.52)).detect(
        TacticalStateEngine().evaluate_world_state(ws)
    )
    onset_t = res.candidates[0].onset_time_sec

    rep_synth = evaluate_prospective_detection(
        candidates=res.candidates,
        target_events_period_time=[(1, onset_t + 1.5)],
        evaluated_duration_sec=900.0,
        min_lead_sec=0.2,
        max_lead_sec=5.0,
        is_synthetic_benchmark=True,
        has_independent_labels=False,
    )
    assert rep_synth.empirical_validation_status == "measured_synthetic_unit_only"
    assert rep_synth.true_positives == 1 and rep_synth.precision == 1.0 and rep_synth.recall == 1.0

    rep_emp_missing = evaluate_prospective_detection(
        candidates=res.candidates,
        target_events_period_time=[(1, onset_t + 1.5)],
        evaluated_duration_sec=900.0,
        is_synthetic_benchmark=False,
        has_independent_labels=False,
    )
    assert rep_emp_missing.empirical_validation_status == "unavailable_insufficient_independent_labels"
    assert rep_emp_missing.precision is None and rep_emp_missing.recall is None and rep_emp_missing.false_alerts_per_90 is None


def test_real_metrica_prospective_vs_retrospective_and_api():
    metrica_dir = Path(__file__).resolve().parent.parent / "data" / "metrica"
    if not (metrica_dir / "Sample_Game_1_RawEventsData.csv").exists():
        pytest.skip("Real Metrica Game 1 files not present")

    from app.server import app
    client = TestClient(app)

    # Check Episode 05 & Episode 07 cleanly
    for ep_id in ("ep_05_shot_player8", "ep_07_goal_player10"):
        r_ep = client.get(f"/api/episode/{ep_id}")
        assert r_ep.status_code == 200
        ep_data = r_ep.json()
        assert ep_data["prospective_domino_contract"]["schema_version"] == PROSPECTIVE_DOMINO_VERSION

        r_pr = client.get(f"/api/prospective_domino/{ep_id}")
        assert r_pr.status_code == 200
        pr = r_pr.json()
        json.dumps(pr, allow_nan=False)
        assert pr["detection_mode"] == "prospective_event_agnostic_causal"
        assert pr["feature_mode"] == "past_only_causal"
        assert pr["no_future_leakage_guaranteed"] is True
        assert pr["evaluation_report"]["empirical_validation_status"] == "unavailable_insufficient_independent_labels"
        assert pr["legacy_retrospective_baseline"]["domino_source_frame_id"] == ep_data["domino_source_frame_id"]
        assert len(pr["threshold_sensitivity"]) == 3

    assert client.get("/api/prospective_domino/nonexistent_ep").status_code == 404
    assert client.get("/api/prospective_domino/ep_07_goal_player10?onset_threshold=1.5").status_code == 400
    assert client.get("/api/prospective_domino/ep_07_goal_player10?feature_mode=none").status_code == 400
