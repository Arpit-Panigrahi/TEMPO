# R08-A: GO for V2 regression and scoped preservation

Full unchanged V2 suite: **91 passed, zero failures/skips, exit 0**, pytest 17.98s; subprocess 20.48s. Both prior allowlist failures passed by name and JUnit result: `test_idsse_oracle_detects_corruptions_and_cli_exits` and `test_cli_integrity_failure_nonzero`. One StarletteDeprecationWarning about httpx/TestClient retained; stderr empty. Coverage not measured or claimed.

Actual command:

`C:\Python314\python.exe -B -m pytest v2/tests -vv -p no:cacheprovider --basetemp=C:\Users\arpit\Desktop\fcie\v2\experiments\reports\v2_001b\rton_final_037_v2_regression --junitxml=C:\Users\arpit\Desktop\fcie\v3\rton\acceptance\final_037_v2\run1\v2-results.xml`

The fresh basetemp was absent and canonical within validator-approved `v2_001b`, with no reparse/symlink/junction ancestors. The unchanged validator allowlist was inspected. Authorized synthetic XML/CSV, corruption and disk-cache fixtures remain in `C:/Users/arpit/Desktop/fcie/v2/experiments/reports/v2_001b/rton_final_037_v2_regression`. No previous basetemp was reused or deleted. TestClient is in-process; browser Node tests use mocked fetches. No server/network invocation or actual-match loading was needed.

## Preservation verdict: GO within enumerated scope

- Historical: **5,451/5,451** authoritative unique paths matched before and after, including all eight formerly skipped large files. Reused R07 inventory exact expected hashes and approved after/freeze overrides; zero conflicts. The 4,850 + 598 + 11 base records overlap by eight paths. Older superseded pre-hashes were not treated as drift.
- Latest: independently extracted 191 records from five manifests, plus 6 oracle and 274 protected records: **471 overlapping records / 465 unique paths**, all match before and after. The independent extraction agrees with the prior normalized expectation.
- Frozen oracle: **6/6**; protected legacy: **274/274**, both passes.
- Expanded source/evidence union: **5,776/5,776** before and after, **zero drift, missing files or skips**. Candidate source stability GO; named integration/physics certified entrypoints, baseline production adapter and quality adapter remain unchanged. Counts overlap and must not be added.
- Each pass streamed **1,366,122,305 bytes**, below its separate 2 GiB limit; pre 51.63s, post 36.30s, below 5 minutes each. Total 2,732,244,610 bytes below 4 GiB. Raw files were read only as opaque SHA-256 byte streams.
- HEAD before/after: `45337adf42b6a40a453b9628059c8e3caf78fc55`. Existing dirty workspace preserved.
- Metadata comparison across test execution: **0 modified, 0 removed existing files**; 264 additions, of which three are concurrent R08 empirical-owned additions documented in write-scope-review.json. All remaining additions are this audit's evidence or authorized synthetic fixture subtree. No observed outside-scope changes attributable to tests. Metadata auditing excludes .git, node_modules, secret-named files and link directories, and cannot establish absence of transient writes; no whole-repository preservation claim.

## Evidence and limitations

All paths below are relative to this delivery directory:
- `run1/v2-regression.json`: exact argv, process exit, full stdout/stderr, elapsed runtime.
- `run1/v2-results.xml`, `named-test-results.json`: all 91 results and explicit prior-failure closure.
- `run1/pre.json`, `run1/post.json`, `run1/summary.json`: actual hashes, budgets, exact group comparisons and empty drift/skip lists.
- `latest-471-verification.json`: independently reconstructed overlapping manifest checks.
- `run1/metadata-pre.json`, `run1/metadata-post.json`, `run1/metadata-delta.json`, `write-scope-review.json`: observed filesystem scope.
- `run1/head-*.json`, `run1/status-*.json`, `run1/path-safety.json`: HEAD, dirty status and target checks.
- `audit.py`, `attempt0.json`: retained helper failure (`KeyError: files`) before any tests/hash pass. `audit_v2.py` handles the actual manifest shapes and completed exit 0; `execution-completion.json` records that command/output. No code/test/manifest repair was made.

Discovery commands and output are in the conversation tool transcript; substantive audit/test commands and outcomes are persisted above. No V3 full rerun, scientific acceptance reclassification, empirical execution, forecast study, installs, git mutation, subagents or external transfer. Prior candidate_report.json still contains final_acceptance=false alongside the separately policy-qualified accepted synthetic result; unchanged here. This GO closes engineering regression/preservation only and does not authorize a pilot or certify real trajectories.

Self-evaluation (1?5): accuracy 4 (hash/test evidence explicit; metadata cannot detect transient writes); completeness 4 (all requested gates pass; discovery transcript not duplicated in full); clarity 4 (overlapping counts separated, detailed inventory remains large); actionability 5 (GO and retained exact evidence); conciseness 4 (audit detail necessary but longer than summary). Average 4.2. Future improvement: use a tested manifest-schema reader and automatic discovery-command transcript capture. Would the user agree: likely on gate closure; no claim of independent review.

STOP. No further execution authorized by this delivery.
