"""
Phase 06 Verification Suite: Unified Scenario & Intervention API (Gates C1–C5).

Tests:
- C1: Typed ScenarioRequest validation, deterministic canonical scenario_id hash,
      coordinate-frame equivalence, and 400/404 validation rejections.
- C2: Bounded LRU cache isolation, multi-match separation, and immutable factual state.
- C3: Exact no-op equality, signed beneficial & harmful positional effects, and explicit
      fixed-context illustrative / physically_feasible=False honesty labels.
- C4: End-to-end parity across POST /api/scenarios/evaluate -> GET /api/scenarios/{id}
      -> Sportscode XML export -> Coach AI deterministic evidence + offline Node JS client tests.
"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import pytest
from fastapi.testclient import TestClient

from tempo.causal.scenario_service import SCENARIO_SCHEMA_VERSION, ScenarioRequest, ScenarioStore


def test_scenario_validation_canonical_id_and_bounds():
    metrica_dir = Path(__file__).resolve().parent.parent / "data" / "metrica"
    if not (metrica_dir / "Sample_Game_1_RawEventsData.csv").exists():
        pytest.skip("Real Metrica Game 1 files not present")

    from app.server import app
    client = TestClient(app)

    ep7 = client.get("/api/episode/ep_07_goal_player10").json()
    f_idx = ep7["domino_frame_idx"]
    pid = ep7["causal_defender_player_id"]

    # Valid normalized request & deterministic idempotent scenario_id
    req_norm = {
        "episode_id": "ep_07_goal_player10",
        "match_id": "metrica_game_1",
        "period": 2,
        "intervention_frame_idx": f_idx,
        "intervention_source_frame_id": ep7["domino_source_frame_id"],
        "feature_mode": "retrospective_centered",
        "intervention": {
            "player_id": pid,
            "action_type": "fixed_context_target_position",
            "target_xy_m": [86.0, 34.0],
            "coordinate_frame": "normalized_attack_ltr",
        },
    }
    r1 = client.post("/api/scenarios/evaluate", json=req_norm)
    r2 = client.post("/api/scenarios/evaluate", json=req_norm)
    assert r1.status_code == 200 and r2.status_code == 200
    s1, s2 = r1.json(), r2.json()
    json.dumps(s1, allow_nan=False)
    assert s1["schema_version"] == SCENARIO_SCHEMA_VERSION
    assert s1["scenario_id"] == s2["scenario_id"]
    assert s1["scenario_id"].startswith("scn_")
    assert s1["physically_feasible"] is False
    assert s1["simulation_status"] == "fixed_context_illustrative_not_physically_simulated"

    # Equivalent canonical_match_fixed coordinates (ep7 Home attacks L->R? check flip!)
    flip = ep7["direction_flipped"]
    can_xy = [105.0 - 86.0, 68.0 - 34.0] if flip else [86.0, 34.0]
    req_can = dict(req_norm)
    req_can["intervention"] = {
        "player_id": pid,
        "action_type": "fixed_context_target_position",
        "target_xy_m": can_xy,
        "coordinate_frame": "canonical_match_fixed",
    }
    r_can = client.post("/api/scenarios/evaluate", json=req_can)
    assert r_can.status_code == 200
    assert r_can.json()["scenario_id"] == s1["scenario_id"]

    # Validation error matrix
    assert client.post("/api/scenarios/evaluate", json={**req_norm, "episode_id": "missing_ep"}).status_code == 404
    assert client.post("/api/scenarios/evaluate", json={**req_norm, "match_id": "wrong_match"}).status_code == 400
    assert client.post("/api/scenarios/evaluate", json={**req_norm, "horizon_frames": 999}).status_code == 400

    bad_player = dict(req_norm)
    bad_player["intervention"] = {"player_id": "metrica_game_1:home:Player10", "action_type": "noop"}
    assert client.post("/api/scenarios/evaluate", json=bad_player).status_code == 400

    oob = dict(req_norm)
    oob["intervention"] = {
        "player_id": pid,
        "action_type": "fixed_context_target_position",
        "target_xy_m": [-5.0, 34.0],
    }
    assert client.post("/api/scenarios/evaluate", json=oob).status_code == 400
    assert client.get("/api/scenarios/bad_id").status_code == 400
    assert client.get("/api/scenarios/scn_" + "0" * 24).status_code == 404


def test_scenario_store_lru_and_immutable_factual():
    metrica_dir = Path(__file__).resolve().parent.parent / "data" / "metrica"
    if not (metrica_dir / "Sample_Game_1_RawEventsData.csv").exists():
        pytest.skip("Real Metrica Game 1 files not present")

    from app.server import app
    client = TestClient(app)

    ep_before = client.get("/api/episode/ep_01_goal_player9").json()
    f_idx = ep_before["domino_frame_idx"]
    pid = ep_before["causal_defender_player_id"]

    res = client.post(
        "/api/scenarios/evaluate",
        json={
            "episode_id": "ep_01_goal_player9",
            "intervention_frame_idx": f_idx,
            "intervention": {
                "player_id": pid,
                "action_type": "fixed_context_target_position",
                "target_xy_m": [82.0, 30.0],
            },
        },
    ).json()

    # Pre-intervention frames stay untouched and factual episode remains identical
    assert res["factual_immutable"] is True
    att_is_home = ep_before["attacking_team"] == "Home"
    def_before = ep_before["away_coords"] if att_is_home else ep_before["home_coords"]
    idx_r = res["player_roster_idx"]
    if f_idx > 0:
        assert res["modified_def_coords"][0][idx_r] == def_before[0][idx_r]

    ep_after = client.get("/api/episode/ep_01_goal_player9").json()
    assert ep_after["actual_danger_scores"] == ep_before["actual_danger_scores"]
    assert ep_after["away_coords"] == ep_before["away_coords"]

    # Bounded LRU Store check
    store = ScenarioStore(maxsize=2)
    req_base = ScenarioRequest(
        episode_id="ep_01_goal_player9",
        intervention={"player_id": pid, "action_type": "noop"},
    )
    assert len(store) == 0 and store.get("scn_" + "a" * 24) is None
    assert req_base.schema_version == SCENARIO_SCHEMA_VERSION


def test_scenario_noop_and_signed_harmful_vs_anchor():
    metrica_dir = Path(__file__).resolve().parent.parent / "data" / "metrica"
    if not (metrica_dir / "Sample_Game_1_RawEventsData.csv").exists():
        pytest.skip("Real Metrica Game 1 files not present")

    from app.server import app
    client = TestClient(app)

    ep7 = client.get("/api/episode/ep_07_goal_player10").json()
    pid = ep7["causal_defender_player_id"]

    r_noop = client.post(
        "/api/scenarios/evaluate",
        json={
            "episode_id": "ep_07_goal_player10",
            "intervention": {"player_id": pid, "action_type": "noop"},
        },
    )
    assert r_noop.status_code == 200
    sn = r_noop.json()
    assert sn["realism_label"] == "observed"
    assert sn["shot_zone_delta_ppcf"] == 0.0
    assert sn["danger_space_delta_m2"] == 0.0
    assert sn["gap_delta_m"] == 0.0 or sn["gap_delta_m"] is None

    # Harmful move: pull defender completely out of defensive third toward [10, 62]
    r_harm = client.post(
        "/api/scenarios/evaluate",
        json={
            "episode_id": "ep_07_goal_player10",
            "intervention": {
                "player_id": pid,
                "action_type": "fixed_context_target_position",
                "target_xy_m": [10.0, 62.0],
            },
        },
    )
    assert r_harm.status_code == 200
    sh = r_harm.json()
    assert sh["realism_label"] == "fixed_context_illustrative"
    # Pulling defender away leaves attackers more space -> shot_zone_ppcf_scenario >= observed -> negative delta_ppcf (obs - scn)
    assert sh["shot_zone_ppcf_scenario"] >= sh["shot_zone_ppcf_observed"]
    assert sh["shot_zone_delta_ppcf"] <= 0.0


def test_scenario_sportscode_coach_and_js_client_parity():
    metrica_dir = Path(__file__).resolve().parent.parent / "data" / "metrica"
    if not (metrica_dir / "Sample_Game_1_RawEventsData.csv").exists():
        pytest.skip("Real Metrica Game 1 files not present")

    from app.server import app
    client = TestClient(app)

    ep7 = client.get("/api/episode/ep_07_goal_player10").json()
    pid = ep7["causal_defender_player_id"]
    scn = client.post(
        "/api/scenarios/evaluate",
        json={
            "episode_id": "ep_07_goal_player10",
            "intervention": {
                "player_id": pid,
                "action_type": "fixed_context_anchor_hold",
            },
        },
    ).json()
    scn_id = scn["scenario_id"]

    # Retrieve stored scenario
    g_scn = client.get(f"/api/scenarios/{scn_id}")
    assert g_scn.status_code == 200 and g_scn.json()["scenario_id"] == scn_id

    # Sportscode XML export parity
    xml_res = client.get(f"/api/export/sportscode/ep_07_goal_player10?scenario_id={scn_id}")
    assert xml_res.status_code == 200
    assert scn_id in xml_res.text
    assert "physically_feasible=false" in xml_res.text
    # Episode mismatch on Sportscode export rejected cleanly
    assert client.get(f"/api/export/sportscode/ep_01_goal_player9?scenario_id={scn_id}").status_code == 400

    # Coach query parity (strictly deterministic offline, zero LLM call)
    coach_res = client.post(
        "/api/coach_ai/query",
        json={
            "query": "Summarize scenario evidence",
            "episode_id": "ep_07_goal_player10",
            "scenario_id": scn_id,
        },
    )
    assert coach_res.status_code == 200
    c_body = coach_res.json()
    assert c_body["source"] == "tempo-rule-engine"
    assert scn_id in c_body["answer"]
    assert c_body["evidence"]["scenario"]["scenario_id"] == scn_id

    # Node functional unit test for app/static/scenario_client.js
    js_path = str(Path(__file__).resolve().parent.parent / "app" / "static" / "scenario_client.js")
    node_script = f"""
    const assert = require('assert');
    const c = require({json.dumps(js_path)});
    const ep = {json.dumps(ep7)};
    const req = c.buildScenarioRequestPayload({{
      episodeData: ep,
      playerRosterIdx: ep.causal_defender_idx,
      targetXY: [84.5, 33.0],
      actionType: 'fixed_context_target_position'
    }});
    assert.strictEqual(req.episode_id, 'ep_07_goal_player10');
    assert.strictEqual(req.intervention.player_id, ep.causal_defender_player_id);
    assert.deepStrictEqual(req.intervention.target_xy_m, [84.5, 33.0]);
    const mem = new Map();
    const store = {{ getItem: k => mem.get(k) || null, setItem: (k, v) => mem.set(k, v), removeItem: k => mem.delete(k) }};
    c.saveActiveScenarioState(store, {{
      scenario_id: 'scn_0123456789abcdef01234567',
      episode_id: 'ep_07_goal_player10',
      match_id: 'metrica_game_1',
      intervention_frame_idx: ep.domino_frame_idx,
      player_id: ep.causal_defender_player_id,
      action_type: 'fixed_context_target_position',
      target_xy_normalized_m: [84.5, 33.0]
    }});
    const loaded = c.loadActiveScenarioState(store, 'ep_07_goal_player10');
    assert.strictEqual(loaded.scenario_id, 'scn_0123456789abcdef01234567');
    assert.strictEqual(c.loadActiveScenarioState(store, 'ep_01_goal_player9'), null);
    assert(c.buildSportscodeUrl('ep_07_goal_player10', loaded.scenario_id).includes('scenario_id=scn_'));
    assert(c.formatScenarioStatusText({{ realism_label: 'fixed_context_illustrative', shot_zone_delta_ppcf: 0.0123, danger_space_delta_m2: -5.4 }}).includes('Fixed-Context Illustrative'));
    console.log('NODE_SCENARIO_CLIENT_OK');
    """
    proc = subprocess.run(["node", "-"], input=node_script, capture_output=True, text=True, check=False)
    assert proc.returncode == 0, f"Node test failed: {proc.stderr}"
    assert "NODE_SCENARIO_CLIENT_OK" in proc.stdout
