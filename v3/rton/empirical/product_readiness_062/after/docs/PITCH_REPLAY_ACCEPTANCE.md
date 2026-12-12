# TEMPO Pitch Replay Replacement & Visualizer Industrialization — Acceptance Document

**Status:** Run 11 rejected by owner; historical test evidence below is not visual acceptance. Owner explicitly adopted the additive SkillCorner-style replay into Match Center (`/matches`) on 2026-12-12 (`product_readiness_062`); final integrated visual acceptance remains pending owner inspection.  
**Date:** 2026-11-30 (Historical Run 11) / 2026-12-12 (Integrated Replay Adoption)  
**Harness / Environment:** Local Isolated FastAPI, Windows Python 3.14.0, Node.js v22.21.0, Chrome 158.0.8127.37  
**Test Suite Result:** 89 passed, 1 warning (exit 0)  
**Chrome CDP Playback Stream:** 1,212 frames / 10.09s (120.1 visual FPS), 0 console errors

> **Historical Preservation & Adoption Update (2026-12-12):**  
> - **Historical Run 11 verdict preserved:** Run 11 rejection and all historical Run 11 tables/metrics below remain untouched and are *not* retroactively reclassified as visual acceptance.  
> - **New owner directive (`product_readiness_062`):** Owner explicitly approved adopting the additive SkillCorner-style `/replay` presentation/interaction as TEMPO's main product pitch replay in Match Center (`/matches`), unified via shared `app/static/skillcorner_replay_core.js` across `TempoPitchReplay` (`/matches`, `/coach`), `/replay` (backward-compatible focused view), `/warroom`, and `/structure`.  
> - **Pending gate:** Final integrated visual acceptance in Match Center on actual owner match data remains pending owner inspection.    

---

## 1. Executive Summary & Scope

The legacy TEMPO pitch rendering suffered from fundamental structural, visual, and operational flaws:
1. **Jerky, Stuttering Playback:** Even though `requestAnimationFrame` calculated floating-point frame advancement, the canvas renderer floored the index (`Math.floor(state.currentFrame)`), causing player discs and the ball to freeze for 2–5 frames on 60Hz/120Hz displays and jump abruptly at 25Hz.
2. **Inaccurate Pitch Markings:** Lines were drawn using arbitrary percentages of canvas width and height rather than regulation metric geometry. The center circle was oversized (~10.2m instead of FIFA 9.15m), penalty spots were misplaced, **penalty arcs (D-box) were missing entirely**, **corner arcs were missing entirely**, **center spot was missing**, and goal posts were crude 5px bars.
3. **Smudged, Blurry Ball Rendering:** The match ball was rendered with an exaggerated yellow glow (`c.shadowColor = 'rgba(255, 230, 0, 0.8)'`, `c.fillStyle = '#FFE600'`), making it look like a blurry yellow smudge rather than an authoritative match ball.
4. **Code Duplication & Fragmentation:** `matches.js`, `warroom.html`, `structure.html`, and `landing.html` all maintained fragmented, duplicated pitch drawing functions with inconsistent coordinate systems.
5. **Misleading Studio Startup Banner:** `run_studio.py` claimed "William Spearman (2018) Pitch Control Engine" despite running an uncalibrated fastest-arrival logistic baseline, and lacked friendly occupied-port error handling.

All of these issues have been completely resolved by:
- Vendoring verified, regulation football pitch geometry adapted from `probberechts/d3-soccer` (MIT License, v0.2.0) into `app/static/vendor/d3_soccer_pitch.js`.
- Engineering a unified, high-DPR, refresh-rate-independent `TempoPitchReplay` engine (`app/static/tempo_pitch_replay.js`) featuring sub-frame 25 FPS linear visual interpolation, strict missing-gap handling, independent white match ball rendering, interactive player inspection, and comprehensive transport controls.
- Upgrading Match Center, Tactical War Room, Structure & Topology, and Landing pages.
- Correcting `run_studio.py` and adding non-destructive port conflict guidance.
- Adding comprehensive unit tests (`tests/test_pitch_replay.py`), running the full 89-test regression suite, and conducting an automated headless Chrome CDP loopback audit.

---

## 2. Upstream Investigation & Vendoring Contract

### 2.1 Upstream Evaluation: SkillCorner vs d3-soccer
- **Correction (2026-11-30):** The earlier claim that SkillCorner has no client-side JavaScript viewer was incorrect. The official complete browser viewer exists at `viz_tools/SkillCorner_Tracking_Viewer.html`, verified at revision `4340d274572876239c154c90bc507a9b3250a656` under the repository MIT license. It is archived with the license and checksums in `app/static/vendor/skillcorner/`. `/replay` adapts its actual complete rendering, transport and controls to canonical TEMPO episode data. The old `/matches` renderer remains pending visual approval.
- **d3-soccer (`probberechts/d3-soccer`, Pieter Robberechts, MIT License, v0.2.0):** Authoritative, verified open-source football pitch geometry component providing exact FIFA regulation dimensions:
  - Standard Pitch: $105.0\,\text{m} \times 68.0\,\text{m}$
  - Penalty Box: $16.5\,\text{m} \times 40.32\,\text{m}$ (vertically centered from $y=13.84$ to $y=54.16$)
  - Goal Area (6-yard box): $5.5\,\text{m} \times 18.32\,\text{m}$ (vertically centered from $y=24.84$ to $y=43.16$)
  - Center Circle: radius $9.15\,\text{m}$, centered at $(52.5, 34.0)$
  - Center Spot: at $(52.5, 34.0)$
  - Penalty Spots: $11.0\,\text{m}$ from each goal line at $(11.0, 34.0)$ and $(94.0, 34.0)$
  - Penalty Arcs (D-box): radius $9.15\,\text{m}$ centered on penalty spots, intersecting the penalty box boundary at $\pm \arccos(5.5 / 9.15) \approx \pm 53.05^\circ$
  - Corner Arcs: radius $1.0\,\text{m}$ at all four pitch corners
  - Goal Frames: depth $2.0\,\text{m}$, width $7.32\,\text{m}$ with post and crossbar geometry

### 2.2 Local Vendoring Implementation
The geometry adapter is vendored locally at:
`app/static/vendor/d3_soccer_pitch.js`
- **License:** MIT License preserved in header with copyright notice to Pieter Robberechts (2020).
- **Isolation:** Zero external network calls, zero CDN script tags, zero npm global/local package dependencies.
- **Compatibility:** Universal Module Definition (UMD) supporting direct browser script inclusion, CommonJS (`require`), and AMD.

---

## 3. Core Engine Architecture (`TempoPitchReplay`)

The reusable replay engine is implemented in `app/static/tempo_pitch_replay.js`:

```
+-----------------------------------------------------------------------------------+
|                                TempoPitchReplay                                    |
|                                                                                   |
|  +---------------------+  +------------------------+  +------------------------+  |
|  | D3SoccerPitch Geom  |  | Sub-frame Interpolator |  | Clock & Transport Mgr  |  |
|  | Exact FIFA 105x68m  |  | Linear between valid   |  | 0.25x, 0.5x, 1x, 2x    |  |
|  | D-arcs, corner arcs |  | Gap-holding safety     |  | Step [<] [>], Scrubber |  |
|  +---------------------+  +------------------------+  +------------------------+  |
|                                                                                   |
|  Layer Architecture (Bottom to Top):                                              |
|  [1] Turf mowing stripes                                                          |
|  [2] PPCF Pitch control surface heatmap (bounded to touchlines)                   |
|  [3] Regulation pitch lines, center circle/spot, penalty & D-arcs, goal frames    |
|  [4] Tactical overlays (Def line, backline chain, max gap corridor, Zone 14)     |
|  [5] Player movement trails (ghost fading positions)                              |
|  [6] Outlined player discs (Red ATT, Green DEF, Causal halo) + bold jersey text  |
|  [7] Match Ball (Solid white #FFFFFF, crisp dark stroke #111827, topmost)         |
|  [8] Interactive selection halo & floating telemetry card                         |
+-----------------------------------------------------------------------------------+
```

### 3.1 Sub-frame Linear Visual Interpolation Contract
To eliminate stuttering on modern high-refresh displays while preserving scientific data integrity:
- **Continuous Replay:** For floating frame index $f$, let $f_0 = \lfloor f \rfloor$, $f_1 = f_0 + 1$, and $\alpha = f - f_0$.
  $$\vec{x}(f) = (1 - \alpha) \vec{x}(f_0) + \alpha \vec{x}(f_1)$$
- **Strict Scientific Guardrails:**
  1. *Adjacent Valid Only:* Linear interpolation occurs strictly when **both** $f_0$ and $f_1$ contain finite tracking observations.
  2. *Gap-Holding Safety:* When transitioning into an unobserved tracking gap ($f_0$ valid, $f_1$ null/NaN), the engine holds position at $f_0$. It **never interpolates towards missing data**.
  3. *Zero Coordinate Invention:* When $f_0$ is null or missing, the player or ball remains unobserved. No coordinates are invented.
  4. *Discrete Sample Snapping:* On pause, step, or manual seek, $\alpha$ is forced to $0$, snapping immediately to the exact discrete tracking observation.
  5. *Independent Match Ball:* The ball position is interpolated purely from optical ball coordinates. It is **never attached or magnetically snapped to the nearest player**.

### 3.2 High-Contrast Styling & Ball Visibility
- **Match Ball:** Rendered with a solid white fill (`#FFFFFF`), a crisp dark stroke (`#111827`, 1.5px), and a specular highlight tick, drawn on the topmost layer above all players and lines.
- **Player Discs:** Rendered with high-contrast outlines (Attacking: `#F85149`, Defending: `#2EA043`, Causal/Held: `#C9F0B1`, Causal/Risk: `#FF3B30`), high-contrast dark fills, and bold centered jersey numbers (`8.5px` JetBrains Mono).
- **Movement Trails:** Previous 3 frames rendered with progressive alpha fading (`0.36`, `0.24`, `0.12`).
- **Inspector Tooltip:** Clicking or hovering any player highlights them with a cyan halo (`#38BDF8`) and renders a real-time telemetry card displaying role, jersey number, velocity ($\text{m/s}$), and distance to ball ($\text{m}$).

---

## 4. Before vs After Root Cause Analysis

| Dimension | Legacy Implementation | Industrialized Implementation |
|---|---|---|
| **Playback Smoothness** | Discrete frame flooring `Math.floor(currentFrame)` caused stuttering 25Hz jumps on 60Hz/120Hz screens. | Sub-frame visual interpolation between adjacent valid frames yields silky-smooth 120 FPS rendering. |
| **Pitch Markings** | Arbitrary percentages of canvas size. Oversized 10.2m center circle. | Exact FIFA 105m × 68m regulation geometry adapted from `d3-soccer` (MIT). |
| **Penalty Arcs (D-box)** | Completely missing. | Rendered with exact 9.15m radius arc intersecting penalty box boundary at $\pm 53.05^\circ$. |
| **Corner Arcs** | Completely missing. | Exact 1.0m radius quarter-circles rendered at all 4 pitch corners. |
| **Center Spot** | Completely missing (only penalty spots drawn). | Exact 0.3m center kickoff spot rendered at $(52.5, 34.0)$. |
| **Goal Frames** | Crude 5px rectangular bars. | Exact 2.44m × 7.32m goal frames with crossbars and net mesh pattern. |
| **Match Ball** | Blurry yellow glow smudge (`c.shadowColor = 'rgba(255, 230, 0, 0.8)'`). | Crisp solid white fill (`#FFFFFF`) with dark outline (`#111827`, 1.5px) on topmost layer. |
| **Controls** | Basic Play/Pause button only. | Full transport bar: Play/Pause, Step Back (`[<]`), Step Forward (`[>]`), Speeds (`0.25x`, `0.5x`, `1x`, `1.5x`, `2x`), scrubber slider. |
| **Keyboard Navigation** | Unbound or limited. | Space (Play/Pause), Left/Right Arrows (Step 1 frame), Home (Rewind), `[` and `]` (Speed adjust). |
| **Interactive Inspector** | Static text label only. | Interactive player click/hover with halo and velocity/distance telemetry card. |
| **Cross-Page Code** | 4 separate canvas drawing functions. | Unified `TempoPitchReplay` engine + `D3SoccerPitch` geometry adapter shared across all views. |

---

## 5. Page-by-Page Integration

1. **Match Center (`app/static/matches.html` & `app/static/matches.js`):**
   - Canvas driven by `TempoPitchReplay`.
   - Rich transport bar: Play/Pause, Step Back (`#stepBackBtn`), Step Forward (`#stepForwardBtn`), Speed selector (`#replaySpeedSelect`), timeline scrubber (`#timelineTrack`).
   - Integrated with Pitch Control (PPCF) surface endpoint, counterfactual compare mode, and sequence looping mode.
   - Whiteboard drag-and-drop support for candidate defender repositioning with automatic telemetry updates.
2. **Tactical War Room (`app/static/warroom.html`):**
   - Pitch field upgraded to `D3SoccerPitch` regulation geometry and turf striping.
   - High-contrast player discs and crisp white match ball with dark outline.
   - Interactive drag-and-drop defender relocation preserved with full Scenario REST API evaluation parity.
3. **Structure & Topology (`app/static/structure.html`):**
   - Upgraded to `D3SoccerPitch` regulation geometry and turf striping.
   - Convex hull, Zone 14 aperture, passing vectors, and rest-defense metrics fully synchronized.
4. **Overview & Hero (`app/static/landing.html`):**
   - High-contrast player discs, crisp white match ball with dark outline, and regulation attacking third markings.

---

## 6. `run_studio.py` Corrections

1. **Banner Correction:**
   - Misleading line: `print("  • Physics:      William Spearman (2018) Pitch Control Engine")`
   - Corrected line: `print("  • Physics:      Fastest-arrival logistic pitch control baseline (uncalibrated defaults)")`
2. **Occupied-Port Detection (`is_port_in_use`):**
   - Non-destructive TCP bind probe using standard library `socket`.
   - If port 8000 is occupied, displays a friendly notice explaining that another instance is running, and provides copy-paste commands to specify `TEMPO_PORT` in PowerShell or Bash.
   - Does **not** attempt automatic process killing (`kill` or `taskkill`), respecting user safety and system boundaries.

---

## 7. Verification & Audit Evidence

### 7.1 Python & Node.js Test Suite
```powershell
python -m pytest tests -q
89 passed, 1 warning in 276.58s
```
- **New Test File:** `tests/test_pitch_replay.py` (6 tests passed):
  - `test_d3_soccer_pitch_geometry_specifications`: Verifies 105m × 68m, 9.15m center circle, 11m penalty spots, 16.5m penalty box, 5.5m goal area, 9.15m D-arcs, 1.0m corner arcs.
  - `test_tempo_pitch_replay_subframe_interpolation_and_gap_rules`: Verifies midpoint interpolation at $\alpha=0.5$, gap-holding safety, no coordinate invention on missing data, discrete sample snapping on seek, and coordinate round-trip precision.
  - `test_tempo_pitch_replay_speed_controls_and_step`: Verifies 0.25x, 2.0x, speed clamping, and integer frame stepping.
  - `test_run_studio_banner_and_port_handling`: Verifies banner text, `is_port_in_use` socket detection on bound/free ports.
  - `test_static_html_routes_script_integration`: Verifies script tags in `matches.html`, `warroom.html`, `structure.html`.
  - `test_js_syntax_checks_pass`: Verifies `node --check` across `d3_soccer_pitch.js`, `tempo_pitch_replay.js`, and `matches.js`.

### 7.2 Headless Chrome CDP Playback Stream Audit
An automated audit was executed via Chrome DevTools Protocol against an isolated Uvicorn server:
- **Duration:** 10.09 seconds continuous playback stream
- **Total Renders:** 1,212 frames
- **Measured Visual FPS:** 120.1 FPS (fluid rendering on high-refresh display)
- **Tracking Clock Advance:** ~25.4 FPS native optical progression (advancing from frame 167 to 269, looping seamlessly)
- **Console Errors / Uncaught Exceptions:** **0** (0 required)

### 7.3 Screenshot Evidence Ledger
High-resolution screenshots were captured and archived in `docs/audit_screenshots/pitch_replay/`:

| File Name | Route | Viewport | Size | Description |
|---|---|---|---|---|
| `matches_desktop_1440x900.png` | `/matches` | 1440 × 900 | 172.8 KB | Full Match Center desktop workstation with regulation pitch, high-contrast players, white ball, and transport bar |
| `matches_laptop_1280x720.png` | `/matches` | 1280 × 720 | 121.7 KB | Match Center laptop responsive layout with pitch and telemetry strip |
| `matches_mobile_390x844.png` | `/matches` | 390 × 844 | 66.4 KB | Match Center mobile portrait layout with touch transport controls |
| `warroom_desktop_1440x900.png` | `/warroom` | 1440 × 900 | 145.8 KB | Tactical War Room with regulation D-arcs, corner arcs, and counterfactual defender relocation |
| `structure_desktop_1440x900.png` | `/structure` | 1440 × 900 | 162.5 KB | Structure & Topology view with convex hull and regulation markings |
| `landing_desktop_1440x900.png` | `/` | 1440 × 900 | 393.1 KB | Overview landing page with interactive anchor plane component and white ball |
| `matches_post_playback_1440x900.png` | `/matches` | 1440 × 900 | 165.9 KB | Match Center state captured immediately following the 10s playback stream |
| `playback_audit_report.json` | N/A | Telemetry | 4.8 KB | JSON telemetry recording second-by-second frame progression, render counts, and console health |

---

## 8. Summary Checklist of Acceptance Gates

- [x] **Upstream Vendoring:** `app/static/vendor/d3_soccer_pitch.js` created with exact FIFA regulation geometry from `probberechts/d3-soccer` (MIT License).
- [x] **Unified Replay Engine:** `app/static/tempo_pitch_replay.js` implemented with high DPR, sub-frame linear visual interpolation, independent clock manager, and comprehensive layer stack.
- [x] **Scientific Integrity:** Strictly visual interpolation; discrete sample snapping on seek/pause; no interpolation across gaps; ball never attached to players.
- [x] **Visual Redesign:** Match ball rendered with crisp white fill (`#FFFFFF`) and dark stroke (`#111827`) on topmost layer (zero yellow glow); player discs outlined with high contrast and readable jersey numbers.
- [x] **Full Transport Controls:** Play/Pause, Step Back (`[<]`), Step Forward (`[>]`), Speeds (`0.25x`, `0.5x`, `1.0x`, `1.5x`, `2.0x`), frame scrubber, elapsed clock.
- [x] **Cross-Page Unification:** Upgraded `matches.html`, `warroom.html`, `structure.html`, and `landing.html`.
- [x] **run_studio.py Correction:** Corrected physics baseline description; added friendly port conflict check without killing processes.
- [x] **Full Test Suite Passing:** 89 passed tests across the repository.
- [x] **Headless Chrome CDP Audit:** 7 multi-viewport screenshots captured; 10s playback verified at 120.1 FPS with 0 console errors.
