# TEMPO Frontend Industrial Audit & Remediation Plan (Phase 10R)

> **Scope:** Phase 10R Full-Product UX Audit & Industrialization (all active routes `/`, `/matches`, `/structure`, `/warroom`, `/analytics`, `/coach`, `/admin`, `/404`, `/index.html`, shared JS/CSS, and backward-compatible UI API contracts). Phases 11+ are excluded.  
> **Baseline Verification:** `python -m pytest tests -v` -> **`70 passed, 1 warning`** (`124.76s`), `compileall` -> `exit 0`, `node --check` + 8 inline HTML script checks -> `exit 0`.  
> **Real Headless Browser Evidence (Chrome `158.0.8127.37`, Isolated Loopback + External Network Blocked):** Captured across all 8 routes at `1440x900`, `1280x720`, `1024x768`, `768x1024`, and `390x844` in `scratch/audit_before.json` and `scratch/before/*.png` (16 PNGs).

---

## 1. Active Route & Asset Inventory

| Route | Source File | Active Role | Inline CSS Lines | Asset Size | External Dependencies |
|---|---|---|---|---|---|
| `/` & `/landing` | `app/static/landing.html` | Public overview & Episode 07 walkthrough | 975 | 62,409 B | Google Fonts (failed offline) |
| `/matches` (`/studio`) | `app/static/matches.html` + `matches.js` + `scenario_client.js` | Primary Match Center pitch, scrubber & counterfactual compare | 2,139 | 84,110 B + 69,043 B JS | Google Fonts (failed offline) |
| `/structure` (`/canvas`) | `app/static/structure.html` | Observed tactical topology (EPA hull, width/depth, pressing/rest-defence) | 634 | 63,353 B | Google Fonts (failed offline) |
| `/warroom` | `app/static/warroom.html` + `scenario_client.js` | Scenario intervention whiteboard (`fixed_context`, `physics`, `reactive`) | 655 | 66,464 B | Google Fonts (failed offline) |
| `/analytics` | `app/static/analytics.html` | Time-series danger space, counterfactual delta & empirical readiness | 614 | 44,438 B | Google Fonts (failed offline) |
| `/coach` | `app/static/coach.html` | Evidence-grounded Coach AI Q&A + optional Gemini status | 516 | 34,896 B | Google Fonts (failed offline) |
| `/admin` | `app/static/admin.html` | Authenticated telemetry log, Gemini vault & cache flush | 321 | 27,866 B | Google Fonts (failed offline) |
| `/404` & catch-all | `app/static/404.html` | Out-of-bounds tactical recovery route | 319 | 13,385 B | Google Fonts (failed offline) |
| `/index.html` | `app/static/index.html` | Standalone `?nohub` fallback entry | 126 | 6,373 B | Google Fonts (failed offline) |
| Legacy blocked (`404`) | `studio.js`, `Episode07Pitch.tsx`, `data/episode_07_*.json` | Segregated in `app/server.py:87-94` | N/A | N/A | N/A |

---

## 2. Prioritized Audit Findings (`P0` / `P1` / `P2`)

### P0 — Critical Functional, Data Truth & Accessibility Defects

1. **[Verified — Code + Screenshot `analytics_desktop.png`] Broken Empirical Readiness JSON Schema Binding on `/analytics`**
   - **Evidence:** [`app/static/analytics.html:1115-1122`](../app/static/analytics.html) reads `r.empirical_status`, `r.blocked_quantities`, and `r.matches_indexed` from `/api/evaluation/readiness`, whereas [`EmpiricalReadinessReport`](../src/tempo/eval/predictive_causal.py#L435-L445) returns `empirical_validation_status`, `available_empirical_matches`, `required_empirical_matches_for_calibration`, and `readiness_matrix`.
   - **Observed Impact:** Rendered UI displays `"Empirical calibration status: undefined (0 multi-match quantities blocked on 1 local match)."`

2. **[Verified — Code] Truthful Scenario Pitch-Control Heatmap Missing on `/matches`**
   - **Evidence:** [`app/static/matches.js:205-238`](../app/static/matches.js) requests `/api/pitch_control/{epId}/{f}?counterfactual=true|false`, which in [`app/server.py:747-760`](../app/server.py) only computes fixed-context `ep.cf_def_coords` and ignores any active `physics_*` or `reactive_*` `scenario_id`.
   - **Impact:** Toggling `Pitch control` in compare mode for Physics-v1 or Reactive Multi-Agent-v1 scenarios either shows stale fixed-context contours or misrepresents spatial pressure.
   - **Plan:** Add narrow backward-compatible `scenario_id: Optional[str] = None` support to `GET /api/pitch_control/{episode_id}/{frame_idx}` evaluating `SpatialEngine` on `scenario.modified_def_coords[f]` + `scenario.modified_att_coords[f]` (cached safely), and pass `scenario_id` from `matches.js`.

3. **[Verified — Code + Chrome `audit_before.json` (`rgb(84, 91, 80)`)] WCAG AA Contrast Failure on `--quiet` Text**
   - **Evidence:** `--quiet: #545B50` (`rgb(84, 91, 80)`) on `#0D0F0C` / `#000000` yields **`2.66:1`** contrast ratio across all 8 HTML templates (`matches.html:40`, `warroom.html:36`, `analytics.html:36`, `structure.html:36`, `coach.html:36`, `admin.html:36`, `landing.html:43`, `404.html`), failing WCAG AA (`4.5:1` for `10px–11.5px` uppercase `.eyebrow`, `.side-label`, `.metric-note`, admin help text).
   - **Fix:** Raise `--quiet` to `#939D8F` (`~6.8:1` on `#0D0F0C`) and refine `--muted` to `#B0B8AD` (`~9.1:1`) in shared CSS tokens.

4. **[Verified — Code + Screenshot `matches_desktop.png` & `coach_desktop.png`] Duplicated Sidebar Links & Deceptive Navigation**
   - **Evidence:** In `matches.html`, `structure.html`, `warroom.html`, `analytics.html`, and `coach.html` (`coach.html:603-642`), the **Club workspace** section duplicates links back to the same 4 routes under false titles (`Matches -> /matches`, `Teams & squads -> /warroom`, `Players & telemetry -> /analytics`, `Post-match dossier -> /coach`).
   - **Fix:** Replace duplicated nav items with a crisp single-truth navigation rail (`/`, `/matches`, `/structure`, `/warroom`, `/analytics`, `/coach`, plus compact `/admin` footer link) with consistent active state (`aria-current="page"`).

5. **[Verified — Code] Coach AI (`/coach`) Ignores `scenario_id`, Lacks Duplicate-Submit Lock & LLM Status Display**
   - **Evidence:** [`app/static/coach.html:767-843`](../app/static/coach.html) never parses `?scenario_id=`, does not attach `scenario_id` to `POST /api/coach_ai/query`, leaves `#coachSendBtn` and quick-prompt chips enabled during in-flight fetches, uses stale bottom-left `"SCM Model v4.2 Active"` (`coach.html:658`), lacks `/api/llm_status` indicator, and lacks retry on error.

6. **[Verified — Chrome `audit_before.json`] Missing Skip Links, Focus Management & Accessible Canvas Alternatives**
   - **Evidence:** Zero active routes include a keyboard skip link (`skipLink: false` on all 8 routes in `audit_before.json`), modal dialogs and slide-over drawers on `/matches` lack focus trapping and focus restoration on close, `/warroom` lacks numeric `<input type="number">` precision fields + Undo (`Ctrl+Z`) + in-page scenario validation output before redirecting, and `/matches` lacks an accessible tabular/list readout accompanying `#pitchCanvas`.

### P1 — Architectural Hygiene, Visual Discipline, Data Visualization & Responsiveness

7. **[Verified — Chrome `audit_before.json` `failedExternal`] Offline Google Fonts Failures & 5,950+ Lines of Inline CSS Duplication**
   - **Evidence:** Every route fails external `https://fonts.googleapis.com` (`net::ERR_NAME_NOT_RESOLVED` offline) because external font stylesheets are duplicated in every `<head>`, alongside ~6,000 lines of repeated `:root` / `.topbar` / `.sidebar` / `.btn` / `.card-panel` inline CSS across 8 files. Meanwhile `studio.css` (122KB) and `workstation.css` (58KB) sit unused.
   - **Fix:** Introduce a lean shared design-system stylesheet [`app/static/tempo_core.css`](../app/static/tempo_core.css) + tiny shared navigation/focus/UI utility [`app/static/tempo_ui.js`](../app/static/tempo_ui.js) using clean offline system UI + monospace stacks (`--font`, `--mono`), semantic tokens, reduced-motion rules, crisp borders (removing blurry neon halo `box-shadow` glow and dark-blue `#0b0f14` topbar bleed), and link it across active pages.

8. **[Verified — Screenshot `analytics_desktop.png`] Broken Chart Layout & Missing Axes/Table on `/analytics`**
   - **Evidence:** `#mcBarsContainer` in [`app/static/analytics.html:887`](../app/static/analytics.html) wraps `mc-bar` elements into unaligned rows instead of a proper scaled dual-series SVG/bar chart with Y-axis min/max units (`m²`), legend, keyboard focus/tooltip values, `scenario_id` parity, and accessible summary table + CSV export.

9. **[Verified — Screenshot `structure_desktop.png`] Ball Distance `—` & Missing Tactical State Breakdown on `/structure`**
   - **Evidence:** On initial load in `structure_desktop.png`, `Distance to Ball` in the Player Node Inspector renders `—` because `loadEpisode()` populates `#inspCoord`/`#inspPpc` but skips calculating ball distance (`structure.html:1583-1593`). Additionally, 3 redundant header badges and wrapped KPI titles clutter the top strip while Phase 04 `pressing` / `rest_defence` / `overload` candidate metrics are compressed into a single subtitle sentence.

10. **[Verified — Screenshot `landing_desktop.png` & Code] Landing Page Stale Roadmap/FAQ Claims & Canvas Label Collisions**
    - **Evidence:** [`app/static/landing.html:1370-1394`](../app/static/landing.html) lists implemented Phases 03–08 features (Sportscode XML, Reactive policies, Convex hulls) as "Next / Later" roadmap items; `landing.html:1470-1480` refers to `"Phase 01 TEMPO"`; lines `13-14` point OpenGraph tags to external nonexistent `tempo-football.org`; `step-toggle-bar` buttons lack `role="tab"`/`aria-selected`; canvas text `"95.1m ANCHOR PLANE"` collides with CB #20 and `"9.2m CORRIDOR VOID"` collides with ball `#9`; hero/primary CTAs carry neon `box-shadow` halos.

11. **[Verified — Screenshot `matches_mobile.png` & `warroom_desktop.png`] Mobile Control Wrapping, Toast Collision & War Room Workflow Gaps**
    - **Evidence:** On `390px` mobile (`matches_mobile.png`), `.head-tools` pill soup (`METRICA GAME 1`, `PHASE: —`, `VIDEO: CHECKING`) clutters headers; `.segment` text wraps `"What-\nif"`; bottom toast overlaps panel cards; `/matches` shows raw `"LOADING"` / blank canvas until asynchronous catalog hydration finishes without structured loading/error retry states. On `warroom.html:834`, stale copy `"Live PPCF & multi-agent re-simulation are scheduled for Phases 06–08."` remains alongside `"Sandbox engine calibrated"` in sidebar (`warroom.html`).

12. **[Verified — Screenshot `admin_desktop.png` & Code] Admin Console Confirmation, Iconography & Landmark Hygiene**
    - **Evidence:** `admin.html:367` uses `🔐` emoji; destructive `flushCacheBtn` and key overwrite run with zero confirmation dialog; `tab-bar` lacks ARIA tab roles; `<div class="container">` lacks `<main>`; submit buttons lack in-flight disabled states.

### P2 — Minor Polish & Parity Improvements

13. **[Verified — Code] Timeline Scrubbing Keyboard & Period/Frame Context (`matches.html` / `matches.js`)**
    - **Evidence:** `#timelineTrack` slider lacks direct keyboard arrow key handling when focused (`ArrowLeft`/`ArrowRight`/`Home`/`End`), `aria-valuetext` timestamps, and clear distinction between `Candidate Domino Frame` vs `Evaluation / Shot Frame` markers.
14. **[Verified — Code] Inconsistent Brand Copy Across `404.html` & `index.html`**
    - **Evidence:** Hardcoded `#1C2635` hover background in `index.html:77`, mismatched brand pills, and external font links on `404.html` & `index.html`.
15. **[Untested in Before Run]** Authenticated Admin interactive flows in Chrome (`login -> audit logs -> cache flush` with dummy token) and War Room drag + scenario apply roundtrip in Chrome — scheduled for verification in **Final QA (`after`)** browser run.

---

## 3. Phased Execution Plan (Phase 10R)

1. **Foundation (`tempo_core.css` + `tempo_ui.js` + Narrow Backend PPCF Scenario Support):**
   - Extract cohesive WCAG-AA-compliant tokens, sidebar/topbar chrome, skip links, buttons, status pills, focus-trap/modal/toast helpers, reduced-motion styles, and responsive breakpoints into [`app/static/tempo_core.css`](../app/static/tempo_core.css) + [`app/static/tempo_ui.js`](../app/static/tempo_ui.js).
   - Remove duplicate external `fonts.googleapis.com` links across all static HTML pages.
   - Add optional backward-compatible `scenario_id` query parameter to `GET /api/pitch_control/{episode_id}/{frame_idx}` in [`app/server.py`](../app/server.py) and `EpisodeCatalog.get_frame_pitch_control_payload` (`episode_catalog.py`) so Compare-mode Pitch Control surfaces are strictly truthful for Fixed-Context, Physics-v1, and Reactive Multi-Agent-v1 scenarios.
2. **Page-by-Page Implementation:**
   - **Landing (`/`)** — accurate Phase 00–10 summary, live API episode hydration with offline fallback, label-collision-free turf canvas, accessible tabs, honest limitations, zero stale roadmap claims.
   - **Match Center (`/matches`)** — cleaner workspace hierarchy (consolidated single sidebar, compact metadata strip, explicit loading/error/retry banner), scenario-aware `/api/pitch_control?...&scenario_id=`, accessible player roster table beside canvas, accessible timeline track (`Home`/`End`/arrows + period/candidate/shot markers), focus-trapped/restored drawer & dialogs, clean mobile responsiveness.
   - **War Room (`/warroom`)** — numeric X/Y inputs synced to sliders, horizon/seed controls, `Ctrl+Z` undo stack, duplicate-submit guard, **in-page `"Evaluate Scenario"` preview** showing backend `physically_feasible`, reachability & policy comparison *before* opening Match Center, removal of stale Phase 06–08 / calibrated copy.
   - **Structure (`/structure`)** — fix initial `Distance to Ball` readout, cleanly elevate Phase 04 `possession`/`phase`/`pressing`/`rest_defence`/`overload` candidate metrics into dedicated structured rows alongside EPA hull metrics, remove badge clutter.
   - **Analytics (`/analytics`)** — fix `/api/evaluation/readiness` schema binding (`empirical_validation_status`, `readiness_matrix`), add `scenario_id` comparison support, replace wrapped bar blocks with true SVG dual-series time-series chart (Y-axis `m²`, tooltips/focus, candidate/shot markers) + accessible data table + CSV export.
   - **Coach (`/coach`)** — wire `scenario_id` context + `/api/llm_status` explicit badge, disable duplicate submits cleanly during in-flight requests, add retry button on error, `aria-live="polite"` stream, fix stale `v4.2` footer copy.
   - **Admin (`/admin`) & `404` / `index.html`** — replace `🔐` emoji with vector SVG, add `<main>` landmark, ARIA tabs, destructive confirmation guard for cache flush & key overwrite, clean offline system fonts & cohesive tokens.
3. **Full Industrial QA (`F1–F7`):**
   - Add [`tests/test_frontend_industrial.py`](../tests/test_frontend_industrial.py) + expanded Node.js pure-logic & DOM-safe tests + Chrome 158 headless AFTER audit across all 8 routes & 5 viewports + full `pytest` regression (`73 passed`) + `compileall` + `node --check`.

---

## 4. Before → After Resolution Matrix (Verified Post-Edit)

| ID | Severity | Finding Summary | Resolution Applied | Verification Evidence |
|---|---|---|---|---|
| 1 | P0 | Broken readiness JSON schema on `/analytics` (`undefined`) | Bound exact keys `empirical_validation_status`, `available_empirical_matches`, `required_empirical_matches_for_calibration`, `readiness_matrix` + CSS `.readiness-row` | `analytics_desktop.png` (`after/`), Chrome CDP `hasUndefinedText: false`, `tests/test_frontend_industrial.py` (`PASS`) |
| 2 | P0 | Pitch Control `/api/pitch_control/{id}/{f}` ignored active `scenario_id` | Added bounded `_spatial_bundles` LRU in `ScenarioStore`, full-frame scenario inputs & fail-closed unavailable check in `EpisodeCatalog`, optional `scenario_id` query param in `app/server.py`, and `matches.js` scenario cache key + fetch param | `tests/test_frontend_industrial.py::test_pitch_control_scenario_parity_across_engines_and_fail_closed` (`PASS`), Chrome CDP verified `counterfactual=true&scenario_id=scn_...` |
| 3 | P0 | `--quiet` (`#545B50`, `2.66:1`) failed WCAG AA contrast across all pages | Extracted [`app/static/tempo_core.css`](../app/static/tempo_core.css) with `--quiet: #939D8F` (`~6.8:1`) and `--muted: #B0B8AD` (`~9.1:1`) | Chrome `audit_after.json` confirms `quietColor: "rgb(147, 157, 143)"` across all workstation routes (`PASS`) |
| 4 | P0 | Duplicated `Club workspace` sidebar links & false route titles | Consolidated all workstation pages onto one single-truth navigation rail (`Match Center`, `Structure & Topology`, `Tactical War Room`, `Counterfactuals`, `Coach Copilot`, `Overview`, `Admin Vault`) + `#sidebarBackdrop` | `tests/test_frontend_industrial.py` verifies `"Club workspace" not in html`, `after/*.png` (`PASS`) |
| 5 | P0 | `/coach` ignored `?scenario_id=`, lacked duplicate-submit lock, `/api/llm_status`, & retry | Wired `?scenario_id=` loading + chip + cross-links, live `/api/llm_status` check (`has_api_key`), `aria-live="polite"`, disabled in-flight lock, error retry, removed stale `SCM Model v4.2 Active` | Chrome CDP interactive flow: `Scenario scn_b75831a9`, `debriefCards: 2`, `statusLabel: "Deterministic Rule Engine"` (`PASS`) |
| 6 | P0 | Zero skip links, missing modal focus trap/restoration & canvas table fallback | Added `.skip-link` to all 9 HTML templates; [`app/static/tempo_ui.js`](../app/static/tempo_ui.js) `initFocusTrap` (`onOpen`/`onClose`/`destroy`) + `initSidebarNavigation`; accessible `#backlineRosterBody` table on `/matches` | `skipLink: true` across all 8 routes × 5 viewports in Chrome `audit_after.json`, `rosterRows: 4`, `drawerOpen/Closed: true` (`PASS`) |
| 7 | P1 | Offline Google Fonts failures (`ERR_NAME_NOT_RESOLVED`) & ~6k lines duplicated CSS | Removed all `fonts.googleapis.com` / `fonts.gstatic.com` links across all 9 HTML pages; linked offline system UI/mono fonts via `tempo_core.css` & `landing.html` | Chrome `audit_after.json`: `externalUrlsObserved: []`, `totalConsoleErrors: 0`, `totalPageExceptions: 0` (`PASS`) |
| 8 | P1 | Broken `#mcBarsContainer` wrapped bars & missing axes/table on `/analytics` | Replaced with scaled `#dangerSeriesSvg` (`path` curves + Y-axis `m²` + candidate frame marker), sampled summary `<table class="data-table">`, and CSV export | `analytics_desktop.png` (`after/`), Chrome CDP `svgPathCount: 2`, `tableRowCount: 26` (`PASS`) |
| 9 | P1 | `/structure` showed `Distance to Ball: —` and compressed Phase 04 state into subtitle | Computed `#inspDistBall` from `ball_coords[f]` in `loadEpisode()`; fixed `/api/tactical_state/{id}?frame_idx=` binding (`tac.frame`) populating 6 dedicated inspector fields | `structure_desktop.png` (`after/`), Chrome CDP `inspDistBall: "4.2m"`, `tacPoss: "home (observed_event)"`, `tacRestDef: "7 (1+6)"` (`PASS`) |
| 10 | P1 | `/landing` stale Roadmap/FAQ, false `tempo-football.org` OG tags & canvas text collisions | Updated Roadmap & FAQ to Phase 10 parity, pointed Concept cards to internal studio routes, added `role="tab"`/`aria-selected`, relocated `95.1m ANCHOR PLANE` & `CB #21` labels, added `/api/episode/ep_07_goal_player10` live hydration | `landing_desktop.png` (`after/`), Chrome CDP `step3Selected: "true"`, `ppcfText: "0.433"` (`PASS`) |
| 11 | P1 | `/matches` `390px` horizontal widening (`497px`), wrapped `What-if` segment, toast overlap; `/warroom` stale copy | Wrapped `.head-tools` on mobile, added `white-space: nowrap` on `.segment`, repositioned mobile `.toast-region`, synced War Room numeric inputs + `Ctrl+Z` undo + in-page `Evaluate Scenario Preview` + removed `Phases 06–08` | `matches_mobile.png` (`scrollWidth: 390, innerWidth: 390, overflowX: false`), War Room `reactive_multi_agent_simulated` -> Match Center roundtrip (`PASS`) |
| 12 | P1 | `/admin` `🔐` emoji, unconfirmed cache flush, missing ARIA tabs & `<main>` | Replaced emoji with vector SVG lock, added `<main>`, `role="tablist"`/`role="tab"`, `#flushConfirmBox` confirmation guard, in-flight disabled states | `admin_desktop.png` (`after/`), Chrome CDP unlock -> flush modal open/cancel verified (`PASS`) |
| 13 | P2 | `/matches` timeline keyboard scrubbing & marker differentiation | Added `ArrowLeft`/`ArrowRight`/`Home`/`End` + `aria-valuetext` on `#timelineTrack`, guarded global arrows with `TempoUI.isEditableElement`, styled distinct candidate vs shot markers | Verified in `matches.js` & `tests/test_frontend_industrial.py` (`PASS`) |
| 14 | P2 | Inconsistent styles on `404.html` & `index.html` | Migrated both onto `tempo_core.css`, `.skip-link`, `<main>`, and accessible contrast | Verified in `audit_after.json` (`PASS`) |
| 15 | Verify | Before-run gaps in Admin & War Room interactive verification | Verified full interactive flows in isolated loopback Chrome `158.0.8127.37` (`audit_screenshots/after/`) + `73` pytest tests (`tests/test_frontend_industrial.py` included) | `73 passed, 1 warning in 220.47s (exit 0)` (`PASS`) |

Visual snapshots preserved at:
- Before: `docs/audit_screenshots/before/*.png` (16 screenshots)
- After: `docs/audit_screenshots/after/*.png` (16 screenshots)

