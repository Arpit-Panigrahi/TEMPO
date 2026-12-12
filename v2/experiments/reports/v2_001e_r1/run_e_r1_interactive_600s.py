"""V2-001E-R1 Real Browser >=600s Interactive Mixed-Workflow Stress Audit across both providers."""
from __future__ import annotations

import asyncio
import json
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

from run_e_r1_endurance import CdpClient, CRITERIA_PATH, OUT_DIR, ROOT, _find_chrome, _free_port, _wait_until


async def _cycle_match_actions(
    cdp: CdpClient,
    match_id: str,
    match_meta: dict,
    cycle_num: int,
    t0: float,
    action_log: list[dict],
) -> tuple[int, int]:
    """Run one mixed realistic analyst/coach interaction cycle on a loaded match."""
    # Switch match
    t_act = round(time.monotonic() - t0, 2)
    sw = await cdp.eval_js(f"""(async () => {{
      const sel = document.getElementById('matchSelect');
      if (sel.value !== '{match_id}') {{
        const res = await window.TempoV2App.loadMatch('{match_id}');
        return res;
      }}
      return {{ ok: true, status: 'already_loaded' }};
    }})()""")
    assert sw['ok'], f'Switch match failed: {sw}'
    action_log.append({'t_s': t_act, 'match': match_id, 'action': 'load_match', 'ok': True})

    # Half 2 switch & single-frame steps
    t_act = round(time.monotonic() - t0, 2)
    h2 = await cdp.eval_js("""(async () => {
      const a = window.TempoV2App;
      const hs = await a.selectHalf(2);
      if (!hs.ok) return hs;
      const before = a.getCommittedState().currentIndex;
      document.getElementById('nextFrameBtn').click();
      await new Promise(r => setTimeout(r, 80));
      const afterNext = a.getCommittedState().currentIndex;
      document.getElementById('prevFrameBtn').click();
      await new Promise(r => setTimeout(r, 80));
      const afterPrev = a.getCommittedState().currentIndex;
      return { ok: true, before, afterNext, afterPrev };
    })()""")
    assert h2['ok'] and h2['afterNext'] == h2['before'] + 1 and h2['afterPrev'] == h2['before']
    action_log.append({'t_s': t_act, 'match': match_id, 'action': 'half2_plus_minus_1', 'before': h2['before']})

    # Scrub jump in Half 1 + Flip View toggle on/off
    p1_meta = next(p for p in match_meta['periods'] if p['period'] == 1)
    t_act = round(time.monotonic() - t0, 2)
    await cdp.eval_js(f"""(async () => {{
      await window.TempoV2App.selectHalf(1);
      const p1 = {json.dumps(p1_meta)};
      const target = Math.min(p1.last_index, p1.first_index + 3500);
      await window.TempoV2App.goToFrame(target);
      document.getElementById('flipViewBtn').click();
      return true;
    }})()""")
    flip_on = await cdp.eval_js("document.getElementById('flipViewBtn').getAttribute('aria-pressed')")
    assert flip_on == 'true'
    await asyncio.sleep(0.2)
    await cdp.eval_js("document.getElementById('flipViewBtn').click()")
    flip_off = await cdp.eval_js("document.getElementById('flipViewBtn').getAttribute('aria-pressed')")
    assert flip_off == 'false'
    action_log.append({'t_s': t_act, 'match': match_id, 'action': 'scrub_and_flip_toggle'})

    # Event search, resolved jump & unavailable check
    t_act = round(time.monotonic() - t0, 2)
    ev_res = await cdp.eval_js("""(async () => {
      const disc = document.getElementById('eventsDisclosure');
      disc.open = true;
      document.getElementById('eventsBothHalvesBtn').click();
      const search = document.getElementById('eventSearchInput');
      search.value = 'Pass';
      search.dispatchEvent(new Event('input'));
      await new Promise(r => setTimeout(r, 80));
      const jumpBtn = document.querySelector('#eventsList button[data-event-id]');
      let jumpedIdx = null;
      if (jumpBtn) {
        const targetEid = jumpBtn.getAttribute('data-event-id');
        jumpBtn.click();
        const deadline = Date.now() + 5000;
        while (Date.now() < deadline) {
          await new Promise(r => setTimeout(r, 60));
          const selEv = window.TempoV2App.getCommittedState().selectedEvent;
          if (selEv && selEv.event_id === targetEid) {
            jumpedIdx = window.TempoV2App.getCommittedState().currentIndex;
            break;
          }
        }
      }
      search.value = '';
      search.dispatchEvent(new Event('input'));
      const unavail = document.querySelector('#eventsList li.event-row.is-unavailable');
      disc.open = false;
      return { hasJumpBtn: Boolean(jumpBtn), hasUnavailableVisible: Boolean(unavail), jumpedIdx };
    })()""")
    assert ev_res['hasJumpBtn'] and ev_res['jumpedIdx'] is not None, f'Event jump failed: {ev_res}'
    action_log.append({'t_s': t_act, 'match': match_id, 'action': 'event_search_and_jump', **ev_res})

    # Click a visible player on the pitch canvas and inspect selection readout
    t_act = round(time.monotonic() - t0, 2)
    pitch_dims = match_meta.get('pitch_dimensions_m') or [105.0, 68.0]
    click_res = await cdp.eval_js(f"""(() => {{
      const a = window.TempoV2App;
      const f = a.getCommittedState().currentFrame;
      if (!f || !f.players) return {{ clicked: false }};
      const pEntry = Object.values(f.players).find(p => p && p.observed === true && Array.isArray(p.xy_m));
      if (!pEntry) return {{ clicked: false }};
      const canvas = document.getElementById('pitchCanvas');
      const rect = canvas.getBoundingClientRect();
      const flip = document.getElementById('flipViewBtn').getAttribute('aria-pressed') === 'true';
      const dims = {json.dumps(pitch_dims)};
      const tf = window.TempoV2PitchGeometry.createTransform({{
        canvasW: rect.width, canvasH: rect.height, pitchL: dims[0], pitchW: dims[1], flip180: flip
      }});
      const px = tf.toX(pEntry.xy_m[0]);
      const py = tf.toY(pEntry.xy_m[1]);
      canvas.dispatchEvent(new MouseEvent('click', {{
        bubbles: true,
        clientX: rect.left + px,
        clientY: rect.top + py,
      }}));
      const factsHidden = document.getElementById('playerFacts').hidden;
      const lbl = document.getElementById('factPlayerLabel').textContent;
      return {{ clicked: true, label: pEntry.shirt_number, factsHidden, read: lbl }};
    }})()""")
    assert click_res['clicked'] and not click_res['factsHidden'] and click_res['read'] != 'Not available', f'Player inspect failed: {click_res}'
    action_log.append({'t_s': t_act, 'match': match_id, 'action': 'player_click_inspect', 'read': click_res['read']})

    # Viewport resize sequence & 1280x720 visibility check
    t_act = round(time.monotonic() - t0, 2)
    for vw, vh in [(1440, 900), (820, 1180), (640, 720), (1280, 720)]:
        await cdp.call('Emulation.setDeviceMetricsOverride', {'width': vw, 'height': vh, 'deviceScaleFactor': 1.0, 'mobile': vw < 900})
        await asyncio.sleep(0.25)
        ov = await cdp.eval_js("({ scrollW: document.documentElement.scrollWidth, innerW: window.innerWidth })")
        assert ov['scrollW'] <= ov['innerW'], f'Horizontal overflow at {vw}x{vh}: {ov}'
    vis_1280 = await cdp.eval_js("""(() => {
      const ids = ['half1Btn','half2Btn','pitchCanvas','scrubBar','prevFrameBtn','playPauseBtn','nextFrameBtn','speedSelect','flipViewBtn'];
      return ids.every(id => {
        const r = document.getElementById(id).getBoundingClientRect();
        return r.top >= 0 && r.bottom <= window.innerHeight;
      });
    })()""")
    assert vis_1280 is True
    action_log.append({'t_s': t_act, 'match': match_id, 'action': 'responsive_resizes_pass'})

    # Real 12s play burst at 1x
    t_act = round(time.monotonic() - t0, 2)
    base_t = await cdp.eval_js("""(async () => {
      await window.TempoV2App.selectHalf(1);
      await window.TempoV2App.goToFrame(100);
      const sel = document.getElementById('speedSelect');
      sel.value = '1';
      sel.dispatchEvent(new Event('change'));
      const b = window.__tempoV2Telemetry();
      document.getElementById('playPauseBtn').click();
      return { playingRenders: b.playingRenders, skippedPlayingSteps: b.skippedPlayingSteps };
    })()""")
    await asyncio.sleep(12.0)
    play_snap = await cdp.eval_js("""(() => {
      if (window.TempoV2App.getCommittedState().playing) {
        document.getElementById('playPauseBtn').click();
      }
      const t = window.__tempoV2Telemetry();
      return {
        index: window.TempoV2App.getCommittedState().currentIndex,
        playingRenders: t.playingRenders,
        skippedPlayingSteps: t.skippedPlayingSteps,
        chunkCount: t.bufferStats.chunkCount,
        frameCount: t.bufferStats.frameCount,
      };
    })()""")
    d_skips = int(play_snap['skippedPlayingSteps']) - int(base_t['skippedPlayingSteps'])
    d_plays = int(play_snap['playingRenders']) - int(base_t['playingRenders'])
    assert d_skips == 0, f'Skipped steps during interactive play burst: {d_skips}'
    assert play_snap['chunkCount'] <= 5 and play_snap['frameCount'] <= 1000
    action_log.append({'t_s': t_act, 'match': match_id, 'action': 'play_burst_12s', 'playingRenders': d_plays, 'skippedPlayingSteps': d_skips, 'index': play_snap['index']})
    return play_snap['chunkCount'], play_snap['frameCount']


async def run_interactive(target_duration_s: float = 605.0) -> dict:
    criteria = json.loads(CRITERIA_PATH.read_text(encoding='utf-8'))['predeclared_r1e_criteria']
    port = _free_port()
    base_url = f'http://127.0.0.1:{port}'
    proc = subprocess.Popen(
        [sys.executable, '-B', '-m', 'v2.api', '--host', '127.0.0.1', '--port', str(port)],
        cwd=str(ROOT),
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    user_data = OUT_DIR / '.tmp_chrome_interactive'
    chrome_proc = None
    try:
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

            match_metas = {}
            matches = ['DFL-MAT-J03WMX', 'metrica_game_1']
            for mid in matches:
                with urllib.request.urlopen(f'{base_url}/api/v2/matches/{mid}', timeout=60) as r:
                    match_metas[mid] = json.loads(r.read().decode('utf-8'))

            h0 = await cdp.call('Runtime.getHeapUsage')
            heap_min = float(h0.get('usedSize', 0))
            heap_max = float(h0.get('usedSize', 0))
            max_chunks = 0
            max_frames = 0
            action_log: list[dict] = []
            t0 = time.monotonic()
            cycle = 0

            while (time.monotonic() - t0) < target_duration_s:
                mid = matches[cycle % len(matches)]
                c_cnt, f_cnt = await _cycle_match_actions(cdp, mid, match_metas[mid], cycle, t0, action_log)
                max_chunks = max(max_chunks, c_cnt)
                max_frames = max(max_frames, f_cnt)
                h = await cdp.call('Runtime.getHeapUsage')
                used = float(h.get('usedSize', 0))
                heap_min = min(heap_min, used)
                heap_max = max(heap_max, used)
                print(
                    f"[interactive] cycle={cycle} match={mid} elapsed={time.monotonic() - t0:.1f}s "
                    f"heap={used / (1024 * 1024):.2f}MB chunks={c_cnt} frames={f_cnt}",
                    flush=True,
                )
                cycle += 1

            total_wall_s = time.monotonic() - t0
            h_end = await cdp.call('Runtime.getHeapUsage')
            external_reqs = [u for u in cdp.requests if not u.startswith(base_url) and not u.startswith('data:') and not u.startswith('about:')]
            rep = {
                'ticket': 'V2-001E-R1',
                'target_duration_s': target_duration_s,
                'actual_duration_s': round(total_wall_s, 3),
                'cycles_completed': cycle,
                'action_count': len(action_log),
                'max_chunk_count': max_chunks,
                'max_frame_count': max_frames,
                'heap_start_mb': round(float(h0.get('usedSize', 0)) / (1024 * 1024), 3),
                'heap_end_mb': round(float(h_end.get('usedSize', 0)) / (1024 * 1024), 3),
                'heap_min_mb': round(heap_min / (1024 * 1024), 3),
                'heap_max_mb': round(heap_max / (1024 * 1024), 3),
                'errors': {
                    'console_errors': cdp.console_errors,
                    'exceptions': cdp.exceptions,
                    'external_requests': external_reqs,
                    'failed_requests': cdp.failed_requests,
                },
                'action_log_head': action_log[:14],
                'action_log_tail': action_log[-14:],
                'passed': (
                    total_wall_s >= 600.0
                    and max_chunks <= int(criteria['max_browser_chunk_count'])
                    and max_frames <= int(criteria['max_browser_frame_count'])
                    and len(cdp.console_errors) == 0
                    and len(cdp.exceptions) == 0
                    and len(external_reqs) == 0
                    and len(cdp.failed_requests) == 0
                ),
            }
            (OUT_DIR / 'interactive_600s.json').write_text(json.dumps(rep, indent=2), encoding='utf-8')
            return rep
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


if __name__ == '__main__':
    res = asyncio.run(run_interactive(605.0))
    print(json.dumps({'passed': res['passed'], 'actual_duration_s': res['actual_duration_s'], 'cycles_completed': res['cycles_completed']}, indent=2))
    raise SystemExit(0 if res['passed'] else 1)
