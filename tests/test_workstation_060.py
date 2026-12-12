"""Synthetic parity and scenario integration for the isolated workstation successor."""

from xml.etree import ElementTree

import pytest
from fastapi.testclient import TestClient

from tests.synthetic_fixture import create_synthetic_metrica_dir


@pytest.fixture
def workstation(tmp_path, monkeypatch):
    import app.server as server
    from tempo.data.episode_catalog import EpisodeCatalog
    from v3.rton.empirical.product_readiness_060.workstation_app import create_app

    catalog = EpisodeCatalog(str(create_synthetic_metrica_dir(tmp_path / "synthetic")))
    monkeypatch.setattr(server, "catalog", catalog)
    return server, catalog, TestClient(server.app), TestClient(create_app())


def test_episode_http_parity_and_encoder_bypass(workstation, monkeypatch):
    import fastapi.routing

    _, _, legacy, successor = workstation
    episode_ids = [ep["id"] for ep in legacy.get("/api/episodes").json()["episodes"]]
    routes = [f"/api/episode/{episode_id}" for episode_id in episode_ids]
    routes.extend(["/api/episode/absent", "/api/episode/invalid!"])
    original = fastapi.routing.jsonable_encoder
    conversions = []

    def count(value, *args, **kwargs):
        if isinstance(value, dict) and value.get("episode_id") in episode_ids:
            conversions.append(value["episode_id"])
        return original(value, *args, **kwargs)

    monkeypatch.setattr(fastapi.routing, "jsonable_encoder", count)
    for route in routes:
        old = legacy.get(route)
        new = successor.get(route)
        assert new.status_code == old.status_code
        assert new.content == old.content
        assert new.headers["content-type"] == old.headers["content-type"]
        for header in ("x-content-type-options", "content-security-policy"):
            assert new.headers[header] == old.headers[header]
    assert conversions == episode_ids
    assert legacy.get("/health").status_code == successor.get("/health").status_code
    for route in ("/", "/warroom", "/matches", "/coach", "/replay", "/structure", "/analytics"):
        assert successor.get(route).status_code == 200
    assert successor.get("/static/scenario_client.js").status_code == 200


def test_nonplain_and_narrated_episode_keep_legacy_conversion(workstation, monkeypatch):
    from datetime import date

    server, catalog, legacy, successor = workstation
    episode_id = legacy.get("/api/episodes").json()["episodes"][0]["id"]
    url = f"/api/episode/{episode_id}"
    source = catalog.get_episode_data(episode_id)
    for additional in ({"detail_extra": date(2020, 1, 1)}, {"nested": {"_sa_private": "sentinel"}}):
        monkeypatch.setattr(catalog, "get_episode_data", lambda _, extra=additional: {**source, **extra})
        assert successor.get(url).content == legacy.get(url).content
    monkeypatch.setattr(catalog, "get_episode_data", lambda _: source)
    monkeypatch.setattr(server, "_narration_store", {episode_id: {"headline": "Synthetic narration"}})
    monkeypatch.setattr(server.narrator, "has_api_key", lambda: True)
    new = successor.get(url)
    assert new.content == legacy.get(url).content
    assert new.json()["cf_dossier"]["headline"] == "Synthetic narration"


def test_horizon_is_authoritative_through_scenario_and_xml(workstation):
    _, _, legacy, client = workstation
    episode_id = client.get("/api/episodes").json()["episodes"][1]["id"]
    episode = client.get(f"/api/episode/{episode_id}").json()
    export_url = f"/api/export/sportscode/{episode_id}"
    request = {
        "episode_id": episode_id,
        "match_id": episode["match_id"],
        "period": episode["period"],
        "intervention_frame_idx": episode["domino_frame_idx"],
        "intervention_source_frame_id": episode["domino_source_frame_id"],
        "horizon_frames": 20,
        "intervention": {"player_id": episode["causal_defender_player_id"], "action_type": "noop"},
    }
    response = client.post("/api/scenarios/evaluate", json=request)
    assert response.status_code == 200, response.text
    scenario = response.json()
    scenario_id = scenario["scenario_id"]
    assert scenario["horizon_frames"] == 20
    assert client.get(f"/api/scenarios/{scenario_id}").json()["horizon_frames"] == 20
    different = client.post("/api/scenarios/evaluate", json={**request, "horizon_frames": 21}).json()
    assert different["scenario_id"] != scenario_id
    assert client.post("/api/scenarios/evaluate", json={**request, "horizon_frames": 601}).status_code == 400

    assert client.get(export_url).content == legacy.get(export_url).content
    assert client.get(f"{export_url}?scenario_id=scn_{'0' * 24}").status_code == 404
    xml = client.get(export_url, params={"scenario_id": scenario_id})
    assert xml.status_code == 200
    assert xml.headers["content-type"] == "application/xml"
    assert xml.headers["content-disposition"] == legacy.get(export_url).headers["content-disposition"]
    assert int(xml.headers["content-length"]) == len(xml.content)
    labels = {label.findtext("group"): label.findtext("text") for label in ElementTree.fromstring(xml.content).iter("label")}
    assert labels["Scenario ID"] == scenario_id
    assert labels["Scenario Horizon"] == "20 frames"
