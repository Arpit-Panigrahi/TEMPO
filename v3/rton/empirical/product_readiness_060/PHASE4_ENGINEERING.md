# TEMPO Phase 4 workstation successor

**Scoped engineering gate PASS.** Independent review checked the exact successor changes and verified the final Replay error-recovery regression. Installed Chrome separately passed on the final revision. Owner visual acceptance remains pending.

## Production changes and activation

War Room and Coach invalidate superseded episode work and reject stale results. Loading, error, and empty states reset or disable controls that depend on episode context. The War Room displays the API's signed PPCF delta, separates unknown target reachability from success, and labels observed, illustrative, physics, and reactive outputs by their reported method. Its selected horizon is converted using episode FPS, checked against the API's 600-frame and remaining-episode bounds, and retained by scenario identity, browser state, and exports. Replay has an announced empty state, a retry path, and disabled transport while data is unavailable.

The frontend changes are active on the existing routes. The sealed `app/server.py` stays byte-identical. The additive backend successor uses the pinned app’s handlers and middleware and replaces two GET responses. It skips the generic recursive conversion for plain episode payloads, retains the legacy path for narration or values that need conversion, and includes the authoritative horizon in the Sportscode scenario label. Local activation of those two backend changes uses the factory below. The regular launcher continues to use the pinned backend.

```powershell
python -B -m uvicorn v3.rton.empirical.product_readiness_060.workstation_app:create_app --factory --host 127.0.0.1 --port 8000
```

This is an activation command for the authorized runtime. Verification used only transient synthetic fixtures.

| Changed frontend file | Scope |
|---|---|
| [warroom.html](../../../../app/static/warroom.html) | Episode and evaluation invalidation, status, horizon, scenario preview |
| [coach.html](../../../../app/static/coach.html) | Episode and question invalidation, busy and retry states |
| [scenario_client.js](../../../../app/static/scenario_client.js) | Scenario horizon persistence, simulation status text |
| [matches.js](../../../../app/static/matches.js) | Scenario horizon in the dossier export |
| [replay.html](../../../../app/static/replay.html) | Announced status, retry and guarded transport |
| [replay_adapter.js](../../../../app/static/replay_adapter.js) | Empty response, stale loads and usable recovery |

[Additive backend](workstation_app.py) · [Original source archive manifest](original_sha256.json)

## Controlled CPU verification

Windows 11, Python 3.14.0, 22 logical CPUs. TestClient used the synthetic 281-frame episode with six roster slots per side and a 126,656-byte response. Paired batches used the same warm catalog. Each app was measured twice with the order reversed in the second batch. In the stress condition, four SHA-256 workers and both apps shared CPU indices 0–3. Worker masks were verified and workers had a fixed 25-second bound. All sampled response bodies and content types matched.

| Warm episode | n | p50 ms | p95 ms | Max ms | ≥150 ms |
|---|---:|---:|---:|---:|---:|
| Pinned API, standalone | 20 | 19.08 | 24.11 | 39.45 | 0 |
| Successor, standalone | 20 | 4.88 | 5.96 | 6.46 | 0 |
| Pinned API, shared four-CPU load | 20 | 130.59 | 548.96 | 1259.94 | 8 |
| Successor, shared four-CPU load | 20 | 64.34 | 134.15 | 651.95 | 1 |

The standalone successor sweep met every original warm ceiling. Manifest 2.59 ms (<100), episode 6.41 ms (<150), pitch control 6.04 ms (<250), and reactive evaluation 10.30 ms (<2500). Cold values and the other endpoint observations are in the ledger. The intentionally saturated condition still had a 651.95 ms outlier. Results apply to this fixture and host. The protected real-data U5 test was outside this run.

[Latency samples and controls](latency.json) · [Reproduction harness](measure_latency.py)

## Regression evidence

The independent reviewer reran 18 Node cases and three synthetic FastAPI integration tests. The final Node suite includes one additional direct test of deferred Replay render failure. Ten existing workstation, frontend, pitch replay and SkillCorner checks passed. The scoped API module covered 49/49 executable lines. Changed nonblank JavaScript line coverage was 171/181 in War Room and 27/27 in the scenario client. Focused V8 line coverage was 88.92% for the Coach inline script and 98.48% for the Replay adapter. Coverage measures apply to these scopes.

[War Room regressions](warroom_green.txt) · [Coach and Replay regressions and coverage](coach_replay_green.txt) · [Existing tests](existing_ui_tests.txt) · [API tests](api_green.txt) · [API coverage](api_coverage.json)

All seven archived source files match the original bytes. The six authorized frontend paths have successor digests. The live API baseline, all 91 historical code and protocol pins, the Phase 058 seals and retained 057 receipts matched. [Exact successor hashes](successor_mapping.json)

## Browser evidence and owner visual review

Existing screenshots preserve the previous comparison. Fresh installed-Chrome captures show only the synthetic fixture, including a reactive handoff and SkillCorner replay at desktop and narrow widths. Run 11 remains rejected. Visual approval of the additive preview remains with the owner.

Chrome 158 verified the War Room → Match Center → Coach handoff with a 50-frame reactive horizon, visible keyboard focus, 17.95:1 text contrast on the measured horizon control, both attacking teams in Replay, and no horizontal overflow in the four checked views at 390 px. The announced empty state and a 503 followed by successful retry were verified. The final browser run logged zero unhandled exceptions and zero external requests. [Browser receipt](browser_final/results.json) · [Synthetic Match Center](browser_final/matches_synthetic_desktop.png) · [Synthetic Replay](browser_final/skillcorner_synthetic_desktop.png) · [Synthetic narrow Replay](browser_final/skillcorner_synthetic_narrow.png)

| Route | Owner visual check |
|---|---|
| `/warroom` | Select an episode, move the defender, verify horizon and model label, then apply. Switch episodes during a request and check that the prior episode never returns to the page. |
| `/matches` | Confirm the carried scenario ID, overlays and horizon in exports. Check play, pause, step, scrub, keyboard focus, and the video-unavailable state. |
| `/coach` | Confirm the carried scenario ID and current-episode answer. Switch episodes during an answer and check that the previous context is discarded. |
| `/replay` | Compare the existing frame 143 evidence, check play and step, missing ball gaps, mobile controls, and empty or failed catalog recovery. Optional upstream layers remain unvalidated. |
| `/structure` and `/analytics` | Verify stable layout, tactical caveats and explicit blocked empirical readiness. |

[Historical Match Center](../../../../docs/audit_screenshots/skillcorner_replay/before.png) · [Historical SkillCorner](../../../../docs/audit_screenshots/skillcorner_replay/after.png) · [Owner status](../../../../docs/PITCH_REPLAY_ACCEPTANCE.md#L3)
