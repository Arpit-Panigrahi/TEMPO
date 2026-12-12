# TEMPO V3 Phase 1 (041) Synthetic Runtime Report

- **Git HEAD:** `0d60361e9eec379898cbb2bb67270901d7c1c41c`
- **Backend Mode:** `optimized`
- **Scenario:** `reachable`
- **Real-Data Status:** `BLOCKED_EVALUATION`
- **Pilot Status:** `PILOT_SYNTHETIC_RUN_COMPLETE`

## Resource Policy & Ceilings

- Enforced memory metric: `Process-tree private committed memory (JobMemoryLimit / ProcessMemoryLimit) enforced by the OS kernel at allocation time, combined with parent polling of WorkingSetSize and PrivateUsage via K32GetProcessMemoryInfo and QueryInformationJobObject.`
- Limitations: `Windows JobMemoryLimit enforces private commit charge (PagefileUsage/PrivateUsage) across the job process tree rather than physical WorkingSetSize directly; shared file-backed pages are not charged against JobMemoryLimit, so the supervisory parent additionally monitors WorkingSetSize and terminates the worker if WorkingSetSize exceeds peak_memory_cap_bytes. Non-Windows or failed Job Object creation/assignment fails closed.`

## Results

- `synth_041_reachable_01|1|1030`: status=`EVALUATED_SYNTHETIC_SCENARIO_ONLY`, walltime=`16.7710s`, job_peak_mem=`138596352`, ws_peak=`111874048`, active_procs_exit=`0`
  - H=`2/5`: status=`EVALUATED_SYNTHETIC_SCENARIO_ONLY`, plan_universe=`GENERATED`, eval_state=`COMPLETE`
  - H=`1/1`: status=`EVALUATED_SYNTHETIC_SCENARIO_ONLY`, plan_universe=`GENERATED`, eval_state=`COMPLETE`
  - H=`2/1`: status=`EVALUATED_SYNTHETIC_SCENARIO_ONLY`, plan_universe=`GENERATED`, eval_state=`COMPLETE`
