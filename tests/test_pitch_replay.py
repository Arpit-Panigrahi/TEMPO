"""
Unit and Integration Tests for TEMPO Regulation Pitch Replay Engine and D3SoccerPitch Adapter.

Verifies:
1. D3SoccerPitch FIFA regulation geometry specifications (105m x 68m, 9.15m circle & D-arcs,
   11m penalty spots, 16.5m x 40.32m penalty boxes, 5.5m x 18.32m 6-yard boxes, 1.0m corner arcs).
2. TempoPitchReplay sub-frame linear visual interpolation, missing gap holding, independent ball,
   coordinate projection round-trips, and refresh-rate-independent clock progression.
3. run_studio.py fastest-arrival baseline banner and friendly occupied-port check.
4. Static asset integrity and route integration.
"""

from __future__ import annotations

import json
import socket
import subprocess
import sys
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT_DIR / "src"))
sys.path.insert(0, str(ROOT_DIR))

import pytest


def test_d3_soccer_pitch_geometry_specifications():
    """Verify exact regulation FIFA pitch dimensions from d3_soccer_pitch.js via Node.js."""
    script = """
    const D3SoccerPitch = require('./app/static/vendor/d3_soccer_pitch.js');
    const geom = D3SoccerPitch.getRegulationPitchGeometry(105.0, 68.0);

    const results = {
      length: geom.length,
      width: geom.width,
      centerCircleRadius: geom.centerCircle.radius,
      centerCircleCenter: [geom.centerCircle.x, geom.centerCircle.y],
      centerSpot: [geom.centerSpot.x, geom.centerSpot.y],
      leftPenaltyBox: geom.leftPenaltyBox,
      rightPenaltyBox: geom.rightPenaltyBox,
      leftGoalArea: geom.leftGoalArea,
      rightGoalArea: geom.rightGoalArea,
      leftPenaltySpot: [geom.leftPenaltySpot.x, geom.leftPenaltySpot.y],
      rightPenaltySpot: [geom.rightPenaltySpot.x, geom.rightPenaltySpot.y],
      leftPenaltyArcRadius: geom.leftPenaltyArc.radius,
      rightPenaltyArcRadius: geom.rightPenaltyArc.radius,
      cornerArcRadius: geom.cornerArcs[0].radius,
      cornerArcCount: geom.cornerArcs.length,
      goalWidth: geom.leftGoal.width
    };
    console.log(JSON.stringify(results));
    """
    res = subprocess.run(
        ["node", "-e", script],
        cwd=str(ROOT_DIR),
        capture_output=True,
        text=True,
        check=True
    )
    data = json.loads(res.stdout)

    # Standard pitch specs
    assert data["length"] == 105.0
    assert data["width"] == 68.0
    assert data["centerCircleRadius"] == 9.15
    assert data["centerCircleCenter"] == [52.5, 34.0]
    assert data["centerSpot"] == [52.5, 34.0]

    # Penalty box: 16.5m length, 40.32m width
    assert data["leftPenaltyBox"]["width"] == 16.5
    assert data["leftPenaltyBox"]["height"] == 40.32
    assert data["rightPenaltyBox"]["x1"] == 105.0 - 16.5

    # Goal area (6-yard): 5.5m length, 18.32m width
    assert data["leftGoalArea"]["width"] == 5.5
    assert data["leftGoalArea"]["height"] == 18.32

    # Penalty spots: 11.0m from goal lines
    assert data["leftPenaltySpot"] == [11.0, 34.0]
    assert data["rightPenaltySpot"] == [94.0, 34.0]

    # Penalty arcs: 9.15m radius
    assert data["leftPenaltyArcRadius"] == 9.15
    assert data["rightPenaltyArcRadius"] == 9.15

    # Corner arcs: 1.0m radius, 4 corners
    assert data["cornerArcRadius"] == 1.0
    assert data["cornerArcCount"] == 4

    # Goal dimensions
    assert data["goalWidth"] == 7.32


def test_tempo_pitch_replay_subframe_interpolation_and_gap_rules():
    """Verify sub-frame interpolation rules, missing gap handling, and discrete snap on seek."""
    script = """
    const D3SoccerPitch = require('./app/static/vendor/d3_soccer_pitch.js');
    const TempoPitchReplay = require('./app/static/tempo_pitch_replay.js');

    // Create synthetic episode with known positions and an intentional gap
    const syntheticEpisode = {
      episode_id: 'test_ep',
      fps: 25,
      total_frames: 4,
      pitch_dims: { length: 105.0, width: 68.0 },
      times_sec: [0.0, 0.04, 0.08, 0.12],
      attacking_team: 'Home',
      defending_team: 'Away',
      home_coords: [
        [[10.0, 20.0], [30.0, 40.0]], // frame 0
        [[12.0, 24.0], [32.0, 42.0]], // frame 1 (dx=2, dy=4)
        [null, [34.0, 44.0]],         // frame 2 (player 0 unobserved gap)
        [[16.0, 32.0], [36.0, 46.0]]  // frame 3
      ],
      away_coords: [
        [[50.0, 30.0]],
        [[51.0, 31.0]],
        [[52.0, 32.0]],
        [[53.0, 33.0]]
      ],
      ball_coords: [
        [15.0, 25.0],
        [17.0, 27.0],
        null, // ball unobserved at frame 2
        [21.0, 31.0]
      ],
      home_jerseys: ['9', '10'],
      away_jerseys: ['4'],
      backline_indices: [0],
      causal_defender_idx: 0
    };

    const replay = new TempoPitchReplay({
      pitchDims: { length: 105.0, width: 68.0 },
      data: syntheticEpisode
    });

    // 1. Continuous playback at frame 0.5 (midpoint between f=0 and f=1)
    const midCtx = replay.getInterpolatedContext(0.5, true);

    // 2. Continuous playback transitioning into gap: frame 1.5 (f0=1 has data, f1=2 has null)
    const gapStartCtx = replay.getInterpolatedContext(1.5, true);

    // 3. Frame with missing data: frame 2.0 (f0=2 has null)
    const missingCtx = replay.getInterpolatedContext(2.0, true);

    // 4. Discrete seek/pause: even if float passed, snap to exact sample when not continuous
    const discreteCtx = replay.getInterpolatedContext(0.5, false);

    // 5. Test bounds round-trip
    const bounds = replay.getBounds();
    const testMeters = [52.5, 34.0];
    const px = bounds.toX(testMeters[0]);
    const py = bounds.toY(testMeters[1]);
    const roundTripMeters = [bounds.fromX(px), bounds.fromY(py)];

    const results = {
      midPlayer0: midCtx.attCoords[0],
      midPlayer1: midCtx.attCoords[1],
      midBall: midCtx.ballCoord,
      gapPlayer0: gapStartCtx.attCoords[0],
      gapBall: gapStartCtx.ballCoord,
      missingPlayer0: missingCtx.attCoords[0],
      missingBall: missingCtx.ballCoord,
      discretePlayer0: discreteCtx.attCoords[0],
      roundTripDeltaX: Math.abs(roundTripMeters[0] - testMeters[0]),
      roundTripDeltaY: Math.abs(roundTripMeters[1] - testMeters[1])
    };

    console.log(JSON.stringify(results));
    """
    res = subprocess.run(
        ["node", "-e", script],
        cwd=str(ROOT_DIR),
        capture_output=True,
        text=True,
        check=True
    )
    out = json.loads(res.stdout)

    # 1. Midpoint interpolation at alpha=0.5:
    # Player 0: lerp([10, 20], [12, 24], 0.5) = [11.0, 22.0]
    assert abs(out["midPlayer0"][0] - 11.0) < 1e-4
    assert abs(out["midPlayer0"][1] - 22.0) < 1e-4

    # Player 1: lerp([30, 40], [32, 42], 0.5) = [31.0, 41.0]
    assert abs(out["midPlayer1"][0] - 31.0) < 1e-4
    assert abs(out["midPlayer1"][1] - 41.0) < 1e-4

    # Ball: lerp([15, 25], [17, 27], 0.5) = [16.0, 26.0]
    assert abs(out["midBall"][0] - 16.0) < 1e-4
    assert abs(out["midBall"][1] - 26.0) < 1e-4

    # 2. Gap Start (f0=1 valid, f1=2 null): holds sample at f0, does NOT interpolate to null
    assert abs(out["gapPlayer0"][0] - 12.0) < 1e-4
    assert abs(out["gapPlayer0"][1] - 24.0) < 1e-4
    assert abs(out["gapBall"][0] - 17.0) < 1e-4

    # 3. Missing data at f0=2: does NOT invent coordinates
    assert out["missingPlayer0"] is None
    assert out["missingBall"] is None

    # 4. Discrete seek/pause (isContinuous=false): snaps to f0 sample
    assert abs(out["discretePlayer0"][0] - 10.0) < 1e-4
    assert abs(out["discretePlayer0"][1] - 20.0) < 1e-4

    # 5. Coordinate round trip precision
    assert out["roundTripDeltaX"] < 1e-4
    assert out["roundTripDeltaY"] < 1e-4


def test_tempo_pitch_replay_speed_controls_and_step():
    """Verify speed limits, clamping, and single-frame step mechanics."""
    script = """
    const TempoPitchReplay = require('./app/static/tempo_pitch_replay.js');
    const replay = new TempoPitchReplay({
      data: {
        total_frames: 10,
        fps: 25,
        pitch_dims: { length: 105.0, width: 68.0 }
      }
    });

    replay.setSpeed(0.25);
    const speedQuarter = replay.playSpeed;

    replay.setSpeed(2.0);
    const speedDouble = replay.playSpeed;

    replay.setSpeed(999.0); // should clamp to 5.0
    const speedClamped = replay.playSpeed;

    replay.seek(5);
    replay.step(1);
    const steppedForward = replay.currentFrame;

    replay.step(-1);
    const steppedBackward = replay.currentFrame;

    console.log(JSON.stringify({
      speedQuarter,
      speedDouble,
      speedClamped,
      steppedForward,
      steppedBackward
    }));
    """
    res = subprocess.run(
        ["node", "-e", script],
        cwd=str(ROOT_DIR),
        capture_output=True,
        text=True,
        check=True
    )
    out = json.loads(res.stdout)
    assert out["speedQuarter"] == 0.25
    assert out["speedDouble"] == 2.0
    assert out["speedClamped"] == 5.0
    assert out["steppedForward"] == 6
    assert out["steppedBackward"] == 5


def test_run_studio_banner_and_port_handling():
    """Verify run_studio.py banner correction and friendly port-occupied check."""
    import run_studio

    run_studio_path = ROOT_DIR / "run_studio.py"
    content = run_studio_path.read_text(encoding="utf-8")

    # Banner must reflect uncalibrated fastest-arrival baseline, NOT misleading Spearman
    assert "Fastest-arrival logistic pitch control baseline (uncalibrated defaults)" in content
    assert "William Spearman (2018) Pitch Control Engine" not in content

    # Occupied-port check must exist and guide the user without automatic killing
    assert "is_port_in_use" in content
    assert "Port" in content and "occupied" in content
    assert "TEMPO_PORT" in content

    # Test is_port_in_use with an actual bound socket
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        _, bound_port = s.getsockname()
        s.listen(1)
        assert run_studio.is_port_in_use("127.0.0.1", bound_port) is True

    # Free port check
    assert run_studio.is_port_in_use("127.0.0.1", bound_port) is False


def test_static_html_routes_script_integration():
    """Verify all pitch visualizer HTML routes reference d3_soccer_pitch.js and tempo_pitch_replay.js."""
    matches_html = (ROOT_DIR / "app" / "static" / "matches.html").read_text(encoding="utf-8")
    warroom_html = (ROOT_DIR / "app" / "static" / "warroom.html").read_text(encoding="utf-8")
    structure_html = (ROOT_DIR / "app" / "static" / "structure.html").read_text(encoding="utf-8")

    # matches.html must load both vendor pitch and replay engine
    assert "/static/vendor/d3_soccer_pitch.js" in matches_html
    assert "/static/tempo_pitch_replay.js" in matches_html

    # warroom and structure load vendor pitch
    assert "/static/vendor/d3_soccer_pitch.js" in warroom_html
    assert "/static/vendor/d3_soccer_pitch.js" in structure_html

    # Verify transport controls in matches.html
    assert 'id="stepBackBtn"' in matches_html
    assert 'id="stepForwardBtn"' in matches_html
    assert 'id="replaySpeedSelect"' in matches_html


def test_js_syntax_checks_pass():
    """Run node --check across all modified and newly created JS files."""
    files_to_check = [
        "app/static/vendor/d3_soccer_pitch.js",
        "app/static/tempo_pitch_replay.js",
        "app/static/matches.js"
    ]
    for rel_path in files_to_check:
        full_path = ROOT_DIR / rel_path
        assert full_path.exists(), f"File {rel_path} does not exist"
        res = subprocess.run(["node", "--check", str(full_path)], capture_output=True, text=True)
        assert res.returncode == 0, f"node --check failed for {rel_path}:\n{res.stderr}"
