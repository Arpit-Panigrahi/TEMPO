# Batch 03.3 acceptance individual delivery — INCOMPLETE / NOT ACCEPTANCE

Scope: synthetic RTON-toy.1.1; additive files only. Historical harness, logs, baseline and oracle preserved. No git mutations, downloads, network, installations, servers, subagents, raw data, V2 suite or combined acceptance run.

Implemented independent piecewise quadratic minimum recomputation against production distance_squared/time/contact fields, exact closed radius comparison and minimizing witness validation without inventing earliest contact time. Strict JSON checker rejects non-string keys, tuples and floating values. Lazy explicit --enable-candidate runner retains raw failures and enumerates frozen and additional cases without stopping at a disagreement. Its network comparison reuses the historical keyed semantic adapter; it is NOT a completed provenance audit.

Evidence: evidence_033/pre.json records seven original acceptance file hashes and latest integration/baseline manifest checks (all matched). Six frozen oracle and 274 protected preflight hashes matched. SHA256_acceptance.txt contains a UTF-8 BOM; an initial plain-text comparison treated that BOM as part of the first expected digest; actual file hash matches after stripping the encoding marker. HEAD matched 45337adf42b6a40a453b9628059c8e3caf78fc55. No unexpected owned drift.

Actual test command, each with PYTEST_DISABLE_PLUGIN_AUTOLOAD=1:
python -B -m pytest -p no:cacheprovider --noconftest -o addopts= --basetemp=v3/rton/acceptance/evidence_033/TEMP v3/rton/acceptance/test_acceptance_v1_1.py
TEMP tmp-red: exit 2, missing module (red.txt).
TEMP tmp-green: exit 0, 7 passed (green.txt).
TEMP tmp-green2: exit 1, 11 passed/1 failed: only 50 frozen rows enumerated; two malformed primitive outcomes escaped recording (green2.txt).
TEMP tmp-green3: exit 0, 12 passed after fixing malformed primitive collection (green3.txt).
PowerShell wrappers exit 0; saved .exit files hold actual pytest exits. Read-only inspection used Get-Content, rg, Get-FileHash, git rev-parse HEAD, and python -B stdin hashlib/json checks. Coverage unavailable; not installed.

Deliberately wrong mock outputs fail all 86 comparisons: 15 frozen primitives, 37 frozen engine, 32 seeded plus 2 adversarial networks. These are enumeration/rejection self-tests, NOT candidate success counts. Historical candidate result remains raw 36/37 and exit 1, primitive 15/15 and additional 34/34; not rerun or relabeled. Historical 315 tests were separate runs.

Unfinished mandatory work: independent declaration-policy tests and executable expected-difference ledger; mandatory witness/counterexample provenance/index audits; malformed/unknown/callback/one-pass/cap coverage; actual quality admission positive control with >=8 .04 frames, matching production VALID and Decimal future corruption; trusted R05-H block adapter validation with midhold block0, shared closed boundary and matched pair/block budgets. No final baseline or quality comparison against moving paths occurred. These omissions prevent acceptance and require further owned implementation, not merely enabling the runner.

Policy ledger pending executable tests: broken chain, nonnegative nonpositive flight duration, beyond-H receive, overlapping flights and empty plans differ from frozen declaration policy. Unknown injection handling also differs. No blanket mathematical exception or expected-output rewriting is authorized. Bad world UNKNOWN precedence remains relevant. Strict rational parsing belongs to the versioned candidate, not legacy primitive API assumptions.

After writers freeze AND unfinished checks above are implemented, proposed commands from repo root (fresh paths required):
python -B -m v3.rton.acceptance.run_acceptance --check-preservation
python -B -m v3.rton.acceptance.run_acceptance_v1_1 --enable-candidate --output v3/rton/acceptance/evidence_033/frozen-candidate-NEW.json
python -B -m pytest -p no:cacheprovider --noconftest -o addopts= --basetemp=v3/rton/acceptance/evidence_033/v3-NEW v3/rton/oracle/test_oracle.py v3/rton/physics/test_primitives.py v3/rton/engine/test_sequence.py v3/rton/integration/test_contract_v1_1.py v3/rton/kinematics/test_quality.py v3/rton/quality_gate/test_adapter.py v3/rton/acceptance/test_acceptance_v1_1.py
python -B -m pytest -p no:cacheprovider --basetemp=v3/rton/acceptance/evidence_033/v2-NEW v2/tests
python -B -m v3.rton.acceptance.run_acceptance --check-preservation
The raw comparison is expected to retain policy disagreement exit 1; these commands alone are insufficient for final acceptance. The legacy candidate gate targets the wrong version and must not be treated as approval. Baseline adapter final test paths remain unresolved pending R05-H delivery.

Self-evaluation: accuracy 4 (raw counts distinguished); completeness 1 (mandatory gates unfinished); clarity 4 (explicit dormant/unfinished status); actionability 3 (runner available, interfaces pending); conciseness 3 (detailed audit notes). Average 3.0. Highest-priority improvements: finish provenance and policy tests, then quality/baseline gates. No novelty, empirical success, robustness or real-world claims. Stop at individual partial delivery.
