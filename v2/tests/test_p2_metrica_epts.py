"""Metrica EPTS adapter on a synthetic Game-3-shaped fixture; never empirical evidence."""
from __future__ import annotations

import json

import numpy as np
import pytest

from v2.data import passes as P
from v2.data.providers.metrica_epts import epts_csv_fields, load_match


def _spec(start, end, channels):
    regs = ''.join(f'<SplitRegister separator=","><PlayerChannelRef playerChannelId="{c}_x"/>'
                   f'<PlayerChannelRef playerChannelId="{c}_y"/></SplitRegister>' for c in channels)
    return (f'<DataFormatSpecification endFrame="{end}" separator=":" startFrame="{start}">'
            f'<StringRegister name="frameCount"/><SplitRegister separator=";">{regs}</SplitRegister>'
            '<SplitRegister separator=","><BallChannelRef channelId="x"/><BallChannelRef channelId="y"/>'
            '</SplitRegister></DataFormatSpecification>')


def write_fixture(base, game=3):
    def param(n, v):
        return f'<ProviderParameter><Name>{n}</Name><Value>{v}</Value></ProviderParameter>'
    players = [('PH1', 'TA', 1), ('PH2', 'TA', 2), ('PH3', 'TA', 3), ('PA1', 'TB', 4)]
    pxml = ''.join(f'<Player id="{p}" teamId="{t}"><Name>Player {s}</Name><ShirtNumber>{s}</ShirtNumber></Player>'
                   for p, t, s in players)
    channels = ''.join(f'<PlayerChannel channelId="x" id="c{p}_x" playerId="{p}"/>'
                       f'<PlayerChannel channelId="y" id="c{p}_y" playerId="{p}"/>' for p, _, _ in players)
    meta = (
        '<?xml version="1.0" encoding="utf-8"?><main xmlns:tns="FIFADataTransferFormatEPTSNamespace"><Metadata>'
        '<GlobalConfig><FrameRate>25</FrameRate><ProviderGlobalParameters>'
        + param('first_half_start', 1) + param('first_half_end', 4)
        + param('second_half_start', 5) + param('second_half_end', 7)
        + param('first_extra_half_start', '') + param('first_extra_half_end', '')
        + '</ProviderGlobalParameters></GlobalConfig>'
        '<Sessions><Session id="s"><FieldSize><Width>105</Width><Height>68</Height></FieldSize>'
        '<MatchParameters><Score idLocalTeam="TA" idVisitingTeam="TB"/></MatchParameters></Session></Sessions>'
        '<Teams><Team id="TA"><ProviderTeamsParameters>' + param('attack_direction_first_half', 'right_to_left')
        + '</ProviderTeamsParameters></Team><Team id="TB"><ProviderTeamsParameters>'
        + param('attack_direction_first_half', 'left_to_right') + '</ProviderTeamsParameters></Team></Teams>'
        f'<Players>{pxml}</Players>'
        f'<Devices/><PlayerChannels>{channels}</PlayerChannels></Metadata>'
        '<DataFormatSpecifications>' + _spec(1, 5, ['cPH1', 'cPH2', 'cPA1'])
        + _spec(6, 7, ['cPH1', 'cPH3', 'cPA1']) + '</DataFormatSpecifications></main>')
    (base / f'Sample_Game_{game}_metadata.xml').write_text(meta, encoding='utf-8')
    lines = []
    for f in range(1, 8):
        p2 = '0.5,0.5' if f != 3 else 'NaN,NaN'
        lines.append(f'{f}:0.1,0.2;{p2};0.9,0.5:0.5,0.25')
    (base / f'Sample_Game_{game}_tracking.txt').write_text('\n'.join(lines) + '\n', encoding='utf-8')

    def ev(i, team, type_, subs, period, s, e, frm, to, sxy, exy):
        return {'index': i, 'team': {'name': team, 'id': team}, 'type': {'name': type_, 'id': 0},
                'subtypes': subs, 'period': period,
                'start': {'frame': s, 'time': round(s * 0.04, 2), 'x': sxy[0], 'y': sxy[1]},
                'end': {'frame': e, 'time': round(e * 0.04, 2), 'x': exy[0], 'y': exy[1]},
                'from': {'name': 'x', 'id': frm}, 'to': ({'name': 'y', 'id': to} if to else None)}
    data = [
        ev(1, 'TA', 'SET PIECE', {'name': 'KICK OFF', 'id': 35}, 1, 1, 1, 'PH1', None, (None, None), (None, None)),
        ev(2, 'TA', 'PASS', None, 1, 1, 2, 'PH1', 'PH2', (0.5, 0.5), (0.6, 0.5)),
        ev(3, 'TB', 'BALL LOST', [{'name': 'HEAD', 'id': 1}, {'name': 'INTERCEPTION', 'id': 2}], 1, 3, 4,
           'PA1', None, (0.5, 0.5), (0.4, 0.5)),
        ev(4, 'TA', 'CARRY', None, 2, 5, 6, 'PH1', None, (0.5, 0.5), (0.6, 0.5)),
        ev(5, 'TA', 'PASS', None, 2, 6, 7, 'PH3', 'PH1', (0.5, 0.5), (0.7, 0.5)),
    ]
    (base / f'Sample_Game_{game}_events.json').write_text(json.dumps({'data': data, 'metadata': {}}), encoding='utf-8')


def test_epts_tracking_follows_substitution_layout(tmp_path):
    write_fixture(tmp_path)
    m = load_match(tmp_path)
    assert m.keys == ((1, 1), (1, 2), (1, 3), (1, 4), (2, 5), (2, 6), (2, 7))
    np.testing.assert_allclose(m.timestamps, [0.04, 0.08, 0.12, 0.16, 0.2, 0.24, 0.28])
    ids = [p.source_label for p in m.players]
    assert ids == ['PH1', 'PH2', 'PH3', 'PA1'] and [p.team_id for p in m.players] == ['home'] * 3 + ['away']
    ph2, ph3 = ids.index('PH2'), ids.index('PH3')
    assert m.valid[:5, ph2].tolist() == [True, True, False, True, True] and not m.valid[5:, ph2].any()
    assert not m.valid[:5, ph3].any() and m.valid[5:, ph3].all()
    np.testing.assert_allclose(m.xy[0, 0], [10.5, 54.4])   # (0.1, 0.2) -> metres, lower-left origin
    np.testing.assert_allclose(m.xy[0, -1], [52.5, 51.0])
    assert m.directions[(1, 'home')] == 'right_to_left' and (2, 'home') not in m.directions
    assert all(e.start.status == 'exact' for e in m.events)


def test_epts_pass_candidates_reuse_metrica_rules(tmp_path):
    write_fixture(tmp_path)
    m = load_match(tmp_path)
    home = m.provenance['home_team_id']
    rows = P.build_pass_table(m, P.metrica_candidates(m, lambda ev: epts_csv_fields(ev, home)))
    assert [(r.event_id, r.outcome, r.kind) for r in rows] == [
        ('index:2', 'complete', 'kick_off'), ('index:3', 'incomplete', 'head-interception'),
        ('index:5', 'complete', 'pass')]
    first, lost, second = rows
    assert first.receiver_id == 'metrica:metrica_game_3:home:PH2' and first.sync_quality == 'exact'
    assert first.attack_direction == 'right_to_left'  # provider-declared for period 1
    assert first.start_xy_att == pytest.approx((52.5, 34.0))
    assert lost.team == 'away' and lost.attack_direction == 'left_to_right' and lost.receiver_id is None
    assert second.period == 2 and second.release_frame == 6 and second.end_frame == 7


def test_epts_rejects_frames_outside_periods(tmp_path):
    write_fixture(tmp_path)
    p = tmp_path / 'Sample_Game_3_tracking.txt'
    p.write_text(p.read_text(encoding='utf-8') + '9:0.1,0.2;0.5,0.5;0.9,0.5:0.5,0.25\n', encoding='utf-8')
    with pytest.raises(ValueError, match='outside declared periods'):
        load_match(tmp_path)
