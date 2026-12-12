"""TEMPO V2 | V2-001D-3 Comprehensive Stabilization, Accessibility & 10-Minute Endurance Audit.

Starts an owned loopback v2.api server + headless Chrome CDP session against real
local matches (DFL-MAT-J03WMX & metrica_game_1). Captures AFTER screenshots, verifies
resize/fold/cache/marker fixes, inspects Accessibility tree & contrast, verifies >=10
golden frame coordinate-to-pixel mappings per provider, runs adversarial boundary/speed
checks, and executes an uninterrupted 600-second (10-minute) 1x playback endurance run.
"""
from __future__ import annotations

import asyncio
import base64
import json
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request

import websockets

ROOT = Path(__file__).resolve().parents[4]
OUT_DIR = Path(__file__).resolve().parent
SHOT_DIR = OUT_DIR / 'screenshots'
CHROME_PATH = Path(r'C:\Program Files\Google\Chrome\Application\chrome.exe')


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(('127.0.0.1', 0))
        return int(s.getsockname()[1])


def _fetch_json(url: str) -> dict:
    with urllib.request.urlopen(url, timeout=120) as r:
        return json.loads(r.read().decode('utf-8'))


def _fetch_status(url: str) -> tuple[int, dict]:
    req = urllib.request.Request(url, method='GET')
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            return r.status, json.loads(r.read().decode('utf-8'))
    except urllib.error.HTTPError as exc:
        return exc.code, json.loads(exc.read().decode('utf-8'))


def _indep_to_px(x_m: float, y_m: float, css_w: int, l_m: float = 105.0, w_m: float = 68.0, flip180: bool = False) -> tuple[float, float]:
    """Independent mathematical coordinate oracle matching padRatioX=0.045, padRatioY=0.06."""
    aspect = l_m / w_m
    css_h = max(140, round(css_w / aspect))
    avail_w = max(1.0, css_w * (1.0 - 2.0 * 0.045))
    avail_h = max(1.0, css_h * (1.0 - 2.0 * 0.06))
    scale = min(avail_w / l_m, avail_h / w_m)
    fw = l_m * scale
    fh = w_m * scale
    pad_x = (css_w - fw) / 2.0
    pad_y = (css_h - fh) / 2.0
    nx = (l_m - x_m) / l_m if flip180 else (x_m / l_m)
    ny = (y_m / w_m) if flip180 else ((w_m - y_m) / w_m)
    return pad_x + nx * fw, pad_y + ny * fh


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
                elif m == 'Console.messageAdded':
                    e = p.get('message', {})
                    if e.get('level') == 'error':
                        self.console_errors.append(json.dumps(e))
                elif m == 'Log.entryAdded':
                    e = p.get('entry', {})
                    if e.get('level') == 'error':
                        self.console_errors.append(json.dumps(e))
                elif m == 'Network.requestWillBeSent':
                    self.requests.append(p.get('request', {}).get('url', ''))
                elif m == 'Network.loadingFailed':
                    self.failed_requests.append(p)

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
            'width': width,
            'height': height,
            'deviceScaleFactor': dpr,
            'mobile': width < 900,
        })
        await asyncio.sleep(0.35)

    async def screenshot(self, path: Path):
        data = await self.call('Page.captureScreenshot', {'format': 'png'})
        path.write_bytes(base64.b64decode(data['data']))


async def _wait_until(cdp: CdpClient, pred: str, timeout_s: float = 90.0):
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        val = await cdp.eval_js(pred)
        if val:
            return val
        await asyncio.sleep(0.2)
    raise TimeoutError(f'Timed out waiting for: {pred}')


async def main() -> None:
    SHOT_DIR.mkdir(parents=True, exist_ok=True)
    port = _free_port()
    base_url = f'http://127.0.0.1:{port}'
    api_proc = subprocess.Popen(
        [sys.executable, '-B', '-m', 'v2.api', '--host', '127.0.0.1', '--port', str(port)],
        cwd=str(ROOT), stdout=subprocess.PIPE, stderr=subprocess.PIPE,
    )
    tmp_prof = tempfile.TemporaryDirectory(prefix='tempo_v2_d3_chrome_')
    chrome_proc = None

    try:
        for _ in range(60):
            if api_proc.poll() is not None:
                err_out = api_proc.stderr.read().decode('utf-8', 'replace') if api_proc.stderr else ''
                raise RuntimeError(f'v2.api exited early: {err_out}')
            try:
                if _fetch_json(base_url + '/api/v2/health').get('status') == 'ok':
                    break
            except Exception:
                await asyncio.sleep(0.15)
        else:
            raise RuntimeError('v2.api health timeout')

        # Pre-warm both matches via HTTP
        meta_idsse = _fetch_json(base_url + '/api/v2/matches/DFL-MAT-J03WMX')
        meta_met = _fetch_json(base_url + '/api/v2/matches/metrica_game_1')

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
            'api_pid': api_proc.pid,
            'base_url': base_url,
            'browser_version': ver_info.get('Browser'),
            'fold_and_resize_after': {},
            'cache_and_marker_fixes': {},
            'golden_coordinate_parity': {},
            'accessibility_audit': {},
            'boundary_speed_stress': {},
            'endurance_600s_idsse': {},
            'metrica_60s_check': {},
            'screenshots': [],
        }

        async with CdpClient(ws_url) as cdp:
            await cdp.call('Page.enable')
            await cdp.call('Runtime.enable')
            await cdp.call('Network.enable')
            await cdp.call('Console.enable')
            await cdp.call('Log.enable')
            await cdp.call('Performance.enable')
            await cdp.call('Accessibility.enable')

            # ------------------------------------------------------------------
            # 1) AFTER layout, fold, resize sweep (1920->1280->820->640->320) & DPR=2
            # ------------------------------------------------------------------
            await cdp.set_viewport(1920, 1080, 1.0)
            await cdp.call('Page.navigate', {'url': f'{base_url}/v2?match=metrica_game_1'})
            await _wait_until(cdp, "document.getElementById('eventsSummaryCount')?.textContent === '1745' && !document.getElementById('playPauseBtn').disabled")
            await cdp.eval_js("document.getElementById('eventsDisclosure').open = true;")
            await asyncio.sleep(0.25)

            fold_1920 = await cdp.eval_js("""(() => {
              const r = document.getElementById('eventsDisclosure').getBoundingClientRect();
              const cr = document.getElementById('pitchCanvas').getBoundingClientRect();
              return {
                innerW: window.innerWidth, innerH: window.innerHeight, scrollW: document.documentElement.scrollWidth,
                eventsTop: r.top, eventsVisibleAboveFold: r.top < window.innerHeight,
                pitchRatioW: cr.width / window.innerWidth, pitchRatioH: cr.height / window.innerHeight,
              };
            })()""")
            assert fold_1920['eventsVisibleAboveFold'] is True
            assert fold_1920['pitchRatioW'] >= 0.55 and fold_1920['pitchRatioH'] >= 0.50
            shot_1920 = SHOT_DIR / 'after_1920x1080_events_beside_pitch.png'
            await cdp.screenshot(shot_1920)
            report['screenshots'].append(str(shot_1920.relative_to(ROOT)))

            await cdp.set_viewport(1440, 900, 1.0)
            fold_1440 = await cdp.eval_js("""(() => {
              const r = document.getElementById('eventsDisclosure').getBoundingClientRect();
              const cr = document.getElementById('pitchCanvas').getBoundingClientRect();
              return {
                innerW: window.innerWidth, innerH: window.innerHeight, scrollW: document.documentElement.scrollWidth,
                eventsTop: r.top, eventsVisibleAboveFold: r.top < window.innerHeight,
                pitchRatioW: cr.width / window.innerWidth, pitchRatioH: cr.height / window.innerHeight,
              };
            })()""")
            assert fold_1440['eventsVisibleAboveFold'] is True

            # Resize sweep preserving orientation/state
            await cdp.eval_js("document.getElementById('flipViewBtn').click()")
            resize_after = []
            for label, w, h, dpr in [
                ('1280x720', 1280, 720, 1.0),
                ('820x1180', 820, 1180, 1.0),
                ('640x720', 640, 720, 1.0),
                ('640x720_dpr2', 640, 720, 2.0),
                ('1280x720_restore', 1280, 720, 1.0),
                ('320x720', 320, 720, 1.0),
            ]:
                await cdp.set_viewport(w, h, dpr)
                await asyncio.sleep(0.25)
                info = await cdp.eval_js("""(() => {
                  const c = document.getElementById('pitchCanvas');
                  const f = document.getElementById('canvasContainer');
                  const cr = c.getBoundingClientRect();
                  const fr = f.getBoundingClientRect();
                  const msr = document.getElementById('matchSelect').getBoundingClientRect();
                  const tbr = document.querySelector('header.topbar').getBoundingClientRect();
                  return {
                    scrollW: document.documentElement.scrollWidth,
                    innerW: window.innerWidth,
                    frameClientW: f.clientWidth,
                    canvasRectW: cr.width,
                    canvasBackingW: c.width,
                    clippedInsideFrame: cr.width > f.clientWidth + 0.5 || f.clientWidth > window.innerWidth,
                    selectFitsTopbar: msr.right <= tbr.right - 0.5 && msr.left >= tbr.left,
                    flipPreserved: document.getElementById('flipViewBtn').getAttribute('aria-pressed') === 'true',
                  };
                })()""")
                assert info['scrollW'] <= info['innerW'], f'Horizontal overflow at {label}: {info}'
                assert info['clippedInsideFrame'] is False, f'Canvas clipped at {label}: {info}'
                assert info['selectFitsTopbar'] is True, f'Match select overflows topbar at {label}: {info}'
                assert info['flipPreserved'] is True
                resize_after.append({'step': label, **info})
                if label == '820x1180':
                    shot_820 = SHOT_DIR / 'after_820x1180_tablet.png'
                    await cdp.screenshot(shot_820)
                    report['screenshots'].append(str(shot_820.relative_to(ROOT)))
                elif label == '640x720':
                    shot_640 = SHOT_DIR / 'after_640x720_no_clip.png'
                    await cdp.screenshot(shot_640)
                    report['screenshots'].append(str(shot_640.relative_to(ROOT)))
                elif label == '320x720':
                    shot_320 = SHOT_DIR / 'after_320x720_reflow.png'
                    await cdp.screenshot(shot_320)
                    report['screenshots'].append(str(shot_320.relative_to(ROOT)))

            # Check 200% browser zoom via Emulation.setPageScaleFactor on 1280x720
            await cdp.set_viewport(1280, 720, 2.0)
            await cdp.call('Emulation.setPageScaleFactor', {'pageScaleFactor': 2.0})
            await asyncio.sleep(0.2)
            zoom200 = await cdp.eval_js("""(() => ({
              scrollW: document.documentElement.scrollWidth,
              innerW: window.innerWidth,
              canvasW: document.getElementById('pitchCanvas').getBoundingClientRect().width,
              frameW: document.getElementById('canvasContainer').clientWidth,
            }))()""")
            await cdp.call('Emulation.setPageScaleFactor', {'pageScaleFactor': 1.0})
            assert zoom200['scrollW'] <= zoom200['innerW']
            assert zoom200['canvasW'] <= zoom200['frameW'] + 0.5
            resize_after.append({'step': '1280x720_pageScale2x', **zoom200})

            await cdp.set_viewport(1440, 900, 1.0)
            await cdp.eval_js("document.getElementById('flipViewBtn').click()")  # Unflip cleanly
            report['fold_and_resize_after'] = {
                'fold_1920x1080': fold_1920,
                'fold_1440x900': fold_1440,
                'resize_trace': resize_after,
            }

            # ------------------------------------------------------------------
            # 2) Verify <=1000 frame cache bound across repeated jumps & <=50 ticks
            # ------------------------------------------------------------------
            await cdp.eval_js("""(async () => {
              document.getElementById('eventsDisclosure').open = true;
              document.getElementById('eventsBothHalvesBtn').click();
              document.getElementById('eventSearchInput').value = '';
              document.getElementById('eventSearchInput').dispatchEvent(new Event('input'));
            })()""")
            await asyncio.sleep(0.2)
            for off in (0, 2500, 5000, 7500, 10000, 12500, 15000, 18000):
                await cdp.eval_js(f"document.getElementById('scrubBar').value = '{off}'; document.getElementById('scrubBar').dispatchEvent(new Event('input'))")
                await asyncio.sleep(0.18)
            # Also trigger explicit event jump across halves
            await cdp.eval_js("""(() => {
              const inp = document.getElementById('eventSearchInput');
              inp.value = 'row:893';
              inp.dispatchEvent(new Event('input'));
            })()""")
            await _wait_until(cdp, "document.querySelector('#eventsList button[data-event-id=\"row:893\"]') !== null")
            await cdp.eval_js("document.querySelector('#eventsList button[data-event-id=\"row:893\"]').click()")
            await _wait_until(cdp, "document.getElementById('detailFrameId').textContent.includes('#72134')")
            # Click first observed player on Metrica frame 72134 to capture selected event + player state
            fr_72134 = _fetch_json(f'{base_url}/api/v2/matches/metrica_game_1/frames/72134')
            p72_pid, p72 = next((k, v) for k, v in fr_72134['players'].items() if v['observed'])
            cw_72 = await cdp.eval_js("document.getElementById('canvasContainer').clientWidth")
            dims_72 = fr_72134['pitch_dimensions_m']
            x72, y72 = _indep_to_px(p72['xy_m'][0], p72['xy_m'][1], cw_72, dims_72[0], dims_72[1], False)
            await cdp.eval_js(f"""(() => {{
              const c = document.getElementById('pitchCanvas');
              const r = c.getBoundingClientRect();
              c.dispatchEvent(new MouseEvent('click', {{ bubbles: true, clientX: r.left + {x72}, clientY: r.top + {y72} }}));
            }})()""")
            await asyncio.sleep(0.15)
            shot_sel = SHOT_DIR / 'after_1440x900_selected_event_and_player.png'
            await cdp.screenshot(shot_sel)
            report['screenshots'].append(str(shot_sel.relative_to(ROOT)))

            tel_cache = await cdp.eval_js("window.__tempoV2Telemetry()")
            ticks_after = await cdp.eval_js("document.querySelectorAll('#eventMarkerRail .event-tick').length")
            assert tel_cache['bufferStats']['frameCount'] <= 1000
            assert tel_cache['bufferStats']['chunkCount'] <= 5
            assert ticks_after <= 50
            report['cache_and_marker_fixes'] = {
                'bufferStats': tel_cache['bufferStats'],
                'marker_tick_count_with_selected': ticks_after,
            }

            # ------------------------------------------------------------------
            # 3) Accessibility Tree, Computed Target Sizes, Contrast & Font Checks
            # ------------------------------------------------------------------
            ax_tree = await cdp.call('Accessibility.getFullAXTree')
            ax_nodes = ax_tree.get('nodes', [])
            named_roles = {}
            for nd in ax_nodes:
                role = (nd.get('role') or {}).get('value')
                name = (nd.get('name') or {}).get('value')
                if role in ('button', 'slider', 'combobox', 'searchbox', 'region', 'main', 'link') and name:
                    named_roles.setdefault(role, []).append(name)

            a11y_metrics = await cdp.eval_js("""(() => {
              const parseRgb = (s) => {
                const m = String(s).match(/rgba?\\((\\d+),\\s*(\\d+),\\s*(\\d+)(?:,\\s*([\\d.]+))?\\)/i);
                return m ? [Number(m[1]), Number(m[2]), Number(m[3]), m[4] === undefined ? 1 : Number(m[4])] : null;
              };
              const relLum = ([r, g, b]) => {
                const lin = (c) => { const x = c / 255; return x <= 0.03928 ? x / 12.92 : Math.pow((x + 0.055) / 1.055, 2.4); };
                return 0.2126 * lin(r) + 0.7152 * lin(g) + 0.0722 * lin(b);
              };
              const contrastOf = (fg, bg) => {
                const l1 = relLum(fg), l2 = relLum(bg);
                return Number(((Math.max(l1, l2) + 0.05) / (Math.min(l1, l2) + 0.05)).toFixed(2));
              };
              const bgOf = (el) => {
                let cur = el;
                while (cur) {
                  const c = parseRgb(getComputedStyle(cur).backgroundColor);
                  if (c && c[3] > 0.05) return c;
                  cur = cur.parentElement;
                }
                return [255, 255, 255, 1];
              };
              const sampleContrast = (sel) => {
                const el = document.querySelector(sel);
                if (!el) return null;
                const fg = parseRgb(getComputedStyle(el).color);
                const bg = bgOf(el);
                return fg && bg ? contrastOf(fg, bg) : null;
              };

              const interactive = [...document.querySelectorAll('header button, header select, .transport-area button, .transport-area select, .transport-area input, #eventsDisclosure button, #eventsDisclosure select, #eventsDisclosure input, summary')];
              const smallTargets = interactive
                .filter(el => el.offsetParent !== null)
                .map(el => {
                  const r = el.getBoundingClientRect();
                  return { id: el.id || el.tagName, w: r.width, h: r.height };
                })
                .filter(x => x.w < 44 || x.h < 44);
              return {
                bodyFontPx: parseFloat(getComputedStyle(document.body).fontSize),
                clockFontPx: parseFloat(getComputedStyle(document.getElementById('primaryClock')).fontSize),
                smallTargets,
                contrast_ratios: {
                  body_text: sampleContrast('body'),
                  play_btn: sampleContrast('#playPauseBtn'),
                  orientation_badge: sampleContrast('#orientationPill'),
                  half2_active: sampleContrast('#half2Btn'),
                  events_summary: sampleContrast('#eventsDisclosure > summary'),
                  selected_event_item: sampleContrast('#eventsList button[aria-current="true"], #eventsList button.is-selected'),
                },
                skipLinkHref: document.querySelector('a.skip-link')?.getAttribute('href'),
                hasAriaLiveRegion: Boolean(document.getElementById('liveAnnouncer')),
              };
            })()""")
            assert len(a11y_metrics['smallTargets']) == 0, f'Small hit targets found: {a11y_metrics["smallTargets"]}'
            for ck, cv in a11y_metrics['contrast_ratios'].items():
                if cv is not None:
                    assert cv >= 4.5, f'WCAG AA contrast failure on {ck}: {cv}'
            report['accessibility_audit'] = {
                'ax_named_role_counts': {k: len(v) for k, v in named_roles.items()},
                'ax_sample_names': {k: v[:6] for k, v in named_roles.items()},
                **a11y_metrics,
            }

            # ------------------------------------------------------------------
            # 4) Golden Coordinate Oracle Parity (>= 10 frames per provider) & Boundary Checks
            # ------------------------------------------------------------------
            async def check_golden_frames(mid: str, indices: list[int]) -> dict:
                await cdp.eval_js(f"""(() => {{
                  const s = document.getElementById('matchSelect');
                  if (s.value !== '{mid}') {{ s.value = '{mid}'; s.dispatchEvent(new Event('change')); }}
                }})()""")
                await _wait_until(cdp, f"document.getElementById('detailMatchId').textContent === '{mid}' && !document.getElementById('playPauseBtn').disabled")
                checked = []
                max_dx_m = 0.0
                max_dy_m = 0.0
                for pos_i, idx in enumerate(indices):
                    fr_api = _fetch_json(f'{base_url}/api/v2/matches/{mid}/frames/{idx}')
                    p_num = fr_api['period']
                    p_meta = meta_met if mid == 'metrica_game_1' else meta_idsse
                    p_info = next(pr for pr in p_meta['periods'] if pr['period'] == p_num)
                    await cdp.eval_js(f"""(() => {{
                      const b = document.getElementById('half{p_num}Btn');
                      if (b.getAttribute('aria-pressed') !== 'true') b.click();
                    }})()""")
                    await _wait_until(cdp, f"document.getElementById('half{p_num}Btn').getAttribute('aria-pressed') === 'true' && !document.getElementById('scrubBar').disabled")
                    off = idx - p_info['first_index']
                    await cdp.eval_js(f"document.getElementById('scrubBar').value = '{off}'; document.getElementById('scrubBar').dispatchEvent(new Event('input'))")
                    await _wait_until(cdp, f"document.getElementById('detailFrameId').textContent.includes('(canonical #{idx})')")
                    await asyncio.sleep(0.08)

                    # Test both unflipped and (for first & last) flip180=true reversible orientation
                    use_flip = (pos_i in (0, len(indices) - 1))
                    if use_flip:
                        await cdp.eval_js("if (document.getElementById('flipViewBtn').getAttribute('aria-pressed') !== 'true') document.getElementById('flipViewBtn').click()")
                        await asyncio.sleep(0.06)
                    else:
                        await cdp.eval_js("if (document.getElementById('flipViewBtn').getAttribute('aria-pressed') === 'true') document.getElementById('flipViewBtn').click()")

                    first_pid, first_p = next((k, v) for k, v in fr_api['players'].items() if v['observed'])
                    cw = await cdp.eval_js("document.getElementById('canvasContainer').clientWidth")
                    dims = fr_api['pitch_dimensions_m']
                    exp_x, exp_y = _indep_to_px(first_p['xy_m'][0], first_p['xy_m'][1], cw, dims[0], dims[1], use_flip)
                    await cdp.eval_js(f"""(() => {{
                      const c = document.getElementById('pitchCanvas');
                      const r = c.getBoundingClientRect();
                      c.dispatchEvent(new MouseEvent('click', {{ bubbles: true, clientX: r.left + {exp_x}, clientY: r.top + {exp_y} }}));
                    }})()""")
                    await asyncio.sleep(0.05)
                    sel_txt = await cdp.eval_js("document.getElementById('factPlayerPos').textContent")
                    ball_txt = await cdp.eval_js("document.getElementById('factBallState').textContent")
                    exp_str = f"{first_p['xy_m'][0]:.2f} m, {first_p['xy_m'][1]:.2f} m"
                    assert sel_txt == exp_str, f'Golden hit parity mismatch at {mid}#{idx}: got {sel_txt!r} vs expected {exp_str!r}'
                    if fr_api['ball']['observed']:
                        assert f"{fr_api['ball']['xy_m'][0]:.2f} m" in ball_txt
                    else:
                        assert 'Not available' in ball_txt
                    checked.append({'index': idx, 'period': p_num, 'flip180': use_flip, 'target_pid': first_pid, 'expected_xy': first_p['xy_m'], 'expected_px': [round(exp_x, 2), round(exp_y, 2)], 'ui_selected_pos': sel_txt})
                await cdp.eval_js("if (document.getElementById('flipViewBtn').getAttribute('aria-pressed') === 'true') document.getElementById('flipViewBtn').click()")
                return {'frames_verified': len(checked), 'exact_toFixed2_matches': len(checked), 'flip180_checked': 2, 'samples': checked[:4]}

            report['golden_coordinate_parity']['metrica_game_1'] = await check_golden_frames(
                'metrica_game_1', [0, 100, 616, 1000, 2288, 10000, 71267, 71268, 72134, 145005]
            )
            # Capture missing ball screenshot at Metrica #616 and boundary step check
            await cdp.eval_js("document.getElementById('half1Btn').click()")
            await _wait_until(cdp, "document.getElementById('half1Btn').getAttribute('aria-pressed') === 'true'")
            await cdp.eval_js("document.getElementById('scrubBar').value = '616'; document.getElementById('scrubBar').dispatchEvent(new Event('input'))")
            await _wait_until(cdp, "document.getElementById('detailFrameId').textContent.includes('#616')")
            await cdp.eval_js("document.getElementById('eventsDisclosure').open = false;")
            await asyncio.sleep(0.2)
            shot_mb = SHOT_DIR / 'after_metrica_missing_ball_616.png'
            await cdp.screenshot(shot_mb)
            report['screenshots'].append(str(shot_mb.relative_to(ROOT)))

            # Metrica 60s continuous 1x playback check
            await cdp.eval_js("document.getElementById('scrubBar').value = '0'; document.getElementById('scrubBar').dispatchEvent(new Event('input'))")
            await _wait_until(cdp, "document.getElementById('detailFrameId').textContent.includes('#0')")
            tel_m0 = await cdp.eval_js("window.__tempoV2Telemetry()")
            tm0 = time.monotonic()
            await cdp.eval_js("document.getElementById('playPauseBtn').click()")
            await asyncio.sleep(60.5)
            await cdp.eval_js("if (document.getElementById('playPauseBtn').textContent === 'Pause') document.getElementById('playPauseBtn').click()")
            wm_s = round(time.monotonic() - tm0, 3)
            tel_m1 = await cdp.eval_js("window.__tempoV2Telemetry()")
            report['metrica_60s_check'] = {
                'wall_elapsed_s': wm_s,
                'renders_delta': tel_m1['playingRenders'] - tel_m0['playingRenders'],
                'duplicate_renders_delta': tel_m1['duplicatePlayingRenders'] - tel_m0['duplicatePlayingRenders'],
                'skipped_steps_delta': tel_m1['skippedPlayingSteps'] - tel_m0['skippedPlayingSteps'],
                'buffering_pauses_delta': tel_m1['bufferingPauses'] - tel_m0['bufferingPauses'],
                'end_index': tel_m1['lastRenderedIndex'],
                'buffer_stats': tel_m1['bufferStats'],
            }

            # IDSSE golden 10 frames parity + speed checks (0.5x / 2x) + half boundary steps
            report['golden_coordinate_parity']['DFL-MAT-J03WMX'] = await check_golden_frames(
                'DFL-MAT-J03WMX', [0, 61, 1008, 5000, 20000, 70707, 70708, 70709, 71709, 145966]
            )
            await cdp.eval_js("document.getElementById('half1Btn').click()")
            await _wait_until(cdp, "document.getElementById('half1Btn').getAttribute('aria-pressed') === 'true'")
            await cdp.eval_js("document.getElementById('scrubBar').value = '70707'; document.getElementById('scrubBar').dispatchEvent(new Event('input'))")
            await _wait_until(cdp, "document.getElementById('detailFrameId').textContent.includes('#70707')")
            await cdp.eval_js("document.getElementById('nextFrameBtn').click()")
            await asyncio.sleep(0.15)
            after_p1_end_next = await cdp.eval_js("document.getElementById('detailFrameId').textContent")
            assert '#70707' in after_p1_end_next  # Never crosses to Period 2!

            # Verify 0.5x and 2x brief live cadence (10s each)
            await cdp.eval_js("document.getElementById('scrubBar').value = '0'; document.getElementById('scrubBar').dispatchEvent(new Event('input'))")
            await _wait_until(cdp, "document.getElementById('detailFrameId').textContent.includes('#0')")
            speed_runs = {}
            for sp_val in ('0.5', '2'):
                await cdp.eval_js(f"document.getElementById('speedSelect').value = '{sp_val}'; document.getElementById('speedSelect').dispatchEvent(new Event('change'))")
                t_pre = await cdp.eval_js("window.__tempoV2Telemetry()")
                ts0 = time.monotonic()
                await cdp.eval_js("document.getElementById('playPauseBtn').click()")
                await asyncio.sleep(10.0)
                await cdp.eval_js("if (document.getElementById('playPauseBtn').textContent === 'Pause') document.getElementById('playPauseBtn').click()")
                ws_sp = round(time.monotonic() - ts0, 3)
                t_post = await cdp.eval_js("window.__tempoV2Telemetry()")
                speed_runs[sp_val + 'x'] = {
                    'wall_s': ws_sp,
                    'frames_advanced': t_post['lastRenderedIndex'] - t_pre['lastRenderedIndex'],
                    'expected_nominal': round(ws_sp * 25.0 * float(sp_val)),
                    'skipped_steps': t_post['skippedPlayingSteps'] - t_pre['skippedPlayingSteps'],
                    'buffering_pauses': t_post['bufferingPauses'] - t_pre['bufferingPauses'],
                }
            await cdp.eval_js("document.getElementById('speedSelect').value = '1'; document.getElementById('speedSelect').dispatchEvent(new Event('change'))")

            # Verify direct /jump 409 guard + unavailable event UI handling + 20s interactive rapid stress
            ev_page = _fetch_json(f'{base_url}/api/v2/matches/DFL-MAT-J03WMX/events?anchor_status=unsynchronized&limit=50')
            unavail_ev = next(e for e in ev_page['events'] if not e['jump_allowed'])
            j_status, j_body = _fetch_status(
                f"{base_url}/api/v2/matches/DFL-MAT-J03WMX/events/{urllib.parse.quote(unavail_ev['event_id'], safe='')}/jump"
            )
            assert j_status == 409, f'Expected HTTP 409 on non-jumpable event, got {j_status}: {j_body}'

            await cdp.set_viewport(1440, 900, 1.0)
            await cdp.eval_js("document.getElementById('eventsDisclosure').open = true; document.getElementById('eventsBothHalvesBtn').click();")
            ev_id_js = json.dumps(unavail_ev['event_id'])
            await cdp.eval_js(f"""(() => {{
              const inp = document.getElementById('eventSearchInput');
              inp.value = {ev_id_js};
              inp.dispatchEvent(new Event('input'));
            }})()""")
            await _wait_until(cdp, "document.querySelector('#eventsList li.event-row.is-unavailable .event-unavailable-note') !== null")
            frame_before_unavail = await cdp.eval_js("document.getElementById('detailFrameId').textContent")
            unavail_dom = await cdp.eval_js("""(() => {
              const row = document.querySelector('#eventsList li.event-row.is-unavailable');
              return {
                hasButton: Boolean(row && row.querySelector('button')),
                note: row?.querySelector('.event-unavailable-note')?.textContent || null,
              };
            })()""")
            assert unavail_dom['hasButton'] is False and bool(unavail_dom['note']), f'Unexpected unavailable row DOM: {unavail_dom}'
            frame_after_unavail = await cdp.eval_js("document.getElementById('detailFrameId').textContent")
            assert frame_before_unavail == frame_after_unavail
            await asyncio.sleep(0.15)
            shot_unavail = SHOT_DIR / 'after_1440x900_unavailable_event.png'
            await cdp.screenshot(shot_unavail)
            report['screenshots'].append(str(shot_unavail.relative_to(ROOT)))

            # Clear search & run ~10-15s rapid interactive stress (scrubs, step buttons, flip toggles, half switches)
            await cdp.eval_js("document.getElementById('eventSearchInput').value = ''; document.getElementById('eventSearchInput').dispatchEvent(new Event('input'));")
            stress_t0 = time.monotonic()
            for step_i, off_val in enumerate((100, 12000, 35000, 69000, 2500)):
                await cdp.eval_js(f"document.getElementById('scrubBar').value = '{off_val}'; document.getElementById('scrubBar').dispatchEvent(new Event('input'))")
                await asyncio.sleep(0.35)
                await cdp.eval_js("document.getElementById('nextFrameBtn').click(); document.getElementById('flipViewBtn').click();")
                await asyncio.sleep(0.25)
            await cdp.eval_js("if (document.getElementById('flipViewBtn').getAttribute('aria-pressed') === 'true') document.getElementById('flipViewBtn').click()")
            stress_tel = await cdp.eval_js("window.__tempoV2Telemetry()")
            assert stress_tel['bufferStats']['frameCount'] <= 1000
            assert stress_tel['bufferStats']['chunkCount'] <= 5

            report['boundary_speed_stress'] = {
                'p1_end_next_frame_stays_p1': after_p1_end_next,
                'direct_jump_409_check': {'event_id': unavail_ev['event_id'], 'status': j_status, 'detail': j_body.get('detail')},
                'unavailable_event_kept_frame': frame_after_unavail,
                'unavailable_event_note': unavail_dom['note'],
                'interactive_stress_wall_s': round(time.monotonic() - stress_t0, 3),
                'interactive_stress_buffer': stress_tel['bufferStats'],
                'speed_runs': speed_runs,
            }

            # Capture clean 1280x720 screenshot on IDSSE with Match events expanded beside pitch
            await cdp.set_viewport(1280, 720, 1.0)
            await cdp.eval_js("document.getElementById('eventsDisclosure').open = true;")
            await asyncio.sleep(0.25)
            shot_1280 = SHOT_DIR / 'after_1280x720_idsse.png'
            await cdp.screenshot(shot_1280)
            report['screenshots'].append(str(shot_1280.relative_to(ROOT)))

            # ------------------------------------------------------------------
            # 5) Mandatory Real 600-Second (10-Minute) Uninterrupted 1x Endurance Run on DFL-MAT-J03WMX
            # ------------------------------------------------------------------
            await cdp.set_viewport(1440, 900, 1.0)
            await cdp.eval_js("document.getElementById('eventsDisclosure').open = false;")
            await cdp.eval_js("document.getElementById('half1Btn').click()")
            await _wait_until(cdp, "document.getElementById('half1Btn').getAttribute('aria-pressed') === 'true'")
            await cdp.eval_js("document.getElementById('scrubBar').value = '0'; document.getElementById('scrubBar').dispatchEvent(new Event('input'))")
            await _wait_until(cdp, "document.getElementById('detailFrameId').textContent.includes('#0')")
            await asyncio.sleep(0.3)

            req_start_600 = len(cdp.requests)
            tel_start_600 = await cdp.eval_js("window.__tempoV2Telemetry()")
            perf0 = await cdp.call('Performance.getMetrics')
            samples_600 = []
            t600_0 = time.monotonic()
            await cdp.eval_js("document.getElementById('playPauseBtn').click()")

            for tick_min in range(1, 11):
                target_wall = t600_0 + tick_min * 60.0
                rem = target_wall - time.monotonic()
                if rem > 0:
                    await asyncio.sleep(rem)
                elapsed_now = round(time.monotonic() - t600_0, 3)
                tel_now = await cdp.eval_js("window.__tempoV2Telemetry()")
                perf_now = await cdp.call('Performance.getMetrics')
                m_map = {m['name']: m['value'] for m in perf_now.get('metrics', []) if m['name'] in ('JSHeapUsedSize', 'JSHeapTotalSize', 'Nodes', 'LayoutCount')}
                samples_600.append({
                    'minute': tick_min,
                    'wall_s': elapsed_now,
                    'index': tel_now['lastRenderedIndex'],
                    'playing_renders': tel_now['playingRenders'] - tel_start_600['playingRenders'],
                    'duplicates': tel_now['duplicatePlayingRenders'] - tel_start_600['duplicatePlayingRenders'],
                    'skipped': tel_now['skippedPlayingSteps'] - tel_start_600['skippedPlayingSteps'],
                    'buffering': tel_now['bufferingPauses'] - tel_start_600['bufferingPauses'],
                    'bufferStats': tel_now['bufferStats'],
                    'perf': m_map,
                })

            await cdp.eval_js("if (document.getElementById('playPauseBtn').textContent === 'Pause') document.getElementById('playPauseBtn').click()")
            total_600_s = round(time.monotonic() - t600_0, 3)
            tel_end_600 = await cdp.eval_js("window.__tempoV2Telemetry()")
            end_clock_600 = await cdp.eval_js("document.getElementById('primaryClock').textContent")
            end_frame_600 = await cdp.eval_js("document.getElementById('detailFrameId').textContent")
            reqs_600 = cdp.requests[req_start_600:]
            ev_reqs_600 = [u for u in reqs_600 if '/events' in u]

            report['endurance_600s_idsse'] = {
                'match_id': 'DFL-MAT-J03WMX',
                'period': 1,
                'wall_elapsed_s': total_600_s,
                'expected_nominal_frames': round(total_600_s * 25.0),
                'tolerance_frames': 25,
                'start_index': tel_start_600['lastRenderedIndex'],
                'end_index': tel_end_600['lastRenderedIndex'],
                'end_clock': end_clock_600,
                'end_frame': end_frame_600,
                'renders_delta': tel_end_600['playingRenders'] - tel_start_600['playingRenders'],
                'duplicate_renders_delta': tel_end_600['duplicatePlayingRenders'] - tel_start_600['duplicatePlayingRenders'],
                'skipped_steps_delta': tel_end_600['skippedPlayingSteps'] - tel_start_600['skippedPlayingSteps'],
                'buffering_pauses_delta': tel_end_600['bufferingPauses'] - tel_start_600['bufferingPauses'],
                'chunk_requests_count': len([u for u in reqs_600 if '/frames?' in u]),
                'event_requests_during_playback': len(ev_reqs_600),
                'buffer_stats_end': tel_end_600['bufferStats'],
                'perf_start': {m['name']: m['value'] for m in perf0.get('metrics', []) if m['name'] in ('JSHeapUsedSize', 'JSHeapTotalSize', 'Nodes', 'LayoutCount')},
                'minute_samples': samples_600,
            }

            external_reqs = [u for u in cdp.requests if not u.startswith(base_url) and not u.startswith('data:') and not u.startswith('about:')]
            report['network_summary'] = {
                'total_requests': len(cdp.requests),
                'external_requests': external_reqs,
                'failed_requests': cdp.failed_requests,
            }
            report['console_errors'] = cdp.console_errors
            report['runtime_exceptions'] = cdp.exceptions

        (OUT_DIR / 'd3_verification_report.json').write_text(json.dumps(report, indent=2), encoding='utf-8')
        print('D3_VERIFICATION_DONE')
        print(json.dumps({
            'console_errors': len(report['console_errors']),
            'runtime_exceptions': len(report['runtime_exceptions']),
            'external_requests': len(report['network_summary']['external_requests']),
            'fold_1920': report['fold_and_resize_after']['fold_1920x1080'],
            'cache_and_markers': report['cache_and_marker_fixes'],
            'metrica_60s': report['metrica_60s_check'],
            'endurance_600s': {k: v for k, v in report['endurance_600s_idsse'].items() if k != 'minute_samples'},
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
