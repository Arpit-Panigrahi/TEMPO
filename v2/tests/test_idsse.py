"""Synthetic DFL/IDSSE XML contract and parity tests; never empirical evidence."""
from __future__ import annotations

from dataclasses import replace
from pathlib import Path
import sys
from types import SimpleNamespace

import defusedxml.common as dxml_common
import numpy as np
import pytest

from v2.data.idsse_oracle import idsse_parity_and_quality
from v2.data.providers.idsse import load_match
import v2.data.validate as validator


def make_synthetic_idsse_match(
    base: Path,
    *,
    match_id: str = 'DFL-MAT-SYNTH1',
    pitch_x: float = 100.0,
    pitch_y: float = 64.0,
    away_attr: str = 'AwayTeamId',
    include_referee_team: bool = True,
    duplicate_frame: bool = False,
    non_increasing_clock: bool = False,
    conflicting_frameset_clock: bool = False,
    inject_dtd: bool = False,
    extra_p2_frames: bool = True,
):
    base.mkdir(parents=True, exist_ok=True)
    ref_team = (
        '<Team TeamId="DFL-CLU-REF" TeamName="Referees">'
        '<Players><Player PersonId="DFL-OBJ-REF1" ShirtNumber="0" Shortname="Ref"/></Players>'
        '</Team>'
        if include_referee_team
        else ''
    )
    dtd = '<!DOCTYPE root [<!ENTITY xxe "bad">]>\n' if inject_dtd else ''
    info_xml = (
        '<?xml version="1.0" encoding="utf-8"?>\n'
        + dtd
        + f'<PutDataRequest><MatchInformation>'
        f'<General MatchId="{match_id}" HomeTeamId="DFL-CLU-HOME" {away_attr}="DFL-CLU-AWAY"/>'
        f'<Environment PitchX="{pitch_x}" PitchY="{pitch_y}"/>'
        f'<Teams>'
        f'<Team TeamId="DFL-CLU-HOME" TeamName="HomeFC"><Players>'
        f'<Player PersonId="DFL-OBJ-H1" ShirtNumber="1" Shortname="KeeperH"/>'
        f'<Player PersonId="DFL-OBJ-H2" ShirtNumber="9" Shortname="ForwardH"/>'
        f'</Players></Team>'
        f'<Team TeamId="DFL-CLU-AWAY" TeamName="AwayFC"><Players>'
        f'<Player PersonId="DFL-OBJ-A1" ShirtNumber="4" Shortname="CenterA"/>'
        f'</Players></Team>'
        f'{ref_team}'
        f'</Teams></MatchInformation></PutDataRequest>\n'
    )
    (base / f'DFL_02_01_matchinformation_SYN_{match_id}.xml').write_text(info_xml, encoding='utf-8')

    # P1: frames 1..6 (0.04s cadence), P2: frames 10..15 (starts after halftime gap)
    p1_ts = [f'2023-05-27T15:30:00.{40 * (i + 1):03d}+02:00' for i in range(6)]
    if non_increasing_clock:
        p1_ts[2] = p1_ts[1]
    p2_ts = [f'2023-05-27T16:30:00.{40 * (i + 1):03d}+02:00' for i in range(6)]

    def _frames(rows):
        return ''.join(
            f'<Frame N="{n}" T="{t}" X="{x}" Y="{y}"'
            + (f' Z="{z}"' if z is not None else '')
            + (f' BallStatus="{bs}" BallPossession="1"' if bs is not None else '')
            + '/>'
            for n, t, x, y, z, bs in rows
        )

    h1_p1 = [(i + 1, p1_ts[i], -40.0 + i, 0.0, None, None) for i in range(6)]
    if duplicate_frame:
        h1_p1.append((2, p1_ts[1], -39.0, 0.0, None, None))
    h2_p1 = [(i + 1, p1_ts[i], 10.0 + i, -5.0, None, None) for i in range(6)]
    a1_p1_ts = list(p1_ts)
    if conflicting_frameset_clock:
        a1_p1_ts[1] = '2023-05-27T15:30:00.500+02:00'
    # Make frame 3 missing for Away A1 and out-of-bounds (+52.5m on 100m pitch) at frame 4
    a1_p1 = [
        (1, a1_p1_ts[0], 5.0, 2.0, None, None),
        (2, a1_p1_ts[1], 5.5, 2.0, None, None),
        (3, a1_p1_ts[2], 'NaN', 'NaN', None, None),
        (4, a1_p1_ts[3], 52.5, 2.0, None, None),
        (5, a1_p1_ts[4], 6.0, 2.0, None, None),
        (6, a1_p1_ts[5], 6.5, 2.0, None, None),
    ]
    ball_p1 = [
        (1, p1_ts[0], 0.0, 0.0, 0.5, 1),
        (2, p1_ts[1], 1.0, 0.5, 1.2, 1),
        (3, p1_ts[2], 'NaN', 'NaN', 'NaN', 0),
        (4, p1_ts[3], 2.0, -1.0, 0.0, 1),
        (5, p1_ts[4], 3.0, -1.5, 0.0, 1),
        (6, p1_ts[5], 4.0, -2.0, 0.0, 1),
    ]

    p2_xml = ''
    if extra_p2_frames:
        h1_p2 = [(10 + i, p2_ts[i], -35.0 + i, 1.0, None, None) for i in range(6)]
        h2_p2 = [(10 + i, p2_ts[i], 12.0 + i, -4.0, None, None) for i in range(6)]
        a1_p2 = [(10 + i, p2_ts[i], 8.0 + i, 3.0, None, None) for i in range(6)]
        ball_p2 = [(10 + i, p2_ts[i], -1.0 + i, 0.5, 0.2 if i != 2 else 'NaN', 1) for i in range(6)]
        ball_p2[2] = (12, p2_ts[2], 'NaN', 'NaN', 'NaN', 0)
        p2_xml = (
            f'<FrameSet GameSection="secondHalf" TeamId="DFL-CLU-HOME" PersonId="DFL-OBJ-H1">{_frames(h1_p2)}</FrameSet>'
            f'<FrameSet GameSection="secondHalf" TeamId="DFL-CLU-HOME" PersonId="DFL-OBJ-H2">{_frames(h2_p2)}</FrameSet>'
            f'<FrameSet GameSection="secondHalf" TeamId="DFL-CLU-AWAY" PersonId="DFL-OBJ-A1">{_frames(a1_p2)}</FrameSet>'
            f'<FrameSet GameSection="secondHalf" TeamId="BALL" PersonId="DFL-OBJ-BALL">{_frames(ball_p2)}</FrameSet>'
        )

    ref_fs = (
        f'<FrameSet GameSection="firstHalf" TeamId="DFL-CLU-REF" PersonId="DFL-OBJ-REF1">{_frames(h1_p1)}</FrameSet>'
        if include_referee_team
        else ''
    )
    pos_xml = (
        '<?xml version="1.0" encoding="utf-8"?>\n<PutDataRequest><Positions>'
        f'<FrameSet GameSection="firstHalf" TeamId="DFL-CLU-HOME" PersonId="DFL-OBJ-H1">{_frames(h1_p1)}</FrameSet>'
        f'<FrameSet GameSection="firstHalf" TeamId="DFL-CLU-HOME" PersonId="DFL-OBJ-H2">{_frames(h2_p1)}</FrameSet>'
        f'<FrameSet GameSection="firstHalf" TeamId="DFL-CLU-AWAY" PersonId="DFL-OBJ-A1">{_frames(a1_p1)}</FrameSet>'
        f'<FrameSet GameSection="firstHalf" TeamId="BALL" PersonId="DFL-OBJ-BALL">{_frames(ball_p1)}</FrameSet>'
        f'{ref_fs}{p2_xml}'
        '</Positions></PutDataRequest>\n'
    )
    (base / f'DFL_04_03_positions_raw_observed_SYN_{match_id}.xml').write_text(pos_xml, encoding='utf-8')

    ev_xml = (
        '<?xml version="1.0" encoding="utf-8"?>\n<PutDataRequest>'
        # 1. Exact timestamp at P1 frame 1
        '<Event EventId="E1" EventTime="2023-05-27T15:30:00.040+02:00"><KickoffWhistle GameSection="firstHalf"/></Event>'
        # 2. Within 0.02s tolerance (+10ms from frame 2)
        '<Event EventId="E2" EventTime="2023-05-27T15:30:00.090+02:00"><Play GameSection="firstHalf"><Pass Successful="true"/></Play></Event>'
        # 3. Within 0.02s tolerance (-12ms from P2 frame 11)
        '<Event EventId="E3" EventTime="2023-05-27T16:30:00.068+02:00"><ShotAtGoal GameSection="secondHalf"><SavedShot/></ShotAtGoal></Event>'
        # 4. Unsynchronized (+0.50s human lag in P1 — must NOT snap)
        '<Event EventId="E4" EventTime="2023-05-27T15:30:00.700+02:00"><Foul GameSection="firstHalf"/></Event>'
        # 5. Deleted event at exact P1 frame 4
        '<Event EventId="E5" EventTime="2023-05-27T15:30:00.160+02:00"><Delete GameSection="firstHalf"/></Event>'
        # 6. Cross-period non-snap check (extra half absent -> missing_frame)
        '<Event EventId="E6" EventTime="2023-05-27T17:05:00.000+02:00"><FinalWhistle GameSection="firstHalfExtra"/></Event>'
        '</PutDataRequest>\n'
    )
    (base / f'DFL_03_02_events_raw_SYN_{match_id}.xml').write_text(ev_xml, encoding='utf-8')
    return base


def test_idsse_synthetic_full_pipeline_and_oracle_parity(tmp_path):
    path = make_synthetic_idsse_match(tmp_path, away_attr='GuestTeamId')
    m = load_match(path)

    assert m.provider == 'idsse'
    assert m.pitch_length_m == 100.0 and m.pitch_width_m == 64.0
    assert m.provenance['pitch_status'] == 'provider_documented'
    assert len(m.players) == 3  # Referee team excluded
    assert m.provenance['ignored_non_roster_framesets'] == 1
    assert (m.on_pitch == -1).all()

    # Center-origin (0, 0) -> (50.0, 32.0) on 100x64 pitch; ball Z & BallStatus preserved
    f0 = m.frame(0)
    assert f0['ball']['xy_m'] == pytest.approx([50.0, 32.0])
    assert f0['ball']['z_m'] == pytest.approx(0.5)
    assert f0['quality_flags']['ball_in_play'] is True
    assert f0['attacking_direction'] == {'home': 'unknown', 'away': 'unknown'}

    # Frame index 2 (frame N=3) has missing Away A1 & missing ball -> NaN internal, None JSON
    f2 = m.frame(2)
    assert not m.valid[2, 2] and not m.valid[2, -1]
    assert f2['ball']['xy_m'] is None and f2['ball']['z_m'] is None
    assert f2['quality_flags']['ball_in_play'] is False

    # Out-of-bounds point (+52.5 + 50 = 102.5m on 100m pitch) retained without clipping
    assert m.xy[3, 2, 0] == pytest.approx(102.5)

    # Past-only velocity: undefined at period starts (0, 6) and after missingness (2->3)
    assert not m.velocity_valid[0].any() and not m.velocity_valid[6].any()
    assert not m.velocity_valid[3, 2] and m.velocity_valid[1, 0]

    # Event alignment distinguishes exact, aligned_within_tolerance, unsynchronized, deleted, missing_frame
    statuses = [e.start.status for e in m.events]
    assert statuses == ['exact', 'aligned_within_tolerance', 'aligned_within_tolerance', 'unsynchronized', 'exact', 'missing_frame']
    assert m.events[1].start.index == 1 and abs(m.events[1].start.time_delta_s - (-0.01)) < 1e-6
    assert m.events[3].start.index is None and m.events[3].semantic_status == 'unresolved'
    assert m.events[4].semantic_status == 'unresolved' and 'deleted_source_event' in m.events[4].semantic_reasons

    # Independent oracle parity passes cleanly
    selected, golden, failures, ev_rep, raw_audit = idsse_parity_and_quality(m, path)
    assert not failures and not ev_rep['failures']
    assert len(selected) >= 10
    assert ev_rep['minimum_three_status'] == 'PASS'
    assert raw_audit['boundary_groups']['Away:P1']['out_of_bounds'] == 1


def test_idsse_prefix_invariance_and_malformed_failures(tmp_path):
    full = load_match(make_synthetic_idsse_match(tmp_path / 'full', extra_p2_frames=True))
    p1_only = load_match(make_synthetic_idsse_match(tmp_path / 'p1', extra_p2_frames=False))
    for i in range(6):
        assert full.frame(i) == p1_only.frame(i)
    np.testing.assert_array_equal(full.velocity[:6], p1_only.velocity)

    with pytest.raises(ValueError, match='duplicate'):
        load_match(make_synthetic_idsse_match(tmp_path / 'dup', duplicate_frame=True))
    with pytest.raises(ValueError, match='FrameSet'):
        load_match(make_synthetic_idsse_match(tmp_path / 'noninc', non_increasing_clock=True))
    with pytest.raises(ValueError, match='conflicting'):
        load_match(make_synthetic_idsse_match(tmp_path / 'conflict', conflicting_frameset_clock=True))
    with pytest.raises(dxml_common.DTDForbidden):
        load_match(make_synthetic_idsse_match(tmp_path / 'dtd', inject_dtd=True))


def test_idsse_oracle_detects_corruptions_and_cli_exits(tmp_path, monkeypatch):
    path = make_synthetic_idsse_match(tmp_path / 'src')
    m = load_match(path)

    bad_xy = m.xy.copy()
    bad_xy[0, 0] = np.nan
    _, _, fails, _, _ = idsse_parity_and_quality(SimpleNamespace(**(vars(m) | {'xy': bad_xy})), path)
    assert fails

    bad_ev = replace(m.events[1], start=replace(m.events[1].start, status='exact'))
    with pytest.raises(ValueError):
        replace(m, events=(m.events[0], bad_ev) + m.events[2:])
    _, _, _, ev_rep, _ = idsse_parity_and_quality(
        SimpleNamespace(**(vars(m) | {'events': (m.events[0], bad_ev) + m.events[2:]})), path
    )
    assert ev_rep['failures']

    # End-to-end validator CLI PASS on synthetic IDSSE under v2_001b basetemp
    out_json = tmp_path / 'idsse_cli.json'
    monkeypatch.setattr(sys, 'argv', ['validate', '--provider', 'idsse', '--data', str(path), '--output', str(out_json)])
    assert validator.main() == 0


def test_idsse_exact_20ms_midpoint_float_ulp_boundary(tmp_path):
    # Regression for real DFL event 18226500001357 at t=5709.5s where 5709.48 - 5709.5 = -0.020000000000436557
    p = tmp_path / 'ulp'
    p.mkdir()
    (p / 'DFL_02_01_matchinformation_SYN.xml').write_text(
        '<PutDataRequest><MatchInformation><General MatchId="M_ULP" HomeTeamId="H" GuestTeamId="A"/>'
        '<Environment PitchX="105" PitchY="68"/><Teams>'
        '<Team TeamId="H" TeamName="H"><Players><Player PersonId="P1" ShirtNumber="1"/></Players></Team>'
        '<Team TeamId="A" TeamName="A"><Players><Player PersonId="P2" ShirtNumber="2"/></Players></Team>'
        '</Teams></MatchInformation></PutDataRequest>',
        encoding='utf-8',
    )
    (p / 'DFL_04_03_positions_raw_SYN.xml').write_text(
        '<PutDataRequest><Positions>'
        '<FrameSet GameSection="firstHalf" TeamId="H" PersonId="P1">'
        '<Frame N="1" T="2023-05-27T13:30:12.600+00:00" X="0" Y="0"/></FrameSet>'
        '<FrameSet GameSection="secondHalf" TeamId="H" PersonId="P1">'
        '<Frame N="10" T="2023-05-27T15:05:22.080+00:00" X="0" Y="0"/>'
        '<Frame N="11" T="2023-05-27T15:05:22.120+00:00" X="0" Y="0"/></FrameSet>'
        '</Positions></PutDataRequest>',
        encoding='utf-8',
    )
    (p / 'DFL_03_02_events_raw_SYN.xml').write_text(
        '<PutDataRequest><Event EventId="E_MID" EventTime="2023-05-27T17:05:22.100+02:00"><Delete/></Event></PutDataRequest>',
        encoding='utf-8',
    )
    m = load_match(p)
    ev = m.events[0]
    assert ev.start.status == 'aligned_within_tolerance'
    assert ev.start.index == 1
    assert ev.semantic_status == 'unresolved' and 'deleted_source_event' in ev.semantic_reasons
    _, _, fails, ev_rep, _ = idsse_parity_and_quality(m, p)
    assert not fails and not ev_rep['failures']
    # Oracle catches semantic_status or ball_in_play tampering
    bad_sem = replace(ev, semantic_status='valid')
    _, _, _, bad_ev_rep, _ = idsse_parity_and_quality(SimpleNamespace(**(vars(m) | {'events': (bad_sem,)})), p)
    assert bad_ev_rep['failures']
    bad_bip = np.full_like(m.ball_in_play, 9)
    _, _, bad_bip_fails, _, _ = idsse_parity_and_quality(SimpleNamespace(**(vars(m) | {'ball_in_play': bad_bip})), p)
    assert bad_bip_fails
