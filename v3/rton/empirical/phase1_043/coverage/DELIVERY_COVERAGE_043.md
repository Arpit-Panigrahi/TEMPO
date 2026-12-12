# TEMPO V3 Phase 1 R13 independent coverage

**Coverage handoff status: READY.**

AGENTS.md requires minimum 80% coverage plus unit, integration and E2E tests.
Executable lines are non-setup Python bytecode locations with source lines. The denominator includes every classified product module and its safety and error paths. Numerators use the union of observed Python line events across parent, threads and child processes. Killed workers contribute only snapshots already written. Coverage fixtures use smaller synthetic correctness workloads with explicit caps in the tests.
The ordinary cases use one 2/5 horizon, up to two retained plans and a 25-second anchor limit. Interrupted cases use 7 seconds, the memory-pressure and ACK-loss cases use 15 seconds, and the shared-pilot test uses a half-second total deadline. The memory-pressure case sets a 96 MiB Job limit. Default Job enforcement is 2 GiB of committed memory, reported by Win32 PeakJobMemoryUsed in bytes.

Frozen R11 and R12 imports remain dependencies outside this changed-source coverage scope. R11 accepted exact evaluator/candidate parity and suite evidence remain recorded in DELIVERY_PHASE1_041.md. R12-B measured 825/2150 parent-only runtime lines and separately verified checkpoint survival and exact bounds. Those measurements are historical evidence.

Preflight logs and command are in `preflight_c1d480bb757f44f18f2e04bc616bf10e/`. The oracle and tracer qualification suite reported five tests passed, exit 0.

[Observed line counts and commands](measure_24lp7na6/coverage.json)

| Product file | Executed | Executable | Coverage |
| --- | ---: | ---: | ---: |
| `_worker_043.py` | 375 | 526 | 71.29% |
| `batch_043.py` | 95 | 104 | 91.35% |
| `benchmark_043.py` | 45 | 114 | 39.47% |
| `ledger_043.py` | 156 | 164 | 95.12% |
| `orchestrator_043.py` | 450 | 486 | 92.59% |
| `trace_043.py` | 28 | 44 | 63.64% |
| `watchdog_043.py` | 140 | 165 | 84.85% |
| **Total** | **1289** | **1603** | **80.41%** |

Verified 160 upstream files before and after the coverage commands. R13-A marker status was PARTIAL. Individual process hits, missing line numbers and newly created internal scratch paths are in the coverage evidence.

Across measurement attempts, the runtime kept 48 new scratch directories and files. The gate lists their paths.

The sealed runtime lists its own blocker as Final targeted runtime tests failed.
The marker records exit 0. Decoding the hashed UTF-16 log reports 19 passed in 35.33s. The marker’s embedded log has NUL separators, so its plain-text check for the passing summary did not match.

- Traced correctness suite exited 0 after 43.938 seconds. 51 passed in 41.92s [Pytest log](measure_24lp7na6/traced.log)
- Untraced correctness suite exited 0 after 37.105 seconds. 51 passed in 35.40s [Pytest log](measure_24lp7na6/untraced.log)

The traced correctness suite took 1.18 times the untraced suite wall time. This includes fixed watchdog pauses.

R12-B’s recorded .gitignore reconciliation remains open. This handoff performed coverage work only. Independent Phase 1 acceptance and any owner rebaseline remain separate.

## Self-evaluation

- Accuracy 5/5. The report records executable and observed lines, worker PIDs, test exits, and pre/post verification of the upstream manifest.
- Completeness 4/5. The operating-system paths for Job creation or assignment failure were not forced. Their uncovered lines remain in the denominator.
- Clarity 5/5. The coverage status and the separate upstream runtime status are explicit.
- Actionability 5/5. Commands, logs, source scope and exact uncovered lines are recorded.
- Conciseness 5/5. Per-process data stays in machine-readable evidence.

Overall 4.8/5. The score is scoped to the coverage handoff. An independently induced Job setup failure would strengthen the fault evidence.

Run from the repository root with a verified upstream marker and fresh evidence paths.

```powershell
python -B -m v3.rton.empirical.phase1_043.coverage.measure_043 --untraced-first
```
