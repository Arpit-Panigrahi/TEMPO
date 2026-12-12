# TEMPO V3 Phase 1 (041) Synthetic Runtime Report

- **Git HEAD:** `45337adf42b6a40a453b9628059c8e3caf78fc55`
- **Backend Mode:** `legacy_r10c`
- **Scenario:** `all`
- **Real-Data Status:** `BLOCKED_EVALUATION`
- **Pilot Status:** `PILOT_SYNTHETIC_RUN_COMPLETE`

## Resource Policy & Ceilings

- Enforced memory metric: `Process-tree private committed memory (JobMemoryLimit / ProcessMemoryLimit) enforced by the OS kernel at allocation time, combined with parent polling of WorkingSetSize and PrivateUsage via K32GetProcessMemoryInfo and QueryInformationJobObject.`
- Limitations: `Windows JobMemoryLimit enforces private commit charge (PagefileUsage/PrivateUsage) across the job process tree rather than physical WorkingSetSize directly; shared file-backed pages are not charged against JobMemoryLimit, so the supervisory parent additionally monitors WorkingSetSize and terminates the worker if WorkingSetSize exceeds peak_memory_cap_bytes. Non-Windows or failed Job Object creation/assignment fails closed.`

## Results

- `synth_041_reachable_01|1|1030`: status=`EVALUATED_SYNTHETIC_SCENARIO_ONLY`, walltime=`8.0200s`, job_peak_mem=`77328384`, ws_peak=`52203520`, active_procs_exit=`0`
  - H=`2/5`: status=`EVALUATED_SYNTHETIC_SCENARIO_ONLY`, plan_universe=`GENERATED`, eval_state=`COMPLETE`
  - H=`1/1`: status=`EVALUATED_SYNTHETIC_SCENARIO_ONLY`, plan_universe=`GENERATED`, eval_state=`COMPLETE`
- `synth_041_witness_01|1|1030`: status=`EVALUATED_SYNTHETIC_SCENARIO_ONLY`, walltime=`7.5419s`, job_peak_mem=`72019968`, ws_peak=`47620096`, active_procs_exit=`0`
  - H=`2/5`: status=`EVALUATED_SYNTHETIC_SCENARIO_ONLY`, plan_universe=`GENERATED`, eval_state=`COMPLETE`
  - H=`1/1`: status=`EVALUATED_SYNTHETIC_SCENARIO_ONLY`, plan_universe=`GENERATED`, eval_state=`COMPLETE`
- `synth_041_empty_01|1|1050`: status=`EVALUATED_SYNTHETIC_SCENARIO_ONLY`, walltime=`6.0283s`, job_peak_mem=`63922176`, ws_peak=`39133184`, active_procs_exit=`0`
  - H=`2/5`: status=`EVALUATED_SYNTHETIC_SCENARIO_ONLY`, plan_universe=`GENERATED`, eval_state=`COMPLETE`
  - H=`1/1`: status=`EVALUATED_SYNTHETIC_SCENARIO_ONLY`, plan_universe=`GENERATED`, eval_state=`COMPLETE`
- `DFL-MAT-J03WMX|1|100`: status=`BLOCKED_EVALUATION`, walltime=`0.0000s`, job_peak_mem=`None`, ws_peak=`None`, active_procs_exit=`None`
  - H=`1/1`: status=`BLOCKED_EVALUATION`, plan_universe=`NOT_YET_GENERATED`, eval_state=`NOT_STARTED`
