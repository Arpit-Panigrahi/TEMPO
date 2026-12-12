# Batch 03.4 narrow strict-parser delivery

Individual synthetic delivery; STOP, not final acceptance. HEAD verified 45337adf42b6a40a453b9628059c8e3caf78fc55. Root AGENTS, latest quality_gate/acceptance/baselines DELIVERY_033 and integration DELIVERY-R1 read. No nested v3 AGENTS found. Prior R1 post-manifest: all 60 entries match, including six frozen oracle files and all candidate dependencies. Captured 61 preexisting owned/oracle files before edits. Other writers' modules were read only, not tested or integrated; their concurrent changes are outside this preservation claim.

## Change and API
Production entrypoint remains v3.rton.integration.certified_v1_1:
`evaluate_execution(plan, world, config, *, flight_check=check_flight, control_check=check_control)` and `evaluate_network(plans, worlds, config, *, flight_check=check_flight, control_check=check_control)`.
Exported check_flight/check_control now refer to physics.certified_v1_1 wrappers with the same seven/six argument signatures as legacy primitives. They admit only exact integer/Fraction or externally trimmed ASCII decimal/fraction/exponent strings. No underscores, internal whitespace, Unicode digits, float, bool, Decimal, NaN or infinity. Zero denominators raise ValueError. Arithmetic remains in unchanged physics.primitives.

New physics.exact_v1_1 supplies strict admission. Modified engine.contract_v1_1 validates configuration and plan numeric fields before legacy parsing; malformed world paths become incomplete/UNKNOWN before contradiction checks, including network calls. Modified engine.network_v1_1 validates its action helper before canonicalization. No monkeypatching legacy functions. Existing helper signatures validate_config, validate_plan, exact_json, guarded, action and enrich remain intact. Schema/output keys unchanged. Legacy engine.sequence and physics.primitives remain byte-identical and retain historical permissive Fraction string parsing.

Callback numeric evidence fields time, distance_squared, relative_speed_squared, mismatch_time, min_dist_sq, argmin_t and contact_t are strictly parsed and canonicalized. Only contact_t permits null. Opponent dictionary keys are opaque IDs, including an actor literally named time. Reason, label and arbitrary textual metadata are not rational declarations. exact_json remains generic JSON serialization (bool flags and opaque text permitted); unsupported numeric objects/float evidence still fail closed. Malformed callback numeric evidence becomes UNKNOWN through guarded; later INVALID still overrides UNKNOWN. The guard does not authenticate a deliberately lying callback.

## Tests and commands
Using TDD workflow (previously read); no commits/subagents/installations under user constraints. All pytest commands set PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 and use:
`python -B -m pytest -p no:cacheprovider -c v3/rton/physics/pytest.ini --noconftest --basetemp=v3/rton/integration/evidence_034/TEMP TESTS`
- tmp-red, test_strict_034.py only: exit 1, 26 failed/69 passed.
- tmp-green, strict test plus original three test files: exit 1, 6 failed/154 passed. PowerShell source encoding had replaced intended Unicode digits with ASCII 12 and question mark. Fixed newly added fixture using explicit Unicode escapes; no production relaxation or old test changes.
- tmp-final, same four files: exit 0, 160 passed.
- tmp-red2, strict file: exit 1, missing numeric evidence regression failed (the combined regression also protects opponent ID namespace).
- tmp-final2, four files: exit 0, 161 passed = original 65 +96 new cases. New evidence logs and .exit files retained; wrapper commands exit 0 while .exit records process codes.

Exact final test paths: v3/rton/integration/test_strict_034.py v3/rton/integration/test_contract_v1_1.py v3/rton/physics/test_primitives.py v3/rton/engine/test_sequence.py. Repeat with a new owned basetemp/log path.

`python -B -m v3.rton.oracle.integration_spec --physics-module v3.rton.physics.certified_v1_1 --engine-module v3.rton.integration.certified_v1_1`: exit 1, existing malformed_plan_5 chain-policy difference. raw-cli.txt is new; prior raw failure untouched.

`python -B -m v3.rton.integration.evidence_034.compare`: exit 1, 15/15 primitive comparisons; 36/37 engine comparisons. New compare.py/compare.txt/oracle-comparison.json preserve independent outcomes. Fail-fast oracle harness returns are used only for enumeration, not candidate pass counts. This narrow check compares statuses and network E/R by ID, not fresh complete provenance/key parity. Prior 34/34 keyed comparison remains historical, not rerun against moving acceptance. Do not rerun the evidence writer over existing output; use a fresh destination for future evidence.

New tests cover every numeric boundary (config, pass, ball path, world path, direct primitive, callback evidence), equivalent canonical rational forms, external whitespace, ASCII restriction, unsupported types, invalid world precedence, opponent ID namespace and canonical evidence. Existing tests retain duplicate-ID/empty-plan/cap/provenance coverage. Coverage unavailable as previously observed; not measured or installed.

## Differences, preservation and stop
Frozen oracle chain/zero/reversed/overlap/beyond-H/empty-plan and injected UNKNOWN policies remain intentionally distinct as documented in DELIVERY-R1. Additional precise parser observation: frozen oracle regex uses Unicode `\d` without re.ASCII; baseline production_adapter regex likewise. The new strict production parser intentionally rejects Unicode digits per current owner contract. No false claim of matching those legacy lexical policies. No oracle edits or blanket discrepancy waiver.

No changes to quality_gate, kinematics, baselines, acceptance, V1/V2 or legacy artifacts. No network, git mutations, installs, secrets, raw data, servers or subagents. Post manifest records exact pre/post hashes and added paths; the three superseded versioned sources have pre-hashes but no byte snapshots. No whole-repository preservation claim. No coverage/real-world/causal/novelty claims. No final acceptance during concurrent writers.

Self-evaluation: accuracy 4 (actual failing/passing logs, limited oracle comparison stated); completeness 4 (narrow parser scope delivered, no full keyed rerun); clarity 4 (legacy versus strict boundary explicit); actionability 4 (API/tests/hash handoff); conciseness 4 (audit detail retained). Average 4.0. Supervisor should independently verify final hashes and cross-module compatibility after writers finish. Explicit STOP at delivery.
