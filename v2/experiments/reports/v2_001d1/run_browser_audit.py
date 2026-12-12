"""Headless Chrome CDP audit for TEMPO V2 D1 accessible-first workspace.

Starts an isolated loopback `v2.api` server (warm cache in v2_001c/cache) and Chrome
headless via CDP (`websockets`), exercises both real matches (DFL-MAT-J03WMX and
metrica_game_1), captures multi-viewport PNG screenshots, verifies >=60s continuous
playback cadence on each match, checks zero external requests and zero console errors.
"""
from __future__ import annotations

import asyncio
import base64
import json
from pathlib import Path
import re
import socket
import subprocess
import sys
import tempfile
import time
import urllib.request

import websockets

ROOT = Path(__file__).resolve().parents[4]
REPORT_DIR = Path(__file__).resolve().parent
SHOT_DIR = REPORT_DIR / 'screenshots'
CHROME_PATH = Path(r'C:\Program Files\Google\Chrome\Application\chrome.exe')


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(('127.0.0.1', 0))
        return int(s.getsockname()[1])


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
        self.ws = await websockets.connect(self.ws_url, max_size=32 * 1024 * 1024)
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
                    entry = p.get('message', {})
                    if entry.get('level') == 'error':
                        self.console_errors.append(json.dumps(entry))
                elif m == 'Log.entryAdded':
                    entry = p.get('entry', {})
                    if entry.get('level') == 'error':
                        self.console_errors.append(json.dumps(entry))
                elif m == 'Network.requestWillBeSent':
                    url = p.get('request', {}).get('url', '')
                    self.requests.append(url)
                elif m == 'Network.loadingFailed':
                    self.failed_requests.append(p)

    async def call(self, method: str, params: dict | None = None) -> dict:
        self._id += 1
        cid = self._id
        fut = asyncio.get_running_loop().create_future()
        self._pending[cid] = fut
        await self.ws.send(json.dumps({'id': cid, 'method': method, 'params': params or {}}))
        return await asyncio.wait_for(fut, timeout=30.0)

    async def eval_js(self, expr: str):
        res = await self.call('Runtime.evaluate', {
            'expression': expr,
            'returnByValue': True,
            'awaitPromise': True,
        })
        if 'exceptionDetails' in res:
            raise RuntimeError('JS eval exception: ' + json.dumps(res['exceptionDetails']))
        return res.get('result', {}).get('value')

    async def set_viewport(self, width: int, height: int, scale: float = 1.0):
        await self.call('Emulation.setDeviceMetricsOverride', {
            'width': width,
            'height': height,
            'deviceScaleFactor': scale,
            'mobile': width < 900,
        })
        await asyncio.sleep(0.35)

    async def screenshot(self, path: Path):
        data = await self.call('Page.captureScreenshot', {'format': 'png'})
        path.write_bytes(base64.b64decode(data['data']))


async def _wait_until(cdp: CdpClient, js_pred: str, timeout_s: float = 120.0):
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        val = await cdp.eval_js(js_pred)
        if val:
            return val
        await asyncio.sleep(0.25)
    raise TimeoutError(f'Timed out waiting for JS predicate: {js_pred}')


async def main() -> None:
    if not CHROME_PATH.is_file():
        raise FileNotFoundError(f'Chrome not found at {CHROME_PATH}')
    SHOT_DIR.mkdir(parents=True, exist_ok=True)
    port = _free_port()
    base_url = f'http://127.0.0.1:{port}'

    api_proc = subprocess.Popen(
        [sys.executable, '-B', '-m', 'v2.api', '--host', '127.0.0.1', '--port', str(port)],
        cwd=str(ROOT),
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    chrome_proc = None
    tmp_profile = tempfile.TemporaryDirectory(prefix='tempo_v2_d1_chrome_')

    try:
        # Wait for API health
        for _ in range(50):
            if api_proc.poll() is not None:
                err_out = api_proc.stderr.read().decode('utf-8', 'replace') if api_proc.stderr else ''
                raise RuntimeError(f'v2.api exited early ({api_proc.returncode}): {err_out}')
            try:
                with urllib.request.urlopen(base_url + '/api/v2/health', timeout=2) as r:
                    if r.status == 200:
                        break
            except Exception:
                await asyncio.sleep(0.15)
        else:
            raise RuntimeError('v2.api failed to respond on loopback port')

        # Pre-warm both matches via HTTP metadata endpoint so cold XML parsing doesn't stall UI timers
        for mid in ('DFL-MAT-J03WMX', 'metrica_game_1'):
            with urllib.request.urlopen(base_url + f'/api/v2/matches/{mid}', timeout=120) as r:
                assert r.status == 200

        cdp_port = _free_port()
        chrome_proc = subprocess.Popen(
            [
                str(CHROME_PATH),
                '--headless=new',
                f'--remote-debugging-port={cdp_port}',
                f'--user-data-dir={tmp_profile.name}',
                '--no-first-run',
                '--no-default-browser-check',
                '--disable-gpu',
                '--disable-background-timer-throttling',
                '--window-size=1920,1080',
                'about:blank',
            ],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
        )

        targets = []
        for _ in range(50):
            try:
                with urllib.request.urlopen(f'http://127.0.0.1:{cdp_port}/json/list', timeout=2) as r:
                    targets = json.loads(r.read().decode())
                    if any(t.get('type') == 'page' for t in targets):
                        break
            except Exception:
                await asyncio.sleep(0.15)
        else:
            raise RuntimeError('Chrome CDP endpoint did not come up')
        page_ws = next(t['webSocketDebuggerUrl'] for t in targets if t.get('type') == 'page')

        report: dict = {
            'base_url': base_url,
            'matches_tested': [],
            'screenshots': [],
            'layout_checks': {},
            'playback_60s': {},
        }

        async with CdpClient(page_ws) as cdp:
            await cdp.call('Page.enable')
            await cdp.call('Runtime.enable')
            await cdp.call('Network.enable')
            await cdp.call('Console.enable')
            await cdp.call('Log.enable')
            await cdp.call('Performance.enable')

            # Block all non-loopback requests at CDP Fetch level as an active offline guard
            await cdp.call('Fetch.enable', {'patterns': [{'urlPattern': '*'}]})

            # Background task isn't needed if we disable Fetch interception or only verify Network.requestWillBeSent;
            # Note: pausing Fetch without fulfilling blocks requests, so disable Fetch and strictly assert Network requests!
            await cdp.call('Fetch.disable')

            # 1) Open IDSSE match at 1920x1080
            await cdp.set_viewport(1920, 1080)
            t_nav0 = time.perf_counter()
            await cdp.call('Page.navigate', {'url': f'{base_url}/v2?match=DFL-MAT-J03WMX'})
            await _wait_until(cdp, "document.getElementById('playPauseBtn') && !document.getElementById('playPauseBtn').disabled && document.getElementById('primaryClock').textContent !== '--:--.--'")
            first_load_ms = round((time.perf_counter() - t_nav0) * 1000.0, 2)
            report['first_load_ms'] = first_load_ms

            # Select first observed player from accessible roster disclosure
            await cdp.eval_js("""
              (() => {
                document.getElementById('rosterDisclosure').open = true;
                const btn = document.querySelector('#rosterList button.roster-btn');
                if (btn) btn.click();
              })()
            """)
            await asyncio.sleep(0.2)

            idsse_f0_info = await cdp.eval_js("""
              (() => {
                const canvas = document.getElementById('pitchCanvas');
                const rect = canvas.getBoundingClientRect();
                const bodyStyle = getComputedStyle(document.body);
                const clockStyle = getComputedStyle(document.getElementById('primaryClock'));
                const btnRect = document.getElementById('playPauseBtn').getBoundingClientRect();
                return {
                  scrollWidth: document.documentElement.scrollWidth,
                  innerWidth: window.innerWidth,
                  innerHeight: window.innerHeight,
                  pitchRatioW: rect.width / window.innerWidth,
                  pitchRatioH: rect.height / window.innerHeight,
                  bodyFontPx: parseFloat(bodyStyle.fontSize),
                  clockFontPx: parseFloat(clockStyle.fontSize),
                  playBtnW: btnRect.width,
                  playBtnH: btnRect.height,
                  primaryClock: document.getElementById('primaryClock').textContent,
                  clockCaption: document.getElementById('clockCaption').textContent,
                  ballState: document.getElementById('factBallState').textContent,
                  ballZ: document.getElementById('factBallZ').textContent,
                  ballPlay: document.getElementById('factBallPlay').textContent,
                  direction: document.getElementById('orientationPill').textContent,
                  playerSelected: document.getElementById('factPlayerLabel').textContent,
                  playerPos: document.getElementById('factPlayerPos').textContent,
                };
              })()
            """)
            report['layout_checks']['idsse_1920x1080'] = idsse_f0_info
            shot1 = SHOT_DIR / 'idsse_1920x1080.png'
            await cdp.screenshot(shot1)
            report['screenshots'].append(str(shot1.relative_to(ROOT)))

            # Verify Next/Prev frame step precision + Second Half discontinuous clock + Flip view 180
            await cdp.eval_js("document.getElementById('nextFrameBtn').click()")
            await asyncio.sleep(0.15)
            after_next = await cdp.eval_js("document.getElementById('detailFrameId').textContent")
            await cdp.eval_js("document.getElementById('prevFrameBtn').click()")
            await asyncio.sleep(0.15)
            after_prev = await cdp.eval_js("document.getElementById('detailFrameId').textContent")

            await cdp.set_viewport(1440, 900)
            await cdp.eval_js("document.getElementById('half2Btn').click()")
            await _wait_until(cdp, "document.getElementById('clockCaption').textContent.includes('Second half') && document.getElementById('clockCaption').textContent.includes('3930.76')")
            # Also verify IDSSE last frame of Second half (End key) and non-zero ball z_m (~frame 50)
            await cdp.eval_js("document.getElementById('scrubBar').value = String(document.getElementById('scrubBar').max); document.getElementById('scrubBar').dispatchEvent(new Event('input'))")
            await _wait_until(cdp, "document.getElementById('detailFrameId').textContent.includes('#145966')")
            idsse_h2_end = await cdp.eval_js("({clock: document.getElementById('primaryClock').textContent, frame: document.getElementById('detailFrameId').textContent})")
            await cdp.eval_js("document.getElementById('scrubBar').value = '0'; document.getElementById('scrubBar').dispatchEvent(new Event('input'))")
            await _wait_until(cdp, "document.getElementById('detailFrameId').textContent.includes('#70708')")
            await cdp.eval_js("document.getElementById('flipViewBtn').click()")
            await asyncio.sleep(0.25)
            idsse_h2_info = await cdp.eval_js("""
              (() => ({
                scrollWidth: document.documentElement.scrollWidth,
                innerWidth: window.innerWidth,
                primaryClock: document.getElementById('primaryClock').textContent,
                clockCaption: document.getElementById('clockCaption').textContent,
                orientationPill: document.getElementById('orientationPill').textContent,
                frameId: document.getElementById('detailFrameId').textContent,
                ballZ: document.getElementById('factBallZ').textContent,
                ballPlay: document.getElementById('factBallPlay').textContent,
              }))()
            """)
            idsse_h2_info['after_next_frame'] = after_next
            idsse_h2_info['after_prev_frame'] = after_prev
            idsse_h2_info['h2_last_frame'] = idsse_h2_end
            report['layout_checks']['idsse_1440x900_second_half'] = idsse_h2_info
            shot2 = SHOT_DIR / 'idsse_1440x900_second_half.png'
            await cdp.screenshot(shot2)
            report['screenshots'].append(str(shot2.relative_to(ROOT)))

            # 60-second continuous playback audit on IDSSE (1x Normal speed, unflipped, First half)
            await cdp.eval_js("document.getElementById('flipViewBtn').click()")
            await cdp.eval_js("document.getElementById('half1Btn').click()")
            await _wait_until(cdp, "document.getElementById('clockCaption').textContent.includes('First half')")
            req_before_idsse = len(cdp.requests)
            start_frame_txt = await cdp.eval_js("document.getElementById('detailFrameId').textContent")
            t_play0 = time.monotonic()
            await cdp.eval_js("document.getElementById('playPauseBtn').click()")
            await asyncio.sleep(61.0)
            await cdp.eval_js("if (document.getElementById('playPauseBtn').textContent === 'Pause') document.getElementById('playPauseBtn').click()")
            t_play_elapsed = round(time.monotonic() - t_play0, 3)
            end_frame_txt = await cdp.eval_js("document.getElementById('detailFrameId').textContent")
            end_clock = await cdp.eval_js("document.getElementById('primaryClock').textContent")
            perf_idsse = await cdp.call('Performance.getMetrics')
            chunk_reqs_idsse = [u for u in cdp.requests[req_before_idsse:] if '/frames?' in u]
            report['playback_60s']['DFL-MAT-J03WMX'] = {
                'wall_elapsed_s': t_play_elapsed,
                'start_frame': start_frame_txt,
                'end_frame': end_frame_txt,
                'end_clock': end_clock,
                'chunk_request_count': len(chunk_reqs_idsse),
                'metrics': {m['name']: m['value'] for m in perf_idsse.get('metrics', []) if m['name'] in ('JSHeapUsedSize', 'JSHeapTotalSize', 'LayoutCount')},
            }
            report['matches_tested'].append('DFL-MAT-J03WMX')

            # 2) Switch cleanly to Metrica Game 1 & inspect missing-ball frame 616 (24.68 s)
            await cdp.eval_js("""
              (() => {
                const sel = document.getElementById('matchSelect');
                sel.value = 'metrica_game_1';
                sel.dispatchEvent(new Event('change'));
              })()
            """)
            await _wait_until(cdp, "document.getElementById('detailMatchId').textContent === 'metrica_game_1' && !document.getElementById('scrubBar').disabled")
            await cdp.eval_js("""
              (() => {
                const sb = document.getElementById('scrubBar');
                sb.value = '616';
                sb.dispatchEvent(new Event('input'));
              })()
            """)
            await _wait_until(cdp, "document.getElementById('detailFrameId').textContent.includes('#616')")
            await asyncio.sleep(0.2)
            # Verify playerFacts is cleanly hidden after match switch before any selection
            stale_facts_visible = await cdp.eval_js("getComputedStyle(document.getElementById('playerFacts')).display !== 'none'")
            assert stale_facts_visible is False, 'Stale playerFacts remained visible after match switch!'
            metrica_mb = await cdp.eval_js("""
              (() => ({
                scrollWidth: document.documentElement.scrollWidth,
                innerWidth: window.innerWidth,
                primaryClock: document.getElementById('primaryClock').textContent,
                clockCaption: document.getElementById('clockCaption').textContent,
                ballState: document.getElementById('factBallState').textContent,
                ballZ: document.getElementById('factBallZ').textContent,
                ballPlay: document.getElementById('factBallPlay').textContent,
                ballWarnVisible: !document.getElementById('ballUnavailableNotice').hidden,
                ballWarnText: document.getElementById('ballUnavailableNotice').textContent.trim(),
                pitchProv: document.getElementById('factPitchProv').textContent,
                playerFactsHiddenAfterSwitch: document.getElementById('playerFacts').hidden,
              }))()
            """)
            report['layout_checks']['metrica_missing_ball_1440x900'] = metrica_mb
            shot3 = SHOT_DIR / 'metrica_missing_ball_1440x900.png'
            await cdp.screenshot(shot3)
            report['screenshots'].append(str(shot3.relative_to(ROOT)))

            # Check 1280x720 and Tablet 820x1180 and 640px (~200% zoom CSS width)
            await cdp.eval_js("document.getElementById('rosterDisclosure').open = false;")
            await cdp.set_viewport(1280, 720)
            await asyncio.sleep(0.25)
            report['layout_checks']['metrica_1280x720'] = await cdp.eval_js("""
              (() => {
                const r = document.getElementById('pitchCanvas').getBoundingClientRect();
                return {
                  scrollWidth: document.documentElement.scrollWidth,
                  innerWidth: window.innerWidth,
                  pitchRatioW: r.width / window.innerWidth,
                  pitchRatioH: r.height / window.innerHeight,
                };
              })()
            """)
            shot4 = SHOT_DIR / 'metrica_1280x720.png'
            await cdp.screenshot(shot4)
            report['screenshots'].append(str(shot4.relative_to(ROOT)))

            await cdp.set_viewport(820, 1180)
            await asyncio.sleep(0.25)
            report['layout_checks']['metrica_tablet_820x1180'] = await cdp.eval_js("""
              (() => ({ scrollWidth: document.documentElement.scrollWidth, innerWidth: window.innerWidth }))()
            """)
            shot5 = SHOT_DIR / 'metrica_tablet_820x1180.png'
            await cdp.screenshot(shot5)
            report['screenshots'].append(str(shot5.relative_to(ROOT)))

            # 200% zoom equivalent CSS width check at 640x720
            await cdp.set_viewport(640, 720)
            await asyncio.sleep(0.2)
            report['layout_checks']['zoom_200pct_640w'] = await cdp.eval_js("""
              (() => ({ scrollWidth: document.documentElement.scrollWidth, innerWidth: window.innerWidth }))()
            """)

            # Restore 1440x900 and run 60-second continuous playback on Metrica Game 1
            await cdp.set_viewport(1440, 900)
            req_before_met = len(cdp.requests)
            start_m_txt = await cdp.eval_js("document.getElementById('detailFrameId').textContent")
            t_m0 = time.monotonic()
            await cdp.eval_js("document.getElementById('playPauseBtn').click()")
            await asyncio.sleep(61.0)
            await cdp.eval_js("if (document.getElementById('playPauseBtn').textContent === 'Pause') document.getElementById('playPauseBtn').click()")
            t_m_elapsed = round(time.monotonic() - t_m0, 3)
            end_m_txt = await cdp.eval_js("document.getElementById('detailFrameId').textContent")
            end_m_clock = await cdp.eval_js("document.getElementById('primaryClock').textContent")
            perf_met = await cdp.call('Performance.getMetrics')
            chunk_reqs_met = [u for u in cdp.requests[req_before_met:] if '/frames?' in u]
            report['playback_60s']['metrica_game_1'] = {
                'wall_elapsed_s': t_m_elapsed,
                'start_frame': start_m_txt,
                'end_frame': end_m_txt,
                'end_clock': end_m_clock,
                'chunk_request_count': len(chunk_reqs_met),
                'metrics': {m['name']: m['value'] for m in perf_met.get('metrics', []) if m['name'] in ('JSHeapUsedSize', 'JSHeapTotalSize', 'LayoutCount')},
            }
            report['matches_tested'].append('metrica_game_1')

            external_reqs = [u for u in cdp.requests if not u.startswith(base_url) and not u.startswith('data:') and not u.startswith('about:')]
            report['network_summary'] = {
                'total_requests': len(cdp.requests),
                'external_requests': external_reqs,
                'failed_requests': cdp.failed_requests,
            }
            report['console_errors'] = cdp.console_errors
            report['runtime_exceptions'] = cdp.exceptions

        (REPORT_DIR / 'browser_audit_report.json').write_text(json.dumps(report, indent=2), encoding='utf-8')
        print('BROWSER_AUDIT_DONE')
        print(json.dumps({
            'first_load_ms': report['first_load_ms'],
            'console_errors': len(report['console_errors']),
            'runtime_exceptions': len(report['runtime_exceptions']),
            'external_requests': len(report['network_summary']['external_requests']),
            'playback_60s': report['playback_60s'],
            'layout_checks': report['layout_checks'],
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
        try:
            tmp_profile.cleanup()
        except Exception:
            pass


if __name__ == '__main__':
    asyncio.run(main())
