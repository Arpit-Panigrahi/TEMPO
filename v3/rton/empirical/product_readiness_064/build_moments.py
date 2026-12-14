"""Assemble the cached P3b moments for the 064 Match Center (no RTON is recomputed).

    python -B -X utf8 -m v3.rton.empirical.product_readiness_064.build_moments

Writes one JSON per match to TEMPO_DATA_DIR/cache/p4/<match>_moments.json (never git).

Sources, all cached by earlier phases:
- the 9 evaluation matches: P3b rows (features, turnover label) from
  ``cache/p3/p3b_rows.json`` and per-teammate RTON labels from
  ``cache/p3/p3b_options_eval_<settings>_<match>.json``;
- metrica_game_1 (calibration): the 60 calibration moments labelled with the frozen settings
  (``p3b_options_p3b_calib_<settings>_<match>.json``). Their target-free t* features are
  computed here with the P3b feature code, and the outcome with the P3b outcome join.

Each moment keeps what TEMPO saw at t* (``features``, ``labels``) apart from what happened
afterwards (``after``). The server never puts ``after`` into the pre-pass payload.
"""
from __future__ import annotations

import json
from pathlib import Path
import re
import sys
from typing import Dict, List, Mapping, Optional
import xml.etree.ElementTree as ET

import numpy as np

ROOT = Path(__file__).resolve().parents[4]
for _p in (ROOT, ROOT / 'src'):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

from experiments.p3_pass_robustness import extract as E  # noqa: E402
from experiments.p3_pass_robustness.paths import cache_dir  # noqa: E402
from experiments.p3b_moments import calibrate as C  # noqa: E402
from experiments.p3b_moments import dataset as D  # noqa: E402
from experiments.p3b_moments import features as Fe  # noqa: E402
from experiments.p3b_moments import moments as M  # noqa: E402
from experiments.p3b_moments import optionrun as O  # noqa: E402
from experiments.p3b_moments import outcomes as Out  # noqa: E402
from v2.data.sources import data_dir, get_source  # noqa: E402

VERSION = 1
FEATURES = Fe.B0_FEATURES + Fe.PC_FEATURES + Fe.RTON_FEATURES


def p4_dir() -> Path:
    d = data_dir() / 'cache' / 'p4'
    d.mkdir(parents=True, exist_ok=True)
    return d


def roster_info(match_id: str, player_ids) -> Dict[str, Dict[str, str]]:
    """player_id -> {shirt, name} from the provider metadata (best effort)."""
    out: Dict[str, Dict[str, str]] = {}
    src = get_source(match_id)
    if src.provider == 'idsse':
        info = next(f for f in src.files if 'matchinformation' in f.relpath)
        root = ET.parse(data_dir() / info.relpath).getroot()
        by_person = {p.get('PersonId'): p for p in root.iter('Player')}
        for pid in player_ids:
            p = by_person.get(pid.rsplit(':', 1)[-1])
            if p is not None:
                out[pid] = {'shirt': p.get('ShirtNumber') or '', 'name': p.get('Shortname') or ''}
    elif src.provider == 'metrica_epts':
        meta = next(f for f in src.files if f.relpath.endswith('metadata.xml'))
        root = ET.parse(data_dir() / meta.relpath).getroot()
        by_id = {p.get('id'): p for p in root.iter('Player')}
        for pid in player_ids:
            p = by_id.get(pid.rsplit(':', 1)[-1])
            if p is not None:
                out[pid] = {'shirt': (p.findtext('ShirtNumber') or '').strip(), 'name': ''}
    for pid in player_ids:
        if pid not in out:
            digits = re.findall(r'\d+', pid.rsplit(':', 1)[-1])
            out[pid] = {'shirt': digits[-1] if digits else '', 'name': ''}
    return out


def team_names(match_id: str) -> Dict[str, str]:
    src = get_source(match_id)
    if src.provider == 'idsse':
        info = next(f for f in src.files if 'matchinformation' in f.relpath)
        g = ET.parse(data_dir() / info.relpath).getroot().find('.//General')
        return {'home': g.get('HomeTeamName') or 'Home', 'away': g.get('GuestTeamName') or 'Away'}
    return {'home': 'Home', 'away': 'Away'}


def periods(trk) -> List[Dict[str, object]]:
    out = []
    for p in sorted(set(int(x) for x in trk.period)):
        idx = np.flatnonzero(trk.period == p)
        out.append({'period': p, 'start_idx': int(idx[0]), 'end_idx': int(idx[-1]),
                    't0': float(trk.t[idx[0]]), 'duration_s': float(trk.t[idx[-1]] - trk.t[idx[0]])})
    return out


def directions(passes: List[Mapping[str, object]]) -> Dict[str, Dict[str, str]]:
    """period -> team -> attacking direction, by majority over that team's P2 passes."""
    votes: Dict[tuple, Dict[str, int]] = {}
    for r in passes:
        d = r.get('attack_direction')
        if d in ('left_to_right', 'right_to_left'):
            v = votes.setdefault((int(r['period']), str(r['team'])), {})
            v[d] = v.get(d, 0) + 1
    out: Dict[str, Dict[str, str]] = {}
    for (p, team), v in sorted(votes.items()):
        out.setdefault(str(p), {})[team] = max(v, key=v.get)
    return out


def pass_target(row: Mapping[str, object]) -> Optional[str]:
    """The teammate the pass went to: the receiver, else the intended receiver if a teammate.

    IDSSE fills ``intended_receiver_id`` of an incomplete pass with the opponent who won the
    ball, so a candidate counts only when it belongs to the passer's team.
    """
    for pid in (row.get('receiver_id'), row.get('intended_receiver_id')):
        if pid and str(pid).split(':')[2:3] == [str(row.get('team'))]:
            return str(pid)
    return None


def after_fields(row: Mapping[str, object], col_of, outcome: Mapping[str, object]) -> Dict[str, object]:
    target = pass_target(row)
    end = row.get('end_xy')
    return {'receiver': col_of(target) if target else None,
            'outcome': row.get('outcome'),
            'end_xy': [round(float(end[0]), 2), round(float(end[1]), 2)] if end is not None else None,
            'turnover_3s': outcome.get('turnover_3s'), 'turnover_reason': outcome.get('turnover_reason'),
            'loss_after_tstar_s': (None if outcome.get('loss_after_tstar_s') is None
                                   else round(float(outcome['loss_after_tstar_s']), 2))}


def moment_record(n, trk, per_t0, key, event_id, period, tstar, carrier, team, direction, feats, opts,
                  pass_row, outcome, lead) -> Dict[str, object]:
    col = trk.column
    labels = {str(col(mate)): o['label'] for mate, o in opts.items() if col(mate) is not None}
    return {'n': n, 'key': key, 'event_id': event_id, 'period': int(period), 'tstar_idx': int(tstar),
            'release_idx': int(tstar + lead), 'clock_s': round(float(trk.t[tstar]) - per_t0[int(period)], 3),
            'carrier': col(carrier), 'team': team, 'direction': direction,
            'features': {f: float(feats[f]) for f in FEATURES}, 'labels': labels,
            'after': after_fields(pass_row, col, outcome)}


def header(match_id: str, trk, passes, role: str) -> Dict[str, object]:
    info = roster_info(match_id, trk.player_ids)
    return {'version': VERSION, 'match_id': match_id, 'label': get_source(match_id).label,
            'provider': trk.provider, 'role': role, 'pitch': list(trk.pitch),
            'fps': round(1.0 / float(np.median(np.diff(trk.t[:500]))), 3),
            'periods': periods(trk), 'directions': directions(passes), 'teams': team_names(match_id),
            'players': [{'team': team, **info[pid]} for pid, team in zip(trk.player_ids, trk.player_team)]}


def build_eval(match_id: str, rows: List[Mapping[str, object]], sid: str) -> Dict[str, object]:
    trk, passes = E.load_tracking(match_id), E.load_passes(match_id)
    opts = json.loads((cache_dir() / f'p3b_options_eval_{sid}_{match_id}.json').read_text(encoding='utf-8'))
    by_event = {str(r['event_id']): r for r in passes}
    head = header(match_id, trk, passes, 'evaluation')
    per_t0 = {p['period']: p['t0'] for p in head['periods']}
    lead = M.frames_for(trk.t, M.DECISION_LEAD_S)
    recs = []
    for r in sorted((r for r in rows if r['match_id'] == match_id), key=lambda r: opts[r['key']]['tstar_idx']):
        o = opts[r['key']]
        event_id = r['key'].split('|', 1)[1]
        p = by_event[event_id]
        snap = Fe.snapshot(trk, o['tstar_idx'])
        labels = {m: x['label'] for m, x in o['options'].items()}
        counts = Fe.option_counts(labels, Fe.forward_mates(snap, p['passer_id'], p['attack_direction']))
        assert all(counts[k] == r[k] for k in Fe.RTON_FEATURES), r['key']  # cache consistency
        recs.append(moment_record(len(recs), trk, per_t0, r['key'], event_id, p['period'], o['tstar_idx'],
                                  p['passer_id'], p['team'], p['attack_direction'], r, o['options'], p, r, lead))
    return {**head, 'moments': recs}


def build_dev(match_id: str, sid: str) -> Dict[str, object]:
    trk, passes = E.load_tracking(match_id), E.load_passes(match_id)
    opts = json.loads((cache_dir() / f'p3b_options_p3b_calib_{sid}_{match_id}.json').read_text(encoding='utf-8'))
    detected, _, diag = M.detect_moments(trk, passes)
    ms = sorted((m for m in detected if m.key() in opts), key=lambda m: m.tstar_idx)
    assert len(ms) == len(opts) and all(opts[m.key()]['tstar_idx'] == m.tstar_idx for m in ms)
    Out.extract_events(match_id)
    y = Out.join(trk, ms, passes, Out.load_events(match_id), diag['offsets_s'])
    by_event = {str(r['event_id']): r for r in passes}
    head = header(match_id, trk, passes, 'development')
    per_t0 = {p['period']: p['t0'] for p in head['periods']}
    lead = M.frames_for(trk.t, M.DECISION_LEAD_S)
    recs, skipped = [], 0
    for m in ms:
        f, reason = D.moment_features(trk, m)
        if f is None:
            skipped += 1
            continue
        o = opts[m.key()]['options']
        snap = Fe.snapshot(trk, m.tstar_idx)
        f = {**f, **Fe.option_counts({k: v['label'] for k, v in o.items()},
                                     Fe.forward_mates(snap, m.carrier_id, m.direction))}
        recs.append(moment_record(len(recs), trk, per_t0, m.key(), m.event_id, m.period, m.tstar_idx,
                                  m.carrier_id, m.team, m.direction, f, o, by_event[m.event_id],
                                  y[m.key()], lead))
    return {**head, 'moments': recs, 'skipped_ineligible': skipped}


def main() -> int:
    sid = O.settings_id(C.load_frozen())
    rows = json.loads((cache_dir() / 'p3b_rows.json').read_text(encoding='utf-8'))
    for match_id in E.ALL_MATCHES:
        data = build_dev(match_id, sid) if match_id == E.DEV_MATCH else build_eval(match_id, rows, sid)
        path = p4_dir() / f'{match_id}_moments.json'
        path.write_text(json.dumps(data, separators=(',', ':')), encoding='utf-8')
        print(f"{match_id}: {len(data['moments'])} moments -> {path.name} ({path.stat().st_size // 1024} KB)",
              flush=True)
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
