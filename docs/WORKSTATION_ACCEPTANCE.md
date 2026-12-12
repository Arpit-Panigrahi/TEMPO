# TEMPO Professional Analyst Workstation Acceptance & Launch Guide (Phase 10)

**Version:** `10.0.0` (Workstation Integration Scope: Phases 00–10 Inclusive)  
**Scope Notice:** Phases 04–10 engineering work is complete locally on CPU. Phases 11+ are **not started** per mandate boundary. Live headless browser execution is explicitly **`BLOCKED`** offline (`playwright_py=False`, `playwright_js=false`), and empirical multi-match xG/Domino calibration remains **`BLOCKED_SINGLE_EMPIRICAL_MATCH`** on `data/metrica/Sample_Game_1`.

---

## 1. Local Launch Instructions (`run_studio.py`)

```bash
# From workspace root
pip install -r requirements.txt
python run_studio.py
```

- Default bind: `http://127.0.0.1:8000` (override cleanly via `TEMPO_HOST` / `TEMPO_PORT`).
- Optional local broadcast video attachment directory: set `TEMPO_VIDEO_DIR` to a trusted local directory containing `<episode_id>.mp4` / `.webm` / `.mov`. Path traversal outside `TEMPO_VIDEO_DIR` is rejected; when unset or absent, `GET /api/video/status/{episode_id}` reports `available=false` (`status="unavailable_no_licensed_local_video"`).
- Admin console: `/admin` requires `TEMPO_ADMIN_KEY` (or the one-time ephemeral key printed to stderr at manual `run_studio.py` startup).

---

## 2. Workstation Routes & Phase 04–10 Parity

| Route | Purpose | Backend APIs Wired |
|-------|---------|--------------------|
| `/` | Editorial overview & Episode 07 staging | `/api/episodes` |
| `/matches` | Match Center canvas (`pitch_dims`-aware), compare mode (`modified_att_coords` & `modified_def_coords`), tactical phase/possession pill, local video status pill, Sportscode XML + Dossier JSON export | `/api/episodes`, `/api/episode/{id}`, `/api/pitch_control/{id}/{f}`, `/api/tactical_state/{id}`, `/api/video/status/{id}`, `/api/scenarios/{id}`, `/api/export/sportscode/{id}` |
| `/warroom` | Interactive pitch intervention whiteboard with Simulation Engine selector (`fixed_context_target_position`, `physics_target_position`, `reactive_target_position`) & Reactive Policy selector (`reactive_balanced_cover`, `reactive_aggressive_press`) | `/api/episodes`, `/api/episode/{id}`, `POST /api/scenarios/evaluate`, `TempoScenarioClient` -> Match Center |
| `/structure` | Observed structural topology (convex hull, bounding dimensions, compactness) + Phase 04 tactical state summary | `/api/episodes`, `/api/episode/{id}`, `/api/tactical_state/{id}` |
| `/analytics` | Danger-space series, Fixed-Context vs Scenario KPIs, Empirical Readiness badge, Prospective Domino summary | `/api/episodes`, `/api/episode/{id}`, `/api/evaluation/readiness`, `/api/prospective_domino/{id}` |
| `/coach` | Deterministic Coach AI Q&A with active `scenario_id` context & optional Gemini narration | `/api/episodes`, `/api/episode/{id}`, `POST /api/coach_ai/query` |
| `/admin` | Ephemeral/env admin auth (`TEMPO_ADMIN_KEY`), rate-limit telemetry & Gemini Vault | `/api/admin/*` |

---

## 3. CPU Endpoint Latency Measurements (Isolated `TestClient`, Metrica Game 1)

Measured via `tests/test_workstation_integration.py::test_cpu_endpoint_latency_budget` (`pytest` isolated harness on CPU):

| Endpoint | Cold (ms) | Warm (ms) |
|----------|-----------|-----------|
| `GET /api/episodes` | `44.87` | `5.14` |
| `GET /api/episode/ep_07_goal_player10` | `1613.44` | `61.07` |
| `GET /api/pitch_control/ep_07_goal_player10/{f}` | `14.05` | `8.65` |
| `GET /api/tactical_state/ep_07_goal_player10` | `2159.60` | `94.17` |
| `GET /api/prospective_domino/ep_07_goal_player10` | `111.58` | `17.24` |
| `GET /api/evaluation/readiness` | `7.16` | `5.59` |
| `POST /api/scenarios/evaluate` (`reactive_target_position`) | `700.52` | `31.26` |

---

## 4. Accessibility, Hygiene & Offline Verification

- **Verified Offline (`U1–U5`):**
  - Static HTML ARIA checks (`<canvas>` and `<select>` `aria-label` coverage across all 7 pages).
  - Node.js `--check` syntax verification on `matches.js`, `scenario_client.js`, and all 8 inline `<script>` blocks.
  - Node.js functional verification of `TempoScenarioClient` (`reactive_target_position`, `reactive_policy`, `sensitivity_samples`, `localStorage` round-trip, URL builders).
  - Full `FastAPI` `TestClient` parity checks (404 errors, empty catalog handling, Home/Away attacking directions, reactive scenario flow through Coach & Sportscode XML & Estimand Evaluation).
- **Live Browser E2E Plan (`U6` — Explicitly `BLOCKED` Locally):**
  - Status: **`BLOCKED`** — neither Python `playwright` (`playwright_py=False`) nor `@playwright/test` (`playwright_js=false`) is installed in this offline environment.
  - Pre-defined interactive browser E2E flow for a Playwright-enabled environment: launch `python run_studio.py` on `127.0.0.1:8000` -> navigate `/warroom` -> pick `reactive_target_position` + `reactive_balanced_cover` -> click Apply -> verify redirect to `/matches?episode=...&scenario_id=...&compare=1` with active reactive overlay, ARIA live pitch description, `/api/tactical_state` badge, `/api/video/status` unavailable notice -> navigate `/analytics` & `/coach` to verify readiness badge + scenario parity.
