# TEMPO V3 Phase 1 (041) Runtime Delivery (`v3/rton/empirical/phase1_041/runtime/`)

**Scope & Status:** Exclusive additive runtime composition, external watchdog, resource enforcement, and partial-result ledger under `v3/rton/empirical/phase1_041/runtime/**` ONLY.  
**Zero edits** to any frozen RTON-toy.1.1 core, V1/V2, R07–R10 files, shared `__init__.py` initializers, manifests, or git state.  
**Real-Data Status:** **Unconditionally `BLOCKED_EVALUATION`** (zero real tracking reads, zero real pilot execution).  
**Final Acceptance Status:** Runtime unit/integration selftests and `legacy_r10c` parity checks pass; sibling `evaluation` and `candidates` optimization modules are resolved lazily after `READY_041.json` SHA-256 verification (not claimed accepted until D executes full A/B benchmark).

---

## 1. Deliverables (`v3/rton/empirical/phase1_041/runtime/`)

| File | Purpose |
| :--- | :--- |
| [`__init__.py`](file:///C:/Users/arpit/Desktop/fcie/v3/rton/empirical/phase1_041/runtime/__init__.py) | Package exports (no eager imports of sibling `evaluation`/`candidates`) |
| [`policy_041.py`](file:///C:/Users/arpit/Desktop/fcie/v3/rton/empirical/phase1_041/runtime/policy_041.py) | `PHASE1_041_CEILINGS`, `RuntimeLimits` (fail-closed ceiling bounds), `RESOURCE_POLICY_SPEC` |
| [`resolver_041.py`](file:///C:/Users/arpit/Desktop/fcie/v3/rton/empirical/phase1_041/runtime/resolver_041.py) | Lazy sibling `READY_041.json` SHA-256 verification, signature checks, and `legacy_r10c` adapters |
| [`ledger_041.py`](file:///C:/Users/arpit/Desktop/fcie/v3/rton/empirical/phase1_041/runtime/ledger_041.py) | Append-only bounded hash-chained `CheckpointLedger`, IPC tamper checks, partial-matrix & exact `UNKNOWN` bounds materializer |
| [`watchdog_041.py`](file:///C:/Users/arpit/Desktop/fcie/v3/rton/empirical/phase1_041/runtime/watchdog_041.py) | Windows spawn single-worker launcher, `Win32JobObject` hard memory limit, parent working-set/private monitor, monotonic deadline termination, zero-orphan exit verification |
| [`_worker_041.py`](file:///C:/Users/arpit/Desktop/fcie/v3/rton/empirical/phase1_041/runtime/_worker_041.py) | Spawned worker running Stage 0–5 with cooperative `checkpoint` / `emit`, bounded JSONL IPC, and verified artifact output |
| [`orchestrator_041.py`](file:///C:/Users/arpit/Desktop/fcie/v3/rton/empirical/phase1_041/runtime/orchestrator_041.py) | `run_anchor_041` and `run_pilot_041` entrypoints with single shared anchor clock before storage access |
| [`fixtures_041.py`](file:///C:/Users/arpit/Desktop/fcie/v3/rton/empirical/phase1_041/runtime/fixtures_041.py) | Synthetic 11v11 NPZ fixture builders confined to `runtime/` |
| [`mocks_041.py`](file:///C:/Users/arpit/Desktop/fcie/v3/rton/empirical/phase1_041/runtime/mocks_041.py) | Independently derived A/B mocks for orchestration selftests |
| [`run_041.py`](file:///C:/Users/arpit/Desktop/fcie/v3/rton/empirical/phase1_041/runtime/run_041.py) | One-command CLI (`python -B -m v3.rton.empirical.phase1_041.runtime.run_041`) refusing to overwrite existing output dirs |
| [`test_runtime_041.py`](file:///C:/Users/arpit/Desktop/fcie/v3/rton/empirical/phase1_041/runtime/test_runtime_041.py) | 13 focused pytest tests (parity, witness, empty, real block, approval tamper, READY tamper, hang before/inside enum, partial eval bounds, OS memory cap, shared clocks, IPC tamper, CLI) |
| [`READY_041.json`](file:///C:/Users/arpit/Desktop/fcie/v3/rton/empirical/phase1_041/runtime/READY_041.json) | Final atomic readiness marker with exact file SHA-256 map, public signatures, and test results |

---

## 2. Resource Enforcement Policy & Observed Limitations

- **Single Worker & Monotonic Deadlines:** One spawned compute worker at a time (`workers=1`). Single anchor monotonic clock starts **before** storage access and is shared across Stage 1 bounded prefix read, all 3 horizons (`2/5`, `1/1`, `2/1`), and both evaluation methods (`<= 60.0 s` total per anchor; `<= 1800.0 s` total across `<= 10` anchors; `0` automatic retries).
- **OS Memory Cap Enforcement:**
  - Kernel mechanism: Windows `CreateJobObjectW` + `SetInformationJobObject` (`JOB_OBJECT_LIMIT_JOB_MEMORY | JOB_OBJECT_LIMIT_PROCESS_MEMORY | JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE`), assigned to the worker handle **before** task dispatch on `stdin`.
  - Parent polling: supervisory parent additionally polls `K32GetProcessMemoryInfo` (`WorkingSetSize`, `PrivateUsage`) and `QueryInformationJobObject` (`PeakJobMemoryUsed`, `ActiveProcesses`) every 15 ms, terminating only its own job object (`TerminateJobObject`) and verifying `ActiveProcesses == 0` at exit.
  - BLAS thread isolation: worker sets `OPENBLAS_NUM_THREADS=1`, `OMP_NUM_THREADS=1`, `MKL_NUM_THREADS=1`, `NUMEXPR_NUM_THREADS=1` (otherwise default OpenBLAS initialization on Windows commits ~724 MiB of private virtual memory before computation begins).
  - Exact limitation: `JobMemoryLimit` enforces private committed virtual memory (`CommitCharge` / `PrivateUsage`) across the process tree rather than shared file-backed `WorkingSetSize`; parent polling covers `WorkingSetSize` exceedance, and non-Windows or failed Job Object setup fails closed (`RESOURCE_ENFORCEMENT_UNAVAILABLE`).
- **Partial-Result & Enumeration Semantics:**
  - Interruption before/during enumeration sets `plan_universe_complete=False` (`NOT_YET_GENERATED` vs `INTERRUPTED_NOT_GENERATED`) and `evaluation=None` (never freezes a partial plan universe).
  - Interruption during evaluation preserves all validated pair/block results committed to the parent's append-only hash-chained `CheckpointLedger`, fills unfinished pairs/blocks as `"UNKNOWN"` (`GENERATED_UNEVALUATED`), and computes exact sound `E`, `R`, `joint_E`, `relaxed_E`, `first_action_bounds`, and `endpoint_bounds`.
