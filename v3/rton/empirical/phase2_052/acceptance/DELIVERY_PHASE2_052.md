# TEMPO R16/052 independent acceptance

**Phase 2 BLOCKED at source role verification. The real pilot completed 0 of 10 planned anchors. Phase 1 remains formally PASS.**

The early policy allowed one bounded structural diagnostic and one fresh index pass for the exact DFL-MAT-J03WMX tracking XML. Its allowlisted stat still matches the file. The pinned historical local SHA-256 is `d3dd92e509421a6466acb0a083c009035f1751bc5fd9ef42ffa8f20d01cf7d49`. The conditional R09 BL-2 resolution requires the full streaming digest to match, independent source and measurement verification, and exact expiring admission. Publisher checksum remains unverified. [Early policy](DIAGNOSTIC_INDEX_POLICY_052.json) · [Phase 1 closure](../../phase2_051/governance/PHASE1_CLOSURE_051.json)

| Stage | Independent disposition |
| --- | --- |
| Diagnostic | PASS for structural inspection. One open and one 65,536-byte read, 0.779 s, Job peak 770,592,768 bytes, exit 0. |
| Fresh index | BLOCKED at parser offset 332 by `TRACKING_PAYLOAD_ROLE`, one open and one 65,536-byte read, 2.485 s, Job peak 770,871,296 bytes, exit 1. No retry. |
| Full source identity and index admission | BLOCKED. Full historical digest, actual measurement semantics, and real window isolation remain unverified. No released manifest. |
| Selection and tactics | Unrun. No pool or frozen anchors, access token, proposal approval, matched comparison, or strict witness. Zero attempted anchors. |
| Posthoc | Unrun. Zero future windows and no forecast metrics. |

The diagnostic identified the namespace-free `PutDataRequest/Positions/MetaData` element at byte 279 and its `PitchSize` child at byte 333. The index reached the `MetaData/@Type` role check and rejected the supplied label. The fixture used labels inferred from retained source naming. The available structural receipt preserves the attribute name and omits its value, so its semantics remain unresolved. The rejection does not establish event content. Both receipts record zero event and external metadata opens, zero live processes at Job exit, and the same first-buffer SHA-256 as 051. That digest covers only 65,536 bytes. D verified the 12,288-byte staging database hash without querying it and opened zero raw payloads. [Diagnostic verification](diagnostic_verification_052.json) · [Index verification](source_verification_052.json)

A's direct and traced fixture runs passed 32 tests each, with 440/509 executable lines covered (86.44%). D's fresh targeted run passed 12 tests for the unchanged 051 proposal verifier. The earlier 92.5% verifier coverage applies to the same sealed implementation. Fixture evidence covers the observed hierarchy and rejects unknown and event structures. The source contract documents that SQLite can fetch physical pages containing routing metadata or adjacent rows. Bounded logical payload retrieval is a fixture result. [Verifier log](verifier_052.txt) · [Source delivery](../source/DELIVERY_SOURCE_052.md)

C's final fixture run passed nine tests with 97.14% line coverage across the bridge, CLI and worker. No real adapter execution occurred. [Pilot verification](pilot_verification_052.json)

The preregistration preceded tactics. No empirical feasibility, comparative, or forecast claim is supported. The intended inference is finite conditional geometry and descriptive error on a single reused match. The 91 historical scoped code hashes and the approved .gitignore overlay matched. Raw and mixed-cache preservation relies on the earlier seals. [Preregistration](PREREGISTRATION_052.md) · [Preservation](preservation_052.json)

IDSSE attribution follows the retained records for Bassek, Rein, Weber and Memmert, Scientific Data 12, 195 (2025), and DFL / Sportec Solutions AG, CC BY 4.0. Article DOI 10.1038/s41597-025-04505-y. Dataset DOI 10.6084/m9.figshare.28196177.

## Reproduce the targeted verifier check

Run from the repository root using a new scratch path outside the sealed directories. Both real source latches have been consumed.

```powershell
$scratch = Join-Path ([System.IO.Path]::GetTempPath()) ('tempo-052-' + [guid]::NewGuid().ToString('N'))
python -B -m pytest -q -p no:cacheprovider --basetemp $scratch v3/rton/empirical/phase2_051/acceptance/test_proposal_051.py
```

## Delivery self-evaluation

| Axis | Score | Evidence |
| --- | ---: | --- |
| Accuracy | 5 | Independent hashes and Job receipts bind the exact rejection, diagnostic counts and preservation scope. |
| Completeness | 3 | The consumed source pass ended before full validation, so source admission and the pilot are unrun. |
| Clarity | 5 | The element offset and parser failure offset have separate evidence. |
| Actionability | 4 | The role check is isolated. Retained evidence defining the provider's Type marker is missing. |
| Conciseness | 5 | The stage table identifies the real denominators and which measurements exist. |

Overall 4.4/5. Independently retained documentation of the provider's exact role marker would improve the grammar evidence. The assessment reflects the requested distinction between a corrected fixture and a successful real pilot.

