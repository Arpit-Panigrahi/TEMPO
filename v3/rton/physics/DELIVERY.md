# Physics individual delivery

Contract: frozen RTON-toy.1 from task prompt. Only physics namespace created.
Initial HEAD: 45337adf42b6a40a453b9628059c8e3caf78fc55.
Initial status is in initial-status.txt (captured after creating this directory and
initial-head.txt; the original read-only status was also observed before creation).
Directory did not exist before creation. No existing files were overwritten.

## API
`v3.rton.physics.primitives.check_flight(ball_path, receiver_path,
opponent_paths, release, receive, contact_radius, capture_speed_limit)`
and `check_control(ball_path, holder_path, opponent_paths, start, end,
contact_radius)` return JSON-friendly status/reason/evidence dictionaries.
Evidence includes every supplied opponent's exact minimum squared distance,
minimizing absolute time, and closed-contact boolean. Rationals are canonical
Fraction strings. No contact-onset roots are fabricated. Malformed declarations
raise ValueError; incomplete interval coverage returns UNKNOWN. Caller must
validate roster completeness, full horizon coverage, world flags and sequencing.
A supplied empty opponent mapping means no opponents supplied, not a roster proof.
Receiver velocity at a knot is the incoming left limit. Control checks all merged
knots, which suffices for equality of continuous affine segments. Flight may use
collinear same-slope extra knots; held segments outside flight are not constrained
by flight's affine-law check.

## Verification commands and results
PowerShell environment for tests: `$env:PYTEST_DISABLE_PLUGIN_AUTOLOAD='1'`.
RED: `python -B -m pytest -p no:cacheprovider -c /dev/null --noconftest v3/rton/physics/test_primitives.py`
Exit 1: collected 0 items / 1 error; ModuleNotFoundError for primitives (not yet
created). Windows interpreted config path as C:\dev\null; no write requested.
GREEN: `python -B -m pytest -p no:cacheprovider -c v3/rton/physics/pytest.ini --noconftest v3/rton/physics/test_primitives.py`
Exit 0: 20 passed in 0.14s. Complete output: test-output.txt.
Inspection: `Get-Content AGENTS.md; git rev-parse HEAD; git status --short`
and skill reads (tdd-workflow, agent-self-evaluation): exit 0.
Directory guard/creation and owned-file writes: exit 0.
Final manifest: `Get-ChildItem v3/rton/physics -File | Where-Object Name -ne 'SHA256.txt' | Get-FileHash -Algorithm SHA256`.

## Limitations and deviations
Synthetic exact geometry only; no empirical, causal, novelty, integration or real
pass-success inference. Contact is not interception. No pitch boundary or teammate
obstruction model. No optional acceleration tubes. No numeric tolerance. No runtime
resource cap in these primitives; caller must impose execution budget. No coverage
percentage measured, no whole-suite run, no independent oracle review. No shared
init, sibling imports, production API/UI changes, installs or network operations.
User restrictions superseded skill instructions for commits, delegation and
integration tests. Existing V2 historical claims are not revalidated. No claim of
whole-repository byte preservation; sibling concurrent changes were not audited.

## Self-evaluation
Accuracy 4: exact arithmetic and 20 tests; independent oracle still pending.
Completeness 4: requested primitives and cases supplied; coverage unmeasured.
Clarity 4: explicit API and interval semantics; no worked integration example.
Actionability 4: callable injection ready; supervisor integration still needed.
Conciseness 4: local evidence retained; command transcript is summarized for writes.
Average 4.0. Improvements: measure isolated branch coverage, then independent oracle
comparison during authorized integration. User likely agrees with the stated limits.
