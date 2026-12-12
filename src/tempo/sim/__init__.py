"""
TEMPO Simulation Package (Phases 07-08).

- `physics_sim.py`: Phase 07 Physics-Constrained Single-Agent Integrator, Ball Ground-Pass
  Baseline & Deterministic Seeded Parameter Sensitivity.
"""

from tempo.sim.physics_sim import (
    SIMULATION_V1_VERSION,
    BallPassBaselineResult,
    PhysicsSimConfig,
    PhysicsTrajectoryResult,
    SensitivitySummary,
    integrate_single_agent_pursuit,
    run_seeded_parameter_sensitivity,
    step_agent_bounded_euler,
    simulate_ball_ground_pass_baseline,
)
from tempo.sim.multi_agent_sim import (
    MULTI_AGENT_SIM_VERSION,
    MultiAgentRolloutResult,
    MultiAgentSimConfig,
    ReactivePolicyName,
    simulate_reactive_multi_agent,
)
from tempo.sim.trajectory_benchmark import (
    TRAJECTORY_BENCHMARK_VERSION,
    CausalEstimandGapReport,
    ModelHorizonMetrics,
    TrajectoryBenchmarkReport,
    compute_ade_fde,
    run_trajectory_benchmark,
)

__all__ = [
    "MULTI_AGENT_SIM_VERSION",
    "SIMULATION_V1_VERSION",
    "TRAJECTORY_BENCHMARK_VERSION",
    "BallPassBaselineResult",
    "CausalEstimandGapReport",
    "ModelHorizonMetrics",
    "MultiAgentRolloutResult",
    "MultiAgentSimConfig",
    "PhysicsSimConfig",
    "PhysicsTrajectoryResult",
    "ReactivePolicyName",
    "SensitivitySummary",
    "TrajectoryBenchmarkReport",
    "compute_ade_fde",
    "integrate_single_agent_pursuit",
    "run_seeded_parameter_sensitivity",
    "run_trajectory_benchmark",
    "simulate_ball_ground_pass_baseline",
    "simulate_reactive_multi_agent",
    "step_agent_bounded_euler",
]
