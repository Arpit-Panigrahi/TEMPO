"""Targeted canonical-to-SkillCorner adapter contracts; no dataset retrieval."""
import json
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_upstream_adapter_identity_coordinates_missing_ball():
    script = r'''
const fs = require('fs');
const source = fs.readFileSync('app/static/replay_adapter.js', 'utf8');
const begin = source.indexOf('  const valid =');
const end = source.indexOf('  window.tempoAdapt');
eval(source.slice(begin, end) + '\nglobalThis.adapt = adapt;');
const ep = {pitch_dims:{length:105,width:68}, match_id:'m', times_sec:[90,90.04],source_frame_ids:[2250,2251],periods:[1,1],home_player_ids:['m:home:7'],away_player_ids:['m:away:7'],home_jerseys:[7],away_jerseys:[7],home_coords:[[[0,68]],[[105,0]]],away_coords:[[[40,20]],[[40,20]]],home_xy_valid:[[true],[true]],away_xy_valid:[[true],[false]],ball_coords:[[12,13],[99,99]],ball_xy_valid:[true,false]};
console.log(JSON.stringify(adapt(ep)));
'''
    result = subprocess.run(['node', '-e', script], cwd=ROOT, capture_output=True, text=True, check=True)
    data = json.loads(result.stdout)
    first, second = data['frames']
    assert first['players'][0] == {'id':'m:home:7','x':-52.5,'y':34,'detected':True}
    assert first['players'][1]['id'] == 'm:away:7'
    assert first['ball'] == {'x':-40.5,'y':-21,'detected':True}
    assert second['ball'] is None
    assert len(second['players']) == 1
    assert second['t'] == 90.04 and second['frame'] == 2251
    assert all('z' not in f.get('ball', {}) for f in [first])


def test_pinned_viewer_integrity():
    import hashlib
    folder = ROOT / 'app/static/vendor/skillcorner'
    manifest = json.loads((folder / 'PROVENANCE.json').read_text())
    assert hashlib.sha256((folder/'SkillCorner_Tracking_Viewer.html').read_bytes()).hexdigest() == manifest['original_sha256']
    assert hashlib.sha256((folder/'LICENSE').read_bytes()).hexdigest() == manifest['license_sha256']
    assert 'Permission is hereby granted' in (folder/'LICENSE').read_text()
    page = (ROOT/'app/static/replay.html').read_text(encoding='utf-8')
    assert 'function renderFrame()' in page and 'function finishLoad(frames)' in page
    assert 'TempoPitchReplay' not in page
    assert 'https://' not in page and 'http://' not in page
