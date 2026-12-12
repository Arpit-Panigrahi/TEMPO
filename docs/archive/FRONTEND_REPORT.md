# TEMPO Tactical Operating System: Frontend Architecture & Design Specification

> **System Version:** TEMPO v2.8 (High-Definition Tactical OS)  
> **Aesthetic Philosophy:** Obsidian Slate × Bloomberg Terminal × Premier League Video Suite × AI Copilot  
> **Engine:** 60 FPS HTML5 Retina Canvas with Cubic Hermite Sub-Frame Interpolation  
> **Aspect Ratio:** Exact 105:68 FIFA Regulation Football Pitch  

---

## 1. Webpage & Workspace Route Architecture

The frontend is structured as a decoupled multi-page application (MPA) interconnected through a persistent navigation rail, global shortcut engine, and cohesive design system.

```mermaid
graph TD
    Root["/ (Landing Page)"] --> Matches["/matches (Match Center & Scrubber)"]
    Root --> WarRoom["/warroom (Tactical Sandbox)"]
    Root --> Coach["/coach (AI Tactical Copilot)"]
    Root --> Analytics["/analytics (Causal Intelligence Hub)"]
    Root --> Admin["/admin (Security & Telemetry Console)"]
    Root --> Error404["/404 (Branded VAR Review)"]
    
    Matches <-->|1-Click Transition / 'W' Key| WarRoom
    Matches <-->|⌘J / Ctrl+J| Coach
    Matches <-->|Left Rail| Analytics
    WarRoom <-->|Left Rail| Matches
    Analytics <-->|Command Center| Matches
```

### Route Breakdown

| URL Route | Template File | Role & Primary Features | Key User Interactions |
| :--- | :--- | :--- | :--- |
| **`/`** | `app/static/landing.html` | **Executive Landing Page:** Project overview, Episode 07 illustrative walkthrough canvas, capability status, and roadmap. | Step walkthrough, navigation to Studio workspaces. |
| **`/matches`** *(alias: `/studio`)* | `app/static/matches.html` + `matches.js` | **Match Center Workspace:** 25 FPS pitch canvas, episode selector (Home & Away attacking directions), timeline scrubbing, observed vs fixed-context CF comparison, Sportscode/JSON/CSV exports. | Play/pause (`Space`), frame step (`←`/`→`), factual vs fixed-context CF toggle, geometric depth preview, episode selection. |
| **`/structure`** | `app/static/structure.html` | **Pitch & Structure Topology:** Convex hull Effective Playing Area (EPA), bounding span, compactness ratio, observed behind-ball player count, and player coordinate inspector. | Team focus toggle, layer toggles, player click inspection. |
| **`/warroom`** | `app/static/warroom.html` | **Tactical Sandbox & Whiteboard:** Interactive backline defender drag-and-drop, 2D backline gap calculation, telestration drawing tools. Cross-page scenario transfer disabled pending Phase 06. | Dragging backline defenders, drawing arrows/pen marks, resetting to observed or fixed-context CF coordinates. |
| **`/coach`** | `app/static/coach.html` | **Coach AI Copilot:** Episode-grounded natural-language query interface connected to `/api/coach_ai/query` (deterministic summary + optional Gemini narration). | Episode selection, quick queries, structured diagnostic responses. |
| **`/analytics`** | `app/static/analytics.html` | **Spatial Comparison Hub:** Displays episode observed vs fixed-context CF metrics and dangerous-space time series. Stochastic Monte Carlo rollouts disabled pending Phase 07–09. | Episode selection, observed vs CF time-series inspection. |
| **`/admin`** | `app/static/admin.html` | **Security & Telemetry Console:** Admin authentication, rate limiter / request audit log (DOM-safe text rendering), server cache flush, Gemini key vault. | Admin login, audit log filtering, API key rotation, cache flush. |
| **`/404`** | `app/static/404.html` | **Branded VAR Review Error Page:** Football VAR review themed error state with forgiving search auto-suggest and quick return buttons. | Typos search, navigation redirect to Home or Match Center. |
| **`/index.html`** | `app/static/index.html` | **Unified Multi-View Fallback:** Legacy single-page application container supporting client-side tab routing for offline/standalone deployments. | Seamless tab swapping without full page reloads. |

---

## 2. Color Palette & Design Tokens

TEMPO utilizes a dual-theme token architecture (Obsidian Slate Dark Mode as default, and Daylight Light Mode), powered by CSS custom properties defined in `app/static/studio.css`.

### 2.1 Obsidian Slate (Dark Mode — Default)

```
Surface & Background Hierarchy:
┌────────────────────────────────────────────────────────┐
│  --bg-root: #080A0F  (Deep Space Void)                 │
│  ┌──────────────────────────────────────────────────┐  │
│  │  --bg-panel: #0D1117  (Obsidian Container)       │  │
│  │  ┌────────────────────────────────────────────┐  │  │
│  │  │  --bg-surface: #131822  (Card Background)  │  │  │
│  │  │  ┌──────────────────────────────────────┐  │  │  │
│  │  │  │  --bg-surface-elevated: #18202E      │  │  │  │
│  │  │  └──────────────────────────────────────┘  │  │  │
│  │  └────────────────────────────────────────────┘  │  │
│  └──────────────────────────────────────────────────┘  │
└────────────────────────────────────────────────────────┘
```

| Token Name | Hex / RGBA Value | Semantic Usage |
| :--- | :--- | :--- |
| `--bg-root` | `#080A0F` | Deepest background layer, window canvas backdrop |
| `--bg-panel` | `#0D1117` | Left navigation rail, top context bar, control bars |
| `--bg-surface` | `#131822` | Cards, dossier containers, modals, table headers |
| `--bg-surface-elevated` | `#18202E` | Dropdowns, tooltips, active tab pills, chip buttons |
| `--bg-surface-hover` | `#1E283A` | Hover state for buttons, table rows, and rail items |
| `--bg-surface-active` | `#253248` | Pressed state for buttons and active toggle states |
| `--bg-glass` | `rgba(13, 17, 23, 0.88)` | Top header blur, floating toolbars, broadcast HUD |
| `--bg-glass-card` | `rgba(19, 24, 34, 0.82)` | Semi-transparent floating tactical telemetry cards |

### 2.2 Semantic & Tactical Accent Colors

| Accent Name | Primary Hex | Glow / Alpha (0.25) | Usage & Tactical Meaning |
| :--- | :--- | :--- | :--- |
| **Emerald Green** | `#10B981` | `rgba(16, 185, 129, 0.25)` | Counterfactual optimal state, safe space, success states, verified metrics |
| **Coral Red** | `#F43F5E` | `rgba(244, 63, 94, 0.25)` | Actual defensive rupture, high danger, goal events, domino triggers |
| **Neon Cyan** | `#06B6D4` | `rgba(6, 182, 212, 0.25)` | Tracking vectors, Spearman pitch control lines, active drag indicators |
| **Tactical Gold** | `#F59E0B` | `rgba(245, 158, 11, 0.25)` | Unforced errors, warning states, timeline scrub markers, key highlights |
| **Causal Violet** | `#8B5CF6` | `rgba(139, 92, 246, 0.25)` | Judea Pearl SCM Do-Calculus ACE weights, AI Copilot highlights |

### 2.3 Pitch & Player Canvas Colors (Ultra HD Solids)

| Element | Color Value | Visual Technique |
| :--- | :--- | :--- |
| **Pitch Grass (Dark Muted)** | `#154C2A` / `#1A5A32` | Alternating vertical stripes for realistic broadcast look without optical fatigue |
| **Pitch Regulation Markings**| `#FFFFFF` (`0.85` alpha) | 1.8px anti-aliased solid boundary, center circle, penalty arcs, 6-yard boxes |
| **Home Team (Attacking)** | `#FF1744` (Vibrant Crimson) | Solid fill with `#FFFFFF` inner jersey number, subtle dark outline |
| **Away Team (Defending)** | `#00E676` (Electric Green) | Solid fill with `#000000` inner jersey number for instant legibility |
| **Causal Defender (#21)** | `#F59E0B` (Gold Accent) | Gold pulse ring indicating the unforced domino origin player |
| **Counterfactual Ghost** | `#10B981` (Dashed Cyan Ring)| Translucent ghost positioned at the SCM mathematically optimal coordinate |
| **Match Ball** | `#FFFFFF` (100% Solid White)| 4.5px radius with dark outer edge and directional motion trail |

### 2.4 Daylight (Light Mode) Tokens

When `data-theme="light"` is enabled, tokens switch dynamically:
- `--bg-root`: `#F1F5F9` (Light Slate)
- `--bg-panel`: `#FFFFFF` (Crisp White)
- `--bg-surface`: `#F8FAFC` (Off-white Card)
- `--text-primary`: `#0F172A` (Deep Slate Navy)
- `--text-secondary`: `#334155` (Subtle Slate)
- `--border`: `#CBD5E1` (Clean Border)
- `--pitch-bg`: `#1B6538` (Vibrant daylight stadium turf)

---

## 3. Typography & Micro-Hierarchy

The interface pairs **Inter** for clean UI legibility with **Roboto Mono** for quantitative tactical telemetry.

| Level / Class | Font Family | Size | Weight | Letter Spacing | Line Height |
| :--- | :--- | :--- | :--- | :--- | :--- |
| **Hero Title** | `Inter` | `56px` | `900 (Black)` | `-1.5px` | `1.12` |
| **Section Header** | `Inter` | `24px` | `800 (Extrabold)`| `-0.5px` | `1.25` |
| **Card Header / Title** | `Inter` | `15px` | `700 (Bold)` | `-0.2px` | `1.3` |
| **Body Primary** | `Inter` | `13px` | `400 (Regular)` | `0px` | `1.45` |
| **Data Metric Large** | `Roboto Mono`| `26px` | `800 (Extrabold)`| `-0.5px` | `1.1` |
| **Telemetry Pills / Tags**| `Roboto Mono`| `10.5px`| `700 (Bold)` | `+0.5px` | `1.0` |
| **Timecode Scrubber** | `Roboto Mono`| `13px` | `700 (Bold)` | `+0.8px` | `1.0` |

---

## 4. Animation & Physics Engine

### 4.1 HTML5 Canvas 60 FPS Engine

The pitch simulation does not render raw 25 FPS tracking linearly; instead, it utilizes a real-time requestAnimationFrame loop with sub-frame cubic Hermite interpolation.

```
Sub-Frame Hermite Interpolation (t ∈ [0, 1]):
p(t) = (2t³ - 3t² + 1)·p₀ + (t³ - 2t² + t)·m₀ + (-2t³ + 3t²)·p₁ + (t³ - t²)·m₁
Where tangents m₀, m₁ are calculated from consecutive tracking velocities.
```

- **Ball Trail Ribbon:** A dynamic FIFO queue of past ball coordinates rendering a glowing fading path (`ctx.globalAlpha = (i / queue.length) * 0.45`).
- **Spearman Pitch Control Heatmap:** Multi-agent 2D continuous probability distribution evaluating reach time $t_i = \frac{\|r - r_i\|}{v_{\max}}$ overlaid with alpha blending.
- **Player Label Anti-Overlap Heuristic:** Text callouts ("DEF #21", "Domino Rupture Origin") are dynamically offset vertically and padded with solid rounded background boxes to prevent overlap with nearby player circles.

### 4.2 CSS Keyframe Animations

| Keyframe Name | Duration & Easing | Applied Element | Visual Behavior |
| :--- | :--- | :--- | :--- |
| `@keyframes pulse` | `2.0s infinite ease-in-out` | Telemetry live status dots | Soft opacity shift (`1.0` to `0.35`) and radial scale expansion |
| `@keyframes pulse-danger` | `1.2s infinite ease-in-out` | Domino rupture tags & threat cards | Border glow pulses in vivid Coral `#F43F5E` |
| `@keyframes skeleton-shimmer` | `1.6s infinite linear` | Loading placeholder skeleton screens | Linear horizontal gradient shimmer from -200% to +200% |
| `@keyframes btn-spin` | `0.6s infinite linear` | State-aware loading buttons | Smooth 360° circular rotation on loading spinner |
| `@keyframes slide-in-down` | `0.25s cubic-bezier(0.16, 1, 0.3, 1)` | Modals & command palette | Drops smoothly from top with fade-in |
| `@keyframes slide-banner` | `0.3s ease-out` | Offline degradation banner | Slides into viewport when connection drops |

---

## 5. Block, Layout & Tab Movement Mechanics

### 5.1 Three-Column Responsive Shell

The primary workspace (`/matches`) utilizes an adaptive grid and flexbox structure that reflows across viewports:

```
Desktop (> 1200px):
┌───────────┬──────────────────────────────────────────┬──────────────────┐
│ Left Rail │           Pitch Canvas Viewport          │ SCM Causal Col   │
│  (220px)  │   (Flexible 105:68 FIFA Aspect Ratio)    │     (400px)      │
│           ├──────────────────────────────────────────┤                  │
│           │       0' - 90' Domino Scrubber Bar       │                  │
└───────────┴──────────────────────────────────────────┴──────────────────┘

Tablet / Laptop (860px - 1199px):
┌───────────┬─────────────────────────────────────────────────────────────┐
│ Left Rail │ Pitch Canvas Viewport with Collapsible Causal Drawer        │
│  (200px)  │ Scrubber Bar on bottom                                      │
└───────────┴─────────────────────────────────────────────────────────────┘

Mobile (< 860px):
┌─────────────────────────────────────────────────────────────────────────┐
│ Top Header with Hamburger Drawer                                        │
│ Full-Width Pitch Canvas (100% width, height auto-calculated 68/105)     │
│ Stacked Causal Matrix & Controls Bar                                    │
└─────────────────────────────────────────────────────────────────────────┘
```

### 5.2 Interactive Whiteboard & Drag-and-Drop (`/warroom`)

1. **Hit-Testing Coordinates:** When the user clicks on the War Room pitch canvas, `toPitch(canvasX, canvasY)` converts screen pixels to normalized FIFA pitch coordinates ($x \in [-52.5, +52.5]$, $y \in [-34.0, +34.0]$).
2. **Hit Detection Threshold:** A 28px radius circle evaluates proximity to any backline defender.
3. **Dynamic Drag Calculation:** As the defender is dragged, the canvas recalculates:
   - **Passing Corridor Width:** Distance between the dragged defender and nearest center back.
   - **Dynamic Offside Line:** Real-time vertical line tracking the deepest defender's X coordinate.
   - **Counterfactual Threat Gauge:** Spearman spatial control difference updating live in the HUD slider.
4. **Drawing Layer Telestration:**
   - Freehand pen marks stored as vector arrays and smoothed using quadratic Bézier curves.
   - Tactical arrows rendered with automatic arrowhead trigonometry (`Math.atan2(dy, dx)`).

### 5.3 Tab Switching & Navigation Movements

- **Rail Navigation (`.app-rail`):** Active item marked with `.active`, featuring a `3px` glowing emerald border on the left and brightened icon fill.
- **Analytics Sub-Tabs (`/analytics`):** Tab switching between Command Center, Team Dynamics, Player Causality, and Tactical Scouting uses zero-flicker CSS transitions with persistent DOM state.
- **Collapsible Drawers:**
  - `canvasLayersDrawer`: Slides smoothly from the right side of the canvas when the user clicks `Layers`.
  - `proofDrawerBody`: Expands vertically with smooth height interpolation to display Judea Pearl mathematical equations.

### 5.4 Micro-Interactions & State-Aware Controls

- **State-Aware Buttons:** When an API request begins (e.g., generating AI dossier or saving vault keys), the button transitions to `.btn-state-loading`, disabling pointer events and displaying an inline spinner. Upon completion, it flashes `.btn-state-success` for 1500ms before returning to neutral.
- **Forgiving Search (`⌘K`):** Dynamic fuzzy matcher computes Levenshtein distances against match episodes, player numbers, and tactical concepts, displaying instant match chips.
- **Theme Persistence:** Theme changes (`dark` / `light`) sync directly to `localStorage.getItem("tempo_theme")` and execute before first paint, eliminating flash of unstyled content (FOUC).

---

## 6. Verification & Performance Targets (Unbenchmarked)

> [!NOTE]
> The items below reflect design targets; automated browser FPS profiling and formal p50/p95 latency benchmarks are scheduled for Phase 13.

| Metric / Requirement | Design Target | Current Phase 01 Status |
| :--- | :--- | :--- |
| **Canvas Frame Rate** | Smooth `requestAnimationFrame` playback | Target (not formally profiled in browser CI) |
| **Pitch Aspect Ratio** | 105m × 68m FIFA coordinate mapping | Mapped in canvas coordinate transforms |
| **Client Key Security** | Zero client key leakage | Enforced server-side; `/api/configure_gemini` & `/api/clear_gemini` require admin auth |
| **Audit Log XSS Defense** | Safe text rendering | Enforced via `textContent` / DOM construction in `admin.html` |
