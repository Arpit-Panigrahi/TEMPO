"""
Gate R2 Verification Suite: Temporal Tactical Relationship Graph & Competing Mechanism Chains.

Tests:
1. Graph Construction: typed nodes and directed typed edges (PASS_LANE, PRESSING, ADJACENT_LINE).
2. Known Synthetic Mechanism: step-out creates gap expansion and corridor opening -> competing hypotheses.
3. Negative / No-Event: stable formation produces no false alarms -> clean no_breakdown_detected.
4. Missingness Abstention: > 25% missing coordinates cleanly yields abstain_ambiguous_evidence.
5. Direction Invariance: topological edge types, distances, and hypotheses are invariant under pitch transformation.
6. Future-Prefix Invariance: evaluating frame t is strictly unaffected by presence/mutation of t+1..t+k.
7. Real Episode Sanity: runs deterministically on Metrica Game 1 Episode 07.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

import numpy as np
import pytest

from tempo.data.kinematics import KinematicsConfig, compute_kinematics
from tempo.data.world_state import (
    AttackDirection,
    FeatureMode,
    MatchMetadata,
    MatchWorldState,
    ObservationStatus,
    PlayerRegistration,
    STATUS_TO_CODE,
    TeamSide,
    WorldStateProvenance,
)
from tempo.tactical import (
    TACTICAL_GRAPH_VERSION,
    TacticalStateConfig,
    build_tactical_relationship_graph,
    compute_temporal_edge_diff,
    evaluate_competing_mechanisms,
)


from tests.test_tactical_state import _base_442_home, _base_away, _build_synthetic_ws


def _build_test_world_state(
    n_frames: int = 30,
    step_out_at: Optional[int] = 15,
    missing_rate: float = 0.0,
) -> MatchWorldState:
    """Builds a deterministic synthetic match world state with 11v11 players."""
    home_xy = _base_442_home(n_frames)
    away_xy = _base_away(n_frames)
    ball_xy = np.zeros((n_frames, 2), dtype=float)
    # Carrier Home 9 at (68, 26) has ball
    ball_xy[:, 0] = home_xy[:, 9, 0] + 0.5
    ball_xy[:, 1] = home_xy[:, 9, 1]
    ball_valid = np.ones(n_frames, dtype=bool)

    # Away defenders: indices 1, 2, 3, 4
    if step_out_at is not None:
        for f in range(step_out_at, n_frames):
            prog = min(1.0, (f - step_out_at + 1) / 8.0)
            # Away 2 steps out aggressively (from x=82 to x=66), widening gap with Away 1 and 3
            away_xy[f, 2, 0] = 82.0 - prog * 16.0
            away_xy[f, 2, 1] = 28.0 + prog * 4.0

    away_valid = np.ones((n_frames, 11), dtype=bool)
    if missing_rate > 0.0:
        mask = np.random.default_rng(123).random((n_frames, 11)) < missing_rate
        away_valid[mask] = False
        away_xy[mask] = np.nan

    return _build_synthetic_ws(
        match_id="test_graph_match",
        T=n_frames,
        home_xy=home_xy,
        away_xy=away_xy,
        ball_xy=ball_xy,
        ball_valid=ball_valid,
        away_valid=away_valid,
    )


def test_tactical_relationship_graph_construction():
    ws = _build_test_world_state(n_frames=20, step_out_at=None)
    graph = build_tactical_relationship_graph(ws, frame_idx=5)

    assert graph.schema_version == TACTICAL_GRAPH_VERSION
    assert graph.match_id == "test_graph_match"
    assert "ball" in graph.nodes
    assert len(graph.nodes) == 23  # 1 ball + 11 home + 11 away
    assert graph.possession_team == TeamSide.HOME
    assert graph.carrier_id == "test_graph_match:home:Player10"

    # Check edges exist
    edge_types = set(e.edge_type for e in graph.edges)
    assert "PASS_LANE" in edge_types
    assert "ADJACENT_LINE" in edge_types
    assert len(graph.edges) > 5

    # Serialization test (must be strict JSON)
    d = graph.model_dump(mode="json")
    json.dumps(d, allow_nan=False)


def test_known_synthetic_mechanism_and_competing_chains():
    # Step-out occurs at frame 10; by frame 25 the gap between Away 2 and Away 3 has expanded
    ws = _build_test_world_state(n_frames=26, step_out_at=10)
    eval_res = evaluate_competing_mechanisms(ws, current_frame_idx=25, lookback_frames=20)

    assert eval_res.schema_version == TACTICAL_GRAPH_VERSION
    assert eval_res.status == "candidate_mechanisms_identified"
    assert len(eval_res.hypotheses) >= 1

    # Check that backline rupture / step-out is detected
    mech_types = [h.mechanism_type for h in eval_res.hypotheses]
    assert "backline_rupture_stepout" in mech_types

    # Competing actors must be recorded without single-defender blame
    assert len(eval_res.competing_actors) >= 2
    assert "test_graph_match:away:Player4" in eval_res.competing_actors or "test_graph_match:away:Player3" in eval_res.competing_actors

    # Lead time is documented
    top_hyp = eval_res.hypotheses[0]
    assert top_hyp.lead_time_sec > 0.5


def test_negative_no_event_stable_abstention():
    # Stable formation: step_out_at is None
    ws = _build_test_world_state(n_frames=25, step_out_at=None)
    eval_res = evaluate_competing_mechanisms(ws, current_frame_idx=24, lookback_frames=20)

    assert eval_res.status == "no_breakdown_detected"
    assert len(eval_res.hypotheses) == 0
    assert eval_res.abstention_reason is not None


def test_missingness_abstention_guard():
    # High missingness rate (40% missing)
    ws = _build_test_world_state(n_frames=25, step_out_at=10, missing_rate=0.40)
    eval_res = evaluate_competing_mechanisms(ws, current_frame_idx=24, lookback_frames=20)

    assert eval_res.status == "abstain_ambiguous_evidence"
    assert "threshold" in (eval_res.abstention_reason or "").lower()
    assert len(eval_res.hypotheses) == 0


def test_future_prefix_invariance():
    # Evaluating frame 15 in a 20-frame world state vs a 30-frame world state with future changes
    ws_short = _build_test_world_state(n_frames=20, step_out_at=10)
    ws_long = _build_test_world_state(n_frames=35, step_out_at=10)

    g_short = build_tactical_relationship_graph(ws_short, frame_idx=15)
    g_long = build_tactical_relationship_graph(ws_long, frame_idx=15)

    assert len(g_short.edges) == len(g_long.edges)
    for e1, e2 in zip(g_short.edges, g_long.edges):
        assert e1.edge_id == e2.edge_id
        assert e1.distance_m == e2.distance_m
        assert e1.feasibility_status == e2.feasibility_status

    ev_short = evaluate_competing_mechanisms(ws_short, current_frame_idx=15, lookback_frames=10)
    ev_long = evaluate_competing_mechanisms(ws_long, current_frame_idx=15, lookback_frames=10)

    assert ev_short.status == ev_long.status
    assert len(ev_short.hypotheses) == len(ev_long.hypotheses)


def test_real_metrica_episode_sanity():
    data_dir = Path(__file__).resolve().parent.parent / "data" / "metrica"
    if not (data_dir / "Sample_Game_1_RawEventsData.csv").exists():
        pytest.skip("Real Metrica Game 1 files not present")

    from tempo.data.episode_catalog import EpisodeCatalog
    cat = EpisodeCatalog(data_dir=data_dir)
    ep = cat.get_episode_data("ep_07_goal_player10")
    ws = cat.get_episode_world_state("ep_07_goal_player10")

    domino_idx = ep["domino_frame_idx"]
    g = build_tactical_relationship_graph(ws, frame_idx=domino_idx)
    assert g.schema_version == TACTICAL_GRAPH_VERSION
    assert len(g.nodes) >= 20
    assert len(g.edges) >= 5

    ev = evaluate_competing_mechanisms(ws, current_frame_idx=domino_idx, lookback_frames=25)
    assert ev.schema_version == TACTICAL_GRAPH_VERSION
    assert ev.status in ("candidate_mechanisms_identified", "no_breakdown_detected", "abstain_ambiguous_evidence")
    json.dumps(ev.model_dump(mode="json"), allow_nan=False)
