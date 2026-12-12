# R15/051 source delivery

**Real source release BLOCKED.** Governance approved one bounded offline indexing pass for the independently pinned standalone tracking file. The parser rejected the XML structure at byte offset 332 with UNEXPECTED_TRACKING_LAYOUT. It read one 65,536-byte chunk from one source open. Zero event files, match-information files or caches were opened. No derived index manifest was released. There were zero real rank enumerations, prefix windows, selection checks, evaluated anchors and posthoc windows under this source handoff.

The Windows Job ran for 0.529339 seconds including launch and cleanup. Its reported peak commit was 770,932,736 bytes with zero active processes on completion and worker exit 1. The earlier launcher process failed its Win32 membership check before governance revalidation, source open or latch creation. The check had used ctypes' default integer return type for a Windows handle. The launcher signature was corrected and startup recovered before the first and only source read. Both artifacts and the one-pass lock are retained. The partial SHA-256 covers only the first 65,536 bytes. The full historical local hash was never verified, and publisher checksum verification remains outstanding.

The source code implements the documented FrameSet fixture grammar, streaming SHA-256 and exact XML source offsets, disk-backed grouping, anonymized slots, conditional model-prefix output, outcome-blind key order, bounded dual-cutoff logical reads and purpose-bound access. Fixture tests exercised exact integration with the frozen 050 model, future mutation without causal coordinate changes, negative XML and clock cases, mask and ball handling, and rejected provenance and decision seals. The future-mutation test initially expected the full source-row digests to match even though variable-width edits shifted the byte offsets inside later FrameSets. Its corrected assertions require identical causal model rows and logical read keys while retaining layout-sensitive provenance digests. Real pitch/clock/entity semantics and physical window isolation remain unverified for the authorized file.

The SourceBinding API and access contracts are in [SOURCE_CONTRACT_051.md](SOURCE_CONTRACT_051.md). Machine evidence is in [scan.json](startup_recovery_051/scan.json) and [job.json](startup_recovery_051/job.json). Historical source license, citation, attribution and release conditions are recorded in [governance](../governance/GOVERNANCE_CONTRACT_051.md).

## Self-evaluation

| Axis | Score | Evidence |
| --- | ---: | --- |
| Accuracy | 4 | Audit binds exact bytes and parser offset. The differing element name was not recorded. |
| Completeness | 3 | Source adapter and guard were tested. The layout rejection prevented full-source verification and a real index. |
| Clarity | 5 | Startup failure and the single actual source read have distinct evidence. |
| Actionability | 4 | The contract and parser offset identify the gate. Any new real-byte attempt requires fresh authority. |
| Conciseness | 5 | Source release status and independent blockers are listed once. |

Overall 4.2/5. The highest-impact improvement would be an independently retained schema specimen covering the XML envelope and non-frame elements. It would allow the parser grammar to be checked against the actual layout before an authorized pass. The machine evidence supports the user's distinction between a tested source implementation and admitted real data.
