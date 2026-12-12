# Localized runtime repair 042

Status: PARTIAL. Final localized verification: 25 passed in 77.84 seconds, exit 0 (verification_closure_042). Real data: BLOCKED_EVALUATION.

The additive runtime routes the unchanged verified 041 optimized candidate builder and evaluator through a strict versioned event adapter, durable fsynced journal, and acknowledgment barrier. Completed blocks survive a kill even before their enclosing pair completes. Capped events retain their original UNKNOWN source evidence and never increment computed counts. Unknown, conflicting, duplicate, identity-mismatched, and out-of-order evaluation events fail closed. Full source events are retained; journal SHA256 and the canonical event-chain head bind persistence to returned results. Events not acknowledged before termination have no completion guarantee.

Tracemalloc defaults OFF with an explicit null peak metric; --diagnostic-tracemalloc opts in. The frozen Win32 Job implementation, one-worker limit, shared anchor and pilot clocks, 60-second anchor ceiling, 2 GiB hard Job limit, ten-anchor/30-minute pilot ceilings and zero automatic retries remain in use. The replacement watchdog keeps stdin open solely for event acknowledgments. No global injection or monkeypatch changes runtime dependencies.

Public API: orchestrator_042.run_anchor_042 / run_pilot_042, using AnchorSpec, SyntheticApprovalContext and RuntimeLimits. New options: diagnostic_tracemalloc=False and test_pause_after_ack=None. The latter is a synthetic worker test hook and cannot bypass the real-source block. Optimized mode is the supported evaluation-event protocol; legacy/mock modes are retained only for inherited fault-injection tests.

One-command synthetic CLI (choose a fresh path):

    python -B -m v3.rton.empirical.phase1_042.runtime.run_042 --scenario reachable --output-dir v3/rton/empirical/phase1_042/runtime/my_fresh_report

Output refuses overwrite. All runtime-created scratch and reports stay under this exclusive directory. Frozen 041 source and markers were left intact.

Evidence: verification_closure_042/exit.json and pytest.txt; red_actual_callback_042.json reproduces zero translations through the actual extracted 041 callback. benchmark_final_042/reachable_summary.json records 12/12 matching frozen digests across three horizons, 1161 pairs/method and 2160 blocks. Reachable integrated runtime: 22.3428441 s, peak Job 140689408 bytes. dense_unique_holder_042/report.json records 40/64/64 retained candidates, 1512 pairs/method, 2664 blocks, 30.4154687 s and peak Job 172740608 bytes. At H=2/5 the fixed dwell/grid constraints permit only four one-pass schedules per ten teammates (40); two-pass schedules are unavailable. No parameters were changed.

The earlier dense fixture was rejected with INVALID_HOLDER_ID:None, preserved in benchmark_final_042/dense_full.json; its benchmark launcher exited 1. The separate dense fixture places teammates 0.55--0.58 m from the stationary holder and the ball exactly at the holder, satisfying the unchanged 0.5 m holder margin. The diagnostic empty run reports a non-null Python heap peak separately. These are synthetic toy engineering results, with no claim of physical football success.

Limitations preventing a full READY claim: the observed HEAD is 0d60361e9eec379898cbb2bb67270901d7c1c41c, while the handoff names 45337adf42b6a40a453b9628059c8e3caf78fc55; no Git mutation was performed. Coverage tooling is absent and installs prohibited, so 80% coverage is not claimed. Preservation is source-scoped: all 148 pre-run source/marker hashes, 50 declared READY files, 28 runtime dependencies and 90 source entries from the prior preservation manifest are checked. The full historical 5899-file audit was not rerun because it includes prohibited real tracking/cache paths. Pre-existing acceptance evidence is read only, not independently recertified here. Additional exhaustive first-action/endpoint bound reconstruction cases remain outside this localized test set.
