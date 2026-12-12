# TEMPO V3 Phase 1 043 independent acceptance

**Engineering** `ENGINEERING_TECHNICAL_PASS_PENDING_OWNER_PRESERVATION_APPROVAL`

**Formal Phase 1** `NO_GO_PENDING_OWNER_PRESERVATION_APPROVAL`

**Real tracking** `BLOCKED_EVALUATION`. Runtime evaluation remains synthetic-only. The historical preservation audit used opaque byte hashes.

## Fresh bounded runs and frozen parity

Each 043 anchor used the exact R12-B synthetic fixture recipe and completed in a separate sequential, uninstrumented run. The actual 043 entrypoint used default 11v11 validation, nine worlds, at most 64 candidates per horizon, one worker, no retries, and a hard 2 GiB Windows Job limit. One 60-second monotonic deadline covered spawn, synthetic storage I/O, all three horizons, both methods, and final assembly. Both line tracing and tracemalloc were off.

| Fixture | 043 outer / anchor seconds | Retained at 0.4 / 1 / 2 s | Pairs per method | Baseline blocks | Peak Job commit bytes | Frames | Full frozen digests | Offline frozen seconds |
| --- | ---: | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Reachable | 28.093 / 28.089 | 1 / 64 / 64 | 1,161 | 2,160 | 140,902,400 | 195 | 12/12 | 72.417 |
| Dense far | 33.812 / 33.805 | 40 / 64 / 64 | 1,512 | 2,664 | 170,835,968 | 222 | 12/12 | 184.641 |
| Dense close | 26.881 / 26.877 | 40 / 64 / 64 | 1,512 | 2,655 | 170,438,656 | 195 | 12/12 | 185.908 |

Each Job finished with zero active processes, and the recorded worker PIDs were dead at review. At 0.4 seconds, eight 0.05-second ticks with four ticks of minimum dwell permit four receive times per teammate across ten teammates. A second pass cannot fit. Both dense workloads reached that 40-plan maximum.

The offline calculation ran fresh frozen `candidates_040`, `evaluate_network` and `compare_production` on the same fixture plans, world order and configuration. The four strict digests per horizon cover retained plans, the full canonical exclusion stream, and complete joint and baseline outputs, including reasons and witnesses. Dense-close matched the full mathematical reference. The raw check also streamed every exclusion record from both candidate implementations, matched their record counts and digests against the 043 artifacts, matched the complete candidate bundle on the exact runtime world bundle, and replayed all journals through matrix and horizon completion. Recreated fixture indexes equaled the sealed fixture indexes.

The first benchmark wrapper exited 1 because its additional whole-bundle check included provenance hashes derived from measured read latency. Both timings and all 36 required digests passed in that attempt. The additive raw review exited 0 after comparing the semantic fields, recording timing-dependent provenance digest differences and verifying the runtime provenance links separately. It preserved every reason and witness field. No timed anchor or full mathematical evaluation was retried.

## Sealed readiness, coverage and recovery

- **R13-A.** Both snapshots matched all 160 sealed files. The marker SHA-256 is `0fa04e80ab0bf2d559d093c26d5835070bfab5989cb68d5293d756f3d94dbabf`. The sealed test log SHA-256 is `c0984b6b76c105a28b96cd0d8dcfdf4faf058fe334a546b9b5166daf39e4d351`. Its UTF-16LE BOM is `ff fe`, and the log contains 102 NUL bytes. It decodes to **19 passed in 35.33s**. The exit file records 0 and has SHA-256 `13bf7b3039c63bf5a50491fa3cfd8eb4e699d1ba1436315aef9cbe5711530354`. The collection log identifies 19 node IDs and its exit file records 0. The finalizer's literal search on undecoded output explains the sole runtime-local blocker and the empty embedded collection. The original 042 timeout reproduction, sealed benchmark and 416-path preservation checks satisfy the other finalizer conditions. The sealed `PARTIAL` marker is intact. The signed-by-review-evidence reconciliation and its SHA-256 are linked from the gate.
- **R13-B.** Both snapshots matched all 376 sealed artifacts. Independent recomputation of the 14 recorded PID traces produced **1,289 / 1,603 executable lines (80.4117%)** across `_worker_043.py`, `batch_043.py`, `benchmark_043.py`, `ledger_043.py`, `orchestrator_043.py`, `trace_043.py` and `watchdog_043.py`. The parent PID was 13260, with eight final worker traces identified by module and parent PID. The denominator used recursive bytecode source locations and excluded interpreter setup opcodes only. Safety and error paths remained in scope. Review of the tests found substantive assertions on runtime, replay, protocol, CLI and synthetic storage behavior. The traced and untraced sealed logs identify the same 51 passing node IDs and both recorded exits are 0. Coverage is a fresh recomputation from sealed traces.
- **Fresh tests.** The 21 targeted tests passed in 33.49 seconds and the 51 untraced coverage-suite tests passed in 31.33 seconds. They exercised malformed mid-batch rejection against a live worker, atomicity and ACK/digest binding, duplicate and ordering defenses, durable nonzero progress after kill, pending UNKNOWN and block-before-pair, capped events, exact first-action and endpoint bounds, final flush and completion, watchdog and 96 MiB Job enforcement, and real-source denial with zero open attempts. Inherited R12-B bounds evidence remained byte-stable in both snapshots. Inherited R11 V2 and V3 core logs matched the tracked Git blobs and reported 91 passed and 572 passed with one skipped, respectively.

## Preservation and owner decision

The handoff commit `45337adf42b6a40a453b9628059c8e3caf78fc55` is the direct parent of observed HEAD `0d60361e9eec379898cbb2bb67270901d7c1c41c`. The observed commit subject is `chore: commit TEMPO V2/V3 updates, R11 Phase 1 modules, and acceptance deliverables`.

The post-run audit matched **6,087/6,088** against the R11 audit, **5,451/5,451** historical files, **6/6** oracle files and **273/274** protected files. The sole digest mismatch is `.gitignore`. Exactly 6,855 paths were hashed in both independent passes with zero changes. The pre-pass read 2,147,483,357 bytes and skipped 44 paths, all checked in the post-pass. The post-pass read 2,141,763,129 bytes and skipped one 43,841,217-byte archived R12-A report due to the cap. The pre-pass verified that report. Each pass stayed below 2 GiB. The sealed A preservation manifests match all 416 entries, and the union of the independent snapshots verifies all 416. The snapshots document each skip and contain the exact Git diff.

| .gitignore version | SHA-256 |
| --- | --- |
| Handoff Git blob | `903a92f3820f9e39a7c7a119bef6bb4e1bdd63a923ba9c8a4ae0b5699dbeeab3` |
| Observed Git blob and worktree file | `c00ad79149cfaebc819b9634ef6e04f3303f4e0ed7400a94e091c893a3eadc05` |

Six patterns were added and zero were removed.

```gitignore
DFL_*_DFL-MAT-J03WMX.xml
v2/experiments/reports/v2_001c/cache/
v2/experiments/reports/v2_001e_r1/cache/
v2/runtime/cache/
**/_tmp_*/
v2/experiments/reports/v2_001b/rton_phase1_041_v2_regression/
```

The patterns affect untracked discovery and default adds. Already tracked files remain visible and subject to ordinary Git diff. The recursive rule can hide untracked source or evidence under matching temporary directories anywhere in the repository. The named cache and regression directories can also hide untracked files within them regardless of file type. Read-only ignore probes confirmed both effects. The owner has not approved this preservation change, and the formal gate remains closed pending that decision.

The runtime guard required fresh internal scratch. The gate lists all 96 new retained scratch entries, including 44 regular files and pytest directory links. The manifest hashes the regular files and identifies links without following them. The final A and B manifests still verified after the runs.

## Reproduce from the repository root

```powershell
& ./v3/rton/empirical/phase1_043/acceptance/run_review.ps1
```

The command creates unique acceptance and required runtime scratch paths. [Machine gate](Phase1_GATE_043.json) · [SHA-256 manifest](SHA256_MANIFEST_043.json)

## Review self-evaluation

| Axis | Score | Evidence |
| --- | ---: | --- |
| Accuracy | 5/5 | The verdict binds exact logs, exit codes, canonical comparisons and preservation digests. |
| Completeness | 4/5 | The two capped passes cover all scoped files in union. The 45 one-sided comparisons have less direct evidence than the shared paths. |
| Clarity | 5/5 | Runtime, offline oracle, recorded coverage and formal approval have distinct outcomes. |
| Actionability | 5/5 | The independent checks have one fresh-path CLI and machine-readable evidence. |
| Conciseness | 4/5 | The delivery includes the full ignore-pattern delta while detailed node and trace records stay in JSON. |

Overall **4.6/5**. A smaller shared audit scope would improve two-sided verification at the same byte limit. The report states where direct checks and retained evidence differ so the owner can assess the decision.
