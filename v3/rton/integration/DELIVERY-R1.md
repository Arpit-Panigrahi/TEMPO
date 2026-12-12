# Batch03.2 R05-A-R1 delivery — synthetic preparation only

Status: delivered versioned candidate; NOT final acceptance. One frozen-oracle input-contract disagreement remains, explicitly isolated. No oracle or legacy source/test changes.

## Public contract
New production callers use `v3.rton.integration.certified_v1_1`:
- `evaluate_execution(plan, world, config, *, flight_check=check_flight, control_check=check_control)`
- `evaluate_network(plans, worlds, config, *, flight_check=check_flight, control_check=check_control)`
Defaults are actual production physics. Optional callbacks support injection tests; a malicious callback that lies with a well-formed VALID result is not independently proven correct. Production modules import only engine/physics and stdlib. `verify_r1.py` and tests are verification-only and import frozen oracle/acceptance read-only.

`engine.sequence` remains byte-identical historical RTON-toy.1, including incompatible historical declaration expectations; it is not the new public entrypoint. `engine.contract_v1_1` validates declarations before delegating unchanged closed-interval composition mechanics with guarded callbacks. No status is translated after geometry to satisfy the oracle.

Malformed configuration, exact input, self-pass, negative release/receive, unknown declared actors and duplicate valid plan/world IDs raise ValueError. Corrupt world objects/IDs/paths or unsupported player velocity return UNKNOWN. Invalid world IDs receive collision-avoiding synthetic labels in network output, with original positional world_index retained; invalid ID values are not copied into certificates. Complete declarations with impossible nonnegative order, chain, team, dwell, flight or control return INVALID. Exact input parser accepts ints/Fraction/rational strings, rejects floats/bools for geometry. Empty plan lists are allowed with validated configuration and nonempty worlds. Config and roster use the existing dict-based schema; arbitrary Mapping implementations are not promised.

Callback exceptions deriving from Exception (including RuntimeError, MemoryError, TimeoutError), malformed status/reason/evidence and float/non-JSON evidence become UNKNOWN with a generic reason; exception detail is not emitted. KeyboardInterrupt/SystemExit propagate. All closed intervals still execute, so a later certified INVALID overrides an earlier UNKNOWN. This is intentionally different from the frozen reference's injected-callback shortcut.

Networks retain deterministic plan-major/world-minor pair caps, complete pair certificates, exact canonical first-action descriptors, per-plan/world status mappings, ID witnesses/counterexamples, and coordinate-deduplicated E/R/worldwise bounds. `first_action_bounds` is the authoritative new canonical descriptor/set output; `endpoint_bounds` is retained historical count output. `per_plan.E_status/R_status` are direct aliases, with no status transformation. All same-slope redundant knots are removed in the new key, including within nonaffine paths; equivalent rational strings normalize exactly. Reasons are descriptive and need not match oracle text.

## Verification and actual outcomes
All commands run from C:/Users/arpit/Desktop/fcie. HEAD was 45337adf42b6a40a453b9628059c8e3caf78fc55; status dirty. Root instructions and prior delivery/raw failure reviewed; no nested v3 AGENTS.md found. Read acceptance plan/harness without running its combined acceptance or V2 commands. Six oracle hashes matched supplied values; all 15 original Batch03 manifest entries matched. Captured 31 preexisting owned/oracle files in r1_evidence/pre.json.

Test command pattern (PYTEST_DISABLE_PLUGIN_AUTOLOAD=1):
`python -B -m pytest -p no:cacheprovider -c v3/rton/physics/pytest.ini --noconftest --basetemp=v3/rton/integration/r1_evidence/TEMP TESTS`
- TEMP tmp-red, TESTS integration/test_contract_v1_1.py: exit 2, collection failed before entrypoint existed.
- tmp-green, new tests + physics/test_primitives.py + engine/test_sequence.py: exit 0, 54 passed.
- tmp-red2, new tests only: exit 1, 2 failed/17 passed (bad world identity and missing canonical endpoint evidence).
- tmp-green2, all three files: exit 0, 56 passed.
- tmp-red3, new tests only: exit 1, 1 failed/27 passed (corrupt float ID leaked into UNKNOWN evidence).
- tmp-final, all three files: exit 0, 65 passed =20 physics+17 legacy engine+28 versioned tests. Logs and process exit files retained. PowerShell wrappers exited 0; recorded process exits are authoritative.

Exact repeatable focused command:
`python -B -m pytest -p no:cacheprovider -c v3/rton/physics/pytest.ini --noconftest --basetemp=v3/rton/integration/r1_evidence/NEW_UNIQUE_TEMP v3/rton/integration/test_contract_v1_1.py v3/rton/physics/test_primitives.py v3/rton/engine/test_sequence.py`
Use a fresh temp/log destination when independently repeating.

Raw requested production CLI, run initially and after final changes:
`python -B -m v3.rton.oracle.integration_spec --physics-module v3.rton.physics.primitives --engine-module v3.rton.integration.certified_v1_1`
Both exit 1: malformed_plan_5 expects ValueError. Original R05 raw failure remains untouched. Current logs: r1_evidence/raw-cli.txt and final-raw-cli.txt.

Full fail-continuing independent comparison:
`python -B -m v3.rton.integration.verify_r1`
Exit 1 (both runs), 15/15 primitive production comparisons, 36/37 actual candidate engine comparisons, 34/34 additional network comparisons (2 adversarial +32 seeded). Full expected/actual output is in comparison.json; final-comparison-log.txt summarizes counts. The frozen harness is fail-fast: verifier callbacks collect actual candidate vs independent oracle output, then return oracle results solely to enumerate subsequent cases. Harness enumeration counts are discarded, NOT reported as candidate passes. The mismatch remains recorded and forces exit 1. Comparison uses plan/world IDs, per-plan canonical key IDs, exact coordinate sets and worldwise bounds, quantifiers and cap counts; no sorted-count-only parity claim. Verification script writes comparison.json and should be given a new output location before independent reruns if append-only evidence retention is required.

New tests additionally cover callback exceptions/malformed/float evidence, unknown-before-invalid conjunction, ID duplication, malformed declaration inputs, corrupt world quality flags, explicit all-opponent inclusion/closed initial contact, cap order and witness provenance, redundant rational knots, distinct endpoint counts, and exact independent primitive minima/time/contact evidence for C1/C2/tangent cases.

`python -B -c` importlib.util.find_spec checks for coverage and pytest_cov: exit 0, both absent; no coverage percentage asserted or installation made.

## Remaining differences and acceptance harness findings
- Frozen malformed_plan_5 (second passer not first receiver): oracle ValueError; RTON-toy.1.1 candidate INVALID per owner clarification. All 37 cases were visited, not stopped at this mismatch.
- Oracle also rejects nonnegative reversed/zero flight intervals, receive beyond horizon, and overlapping second release as declaration errors. Candidate follows clarified impossible timing/order => INVALID. These are inspected policy differences, not all represented in the 37 cases. Negative times/self-passes now agree. Oracle nonempty-plan restriction differs from candidate empty-list support; nonempty worlds required by both.
- R05 acceptance primitive adapter assumes min_dist_sq/argmin_t; production uses distance_squared/time. Its legacy network adapter expects first_action mappings, coordinate lists and worldwise mappings; frozen legacy engine emits tuple descriptors, integer counts and worldwise lists. Neither acceptance nor oracle was changed. New canonical network output uses the adapter's canonical branch successfully for the 34 extra cases. Primitive evidence comparisons use explicit field mapping in the new test.
- No full acceptance/quality/V2 run, no 80% coverage claim, no empirical/novelty/real-world/causal/robustness claims. R05-B quality gate untouched. Concurrent writers may still be active.

## Preservation and self-review
No modifications outside exclusive physics/engine/integration; no git mutation, installs, downloads, network, raw match processing, servers, secrets, subagents. Original reports/manifests retained. Post manifest records hashes and absent-before paths; preexisting files checked against captured hashes. No whole-repository preservation claim: external baselines were not rehashed in this task.
Self-evaluation: accuracy 4 (retained outputs, one explicit disagreement); completeness 3 (candidate delivered, parity blocked by contract difference; coverage unavailable); clarity 4 (versioned entrypoint and legacy distinction documented); actionability 4 (repeatable commands, rerun output must be redirected for append-only evidence); conciseness 3 (detailed evidence needed for handoff). Average 3.6. Priority: owner reconcile remaining chain/timing oracle policy, then independent supervisor acceptance after all writers stop. Explicit stop at this delivery.
