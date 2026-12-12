# TEMPO Reactive Multi-Agent Simulation Contract (Phase 08)

> **Model Version:** `8.0.0` (`MULTI_AGENT_SIM_VERSION`) | **Model Label:** `rule_based_reactive_uncalibrated_v1` | **Status:** Implemented & Tested (`M1–M5` PASS)

---

## 1. Simultaneous Order-Invariant Multi-Agent Physics ([`src/tempo/sim/multi_agent_sim.py`](../src/tempo/sim/multi_agent_sim.py))

- **Zero Future Observed Leakage:** `simulate_reactive_multi_agent(...)` accepts ONLY the initial snapshot `(att_p0_m, att_v0_mps, def_p0_m, def_v0_mps, ball_p0_m)` + `times_sec`. Future observed tracking positions (`> f_idx`) are structurally inaccessible.
- **Simultaneous Frozen-State Updates:** At every step `k`, desired velocities for all valid attackers, pressers, cover defenders, intervened player, and personal-space separation (`personal_space_m=1.4m`, `repulsion_strength_mps=2.2m/s`) read ONLY frozen step `k-1` state and integrate through `step_agent_bounded_euler` (`PhysicsSimConfig`). Proven permutation-invariant (`< 1e-12`).
- **Two Uncalibrated Rule Policies (`ReactivePolicyName`):**
  - `reactive_balanced_cover` (`press_radius=12m`, `press_speed=5.8m/s`, `att_support_speed=5.5m/s`)
  - `reactive_aggressive_press` (`press_radius=18m`, `press_speed=7.2m/s`, `att_support_speed=6.5m/s`)
- **Explicit Fallbacks & Scope:** When `ball_xy_valid0=False`, emits `ball_available=False`, `ball_fallback_reason="ball_invalid_at_start_goal_reference_fallback"` without crashing; never emits offside verdicts, pass-outcome claims, or goal-prevention probabilities.

---

## 2. Scenario API Integration & Policy Comparison

- [`ScenarioEvaluator`](../src/tempo/causal/scenario_service.py) supports `reactive_target_position` and `reactive_anchor_hold`, emitting `modified_att_coords`, `modified_def_coords`, `physically_feasible=True`, `simulation_status="reactive_multi_agent_simulated"`, and `policy_comparison`:
  - `within_policy_intervention_delta_ppcf` (`reactive_noop` vs intervened rollout under the same policy)
  - `policy_disagreement_ppcf` (`selected_policy` vs `alternative_policy`)

---

## 3. Phase 09 Input Contract

Downstream **Phase 09 (Predictive Threat & Causal Evaluation)** MUST keep spatial control (`PPCF` / dangerous space), uncalibrated threat proxies (`xT`-like heuristic), and conditional `xG` strictly separated, define explicit causal estimands (`state`, `action`, `horizon`, `comparison_policy`, `outcome`, `assumptions`), and report empirical calibrated metrics as `BLOCKED` on the single local empirical match (`Sample_Game_1`).
