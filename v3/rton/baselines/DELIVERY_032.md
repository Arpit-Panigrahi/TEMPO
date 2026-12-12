# Batch 03.2 / R05-C-R1 individual delivery

Synthetic-only comparator preparation. STOP; no final candidate integration or acceptance.

## API and trusted boundary

`comparator.compare(plans, worlds, config, *, block_check, max_pair_checks=None,
max_block_checks=None)` returns ID-keyed plans, tagged world keys, per-block full
callback certificates, per-world conjunction, joint_E, relaxed_E, block_E, witnesses,
and attempted pair/block totals. No R/universal inference, endpoint counts, F0/F1,
DAS, entropy or accuracy claim is returned. Duplicate endpoint plans remain separate
IDs; no inflated endpoint-count metric exists. Duplicate plan/world IDs raise ValueError.
Malformed world IDs use ('missing', input_index), distinct from ('id', supplied_id).
This Python API uses tuple keys and is not directly a JSON wire schema.

`block_check(plan, world, config, block_index)` is a REQUIRED trusted pure certifier.
Production imports neither oracle nor evolving engine/physics. All original paths,
absolute times, IDs, config and full latent world are copied unchanged for each call.
No time resampling, path substitution, resetting velocities or adapting plans occurs.
Copies isolate accidental callback mutation; purity and correct math remain obligations.

For two passes block 0 includes initial hold [0,r1], flight [r1,c1], and FULL
midhold [c1,r2]. Block 1 includes flight [r2,c2] and final hold [c2,H]. Closed r2
is shared. One pass has one block containing initial hold, flight and final hold.
The callback must enforce full-horizon complete roster/CV world validity (bad world
UNKNOWN), exact nonzero affine ground flight, capture at exact center and incoming
relative speed cap, instantaneous toy impulse, held equality and closed opponent
contact throughout every interval including zero initial hold. No teammate obstruction,
pitch boundary or physical realism guarantee. Production declaration validation owns
exact input/config/ID checks and impossible timing/team/chain/dwell contradictions.
Geometry is not certified without a conforming callback. The TEST ONLY adapter uses
frozen oracle parsing/world validation and exact primitive checks; it is not a shipped
candidate certifier and is never imported by comparator.py.

Malformed callback output or any ordinary Exception yields UNKNOWN with provenance;
KeyboardInterrupt/SystemExit propagate. All blocks are evaluated unless capped:
certified INVALID overrides UNKNOWN. Trusted callback evidence is retained without
claiming it has been sanitized to a serialization schema.

## Budget and proof

Explicit API caps, independent of config.max_pair_checks, accept nonnegative integers
or None. Config max_pair_checks, if supplied, must still be a positive integer.
Order is supplied plan order, world order, block 0 then 1. Each admitted pair consumes
one pair attempt; each uncapped block consumes one block attempt, even for invalid
worlds or known declaration contradictions. Uncomputed blocks are UNKNOWN; completed
certificates survive. Both joint and relaxed results use the exact SAME certificate
matrix, same plan/world universe and budget. Comparability with an external engine
requires this same attempt schedule, not equal numerical cap values on different units.

Let B_i(p,w) be validity of the specified full block under the same declarations,
trajectory law and latent world. Joint existential is exists w: B_0 AND B_1;
relaxed existential is (exists w: B_0) AND (exists w: B_1). A joint witness w is
also a witness for each relaxed factor, proving joint inclusion in relaxed inclusion
on full evaluation under identical domains/constraints. One pass gives identity.
The latent fixture provides strict containment, not a predictive accuracy gain:
World_L certifies block 0, World_R certifies block 1, neither certifies both.
UNKNOWN and capped certificates are not exclusions. The tested three-valued algebra
preserves certified joint VALID => relaxed VALID even on this shared partial matrix;
this does not establish what uncomputed geometry would certify. No universal conclusion
is drawn from a relaxed existential witness pair.

## Frozen oracle discrepancies

All six supplied oracle SHA256 values matched before use and after tests.
Frozen oracle independent-edge partition puts midhold in EDGE 1, unlike requested
block 0. Their relaxations need not agree on every fixture; joint coverage is identical.
Latent fixture relaxed status agrees, with explicit per-ID witnesses. Hidden-info and
hold fixtures compare joint statuses per plan/world ID, not sorted counts. No general
independent-edge parity claim is made. Frozen comparator also does not enforce the
second-passer chain in its independent-edge loop itself (its parse_plan rejects it).

Oracle parse_plan raises ValueError for nonpositive flight duration, receive beyond H,
overlapping passes and broken chain. RTON-toy.1.1 instead assigns INVALID to these
otherwise well-formed but impossible declarations. Negative times, self-pass, unknown
actors, invalid schema and nonexact numbers remain ValueError. Frozen world validation
maps bad world schema/paths to UNKNOWN, rather than declaration ValueError. No oracle
source was modified or mathematical failure hidden by schema translation.

## Actual verification and commands

Initial read: git rev-parse HEAD; git status --short; Get-ChildItem v3 -Filter AGENTS.md
-Recurse; Test-Path v3/rton/baselines; Get-FileHash v3/rton/oracle/*.py; source reads.
Exit 0. HEAD 45337adf42b6a40a453b9628059c8e3caf78fc55; owned directory absent.
No nested AGENTS.md. Initial combined read output was truncated; targeted reads followed.
Read tdd-workflow and agent-self-evaluation skills, exit 0. User restrictions supersede
skill checkpoint/delegation instructions. No installs or coverage dependencies added.

All test commands used PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 and this exact prefix:
python -B -m pytest -p no:cacheprovider -c v3/rton/baselines/pytest.ini --noconftest
Each appended --basetemp=v3/rton/baselines/NAME v3/rton/baselines/test_comparator.py
and redirected stdout/stderr into the named log:

- NAME tmp_red_032, red.txt: pytest exit 2, 0 collected / missing module error.
- NAME tmp_green_032, green.txt: exit 1, 97 passed / 1 failed.
- NAME tmp_final_032, green-final.txt: exit 0, 184 passed.
- NAME tmp_verified_032, verified.txt: exit 0, 190 passed in 0.43s.

PowerShell wrappers exited 0 and printed the captured test process exit explicitly.
All owned creation/edit commands exited 0. Preflight Python used python -B -,
asserted all six expected hashes, and wrote preflight.json. Postflight uses python -B -
to assert HEAD and those same hashes and emit postflight.json and MANIFEST_032.json.
The transcript contains the exact inline write/hash scripts; no subprocess test writes
outside owned paths were requested. No bytecode/cache provider enabled.

The failed assertion classified all frozen malformed fixtures as ValueError; m_chain
contradicts the clarified contract. Original test source retained byte-identical in
 test_comparator_initial.py.snapshot. Only that classification was migrated to an
explicit INVALID assertion, then additional tests were added. Original oracle tests
and earlier Batch03 evidence untouched. This is not a claim that the old incompatible
assertion passes. Final 190 items include 81 aggregate and 81 end-to-end comparator
three-valued tables, and one test exhausts 340 Boolean matrices over 1..4 worlds.
Tests also cover caps, callback exceptions/malformed results, one-pass identity,
unknown worlds, duplicate IDs/endpoints, holds, schema and immutable input isolation.

## Scope, evidence and remaining work

Only new v3/rton/baselines files written. Preflight records no preexisting owned files;
manifest entries therefore have null pre-hash and actual post-hash. Manifest excludes
itself to avoid self-reference. Oracle pre/post hashes are recorded separately.
No whole-repository preservation assertion: concurrent writers active and no global
baseline taken here. Historical 5443/274/73/91 counts were not independently rerun.
No candidate-engine integration, measured coverage percentage, final acceptance,
real-world/pass-success/causal/robustness/novelty claims. No network or raw match work.
Future integration must implement and verify a production block adapter, including
partition-sensitive differential fixtures and canonical endpoint dedup if counts are
introduced. The existing frozen adapter cannot establish independence of geometry
itself: the comparator logic is independent, its reference test geometry is injected.

Self-evaluation: accuracy 4 (190 tests; trusted callback boundary remains), completeness
3 (candidate integration and measured coverage deferred), clarity 4 (explicit partition
and oracle divergences; tuple-key API needs transport adapter), actionability 4 (repeatable
commands and hashes; production callback still needed), conciseness 4 (detailed audit
trail needed). Mean 3.8. Priorities: freeze candidate integration, verify block adapter,
then measure coverage when dependencies are available. User agreement unconfirmed.
