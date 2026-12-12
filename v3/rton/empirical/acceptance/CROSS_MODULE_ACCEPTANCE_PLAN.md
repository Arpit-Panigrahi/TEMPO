# Cross-Module Acceptance Plan (Post-Freeze Supervisor Gate — `rton.empirical.acceptance.v1`)

**Status:** Drafted for later post-freeze execution after R08-B (Bounded Prefix/Eligibility) and R08-C (Scenario/Proposal/Evaluation) modules freeze and mandatory blockers `BL-1..BL-5` in [`reconciliation.md`](file:///C:/Users/arpit/Desktop/fcie/v3/rton/empirical/acceptance/reconciliation.md) are resolved by the owner/supervisor.

**Hard Rules:**
- Never count self-checks (`run_selftest.py`) as candidate parity or empirical validation.
- Never weaken assertions, drop failing worlds/opponents, or force `complete=True` / `quality_ok=True` / `path_origin="explicit_rational_declaration"` on measurement-derived proposals.
- Unsupported real storage (e.g., whole-match `arrays.npz` decompression or full XML/CSV load) **blocks pilot execution** (`BLOCKED_EVALUATION`).

---

## 1. Pre-Execution Source Hash & Environment Gate

Before running any cross-module acceptance check, verify:
1. Repository `git rev-parse HEAD` matches frozen expected commit (`45337adf42b6a40a453b9628059c8e3caf78fc55` or supervisor-approved freeze commit).
2. Zero `__pycache__` or `.pytest_cache` created (`PYTHONDONTWRITEBYTECODE=1`, `python -B`, `pytest -p no:cacheprovider`, unique `--basetemp`).
3. SHA-256 verification of all frozen RTON-toy.1.1 core modules (`physics/`, `engine/`, `integration/`, `kinematics/`, `quality_gate/`, `baselines/`, `oracle/`), R07 specs (`v3/rton/empirical_prep/**`), and frozen R08-B / R08-C module deliverables.

PowerShell command (Windows PowerShell 5.1):
```powershell
$env:PYTHONDONTWRITEBYTECODE = "1"
git rev-parse HEAD
python -B -m v3.rton.empirical.acceptance.run_selftest --basetemp "$env:TEMP\r08_accept_$(Get-Date -Format 'yyyyMMdd_HHmmss')"
```

---

## 2. Exact Versioned Cross-Module Acceptance Commands & Fixtures

### Stage A — Synthetic Self-Test (Current R08-D Ownership, Executable Now)
Runs independent hand-math reference, `rton.empirical.prefix.v1` semantic validator, synthetic fixture bank, and frozen `certified_v1_1` / `production_adapter` / `quality_gate.adapter` checks using strictly synthetic fixtures:
```powershell
$env:PYTHONDONTWRITEBYTECODE = "1"
python -B -m pytest -p no:cacheprovider --basetemp "$env:TEMP\r08_d_pytest_$(Get-Date -Format 'yyyyMMdd_HHmmss')" v3/rton/empirical/acceptance/test_acceptance_harness.py
```

### Stage B — Lazy Callable Cross-Module Binding (Post-Freeze Supervisor Gate Only)
After R08-B and R08-C freeze, invoke `harness.run_cross_module_acceptance(...)` with lazy dotted-path targets (never imported eagerly during R08-D):

```powershell
$env:PYTHONDONTWRITEBYTECODE = "1"
python -B -c "from v3.rton.empirical.acceptance.harness import run_cross_module_acceptance_cli; run_cross_module_acceptance_cli()" `
  --prefix-builder "<frozen_R08B_module>:<callable>" `
  --proposal-builder "<frozen_R08C_module>:<callable>" `
  --scenario-runner "<frozen_R08C_module>:<callable>" `
  --reader-io-probe "<frozen_R08B_module>:<io_probe_callable>" `
  --report-dir "v3/rton/empirical/acceptance/evidence/post_freeze_gate"
```

### Stage C — Frozen R08-B / R08-C Verification Matrix (21 Mandatory Checks)

| Check ID | Scope | Fixture / Probe | Pass Criterion |
| :--- | :--- | :--- | :--- |
| **ACC-01** | Malformed / Unsupported Source | Non-`synthetic_fixture` real source (`source_kind="real_raw_xml"`, missing schema version, unsupported storage) | Fail-closed rejection or `BLOCKED_EVALUATION`; never silently coerced or evaluated. |
| **ACC-02** | Future Sentinel & Dual Cutoff | Frame with `t_s > cutoff_s`, mismatched `period`, or `source_frame_id > cutoff` | Rejected with `FUTURE_INPUT_DETECTED` before proposal/world construction. |
| **ACC-03** | Exact Numeric Encoding | JSON `float`, `bool`, `NaN`, unreduced fraction `"2/4"`, trailing text | Strict parser rejects; only canonical reduced `"n/d"` (`d > 0`, integer `"n/1"`) accepted. |
| **ACC-04** | No Observed Future / Event Info | Canary mutation of `t > cutoff_s` frames and `events` payload | Output prefix, `selection_rank_sha256`, proposals, and plans are **bit-identical**. |
| **ACC-05** | Prefix Quality Positive Control | Clean 8+ frame `0.04 s` synthetic prefix (`<= 15.0 m/s`) vs >15 m/s gross-step spike | Clean prefix passes `quality_gate.adapter` (`diagnostic_only=True`, `certified_trajectory=False`); spike fails closed. |
| **ACC-06** | Declared Roster & Holder Provenance | Full 22-player `11v11` roster vs omitted player (`21`) vs overlap (`23`) vs missing holder | Missing/overlap fails closed (`no silent drop`); holder explicitly documented as hypothetical/confirmed without proximity-as-possession claim. |
| **ACC-07** | Immutable Input | Deep-snapshot digest of caller `prefix`, `roster`, `config`, `plans`, `worlds` pre/post call | Zero mutation of any caller-owned dict/list/sample object. |
| **ACC-08** | Deterministic Selection & Ranking | `seed=3504` SHA-256 over `3504\|match_id\|period\|source_frame_id` + input permutation | Identical sorted rank order and `top64` plans under arbitrary input list/dict key permutations. |
| **ACC-09** | Lattice Tie Rules | `Q_g(z)` ties-to-even at `g_p=1/100`, `g_v=1/100`, `g_t=1/20` (`0.005, 0.015, -0.015, -0.005`) | Exact `Fraction` ties round to even multiple; source `dt` timestamps unrounded. |
| **ACC-10** | 9 Worlds & Shared Focal Paths | `9` sensitivity worlds (`nominal`, `+/-1/4 m`, `+/-1/4 m/s` on opponents only) | Exact world order; all focal-team paths identical across all 9 worlds. |
| **ACC-11** | Exact Ball Path, Holds & Capture | Valid 2-pass (`A->B->C`), `C=A` return pass, closed tangent (`d^2 == r^2`), capture `v_rel^2 == 144` vs `144 + eps`, dwell `1/5` vs `1/5 - eps` | Exact match against independent hand-math reference and frozen `certified_v1_1`. |
| **ACC-12** | `H = 2/5` (`0.4 s`) Zero 2-Pass | All candidate enumerations at `H = 2/5` with `min_dwell = 1/5`, `min_flight >= 1/20` | Exactly `0` two-pass candidates (`2/20 + 2/5 = 1/2 > 2/5`), logged cleanly without error. |
| **ACC-13** | `1 cm` Focal Perturbation Collapse | Separate synthetic regression perturbing held receiver by `1/100 m` on positive hold | `ball == holder` fails `INVALID` on perturbed worlds; verified NOT conflated with non-held / `t=0` velocity-only counterexample. |
| **ACC-14** | Canonical Key & Endpoint Dedup | Collinear interior knots + two distinct schedules ending at identical `(x, y)` | Identical `first_action_key_id`; `endpoint_bounds` counts unique terminal `(x, y)` once; `per_plan` preserves both IDs. |
| **ACC-15** | No Defender-Dependent Universe | Move opponent positions/velocities across worlds without moving focal team | Generated candidate plan universe & top-64 selection remain **bit-identical**. |
| **ACC-16** | No False Inference Labels | Proposal with `proposal_origin="prefix_measurement_derived"` passed to admission | Never labeled `inferred_from_measurements=False` as independent declaration; cannot pass frozen gate by flag override. |
| **ACC-17** | Blocked Real Source | Real match (`DFL-MAT-J03WMX` / `metrica_game_1`) requested without reviewed provenance policy | Emits `BLOCKED_EVALUATION` / `eligibility="BLOCKED"`, zero real frames evaluated. |
| **ACC-18** | Matched Schedule & `UNKNOWN` | `evaluate_network` vs `compare_production` with matched caps (`max_pair_checks`, `max_block_checks`) | Exact `(plan_id, world_id)` denominator alignment, explicit `1x` vs `2x` block count, `UNKNOWN` preserves bounds (`E`, `R`). |
| **ACC-19** | Resource Limits & Ceilings | Narrower IDSSE ceiling (`<= 10` anchors, `<= 17,280` pairs/method, `<= 34,560` block checks, `1` worker, `2 GiB`, `60 s/anchor`, `30 min`) | Enforced fail-closed; cap exhaustion emits `UNKNOWN` cleanly without dropping pairs. |
| **ACC-20** | Actual Reader I/O Proof (Post-Freeze) | Streaming/memmap reader probe on synthetic large multi-thousand-frame fixture | See Section 3 below. |
| **ACC-21** | Source Frame ID Consistency | Non-contiguous `source_frame_id` vs array index `[0..N-1]` | Hashes, cutoffs, and ledgers use `source_frame_id`, never array index. |

---

## 3. Actual Reader I/O Proof Requirements (Mandatory Before Any Real Pilot)

Before any real-data pilot (`DFL-MAT-J03WMX`) is authorized, R08-B's reader implementation MUST pass an automated I/O proof on a large synthetic multi-frame fixture (e.g., `>= 10,000` frames on disk, NOT a real match file):
1. **Bounded Bytes Read:** Reading a `5.0 s` (`~126` frames) window reads `bytes_read_window <= 5 * 1024 * 1024` (`5 MiB`) and scales `O(window_frames * roster_size)`, NOT `O(total_file_frames)`.
2. **Zero Whole-Match Deserialization:** Instrumenting/monkeypatching full-match loaders (`np.load` on compressed `.npz`, `read_team`, full XML DOM parse `ET.parse`) asserts **zero invocations** per anchor read.
3. **Future-Mutation Canary Invariance:** Mutating all bytes/frames beyond `prefix_cutoff` and mutating `events` produces **bit-identical** `frames`, `roster`, `eligibility`, and `selection_rank_sha256`.
4. **Memory & Latency Bound:** Peak process RSS increase `< 64 MiB` per window read (total process RSS `<< 2 GiB`), read time `<< 60 s/anchor`.
5. **Unsupported Storage Fail-Closed:** Passing a compressed `.npz` or unindexed full-match loader without bounded seek/memmap MUST fail closed (`BLOCKED_UNSUPPORTED_STORAGE`) rather than silently loading the full match into RAM.

---

## 4. Post-Freeze Supervisor Review Protocol for R08-B & R08-C

Once R08-B and R08-C declare freeze:
1. Record SHA-256 of all R08-B and R08-C files.
2. Verify zero modifications to frozen V3 (`physics/`, `engine/`, `integration/`, `kinematics/`, `quality_gate/`, `baselines/`, `oracle/`) and V1/V2 code.
3. Execute Stage B cross-module acceptance binding (`ACC-01..ACC-21`) against frozen R08-B and R08-C callables on synthetic fixtures only.
4. Confirm `R07_BC_GATE_CHECKLIST.md` (`G1–G5`) and `CLAIM_LEDGER.md` compliance.
5. Only after all checks pass AND owner signs off `BL-1..BL-5` may a separate authorization issue for the conditional IDSSE-only pilot (`<= 10` anchors, `<= 17,280` pairs/method).
