# TEMPO Physics-Constrained Simulation v1 Contract (Phase 07)

> **Model Version:** `7.0.0` (`SIMULATION_V1_VERSION`) | **Model Label:** `uncalibrated_physics_v1` | **Status:** Implemented & Tested (`P1–P5` PASS)

---

## 1. Integrator & Bounded Dynamics ([`src/tempo/sim/physics_sim.py`](../src/tempo/sim/physics_sim.py))

- **Variable-Timestep Semi-Implicit Euler:** Integrates along actual observed frame intervals `dt_k = times_sec[k] - times_sec[k - 1]` (rejecting non-positive or non-finite `dt` with explicit `ValueError`), starting strictly at `(p0_xy_m, v0_mps)` without teleportation.
- **Frozen Constraints (`PhysicsSimConfig`):** `max_speed_mps=8.5`, `max_accel_mps2=4.5`, `max_decel_mps2=5.5`, `max_turn_rate_rad_s=3.5`, `stop_radius_m=0.35`, `pitch_boundary_policy="clamp" | "reject"`. Sharp reversals (`|dtheta| > pi/2`) decelerate before rotating to avoid unphysical high-speed arcs.
- **Reachability vs. Feasibility:** Reports `physically_feasible` (stayed inside kinematic & boundary bounds), `target_reachable_within_horizon`, `min_required_speed_mps`, `time_to_reach_sec`, `max_realized_speed_mps`, `max_realized_accel_mps2`, and `clamped_steps`.
- **Distinct Trajectory Modes:** Separates observed `noop` replay from `physics_constrained_v1` (`physics_anchor_hold`, `physics_target_position`) and leaves other teammates/opponents honestly flagged as unreactive observed fixed-context until Phase 08.

---

## 2. Ball Baseline & Seeded Sensitivity

- **`simulate_ball_ground_pass_baseline`:** Constant-speed (`15.0 m/s`) linear travel baseline stopping at target or pitch boundary; returns `unavailable_ball` cleanly when `ball_valid=False`. Never fabricates offside verdicts or pass probabilities.
- **`run_seeded_parameter_sensitivity`:** Uses deterministic `np.random.default_rng(seed)` over physical speed/acceleration perturbations for exact `executed_samples` sweeps, stamped `"model_parameter_sensitivity_not_empirical_confidence"`.

---

## 3. Phase 08 Input Contract

Downstream **Phase 08 (Reactive Multi-Agent Simulation)** MUST integrate all attacking, defending, and target players simultaneously using current simulated state only (`step_t <= sim_t`), enforcing the same `PhysicsSimConfig` kinematic bounds without consulting future observed tracking frames.
