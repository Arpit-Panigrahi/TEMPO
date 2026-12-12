# RTON-toy.1 engine individual delivery

Only this namespace was created. Initial HEAD: 45337adf42b6a40a453b9628059c8e3caf78fc55. Initial dirty status is in initial-status.txt (captured after creating the empty engine directory); the first tool transcript also captured status before creation. No whole-repository preservation claim is made.

## API

sequence.evaluate_execution(plan, world, config, *, flight_check, control_check) returns status VALID/INVALID/UNKNOWN, reason string, evidence object. Evidence checks contains ordered callback results with kind when available. Declared malformed plan/config raises ValueError. Missing roster members, corrupt/incomplete world or changing player velocity returns UNKNOWN. Timing/team/chain/dwell contradictions return INVALID. Injected callbacks own exact geometric certification, including nonzero affine flight, capture coincidence/speed and equality during held intervals. This engine alone is not a geometry certificate.

sequence.evaluate_network takes finite lists/tuples. Returns plans (id, E, R, pairs, witness, counterexample), endpoint_bounds (first_action, E and R lower/upper, worldwise lower/upper), pairs_checked and world_order. Witness/counterexample are zero-based world indices. Pair reasons are retained in pairs. E means existential finite-world inclusion; R means universal finite fixed-plan inclusion. UNKNOWN is neither inclusion nor exclusion. Bounds count distinct second-reception coordinate tuples only; single-pass plans contribute no second endpoint. First action includes exact times, points, slope and off-line interior knots. Evidence fractions use canonical Fraction strings. No adaptive decisions or continuous uncertainty claim.

Pair cap accounts for every attempted plan/world evaluation, including incomplete worlds and duplicate plans, in input plan-major/world-minor order. Uncomputed pairs remain UNKNOWN. Completed results are retained. Endpoint sets deduplicate duplicate plans; duplicate input plans still consume pair budget, conservatively widening bounds. No independent-edge comparator is implemented.

All player paths must cover exactly [0,H] and have identical rational velocities on every segment. All intervals are closed; initial zero hold is called. Both passes use the same normalized full paths and explicit opponent roster. No world-dependent target, velocity reset, grace or proximity-control assumption is introduced. Callbacks must be pure and obey the frozen interface; integration must verify these obligations. The implementation does not sandbox untrusted callbacks or enforce wall-clock limits; MemoryError/TimeoutError from callbacks becomes UNKNOWN.

## Validation and commands

Read AGENTS.md and tdd-workflow skill; no nested AGENTS.md was returned under v3. Used the frozen prompt as controlling contract. No R03 document reconciliation was independently verified. No subagents, installs, network, git mutations, shared init or production changes.

Exact test command for each run:
python -B -m pytest -p no:cacheprovider -o addopts= v3/rton/engine/test_sequence.py

Redirect targets respectively red.txt, green.txt, green-final.txt. Test process exits respectively 2, 0, 0 (PowerShell wrappers exit 0). RED: missing sequence module at collection. GREEN: 6 tests in 0.05s. Final: 17 tests in 0.08s. Full outputs retained. Tests cover all 39 three-valued combinations across 1..3 worlds, ordered interval composition, two-pass composition, unknown world paths, changing velocity exclusion, callback propagation, timing/team violations, exact-input rejection, cap and duplicate endpoint counts. Coverage percentage was not measured; 80% is not asserted. No full suite or A integration was run.

Inspection commands: Get-Content AGENTS.md; Get-Content .agents/skills/tdd-workflow/SKILL.md; git rev-parse HEAD; git status --short; Test-Path v3/rton/engine. These completed with wrapper exit 0; initial combined output was truncated, skill core was subsequently read with -TotalCount 90. Get-ChildItem v3 -Filter AGENTS.md -Recurse returned none. Self-evaluation skill read with -TotalCount 110. File creation used PowerShell Set-Content/Add-Content only within this namespace. Hash command: Get-ChildItem v3/rton/engine -File | Get-FileHash -Algorithm SHA256. Manifest excludes itself to avoid self-reference.

## Limitations and integration obligations

Synthetic composition only; no empirical, novelty, causal or pass-success conclusion. Opponent contact means blocked uncontested control in the toy model. No pitch boundaries or teammate obstruction. Impulse capture/release rule is a declared toy assumption. Historical V2 figures remain historical and fresh acceptance is pending. Integrator must run A/C contract tests, verify callback purity, independently review malformed schemas and resource behavior, and measure coverage before broader acceptance. No standalone independent-edge relaxation included.

Self-evaluation: accuracy 4 (stub verification only); completeness 3 (coverage unmeasured, comparator omitted); clarity 4 (schema documented but no external consumer example); actionability 4 (test command and integration obligations supplied); conciseness 4 (compact implementation contains dense expressions). Overall 3.8. Priorities: integration contract testing, measured coverage, validation hardening. User agreement is uncertain until supervisor review. Stop at individual delivery.
