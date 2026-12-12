"""
TEMPO Tactical Relationship Graph & Competing Mechanism Chains (Gate R2).

Constructs compact, versioned temporal tactical graphs using canonical world state
and spatial primitives, featuring:
- Typed nodes (ball, carrier, presser, cover, pass option, teammate, opponent)
- Directed typed edges (PASS_LANE, PRESSING, ADJACENT_LINE, COVER_LINE)
- Explicit timestamps, distances, arrival times, lane margins, and uncertainty masks
- Past-only edge change analysis (gap expansion, corridor opening, compensatory shift)
- Multi-hypothesis competing mechanism evaluation rather than forced single-defender blame
- Clean abstention when evidence is ambiguous or coordinates are missing
"""

from __future__ import annotations

import math
from typing import Any, Dict, List, Literal, Optional, Sequence, Tuple
import numpy as np
from pydantic import BaseModel, ConfigDict, Field

from tempo.data.world_state import AttackDirection, FeatureMode, MatchWorldState, TeamSide
from tempo.tactical.state_contract import TacticalStateConfig


TACTICAL_GRAPH_VERSION = "2.0.0"

NodeType = Literal[
    "ball",
    "ball_carrier",
    "presser",
    "cover_defender",
    "passing_option",
    "teammate",
    "opponent",
]

EdgeType = Literal[
    "PASS_LANE",
    "PRESSING",
    "ADJACENT_LINE",
    "COVER_LINE",
]

FeasibilityStatus = Literal[
    "feasible",
    "contested",
    "blocked",
    "active",
    "broken",
    "unavailable",
]

MechanismType = Literal[
    "backline_rupture_stepout",
    "passing_corridor_concession",
    "press_breakdown",
    "compensatory_cover_delay",
    "no_identifiable_breakdown",
    "abstain_ambiguous_evidence",
]


class TacticalNode(BaseModel):
    """Typed node in the tactical relationship graph."""
    model_config = ConfigDict(frozen=True)

    node_id: str
    node_type: NodeType
    team: Optional[TeamSide] = None
    jersey_number: Optional[str] = None
    xy_m: Optional[Tuple[float, float]] = None
    vx_vy_mps: Optional[Tuple[float, float]] = None
    is_valid: bool = True
    uncertainty_mask: bool = False


class TacticalEdge(BaseModel):
    """Directed, typed edge encoding spatial and tactical interactions between nodes."""
    model_config = ConfigDict(frozen=True)

    edge_id: str
    source_node_id: str
    target_node_id: str
    edge_type: EdgeType
    timestamp_sec: float
    distance_m: Optional[float] = None
    arrival_time_sec: Optional[float] = None
    closure_velocity_mps: Optional[float] = None
    lane_margin_sec: Optional[float] = None
    feasibility_status: FeasibilityStatus = "active"
    uncertainty_mask: bool = False
    weight: float = 1.0


class TacticalRelationshipGraph(BaseModel):
    """Snapshot graph representation of physical and tactical interactions at frame t."""
    model_config = ConfigDict(frozen=True)

    schema_version: str = TACTICAL_GRAPH_VERSION
    match_id: str
    period: int
    frame_id: int
    timestamp_sec: float
    possession_team: Optional[TeamSide] = None
    carrier_id: Optional[str] = None
    nodes: Dict[str, TacticalNode]
    edges: List[TacticalEdge]
    edge_summary: Dict[str, int]


class TemporalTacticalEdgeDiff(BaseModel):
    """Past-only edge change measurements between t - delta and t."""
    model_config = ConfigDict(frozen=True)

    from_frame_id: int
    to_frame_id: int
    window_duration_sec: float
    gap_expansions: List[Dict[str, Any]]
    corridor_openings: List[Dict[str, Any]]
    pressure_breakdowns: List[Dict[str, Any]]
    compensatory_shifts: List[Dict[str, Any]]
    uncertainty_rate: float


class MechanismHypothesis(BaseModel):
    """Candidate explanation for a defensive vulnerability with supporting graph evidence."""
    model_config = ConfigDict(frozen=True)

    mechanism_id: str
    mechanism_type: MechanismType
    primary_actors: List[str]
    confidence_score: float = Field(..., ge=0.0, le=1.0)
    supporting_edge_ids: List[str]
    lead_time_sec: float
    description: str


class TacticalMechanismEvaluation(BaseModel):
    """Multi-hypothesis evaluation comparing competing explanations without forced blame."""
    model_config = ConfigDict(frozen=True)

    schema_version: str = TACTICAL_GRAPH_VERSION
    match_id: str
    period: int
    frame_id: int
    timestamp_sec: float
    possession_team: Optional[TeamSide]
    status: Literal["candidate_mechanisms_identified", "no_breakdown_detected", "abstain_ambiguous_evidence"]
    abstention_reason: Optional[str] = None
    hypotheses: List[MechanismHypothesis]
    competing_actors: List[str]
    graph_summary: Dict[str, int]


def _dist(p1: Tuple[float, float], p2: Tuple[float, float]) -> float:
    return math.hypot(p1[0] - p2[0], p1[1] - p2[1])


def build_tactical_relationship_graph(
    world_state: MatchWorldState,
    frame_idx: int,
    config: Optional[TacticalStateConfig] = None,
) -> TacticalRelationshipGraph:
    """
    Builds a directed, typed tactical relationship graph for a single frame.
    All computations are strictly past-only and deterministic.
    """
    cfg = config or TacticalStateConfig()
    meta = world_state.metadata
    match_id = meta.match_id
    period = int(world_state.periods[frame_idx])
    source_frame_id = int(world_state.source_frame_ids[frame_idx])
    time_sec = float(world_state.source_timestamps_sec[frame_idx])

    nodes: Dict[str, TacticalNode] = {}
    edges: List[TacticalEdge] = []

    # 1. Ball Node
    b_val = bool(world_state.ball_xy_valid[frame_idx])
    b_xy = (float(world_state.ball_xy_m[frame_idx, 0]), float(world_state.ball_xy_m[frame_idx, 1])) if b_val else None
    b_v = (
        (float(world_state.ball_vel_mps[frame_idx, 0]), float(world_state.ball_vel_mps[frame_idx, 1]))
        if b_val and world_state.ball_vel_mps is not None
        else (0.0, 0.0)
    )
    nodes["ball"] = TacticalNode(
        node_id="ball",
        node_type="ball",
        team=None,
        jersey_number=None,
        xy_m=b_xy,
        vx_vy_mps=b_v,
        is_valid=b_val,
        uncertainty_mask=not b_val,
    )

    # 2. Player Nodes (Home and Away)
    home_roster = {p.roster_index: p for p in meta.home_roster}
    away_roster = {p.roster_index: p for p in meta.away_roster}

    home_players: List[Tuple[str, Tuple[float, float], Tuple[float, float]]] = []
    away_players: List[Tuple[str, Tuple[float, float], Tuple[float, float]]] = []

    for r_idx, reg in home_roster.items():
        v = bool(world_state.home_xy_valid[frame_idx, r_idx])
        xy = (float(world_state.home_xy_m[frame_idx, r_idx, 0]), float(world_state.home_xy_m[frame_idx, r_idx, 1])) if v else None
        vel = (
            (float(world_state.home_vel_mps[frame_idx, r_idx, 0]), float(world_state.home_vel_mps[frame_idx, r_idx, 1]))
            if v and world_state.home_vel_mps is not None
            else (0.0, 0.0)
        )
        nodes[reg.player_id] = TacticalNode(
            node_id=reg.player_id,
            node_type="teammate",
            team=TeamSide.HOME,
            jersey_number=reg.shirt_number,
            xy_m=xy,
            vx_vy_mps=vel,
            is_valid=v,
            uncertainty_mask=not v,
        )
        if v and xy is not None and vel is not None:
            home_players.append((reg.player_id, xy, vel))

    for r_idx, reg in away_roster.items():
        v = bool(world_state.away_xy_valid[frame_idx, r_idx])
        xy = (float(world_state.away_xy_m[frame_idx, r_idx, 0]), float(world_state.away_xy_m[frame_idx, r_idx, 1])) if v else None
        vel = (
            (float(world_state.away_vel_mps[frame_idx, r_idx, 0]), float(world_state.away_vel_mps[frame_idx, r_idx, 1]))
            if v and world_state.away_vel_mps is not None
            else (0.0, 0.0)
        )
        nodes[reg.player_id] = TacticalNode(
            node_id=reg.player_id,
            node_type="teammate",
            team=TeamSide.AWAY,
            jersey_number=reg.shirt_number,
            xy_m=xy,
            vx_vy_mps=vel,
            is_valid=v,
            uncertainty_mask=not v,
        )
        if v and xy is not None and vel is not None:
            away_players.append((reg.player_id, xy, vel))

    # 3. Determine Carrier and Possession
    carrier_id: Optional[str] = None
    poss_team: Optional[TeamSide] = None
    min_b_dist = float("inf")

    if b_val and b_xy is not None:
        for p_id, p_xy, _ in home_players + away_players:
            d = _dist(p_xy, b_xy)
            if d < min_b_dist:
                min_b_dist = d
                carrier_id = p_id

        if min_b_dist <= cfg.control_radius_m and carrier_id is not None:
            carrier_node = nodes[carrier_id]
            poss_team = carrier_node.team
            nodes[carrier_id] = carrier_node.model_copy(update={"node_type": "ball_carrier"})

    defending_team = (
        TeamSide.AWAY if poss_team == TeamSide.HOME else (TeamSide.HOME if poss_team == TeamSide.AWAY else None)
    )
    attacking_players = home_players if poss_team == TeamSide.HOME else (away_players if poss_team == TeamSide.AWAY else [])
    defending_players = away_players if poss_team == TeamSide.HOME else (home_players if poss_team == TeamSide.AWAY else [])

    # 4. Construct Directed Typed Edges
    # Edge A: PRESSING (defenders -> carrier or ball)
    target_pos = b_xy if b_xy is not None else None
    if carrier_id is not None and nodes[carrier_id].xy_m is not None:
        target_pos = nodes[carrier_id].xy_m

    if target_pos is not None:
        for def_id, d_xy, d_vel in defending_players:
            dist_to_target = _dist(d_xy, target_pos)
            if dist_to_target <= cfg.press_distance_m * 2.0:
                # Radial closure velocity
                dx = target_pos[0] - d_xy[0]
                dy = target_pos[1] - d_xy[1]
                v_rad = (d_vel[0] * dx + d_vel[1] * dy) / max(0.01, dist_to_target)
                eff_speed = max(0.5, v_rad)
                arr_time = dist_to_target / eff_speed
                status: FeasibilityStatus = "active" if dist_to_target <= cfg.press_distance_m else "contested"

                edges.append(TacticalEdge(
                    edge_id=f"press_{def_id}_{carrier_id or 'ball'}",
                    source_node_id=def_id,
                    target_node_id=carrier_id or "ball",
                    edge_type="PRESSING",
                    timestamp_sec=time_sec,
                    distance_m=round(dist_to_target, 2),
                    arrival_time_sec=round(arr_time, 2),
                    closure_velocity_mps=round(v_rad, 2),
                    lane_margin_sec=None,
                    feasibility_status=status,
                    uncertainty_mask=False,
                    weight=round(max(0.1, 1.0 - (dist_to_target / (cfg.press_distance_m * 2.0))), 3),
                ))

    # Edge B: PASS_LANE (carrier -> teammates)
    if carrier_id is not None and nodes[carrier_id].xy_m is not None:
        c_xy = nodes[carrier_id].xy_m
        for att_id, a_xy, _ in attacking_players:
            if att_id == carrier_id:
                continue
            pass_dist = _dist(c_xy, a_xy)
            if pass_dist < 4.0:
                continue
            ball_travel_sec = pass_dist / max(1.0, cfg.pass_speed_mps)

            # Check cover shadow / interception margin by any defender
            min_margin = float("inf")
            is_blocked = False
            for _, d_xy, _ in defending_players:
                # Distance of defender to pass segment
                # Project d_xy onto line segment [c_xy, a_xy]
                line_vec = (a_xy[0] - c_xy[0], a_xy[1] - c_xy[1])
                line_len_sq = line_vec[0] ** 2 + line_vec[1] ** 2
                if line_len_sq > 0:
                    t_proj = max(0.0, min(1.0, ((d_xy[0] - c_xy[0]) * line_vec[0] + (d_xy[1] - c_xy[1]) * line_vec[1]) / line_len_sq))
                    closest_pt = (c_xy[0] + t_proj * line_vec[0], c_xy[1] + t_proj * line_vec[1])
                    d_to_segment = _dist(d_xy, closest_pt)
                    t_intercept = d_to_segment / max(0.5, cfg.max_speed_mps)
                    t_ball_reach = t_proj * ball_travel_sec
                    margin = t_intercept - t_ball_reach
                    if margin < min_margin:
                        min_margin = margin
                    if d_to_segment < 1.5 and t_proj > 0.1 and t_proj < 0.9:
                        is_blocked = True

            lane_status: FeasibilityStatus = (
                "blocked" if is_blocked or min_margin < 0.0
                else ("contested" if min_margin < 0.3 else "feasible")
            )
            edges.append(TacticalEdge(
                edge_id=f"pass_{carrier_id}_{att_id}",
                source_node_id=carrier_id,
                target_node_id=att_id,
                edge_type="PASS_LANE",
                timestamp_sec=time_sec,
                distance_m=round(pass_dist, 2),
                arrival_time_sec=round(ball_travel_sec, 2),
                closure_velocity_mps=None,
                lane_margin_sec=round(min_margin, 2) if math.isfinite(min_margin) else None,
                feasibility_status=lane_status,
                uncertainty_mask=False,
                weight=1.0 if lane_status == "feasible" else (0.5 if lane_status == "contested" else 0.0),
            ))

    # Edge C: ADJACENT_LINE (between adjacent backline defenders)
    # Order defenders by longitudinal pitch depth (x) relative to own goal
    if len(defending_players) >= 4:
        is_defending_home = (defending_team == TeamSide.HOME)
        # For home defending x=0, deepest has smallest x. For away defending x=105, deepest has largest x.
        sorted_by_depth = sorted(defending_players, key=lambda p: p[1][0], reverse=(not is_defending_home))
        # Exclude goalkeeper (deepest player) and select backline defenders
        outfield_def = sorted_by_depth[1:min(5, len(sorted_by_depth))]
        sorted_by_y = sorted(outfield_def, key=lambda p: p[1][1])

        for i in range(len(sorted_by_y) - 1):
            d1_id, d1_xy, _ = sorted_by_y[i]
            d2_id, d2_xy, _ = sorted_by_y[i + 1]
            gap_dist = _dist(d1_xy, d2_xy)
            depth_delta = abs(d1_xy[0] - d2_xy[0])
            status_adj: FeasibilityStatus = "broken" if gap_dist > 12.0 or depth_delta > 5.0 else "active"

            node_pair = sorted([d1_id, d2_id])
            edges.append(TacticalEdge(
                edge_id=f"adj_{node_pair[0]}_{node_pair[1]}",
                source_node_id=d1_id,
                target_node_id=d2_id,
                edge_type="ADJACENT_LINE",
                timestamp_sec=time_sec,
                distance_m=round(gap_dist, 2),
                arrival_time_sec=None,
                closure_velocity_mps=round(depth_delta, 2),
                lane_margin_sec=None,
                feasibility_status=status_adj,
                uncertainty_mask=False,
                weight=round(gap_dist, 2),
            ))

    # Edge summary count
    summary: Dict[str, int] = {}
    for e in edges:
        summary[e.edge_type] = summary.get(e.edge_type, 0) + 1

    return TacticalRelationshipGraph(
        match_id=match_id,
        period=period,
        frame_id=source_frame_id,
        timestamp_sec=round(time_sec, 3),
        possession_team=poss_team,
        carrier_id=carrier_id,
        nodes=nodes,
        edges=edges,
        edge_summary=summary,
    )


def compute_temporal_edge_diff(
    g_start: TacticalRelationshipGraph,
    g_end: TacticalRelationshipGraph,
) -> TemporalTacticalEdgeDiff:
    """
    Computes past-only edge changes over window [g_start.timestamp_sec, g_end.timestamp_sec].
    Identifies formation gap expansions, passing corridor openings, pressure breakdowns,
    and compensatory defender shifts.
    """
    duration = max(0.01, g_end.timestamp_sec - g_start.timestamp_sec)
    g_start_edges = {e.edge_id: e for e in g_start.edges}
    g_end_edges = {e.edge_id: e for e in g_end.edges}

    gap_expansions: List[Dict[str, Any]] = []
    corridor_openings: List[Dict[str, Any]] = []
    pressure_breakdowns: List[Dict[str, Any]] = []
    compensatory_shifts: List[Dict[str, Any]] = []

    # 1. Compare ADJACENT_LINE edges
    for e_id, e_end in g_end_edges.items():
        if e_end.edge_type == "ADJACENT_LINE":
            e_start = g_start_edges.get(e_id)
            if e_start and e_start.distance_m is not None and e_end.distance_m is not None:
                delta_gap = e_end.distance_m - e_start.distance_m
                if delta_gap >= 2.5 and e_end.distance_m >= 9.0:
                    gap_expansions.append({
                        "edge_id": e_id,
                        "source_node_id": e_end.source_node_id,
                        "target_node_id": e_end.target_node_id,
                        "start_distance_m": e_start.distance_m,
                        "end_distance_m": e_end.distance_m,
                        "delta_gap_m": round(delta_gap, 2),
                    })

    # 2. Compare PASS_LANE edges
    for e_id, e_end in g_end_edges.items():
        if e_end.edge_type == "PASS_LANE":
            e_start = g_start_edges.get(e_id)
            if e_start:
                if e_start.feasibility_status in ("blocked", "contested") and e_end.feasibility_status == "feasible":
                    corridor_openings.append({
                        "edge_id": e_id,
                        "carrier_id": e_end.source_node_id,
                        "receiver_id": e_end.target_node_id,
                        "start_status": e_start.feasibility_status,
                        "end_status": e_end.feasibility_status,
                        "margin_sec": e_end.lane_margin_sec,
                    })

    # 3. Compare PRESSING edges
    for e_id, e_end in g_end_edges.items():
        if e_end.edge_type == "PRESSING":
            e_start = g_start_edges.get(e_id)
            if e_start and e_start.distance_m is not None and e_end.distance_m is not None:
                delta_dist = e_end.distance_m - e_start.distance_m
                if delta_dist > 1.5:
                    pressure_breakdowns.append({
                        "edge_id": e_id,
                        "presser_id": e_end.source_node_id,
                        "target_id": e_end.target_node_id,
                        "start_distance_m": e_start.distance_m,
                        "end_distance_m": e_end.distance_m,
                        "delta_distance_m": round(delta_dist, 2),
                    })

    # 4. Check Compensatory Shifts in Nodes
    for n_id, n_end in g_end.nodes.items():
        n_start = g_start.nodes.get(n_id)
        if n_start and n_start.xy_m is not None and n_end.xy_m is not None and n_end.node_type in ("cover_defender", "teammate"):
            disp = _dist(n_start.xy_m, n_end.xy_m)
            if disp >= 3.0:
                compensatory_shifts.append({
                    "node_id": n_id,
                    "displacement_m": round(disp, 2),
                    "start_xy": n_start.xy_m,
                    "end_xy": n_end.xy_m,
                })

    # Uncertainty rate
    total_nodes = len(g_end.nodes)
    uncertain_nodes = sum(1 for n in g_end.nodes.values() if n.uncertainty_mask)
    unc_rate = uncertain_nodes / max(1, total_nodes)

    return TemporalTacticalEdgeDiff(
        from_frame_id=g_start.frame_id,
        to_frame_id=g_end.frame_id,
        window_duration_sec=round(duration, 3),
        gap_expansions=gap_expansions,
        corridor_openings=corridor_openings,
        pressure_breakdowns=pressure_breakdowns,
        compensatory_shifts=compensatory_shifts,
        uncertainty_rate=round(unc_rate, 3),
    )


def evaluate_competing_mechanisms(
    world_state: MatchWorldState,
    current_frame_idx: int,
    lookback_frames: int = 25,
    config: Optional[TacticalStateConfig] = None,
) -> TacticalMechanismEvaluation:
    """
    Evaluates competing tactical mechanism chains over a past-only lookback window.
    Strictly abstains if data is missing or ambiguous; never forces single-defender blame.
    """
    cfg = config or TacticalStateConfig()
    start_idx = max(0, current_frame_idx - lookback_frames)

    g_start = build_tactical_relationship_graph(world_state, start_idx, cfg)
    g_end = build_tactical_relationship_graph(world_state, current_frame_idx, cfg)
    diff = compute_temporal_edge_diff(g_start, g_end)

    lead_time_sec = max(0.0, float(world_state.source_timestamps_sec[current_frame_idx] - world_state.source_timestamps_sec[start_idx]))
    match_id = world_state.metadata.match_id
    period = int(world_state.periods[current_frame_idx])
    frame_id = int(world_state.source_frame_ids[current_frame_idx])
    timestamp_sec = float(world_state.source_timestamps_sec[current_frame_idx])
    poss_team = g_end.possession_team

    # Abstention check: missing data rate
    if diff.uncertainty_rate > 0.25:
        return TacticalMechanismEvaluation(
            match_id=match_id,
            period=period,
            frame_id=frame_id,
            timestamp_sec=round(timestamp_sec, 3),
            possession_team=poss_team,
            status="abstain_ambiguous_evidence",
            abstention_reason=f"Abstained: missing node coordinates rate ({diff.uncertainty_rate:.1%}) exceeds 25% threshold.",
            hypotheses=[],
            competing_actors=[],
            graph_summary=g_end.edge_summary,
        )

    hypotheses: List[MechanismHypothesis] = []
    competing_actors_set: set[str] = set()

    # Candidate 1: Backline Rupture / Step-Out
    if diff.gap_expansions:
        for gap in diff.gap_expansions:
            d1, d2 = gap["source_node_id"], gap["target_node_id"]
            competing_actors_set.add(d1)
            competing_actors_set.add(d2)
            conf = min(0.95, 0.4 + (gap["delta_gap_m"] / 10.0))
            hypotheses.append(MechanismHypothesis(
                mechanism_id=f"mech_backline_rupture_{gap['edge_id']}",
                mechanism_type="backline_rupture_stepout",
                primary_actors=[d1, d2],
                confidence_score=round(conf, 3),
                supporting_edge_ids=[gap["edge_id"]],
                lead_time_sec=round(lead_time_sec, 2),
                description=f"Defensive line gap expanded by {gap['delta_gap_m']}m between {d1} and {d2} (final gap: {gap['end_distance_m']}m).",
            ))

    # Candidate 2: Passing Corridor Opening
    if diff.corridor_openings:
        for corr in diff.corridor_openings:
            c_id = corr["carrier_id"]
            r_id = corr["receiver_id"]
            competing_actors_set.add(c_id)
            competing_actors_set.add(r_id)
            hypotheses.append(MechanismHypothesis(
                mechanism_id=f"mech_corridor_opening_{corr['edge_id']}",
                mechanism_type="passing_corridor_concession",
                primary_actors=[c_id, r_id],
                confidence_score=0.75,
                supporting_edge_ids=[corr["edge_id"]],
                lead_time_sec=round(lead_time_sec, 2),
                description=f"Passing corridor opened between carrier {c_id} and target {r_id} (transitioned from {corr['start_status']} to {corr['end_status']}).",
            ))

    # Candidate 3: Press Breakdown
    if diff.pressure_breakdowns:
        for pb in diff.pressure_breakdowns:
            p_id = pb["presser_id"]
            competing_actors_set.add(p_id)
            hypotheses.append(MechanismHypothesis(
                mechanism_id=f"mech_press_breakdown_{pb['edge_id']}",
                mechanism_type="press_breakdown",
                primary_actors=[p_id],
                confidence_score=0.65,
                supporting_edge_ids=[pb["edge_id"]],
                lead_time_sec=round(lead_time_sec, 2),
                description=f"Pressure collapsed: presser {p_id} distance to target increased by {pb['delta_distance_m']}m.",
            ))

    # Candidate 4: Compensatory Shift Delay
    if diff.gap_expansions and not diff.compensatory_shifts:
        hypotheses.append(MechanismHypothesis(
            mechanism_id="mech_compensatory_delay",
            mechanism_type="compensatory_cover_delay",
            primary_actors=list(competing_actors_set),
            confidence_score=0.55,
            supporting_edge_ids=[g["edge_id"] for g in diff.gap_expansions],
            lead_time_sec=round(lead_time_sec, 2),
            description="Backline gap expanded without compensatory shift from adjacent covering defenders or midfielders.",
        ))

    # Sort hypotheses by confidence descending
    hypotheses.sort(key=lambda h: h.confidence_score, reverse=True)

    status: Literal["candidate_mechanisms_identified", "no_breakdown_detected", "abstain_ambiguous_evidence"] = (
        "candidate_mechanisms_identified" if hypotheses else "no_breakdown_detected"
    )

    return TacticalMechanismEvaluation(
        match_id=match_id,
        period=period,
        frame_id=frame_id,
        timestamp_sec=round(timestamp_sec, 3),
        possession_team=poss_team,
        status=status,
        abstention_reason=None if hypotheses else "No significant edge mutations or formation breakdowns detected in lookback window.",
        hypotheses=hypotheses,
        competing_actors=sorted(competing_actors_set),
        graph_summary=g_end.edge_summary,
    )
