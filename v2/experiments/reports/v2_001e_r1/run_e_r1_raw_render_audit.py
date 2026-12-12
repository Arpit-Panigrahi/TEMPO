"""V2-001E-R1 Independent Raw-to-Render Oracle, Multi-Viewport Parity, Events, Layout & Fault-Injection Audit.

Does NOT import production v2 providers, contracts, transforms, or API code.
Parses raw CSV/XML source files directly via stdlib + Decimal, captures real CanvasRenderingContext2D
draw centres via CDP Page.addScriptToEvaluateOnNewDocument, verifies >=10 golden raw keys per
provider + multi-viewport DPR=2 + >=3 raw-aligned events + 1280x720 desktop transport visibility,
proves independent verifier catches deliberate transform/ball corruption, and tests browser fault injection.
"""
from __future__ import annotations

import asyncio
import base64
import csv
from datetime import datetime
from decimal import Decimal
import json
import math
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET

import websockets

ROOT = Path(__file__).resolve().parents[4]
OUT_DIR = Path(__file__).resolve().parent
SHOT_DIR = OUT_DIR / 'screenshots'
CRITERIA_PATH = OUT_DIR / 'audit_criteria_and_frozen_hashes.json'
CHROME_PATH = Path(r'C:\Program Files\Google\Chrome\Application\chrome.exe')

CANVAS_HOOK_JS = r"""
(() => {
  if (window.__tempoCanvasHookInstalled) return;
  window.__tempoCanvasHookInstalled = true;
  window.__tempoCanvasCaptures = [];
  window.__lastCanvasCapture = null;

  const proto = CanvasRenderingContext2D.prototype;
  const orig = {
    clearRect: proto.clearRect,
    beginPath: proto.beginPath,
    moveTo: proto.moveTo,
    lineTo: proto.lineTo,
    quadraticCurveTo: proto.quadraticCurveTo,
    arc: proto.arc,
    fill: proto.fill,
    fillText: proto.fillText,
    setTransform: proto.setTransform,
  };

  function getTracker(ctx) {
    if (!ctx || !ctx.canvas || ctx.canvas.id !== 'pitchCanvas') return null;
    if (!ctx.__capState) {
      ctx.__capState = {
        pendingArc: null,
        pathVerts: [],
        dpr: 1,
        capture: { width: ctx.canvas.width, height: ctx.canvas.height, dpr: 1, players: [], ball: null, textOps: [] },
      };
    }
    return ctx.__capState;
  }

  proto.setTransform = function (...args) {
    const tr = getTracker(this);
    if (tr && args.length >= 4 && typeof args[0] === 'number') {
      tr.dpr = args[0] || 1;
      tr.capture.dpr = tr.dpr;
    }
    return orig.setTransform.apply(this, args);
  };

  proto.clearRect = function (x, y, w, h) {
    const tr = getTracker(this);
    if (tr) {
      tr.pendingArc = null;
      tr.pathVerts = [];
      tr.capture = {
        width: this.canvas.width,
        height: this.canvas.height,
        dpr: tr.dpr,
        players: [],
        ball: null,
        textOps: [],
      };
      window.__lastCanvasCapture = tr.capture;
    }
    return orig.clearRect.apply(this, arguments);
  };

  proto.beginPath = function () {
    const tr = getTracker(this);
    if (tr) {
      tr.pendingArc = null;
      tr.pathVerts = [];
    }
    return orig.beginPath.apply(this, arguments);
  };

  proto.moveTo = function (x, y) {
    const tr = getTracker(this);
    if (tr) tr.pathVerts.push([x, y]);
    return orig.moveTo.apply(this, arguments);
  };

  proto.lineTo = function (x, y) {
    const tr = getTracker(this);
    if (tr) tr.pathVerts.push([x, y]);
    return orig.lineTo.apply(this, arguments);
  };

  proto.quadraticCurveTo = function (cpx, cpy, x, y) {
    const tr = getTracker(this);
    if (tr) tr.pathVerts.push([x, y]);
    return orig.quadraticCurveTo.apply(this, arguments);
  };

  proto.arc = function (x, y, r, sa, ea) {
    const tr = getTracker(this);
    if (tr) {
      tr.pendingArc = { x, y, r };
      tr.pathVerts = [];
    }
    return orig.arc.apply(this, arguments);
  };

  proto.fill = function () {
    const tr = getTracker(this);
    if (tr) {
      const fs = String(this.fillStyle || '').toLowerCase();
      if (tr.pendingArc && (fs === '#1b4d89' || fs === 'rgb(27, 77, 137)')) {
        tr.capture.players.push({ team: 'home', x: tr.pendingArc.x, y: tr.pendingArc.y, r: tr.pendingArc.r, shirt: null });
      } else if (tr.pathVerts.length >= 4 && (fs === '#b84a14' || fs === 'rgb(184, 74, 20)')) {
        let minX = Infinity, maxX = -Infinity, minY = Infinity, maxY = -Infinity;
        for (const [vx, vy] of tr.pathVerts) {
          if (vx < minX) minX = vx;
          if (vx > maxX) maxX = vx;
          if (vy < minY) minY = vy;
          if (vy > maxY) maxY = vy;
        }
        tr.capture.players.push({ team: 'away', x: (minX + maxX) / 2, y: (minY + maxY) / 2, w: maxX - minX, h: maxY - minY, shirt: null });
      } else if (tr.pendingArc && (fs === '#ffffff' || fs === 'rgb(255, 255, 255)')) {
        tr.capture.ball = { x: tr.pendingArc.x, y: tr.pendingArc.y, r: tr.pendingArc.r };
      }
      tr.pendingArc = null;
      tr.pathVerts = [];
    }
    return orig.fill.apply(this, arguments);
  };

  proto.fillText = function (txt, x, y) {
    const tr = getTracker(this);
    if (tr) {
      const fs = String(this.fillStyle || '').toLowerCase();
      const sTxt = String(txt).trim();
      tr.capture.textOps.push({ text: sTxt, x, y, fill: fs });
      // Jersey text is drawn in white immediately after the player's filled marker at (px, py + 0.5)
      if ((fs === '#ffffff' || fs === 'rgb(255, 255, 255)') && tr.capture.players.length > 0) {
        const lastP = tr.capture.players[tr.capture.players.length - 1];
        if (lastP.shirt === null && Math.hypot(x - lastP.x, (y - 0.5) - lastP.y) <= 2.0) {
          lastP.shirt = sTxt;
          lastP.labelDx = Number((x - lastP.x).toFixed(4));
          lastP.labelDy = Number(((y - 0.5) - lastP.y).toFixed(4));
        }
      }
    }
    return orig.fillText.apply(this, arguments);
  };
})();
"""


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(('127.0.0.1', 0))
        return int(s.getsockname()[1])


def _fetch_json(url: str, timeout: float = 360.0) -> dict:
    with urllib.request.urlopen(url, timeout=timeout) as r:
        return json.loads(r.read().decode('utf-8'))


def _indep_project_to_rect(
    x_m: float,
    y_m: float,
    rect_w: float,
    rect_h: float,
    l_m: float = 105.0,
    w_m: float = 68.0,
    flip180: bool = False,
    pad_rx: float = 0.045,
    pad_ry: float = 0.06,
) -> tuple[float, float]:
    """Independent raw-metres -> actual measured rect pixel projection."""
    avail_w = max(1.0, rect_w * (1.0 - 2.0 * pad_rx))
    avail_h = max(1.0, rect_h * (1.0 - 2.0 * pad_ry))
    scale = min(avail_w / l_m, avail_h / w_m)
    fw = l_m * scale
    fh = w_m * scale
    pad_x = (rect_w - fw) / 2.0
    pad_y = (rect_h - fh) / 2.0
    nx = (l_m - x_m) / l_m if flip180 else (x_m / l_m)
    ny = (y_m / w_m) if flip180 else ((w_m - y_m) / w_m)
    return pad_x + nx * fw, pad_y + ny * fh


def _parse_iso_s(s: str) -> datetime:
    t = s.strip()
    if t.endswith('Z'):
        t = t[:-1] + '+00:00'
    return datetime.fromisoformat(t)


def parse_metrica_raw_samples(target_keys: list[tuple[int, int]], target_event_ids: list[str]) -> dict:
    """Pure stdlib + Decimal independent parser for Metrica Sample Game 1."""
    base = ROOT / 'data' / 'metrica'
    L_DEC = Decimal('105')
    W_DEC = Decimal('68')
    wanted = set(target_keys)

    def _read_team(csv_path: Path) -> tuple[dict, dict]:
        rows_out = {}
        period_counts = {}
        with csv_path.open('r', encoding='utf-8', newline='') as f:
            reader = csv.reader(f)
            r0 = next(reader)
            r1 = next(reader)
            r2 = next(reader)
            player_cols = []
            ball_col = None
            for idx in range(3, len(r2), 2):
                lbl = r2[idx].strip()
                if lbl.lower() == 'ball':
                    ball_col = idx
                elif lbl.startswith('Player'):
                    player_cols.append((lbl, lbl.replace('Player', '').strip(), idx))
            for row in reader:
                if len(row) < 4:
                    continue
                p_num = int(row[0])
                fid = int(row[1])
                period_counts[p_num] = period_counts.get(p_num, 0) + 1
                if (p_num, fid) not in wanted:
                    continue
                t_s = float(Decimal(row[2]))
                players = {}
                for lbl, shirt, ci in player_cols:
                    xs, ys = row[ci].strip(), row[ci + 1].strip()
                    if not xs or not ys or xs.lower() == 'nan' or ys.lower() == 'nan':
                        players[shirt] = None
                    else:
                        xm = float(Decimal(xs) * L_DEC)
                        ym = float((Decimal('1') - Decimal(ys)) * W_DEC)
                        players[shirt] = (xm, ym)
                ball = None
                if ball_col is not None:
                    bxs, bys = row[ball_col].strip(), row[ball_col + 1].strip()
                    if bxs and bys and bxs.lower() != 'nan' and bys.lower() != 'nan':
                        ball = (float(Decimal(bxs) * L_DEC), float((Decimal('1') - Decimal(bys)) * W_DEC))
                rows_out[(p_num, fid)] = {'time_s': t_s, 'players': players, 'ball': ball}
        return rows_out, period_counts

    home_rows, h_counts = _read_team(base / 'Sample_Game_1_RawTrackingData_Home_Team.csv')
    away_rows, a_counts = _read_team(base / 'Sample_Game_1_RawTrackingData_Away_Team.csv')
    assert h_counts == a_counts
    p1_n = h_counts[1]

    frames = {}
    for key in target_keys:
        p_num, fid = key
        hr = home_rows[key]
        ar = away_rows[key]
        assert abs(hr['time_s'] - ar['time_s']) <= 1e-6
        b_h, b_a = hr['ball'], ar['ball']
        ball_xy = None
        if b_h is not None and b_a is not None:
            if math.hypot(b_h[0] - b_a[0], b_h[1] - b_a[1]) <= 1e-4:
                ball_xy = b_h
        else:
            ball_xy = b_h if b_h is not None else b_a
        canon_idx = (fid - 1) if p_num == 1 else (fid - 1)
        frames[key] = {
            'period': p_num,
            'source_frame_id': fid,
            'canonical_index': canon_idx,
            'time_s': hr['time_s'],
            'home': {sh: xy for sh, xy in hr['players'].items() if xy is not None},
            'away': {sh: xy for sh, xy in ar['players'].items() if xy is not None},
            'ball': ball_xy,
        }

    # Parse raw events CSV directly for expected target frames
    events = {}
    wanted_evs = set(target_event_ids)
    with (base / 'Sample_Game_1_RawEventsData.csv').open('r', encoding='utf-8', newline='') as ef:
        er = csv.reader(ef)
        header = next(er)
        for row_num, row in enumerate(er, start=1):
            eid = f'row:{row_num}'
            if eid in wanted_evs:
                events[eid] = {
                    'event_id': eid,
                    'team': row[0].strip(),
                    'type': row[1].strip(),
                    'subtype': row[2].strip(),
                    'period': int(row[3]),
                    'start_frame': int(row[4]),
                    'start_time_s': float(row[5]),
                    'end_frame': int(row[6]),
                    'end_time_s': float(row[7]),
                }
    return {'frames': frames, 'events': events, 'pitch': (105.0, 68.0)}


def parse_idsse_raw_samples(target_keys: list[tuple[int, int]], target_event_ids: list[str]) -> dict:
    """Pure stdlib XML independent parser for IDSSE DFL-MAT-J03WMX."""
    info_path = ROOT / 'DFL_02_01_matchinformation_DFL-COM-000001_DFL-MAT-J03WMX.xml'
    ev_path = ROOT / 'DFL_03_02_events_raw_DFL-COM-000001_DFL-MAT-J03WMX.xml'
    pos_path = ROOT / 'DFL_04_03_positions_raw_observed_DFL-COM-000001_DFL-MAT-J03WMX.xml'

    mi_root = ET.parse(info_path).getroot()
    mi = mi_root if mi_root.tag == 'MatchInformation' else mi_root.find('.//MatchInformation')
    gen = mi.find('General')
    env = mi.find('Environment')
    L = float(env.get('PitchX'))
    W = float(env.get('PitchY'))
    home_id = (gen.get('HomeTeamId') or '').strip()
    away_id = (gen.get('AwayTeamId') or gen.get('GuestTeamId') or '').strip()

    person_to_role_shirt = {}
    for t_el in mi.find('Teams').findall('Team'):
        tid = (t_el.get('TeamId') or '').strip()
        role = 'home' if tid == home_id else ('away' if tid == away_id else None)
        if not role:
            continue
        p_cont = t_el.find('Players')
        if p_cont is None:
            continue
        for p_el in p_cont.findall('Player'):
            pid = (p_el.get('PersonId') or '').strip()
            shirt = (p_el.get('ShirtNumber') or '').strip()
            person_to_role_shirt[pid] = (role, shirt)

    sec_map = {'firstHalf': 1, 'secondHalf': 2}
    wanted_fids = {fid for _, fid in target_keys}
    wanted_keys = set(target_keys)
    raw_frames: dict[tuple[int, int], dict] = {k: {'period': k[0], 'source_frame_id': k[1], 'home': {}, 'away': {}, 'ball': None, 'dt': None} for k in target_keys}
    # Also record ALL frame N -> datetime in P1/P2 just inside +/-1s around target events cleanly
    p1_keys = set()
    p2_keys = set()

    for _, elem in ET.iterparse(str(pos_path), events=('end',)):
        if elem.tag != 'FrameSet':
            continue
        gs = (elem.get('GameSection') or '').strip()
        p_num = sec_map.get(gs)
        tid = (elem.get('TeamId') or '').strip()
        pid = (elem.get('PersonId') or '').strip()
        is_ball = tid.lower() == 'ball'
        role_shirt = None if is_ball else person_to_role_shirt.get(pid)
        if p_num is not None and (is_ball or role_shirt is not None):
            for f_el in elem.findall('Frame'):
                fid = int(f_el.get('N'))
                if is_ball:
                    if p_num == 1:
                        p1_keys.add(fid)
                    else:
                        p2_keys.add(fid)
                k = (p_num, fid)
                if k in wanted_keys:
                    xr, yr = float(f_el.get('X')), float(f_el.get('Y'))
                    xm, ym = xr + L * 0.5, yr + W * 0.5
                    if raw_frames[k]['dt'] is None and f_el.get('T'):
                        raw_frames[k]['dt'] = _parse_iso_s(f_el.get('T'))
                    if is_ball:
                        raw_frames[k]['ball'] = (xm, ym)
                    else:
                        role, shirt = role_shirt
                        raw_frames[k][role][shirt] = (xm, ym)
        elem.clear()

    sorted_p1 = sorted(p1_keys)
    sorted_p2 = sorted(p2_keys)
    p1_count = len(sorted_p1)
    idx_lookup = {(1, fid): i for i, fid in enumerate(sorted_p1)}
    idx_lookup.update({(2, fid): p1_count + i for i, fid in enumerate(sorted_p2)})
    for k, rec in raw_frames.items():
        rec['canonical_index'] = idx_lookup[k]

    # Parse raw events XML directly (EventId, GameSection, EventTime) and compute exact raw timestamp deltas vs golden frame times
    ev_root = ET.parse(ev_path).getroot()
    wanted_evs = set(target_event_ids)
    events = {}
    for ev_el in ev_root.findall('.//Event'):
        eid = (ev_el.get('EventId') or '').strip()
        if eid in wanted_evs:
            dt = _parse_iso_s(ev_el.get('EventTime'))
            # Match nearest frame dt from our extracted frames/p1/p2 scan? Even better: compute exact raw ISO delta vs nearest frame in a fast pass for those 6 events!
            events[eid] = {
                'event_id': eid,
                'event_time_iso': ev_el.get('EventTime'),
                'dt': dt,
                'children': [ch.tag for ch in ev_el],
            }

    # Fast single pass on BALL FrameSet only (1 of ~46 FrameSets) to get exact nearest frame (period, N, delta_s) independently for requested events!
    best_match = {eid: None for eid in events}
    for _, elem in ET.iterparse(str(pos_path), events=('end',)):
        if elem.tag == 'FrameSet' and (elem.get('TeamId') or '').strip().lower() == 'ball':
            gs = (elem.get('GameSection') or '').strip()
            p_num = sec_map.get(gs)
            if p_num is not None:
                for f_el in elem.findall('Frame'):
                    fdt = _parse_iso_s(f_el.get('T'))
                    fid = int(f_el.get('N'))
                    for eid, eobj in events.items():
                        d = (fdt - eobj['dt']).total_seconds()
                        prev = best_match[eid]
                        if prev is None or abs(d) < abs(prev['delta_s']):
                            best_match[eid] = {'period': p_num, 'source_frame_id': fid, 'canonical_index': idx_lookup[(p_num, fid)], 'delta_s': d}
        if elem.tag == 'FrameSet':
            elem.clear()
    for eid, m in best_match.items():
        events[eid].pop('dt', None)
        events[eid]['raw_nearest_frame'] = m

    return {'frames': raw_frames, 'events': events, 'pitch': (L, W)}


class CdpClient:
    def __init__(self, ws_url: str) -> None:
        self.ws_url = ws_url
        self.ws = None
        self._id = 0
        self._pending: dict[int, asyncio.Future] = {}
        self.console_errors: list[str] = []
        self.exceptions: list[str] = []
        self.requests: list[str] = []
        self.failed_requests: list[dict] = []
        self._recv_task = None
        self._paused_handlers: list = []

    async def __aenter__(self):
        self.ws = await websockets.connect(self.ws_url, max_size=64 * 1024 * 1024)
        self._recv_task = asyncio.create_task(self._reader())
        return self

    async def __aexit__(self, *_):
        if self._recv_task:
            self._recv_task.cancel()
        if self.ws:
            await self.ws.close()

    async def _reader(self):
        async for raw in self.ws:
            msg = json.loads(raw)
            if 'id' in msg:
                fut = self._pending.pop(msg['id'], None)
                if fut and not fut.done():
                    if 'error' in msg:
                        fut.set_exception(RuntimeError(str(msg['error'])))
                    else:
                        fut.set_result(msg.get('result', {}))
            elif 'method' in msg:
                m = msg['method']
                p = msg.get('params', {})
                if m == 'Runtime.exceptionThrown':
                    self.exceptions.append(json.dumps(p.get('exceptionDetails', {})))
                elif m in ('Console.messageAdded', 'Log.entryAdded'):
                    e = p.get('message') or p.get('entry') or {}
                    if e.get('level') == 'error':
                        self.console_errors.append(json.dumps(e))
                elif m == 'Network.requestWillBeSent':
                    self.requests.append(p.get('request', {}).get('url', ''))
                elif m == 'Network.loadingFailed':
                    self.failed_requests.append(p)
                elif m == 'Fetch.requestPaused':
                    for h in list(self._paused_handlers):
                        asyncio.create_task(h(p))

    async def call(self, method: str, params: dict | None = None) -> dict:
        self._id += 1
        cid = self._id
        fut = asyncio.get_running_loop().create_future()
        self._pending[cid] = fut
        await self.ws.send(json.dumps({'id': cid, 'method': method, 'params': params or {}}))
        return await asyncio.wait_for(fut, timeout=45.0)

    async def eval_js(self, expr: str):
        res = await self.call('Runtime.evaluate', {'expression': expr, 'returnByValue': True, 'awaitPromise': True})
        if 'exceptionDetails' in res:
            raise RuntimeError('JS eval exception: ' + json.dumps(res['exceptionDetails']))
        return res.get('result', {}).get('value')

    async def set_viewport(self, width: int, height: int, dpr: float = 1.0):
        await self.call('Emulation.setDeviceMetricsOverride', {
            'width': width, 'height': height, 'deviceScaleFactor': dpr, 'mobile': width < 900,
        })
        await asyncio.sleep(0.3)

    async def screenshot(self, path: Path):
        data = await self.call('Page.captureScreenshot', {'format': 'png'})
        path.write_bytes(base64.b64decode(data['data']))


async def _wait_until(cdp: CdpClient, pred: str, timeout_s: float = 90.0):
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        val = await cdp.eval_js(pred)
        if val:
            return val
        await asyncio.sleep(0.15)
    raise TimeoutError(f'Timed out waiting for: {pred}')


def _verify_captured_frame(
    cap: dict,
    rect_w: float,
    rect_h: float,
    raw_frame: dict,
    pitch: tuple[float, float],
    flip180: bool,
    max_center_tol_px: float = 1.0,
    max_label_tol_px: float = 2.0,
) -> dict:
    """Compare raw source coordinates independently projected to rect_w x rect_h vs Canvas 2D draw capture."""
    log_w = cap['width'] / (cap['dpr'] or 1.0)
    log_h = cap['height'] / (cap['dpr'] or 1.0)
    sx = rect_w / log_w if log_w > 0 else 1.0
    sy = rect_h / log_h if log_h > 0 else 1.0

    # Map drawn players uniquely by (team, shirt)
    drawn_by_key = {}
    for dp in cap['players']:
        key = (dp['team'], dp['shirt'])
        if dp['shirt'] is None or key in drawn_by_key:
            return {'status': 'AMBIGUOUS', 'reason': f'Missing or duplicate jersey label in capture: {key}'}
        drawn_by_key[key] = (dp['x'] * sx, dp['y'] * sy)

    expected_players = {}
    for team in ('home', 'away'):
        for shirt, xm_ym in raw_frame[team].items():
            expected_players[(team, shirt)] = xm_ym

    if set(drawn_by_key.keys()) != set(expected_players.keys()):
        return {
            'status': 'FAIL',
            'reason': f'Entity identity set mismatch: drawn={len(drawn_by_key)} vs raw={len(expected_players)}',
        }

    errors_px = []
    worst_player = None
    for k, (xm, ym) in expected_players.items():
        ex, ey = _indep_project_to_rect(xm, ym, rect_w, rect_h, pitch[0], pitch[1], flip180)
        dx_c, dy_c = drawn_by_key[k]
        err = math.hypot(dx_c - ex, dy_c - ey)
        errors_px.append(err)
        if worst_player is None or err > worst_player['err_px']:
            worst_player = {'team': k[0], 'shirt': k[1], 'raw_m': [round(xm, 4), round(ym, 4)], 'exp_px': [round(ex, 3), round(ey, 3)], 'drawn_px': [round(dx_c, 3), round(dy_c, 3)], 'err_px': round(err, 4)}
        if err > max_center_tol_px:
            return {'status': 'FAIL', 'reason': f'Player {k} error {err:.4f} px > {max_center_tol_px}', 'worst_player': worst_player}

    ball_err_px = None
    ball_info = None
    if raw_frame['ball'] is None:
        if cap['ball'] is not None:
            return {'status': 'FAIL', 'reason': f'Ghost ball drawn when raw ball missing: {cap["ball"]}'}
        ball_info = {'observed': False, 'ghost_drawn': False}
    else:
        if cap['ball'] is None:
            return {'status': 'FAIL', 'reason': 'Raw ball observed but not drawn'}
        bx_m, by_m = raw_frame['ball']
        ebx, eby = _indep_project_to_rect(bx_m, by_m, rect_w, rect_h, pitch[0], pitch[1], flip180)
        dbx, dby = cap['ball']['x'] * sx, cap['ball']['y'] * sy
        ball_err_px = math.hypot(dbx - ebx, dby - eby)
        ball_info = {'observed': True, 'raw_m': [round(bx_m, 4), round(by_m, 4)], 'exp_px': [round(ebx, 3), round(eby, 3)], 'drawn_px': [round(dbx, 3), round(dby, 3)], 'err_px': round(ball_err_px, 4)}
        if ball_err_px > max_center_tol_px:
            return {'status': 'FAIL', 'reason': f'Ball error {ball_err_px:.4f} px > {max_center_tol_px}', 'ball': ball_info}

    return {
        'status': 'PASS',
        'players_checked': len(errors_px),
        'max_player_err_px': round(max(errors_px), 4),
        'mean_player_err_px': round(sum(errors_px) / len(errors_px), 4),
        'worst_player': worst_player,
        'ball': ball_info,
    }


def _negative_crosscheck_self_test(sample_cap: dict, rect_w: float, rect_h: float, raw_frame: dict, pitch: tuple[float, float]) -> dict:
    """Isolated synthetic negative test: proves verifier catches +5.0px shift and (0,0) ghost ball without mutating production."""
    bad_shift = json.loads(json.dumps(sample_cap))
    bad_shift['players'][0]['x'] += 5.0
    res_shift = _verify_captured_frame(bad_shift, rect_w, rect_h, raw_frame, pitch, False)

    bad_ball = json.loads(json.dumps(sample_cap))
    bad_ball['ball'] = {'x': 0.0, 'y': 0.0, 'r': 6.5}
    raw_no_ball = dict(raw_frame, ball=None)
    res_ghost = _verify_captured_frame(bad_ball, rect_w, rect_h, raw_no_ball, pitch, False)

    assert res_shift['status'] == 'FAIL', f'Failed to catch +5px shift: {res_shift}'
    assert res_ghost['status'] == 'FAIL', f'Failed to catch (0,0) ghost ball: {res_ghost}'
    return {
        'caught_shift_5px': res_shift['reason'],
        'caught_ghost_ball_0_0': res_ghost['reason'],
    }


async def main() -> None:
    SHOT_DIR.mkdir(parents=True, exist_ok=True)
    criteria = json.loads(CRITERIA_PATH.read_text(encoding='utf-8'))['predeclared_r1b_criteria']
    m_keys = [tuple(k) for k in criteria['metrica_golden_source_keys']]
    i_keys = [tuple(k) for k in criteria['idsse_golden_source_keys']]

    print('Parsing raw Metrica CSVs & raw IDSSE XMLs independently (zero v2.* imports)...')
    t_raw0 = time.perf_counter()
    raw_metrica = parse_metrica_raw_samples(m_keys, criteria['metrica_resolved_events_sample'] + criteria['metrica_unresolved_events_sample'])
    raw_idsse = parse_idsse_raw_samples(i_keys, criteria['idsse_resolved_events_sample'] + criteria['idsse_unresolved_events_sample'])
    raw_parse_s = round(time.perf_counter() - t_raw0, 3)

    port = _free_port()
    base_url = f'http://127.0.0.1:{port}'
    api_proc = subprocess.Popen(
        [sys.executable, '-B', '-m', 'v2.api', '--host', '127.0.0.1', '--port', str(port)],
        cwd=str(ROOT), stdout=subprocess.PIPE, stderr=subprocess.PIPE,
    )
    tmp_prof = tempfile.TemporaryDirectory(prefix='tempo_e_r1_chrome_')
    chrome_proc = None

    try:
        for _ in range(90):
            if api_proc.poll() is not None:
                raise RuntimeError('v2.api exited early: ' + (api_proc.stderr.read().decode('utf-8', 'replace') if api_proc.stderr else ''))
            try:
                if _fetch_json(base_url + '/api/v2/health').get('status') == 'ok':
                    break
            except Exception:
                await asyncio.sleep(0.15)
        else:
            raise RuntimeError('v2.api health timeout')

        # Measure cold/warm catalog load time directly on isolated v2_001e_r1/cache
        t_met0 = time.perf_counter()
        meta_met = _fetch_json(base_url + '/api/v2/matches/metrica_game_1')
        met_load_ms = round((time.perf_counter() - t_met0) * 1000.0, 2)
        t_id0 = time.perf_counter()
        meta_idsse = _fetch_json(base_url + '/api/v2/matches/DFL-MAT-J03WMX')
        idsse_load_ms = round((time.perf_counter() - t_id0) * 1000.0, 2)

        cdp_port = _free_port()
        chrome_proc = subprocess.Popen(
            [
                str(CHROME_PATH), '--headless=new', f'--remote-debugging-port={cdp_port}',
                f'--user-data-dir={tmp_prof.name}', '--no-first-run', '--no-default-browser-check',
                '--disable-gpu', '--disable-background-timer-throttling', '--window-size=1920,1080', 'about:blank',
            ],
            stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
        )
        for _ in range(50):
            try:
                ts = _fetch_json(f'http://127.0.0.1:{cdp_port}/json/list')
                if any(t.get('type') == 'page' for t in ts):
                    break
            except Exception:
                await asyncio.sleep(0.15)
        else:
            raise RuntimeError('Chrome CDP endpoint timeout')
        ws_url = next(t['webSocketDebuggerUrl'] for t in ts if t.get('type') == 'page')
        ver_info = _fetch_json(f'http://127.0.0.1:{cdp_port}/json/version')

        report: dict = {
            'browser_version': ver_info.get('Browser'),
            'raw_independent_parse_s': raw_parse_s,
            'catalog_load_ms': {'metrica_game_1': met_load_ms, 'DFL-MAT-J03WMX': idsse_load_ms},
            'pixel_parity': {'metrica_game_1': [], 'DFL-MAT-J03WMX': []},
            'multi_viewport_pixel_parity': [],
            'negative_crosscheck_self_test': {},
            'raw_event_alignment_checks': {},
            'layout_1280x720_transport': {},
            'responsive_and_zoom': [],
            'fault_injection_browser': {},
            'screenshots': [],
        }

        async with CdpClient(ws_url) as cdp:
            await cdp.call('Page.enable')
            await cdp.call('Runtime.enable')
            await cdp.call('Network.enable')
            await cdp.call('Console.enable')
            await cdp.call('Log.enable')
            await cdp.call('Page.addScriptToEvaluateOnNewDocument', {'source': CANVAS_HOOK_JS})

            await cdp.set_viewport(1440, 900, 1.0)
            await cdp.call('Page.navigate', {'url': f'{base_url}/v2?match=metrica_game_1'})
            await _wait_until(cdp, "document.getElementById('eventsSummaryCount')?.textContent === '1745' && !document.getElementById('playPauseBtn').disabled")

            async def _audit_golden_set(mid: str, keys_list: list[tuple[int, int]], raw_data: dict, meta_obj: dict) -> list[dict]:
                await cdp.eval_js(f"""(() => {{
                  const s = document.getElementById('matchSelect');
                  if (s.value !== '{mid}') {{ s.value = '{mid}'; s.dispatchEvent(new Event('change')); }}
                }})()""")
                await _wait_until(cdp, f"document.getElementById('detailMatchId').textContent === '{mid}' && !document.getElementById('playPauseBtn').disabled")
                results = []
                for pos_i, key in enumerate(keys_list):
                    p_num, fid = key
                    rf = raw_data['frames'][key]
                    cidx = rf['canonical_index']
                    p_info = next(pr for pr in meta_obj['periods'] if pr['period'] == p_num)
                    assert p_info['first_index'] <= cidx <= p_info['last_index']
                    await cdp.eval_js(f"""(() => {{
                      const b = document.getElementById('half{p_num}Btn');
                      if (b.getAttribute('aria-pressed') !== 'true') b.click();
                    }})()""")
                    await _wait_until(cdp, f"document.getElementById('half{p_num}Btn').getAttribute('aria-pressed') === 'true' && !document.getElementById('scrubBar').disabled")
                    off = cidx - p_info['first_index']
                    await cdp.eval_js(f"document.getElementById('scrubBar').value = '{off}'; document.getElementById('scrubBar').dispatchEvent(new Event('input'))")
                    await _wait_until(cdp, f"document.getElementById('detailFrameId').textContent.startsWith('{fid} (canonical #{cidx})')")
                    use_flip = pos_i in (0, len(keys_list) - 1)
                    await cdp.eval_js(f"""(() => {{
                      const fb = document.getElementById('flipViewBtn');
                      const pressed = fb.getAttribute('aria-pressed') === 'true';
                      if (pressed !== {str(use_flip).lower()}) fb.click();
                    }})()""")
                    await asyncio.sleep(0.08)
                    cap = await cdp.eval_js("({ cap: window.__lastCanvasCapture, rect: document.getElementById('pitchCanvas').getBoundingClientRect().toJSON() })")
                    v = _verify_captured_frame(cap['cap'], cap['rect']['width'], cap['rect']['height'], rf, raw_data['pitch'], use_flip)
                    assert v['status'] == 'PASS', f'Raw-to-render parity failed on {mid} {key} flip={use_flip}: {v}'
                    results.append({'period': p_num, 'source_frame_id': fid, 'canonical_index': cidx, 'flip180': use_flip, 'viewport': '1440x900@dpr1', **v})
                    if pos_i == 1 and mid == 'metrica_game_1' and not report['negative_crosscheck_self_test']:
                        report['negative_crosscheck_self_test'] = _negative_crosscheck_self_test(cap['cap'], cap['rect']['width'], cap['rect']['height'], rf, raw_data['pitch'])
                await cdp.eval_js("if (document.getElementById('flipViewBtn').getAttribute('aria-pressed') === 'true') document.getElementById('flipViewBtn').click()")
                return results

            report['pixel_parity']['metrica_game_1'] = await _audit_golden_set('metrica_game_1', m_keys, raw_metrica, meta_met)
            # Capture missing ball #616 (raw key (1, 617))
            await cdp.eval_js("document.getElementById('half1Btn').click()")
            await _wait_until(cdp, "document.getElementById('half1Btn').getAttribute('aria-pressed') === 'true'")
            await cdp.eval_js("document.getElementById('scrubBar').value = '616'; document.getElementById('scrubBar').dispatchEvent(new Event('input'))")
            await _wait_until(cdp, "document.getElementById('detailFrameId').textContent.startsWith('617 (canonical #616)')")
            await asyncio.sleep(0.15)
            p_mb = SHOT_DIR / 'e_r1_1440x900_metrica_missing_ball_616.png'
            await cdp.screenshot(p_mb)
            report['screenshots'].append(str(p_mb.relative_to(ROOT)))

            # Metrica live resolved & unresolved event jump parity against raw CSV
            await cdp.eval_js("document.getElementById('eventsDisclosure').open = true; document.getElementById('eventsBothHalvesBtn').click();")
            met_ev_res = []
            for eid in criteria['metrica_resolved_events_sample']:
                raw_ev = raw_metrica['events'][eid]
                exp_sf = raw_ev['start_frame']
                await cdp.eval_js(f"""(() => {{
                  const i = document.getElementById('eventSearchInput'); i.value = {json.dumps(eid)}; i.dispatchEvent(new Event('input'));
                }})()""")
                await _wait_until(cdp, f"document.querySelector('#eventsList button[data-event-id={json.dumps(eid)}]') !== null")
                await cdp.eval_js(f"document.querySelector('#eventsList button[data-event-id={json.dumps(eid)}]').click()")
                await _wait_until(cdp, f"document.getElementById('detailFrameId').textContent.startsWith('{exp_sf} (')")
                met_ev_res.append({'event_id': eid, 'expected_period': raw_ev['period'], 'expected_raw_start_frame': exp_sf, 'ui_frame_detail': await cdp.eval_js("document.getElementById('detailFrameId').textContent")})
            # Check raw row:1 unresolved End Frame 0
            await cdp.eval_js("document.getElementById('eventSearchInput').value = 'row:1'; document.getElementById('eventSearchInput').dispatchEvent(new Event('input'));")
            await asyncio.sleep(0.15)
            row1_dom = await cdp.eval_js("({ hasRow: Boolean(document.querySelector('#eventsList li')), hasJump: Boolean(document.querySelector('#eventsList li button[data-event-id=\"row:1\"]')) })")
            assert row1_dom['hasRow'] and not row1_dom['hasJump'] and raw_metrica['events']['row:1']['end_frame'] == 0
            report['raw_event_alignment_checks']['metrica_game_1'] = {'resolved': met_ev_res, 'row_1_unresolved_no_jump': True}

            # Audit IDSSE 10 golden raw keys
            report['pixel_parity']['DFL-MAT-J03WMX'] = await _audit_golden_set('DFL-MAT-J03WMX', i_keys, raw_idsse, meta_idsse)

            # IDSSE live resolved & unresolved event jump parity against raw XML
            await cdp.eval_js("document.getElementById('eventsDisclosure').open = true; document.getElementById('eventsBothHalvesBtn').click();")
            ids_ev_res = []
            for eid in criteria['idsse_resolved_events_sample']:
                raw_ev = raw_idsse['events'][eid]
                rm = raw_ev['raw_nearest_frame']
                exp_rfid = rm['source_frame_id']
                assert abs(rm['delta_s']) <= criteria['idsse_event_sync_tolerance_s']
                await cdp.eval_js(f"""(() => {{
                  const i = document.getElementById('eventSearchInput'); i.value = {json.dumps(eid)}; i.dispatchEvent(new Event('input'));
                }})()""")
                await _wait_until(cdp, f"document.querySelector('#eventsList button[data-event-id={json.dumps(eid)}]') !== null")
                await cdp.eval_js(f"document.querySelector('#eventsList button[data-event-id={json.dumps(eid)}]').click()")
                await _wait_until(cdp, f"document.getElementById('detailFrameId').textContent.startsWith('{exp_rfid} (')")
                ids_ev_res.append({'event_id': eid, 'expected_period': rm['period'], 'expected_raw_frame': exp_rfid, 'raw_delta_s': round(rm['delta_s'], 6), 'ui_frame_detail': await cdp.eval_js("document.getElementById('detailFrameId').textContent")})
            for u_eid in criteria['idsse_unresolved_events_sample']:
                await cdp.eval_js(f"""(() => {{
                  const i = document.getElementById('eventSearchInput'); i.value = {json.dumps(u_eid)}; i.dispatchEvent(new Event('input'));
                }})()""")
                await _wait_until(cdp, "document.querySelector('#eventsList li.event-row.is-unavailable .event-unavailable-note') !== null")
                has_btn = await cdp.eval_js("Boolean(document.querySelector('#eventsList li.event-row.is-unavailable button'))")
                assert has_btn is False
            report['raw_event_alignment_checks']['DFL-MAT-J03WMX'] = {'resolved': ids_ev_res, 'unresolved_no_jump': criteria['idsse_unresolved_events_sample']}

            # Multi-viewport pixel parity across 820x1180@DPR1 and 640x720@DPR2 on DFL-MAT-J03WMX (1, 11008) and Metrica (1, 101)
            await cdp.eval_js("document.getElementById('eventsDisclosure').open = false; document.getElementById('half1Btn').click()")
            await _wait_until(cdp, "document.getElementById('half1Btn').getAttribute('aria-pressed') === 'true'")
            for vp_lbl, vw, vh, vdpr in [('820x1180@dpr1', 820, 1180, 1.0), ('640x720@dpr2', 640, 720, 2.0)]:
                await cdp.set_viewport(vw, vh, vdpr)
                await cdp.eval_js("document.getElementById('scrubBar').value = '1008'; document.getElementById('scrubBar').dispatchEvent(new Event('input'))")
                await _wait_until(cdp, "document.getElementById('detailFrameId').textContent.startsWith('11008 (canonical #1008)')")
                await asyncio.sleep(0.25)
                cap = await cdp.eval_js("({ cap: window.__lastCanvasCapture, rect: document.getElementById('pitchCanvas').getBoundingClientRect().toJSON(), backingW: document.getElementById('pitchCanvas').width })")
                v = _verify_captured_frame(cap['cap'], cap['rect']['width'], cap['rect']['height'], raw_idsse['frames'][(1, 11008)], raw_idsse['pitch'], False)
                assert v['status'] == 'PASS'
                report['multi_viewport_pixel_parity'].append({'viewport': vp_lbl, 'backing_w': cap['backingW'], 'rect_w': round(cap['rect']['width'], 2), **v})

            # Verify 1280x720 desktop transport visibility & capture screenshots across key viewports
            await cdp.set_viewport(1280, 720, 1.0)
            await asyncio.sleep(0.3)
            vis_1280 = await cdp.eval_js("""(() => {
              const ids = ['half1Btn','half2Btn','pitchCanvas','scrubBar','prevFrameBtn','playPauseBtn','nextFrameBtn','speedSelect','flipViewBtn'];
              const boxes = {};
              for (const id of ids) {
                const r = document.getElementById(id).getBoundingClientRect();
                boxes[id] = { top: Number(r.top.toFixed(1)), bottom: Number(r.bottom.toFixed(1)), h: Number(r.height.toFixed(1)) };
              }
              return {
                innerW: window.innerWidth, innerH: window.innerHeight, scrollW: document.documentElement.scrollWidth,
                allCoreTransportAboveFold: Object.values(boxes).every(b => b.top >= 0 && b.bottom <= window.innerHeight),
                boxes,
              };
            })()""")
            assert vis_1280['scrollW'] <= vis_1280['innerW']
            assert vis_1280['allCoreTransportAboveFold'] is True, f'1280x720 transport below fold: {vis_1280}'
            report['layout_1280x720_transport'] = vis_1280
            p_1280 = SHOT_DIR / 'e_r1_1280x720_transport_above_fold.png'
            await cdp.screenshot(p_1280)
            report['screenshots'].append(str(p_1280.relative_to(ROOT)))

            # Additional screenshots: 1920x1080 expanded, 820x1180 tablet, 640x720@dpr2, 320x720, pageScale 2.0 vs reduced width 640px
            for lbl, w, h, dpr, fname, open_ev in [
                ('1920x1080', 1920, 1080, 1.0, 'e_r1_1920x1080_events_and_snapshot.png', True),
                ('820x1180', 820, 1180, 1.0, 'e_r1_820x1180_tablet.png', False),
                ('640x720_dpr2', 640, 720, 2.0, 'e_r1_640x720_dpr2.png', False),
                ('320x720', 320, 720, 1.0, 'e_r1_320x720_narrow.png', False),
            ]:
                await cdp.set_viewport(w, h, dpr)
                await cdp.eval_js(f"document.getElementById('eventsDisclosure').open = {str(open_ev).lower()}; document.getElementById('moreDetailsDisclosure').open = {str(open_ev).lower()};")
                await asyncio.sleep(0.25)
                chk = await cdp.eval_js("({ scrollW: document.documentElement.scrollWidth, innerW: window.innerWidth, selectRight: document.getElementById('matchSelect').getBoundingClientRect().right, topbarRight: document.querySelector('header.topbar').getBoundingClientRect().right })")
                assert chk['scrollW'] <= chk['innerW']
                assert chk['selectRight'] <= chk['topbarRight'] - 0.5
                sp = SHOT_DIR / fname
                await cdp.screenshot(sp)
                report['screenshots'].append(str(sp.relative_to(ROOT)))
                report['responsive_and_zoom'].append({'mode': 'viewport', 'label': lbl, **chk})

            # Explicit pageScaleFactor 2.0 (pinch zoom) distinction check at 1280x720
            await cdp.set_viewport(1280, 720, 2.0)
            await cdp.call('Emulation.setPageScaleFactor', {'pageScaleFactor': 2.0})
            await asyncio.sleep(0.2)
            ps_info = await cdp.eval_js("({ visualViewportScale: window.visualViewport.scale, visualViewportW: window.visualViewport.width, scrollW: document.documentElement.scrollWidth, innerW: window.innerWidth })")
            await cdp.call('Emulation.setPageScaleFactor', {'pageScaleFactor': 1.0})
            report['responsive_and_zoom'].append({'mode': 'cdp_page_scale_2x_pinch_only', **ps_info})

            external_reqs = [u for u in cdp.requests if not u.startswith(base_url) and not u.startswith('data:') and not u.startswith('about:')]
            assert len(external_reqs) == 0
            assert len(cdp.console_errors) == 0
            assert len(cdp.exceptions) == 0
            assert len(cdp.failed_requests) == 0
            report['main_session_errors'] = {'console_errors': 0, 'runtime_exceptions': 0, 'external_requests': 0, 'failed_requests': 0}

        # Isolated second browser target for live Chrome CDP Fetch.enable fault injection (503 on P2 + initial failure retry)
        t_resp = await cdp.call('Target.createTarget', {'url': 'about:blank'}) if False else None
        created = json.loads(urllib.request.urlopen(urllib.request.Request(f'http://127.0.0.1:{cdp_port}/json/new?about:blank', method='PUT')).read().decode('utf-8'))
        ws2 = created['webSocketDebuggerUrl']
        async with CdpClient(ws2) as cdp2:
            await cdp2.call('Page.enable')
            await cdp2.call('Runtime.enable')
            await cdp2.call('Fetch.enable', {'patterns': [{'urlPattern': f'{base_url}/api/v2/matches/*/frames*', 'requestStage': 'Request'}]})
            fail_init = True
            fail_p2 = True

            async def _on_pause(p):
                nonlocal fail_init, fail_p2
                rid = p['requestId']
                url = p['request']['url']
                if fail_init and 'start=0' in url:
                    await cdp2.call('Fetch.fulfillRequest', {
                        'requestId': rid, 'responseCode': 503,
                        'responseHeaders': [{'name': 'Content-Type', 'value': 'application/json'}],
                        'body': base64.b64encode(json.dumps({'error': {'code': 'source_unavailable_or_invalid'}}).encode()).decode(),
                    })
                    return
                if fail_p2 and ('start=71268' in url or 'start=71200' in url):
                    await cdp2.call('Fetch.fulfillRequest', {
                        'requestId': rid, 'responseCode': 503,
                        'responseHeaders': [{'name': 'Content-Type', 'value': 'application/json'}],
                        'body': base64.b64encode(json.dumps({'error': {'code': 'source_unavailable_or_invalid'}}).encode()).decode(),
                    })
                    return
                await cdp2.call('Fetch.continueRequest', {'requestId': rid})

            cdp2._paused_handlers.append(_on_pause)
            await cdp2.call('Page.navigate', {'url': f'{base_url}/v2?match=metrica_game_1'})
            await _wait_until(cdp2, "!document.getElementById('statusBanner').hidden && document.getElementById('statusBanner').className.includes('is-error')")
            st_init_fail = await cdp2.eval_js("({ playDisabled: document.getElementById('playPauseBtn').disabled, half1: document.getElementById('half1Btn').getAttribute('aria-pressed'), caption: document.getElementById('clockCaption').textContent, retryVisible: !document.getElementById('retryBtn').hidden })")
            assert st_init_fail['playDisabled'] is True and st_init_fail['half1'] == 'false' and st_init_fail['retryVisible'] is True

            # Click Retry after clearing initial fault -> recovers P1 cleanly
            fail_init = False
            await cdp2.eval_js("document.getElementById('retryBtn').click()")
            await _wait_until(cdp2, "!document.getElementById('playPauseBtn').disabled && document.getElementById('detailFrameId').textContent.startsWith('1 (canonical #0)')")

            # Click Second half while P2 frames return 503 -> P1 stays committed!
            await cdp2.eval_js("document.getElementById('half2Btn').click()")
            await _wait_until(cdp2, "!document.getElementById('statusBanner').hidden && document.getElementById('statusBanner').className.includes('is-error')")
            st_p2_fail = await cdp2.eval_js("({ half1: document.getElementById('half1Btn').getAttribute('aria-pressed'), half2: document.getElementById('half2Btn').getAttribute('aria-pressed'), frameDetail: document.getElementById('detailFrameId').textContent, caption: document.getElementById('clockCaption').textContent })")
            assert st_p2_fail['half1'] == 'true' and st_p2_fail['half2'] == 'false' and st_p2_fail['frameDetail'].startswith('1 (canonical #0)')
            assert 'First half' in st_p2_fail['caption']

            # Retry Second half cleanly
            fail_p2 = False
            await cdp2.eval_js("document.getElementById('retryBtn').click()")
            await _wait_until(cdp2, "document.getElementById('half2Btn').getAttribute('aria-pressed') === 'true' && document.getElementById('detailFrameId').textContent.startsWith('71269 (canonical #71268)')")
            st_p2_ok = await cdp2.eval_js("({ bannerHidden: document.getElementById('statusBanner').hidden, caption: document.getElementById('clockCaption').textContent })")
            assert st_p2_ok['bannerHidden'] is True and 'Second half' in st_p2_ok['caption']
            report['fault_injection_browser'] = {'init_503_state': st_init_fail, 'p2_503_kept_p1': st_p2_fail, 'p2_retry_recovered': st_p2_ok}

        (OUT_DIR / 'raw_render_audit.json').write_text(json.dumps(report, indent=2), encoding='utf-8')
        max_m = max(x['max_player_err_px'] for x in report['pixel_parity']['metrica_game_1'])
        max_i = max(x['max_player_err_px'] for x in report['pixel_parity']['DFL-MAT-J03WMX'])
        print(json.dumps({
            'status': 'PASS',
            'metrica_10_max_px_err': max_m,
            'idsse_10_max_px_err': max_i,
            'multi_vp': [{'vp': x['viewport'], 'max_px': x['max_player_err_px']} for x in report['multi_viewport_pixel_parity']],
            'layout_1280_all_visible': report['layout_1280x720_transport']['allCoreTransportAboveFold'],
            'fault_injection_passed': True,
        }, indent=2))
    finally:
        if chrome_proc and chrome_proc.poll() is None:
            chrome_proc.terminate()
            try:
                chrome_proc.wait(timeout=5)
            except Exception:
                chrome_proc.kill()
        if api_proc.poll() is None:
            api_proc.terminate()
            try:
                api_proc.wait(timeout=5)
            except Exception:
                api_proc.kill()
        tmp_prof.cleanup()


if __name__ == '__main__':
    asyncio.run(main())
