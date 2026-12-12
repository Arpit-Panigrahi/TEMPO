# TEMPO workflow registration 053

T3 Code v0.1.13 loaded `tempo-v3-fcie-coordinator-053` version 2 from
`C:\Users\arpit\.t3\workflows\tempo-v3-fcie-coordinator-053-v2.mjs`.
Definition SHA-256 is `8c771f04bd8dcc78c5c0502ddade74b7b4ea1698c6695d7cf424f8350f4d8989`.
Version 1 remains registered for its historical run. The server-wide registry is watched and required no restart.

The literal inputs are `projectId = b1bd2999-8e6e-4452-9b65-a2a094eb82b2`,
`workspace = C:/Users/arpit/Desktop/fcie`, `correctionLimit = 2`, and
`objective = smoke-052-gate` or `tempo-v3-phase2-through-phase5`.
The live objective was started once with idempotency key `tempo-v3-fcie-053-objective-v1`.
Its exclusive claim deliberately persists even if the run ends, so another key cannot reopen the same objective.

## Verified runs

- `eec69ceb3007d5d2c20f2109aeffaf1d` cancelled after the first read-only smoke worker requested a native shell approval.
- `7c8f7401d64f7954729175b84656fe12` completed the second smoke. The server projected the sealed gate's reason and independently hashed the file before and after a tool-free Codex worker turn. The worker returned `TRACKING_PAYLOAD_ROLE` and the expected digest `bdd3f2a42a894043d42a88c099e9d9157879959c07f7d0ca2e1cf901d69f45b3`. Its actual thread was bound to the exact project and used approval-required runtime.
- `6f5c29013a4c1bfdf5b7c9d4dc35c7c0` is the durable objective. It recorded the frozen contract hashes, acquired its claim, and is waiting on `authorize-source-053`. T3 lists one open question for this run. The two R16 read allowances are spent. No objective worker or schedule started.

## Owner controls

```text
t3 workflow show 6f5c29013a4c1bfdf5b7c9d4dc35c7c0 --json
t3 workflow questions
t3 workflow cancel 6f5c29013a4c1bfdf5b7c9d4dc35c7c0 --reason "Owner stop"
```

Answer in T3 Workflows or use the workflow signal interface with run ID, wait `authorize-source-053`, and value `{"choice":"authorize"}` or `{"choice":"stop"}`. The question expires after seven days. CLI pause is unavailable. `t3 workflow resume <run>` retries a failed paused step and is separate from answering a question.

Approval grants one diagnostic open on the exact previously approved DFL-MAT-J03WMX positions XML, at most 4 MiB and 30 seconds, with sanitized schema evidence only. It grants at most one subsequent index pass, contingent on independently verified diagnostic prerequisites, at most 2 GiB and ten minutes under a hard 2 GiB Job. No other source access or retries are granted. Phase 2 remains blocked and Phases 3–5 have no dispatch until their predecessor and existing contracts pass.

## Execution limits

The installed registry is server-wide. The workflow pins the workspace in its schema and the project in every dispatch. Each dependent stage gets a separate read-only reviewer and runs serially. Writers are procedurally restricted to their additive stage directory. Workspace-write is not a per-file sandbox. The coordinator checks hashes of the named historical contract files and stage receipts and asks the independent reviewer to validate generated manifests and logs. This is not a whole-repository integrity monitor. A read-only review command may still require native approval, as demonstrated by the initial smoke. T3 can retry a failed provider turn internally. The diagnostic and index require an exclusive local pre-open latch to prevent duplicate source opens, and have no workflow correction cycle. The post-authorization branches and their worker-side operational controls have not been exercised with real inputs. The workflow cannot establish an empirical pass by itself.