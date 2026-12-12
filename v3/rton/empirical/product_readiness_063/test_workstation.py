import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from v3.rton.empirical.product_readiness_063 import workstation as ws


def test_sealed_case():
    first = ws.project()
    assert first == ws.project()
    assert set(first) == {"case_label", "summary", "horizons"}
    assert first["horizons"] == [
        dict(seconds=s, evaluated=n, possible=e, robust=r, unknown_anchors=u)
        for s, n, e, r, u in [(0.4, 0, 0, 0, 0), (1, 15, 15, 13, 1), (2, 288, 259, 221, 1)]
    ]


@pytest.mark.parametrize("name", ["READY_058.json", "Phase2_GATE_058.json"])
@pytest.mark.parametrize("missing", [False, True])
def test_bad_seal(tmp_path, monkeypatch, name, missing):
    for file in ws.SEALS:
        if file != name or not missing:
            content = (ws.ACCEPTANCE / file).read_bytes()
            (tmp_path / file).write_bytes(content + (b" " if file == name else b""))
    monkeypatch.setattr(ws, "ACCEPTANCE", tmp_path)
    response = TestClient(ws.create_app()).get("/api/rton-case")
    assert response.status_code == 503
    assert name not in response.text


def test_routes():
    app = ws.create_app()
    with TestClient(app) as client:
        for path in ("/matches", "/studio"):
            assert client.get(path).text.count('href="/rton-case"') == 1
        assert client.get("/api/rton-case").json() == ws.project()
        for query in ["horizon=3", "episode=other", "path=x"]:
            assert client.get("/api/rton-case?" + query).status_code == 400
        assert client.post("/api/rton-case").status_code == 405
    assert all(route.path != "/api/rton-case" for route in ws.legacy().routes)
