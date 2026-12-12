# Pilot contract 052

D owns real execution and the approval exchange. C verifies with synthetic inputs.
The bridge reuses the sealed 051 stage runners, Job watchdog, worker actions,
receipt checks and proposal exchange. D can reuse
`phase2_051.acceptance.proposal_051.approve_request` for proposal verification.
The proposal and response wire formats are unchanged.

From the repository root, D invokes the following with absolute paths and
independently held SHA-256 values. Invoke only after A and C publish their READY
markers and D completes offline source verification.

```powershell
python -B -m v3.rton.empirical.phase2_052.pilot.cli_052 selection --index $Index --output $Output --admission $Admission --admission-sha256 $AdmissionSha --access $SelectionAccess --access-sha256 $SelectionAccessSha
python -B -m v3.rton.empirical.phase2_052.pilot.cli_052 tactics --index $Index --output $Output --admission $Admission --admission-sha256 $AdmissionSha --access $TacticsAccess --access-sha256 $TacticsAccessSha --selection-sha256 $SelectionSha --exchange $Exchange
python -B -m v3.rton.empirical.phase2_052.pilot.cli_052 posthoc --index $Index --output $Output --admission $Admission --admission-sha256 $AdmissionSha --access $PosthocAccess --access-sha256 $PosthocAccessSha --online-sha256 $OnlineSha --decision $Decision --decision-sha256 $DecisionSha
```

The Python entry point is `cli_052.run(request, output)`. Request keys are the
CLI names with underscores and `task` for the stage. Exit 2 denotes denial or
integrity failure. Exit 3 denotes incomplete selection or posthoc. Inspect the
sealed online report for completed, incomplete and nonempty anchors.

Use the exact 051 admission fields with schema
`rton.empirical.source_admission.v052`, the 052 A marker and manifest, 051 G
marker, and `checksum_resolution=authorized_policy_resolution`.
`checksum_resolution_sha256` is the sealed D diagnostic/index policy SHA-256.
D must verify the historical full local SHA, publisher checksum unavailability,
measurement semantics and local provenance before issuing admission. D includes
its offline verification wall time in the combined preparation budget. Use the
052 A contract for source access and posthoc decision schemas. All stage inputs
use canonical compact UTF-8 JSON. The source binding remains the exact 050
SourceBinding with kind `idsse_tracking_measurement`.

Use the 051 contract for frozen selection, request filenames, response timing
and posthoc window ordering. Approve only the exact independently verified
proposal for the frozen selection, receipt, source, prefix, context, horizon,
plans, worlds, configuration and caps. The 60-second clock starts before the
worker launch and includes approval. Keep durable incomplete results and
UNKNOWN cells. Reserve ranks are frozen and are never promoted.

Selection access uses exactly purposes rank and prefix and windows keyed by
prefix. Tactics access uses only prefix with the selected primary windows.
Posthoc access uses only posthoc, with the decision digest and authorized
anchor-horizon windows. Access expiry must fit within the admission interval.

## Sealed source disposition

A's only 052 index attempt stopped with TRACKING_PAYLOAD_ROLE at parser byte
332 while validating the tracking envelope's MetaData Type. The single read
consumed 65,536 bytes. The source marker records a null manifest and an
unverified full historical SHA-256. This pilot is compatibility-only. The
real CLI cannot authorize selection, tactics or posthoc against that marker.

The targeted tests exercise the sealed A reader with an A-built synthetic
index, marker and manifest tampering, conditional admission and purpose-bound
access, the frozen D approval verifier, the actual 052 Job worker's denial
and posthoc seal rejection, and a Job timeout with replayable partial evidence
from the frozen synthetic fixture worker. C opened zero real payloads,
including zero derived SQLite opens. No runtime or scientific changes were
needed for the compatibility bridge.

| Axis | Score | Evidence |
| --- | --- | --- |
| Accuracy | 5/5 | The blocker matches A's sealed parser receipt and null manifest. |
| Completeness | 4/5 | Compatibility is tested. The real path depends on a source admission that A's blocked pass could not supply. |
| Clarity | 5/5 | The stage invocations, schema versions and exit behavior are explicit. |
| Actionability | 4/5 | D can verify the compatibility seal and record the failed real gate. |
| Conciseness | 5/5 | The delivery, invocation and test scope fit in one contract. |
