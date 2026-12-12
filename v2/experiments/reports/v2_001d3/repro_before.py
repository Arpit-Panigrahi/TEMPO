"""Reproduce D2 defects BEFORE D3 edits (resize clipping, below-fold events, >1000 frame count, 51 ticks)."""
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


async def main() -> None:
    SHOT_DIR.mkdir(parents=True, exist_ok=True)
    port = _free_port()
    base_url = f'http://127.0.0.1:{port}'
    api_proc = subprocess.Popen(
        [sys.executable, '-B', '-m', 'v2.api', '--host', '127.0.0.1', '--port', str(port)],
        cwd=str(ROOT), stdout=subprocess.PIPE, stderr=subprocess.PIPE,
    )
    tmp_prof = tempfile.TemporaryDirectory(prefix='tempo_v2_d3_repro_')
    chrome_proc = None
    try:
        for _ in range(60):
            try:
                if _fetch_json(base_url + '/api/v2/health').get('status') == 'ok':
                    break
            except Exception:
                await asyncio.sleep(0.15)
        _fetch_json(base_url + '/api/v2/matches/DFL-MAT-J03WMX')
        _fetch_json(base_url + '/api/v2/matches/metrica_game_1')

        cdp_port = _free_port()
        chrome_proc = subprocess.Popen(
            [
                str(CHROME_PATH), '--headless=new', f'--remote-debugging-port={cdp_port}',
                f'--user-data-dir={tmp_prof.name}', '--no-first-run', '--no-default-browser-check',
                '--disable-gpu', '--window-size=1920,1080', 'about:blank',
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
        ws_url = next(t['webSocketDebuggerUrl'] for t in ts if t.get('type') == 'page')

        async with websockets.connect(ws_url, max_size=32 * 1024 * 1024) as ws:
            mid = 0

            async def call(m, p=None):
                nonlocal mid
                mid += 1
                cid = mid
                await ws.send(json.dumps({'id': cid, 'method': m, 'params': p or {}}))
                while True:
                    msg = json.loads(await ws.recv())
                    if msg.get('id') == cid:
                        return msg.get('result', {})

            async def evjs(expr):
                res = await call('Runtime.evaluate', {'expression': expr, 'returnByValue': True, 'awaitPromise': True})
                return res.get('result', {}).get('value')

            async def vp(w, h, dpr=1.0):
                await call('Emulation.setDeviceMetricsOverride', {'width': w, 'height': h, 'deviceScaleFactor': dpr, 'mobile': w < 900})
                await asyncio.sleep(0.35)

            await call('Page.enable')
            await call('Runtime.enable')
            await vp(1920, 1080, 1.0)
            await call('Page.navigate', {'url': f'{base_url}/v2?match=metrica_game_1'})
            for _ in range(80):
                ok = await evjs("document.getElementById('eventsSummaryCount')?.textContent === '1745' && !document.getElementById('playPauseBtn').disabled")
                if ok:
                    break
                await asyncio.sleep(0.25)

            # Expand Match events & capture 1920x1080 before measurement
            await evjs("document.getElementById('eventsDisclosure').open = true;")
            await asyncio.sleep(0.2)
            fold_1920 = await evjs("""(() => {
              const r = document.getElementById('eventsDisclosure').getBoundingClientRect();
              const cr = document.getElementById('pitchCanvas').getBoundingClientRect();
              const fr = document.getElementById('canvasContainer').getBoundingClientRect();
              return { innerH: window.innerHeight, eventsTop: r.top, eventsVisibleAboveFold: r.top < window.innerHeight, canvasW: cr.width, frameW: fr.width };
            })()""")
            data1 = await call('Page.captureScreenshot', {'format': 'png'})
            (SHOT_DIR / 'repro_before_1920x1080_events.png').write_bytes(base64.b64decode(data1['data']))

            await vp(1440, 900, 1.0)
            fold_1440 = await evjs("""(() => {
              const r = document.getElementById('eventsDisclosure').getBoundingClientRect();
              return { innerH: window.innerHeight, eventsTop: r.top, eventsVisibleAboveFold: r.top < window.innerHeight };
            })()""")

            # Resize sweep 1920 -> 1280 -> 820 -> 640 -> 1280 + 320w + dpr=2
            resize_trace = []
            for label, w, h, dpr in [
                ('1280x720', 1280, 720, 1.0),
                ('820x1180', 820, 1180, 1.0),
                ('640x720', 640, 720, 1.0),
                ('640x720_dpr2', 640, 720, 2.0),
                ('1280x720_restore', 1280, 720, 1.0),
                ('320x720', 320, 720, 1.0),
            ]:
                await vp(w, h, dpr)
                info = await evjs("""(() => {
                  const c = document.getElementById('pitchCanvas');
                  const f = document.getElementById('canvasContainer');
                  const cr = c.getBoundingClientRect();
                  const fr = f.getBoundingClientRect();
                  return {
                    scrollW: document.documentElement.scrollWidth,
                    innerW: window.innerWidth,
                    frameClientW: f.clientWidth,
                    frameRectW: fr.width,
                    canvasRectW: cr.width,
                    canvasStyleW: c.style.width,
                    canvasBackingW: c.width,
                    clippedInsideFrame: cr.width > f.clientWidth + 0.5,
                  };
                })()""")
                resize_trace.append({'step': label, **info})
                if label == '640x720':
                    data2 = await call('Page.captureScreenshot', {'format': 'png'})
                    (SHOT_DIR / 'repro_before_640x720.png').write_bytes(base64.b64decode(data2['data']))

            # Jump repeatedly across far-apart events (>5 distinct chunks) to reproduce >1000 frameCount + 51 marker ticks
            await vp(1440, 900, 1.0)
            await evjs("""(async () => {
              const btns = [...document.querySelectorAll('#eventsList button[data-event-id]')];
              const picks = [btns[0], btns[btns.length - 1]].filter(Boolean);
              for (const b of picks) {
                b.click();
                await new Promise(r => setTimeout(r, 400));
              }
            })()""")
            # Force several jumps across disjoint chunks via scrub/API
            for off in (0, 2500, 5000, 7500, 10000, 12500, 15000):
                await evjs(f"document.getElementById('scrubBar').value = '{off}'; document.getElementById('scrubBar').dispatchEvent(new Event('input'))")
                await asyncio.sleep(0.2)
            tel_repro = await evjs("window.__tempoV2Telemetry()")
            tick_count = await evjs("document.querySelectorAll('#eventMarkerRail .event-tick').length")

            repro = {
                'fold_1920x1080': fold_1920,
                'fold_1440x900': fold_1440,
                'resize_trace': resize_trace,
                'buffer_stats_after_jumps_and_scrubs': tel_repro.get('bufferStats'),
                'marker_tick_count_with_selected': tick_count,
            }
            (OUT_DIR / 'repro_before.json').write_text(json.dumps(repro, indent=2), encoding='utf-8')
            print(json.dumps(repro, indent=2))
    finally:
        if chrome_proc and chrome_proc.poll() is None:
            chrome_proc.terminate()
            chrome_proc.wait(timeout=5)
        if api_proc.poll() is None:
            api_proc.terminate()
            api_proc.wait(timeout=5)
        tmp_prof.cleanup()


if __name__ == '__main__':
    asyncio.run(main())
