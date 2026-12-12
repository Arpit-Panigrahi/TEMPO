# Batch 03.3 baseline adapter individual delivery — incomplete verification

Synthetic RTON-toy.1.1 only. Not final acceptance. No empirical, novelty, real-world robustness or pass-success claim.

## API and implementation

`v3.rton.baselines.production_adapter.compare_production(plans, worlds, config, *, max_pair_checks=None, max_block_checks=None)` calls the existing comparator with trusted production block certificates. Default pair budget is config.max_pair_checks; explicit zero budgets are supported. Separate block budget counts attempted block certificates, not primitive checks. Output retains tagged tuple world keys and all witnesses. `to_json_safe(output)` converts world mappings into records with explicit tagged world_key arrays; sample.json retains full evidence.

Block 0 selects initial control, flight 0, and full control interval 1 (midhold or one-pass final hold). Block 1 selects flight 1 and final control. The candidate public execution API performs full world/CV/roster and declaration validation for each attempted block; callbacks select only its intervals without modifying paths, absolute times, holders or worlds. Neutral callbacks for the other block are labeled outside this block. Full production evidence therefore includes these labeled neutral checks; they are not independent geometry certificates. Uses public contract validation and exact_json helpers; no private engine dependency or production oracle import.

Confirmed comparator integration defect: its early declaration INVALID bypassed the candidate's corrupt-world UNKNOWN precedence. Added opt-in declaration_check and allow_empty arguments, leaving historical defaults intact. Adapter validator validates syntax and leaves contradictions to the candidate after world validation. Original 190 tests remain byte-identical and pass. Comparator is the sole modified preexisting file.

Strict rational gate mirrors the specified grammar without importing oracle. Candidate currently accepts underscore-containing Fraction strings; adapter rejects them. This is an explicit input-policy discrepancy, not mathematical parity or a sibling fix. No numerical tolerance is substituted for contact radius.

## Actual verification

HEAD read-only check: 45337adf42b6a40a453b9628059c8e3caf78fc55. Root AGENTS and delivery documents read; rg found no nested AGENTS (exit 1 for no matches). Python preflight exited 0. Initial pre.json erroneously compared hash strings to acceptance metadata dictionaries; retained as failed verification evidence. pre-corrected.json extracts sha256 correctly: zero mismatches across 352 records (overlapping inventories), including all six frozen oracle files. Post-existing rehash found only comparator.py changed. No claim to rehash the historic 5443 inventory or eight large files.

All test commands used PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 and:
`python -B -m pytest -p no:cacheprovider -c v3/rton/baselines/pytest.ini --noconftest --basetemp=v3/rton/baselines/r033_evidence/TEMP TESTS`

- TEMP tmp-red; TESTS v3/rton/baselines/test_production_adapter.py; red.txt; process exit 2 (missing adapter), wrapper exit 0.
- TEMP tmp-green; TESTS v3/rton/baselines/test_production_adapter.py v3/rton/baselines/test_comparator.py; green.txt; process exit 0, 199 passed.
- TEMP tmp-final; same TESTS; final.txt; process exit 0, 231 passed = original 190 plus new 41.

Tests cover actual production candidate joint status by world ID, hidden-info and latent fixtures, exact seeded opponent translations (24 seeds), matched pair attempts, separate block cap, strict malformed rational inputs, empty plans, duplicate IDs, corrupt world precedence and five independently explicit oracle policy divergences (zero/reversed/beyond-H/overlap/chain). Sample output generated with python -B, exit 0. All creation commands exited 0. Earlier reads are recorded in the tool transcript; one combined read was truncated. No full acceptance or V2 suite run. Historical 315 was separate passing runs, not this run; historical candidate comparison remains raw 36/37, primitives 15/15, additional keyed networks 34/34. Not rerun or relabeled here.

## Remaining verification gaps — do not accept as complete

The requested independently derived partition-sensitive fixture, dedicated one-pass production identity, held-ball drift/near-boundary production cases, exhaustive malformed callback tests of this adapter, and separate injected-UNKNOWN policy comparison have not been added. Original comparator tests cover some algebra/callback behavior, but do not replace those production-path tests. No blanket equality with frozen independent-edge relaxation is claimed: its midhold belongs to edge 1, ours to block 0. Complete-matrix joint VALID implies relaxed VALID algebraically; partial matrices do not establish complete geometry coverage. No coverage measurement (tooling unavailable; no installation). This individual delivery provides a working adapter with partial requested verification, not a finished acceptance package.

No git mutation, deletion, network, installations, raw-match processing, secrets, servers, subagents, quality/harness edits or non-owned writes. Old reports preserved. Manifest excludes itself. Stop at this delivery.

Self-evaluation: accuracy 4 (actual logs and explicit gaps); completeness 2 (named required fixtures remain); clarity 4 (partition and caps specified); actionability 4 (API, logs, sample and commands); conciseness 4 (audit detail retained). Next improvement: complete the missing dedicated production fixtures before supervisor acceptance.
