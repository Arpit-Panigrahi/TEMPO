# Batch 03.4 / R05-H: completed individual synthetic fixture delivery

Scope: baselines only, RTON-toy.1.1. Not final acceptance. Historical 373 were separately passing tests, not a combined run. Historical candidate raw comparison remains 36/37 engine, exit 1; 15/15 primitive and 34/34 extra keyed comparisons are historical and were not relabeled or rerun here.

## Result and unchanged API

278 focused tests passed (190 original comparator + 41 original production adapter + 47 new regressions), exit 0. The original 231 tests and all prior reports/logs/manifests remain byte-identical. Only preexisting source change: production_adapter.py adds re.ASCII to its rational pattern. The previous source is retained in evidence_034/production_adapter_pre.py.snapshot. An explicit Unicode-digit test first failed, then passed after the fix. No engine/physics/quality/acceptance edits.

Public compare_production(plans, worlds, config, *, max_pair_checks=None, max_block_checks=None) signature and output schema remain unchanged. Public to_json_safe preserves all per-world evidence and tagged world identities by exporting world records, plus tagged witnesses. Export roundtrip tests check every block result and evidence field; input and raw output mutation checks pass. No transport defect was found. A missing world has positional ('missing', index), distinguishable from a supplied ID such as 'unknown-world-0'. Malformed input IDs themselves are not exported as certified identities.

Production uses actual check_control/check_flight through the versioned candidate; test-only monkeypatching injects callback faults. Neutral out-of-block checks remain explicitly labeled, not claimed as geometry certificates. Pair attempts follow plan-major/world-minor order; blocks follow 0 then 1. Pair budget comparisons use identical admitted pairs; block caps are accounted separately. Partial matrices are never labeled complete.

## Independent partition derivation and portable fixtures

fixtures_034.py contains exact fixtures without importing the frozen oracle. evidence_034/partition_fixture.json includes complete input declarations, independently specified expectations, all actual block certificates and frozen edge results. one_pass_fixture.json supplies a positive one-pass control and full output for R05-G/D.

H=6, radius=1/10, capture limit=2, minimum dwell=1. Stationary teammates p=(0,0), q=(2,0), r=(4,0). Ball holds p on [0,1], flies to q on [1,2] with velocity (2,0), holds q on [2,4], flies to r on [4,5] with velocity (2,0), holds r on [5,6]. All players cover the full horizon with constant velocity. Incoming speeds equal the allowed limit and both final dwell and midhold satisfy the contract.

World A defender d(t)=(2,t-3): exact contact at t=3 during midhold. Initial hold and flight 1 are clear (flight 1 minimum squared distance 1 at t=2); flight 2 starts at distance 1 and stays clear; final hold is clear. World B defender d(t)=(1,t-3/2): exact contact at t=3/2 during flight 1; midhold is clear (minimum squared distance 5/4 at t=2), and later intervals are clear. Both contact witnesses have distance squared 0, independently derived by solving equality.

Requested block matrix: A=(INVALID,VALID), B=(INVALID,VALID). Block 0 contains the entire midhold, hence no witness; block 1 witnesses A and B. Joint E=INVALID; relaxed E=INVALID. Frozen split matrix: A=(VALID,INVALID), B=(INVALID,VALID), because midhold belongs to edge 1; frozen relaxed E=VALID. Joint per-world results and joint E remain INVALID in both partitions. This is an actual geometric difference between relaxations, not a Boolean mock or a parity exception.

Additional exact cases cover one-pass identity and witnesses; drift of 1/100 during initial hold despite equal endpoints; contact at release, final hold, interior flight tangency, and the shared second-release boundary; radius offsets 999/10000, 1/10, 1001/10000. At stationary opponent (x,y), flight minimum is y^2 at t=1+x/2. Tangency is INVALID and the exact just-outside value is VALID, with no tolerance or grace. Shared t=4 contact is recorded in both midhold and second flight. All expected values are asserted directly in test_regressions_034.py.

Corrupt/missing worlds, incomplete flags, roster omissions, incomplete coverage, changing velocity, float and Unicode path numerics return UNKNOWN. Exact strings accept external whitespace, rational/decimal/exponent forms; malformed strings, bool, float, Decimal and nonfinite values are rejected. These are input-policy checks, separate from geometric expectations. Prior tests retain duplicate plan/world IDs and the five impossible-timing/chain policy differences.

Callback cases cover missing fields, malformed evidence, float/non-string-key evidence, UNKNOWN, RuntimeError, ValueError, MemoryError and TimeoutError. UNKNOWN with otherwise clear one-pass geometry stays UNKNOWN. Actual geometry INVALID overrides UNKNOWN both before and after it. Complete injected matrices are explicitly asserted and their per-world joints match the candidate using the same injections. Separately, a clear one-pass flight callback returning UNKNOWN yields candidate UNKNOWN and frozen oracle INVALID: the frozen injection bug is tested as a policy difference, never used as truth for three-valued conjunction.

## Commands, failures and dependency versions

Read-only instructions/delivery/source inspection used Get-Content, rg and git rev-parse HEAD. HEAD matched 45337adf42b6a40a453b9628059c8e3caf78fc55. The first combined read was truncated; targeted reads followed. Preflight Python (python -B stdin) exited 0: all latest owned manifest entries, six oracle hashes, 274 protected hashes and R1 manifest entries matched. evidence_034/pre.json records actual digests.

Tests used PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 and the exact prefix:
python -B -m pytest -p no:cacheprovider -c v3/rton/baselines/pytest.ini --noconftest

Each appended --basetemp=v3/rton/baselines/evidence_034/TEMP and these files:
- tmp-red: test_regressions_034.py; red.txt/red.exit; 45 passed, exit 0. Initial shell encoding converted Unicode literals to question marks, so this was not Unicode rejection evidence.
- tmp-red-ascii: same file after replacing literals with explicit Unicode escapes; red-ascii.txt/.exit; 44 passed, 1 failed, exit 1. Failure: adapter._rational accepted Arabic digit one.
- tmp-final: test_comparator.py test_production_adapter.py test_regressions_034.py (all paths prefixed v3/rton/baselines/); final.txt/.exit; 276 passed, exit 0.
- tmp-complete: same three files after two additional conjunction/transport audit tests; complete.txt/.exit; 278 passed, exit 0.
- tmp-versioned: same three files via `python -B v3/rton/baselines/run_focused_034.py`; versioned.txt and versioned-run.json; 278 passed, exit 0. JSON stores exact absolute interpreter argv and all before/after dependency hashes. Zero dependency changes during this run. Runner now refuses to overwrite existing evidence; a future rerun requires a new runner/output destination.

All PowerShell write wrappers exited 0; .exit files preserve pytest process results. Python fixture export and pre/post hashing exited 0. The transcript retains exact inline scripts. No combined V3 acceptance or V2 suite was run.

Between initial preflight and post.json, concurrent edits occurred in engine/contract_v1_1.py, engine/network_v1_1.py and integration/certified_v1_1.py. These are allowed sibling edits, not owned drift. versioned-run.json is the authoritative dependency identity for the last passing run; hashes were stable across that subprocess. Initial parser discrepancy is not asserted against the moving final candidate. Frozen oracle and 274 protected hashes stayed identical; all old owned files except the documented adapter ASCII fix stayed identical. No whole-repository preservation assertion.

## Scope and self-review

No coverage percentage: tooling unavailable, no installation. No git mutations, deletion, network, secrets, real-match processing, servers, subagents, quality edits, feature expansion, final acceptance or real-world/causal/novelty claims. New manifest lists pre/post hashes and new paths, excluding itself. Stop after this completed individual fixture delivery; supervisor acceptance remains separate.

Self-evaluation: accuracy 4 (explicit expectations, failures and stable-run dependency digests; no coverage measurement); completeness 4 (all named fixture gaps closed, final acceptance intentionally excluded); clarity 4 (portable inputs and matrices, detailed audit length); actionability 4 (exact commands and outputs, reruns require fresh destinations); conciseness 4 (retained audit detail). Mean 4.0. Improvement: supervisor should consume portable fixtures against its frozen candidate and independently rerun after writers stop. User agreement with this assessment is unconfirmed.
