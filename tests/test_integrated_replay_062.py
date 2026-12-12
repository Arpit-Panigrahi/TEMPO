"""TDD tests for unified SkillCorner replay integration across Match Center and focused /replay."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT_DIR / "src"))
sys.path.insert(0, str(ROOT_DIR))

from fastapi.testclient import TestClient


def test_shared_skillcorner_core_and_replay_routes():
    """Verify shared skillcorner_replay_core.js exists, passes syntax, and integrates cleanly across routes."""
    static_dir = ROOT_DIR / "app" / "static"
    core_path = static_dir / "skillcorner_replay_core.js"
    assert core_path.exists(), "Shared skillcorner_replay_core.js must exist"

    for rel in (
        "app/static/skillcorner_replay_core.js",
        "app/static/tempo_pitch_replay.js",
        "app/static/replay_adapter.js",
        "app/static/matches.js",
        "app/static/scenario_client.js",
    ):
        res = subprocess.run(["node", "--check", str(ROOT_DIR / rel)], capture_output=True, text=True)
        assert res.returncode == 0, f"node --check failed for {rel}: {res.stderr}"

    matches_html = (static_dir / "matches.html").read_text(encoding="utf-8")
    replay_html = (static_dir / "replay.html").read_text(encoding="utf-8")
    warroom_html = (static_dir / "warroom.html").read_text(encoding="utf-8")
    structure_html = (static_dir / "structure.html").read_text(encoding="utf-8")

    # Main Match Center no longer pushes an experimental floating replay link
    assert 'id="upstreamReplayLink"' not in matches_html
    assert 'id="focusedReplayLink"' in matches_html
    assert "/static/skillcorner_replay_core.js" in matches_html
    assert "/static/skillcorner_replay_core.js" in replay_html
    assert "/static/skillcorner_replay_core.js" in warroom_html
    assert "/static/skillcorner_replay_core.js" in structure_html

    # Focused /replay keeps narrow-safe header wrapping (no fixed 56px clipping)
    assert "min-height:56px" in replay_html or "min-height: 56px" in replay_html

    from app.server import app
    client = TestClient(app)
    assert client.get("/static/skillcorner_replay_core.js").status_code == 200
    for route in ("/matches", "/replay", "/warroom", "/structure", "/coach"):
        assert client.get(route).status_code == 200


def test_node_integrated_replay_regressions():
    """Run Node TDD regression suite for shared core, Match Center replay, scenarios, and stale fetch guards."""
    script = ROOT_DIR / "v3/rton/empirical/product_readiness_062/integrated_replay_regression.cjs"
    res = subprocess.run(["node", "--test", str(script)], cwd=str(ROOT_DIR), capture_output=True, text=True)
    assert res.returncode == 0, f"Node regression failed:\n{res.stdout}\n{res.stderr}"
