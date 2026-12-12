# Pilot contract 050

The file-backed synthetic runner uses the sealed A and B modules and the 043
durable checkpoint format. This workstream performed zero real source opens.

## Invocation

Run from the repository root. The source directory must contain a separately
prepared A-format synthetic tracking file and its sealed index. Use a fresh
output directory disjoint from that fixture and outside the sealed package.

```powershell
python -B -m v3.rton.empirical.phase2_050.pilot.cli_050 --synthetic --match-id synthetic_pilot --source-root <absolute-fixture-directory> --source-sha256 <tracking-sha256> --index-sha256 <sidecar-sha256> --output <fresh-output-directory>
```

Exit 0 reports synthetic completion. Inspect the report for anchor shortfalls,
timeouts and posthoc attrition. Exit 2 is a blocked request or integrity failure.
Exit 3 reports an interrupted selection with the checked count and known ranks.
Python callers can use `runner_050.run_pilot(spec, output)` with `mode`,
`match_id`, `source_root`, `source_sha256` and `index_sha256`.

## D handoff and real disposition

`--real` exits 2 before any source access. The parser reserves
`--phase1-approval`, `--source-approval` and `--model-approval` for governance
and exact approval evidence. Supplying paths does not open those files or admit
the pilot. A's real allowlist is empty. R10 requires an approved event-free
source policy and source/context sign-offs. B requires independent exact
model approval against the admitted prefix and proposal. The Phase 1 technical
PASS and formal NO-GO remain recorded separately. No explicit rule making
formal closure a prerequisite for source indexing was identified in A's
preflight. The source and model prerequisites independently block real access.
A subsequent admitted integration needs a real adapter contract and a reviewed
exact approval flow before D can execute from this package.

## Outputs

- `eligibility.jsonl` records each completed prefix check. `selection.json`
  records the five-second grid, missing snaps, index row count, exclusions,
  exact checked count and frozen ranks. The rank is SHA-256 of the R07 UTF-8
  template with three literal pipe separators and the actual source frame ID.
- `online.jsonl` appends each online decision and binds its journal and forecast
  state hashes. `online_freeze.json` binds that ledger to the frozen selection.
  Per-anchor `decision.json` describes the exact acknowledged matrix. Incomplete
  enumeration leaves the universe unset. Uncomputed cells of a generated
  universe remain UNKNOWN.
- `posthoc.json` reports stationary vs CV ADE on identical complete player
  trajectories and FDE on identical valid endpoints. It uses a distinct Job,
  verifies the online and selection seals before future reads, and scores the
  sealed nominal states. Missing future slots affect forecast coverage.
- `report.json` binds all stages and reports elapsed time, Job commit peaks,
  CPU time, logical I/O, complete anchor counts and primary shortfall. For
  synthetic read rejections after the adapter has begun reading but returned
  no receipt, the prep byte count is marked as a conservative upper bound.

The accepted 043 watchdog fixes its launched module to Phase 1. The additive
050 watchdog retains its launch/assignment/timer/batch-ACK loop with a versioned
050 worker, and calls the unchanged 043 frame, cleanup and Job helpers. All
three horizons and both methods share a single 60-second anchor budget. The
synthetic runner's 20-minute preparation budget starts at index loading.
Synthetic fixture construction is a test setup step. For prospective real
admission the 20-minute prep limit must also include A's indexing duration.
The pilot limit is 30 minutes, the separate forecast limit is five minutes,
and each worker runs under a hard 2 GiB Windows Job cap. There are zero retries
and zero reserve promotions.

Forecast and finite geometry outputs are descriptive and conditional. They
do not identify real possession, actual success of an unchosen plan, calibrated
probability, tactical effectiveness, superiority, or causal effects.

IDSSE attribution goes to Bassek, Rein, Weber and Memmert (2025), Scientific
Data 12, 195 and DFL / Sportec Solutions AG. Published under CC BY 4.0.
Publisher checksum remains unverified. [Article](https://doi.org/10.1038/s41597-025-04505-y) · [Dataset](https://doi.org/10.6084/m9.figshare.28196177)

## Delivery self-check

| Axis | Score | Evidence |
| --- | --- | --- |
| Accuracy | 4/5 | Repeated Windows Job runs reproduced the tactical matrices and forecast metrics. Rejected windows without an adapter read receipt have bounded byte estimates. |
| Completeness | 3/5 | The sealed synthetic adapters exercise the end-to-end path. The real adapter and independent approval flow remain blocked. |
| Clarity | 5/5 | This contract documents the source arguments, exit codes, output seals, and real blocker. |
| Actionability | 4/5 | D has the synthetic CLI and reproducible tests. A real invocation remains gated by source and model admission. |
| Conciseness | 4/5 | The contract carries operational instructions. The marker and evidence file carry measured results. |

Overall 4.0/5. The largest remaining gap is a verified real reader and its
independent source and model admission evidence. Exact byte receipts for
rejected windows would also improve auditability. The scores distinguish
engineering readiness from the empirical gate and reflect the owner's
conditional scope.
