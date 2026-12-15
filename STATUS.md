# TEMPO status

| Version | Scope | Code |
| --- | --- | --- |
| V1 | Tactical Studio and the original football analytics and counterfactual simulation engine | [src/tempo](src/tempo), [app](app) |
| V2 | Research pipeline for Metrica and IDSSE ingestion, validation, tactical features, and replay | [v2](v2) |
| V3 / RTON | Research engine for evaluating tactical plans, with an empirical replay pipeline, the 063 workstation and the 064 Match Center | [v3/rton](v3/rton), [063 workstation](v3/rton/empirical/product_readiness_063), [064 Match Center](v3/rton/empirical/product_readiness_064) |

## What TEMPO covers vs. the original vision

The validated scope is narrow by design: aspects are added one at a time, each under a pre-registration and an independent review.

Statuses:
- **validated**: pre-registered, run on held-out matches, and independently reviewed;
- **tested-not-supported**: tested that way, but the claim did not hold;
- **code-exists-untested**: code exists, but no pre-registered outcome test has been run;
- **not-built**.

| aspect of the original vision | status | evidence and scope |
| --- | --- | --- |
| Passing options (safe / risky / closed option set at a possession moment) | **validated, supported-weaker** | P3b: a small turnover signal at retrospectively detected moments. Not shown on IDSSE alone against B1+, and not usable live ([review](results/p3b_review.md)). The P3 release-time claim is tested-not-supported ([P3](results/p3_experiment.md)). |
| Pressing (does pressing shrink safe options, and does shrinkage predict a regain?) | **tested — inconclusive** | P5 did not establish an increment for the registered proxy: SPD − SP on `regain_5s` = −0.0005 [−0.0018, +0.0008]. The independent review found the design cannot rule out a real effect: the lagged option sets are anchored on the passer rather than the ball holder, and only moments just before a pass are studied. Pressure kinematics showed a reproducible descriptive gain on retrospectively selected moments (SP − S = −0.0034 [−0.0051, −0.0020]). **Future redesign:** ball-holder-anchored lags and whole-possession sampling, combined with the defensive-breakdown study ([plan](results/p5_plan.md), [results](results/p5_experiment.md), [review](results/p5_review.md)). V1 `compute_pressing_snapshot` remains untested. |
| Defensive breakdowns / domino | **code-exists-untested; V1 claims withdrawn** | `src/tempo/causal/scm_domino.py`, `prospective_domino.py`. The detector is retrospective and shot-conditioned, and its depth-hold evaluation is fixed-context and illustrative. No V1 domino claim stands. |
| Rest defence | **code-exists-untested** | `compute_rest_defence` in `src/tempo/tactical/primitives.py`. No outcome test. |
| Overloads, phases and shape | **code-exists-untested** | `compute_overload_and_transition`, team phase in `src/tempo/tactical/possession.py`, block height in `state_contract.py`, and V2 structure features (`v2/features/structure.py`). No outcome test. |
| Multi-step sequences (joint vs relaxed two-pass feasibility) | **code-exists-untested** | The P3b secondary found 418 joint ≠ relaxed plans out of 10,800 in 117 of 300 frames. That is a descriptive count. Whether the difference matters for any outcome is untested. |
| What-if simulations | **code-exists-untested (sandbox)** | `src/tempo/sim/`, `src/tempo/causal/scenario_service.py`, RTON plan checks. Opponents are held fixed or shifted; nothing reacts. It is a sandbox, and no causal claim is made. |
| Attacking transitions | **code-exists-untested** | `compute_overload_and_transition` and transition logic in `src/tempo/tactical/engine.py`. No outcome test. |
| Expected threat (xT) | **not-built** | No xT model exists in the repository. |
| Set pieces | **not-built** | Events are only classified as set pieces (V2 pass table, V1 possession); there is no set-piece analysis. |
| Video sync | **not-built** | Replay is tracking-only; no video is aligned. |
| 3D (ball height, body orientation) | **not-built** | All tracking is 2-D. |
| Scouting | **not-built** | Nothing exists. |
| Coach AI | **code-exists-untested** | `src/tempo/causal/tactical_llm.py` builds template narration from model outputs. It has not been evaluated, and it claims nothing beyond the numbers it is given. |

## Launch the Match Center (064)

Install dependencies from `requirements.txt` and run from the repository root. Build the per-match moment files once from the P3/P3b caches (`python -B -X utf8 -m v3.rton.empirical.product_readiness_064.build_moments`), then:

```bash
python -B -m uvicorn v3.rton.empirical.product_readiness_064.workstation:create_app --factory --host 127.0.0.1 --port 8000
```

Open `http://127.0.0.1:8000/matches`. See [results/p4_product.md](results/p4_product.md) for what the screen shows and its limits.

The 063 workstation still launches with `v3.rton.empirical.product_readiness_063.workstation:create_app`.

## Empirical limits

- Empirical evaluation covers one match.
- Joint and relaxed results were equal on all 303 evaluated plans.
- Outcome labels are unavailable, so the study cannot measure whether the plans improved outcomes.

## Research status: does RTON robustness predict outcomes?

Both experiments were pre-registered and independently reviewed. Details are in [results/](results).

- **P3: pass-option label vs pass completion. NOT SUPPORTED.**
  - The reported gain of −0.0141 log-loss came from leakage:
    - the option target depended on the outcome (actual receiver for completes, end point for incompletes);
    - the baselines used realised end locations;
    - the IDSSE release snap looked ahead.
  - Leak-free proxies shrink the gain to −0.0021 [−0.0034, −0.0003], and even that inherits the look-ahead snap. P3 is kept only as a retrospective association ([review](results/p3_experiment.md)).
- **P3b: target-free option set at t* = release − 0.2 s vs turnover within 3 s. SUPPORTED-WEAKER.**
  - **Pre-registered result:** R − B1 = −0.0033 [−0.0054, −0.0009] log-loss on 7,795 moments from 9 matches. That is under 1% of baseline, so it passes the rule ("adds value").
  - **Against a stronger post-hoc baseline (B1+):** RTON adds −0.0024 [−0.0044, −0.00001]. The gain is not distinguishable from zero on IDSSE alone (−0.0020 [−0.0047, +0.0013]) or when the carrier is within 2 m of the ball (−0.0022 [−0.0043, +0.0004]).
  - **Not usable live:** the decision moment is located retrospectively from later ball motion, and passes the detector misses lean towards incompletes ([review](results/p3b_review.md)).
- **P5: does the recent shrinkage of safe options predict a regain within 5 s? INCONCLUSIVE** (independent review).
  - **Pre-registered result:** an increment was not established for the registered proxy. SPD − SP = −0.0005 [−0.0018, +0.0008] log-loss on 5,362 sampled P3b moments (600 per match) from 9 matches.
  - **The design cannot rule out a real effect.** The lagged option sets are anchored on the passer rather than the ball holder, and the moments are all just before a pass.
  - **Descriptive, retrospective moments, not validated prospectively:**
    - pressure kinematics add −0.0034 [−0.0051, −0.0020] beyond static options. That is a gain, not a superiority result over option dynamics;
    - closing speed at t* − 1 s goes with a later drop in safe options, −0.27 per m/s [−0.32, −0.22]. This is an association ([review](results/p5_review.md)).
- **Bottom line.** There is a small incremental signal at retrospectively detected moments. It is not yet shown to generalise across providers and is not a live decision aid. The next steps would be a provider-held-out replication, causal (online) moment detection, and a stronger expected-pass baseline.
