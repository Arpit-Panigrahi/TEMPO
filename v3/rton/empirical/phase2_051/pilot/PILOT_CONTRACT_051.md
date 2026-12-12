# Pilot contract 051

D supplies independently pinned G and A marker SHA-256 digests, a D source admission seal and its separately trusted digest, an explicit index directory, a fresh output directory, and a D-owned approval exchange directory. The real CLI denies missing admission before opening the index. Only IDSSE DFL-MAT-J03WMX is accepted.

The worker writes one canonical request to `<output>/<rank>/<horizon with underscore>_request.json` after rebuilding the frozen eligible prefix and enumerating the proposal. D must independently verify the admitted source, prefix and receipt, selection identity, exact candidate order and ledger, all worlds, configuration, caps and expiry. The request includes the canonical world and candidate strings and prefix. Publish `<exchange>/<request SHA-256>.json` by atomic rename. The response is canonical JSON with exactly `request_sha256` and `approval_json` fields. The latter is the exact 050 approval string issued by D. The exchange is an independently controlled trust channel supplied by D. The runner writes no files there. Approval wait consumes the same 60-second anchor budget. Missed deadlines yield durable partial/UNKNOWN results and no retries or reserve promotions.

Selection, online and posthoc are separate invocations. Online binds frozen selection. Posthoc binds a separately supplied exact online seal and A posthoc access digest before reading future rows. Full integrity verification of the derived database is D's offline admission responsibility. Online only reads indexed causal windows.

The sealed A release is BLOCKED. Its only authorized tracking read stopped at byte offset 332 with `UNEXPECTED_TRACKING_LAYOUT`. It read 65,536 bytes and released no manifest. The real selection, online and posthoc stages therefore remain blocked. The fixture worker uses synthetic provenance.

## D invocation

From the repository root use `python -B -m v3.rton.empirical.phase2_051.pilot.cli_051 <stage> <arguments>`.
Each stage takes `--index`, `--output`, `--admission`, `--admission-sha256`, `--access`
and `--access-sha256`. Pass absolute paths. The index is an A-owned directory
under `phase2_051/source`. Selection creates the output root.
Tactics and posthoc use that root. Output, index and exchange must be disjoint.
Use canonical compact sorted JSON without a trailing newline for digest-pinned
execution inputs.

- `selection` authorizes A purposes `rank` and `prefix` with a prefix window for
  each R07 grid snap. A clock key tuple is `(period, frame, cutoff_us)`. The 050
  grid snaps forward within 40 ms on a period-local five-second grid. Freeze
  all eligibility records before any proposal. The output `selection_status.json`
  names the trusted selection digest if complete.
- `tactics` additionally takes `--selection-sha256` and `--exchange`. A access
  permits only the frozen primary prefixes. Each anchor gets a unique output
  directory. Compare the requested prefix and receipt with independent bounded
  reads, and independently verify the rederived world and ordered candidate
  payloads. Responses must bind the exact request SHA-256, have a valid Unix
  interval ending no more than 60 seconds from validation, and authorize caps
  of 576 pairs and 1152 blocks. The individual Job deadline remains authoritative.
- `posthoc` additionally takes `--online-sha256`, `--decision`, and
  `--decision-sha256`. D supplies A decision schema
  `rton.empirical.source_posthoc_decision.v051` with `source`,
  `online_sha256`, and `windows`. List every frozen primary in order for the
  three horizons 400000, 1000000, 2000000, as
  `[period, frame, cutoff_us, horizon_us]`. A posthoc access binds the
  decision digest and its explicit `posthoc` windows.

The D source admission object has exactly the following keys.

| Key | Value |
| --- | --- |
| schema | `rton.empirical.source_admission.v051` |
| match_id | `DFL-MAT-J03WMX` |
| kind | `idsse_tracking_measurement` |
| index | Resolved absolute derived index directory |
| governance_sha256, source_marker_sha256 | Independently verified G and A READY marker hashes |
| manifest_sha256, source_binding | A manifest hash and full exact 050 SourceBinding JSON object |
| index_wall_s, index_source_bytes | Verified A elapsed seconds and logical input bytes |
| offline_wall_s | D offline verification elapsed seconds attributable to preparation |
| offline_verified, pitch_verified | Literal true after D verification |
| checksum_resolution | `official_verified` or `authorized_policy_resolution`, based on D's evidence for R09 BL-2 |
| checksum_resolution_sha256 | Independently verified resolution evidence digest |
| expires_at | Integer Unix seconds |

Purpose-specific A access uses `rton.empirical.source_access.v051` with
`source`, `issued_at`, `expires_at`, `purposes`, and `windows`.
Prefix window arrays are `[period, frame, cutoff_us]`. Posthoc uses the four
element version and includes `decision_sha256`.

CLI exit 2 reports denial or an integrity failure. Exit 3 reports an incomplete
selection or posthoc stage. A sealed online run can exit 0 with zero
complete nonempty anchors. Read `online_report.json` for the exact status.

Canonical horizon filenames are `2_5_request.json`, `1_1_request.json`, and
`2_1_request.json`. A request is published by rename from a pending path.

Selection records the logical source payload byte total and a digest for
`prefix_receipts.jsonl`. The receipt ledger contains exact row keys, hashes
and byte counts. The rank scan reads index keys. Incomplete selection leaves
the untested candidate tail unknown. Online decisions use the unchanged
043 durable journal and frozen 050 witness and cap summaries. When a
candidate universe is generated, unevaluated cells remain UNKNOWN. Posthoc
reads only primary windows authorized by the separate D decision. It uses
the frozen 050 40 ms grid and reports absent time and player slots.

The fixture responder independently recomputes synthetic 050 proposals.
The real worker accepts the exact response from the D-owned exchange.
Its read authorization also depends on the verified G closure, A marker,
index manifest, frozen selection and expiring purpose-specific access.
Only an independently admitted, sealed source can proceed through that route.

## Verification

Before sealing, run `python -B v3/rton/empirical/phase2_051/pilot/verify_051.py`
from the repository root. It creates a unique owned scratch path, disables the
pytest cache provider, and merges parent and synthetic Job worker line hits.
The real denial and corrupted posthoc seal are tested with the production
worker. The source denial test pins G and A's exact markers. The synthetic
fixture completes one primary, all three horizons, both methods, and all
three posthoc windows. A separate fixture worker reaches a bounded approval
timeout and its 043 journal replays without any inferred evaluation.

The first, denser fixture exceeded the 60-second anchor limit after durable
progress. The complete-path fixture uses wider spacing to reduce the exact
evaluation load. The denied source and the timing fixture provide different
evidence. Workstream C opened zero real tracking payloads.

| Axis | Score | Evidence |
| --- | ---: | --- |
| Accuracy | 4/5 | The fixture checks the exact 050 proposals and paired forecasts. Real physical page isolation remains unverified. |
| Completeness | 3/5 | The runner and exchange are covered with synthetic data. A's one-shot layout rejection prevented real execution. |
| Clarity | 5/5 | The CLI, admission object, receipt, response, and stage seals specify the independent workflow. |
| Actionability | 4/5 | D can verify the sealed artifact and distinguish source rejection from fixture outcomes. Real execution requires an independently admitted index. |
| Conciseness | 5/5 | The contract contains operational details and the marker contains hashes and outcomes. |

