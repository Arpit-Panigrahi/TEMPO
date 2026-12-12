# TEMPO product readiness 059

**Disposition.** The synthetic workstation sweep met all four existing warm latency budgets in both standalone runs. Saturating a shared four-CPU affinity set reproduced misses of the 150 ms episode gate. Independent review and synthetic Node probes identified protected frontend defects. Production remediation requires an authorized editable successor to the protected files. Phase 4 visual review and Phase 5 empirical validation remain open.

## Episode latency on the CPU

Windows 11, Core Ultra 9 185H with 22 logical CPUs, Python 3.14.0, FastAPI 0.141.1, and httpx 0.27.2. The existing synthetic Metrica generator produced a two-episode catalog. Measurements used the second episode, with 281 frames, six roster slots per side, and a 126,656-byte response. The original FastAPI ASGI app ran in-process through TestClient with the synthetic catalog substituted. Each request used the same client without a lifespan context, matching the existing latency test. Fixture files lived in a temporary directory.

| Warm episode condition | Run | n | p50 ms | p95 ms | Max ms | ≥150 ms |
|---|---:|---:|---:|---:|---:|---:|
| Standalone, unrestricted | 1 | 20 | 31.85 | 47.38 | 61.32 | 0 |
| Standalone, unrestricted | 2 | 20 | 35.65 | 68.02 | 79.29 | 0 |
| Four workers, unrestricted | 2 | 10 | 25.98 | 44.17 | 44.17 | 0 |
| Four-CPU control, no workers | 1 | 20 | 23.26 | 67.90 | 88.65 | 0 |
| Four-CPU control, no workers | 2 | 20 | 24.09 | 41.58 | 42.62 | 0 |
| Four CPUs shared with four workers | 1 | 20 | 188.63 | 761.39 | 895.74 | 16 |
| Four CPUs shared with four workers | 2 | 20 | 171.47 | 1203.49 | 1862.31 | 12 |
| Same contention, encoder bypass in memory | 1 | 20 | 85.31 | 550.41 | 680.31 | 3 |
| Same contention, encoder bypass in memory | 2 | 20 | 58.25 | 91.38 | 235.79 | 1 |

Each 20-sample condition comprises two batches of ten requests, with the contended original and bypass order reversed in the second batch. Four independent processes repeatedly hashed 64 KiB blocks with SHA-256, with a 25-second deadline and cleanup after each batch. The confirmation run verified worker affinity masks. Shared runs used logical CPUs 0–3 (mask 15). The unrestricted comparison used the full 22-CPU mask. The p50 is the sample median and p95 is the nearest rank. This synthetic stress test reproduces the gate failure mode on a constrained CPU set. The earlier 229 ms concurrent result used a different workload and its exact cause remains unverified. The earlier standalone empirical run recorded 4/4 in 47.29 s.

Once warm, the catalog returns the existing episode dictionary. FastAPI then recursively converts that dictionary before JSON rendering. In eight standalone stage samples during run 2, median conversion took 17.20 ms and median rendering took 4.56 ms. Under shared contention, original median process CPU time stayed at 15.625 ms, within the Windows timer's coarse resolution, while wall time rose sharply. The controlled results implicate CPU scheduling delay, with recursive conversion contributing removable CPU work. The in-memory bypass skipped conversion only for the measured episode package and preserved the HTTP status, content type, and exact response bytes across all 40 bypass samples. It still missed the gate four times across both runs. The production route is protected, and the experiment establishes parity only for the tested plain synthetic payload. These measurements do not establish a universal latency guarantee.

| Standalone endpoint | Cold ms, runs 1 / 2 | Warm ms, runs 1 / 2 | Existing warm gate |
|---|---:|---:|---:|
| Episode manifest | 21.67 / 123.60 | 3.19 / 3.32 | <100 ms |
| Episode payload | 565.28 / 587.67 | 19.81 / 17.48 | <150 ms |
| Pitch control frame | 9.12 / 7.75 | 5.18 / 4.33 | <250 ms |
| Tactical state | 1059.85 / 879.51 | 42.64 / 105.62 | — |
| Prospective Domino | 22.76 / 22.88 | 6.59 / 6.93 | — |
| Evaluation readiness | 14.55 / 15.66 | 2.91 / 3.24 | — |
| Reactive scenario | 209.83 / 266.54 | 12.25 / 12.69 | <2500 ms |

Reproduce the confirmation from the repository root with `python -B v3/rton/empirical/product_readiness_059/workstation_latency.py --unrestricted-load --output <new-json-path>`. Run 1 used the initial harness, which recorded CPU-stage timing and shared conditions. Run 2 added observed worker masks, stage wall time, and the unrestricted worker control.

[Harness](workstation_latency.py) · [Run 1 samples](latency_results.json) · [Run 2 samples and affinity](latency_confirmation.json) · [Existing U5 test](../../../../tests/test_workstation_integration.py#L235)

## Phase 3–5 engineering coverage

| Phase | Evidence and disposition |
|---|---|
| 3 · Tactical intelligence | Existing engineering suites cover spatial geometry, tactical-state and Domino prefix invariance, scenario parity and immutability, and physics and multi-agent simulation. The targeted checks revalidated causal prefix invariance, missing-label abstention, and scenario-store behavior. The roadmap has no separate RTON Phase 3 spec. The existing TEMPO contracts cover this assessment. |
| 4 · Workstation | Static route and accessibility checks, Node helpers, replay geometry, transport and gap behavior, and the synthetic latency sweep ran locally. The independent review and Node probes reproduced the defects below. The initial targeted run recorded 19 passes and one Windows cp1252 failure at the inline-script stdin write. The failing test passed by itself with `python -B -X utf8 -m pytest -q -p no:cacheprovider tests/test_frontend_industrial.py::test_node_ui_primitives_and_all_inline_scripts_syntax`, with the test and scripts intact. Python and Node Playwright were unavailable for current live E2E. |
| 5 · Scientific benchmarking | Synthetic tests covered quantity separation, leakage guards, label abstention, and trajectory and stream benchmark behavior. Empirical validation remains `BLOCKED_SINGLE_EMPIRICAL_MATCH`. The calibration floor is ≥10 licensed matches. Training labels require ≥3 qualified independent analysts and Krippendorff’s α ≥0.75. Bootstrap availability separately requires ≥5 independent empirical match clusters. Calibrated shot probability, conditional xG, empirical Domino metrics, and cluster CIs remain blocked. |

[Prior engineering ledger](../phase2_058/acceptance/LEAD_PROGRESS_058.md#L17) · [Targeted test log](targeted_tests.txt) · [UTF-8 recheck](utf8_recheck.txt) · [Predictive evaluation contract](../../../../docs/PREDICTIVE_EVAL_CONTRACT.md) · [Annotation guidelines](../../../../docs/RESEARCH_GAP_AND_METHODS.md#L105)

### Confirmed defects in protected files

- **War Room scenario display.** The preview reads the wrong delta field and reverses the canonical sign in its fallback. A synthetic API delta of +0.200 displayed −0.200. Null reachability displayed as reachable. The shared status formatter also labeled a reactive scenario as fixed-context, including where Match Center uses the same helper. [War Room display](../../../../app/static/warroom.html#L1329) · [Scenario client](../../../../app/static/scenario_client.js#L127) · [API sign convention](../../../../src/tempo/causal/scenario_service.py#L659)
- **War Room horizon control.** The caller supplies seconds as `horizonS` while the shared builder consumes `horizonFrames`. The probe passed the default 4-second value through the live handler and saw the builder use the 281 remaining frames. [Caller](../../../../app/static/warroom.html#L1390) · [Builder](../../../../app/static/scenario_client.js#L37)
- **War Room and Coach episode selection.** An older pending load overwrote a newer selection in both views. An older War Room evaluation also saved and redirected to its original episode after the newer episode loaded. [War Room load](../../../../app/static/warroom.html#L1455) · [Coach load](../../../../app/static/coach.html#L441)
- **SkillCorner preview empty state.** An empty catalog surfaced a JavaScript property-access error to the user. [Replay adapter](../../../../app/static/replay_adapter.js#L52)

[Node reproduction](frontend_findings.cjs) · [Observed results](frontend_findings.json) · [Protected inventory](../../acceptance/final_036_v2/inventory.json)

## Owner visual signoff

Run 11 was rejected. The additive SkillCorner preview awaits approval. The images below are historical captures. The current pass used static checks and synthetic responses. The T3 inline chart preview reported automatic headless-browser provisioning, so the comparison is recorded in the tables above.

- [ ] **Match Center and alternate replay.** Compare `/matches?episode=ep_07_goal_player10&frame=143` and `/replay?episode=ep_07_goal_player10&frame=143`. Check pitch and marker legibility, playback and step controls, seek alignment, speed, layout at laptop and narrow widths, and gaps where the ball is absent. The preview’s historical comparison is at 1440×900. It uses discrete observed 25 Hz frames. Optional upstream layers lack TEMPO analytical validation. [Match Center frame 143](../../../../docs/audit_screenshots/skillcorner_replay/before.png) · [Preview frame 143](../../../../docs/audit_screenshots/skillcorner_replay/after.png) · [Historical laptop](../../../../docs/audit_screenshots/pitch_replay/matches_laptop_1280x720.png) · [Historical mobile](../../../../docs/audit_screenshots/pitch_replay/matches_mobile_390x844.png)
- [ ] **Scenario handoff.** In `/warroom?episode=ep_07_goal_player10`, select the reactive engine and balanced-cover policy, move a defender, then apply the scenario. Compare the episode and scenario ID in Match Center, Coach, and Sportscode export. Check signed PPCF, scenario labels, reachability, and the horizon setting against the reported defects. Switch episodes while a load or evaluation is pending. [Historical War Room](../../../../docs/audit_screenshots/pitch_replay/warroom_desktop_1440x900.png) · [Historical Coach](../../../../docs/audit_screenshots/after/coach_desktop.png)
- [ ] **Analysis and fallbacks.** Check tactical overlays on `/structure`, blocked empirical indicators on `/analytics`, and honest video-unavailable states in Match Center. Check keyboard focus, visible controls, empty catalogs, and narrow reflow. [Historical Structure](../../../../docs/audit_screenshots/pitch_replay/structure_desktop_1440x900.png) · [Historical Analytics](../../../../docs/audit_screenshots/after/analytics_desktop.png) · [Replay acceptance status](../../../../docs/PITCH_REPLAY_ACCEPTANCE.md#L3)

## Empirical seals and preservation

R21/058 retains its exploratory single-match PASS with the disclosed continuation deviation. Nine of ten primaries completed all three horizons, with 303 plans, 2,727 pairs, and 30 sealed posthoc windows. Nonempty continuation anchors by horizon were 0/9 at 0.4 s, 2/9 at 1 s, and 9/9 at 2 s. The original failed primary’s 1 s and 2 s remain permanently UNKNOWN. The retained R20 index receipt is READY. There were zero retries or reserve promotions.

HEAD and the four Phase 058 acceptance file hashes matched before and after. The read-only preservation check matched all 91 historical code and protocol pins, and direct inventory checks matched nine relevant protected application, library, and test files. All deliverables are in this additive report directory. Workstation measurements used only synthetic inputs. [Preservation receipt](preservation_results.json) · [Phase 058 gate](../phase2_058/acceptance/Phase2_GATE_058.json) · [Phase 058 READY](../phase2_058/acceptance/READY_058.json) · [Phase 058 delivery](../phase2_058/acceptance/DELIVERY_PHASE2_058.md)

### Delivery self-evaluation

Overall **4.0/5**. Accuracy **4** because the latency samples and Node results were independently checked while the original 229 ms event remains unattributed. Completeness **4** because protected defects and live visual checks remain open. Clarity **4** because the small-sample p95 needs the stated nearest-rank convention. Actionability **4** because the probes and owner checklist are runnable and the production fixes need editable source. Conciseness **4** because the two latency tables retain both the gate results and diagnostic context. The highest-impact improvement is a scoped successor for the protected frontend, where the reproduced cases can become regression tests. The evidence supports this assessment within the authorized synthetic scope.
