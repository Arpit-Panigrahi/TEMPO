# TEMPO V3 R14/050 independent acceptance

**Synthetic engineering readiness · PASS**

**Real pilot for DFL-MAT-J03WMX · BLOCKED**

The owner approved the scope of this local exploratory pilot subject to the existing admission gates. R13/043 remains a technical PASS with formal Phase 1 NO-GO pending explicit approval of the six existing `.gitignore` additions. The inspected Phase 1, R07 eligibility, and R08–R10 acceptance records contain no separate rule that makes formal Phase 1 closure a universal prerequisite for real source indexing. The 050 pilot CLI enforces the unresolved formal verdict alongside its real-source denial. The earlier admission policy independently requires source rights and checksum evidence, an event-free bounded backend, explicit context sign-off, a versioned measurement-provenance amendment, and a passing synthetic cross-module gate. The source owner sealed an empty real allowlist and no verified real layout. The 050 work leaves the formal verdict and the preservation baseline in force. [Phase 1 gate](../../phase1_043/acceptance/Phase1_GATE_043.json) · [R09 admission policy](../../acceptance/PROVENANCE_ADMISSION_039.md) · [R10 bridge requirements](../../eligibility/DELIVERY_NPZ_BRIDGE_040.md) · [Source preflight](../source/PREFLIGHT_050.md)

## Empirical status

| Gate | Result | Evidence |
| --- | --- | --- |
| Preregistration | PASS | Frozen selection, denominator, stop, model, and forecast rules in [PREREGISTRATION_050.md](PREREGISTRATION_050.md). |
| Formal Phase 1 preservation approval | BLOCKED | Handoff and present blob differ. Explicit approval is pending. |
| Real source rights, identity, archive isolation, units and clock | BLOCKED | CC BY 4.0 attribution is documented. Publisher checksum and exact local storage membership, transforms and pitch metadata isolation remain unverified. |
| Real bounded adapter and approval | BLOCKED | Empty allowlist. No admitted event-free index or approval bound to source, prefix, anchor, context, plans, worlds and config. |
| Real selection, matched evaluation and posthoc | BLOCKED | Zero tracking payload opens, logical bytes, index scans, online reads, evaluated anchors and forecast windows. Eligibility pool sizes, anchor counts and observed metrics are unavailable. |

The conditional context needs stable observed 11v11 and complete causal quality evidence, measured active ground ball and a documented pitch, plus direction-neutral geometry and a hypothetical proximal holder. Strict context remains unavailable under unknown authoritative membership or direction. No real cohort count was estimated. This is a reused match. Any eventual result would describe finite hypothetical geometry and paired descriptive forecast error, with no claim about actual possession, unchosen play success, causal effects, calibrated robustness, superiority, or generalization.

Bassek, Rein, Weber and Memmert (2025), *Scientific Data* **12**, 195. IDSSE is published under CC BY 4.0 with DFL authorization. Credit DFL / Sportec Solutions AG. Local hashes identify locally reviewed bytes. Publisher checksum verification is outstanding. [Article](https://doi.org/10.1038/s41597-025-04505-y) · [IDSSE dataset](https://doi.org/10.6084/m9.figshare.28196177)

## Independent synthetic evidence

| Scope | Observed result |
| --- | --- |
| Frozen eligibility, comparator, exact evaluator and 043 batch protocol | 243 passed, exit 0, 27.67 s. Includes frozen future/event canary, exact matched results, durable batch rejection/replay and pre-open real denial. |
| R08–R10 storage, bridge, trajectory and provenance | 58 passed, exit 0, 7.30 s. |
| Hand-derived joint versus relaxed falsification | 5 passed, exit 0. Two exact blocks had disjoint witnesses. Adding a clean world gave joint E VALID and kept R INVALID. Capped cells remained UNKNOWN. |
| Independent 10,001-frame source canary | 1 passed, exit 0. Eight exact prefix rows were unchanged under future/event mutation. Wrong dual cutoff, stale index approval, synthetic relabel, real-kind spoof and tampered posthoc seal were rejected. |
| Independent exact model reference | 2 passed, exit 0. Latest 0.28 s and prior 0.08 s produced 1 m/s CV and the 0.005 m position tie rounded to zero. Nine full-roster worlds and the 0.007 m bound matched the fixture. Both evaluator outputs matched the frozen references. |
| Acceptance verification tools | 7 passed, exit 0. Executable-line coverage 42/43 for preservation and 65/67 for seal verification. |

The initial attempt to rerun the old live 043 suite from the exclusive acceptance directory recorded 211 passes, two failures and four setup errors, exit 1. The 043 launcher enforced its runtime-directory write guard. The 243-test rerun used a compatible scratch scope for all selected tests. Live 043 timing and Job enforcement are inherited from the independently sealed previous report.

## Preservation and scope

HEAD is `0d60361e9eec379898cbb2bb67270901d7c1c41c`. The tracked comparison with HEAD has no paths in the index or worktree diff. The selected historical code and protocol scope contains 91 hashes. Seven older seals cover 955 listed artifacts, including the 043 technical gate. The existing `.gitignore` SHA-256 is `c00ad79149cfaebc819b9634ef6e04f3303f4e0ed7400a94e091c893a3eadc05` and the handoff blob is `903a92f3820f9e39a7c7a119bef6bb4e1bdd63a923ba9c8a4ae0b5699dbeeab3`. Earlier sealed synthetic evidence was rehashed. The historical inventory scope excluded raw, event and real-cache payloads.

## Reproduce locally

Run from the repository root. Use a fresh path for pytest scratch.

```powershell
$a = 'v3/rton/empirical/phase2_050/acceptance'
$b = 'v3/rton/empirical'
$tmp = Join-Path ([IO.Path]::GetTempPath()) ("tempo050_" + [guid]::NewGuid().ToString('N'))
python -B "$a/seals_050.py"
python -B "$a/preservation_050.py"
$tests = (Get-ChildItem $a -Filter "test_*.py" -File).FullName
python -B -m pytest -q -p no:cacheprovider --basetemp "$tmp/acceptance" @tests
python -B -m pytest -q -p no:cacheprovider --basetemp "$tmp/frozen" "$b/eligibility/test_eligibility.py" v3/rton/baselines/test_comparator.py "$b/phase1_041/evaluation/test_optimized_041.py" "$b/phase1_043/runtime/test_batch_043.py" "$b/phase1_043/acceptance/test_review_043.py::test_real_source_gate_observes_zero_open_attempts"
python -B -m pytest -q -p no:cacheprovider --basetemp "$tmp/prior" "$b/eligibility/test_npz_bridge_040.py" "$b/storage/test_storage.py" "$b/scenarios/test_trajectories_039.py" "$b/acceptance/test_provenance_039.py"
```

## Remaining admission requirements

- Seal an explicit owner-approved event-free real indexing and measurement-provenance policy. Bind the permitted local artifact, authoritative identity or an explicit policy resolution for the unverified publisher checksum requirement, source rights and exact context assumptions.
- Demonstrate actual tracking-only storage/member isolation, original period and clock semantics, stable source-frame IDs, coordinate units and transforms, actual pitch and measured ball fields. Verify bounded read/Job enforcement against the approved backend without event or cache bypass. Provide exact byte and eligibility ledgers for admitted and rejected windows, including bounded stops.
- Bind each real evaluation approval to independently trusted source, prefix, anchor, actual context, plan, world and config hashes. The current CLI denies real access before touching an input or creating output. A published license and the scope instruction alone do not create this authority.
- Resolve formal Phase 1 approval explicitly. The current frozen evidence and the existing .gitignore discrepancy remain in the gate.

## Interpretation of the falsification checks

| R07 check | Synthetic evidence | Real evidence |
| --- | --- | --- |
| F1–F3 joint inclusion, world-set extension, caps | PASS on bounded reference cases. The two-pass hold fixture has independent block witnesses in different worlds and a complete joint counterexample. Caps preserve UNKNOWN and matching reference results. | BLOCKED |
| F4–F5 identities, exact grouping and matched denominators | PASS on frozen regressions, model-reference equality and the sealed synthetic package. | BLOCKED |
| F6 paired motion error | PASS on fixture calculations with paired slot denominators and separate horizons. | BLOCKED |
| F7 accounting, abstention and degeneracy | PASS on the synthetic audit scope. The ledger distinguishes empty, incomplete, capped and completed universes. Conditional nine-world sensitivity remains descriptive. | BLOCKED |
| F8 future and event canary | PASS on the independently generated tracking fixture and frozen eligibility regressive checks. | BLOCKED |


## Integrated synthetic result

The independent CLI test passed in 38.16 s, exit 0. It screened two anchors, found one eligible primary, sealed selection before tactics and completed all three horizons. The fixture had nine fewer primaries than the planned maximum of ten. Source, model and pilot seals verified 11, 7 and 21 files, respectively. Their scoped line coverage was 99.10%, 94.38% and 87.50%. The pilot owner reported 16 direct passes and 16 traced passes, both exit 0.

| Horizon (s) | Retained | Pairs per method | Relaxed blocks | Stationary ADE / FDE (m) | CV ADE / FDE (m) |
| ---: | ---: | ---: | ---: | ---: | ---: |
| 0.4 | 2 | 18 | 18 | 0.01000 / 0.01818 | <1e-15 / <1e-15 |
| 1.0 | 64 | 576 | 1,125 | 0.02364 / 0.04545 | <1e-15 / 0 |
| 2.0 | 64 | 576 | 1,152 | 0.04636 / 0.09091 | <1e-15 / 0 |

All 1,170 matched pairs per method completed. All retained plans had VALID E, R and relaxed E in this fixture, with zero strict joint/relaxed witnesses. There were 22 paired players per horizon and zero missing player-time slots. The fixture deliberately follows exact constant velocity. The separate hand-derived hold fixture demonstrates strict inclusion. Neither fixture supplies an empirical forecast result.

Preparation took 0.667 s, the anchor took 23.809 s and posthoc took 0.952 s. Peak Job commit was 89,612,288 bytes across the three stages. Each stage finished with zero active processes. The separate 10 s diagnostic stopped after the first durably received batch. Replay preserved one evaluation source event, an incomplete horizon and 18 unfinished certified pairs. The Windows Job again finished with zero active processes. The initial local model check stopped before import because the verifier did not recognize that marker's SHA map key. The verifier was corrected and the rerun passed. The final 15-test independent cross-check also passed, exit 0, in 21.80 s.

## Delivery self-evaluation

| Axis | Score | Evidence |
| --- | ---: | --- |
| Accuracy | 5/5 | Final machine evidence binds the source, model, pilot and observed synthetic metrics to verified SHA maps. |
| Completeness | 4/5 | Synthetic readiness is verified. Actual eligibility, runtime and forecasts remain blocked by the documented admission gaps. |
| Clarity | 5/5 | The two verdicts and metrics identify their scope explicitly. |
| Actionability | 4/5 | Reproduction commands and admission gaps are recorded. Real execution requires external authorization and source evidence. |
| Conciseness | 4/5 | The verdict and tables are brief. Separate coverage, preservation and falsification evidence is retained for audit. |

Overall 4.4/5. The highest-impact improvement is independently approved real-source evidence, followed by a verified event-free adapter and exact byte accounting on rejection. The documented gates allow the owner to distinguish those requirements from the completed synthetic work.
