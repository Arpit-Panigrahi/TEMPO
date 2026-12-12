"""V2-001E-R1 Real Browser 600s 1x Playback, 0.5x/2x Speed, and Boundary Endurance Audit."""
from __future__ import annotations

import argparse
import asyncio
import json
import os
import socket
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

import websockets

ROOT = Path(__file__).resolve().parents[4]
OUT_DIR = ROOT / 'v2' / 'experiments' / 'reports' / 'v2_001e_r1'
CRITERIA_PATH = OUT_DIR / 'audit_criteria_and_frozen_hashes.json'


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(('127.0.0.1', 0))
        return int(s.getsockname()[1])


def _find_chrome() -> str:
    for p in [
        r'C:\Program Files\Google\Chrome\Application\chrome.exe',
        r'C:\Program Files (x86)\Google\Chrome\Application\chrome.exe',
        r'C:\Program Files\Microsoft\Edge\Application\msedge.exe',
    ]:
        if Path(p).exists():
            return p
    raise FileNotFoundError('No Chromium browser binary found')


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
        self.ws = await websockets.connect(
            self.ws_url,
            max_size=32 * 1024 * 1024,
            ping_interval=None,
            ping_timeout=None,
        )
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


async def _wait_until(cdp: CdpClient, pred: str, timeout_s: float = 90.0):
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        val = await cdp.eval_js(pred)
        if val:
            return val
        await asyncio.sleep(0.15)
    raise TimeoutError(f'Timed out waiting for: {pred}')


async def _read_telemetry(cdp: CdpClient) -> dict:
    return await cdp.eval_js("window.__tempoV2Telemetry()")


async def _run_playback_window(
    cdp: CdpClient,
    speed: str,
    duration_s: float,
    sample_interval_s: float,
    start_half: int,
    start_index: int,
    label: str,
) -> dict:
    # Ensure expected half & starting canonical index cleanly before playback window
    await cdp.eval_js(f"""(async () => {{
      const a = window.TempoV2App;
      const hs = await a.selectHalf({start_half});
      if (!hs.ok) throw new Error('selectHalf failed: ' + JSON.stringify(hs));
      const fs = await a.goToFrame({start_index});
      if (!fs.ok) throw new Error('goToFrame failed: ' + JSON.stringify(fs));
      const sel = document.getElementById('speedSelect');
      sel.value = '{speed}';
      sel.dispatchEvent(new Event('change'));
      return true;
    }})()""")
    await asyncio.sleep(0.15)

    start_snap = await cdp.eval_js("""(() => {
      const s = window.TempoV2App.getCommittedState();
      const t = window.__tempoV2Telemetry();
      return {
        index: s.currentIndex,
        source_timestamp_s: s.currentFrame ? s.currentFrame.source_timestamp_s : null,
        t,
      };
    })()""")
    t_base = start_snap['t']
    heap_start = await cdp.call('Runtime.getHeapUsage')

    t0 = time.monotonic()
    await cdp.eval_js("document.getElementById('playPauseBtn').click()")

    samples = []
    heap_min = float(heap_start.get('usedSize', 0))
    heap_max = float(heap_start.get('usedSize', 0))
    max_chunk_count = int(t_base['bufferStats']['chunkCount'])
    max_frame_count = int(t_base['bufferStats']['frameCount'])

    next_sample_at = t0 + sample_interval_s
    end_at = t0 + duration_s
    while True:
        now = time.monotonic()
        if now >= end_at:
            break
        sleep_for = min(end_at - now, max(0.05, min(2.0, next_sample_at - now)))
        await asyncio.sleep(sleep_for)
        now = time.monotonic()
        if now >= next_sample_at or now >= end_at:
            snap = await cdp.eval_js("""(() => {
              const s = window.TempoV2App.getCommittedState();
              const t = window.__tempoV2Telemetry();
              return {
                playing: s.playing,
                index: s.currentIndex,
                source_timestamp_s: s.currentFrame ? s.currentFrame.source_timestamp_s : null,
                t,
                banner: document.getElementById('statusBanner').hidden ? null : document.getElementById('statusBanner').textContent,
              };
            })()""")
            cur_t = snap['t']
            d_play = int(cur_t['playingRenders']) - int(t_base['playingRenders'])
            d_dup = int(cur_t['duplicatePlayingRenders']) - int(t_base['duplicatePlayingRenders'])
            d_skip = int(cur_t['skippedPlayingSteps']) - int(t_base['skippedPlayingSteps'])
            d_buf = int(cur_t['bufferingPauses']) - int(t_base['bufferingPauses'])
            d_lag = int(cur_t['lagPauses']) - int(t_base['lagPauses'])
            h = await cdp.call('Runtime.getHeapUsage')
            used = float(h.get('usedSize', 0))
            heap_min = min(heap_min, used)
            heap_max = max(heap_max, used)
            max_chunk_count = max(max_chunk_count, int(cur_t['bufferStats']['chunkCount']))
            max_frame_count = max(max_frame_count, int(cur_t['bufferStats']['frameCount']))
            samples.append({
                'elapsed_wall_s': round(now - t0, 3),
                'heap_used_mb': round(used / (1024.0 * 1024.0), 3),
                'playing': snap['playing'],
                'index': snap['index'],
                'source_timestamp_s': snap['source_timestamp_s'],
                'playingRenders': d_play,
                'duplicatePlayingRenders': d_dup,
                'skippedPlayingSteps': d_skip,
                'bufferingPauses': d_buf,
                'lagPauses': d_lag,
                'clockStats': cur_t['clockStats'],
                'bufferStats': cur_t['bufferStats'],
                'banner': snap['banner'],
            })
            print(
                f"[{label}] t={now - t0:.1f}s idx={snap['index']} playing={snap['playing']} "
                f"skips={d_skip} dups={d_dup} bufPause={d_buf} lagPause={d_lag} "
                f"chunks={cur_t['bufferStats']['chunkCount']} frames={cur_t['bufferStats']['frameCount']}",
                flush=True,
            )
            next_sample_at += sample_interval_s

    # Stop playback if still playing
    await cdp.eval_js("""(() => {
      if (window.TempoV2App.getCommittedState().playing) {
        document.getElementById('playPauseBtn').click();
      }
      return true;
    })()""")
    wall_elapsed_s = time.monotonic() - t0
    await asyncio.sleep(0.15)
    end_snap = await cdp.eval_js("""(() => {
      const s = window.TempoV2App.getCommittedState();
      const t = window.__tempoV2Telemetry();
      return {
        playing: s.playing,
        index: s.currentIndex,
        source_timestamp_s: s.currentFrame ? s.currentFrame.source_timestamp_s : null,
        t,
      };
    })()""")
    cur_t = end_snap['t']
    d_play = int(cur_t['playingRenders']) - int(t_base['playingRenders'])
    d_dup = int(cur_t['duplicatePlayingRenders']) - int(t_base['duplicatePlayingRenders'])
    d_skip = int(cur_t['skippedPlayingSteps']) - int(t_base['skippedPlayingSteps'])
    d_buf = int(cur_t['bufferingPauses']) - int(t_base['bufferingPauses'])
    d_lag = int(cur_t['lagPauses']) - int(t_base['lagPauses'])
    heap_end = await cdp.call('Runtime.getHeapUsage')
    heap_min = min(heap_min, float(heap_end.get('usedSize', 0)))
    heap_max = max(heap_max, float(heap_end.get('usedSize', 0)))

    src_elapsed_s = float(end_snap['source_timestamp_s']) - float(start_snap['source_timestamp_s'])
    expected_src_s = wall_elapsed_s * float(speed)
    wall_error_pct = abs(src_elapsed_s - expected_src_s) / expected_src_s * 100.0 if expected_src_s > 0 else 0.0
    index_delta = int(end_snap['index']) - int(start_snap['index'])

    return {
        'label': label,
        'speed': float(speed),
        'target_duration_s': duration_s,
        'actual_wall_s': round(wall_elapsed_s, 3),
        'start_index': start_snap['index'],
        'end_index': end_snap['index'],
        'index_delta': index_delta,
        'source_elapsed_s': round(src_elapsed_s, 3),
        'expected_source_s': round(expected_src_s, 3),
        'wall_error_pct': round(wall_error_pct, 4),
        'playing_renders': d_play,
        'duplicate_playing_renders': d_dup,
        'skipped_playing_steps': d_skip,
        'buffering_pauses': d_buf,
        'lag_pauses': d_lag,
        'clock_stats_end': cur_t['clockStats'],
        'max_chunk_count': max_chunk_count,
        'max_frame_count': max_frame_count,
        'heap_start_mb': round(float(heap_start.get('usedSize', 0)) / (1024.0 * 1024.0), 3),
        'heap_end_mb': round(float(heap_end.get('usedSize', 0)) / (1024.0 * 1024.0), 3),
        'heap_min_mb': round(heap_min / (1024.0 * 1024.0), 3),
        'heap_max_mb': round(heap_max / (1024.0 * 1024.0), 3),
        'samples': samples,
        'transitions_tail': cur_t['transitions'][-10:],
    }


async def run_audit(match_id: str, out_path: Path, duration_1x_s: float) -> dict:
    criteria = json.loads(CRITERIA_PATH.read_text(encoding='utf-8'))['predeclared_r1e_criteria']
    port = _free_port()
    base_url = f'http://127.0.0.1:{port}'
    proc = subprocess.Popen(
        [sys.executable, '-B', '-m', 'v2.api', '--host', '127.0.0.1', '--port', str(port)],
        cwd=str(ROOT),
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    user_data = OUT_DIR / f'.tmp_chrome_{match_id}'
    chrome_proc = None
    try:
        # Wait for API server
        for _ in range(180):
            try:
                with urllib.request.urlopen(f'{base_url}/api/v2/health', timeout=2) as r:
                    if r.status == 200:
                        break
            except Exception:
                await asyncio.sleep(0.25)
        else:
            raise TimeoutError('API server did not become healthy')

        cdp_port = _free_port()
        chrome_proc = subprocess.Popen(
            [
                _find_chrome(),
                '--headless=new',
                '--disable-gpu',
                '--no-sandbox',
                '--disable-background-timer-throttling',
                f'--remote-debugging-port={cdp_port}',
                f'--user-data-dir={user_data}',
                f'{base_url}/',
            ],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        ws_url = None
        for _ in range(80):
            try:
                with urllib.request.urlopen(f'http://127.0.0.1:{cdp_port}/json', timeout=1) as r:
                    targets = json.loads(r.read().decode('utf-8'))
                for t in targets:
                    if t.get('type') == 'page' and t.get('webSocketDebuggerUrl'):
                        ws_url = t['webSocketDebuggerUrl']
                        break
                if ws_url:
                    break
            except Exception:
                await asyncio.sleep(0.2)
        if not ws_url:
            raise RuntimeError('Chrome CDP target did not appear')

        async with CdpClient(ws_url) as cdp:
            await cdp.call('Page.enable')
            await cdp.call('Runtime.enable')
            await cdp.call('Network.enable')
            await cdp.call('Console.enable')
            await cdp.call('Log.enable')
            await cdp.call('Emulation.setDeviceMetricsOverride', {'width': 1280, 'height': 720, 'deviceScaleFactor': 1.0, 'mobile': False})

            await _wait_until(cdp, "window.TempoV2App && window.TempoV2App.getCommittedState().currentFrame !== null", timeout_s=120.0)
            await cdp.eval_js(f"""(async () => {{
              const sel = document.getElementById('matchSelect');
              if (sel.value !== '{match_id}') {{
                const res = await window.TempoV2App.loadMatch('{match_id}');
                if (!res.ok) throw new Error('loadMatch failed: ' + JSON.stringify(res));
              }}
              return true;
            }})()""")

            with urllib.request.urlopen(f'{base_url}/api/v2/matches/{match_id}', timeout=60) as r:
                meta = json.loads(r.read().decode('utf-8'))
            p1_meta = next(p for p in meta['periods'] if p['period'] == 1)
            p2_meta = next(p for p in meta['periods'] if p['period'] == 2)

            # 1. Boundary & single-step precision checks
            bounds = await cdp.eval_js(f"""(async () => {{
              const a = window.TempoV2App;
              const p1 = {json.dumps(p1_meta)};
              const p2 = {json.dumps(p2_meta)};
              const stepCheck = async (targetIdx) => {{
                await a.goToFrame(targetIdx);
                const before = a.getCommittedState().currentIndex;
                document.getElementById('nextFrameBtn').click();
                await new Promise(r => setTimeout(r, 80));
                const afterNext = a.getCommittedState().currentIndex;
                document.getElementById('prevFrameBtn').click();
                await new Promise(r => setTimeout(r, 80));
                const afterPrev = a.getCommittedState().currentIndex;
                return {{ before, afterNext, afterPrev }};
              }};
              await a.selectHalf(1);
              const p1Start = await stepCheck(p1.first_index);
              const p1NearEnd = await stepCheck(p1.last_index - 1);
              await a.goToFrame(p1.last_index);
              document.getElementById('nextFrameBtn').click();
              await new Promise(r => setTimeout(r, 80));
              const p1ClampEnd = a.getCommittedState().currentIndex;

              await a.selectHalf(2);
              const p2Start = await stepCheck(p2.first_index);
              await a.goToFrame(p2.last_index);
              document.getElementById('nextFrameBtn').click();
              await new Promise(r => setTimeout(r, 80));
              const p2ClampEnd = a.getCommittedState().currentIndex;
              return {{ p1, p2, p1Start, p1NearEnd, p1ClampEnd, p2Start, p2ClampEnd }};
            }})()""")

            assert bounds['p1Start']['afterNext'] == bounds['p1']['first_index'] + 1
            assert bounds['p1Start']['afterPrev'] == bounds['p1']['first_index']
            assert bounds['p1NearEnd']['afterNext'] == bounds['p1']['last_index']
            assert bounds['p1NearEnd']['afterPrev'] == bounds['p1']['last_index'] - 1
            assert bounds['p1ClampEnd'] == bounds['p1']['last_index']
            assert bounds['p2Start']['afterNext'] == bounds['p2']['first_index'] + 1
            assert bounds['p2Start']['afterPrev'] == bounds['p2']['first_index']
            assert bounds['p2ClampEnd'] == bounds['p2']['last_index']

            # 2. 0.5x & 2.0x short playback checks (20s each)
            run_half_x = await _run_playback_window(cdp, '0.5', 20.0, 10.0, 1, 500, f'{match_id}:0.5x')
            run_two_x = await _run_playback_window(cdp, '2', 20.0, 10.0, 1, 2000, f'{match_id}:2x')

            # 3. Real uninterrupted 600s 1.0x playback starting at Half 1 frame #0
            run_1x = await _run_playback_window(cdp, '1', duration_1x_s, 60.0, 1, 0, f'{match_id}:1x_600s')

            external_reqs = [u for u in cdp.requests if not u.startswith(base_url) and not u.startswith('data:') and not u.startswith('about:')]
            report = {
                'ticket': 'V2-001E-R1',
                'match_id': match_id,
                'criteria': criteria,
                'boundary_steps': bounds,
                'speed_0_5x_20s': run_half_x,
                'speed_2_0x_20s': run_two_x,
                'realtime_1x_600s': run_1x,
                'errors': {
                    'console_errors': cdp.console_errors,
                    'exceptions': cdp.exceptions,
                    'external_requests': external_reqs,
                    'failed_requests': cdp.failed_requests,
                },
                'gate_evaluation': {
                    'manual_steps_exact': True,
                    'realtime_1x_zero_skips': run_1x['skipped_playing_steps'] == 0,
                    'realtime_1x_zero_duplicates': run_1x['duplicate_playing_renders'] == 0,
                    'realtime_1x_zero_buffering_pauses': run_1x['buffering_pauses'] == 0,
                    'realtime_1x_zero_lag_pauses': run_1x['lag_pauses'] == 0,
                    'realtime_1x_wall_within_1pct': run_1x['wall_error_pct'] <= float(criteria['realtime_1x_max_wall_error_pct']),
                    'speed_0_5x_zero_skips': run_half_x['skipped_playing_steps'] == 0,
                    'speed_2_0x_zero_skips': run_two_x['skipped_playing_steps'] == 0,
                    'buffer_bounded': (
                        run_1x['max_chunk_count'] <= int(criteria['max_browser_chunk_count'])
                        and run_1x['max_frame_count'] <= int(criteria['max_browser_frame_count'])
                    ),
                    'zero_runtime_errors': (
                        len(cdp.console_errors) == 0
                        and len(cdp.exceptions) == 0
                        and len(external_reqs) == 0
                        and len(cdp.failed_requests) == 0
                    ),
                },
            }
            out_path.write_text(json.dumps(report, indent=2), encoding='utf-8')
            return report
    finally:
        if chrome_proc is not None:
            chrome_proc.terminate()
            try:
                chrome_proc.wait(timeout=5)
            except Exception:
                chrome_proc.kill()
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except Exception:
            proc.kill()
        if user_data.exists():
            import shutil
            shutil.rmtree(user_data, ignore_errors=True)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument('--match-id', required=True)
    ap.add_argument('--out', required=True)
    ap.add_argument('--duration-1x', type=float, default=600.0)
    args = ap.parse_args()
    out = Path(args.out)
    if not out.is_absolute():
        out = ROOT / out
    rep = asyncio.run(run_audit(args.match_id, out, args.duration_1x))
    print(json.dumps(rep['gate_evaluation'], indent=2))
    ge = rep['gate_evaluation']
    # Must have 0 skips/dups/buffering/errors and <=1% wall drift at 1x, plus bounded buffer
    ok = (
        ge['manual_steps_exact']
        and ge['realtime_1x_zero_skips']
        and ge['realtime_1x_zero_duplicates']
        and ge['realtime_1x_zero_buffering_pauses']
        and ge['realtime_1x_zero_lag_pauses']
        and ge['realtime_1x_wall_within_1pct']
        and ge['speed_0_5x_zero_skips']
        and ge['speed_2_0x_zero_skips']
        and ge['buffer_bounded']
        and ge['zero_runtime_errors']
    )
    return 0 if ok else 1


if __name__ == '__main__':
    raise SystemExit(main())
