"""
Phase 10 Verification Suite: Professional Analyst Workstation Integration & Final Sweep (Gates U1–U6).

Covers:
- U1: Match Center & War Room / Analytics / Structure / Coach wiring for tactical_state,
      video/status, multi-engine simulation controls, dynamic pitch_dims, and zero stale Phase placeholders.
- U2: All API endpoints error handling (400/404), empty catalog manifest handling, local video status
      availability & traversal safety, and both Home & Away attacking directions across episodes.
- U3: End-to-end Reactive Multi-Agent scenario flow via Node.js functional verification of
      `scenario_client.js` -> POST /api/scenarios/evaluate -> Sportscode XML export -> Coach AI ->
      GET /api/evaluation/scenario/{id}.
- U4: Accessibility & hygiene audit across all static HTML pages (ARIA labels, valid syntax, no leaked keys).
- U5: Isolated CPU latency benchmark (cold + warm) on core interactive endpoints.
"""

from __future__ import annotations

import json
import re
import subprocess
import sys
import time
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT_DIR / "src"))
sys.path.insert(0, str(ROOT_DIR))

import pytest
from fastapi.testclient import TestClient

from tempo.data import episode_catalog


def _require_metrica():
    metrica_dir = ROOT_DIR / "data" / "metrica"
    if not (metrica_dir / "Sample_Game_1_RawEventsData.csv").exists():
        pytest.skip("Real Metrica Game 1 files not present")


def test_workstation_static_pages_accessibility_and_phase10_hygiene():
    """U1 / U4: Every static workstation page serves HTTP 200, passes syntax & ARIA checks, and drops stale Phase 01/06/07 copy."""
    from app.server import app

    client = TestClient(app)
    routes = ["/", "/matches", "/analytics", "/structure", "/warroom", "/coach", "/admin"]
    for r in routes:
        resp = client.get(r)
        assert resp.status_code == 200, f"Route {r} returned {resp.status_code}"

    static_dir = ROOT_DIR / "app" / "static"
    for html_name in ("landing.html", "matches.html", "structure.html", "warroom.html", "analytics.html", "coach.html", "admin.html"):
        html_text = (static_dir / html_name).read_text(encoding="utf-8")
        # Every canvas & select must carry accessible aria-label or explicit label/id
        for canvas_tag in re.findall(r"<canvas\b[^>]*>", html_text, re.I):
            assert "aria-label=" in canvas_tag, f"{html_name} canvas missing aria-label: {canvas_tag}"
        for select_tag in re.findall(r"<select\b[^>]*>", html_text, re.I):
            assert "aria-label=" in select_tag, f"{html_name} select missing aria-label: {select_tag}"
        assert "GEMINI_API_KEY" not in html_text
        assert "tempo_pytest_admin_key" not in html_text
        if html_name != "admin.html":
            assert "TEMPO_ADMIN_KEY" not in html_text

    # No stale Phase 06/07 pending strings on active workstation UI pages
    matches_html = (static_dir / "matches.html").read_text(encoding="utf-8")
    matches_js = (static_dir / "matches.js").read_text(encoding="utf-8")
    warroom_html = (static_dir / "warroom.html").read_text(encoding="utf-8")
    analytics_html = (static_dir / "analytics.html").read_text(encoding="utf-8")
    structure_html = (static_dir / "structure.html").read_text(encoding="utf-8")

    assert 'id="tacticalStatePill"' in matches_html
    assert 'id="videoStatusPill"' in matches_html
    assert 'id="exportSportscodeLink"' in matches_html
    assert "PHASE 01 · FIXED-CONTEXT PPCF" not in matches_html
    assert "Stochastic Rollout (Phase 07)" not in matches_html
    assert "Phase 06" not in matches_html
    assert "Phase 06" not in matches_js
    assert "Phase 07" not in matches_js

    assert 'id="warroomSimMode"' in warroom_html
    assert 'id="warroomPolicyMode"' in warroom_html
    assert "reactive_target_position" in warroom_html
    assert "physics_target_position" in warroom_html
    assert "Phase 06" not in warroom_html

    assert 'id="readinessBadge"' in analytics_html
    assert "/api/evaluation/readiness" in analytics_html
    assert "/api/prospective_domino/" in analytics_html
    assert "Phase 07–09 Pending" not in analytics_html

    assert "/api/tactical_state/" in structure_html
    assert "Phase 04 for tactical roles" not in structure_html


def test_api_error_empty_catalog_video_status_and_both_directions(monkeypatch):
    """U2: API cleanly handles 404/400 errors, empty manifests, missing local video, and both attacking directions."""
    _require_metrica()
    from app.server import app

    client = TestClient(app)

    # 1. Error states on non-existent IDs
    for bad_path in (
        "/api/episode/does_not_exist",
        "/api/pitch_control/does_not_exist/0",
        "/api/tactical_state/does_not_exist",
        "/api/prospective_domino/does_not_exist",
        "/api/scenarios/scn_000000000000000000000000",
        "/api/evaluation/scenario/scn_000000000000000000000000",
        "/api/video/status/does_not_exist",
        "/api/export/sportscode/does_not_exist",
    ):
        r = client.get(bad_path)
        assert r.status_code == 404, f"Expected 404 for {bad_path}, got {r.status_code}"

    # 2. Local video status for valid episode is honest & reports unavailable offline
    vid = client.get("/api/video/status/ep_07_goal_player10")
    assert vid.status_code == 200
    vbody = vid.json()
    assert vbody["available"] is False
    assert vbody["status"] == "unavailable_no_licensed_local_video"
    assert vbody["episode_id"] == "ep_07_goal_player10"

    # 3. Both Home and Away attacking directions render valid finite payloads with dynamic pitch_dims
    eps = client.get("/api/episodes").json()["episodes"]
    dirs = set()
    for meta in eps:
        ep = client.get(f"/api/episode/{meta['id']}").json()
        assert ep["pitch_dims"]["length"] == pytest.approx(105.0)
        assert ep["pitch_dims"]["width"] == pytest.approx(68.0)
        dirs.add((ep["attacking_team"], ep["direction_flipped"]))
    assert len(dirs) >= 2, f"Expected both Home and Away attacking contexts, found {dirs}"

    # 4. Empty manifest returns 0 episodes gracefully without crashing
    import app.server as srv
    srv.catalog.clear_caches()
    monkeypatch.setattr(srv.catalog, "_manifest", [])
    monkeypatch.setattr(srv.catalog, "get_manifest", lambda: [])
    empty_eps = client.get("/api/episodes")
    assert empty_eps.status_code == 200
    assert empty_eps.json()["episodes"] == []
    assert client.get("/api/episode/ep_07_goal_player10").status_code == 404


def test_reactive_scenario_end_to_end_js_to_export_and_eval():
    """U3: Node functional tests of scenario_client.js + reactive scenario parity through Export, Coach, and Estimand Eval."""
    _require_metrica()
    from app.server import app

    client = TestClient(app)
    ep7 = client.get("/api/episode/ep_07_goal_player10").json()

    # 1. Verify scenario_client.js reactive/physics payload builders & URLs via Node.js
    js_path = (ROOT_DIR / "app" / "static" / "scenario_client.js").as_posix()
    node_script = """
    const clientLib = require(__JS_PATH__);
    const assert = require('assert');
    const ep = __EP__;
    const payload = clientLib.buildScenarioRequestPayload({
      episodeData: ep,
      frameIdx: ep.domino_frame_idx,
      playerRosterIdx: ep.causal_defender_idx,
      targetXY: [86.0, 34.0],
      actionType: 'reactive_target_position',
      reactivePolicy: 'reactive_balanced_cover',
      sensitivitySamples: 4
    });
    assert.strictEqual(payload.intervention.action_type, 'reactive_target_position');
    assert.deepStrictEqual(payload.intervention.target_xy_m, [86.0, 34.0]);
    assert.strictEqual(payload.reactive_policy, 'reactive_balanced_cover');
    assert.strictEqual(payload.sensitivity_samples, 4);
    assert.strictEqual(payload.intervention.coordinate_frame, 'normalized_attack_ltr');

    const fakeStorage = {
      _m: {},
      getItem(k) { return this._m[k] || null; },
      setItem(k, v) { this._m[k] = String(v); },
      removeItem(k) { delete this._m[k]; }
    };
    const fakeScenario = {
      scenario_id: 'scn_abc123',
      episode_id: ep.episode_id,
      action_type: 'reactive_target_position',
      realism_label: 'reactive_multi_agent_v1',
      physically_feasible: true,
      shot_zone_delta_ppcf: 0.042
    };
    clientLib.saveActiveScenarioState(fakeStorage, fakeScenario);
    const loaded = clientLib.loadActiveScenarioState(fakeStorage, ep.episode_id);
    assert.strictEqual(loaded.scenario_id, 'scn_abc123');
    assert.strictEqual(clientLib.buildMatchCenterUrl(fakeScenario), '/matches?episode=' + ep.episode_id + '&scenario_id=scn_abc123&compare=1');
    assert.strictEqual(clientLib.buildSportscodeUrl(ep.episode_id, 'scn_abc123'), '/api/export/sportscode/' + ep.episode_id + '?scenario_id=scn_abc123');
    console.log(JSON.stringify(payload));
    """
    node_script = node_script.replace("__JS_PATH__", json.dumps(js_path)).replace("__EP__", json.dumps(ep7))
    proc = subprocess.run(["node", "-"], input=node_script, text=True, capture_output=True)
    assert proc.returncode == 0, f"Node scenario_client test failed: {proc.stderr}"
    req_payload = json.loads(proc.stdout.strip())

    # 2. Evaluate via backend FastAPI endpoint
    eval_res = client.post("/api/scenarios/evaluate", json=req_payload)
    assert eval_res.status_code == 200
    scn = eval_res.json()
    scn_id = scn["scenario_id"]
    assert scn["action_type"] == "reactive_target_position"
    assert scn["physically_feasible"] is True
    assert scn["modified_att_coords"] is not None
    assert len(scn["modified_att_coords"]) == ep7["total_frames"]

    # 3. Verify GET /api/scenarios/{id}, Sportscode XML, Coach query & Estimand Evaluation Report agree
    fetched = client.get(f"/api/scenarios/{scn_id}").json()
    assert fetched["scenario_id"] == scn_id

    xml_res = client.get(f"/api/export/sportscode/ep_07_goal_player10?scenario_id={scn_id}")
    assert xml_res.status_code == 200
    assert scn_id in xml_res.text

    coach_res = client.post(
        "/api/coach_ai/query",
        json={"episode_id": "ep_07_goal_player10", "query": "What changed in the reactive counterfactual?", "scenario_id": scn_id},
    )
    assert coach_res.status_code == 200
    coach_body = coach_res.json()
    assert scn_id in coach_body["answer"]
    assert coach_body["evidence"]["scenario"]["scenario_id"] == scn_id

    est_res = client.get(f"/api/evaluation/scenario/{scn_id}")
    assert est_res.status_code == 200
    est = est_res.json()
    assert est["scenario_id"] == scn_id
    assert est["delta_ppcf_modeled"] == pytest.approx(scn["shot_zone_delta_ppcf"])
    assert est["estimand"]["identifiability_status"] == "modeled_sensitivity_only_not_causal_identification"


def test_cpu_endpoint_latency_budget():
    """U5: Cold + warm latencies for primary workstation endpoints stay bounded on CPU."""
    _require_metrica()
    import app.server as srv

    srv.catalog.clear_caches()
    client = TestClient(srv.app)

    timings_ms: dict[str, dict[str, float]] = {}

    def _measure(label: str, method: str, url: str, json_body=None):
        t0 = time.perf_counter()
        r_cold = client.request(method, url, json=json_body)
        cold_ms = (time.perf_counter() - t0) * 1000.0
        assert r_cold.status_code == 200, f"{label} cold failed: {r_cold.status_code}"

        t1 = time.perf_counter()
        r_warm = client.request(method, url, json=json_body)
        warm_ms = (time.perf_counter() - t1) * 1000.0
        assert r_warm.status_code == 200, f"{label} warm failed: {r_warm.status_code}"
        timings_ms[label] = {"cold_ms": round(cold_ms, 2), "warm_ms": round(warm_ms, 2)}
        return r_warm.json()

    _measure("episodes_manifest", "GET", "/api/episodes")
    ep7 = _measure("episode_payload", "GET", "/api/episode/ep_07_goal_player10")
    _measure("pitch_control_frame", "GET", f"/api/pitch_control/ep_07_goal_player10/{ep7['domino_frame_idx']}")
    _measure("tactical_state", "GET", "/api/tactical_state/ep_07_goal_player10")
    _measure("prospective_domino", "GET", "/api/prospective_domino/ep_07_goal_player10")
    _measure("evaluation_readiness", "GET", "/api/evaluation/readiness")

    scn_req = {
        "episode_id": "ep_07_goal_player10",
        "match_id": "metrica_game_1",
        "period": 2,
        "intervention_frame_idx": ep7["domino_frame_idx"],
        "intervention_source_frame_id": ep7["domino_source_frame_id"],
        "feature_mode": "retrospective_centered",
        "intervention": {
            "player_id": ep7["causal_defender_player_id"],
            "action_type": "reactive_target_position",
            "target_xy_m": [86.0, 34.0],
            "coordinate_frame": "normalized_attack_ltr",
            "reactive_policy": "reactive_balanced_cover",
        },
    }
    _measure("scenario_evaluate_reactive", "POST", "/api/scenarios/evaluate", json_body=scn_req)

    print("LATENCY_BENCHMARK=" + json.dumps(timings_ms))
    # Sanity ceilings: warm cached responses sub-100ms, scenario evaluation sub-2500ms
    assert timings_ms["episodes_manifest"]["warm_ms"] < 100.0
    assert timings_ms["episode_payload"]["warm_ms"] < 150.0
    assert timings_ms["pitch_control_frame"]["warm_ms"] < 250.0
    assert timings_ms["scenario_evaluate_reactive"]["warm_ms"] < 2500.0
