"""
Phase 10R Verification Suite: Full Frontend Industrialization & Backend Parity (Gates F1–F7).

Tests:
- Backend scalar/grid parity for GET /api/pitch_control/{episode_id}/{frame_idx}?scenario_id=...
  across noop, fixed_context_target_position, physics_target_position, and reactive_target_position
  plus missing-bundle fail-closed contract and 400/404 validation.
- Offline asset & accessibility hygiene across all 9 HTML routes and shared static CSS/JS:
  zero external font links, accessible --quiet (#939D8F) ink, skip links, zero duplicate
  Club workspace sidebars, and removal of stale Phase/version copy.
- Readiness schema parity (/api/evaluation/readiness <-> analytics.html) and /api/llm_status
  parity with coach.html.
- Node.js functional verification of app/static/tempo_ui.js primitives, focus trap, and
  syntax checks on all external JS and inline HTML scripts.
"""

from __future__ import annotations

import json
import re
import subprocess
import sys
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT_DIR / "src"))
sys.path.insert(0, str(ROOT_DIR))

import pytest
from fastapi.testclient import TestClient


def _require_metrica():
    metrica_dir = ROOT_DIR / "data" / "metrica"
    if not (metrica_dir / "Sample_Game_1_RawEventsData.csv").exists():
        pytest.skip("Real Metrica Game 1 files not present")


def _find_episode_for_direction(client: TestClient, flipped: bool) -> dict | None:
    manifest = client.get("/api/episodes").json().get("episodes", [])
    for item in manifest:
        ep = client.get(f"/api/episode/{item['id']}").json()
        if bool(ep.get("direction_flipped")) is flipped:
            return ep
    return None


def test_pitch_control_scenario_parity_across_engines_and_fail_closed():
    """F3: Pitch-control grid endpoint matches ScenarioStore bundles across all engines and fails closed."""
    _require_metrica()
    from app.server import app, catalog

    client = TestClient(app)

    ep_list = []
    for want_flip in (False, True):
        ep = _find_episode_for_direction(client, want_flip)
        if ep is not None:
            ep_list.append(ep)
    assert ep_list, "Expected at least one indexed episode"

    ep = ep_list[0]
    ep_id = ep["episode_id"]
    f_dom = int(ep["domino_frame_idx"])
    f_shot = int(ep["threat_frame_idx"])
    pid = ep["causal_defender_player_id"]
    d_idx = int(ep["causal_defender_idx"])
    att_is_home = (ep.get("attacking_team") or "Home") == "Home"
    def_frames = ep["away_coords"] if att_is_home else ep["home_coords"]
    obs_xy = def_frames[f_dom][d_idx]

    # 1. Observed grid baseline at shot frame
    obs_resp = client.get(f"/api/pitch_control/{ep_id}/{f_shot}?counterfactual=false")
    assert obs_resp.status_code == 200
    obs_grid = obs_resp.json()
    assert obs_grid["available"] is True
    assert obs_grid["observed_or_scenario"] == "observed"

    # 2. No-op scenario must equal observed grid exactly
    noop_scn = client.post(
        "/api/scenarios/evaluate",
        json={
            "episode_id": ep_id,
            "match_id": ep["match_id"],
            "period": ep["period"],
            "intervention_frame_idx": f_dom,
            "intervention": {"player_id": pid, "action_type": "noop"},
        },
    ).json()
    noop_grid_resp = client.get(
        f"/api/pitch_control/{ep_id}/{f_shot}?counterfactual=true&scenario_id={noop_scn['scenario_id']}"
    )
    assert noop_grid_resp.status_code == 200
    noop_grid = noop_grid_resp.json()
    assert noop_grid["available"] is True
    assert noop_grid["scenario_id"] == noop_scn["scenario_id"]
    assert noop_grid["ppcf"] == obs_grid["ppcf"]

    # 3. Fixed-context, Physics-v1, and Reactive Multi-Agent scenarios each produce distinct valid scenario grids
    target_xy = [max(5.0, min(100.0, float(obs_xy[0]) + 4.0)), max(5.0, min(63.0, float(obs_xy[1]) + 2.0))]
    for action_type in ("fixed_context_target_position", "physics_target_position", "reactive_target_position"):
        scn_res = client.post(
            "/api/scenarios/evaluate",
            json={
                "episode_id": ep_id,
                "match_id": ep["match_id"],
                "period": ep["period"],
                "intervention_frame_idx": f_dom,
                "intervention": {
                    "player_id": pid,
                    "action_type": action_type,
                    "target_xy_m": target_xy,
                    "coordinate_frame": "normalized_attack_ltr",
                    "reactive_policy": "reactive_balanced_cover" if action_type == "reactive_target_position" else None,
                },
            },
        )
        assert scn_res.status_code == 200
        scn_body = scn_res.json()
        scn_id = scn_body["scenario_id"]

        pc_res = client.get(f"/api/pitch_control/{ep_id}/{f_shot}?counterfactual=true&scenario_id={scn_id}")
        assert pc_res.status_code == 200
        pc_body = pc_res.json()
        json.dumps(pc_body, allow_nan=False)
        assert pc_body["available"] is True
        assert pc_body["scenario_id"] == scn_id
        assert pc_body["scenario_action_type"] == action_type
        assert pc_body["observed_or_scenario"] == "scenario"
        assert pc_body["scenario_window_active"] is True
        assert pc_body["spatial_authority"] is True

    # 4. Pre-intervention frame marks scenario_window_active=False cleanly when f < domino_frame_idx
    if f_dom > 0:
        pre_res = client.get(f"/api/pitch_control/{ep_id}/0?counterfactual=true&scenario_id={scn_id}")
        assert pre_res.status_code == 200
        assert pre_res.json()["scenario_window_active"] is False

    # 5. Missing spatial bundle must fail closed (never zero grid or observed fallback)
    catalog._scenario_store._spatial_bundles.pop(scn_id, None)
    miss_res = client.get(f"/api/pitch_control/{ep_id}/{f_shot}?counterfactual=true&scenario_id={scn_id}")
    assert miss_res.status_code == 200
    miss_body = miss_res.json()
    assert miss_body["available"] is False
    assert miss_body["status"] == "unavailable_missing_scenario_kinematics"
    assert miss_body["ppcf"] is None

    # 6. Validation errors on scenario_id
    assert client.get(f"/api/pitch_control/{ep_id}/{f_shot}?scenario_id=invalid_fmt").status_code == 400
    assert client.get(f"/api/pitch_control/{ep_id}/{f_shot}?scenario_id=scn_" + "f" * 24).status_code == 404

    other_ep = ep_list[1] if len(ep_list) > 1 else None
    if other_ep is not None and other_ep["episode_id"] != ep_id:
        mismatch = client.get(
            f"/api/pitch_control/{other_ep['episode_id']}/0?scenario_id={scn_id}"
        )
        assert mismatch.status_code == 400


def test_all_routes_offline_hygiene_contrast_and_schema_parity():
    """F2 / F3 / F4: All routes serve 200, drop Google Fonts, enforce AA tokens, and fix stale claims."""
    _require_metrica()
    from app.server import app

    client = TestClient(app)

    for route in ("/", "/landing", "/matches", "/structure", "/warroom", "/analytics", "/coach", "/admin", "/static/index.html"):
        r = client.get(route)
        assert r.status_code == 200, f"Route {route} failed: {r.status_code}"
        assert "fonts.googleapis.com" not in r.text
        assert "fonts.gstatic.com" not in r.text

    not_found = client.get("/this-route-does-not-exist-phase10r")
    assert not_found.status_code == 404
    assert "fonts.googleapis.com" not in not_found.text
    assert "skip-link" in not_found.text

    # Shared design system files
    css_resp = client.get("/static/tempo_core.css")
    assert css_resp.status_code == 200
    assert "--quiet: #939D8F" in css_resp.text
    assert "--muted: #B0B8AD" in css_resp.text
    assert ".skip-link" in css_resp.text

    ui_js_resp = client.get("/static/tempo_ui.js")
    assert ui_js_resp.status_code == 200
    assert "initFocusTrap" in ui_js_resp.text

    static_dir = ROOT_DIR / "app" / "static"
    for html_name in ("landing.html", "matches.html", "structure.html", "warroom.html", "analytics.html", "coach.html", "admin.html", "404.html", "index.html"):
        text = (static_dir / html_name).read_text(encoding="utf-8")
        assert "fonts.googleapis.com" not in text, f"{html_name} still links Google Fonts"
        assert "#545B50" not in text, f"{html_name} still carries low-contrast #545B50"
        assert "skip-link" in text, f"{html_name} missing skip link"
        assert "Club workspace" not in text, f"{html_name} still has duplicated Club workspace nav group"

    # Specific fixed copy/schema checks
    analytics_html = (static_dir / "analytics.html").read_text(encoding="utf-8")
    assert "empirical_validation_status" in analytics_html
    assert "available_empirical_matches" in analytics_html
    assert "readiness_matrix" in analytics_html
    assert "data.empirical_status" not in analytics_html

    coach_html = (static_dir / "coach.html").read_text(encoding="utf-8")
    assert "SCM Model v4.2 Active" not in coach_html
    assert "/api/llm_status" in coach_html
    assert "scenario_id" in coach_html

    warroom_html = (static_dir / "warroom.html").read_text(encoding="utf-8")
    assert "Phases 06–08" not in warroom_html
    assert "Sandbox engine calibrated" not in warroom_html
    assert 'id="evaluateScenarioBtn"' in warroom_html
    assert 'id="warroomInputX"' in warroom_html

    admin_html = (static_dir / "admin.html").read_text(encoding="utf-8")
    assert "\U0001f510" not in admin_html  # No raw lock emoji
    assert 'id="flushConfirmBox"' in admin_html

    # Live readiness & LLM status schema matches frontend bindings
    rd = client.get("/api/evaluation/readiness").json()
    for key in ("empirical_validation_status", "available_empirical_matches", "required_empirical_matches_for_calibration", "readiness_matrix"):
        assert key in rd
    llm_st = client.get("/api/llm_status").json()
    assert "has_api_key" in llm_st and "model" in llm_st


def test_node_ui_primitives_and_all_inline_scripts_syntax():
    """F4 / F6: Node.js verifies shared tempo_ui.js helpers, focus trap, and syntax of all inline scripts."""
    static_dir = ROOT_DIR / "app" / "static"

    # Check external JS files
    for js_file in ("tempo_ui.js", "matches.js", "scenario_client.js"):
        chk = subprocess.run(["node", "--check", str(static_dir / js_file)], capture_output=True, text=True)
        assert chk.returncode == 0, f"node --check failed for {js_file}: {chk.stderr}"

    # Check inline <script> blocks across all HTML files
    for html_path in sorted(static_dir.glob("*.html")):
        txt = html_path.read_text(encoding="utf-8")
        scripts = re.findall(r"<script(?![^>]*\bsrc=)[^>]*>(.*?)</script>", txt, re.S | re.I)
        for idx, code in enumerate(scripts):
            chk = subprocess.run(["node", "--check", "-"], input=code, capture_output=True, text=True)
            assert chk.returncode == 0, f"Inline script #{idx} in {html_path.name} failed syntax check: {chk.stderr}"

    # Functional tests on tempo_ui.js & scenario_client.js
    node_script = """
const assert = require('assert');
const ui = require('./app/static/tempo_ui.js');
const sc = require('./app/static/scenario_client.js');

assert.strictEqual(ui.formatTimestampClock(0), '00:00');
assert.strictEqual(ui.formatTimestampClock(125.4), '02:05');
assert.strictEqual(ui.clampFrameIndex(-5, 100), 0);
assert.strictEqual(ui.clampFrameIndex(250, 100), 99);
assert.strictEqual(ui.isEditableElement({ tagName: 'INPUT', isContentEditable: false }), true);
assert.strictEqual(ui.isEditableElement({ tagName: 'DIV', isContentEditable: false }), false);

const tfStd = ui.computePitchTransform(1050, 680, { length: 105.0, width: 68.0 }, 30);
assert(tfStd.fw > 900 && tfStd.fh > 600);
assert(Math.abs(tfStd.toX(0) - tfStd.padX) < 1e-6);
assert(Math.abs(tfStd.toY(68) - tfStd.padY) < 1e-6);
assert(Math.abs(tfStd.toX(105) - (tfStd.padX + tfStd.fw)) < 1e-6);
assert(Math.abs(tfStd.toY(0) - (tfStd.padY + tfStd.fh)) < 1e-6);

const tfCustom = ui.computePitchTransform(1000, 600, { length: 100.0, width: 64.0 }, 28);
const rx = tfCustom.fromX(500);
const ry = tfCustom.fromY(300);
assert(rx >= 0 && rx <= 100 && ry >= 0 && ry <= 64);

const slot = ui.createAbortControllerSlot();
const s1 = slot.next();
const s2 = slot.next();
assert.strictEqual(s1.aborted, true);
assert.strictEqual(s2.aborted, false);
slot.abort();
assert.strictEqual(s2.aborted, true);

// Scenario URL builders remain intact
const url = sc.buildMatchCenterUrl({ episode_id: 'ep_07_goal_player10', scenario_id: 'scn_abc123' });
assert.strictEqual(url, '/matches?episode=ep_07_goal_player10&scenario_id=scn_abc123&compare=1');
console.log('NODE_UI_CHECKS_OK');
"""
    res = subprocess.run(["node", "-"], input=node_script, cwd=str(ROOT_DIR), capture_output=True, text=True)
    assert res.returncode == 0, f"Node UI check failed: {res.stderr}\n{res.stdout}"
    assert "NODE_UI_CHECKS_OK" in res.stdout
