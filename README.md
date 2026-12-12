<div align="center">

# TEMPO
### Tactical Emergence & Multi-agent Predictive Orchestrator

[![Python 3.9+](https://img.shields.io/badge/python-3.9+-blue.svg)](https://www.python.org/downloads/)
[![License: MIT](https://img.shields.io/badge/License-MIT-green.svg)](https://opensource.org/licenses/MIT)
[![Optical Tracking](https://img.shields.io/badge/Data-Metrica%20Sports%20(25%20FPS)-purple.svg)]()
[![Hardware: CPU Friendly](https://img.shields.io/badge/Compute-Low--Resource%20CPU%20Ready-brightgreen.svg)]()
[![Documentation](https://img.shields.io/badge/Docs-Authoritative%20Specs%20(3700%2B%20lines)-orange.svg)](docs/TEMPO_Research_Vision_Document.md)

**Detecting Domino Moments, Dynamic Affordance Manifolds, and Causal Roots in Multi-Agent Football Dynamics**

</div>

---

## 📌 Executive Summary

Modern football analytics (xG, EPV, VAEP, possession values) overwhelmingly focus on the **terminal moment of threat** (the shot or the final line-breaking pass). However, football defensive systems collapse **3 to 7 seconds earlier**—triggered when a single defender steps out of shape, overcommits to a decoy run, or hesitates by mere centimeters. 

This initial structural break triggers a catastrophic chain reaction: adjacent defenders hesitate, defensive compact hulls stretch, and passing corridors burst open.

**TEMPO** (**T**actical **E**mergence & **M**ulti-agent **P**redictive **O**rchestrator) is a spatiotemporal causal intelligence platform designed to:
1. **Detect Domino Moments ($\tau_{\text{domino}}$)** seconds before conventional threat metrics register danger.
2. **Isolate the Causal Root Player ($k^*$)** responsible for initiating the structural rupture.
3. **Simulate Counterfactual Interventions**: *"What if the defender had held their zonal anchor instead of biting on the decoy run?"*

---

## 🚀 Quickstart: Launching the TEMPO Tactical Studio

TEMPO includes a full-stack, interactive **Tactical Studio Web Application** designed for match analysts and coaching staffs:

### 1. Install & Launch the Studio
```bash
pip install -r requirements.txt
python3 run_studio.py
```
By default `run_studio.py` binds to loopback (`127.0.0.1:8000`; override via `TEMPO_HOST` / `TEMPO_PORT`). Open **[http://127.0.0.1:8000](http://127.0.0.1:8000)**.

### Current Capabilities vs. Empirical Scope Boundaries
- **Implemented Engineering Stack (Phases 00–10):**
  - **World State & Kinematics (`src/tempo/data/`):** Key-synchronized tracking ingestion (`world_state.py`, `kinematics.py`, `metrica_adapter.py`) supporting dynamic pitch dimensions and explicit causal (`past_only_causal`) vs. retrospective (`retrospective_centered`) kinematics.
  - **Spatial Engine (`src/tempo/analytics/`):** Fastest-arrival logistic Pitch Control Field (`PPCF`, `fastest_arrival_logistic_baseline` v`3.0.0`), composable primitives (target pressure, passing corridor feasibility, region superiority, cover-shadow cones), and shape/line geometry (`geometry/pitch.py`) on CPU.
  - **Tactical State & Prospective Domino (`src/tempo/tactical/`, `src/tempo/causal/`):** Causal possession/phase/pressing/rest-defence timeline (`/api/tactical_state/{id}`), prospective trailing-baseline Domino detection with ranked mechanism hypotheses (`/api/prospective_domino/{id}`), and legacy shot-conditioned baseline (`scm_domino.py`).
  - **Multi-Engine Counterfactual Scenario Service & Simulation (`src/tempo/sim/`, `scenario_service.py`):** Deterministic `scn_<hash>` scenarios across Fixed-Context SCM, Physics-v1 single-agent pursuit (`physics_sim.py`), and Reactive Multi-Agent-v1 simultaneous rollouts (`multi_agent_sim.py`, `reactive_balanced_cover` / `reactive_aggressive_press`) with seeded sensitivity and Coach/Sportscode traceability.
  - **Evaluation Readiness & Workstation (`src/tempo/eval/`, `app/`):** Quantity-separated estimand/readiness harness (`/api/evaluation/readiness`, `/api/evaluation/scenario/{id}`), integrated FastAPI Studio (`/`, `/matches`, `/structure`, `/warroom`, `/analytics`, `/coach`, `/admin`), explicit local video availability hook (`/api/video/status/{id}`), and admin-authenticated Gemini key management (`TEMPO_ADMIN_KEY`). See [docs/WORKSTATION_ACCEPTANCE.md](docs/WORKSTATION_ACCEPTANCE.md).
- **Explicitly Blocked on Multi-Match Data / Offline Browser Runner:**
  - Calibrated `shot_probability` / `conditional_xg`, cluster bootstrap CIs (`>= 10` matches required; 1 local match `Sample_Game_1`), empirical Domino precision/recall, and live headless Playwright browser E2E (`playwright` absent locally). See [docs/ENGINEERING_STATUS.md](docs/ENGINEERING_STATUS.md).


---

## 🧪 Real Match Case Study & Testing

### Run the Real-Match Analysis
Analyzes Metrica Sports Game 1, Goal 2 (Period 2, 60:00 counter-press transition):
```bash
PYTHONPATH=src python3 scripts/analyze_real_goal.py
```
- **Output:** Identifies Domino Moment at $t = 3595.9\text{s}$ (**4.28s lead time** before shot), isolates Away Defender #21, and generates multi-panel figure in `outputs/real_match_goal2_domino_analysis.png`.

### Run Verification Test Suite
```bash
python3 -m pytest tests -v
```
See [docs/ENGINEERING_STATUS.md](docs/ENGINEERING_STATUS.md) for phase-by-phase engineering status, dependency/fixture provenance, and scientific limitations.

---

## 📐 Mathematical Formulation (Implemented Phase 01–03)

All equations below reflect the implemented code in [scm_domino.py](file:///C:/Users/arpit/Desktop/fcie/src/tempo/causal/scm_domino.py) and [pitch_control.py](file:///C:/Users/arpit/Desktop/fcie/src/tempo/analytics/pitch_control.py) (with `fastest_arrival_logistic_baseline` v`3.0.0` fastest-arrival PPCF; see [docs/SPATIAL_ENGINE_CONTRACT.md](docs/SPATIAL_ENGINE_CONTRACT.md)):

### 1. Structural Breakdown Index $\mathcal{S}(t)$
At each frame $t$, defensive structural risk combines backline depth dispersion ($\sigma(X_{\text{backline}})$), maximum adjacent 2D backline defender spacing ($\text{Gap}_{\text{2D}}$), and attacking dangerous Pitch Control area ($\mathcal{D}_{\text{danger}}$):
$$\mathcal{S}(t) = 0.45 \cdot \frac{\sigma(X_{\text{backline}}(t))}{2.0} + 0.35 \cdot \frac{\text{Gap}_{\text{2D}}(t)}{10.0} + 0.20 \cdot \frac{\mathcal{D}_{\text{danger}}(t)}{450.0}$$

### 2. Retrospective Candidate Domino Detection
Within a shot-conditioned lookback window preceding a known terminal shot $t_{\text{threat}}$, the candidate inflection frame $\tau_{\text{domino}}$ is located at the peak temporal gradient of $\mathcal{S}(t)$:
$$\tau_{\text{domino}} = \arg\max_{t \in [t_{\text{threat}} - \Delta t_{\max},\, t_{\text{threat}} - \Delta t_{\min}]} \left[ \frac{\partial \mathcal{S}(t)}{\partial t} \right]$$

> Note: This is a **retrospective shot-conditioned candidate search**, not a prospective early-warning classifier or proven causal ground truth.

### 3. Candidate Root Attribution Heuristic
At $\tau_{\text{domino}}$, a candidate defender $k^*$ is ranked from backline defenders by longitudinal departure from backline median depth weighted by speed:
$$k^* = \arg\max_{i \in \text{Backline}} \left[ \left| x_i(\tau_{\text{domino}}) - \text{median}(X_{\text{backline}}(\tau_{\text{domino}})) \right| \cdot \left( \|\mathbf{v}_i(\tau_{\text{domino}})\| + 0.5 \right) \right]$$

### 4. Fixed-Context Shot-Zone PPCF Comparison ($\Delta \text{PPCF}$ and $\Delta \mathcal{R}$)
Holding only $k^*$ at backline median depth from $\tau_{\text{domino}}$ onward (while attackers and teammates remain unreactive), the signed effect on mean attacking Pitch Control inside the $\pm 8\text{m}$ shot zone $\mathcal{Z}_{\text{shot}}$ at $t_{\text{threat}}$ is reported directly without an arbitrary benefit floor:
$$\Delta \text{PPCF} = \overline{\text{PPCF}}_{\text{actual}}(\mathcal{Z}_{\text{shot}}) - \overline{\text{PPCF}}_{\text{CF}}(\mathcal{Z}_{\text{shot}})$$
$$\Delta \mathcal{R} = \frac{\overline{\text{PPCF}}_{\text{actual}}(\mathcal{Z}_{\text{shot}}) - \overline{\text{PPCF}}_{\text{CF}}(\mathcal{Z}_{\text{shot}})}{\overline{\text{PPCF}}_{\text{actual}}(\mathcal{Z}_{\text{shot}})} \times 100\% \quad \text{(reported when } \overline{\text{PPCF}}_{\text{actual}} \ge 10^{-3}\text{)}$$
Positive values indicate lower attacking shot-zone PPCF under the unreactive anchor-hold comparison; negative values indicate higher attacking PPCF.

---

## 🏛️ Repository Architecture

```text
TEMPO/
├── run_studio.py                                      # Loopback-default Studio launcher (127.0.0.1:8000)
├── README.md                                          # Documentation & implemented Phase 01 formulation
├── requirements.txt                                   # Clean scientific dependencies
├── pyproject.toml                                     # Standard Python package build spec
│
├── app/                                               # Full-Stack Tactical Studio Web App
│   ├── server.py                                      # FastAPI REST API, security headers & separate narration store
│   └── static/                                        # Served pages: landing.html, matches.html, matches.js,
│                                                      # structure.html, warroom.html, analytics.html, coach.html, admin.html, 404.html
│                                                      # (legacy studio.js / Episode07Pitch.tsx / data/* blocked from /static/)
│
├── src/tempo/                                         # Core Analytics & Security Package
│   ├── data/                                          # world_state.py, kinematics.py, metrica_adapter.py, metrica_io.py, episode_catalog.py
│   ├── analytics/                                     # pitch_control.py, spatial_primitives.py, spatial_service.py
│   ├── causal/                                        # scm_domino.py, tactical_llm.py
│   ├── geometry/                                      # pitch.py (dynamic pitch geometry & shape primitives)
│   └── security/                                      # auth.py, audit.py, middleware.py, rate_limiter.py
│
├── scripts/                                           # analyze_real_goal.py, check_real_gate.py
├── tests/                                             # conftest.py (offline & .env sentinel), test_*.py
└── docs/                                              # ENGINEERING_STATUS.md, WORLD_STATE_CONTRACT.md, SPATIAL_ENGINE_CONTRACT.md
```

---

## 💻 Low-Resource Engineering Philosophy

TEMPO is designed to run locally on standard consumer CPUs without requiring a GPU (vectorized NumPy/SciPy fastest-arrival logistic pitch control grid and in-memory episode caching). Formal p50/p95 latency budgets and runtime benchmarks are scheduled for release hardening.

---

## 📜 Citation

If you use TEMPO in your research or tactical analysis, please cite:

```bibtex
@article{panigrahi2026tempo,
  title={TEMPO: Detecting Domino Moments and Causal Roots in Multi-Agent Football Dynamics},
  author={Panigrahi, Arpit},
  journal={arXiv preprint},
  year={2026}
}
```

---

## ⚖️ License

Distributed under the MIT License. See `LICENSE` for more information.
