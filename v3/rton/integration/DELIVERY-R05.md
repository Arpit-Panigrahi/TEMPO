# Batch03.1 R05 — blocked integration preparation

HEAD observed: 45337adf42b6a40a453b9628059c8e3caf78fc55. Root was dirty. No final acceptance.

Preflight: read root AGENTS.md, searched v3 for nested AGENTS.md (none); v3/AGENTS.md and v3/rton/AGENTS.md absent. Integration directory did not exist and was created exclusively. Physics/engine directory attributes were Directory (no reparse attribute). All 7 physics and 8 engine Batch03 manifest entries matched SHA256 before execution. Oracle reference hash matched corrected 5517bfba4a812340bc7eecd6496657c8924b9ec563f64c9f2c09d1d2fd0e139a. No baseline for the rest of the repository; no global preservation claim.

## Blocking semantic conflict
Raw requested cross-module CLI exited 1, failing malformed_plan_3: expected ValueError. Frozen oracle fixtures.py lines 579–580 declares self-pass malformed; reference.py rejects it with ValueError. Existing engine test_sequence.py test_invalid_physics explicitly requires INVALID for receiver=a (self-pass), and for release=-1. Oracle also rejects negative release times with ValueError. This is a declaration-status semantic conflict, not output-schema mismatch. The instruction to preserve preexisting tests/semantics and not weaken tests prevents changing those expectations. No adapter was added to conceal this disagreement. Engine also documents chain/team/timing contradictions as INVALID. An owner decision is needed to resolve this baseline contract conflict before implementation resumes.

A separate output schema difference exists: engine returns plans[].E/R whereas oracle harness expects per_plan[id].E_status/R_status. This is suitable for explicit translation, but was not implemented because the earlier semantic conflict blocks the requested gate.

## Actual commands and results
All inspection PowerShell calls exited 0. Manifest verification Python exited 0: physics=7, engine=8, drift=[].

1. `python -B -m v3.rton.oracle.integration_spec --physics-module v3.rton.physics.primitives --engine-module v3.rton.engine.sequence` — process exit 1; wrapper exit 0. Retained raw-cli.txt and raw-cli-exit.txt. Fail-fast harness does not produce a complete engine case report; do not count 37 engine oracle passes.
2. With PYTEST_DISABLE_PLUGIN_AUTOLOAD=1: `python -B -m pytest -p no:cacheprovider -c v3/rton/physics/pytest.ini --noconftest --basetemp=v3/rton/integration/tmp-r05-baseline v3/rton/physics/test_primitives.py v3/rton/engine/test_sequence.py` — exit 0, 37 passed (20 physics +17 engine), retained baseline-tests.txt and baseline-tests-exit.txt.
3. `python -B -c` imported verify_primitives_against_oracle and production check_flight/check_control, ran the former with both production callbacks and wrote its JSON result to primitive-comparison.json — exit 0, 15 primitive comparison cases passed. This is production comparison, not oracle selfcheck.
4. `python -B -c "import importlib.util; print('coverage installed:', importlib.util.find_spec('coverage') is not None)"` — exit 0, False. Coverage unavailable; no installation performed.

No source, original tests, original reports or original manifests edited. New paths are listed in SHA256-R05.json with pre=null (absent before this task), post SHA256. That manifest excludes itself. Existing baseline files are recorded separately in preservation-R05.json with before/after hashes and equality checks.

## Outstanding / untested
No composition API delivered, normalized network comparison, 37-case completed engine comparison, independently keyed endpoint comparison, new edge regressions, callback hardening or comprehensive exact serialization verification. Canonicalization, plan order/caps, witness provenance and all requested acceptance edge cases remain unverified by this task. Original engine tests use stub callbacks and are not integrated acceptance. Coverage unmeasured. Other writers may remain active; no final acceptance, V2 rerun, empirics, novelty, causal, robustness or real pass-success claim.

## Self-evaluation
Accuracy 4: direct logs and baseline hashes, engine comparison incomplete. Completeness 1: blocked before adapter and edge tests. Clarity 4: explicit conflicting test and oracle requirements, no full case inventory. Actionability 4: resolve declaration semantics before changing either baseline; no implementation delivered. Conciseness 4: evidence limited to owned files. Average 3.4. Priority: reconcile malformed-versus-INVALID contract, then implement adapter and full keyed production comparison. User agreement is uncertain; this is a blocker handoff, not completion.
