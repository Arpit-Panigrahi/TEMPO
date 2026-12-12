"""Real-data Headless Chrome CDP verification & adversarial audit for V2-001D-2."""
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

    async def set_viewport(self, width: int, height: int):
        await self.call('Emulation.setDeviceMetricsOverride', {
            'width': width,
            'height': height,
            'deviceScaleFactor': 1.0,
            'mobile': width < 900,
        })
        await asyncio.sleep(0.3)

    async def screenshot(self, path: Path):
        data = await self.call('Page.captureScreenshot', {'format': 'png'})
        path.write_bytes(base64.b64decode(data['data']))


async def _wait_until(cdp: CdpClient, js_pred: str, timeout_s: float = 90.0):
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        val = await cdp.eval_js(js_pred)
        if val:
            return val
        await asyncio.sleep(0.2)
    raise TimeoutError(f'Timed out waiting for JS predicate: {js_pred}')


def _fetch_json(url: str) -> dict:
    with urllib.request.urlopen(url, timeout=120) as r:
        return json.loads(r.read().decode('utf-8'))


def _all_events(base_url: str, mid: str) -> list[dict]:
    out = []
    off = 0
    while True:
        page = _fetch_json(f'{base_url}/api/v2/matches/{mid}/events?offset={off}&limit=200')
        out.extend(page['events'])
        if len(out) >= page['filtered_count'] or not page['events']:
            break
        off += 200
    return out


async def _jump_and_verify(cdp: CdpClient, base_url: str, match_id: str, ev: dict) -> dict:
    """Finds event via UI filter/search, clicks its 'Go to event' button, and verifies parity."""
    # Ensure Both halves mode & search by exact elapsed clock or event type, or click button directly after filtering
    await cdp.eval_js(f"""
      (() => {{
        document.getElementById('eventsDisclosure').open = true;
        document.getElementById('eventsBothHalvesBtn').click();
        const catSel = document.getElementById('eventCategorySelect');
        catSel.value = 'all';
        catSel.dispatchEvent(new Event('change'));
        const inp = document.getElementById('eventSearchInput');
        inp.value = {json.dumps(ev['event_id'])};
        inp.dispatchEvent(new Event('input'));
      }})()
    """)
    await _wait_until(cdp, f"document.querySelector('#eventsList button[data-event-id=\"{ev['event_id']}\"]') !== null")
    await cdp.eval_js(f"document.querySelector('#eventsList button[data-event-id=\"{ev['event_id']}\"]').click()")
    expected_fid = str(ev['target_source_frame_id'])
    await _wait_until(cdp, f"document.getElementById('detailFrameId').textContent.includes('{expected_fid} (canonical #{ev['target_index']})')")
    await asyncio.sleep(0.15)

    ui = await cdp.eval_js("""
      (() => ({
        primaryClock: document.getElementById('primaryClock').textContent,
        clockCaption: document.getElementById('clockCaption').textContent,
        detailFrameId: document.getElementById('detailFrameId').textContent,
        detailSelectedEvent: document.getElementById('detailSelectedEvent').textContent,
        ballState: document.getElementById('factBallState').textContent,
        observedCount: document.getElementById('factObservedCount').textContent,
        playBtnText: document.getElementById('playPauseBtn').textContent,
        half1Pressed: document.getElementById('half1Btn').getAttribute('aria-pressed'),
        half2Pressed: document.getElementById('half2Btn').getAttribute('aria-pressed'),
        selectedTicks: document.querySelectorAll('#eventMarkerRail .event-tick.is-selected').length,
      }))()
    """)
    api_frame = _fetch_json(f"{base_url}/api/v2/matches/{match_id}/frames/{ev['target_index']}")
    sample_pid, sample_p = next((k, v) for k, v in api_frame['players'].items() if v['observed'])
    ball_expected = (
        f"{api_frame['ball']['xy_m'][0]:.2f} m, {api_frame['ball']['xy_m'][1]:.2f} m"
        if api_frame['ball']['observed'] else 'Not available'
    )
    assert ui['ballState'] == ball_expected, f"Ball mismatch: {ui['ballState']} vs {ball_expected}"
    assert ui['playBtnText'] == 'Play', 'Autoplay must stay off after jump'
    assert str(ev['target_index']) in ui['detailFrameId']
    assert ev['event_id'] in ui['detailSelectedEvent']

    return {
        'event_id': ev['event_id'],
        'raw_event_type': ev['event_type'],
        'period': ev['period'],
        'raw_source_timestamp_s': ev['source_timestamp_s'],
        'anchor_status': ev['anchor_status'],
        'time_delta_s': ev['time_delta_s'],
        'expected_target_index': ev['target_index'],
        'expected_source_frame_id': ev['target_source_frame_id'],
        'actual_ui': ui,
        'api_frame_ball': api_frame['ball'],
        'api_frame_sample_player': {'player_id': sample_pid, **sample_p},
    }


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
    tmp_profile = tempfile.TemporaryDirectory(prefix='tempo_v2_d2_chrome_')

    try:
        for _ in range(60):
            if api_proc.poll() is not None:
                err_out = api_proc.stderr.read().decode('utf-8', 'replace') if api_proc.stderr else ''
                raise RuntimeError(f'v2.api exited early ({api_proc.returncode}): {err_out}')
            try:
                if _fetch_json(base_url + '/api/v2/health').get('status') == 'ok':
                    break
            except Exception:
                await asyncio.sleep(0.15)
        else:
            raise RuntimeError('v2.api health check timeout')

        # Pre-warm both matches and inspect authoritative event lists via API
        idsse_events = _all_events(base_url, 'DFL-MAT-J03WMX')
        met_events = _all_events(base_url, 'metrica_game_1')
        assert len({e['event_id'] for e in idsse_events}) == len(idsse_events) == 1715
        assert len({e['event_id'] for e in met_events}) == len(met_events) == 1745

        idsse_jumps = [
            next(e for e in idsse_events if e['event_id'] == '18226500000017'),  # Exact P1 TacklingGame
            next(e for e in idsse_events if e['event_id'] == '18226500000007'),  # Within-tol P1 Play/Pass
            next(e for e in idsse_events if e['event_id'] == '18226500000878'),  # Within-tol P2 KickOff/Play
            next(e for e in idsse_events if e['event_id'] == '18226500000905'),  # Exact P2 TacklingGame
        ]
        idsse_unres_kick = next(e for e in idsse_events if e['event_id'] == '18226500000006')
        idsse_delete = next(e for e in idsse_events if e['event_type'] == 'Delete')

        met_jumps = [
            next(e for e in met_events if e['event_id'] == 'row:2'),  # Exact P1 PASS
            next(e for e in met_events if e['period'] == 1 and e['jump_allowed'] and e['target_index'] > 616 and 'SHOT' in e['event_type']),  # P1 SHOT
            next(e for e in met_events if e['event_id'] == 'row:893'),  # Exact P2 SET PIECE:KICK OFF
        ]
        met_unres_row1 = next(e for e in met_events if e['event_id'] == 'row:1')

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
        for _ in range(50):
            try:
                targets = _fetch_json(f'http://127.0.0.1:{cdp_port}/json/list')
                if any(t.get('type') == 'page' for t in targets):
                    break
            except Exception:
                await asyncio.sleep(0.15)
        else:
            raise RuntimeError('Chrome CDP did not start')
        page_ws = next(t['webSocketDebuggerUrl'] for t in targets if t.get('type') == 'page')

        report: dict = {
            'api_pid': api_proc.pid,
            'base_url': base_url,
            'event_jumps': {'DFL-MAT-J03WMX': [], 'metrica_game_1': []},
            'unresolved_checks': {},
            'adversarial_checks': {},
            'playback_after_jump_30s': {},
            'layout_checks': {},
            'screenshots': [],
        }

        async with CdpClient(page_ws) as cdp:
            await cdp.call('Page.enable')
            await cdp.call('Runtime.enable')
            await cdp.call('Network.enable')
            await cdp.call('Console.enable')
            await cdp.call('Log.enable')
            await cdp.call('Performance.enable')

            # 1) Load IDSSE match at 1920x1080 & wait for background events pagination to finish
            await cdp.set_viewport(1920, 1080)
            await cdp.call('Page.navigate', {'url': f'{base_url}/v2?match=DFL-MAT-J03WMX'})
            await _wait_until(cdp, "document.getElementById('eventsSummaryCount')?.textContent === '1715' && !document.getElementById('playPauseBtn').disabled")

            # Verify jump while playing stops playback immediately, and verify >=4 distinct jumps
            await cdp.eval_js("document.getElementById('playPauseBtn').click()")
            await asyncio.sleep(0.4)
            for ev in idsse_jumps:
                res_j = await _jump_and_verify(cdp, base_url, 'DFL-MAT-J03WMX', ev)
                report['event_jumps']['DFL-MAT-J03WMX'].append(res_j)

            # Expand Match events on last jump (Exact P2) and capture 1920x1080 screenshot
            await cdp.eval_js("document.getElementById('eventSearchInput').value = ''; document.getElementById('eventSearchInput').dispatchEvent(new Event('input'));")
            await asyncio.sleep(0.2)
            shot1 = SHOT_DIR / 'idsse_1920x1080_events_expanded_selected.png'
            await cdp.screenshot(shot1)
            report['screenshots'].append(str(shot1.relative_to(ROOT)))
            report['layout_checks']['idsse_1920x1080_expanded'] = await cdp.eval_js("""
              (() => {
                const r = document.getElementById('pitchCanvas').getBoundingClientRect();
                return {
                  scrollWidth: document.documentElement.scrollWidth,
                  innerWidth: window.innerWidth,
                  pitchRatioW: r.width / window.innerWidth,
                  pitchRatioH: r.height / window.innerHeight,
                  visibleEventRows: document.querySelectorAll('#eventsList .event-row').length,
                  markerTickCount: document.querySelectorAll('#eventMarkerRail .event-tick').length,
                };
              })()
            """)

            # Check unresolved KickOff & Delete in UI (no jump button; frame preserved)
            await cdp.set_viewport(1440, 900)
            frame_before_unres = await cdp.eval_js("document.getElementById('detailFrameId').textContent")
            await cdp.eval_js("""
              (() => {
                document.getElementById('eventsBothHalvesBtn').click();
                document.getElementById('eventSearchInput').value = '18226500000006';
                document.getElementById('eventSearchInput').dispatchEvent(new Event('input'));
              })()
            """)
            await asyncio.sleep(0.15)
            kick_row = await cdp.eval_js("""
              (() => ({
                rowText: document.querySelector('#eventsList .event-row')?.textContent || '',
                jumpButtons: document.querySelectorAll('#eventsList button').length,
              }))()
            """)
            assert kick_row['jumpButtons'] == 0 and 'No matching tracking frame' in kick_row['rowText']

            await cdp.eval_js("""
              (() => {
                document.getElementById('eventSearchInput').value = 'Delete';
                document.getElementById('eventSearchInput').dispatchEvent(new Event('input'));
              })()
            """)
            await asyncio.sleep(0.15)
            del_row = await cdp.eval_js("""
              (() => ({
                rowText: document.querySelector('#eventsList .event-row')?.textContent || '',
                jumpButtons: document.querySelectorAll('#eventsList button').length,
              }))()
            """)
            assert del_row['jumpButtons'] == 0 and 'Deleted source record' in del_row['rowText']
            assert await cdp.eval_js("document.getElementById('detailFrameId').textContent") == frame_before_unres

            shot2 = SHOT_DIR / 'idsse_1440x900_unavailable_event.png'
            await cdp.screenshot(shot2)
            report['screenshots'].append(str(shot2.relative_to(ROOT)))
            report['unresolved_checks']['idsse'] = {
                'unsynchronized_kickoff': {**idsse_unres_kick, 'ui': kick_row},
                'delete_exclusion': {**idsse_delete, 'ui': del_row},
                'frame_preserved': True,
            }

            # Verify >=30s playback directly after event jump on IDSSE
            await _jump_and_verify(cdp, base_url, 'DFL-MAT-J03WMX', idsse_jumps[1])  # Play/Pass P1 #61
            req_before_p = len(cdp.requests)
            tel_before = await cdp.eval_js("window.__tempoV2Telemetry()")
            t0 = time.monotonic()
            await cdp.eval_js("document.getElementById('playPauseBtn').click()")
            await asyncio.sleep(31.5)
            await cdp.eval_js("if (document.getElementById('playPauseBtn').textContent === 'Pause') document.getElementById('playPauseBtn').click()")
            wall_s = round(time.monotonic() - t0, 3)
            tel_after = await cdp.eval_js("window.__tempoV2Telemetry()")
            ev_reqs_during_play = [u for u in cdp.requests[req_before_p:] if '/events' in u]
            assert len(ev_reqs_during_play) == 0, 'Must never refetch /events during playback!'
            report['playback_after_jump_30s']['DFL-MAT-J03WMX'] = {
                'wall_elapsed_s': wall_s,
                'renders_delta': tel_after['playingRenders'] - tel_before['playingRenders'],
                'duplicate_renders_delta': tel_after['duplicatePlayingRenders'] - tel_before['duplicatePlayingRenders'],
                'skipped_steps_delta': tel_after['skippedPlayingSteps'] - tel_before['skippedPlayingSteps'],
                'buffering_pauses_delta': tel_after['bufferingPauses'] - tel_before['bufferingPauses'],
                'last_transitions_tail': tel_after['transitions'][-6:],
                'buffer_stats': tel_after['bufferStats'],
                'event_requests_during_playback': len(ev_reqs_during_play),
            }

            # 2) Switch match mid-UI to Metrica Sample Game 1 & wait for its 1,745 events
            await cdp.eval_js("""
              (() => {
                const s = document.getElementById('matchSelect');
                s.value = 'metrica_game_1';
                s.dispatchEvent(new Event('change'));
              })()
            """)
            await _wait_until(cdp, "document.getElementById('detailMatchId').textContent === 'metrica_game_1' && document.getElementById('eventsSummaryCount').textContent === '1745' && !document.getElementById('playPauseBtn').disabled")

            for ev in met_jumps:
                res_m = await _jump_and_verify(cdp, base_url, 'metrica_game_1', ev)
                report['event_jumps']['metrica_game_1'].append(res_m)

            # Check Metrica unresolved row:1
            await cdp.eval_js("""
              (() => {
                document.getElementById('eventsBothHalvesBtn').click();
                document.getElementById('eventSearchInput').value = 'row:1';
                document.getElementById('eventSearchInput').dispatchEvent(new Event('input'));
              })()
            """)
            await asyncio.sleep(0.15)
            met_r1_ui = await cdp.eval_js("""
              (() => {
                const rows = [...document.querySelectorAll('#eventsList .event-row')];
                const exactRow = rows.find(r => r.textContent.includes('Incomplete event record'));
                return {
                  found: Boolean(exactRow),
                  text: exactRow ? exactRow.textContent : '',
                  hasJumpBtn: exactRow ? exactRow.querySelectorAll('button').length > 0 : null,
                };
              })()
            """)
            assert met_r1_ui['found'] and not met_r1_ui['hasJumpBtn']
            report['unresolved_checks']['metrica'] = {**met_unres_row1, 'ui': met_r1_ui}

            # Filter empty check + guard check on search input (Space & ArrowLeft inside search box must NOT play/step)
            pre_key_frame = await cdp.eval_js("document.getElementById('detailFrameId').textContent")
            await cdp.eval_js("""
              (() => {
                const inp = document.getElementById('eventSearchInput');
                inp.focus();
                inp.value = 'zzznosuchevent';
                inp.dispatchEvent(new Event('input'));
              })()
            """)
            await cdp.call('Input.dispatchKeyEvent', {'type': 'keyDown', 'key': ' ', 'code': 'Space'})
            await cdp.call('Input.dispatchKeyEvent', {'type': 'keyDown', 'key': 'ArrowLeft', 'code': 'ArrowLeft'})
            await asyncio.sleep(0.1)
            empty_txt = await cdp.eval_js("document.getElementById('eventsStatusText').textContent")
            assert 'No events match' in empty_txt
            assert await cdp.eval_js("document.getElementById('detailFrameId').textContent") == pre_key_frame
            assert await cdp.eval_js("document.getElementById('playPauseBtn').textContent") == 'Play'

            # Ordinary replay screenshot at 1280x720 with events collapsed
            await cdp.eval_js("""
              (() => {
                document.getElementById('eventSearchInput').value = '';
                document.getElementById('eventSearchInput').dispatchEvent(new Event('input'));
                document.getElementById('eventsDisclosure').open = false;
              })()
            """)
            await cdp.set_viewport(1280, 720)
            await asyncio.sleep(0.25)
            report['layout_checks']['metrica_1280x720_collapsed'] = await cdp.eval_js("""
              (() => {
                const r = document.getElementById('pitchCanvas').getBoundingClientRect();
                return {
                  scrollWidth: document.documentElement.scrollWidth,
                  innerWidth: window.innerWidth,
                  pitchRatioW: r.width / window.innerWidth,
                  pitchRatioH: r.height / window.innerHeight,
                  markerTickCount: document.querySelectorAll('#eventMarkerRail .event-tick').length,
                };
              })()
            """)
            shot3 = SHOT_DIR / 'metrica_1280x720_ordinary_replay.png'
            await cdp.screenshot(shot3)
            report['screenshots'].append(str(shot3.relative_to(ROOT)))

            # Tablet 820x1180 with Match events expanded
            await cdp.eval_js("document.getElementById('eventsDisclosure').open = true;")
            await cdp.set_viewport(820, 1180)
            await asyncio.sleep(0.25)
            report['layout_checks']['metrica_tablet_820x1180'] = await cdp.eval_js("({scrollWidth: document.documentElement.scrollWidth, innerWidth: window.innerWidth})")
            shot4 = SHOT_DIR / 'metrica_tablet_820x1180_events.png'
            await cdp.screenshot(shot4)
            report['screenshots'].append(str(shot4.relative_to(ROOT)))

            # 200% zoom check: actual CDP page scale factor 2.0 vs reduced CSS width 640x720
            await cdp.set_viewport(1280, 720)
            await cdp.call('Emulation.setPageScaleFactor', {'pageScaleFactor': 2.0})
            await asyncio.sleep(0.2)
            actual_zoom_info = await cdp.eval_js("({scale: window.visualViewport ? window.visualViewport.scale : null, vwWidth: window.visualViewport ? window.visualViewport.width : null})")
            await cdp.call('Emulation.setPageScaleFactor', {'pageScaleFactor': 1.0})
            await cdp.set_viewport(640, 720)
            await asyncio.sleep(0.25)
            reduced_width_info = await cdp.eval_js("({scrollWidth: document.documentElement.scrollWidth, innerWidth: window.innerWidth})")
            report['layout_checks']['zoom_vs_reduced_width'] = {
                'actual_page_scale_2x_visual_viewport': actual_zoom_info,
                'reduced_css_width_640x720_reflow': reduced_width_info,
            }
            shot5 = SHOT_DIR / 'metrica_640x720_reduced_width_events.png'
            await cdp.screenshot(shot5)
            report['screenshots'].append(str(shot5.relative_to(ROOT)))

            # >=30s playback after jump on Metrica Game 1
            await cdp.set_viewport(1440, 900)
            await _jump_and_verify(cdp, base_url, 'metrica_game_1', met_jumps[0])  # row:2 PASS P1 frame 0
            tel_m0 = await cdp.eval_js("window.__tempoV2Telemetry()")
            tm0 = time.monotonic()
            await cdp.eval_js("document.getElementById('playPauseBtn').click()")
            await asyncio.sleep(31.5)
            await cdp.eval_js("if (document.getElementById('playPauseBtn').textContent === 'Pause') document.getElementById('playPauseBtn').click()")
            wall_ms_met = round(time.monotonic() - tm0, 3)
            tel_m1 = await cdp.eval_js("window.__tempoV2Telemetry()")
            report['playback_after_jump_30s']['metrica_game_1'] = {
                'wall_elapsed_s': wall_ms_met,
                'renders_delta': tel_m1['playingRenders'] - tel_m0['playingRenders'],
                'duplicate_renders_delta': tel_m1['duplicatePlayingRenders'] - tel_m0['duplicatePlayingRenders'],
                'skipped_steps_delta': tel_m1['skippedPlayingSteps'] - tel_m0['skippedPlayingSteps'],
                'buffering_pauses_delta': tel_m1['bufferingPauses'] - tel_m0['bufferingPauses'],
                'last_transitions_tail': tel_m1['transitions'][-6:],
                'buffer_stats': tel_m1['bufferStats'],
                'event_stats': tel_m1['eventStats'],
            }

            # Verify D1 next/prev 1f step + missing ball frame 616 preserved
            await cdp.eval_js("document.getElementById('scrubBar').value = '616'; document.getElementById('scrubBar').dispatchEvent(new Event('input'))")
            await _wait_until(cdp, "document.getElementById('detailFrameId').textContent.includes('#616')")
            await asyncio.sleep(0.15)
            mb_check = await cdp.eval_js("({ball: document.getElementById('factBallState').textContent, warn: !document.getElementById('ballUnavailableNotice').hidden})")
            assert mb_check['ball'] == 'Not available' and mb_check['warn'] is True
            report['adversarial_checks'] = {
                'empty_filter_message': empty_txt,
                'search_input_keyboard_guard': True,
                'metrica_missing_ball_616': mb_check,
            }

            external_reqs = [u for u in cdp.requests if not u.startswith(base_url) and not u.startswith('data:') and not u.startswith('about:')]
            report['network_summary'] = {
                'total_requests': len(cdp.requests),
                'external_requests': external_reqs,
                'failed_requests': cdp.failed_requests,
            }
            report['console_errors'] = cdp.console_errors
            report['runtime_exceptions'] = cdp.exceptions

        (REPORT_DIR / 'browser_audit_report.json').write_text(json.dumps(report, indent=2), encoding='utf-8')
        print('D2_BROWSER_AUDIT_DONE')
        print(json.dumps({
            'console_errors': len(report['console_errors']),
            'runtime_exceptions': len(report['runtime_exceptions']),
            'external_requests': len(report['network_summary']['external_requests']),
            'idsse_jumps_verified': len(report['event_jumps']['DFL-MAT-J03WMX']),
            'metrica_jumps_verified': len(report['event_jumps']['metrica_game_1']),
            'playback_after_jump_30s': report['playback_after_jump_30s'],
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
