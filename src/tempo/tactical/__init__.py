"""
TEMPO Phase 04 — Possession & Tactical State Engine.

Provides causal (and explicitly labeled retrospective) temporal possession inference,
rule-based candidate team phases, geometric team shape/formation bands, pressing,
rest-defence, overload/transition exposure, and SpatialEngine-backed passing/cover-shadow
features built on MatchWorldState v2 + SpatialEngine v3.
"""

from tempo.tactical.state_contract import (
    TACTICAL_STATE_VERSION,
    BallInPlayState,
    BlockHeightLabel,
    FrameTacticalState,
    MatchTacticalStateTimeline,
    OverloadAndTransitionSnapshot,
    PassingNetworkSnapshot,
    PassingOptionSummary,
    PossessionInterval,
    PossessionStateSnapshot,
    PossessionStatus,
    PressingSnapshot,
    RestDefenceSnapshot,
    TacticalStateConfig,
    TeamPhaseLabel,
    TeamStructureSnapshot,
)
from tempo.tactical.possession import CausalPossessionStateMachine
from tempo.tactical.primitives import (
    compute_overload_and_transition,
    compute_passing_network,
    compute_pressing_snapshot,
    compute_rest_defence,
    compute_team_structure,
)
from tempo.tactical.engine import TacticalStateEngine
from tempo.tactical.relationship_graph import (
    TACTICAL_GRAPH_VERSION,
    MechanismHypothesis,
    TacticalEdge,
    TacticalMechanismEvaluation,
    TacticalNode,
    TacticalRelationshipGraph,
    TemporalTacticalEdgeDiff,
    build_tactical_relationship_graph,
    compute_temporal_edge_diff,
    evaluate_competing_mechanisms,
)

__all__ = [
    "TACTICAL_STATE_VERSION",
    "TACTICAL_GRAPH_VERSION",
    "BallInPlayState",
    "BlockHeightLabel",
    "CausalPossessionStateMachine",
    "FrameTacticalState",
    "MatchTacticalStateTimeline",
    "MechanismHypothesis",
    "OverloadAndTransitionSnapshot",
    "PassingNetworkSnapshot",
    "PassingOptionSummary",
    "PossessionInterval",
    "PossessionStateSnapshot",
    "PossessionStatus",
    "PressingSnapshot",
    "RestDefenceSnapshot",
    "TacticalEdge",
    "TacticalMechanismEvaluation",
    "TacticalNode",
    "TacticalRelationshipGraph",
    "TacticalStateConfig",
    "TacticalStateEngine",
    "TeamPhaseLabel",
    "TeamStructureSnapshot",
    "TemporalTacticalEdgeDiff",
    "build_tactical_relationship_graph",
    "compute_overload_and_transition",
    "compute_passing_network",
    "compute_pressing_snapshot",
    "compute_rest_defence",
    "compute_team_structure",
    "compute_temporal_edge_diff",
    "evaluate_competing_mechanisms",
]
