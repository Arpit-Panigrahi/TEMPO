"""Drive the 064 Match Center in installed Chrome (CDP) against the real cached P3b data.

    python -B -X utf8 v3/rton/empirical/product_readiness_064/browser_p4.py "C:/Program Files/Google/Chrome/Application/chrome.exe"

Opens two IDSSE matches and one Metrica match (plus the development match), jumps between
moments with the keyboard and the timeline, opens and closes the after-the-fact panel (the
pitch pixels must return to the pre-pass view), drives the disclosure and the timeline slider
with real key presses, checks the screen-reader summary, and saves screenshots at 1440 px and 390 px to results/p4_screens/. Fails on any page exception,
console error, failed request or request leaving the loopback origin. Prints a JSON receipt.
"""
from __future__ import annotations

from contextlib import contextmanager
import json
import os
import subprocess
import urllib.request
from pathlib import Path
import socket
import statistics
import sys
from tempfile import TemporaryDirectory
from threading import Thread
import time

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[3]
sys.path[:0] = [str(ROOT), str(ROOT / 'src')]
from v3.rton.empirical.product_readiness_062.browser_check import Browser, connect  # noqa: E402

OUT = ROOT / 'results' / 'p4_screens'
MATCHES = (('DFL-MAT-J03WMX', 'idsse'), ('DFL-MAT-J03WOY', 'idsse'), ('metrica_game_2', 'metrica'),
           ('metrica_game_1', 'metrica-development'))
WIDTHS = ((1440, 900), (390, 844))


@contextmanager
def live_workstation(directory: Path):
    os.environ['TEMPO_ENV_FILE'] = str(directory / 'absent-settings')
    os.environ['TEMPO_ADMIN_KEY'] = 'synthetic-test-only'
    os.environ['TEMPO_VIDEO_DIR'] = str(directory / 'no-video')
    for key in ('GEMINI_API_KEY', 'GOOGLE_API_KEY'):
        os.environ.pop(key, None)
    import uvicorn
    from tempo.security import rate_limiter
    from v3.rton.empirical.product_readiness_064.workstation import create_app
    rate_limiter._history.clear()
    server = uvicorn.Server(uvicorn.Config(create_app(), log_level='warning', access_log=False))
    with socket.socket() as listener:
        listener.bind(('127.0.0.1', 0))
        port = listener.getsockname()[1]
        thread = Thread(target=server.run, kwargs={'sockets': [listener]}, daemon=True)
        thread.start()
        try:
            deadline = time.monotonic() + 20
            while not server.started:
                assert thread.is_alive() and time.monotonic() < deadline, 'app failed to start'
                time.sleep(0.03)
            yield f'http://127.0.0.1:{port}'
        finally:
            server.should_exit = True
            thread.join(timeout=10)


@contextmanager
def robust_chrome(executable: Path, directory: Path):
    """Like 062's installed_chrome, but teardown can never hang: Browser.close with a short
    timeout, then terminate, then kill."""
    profile = directory / 'chrome'
    command = [str(executable), '--headless=new', '--remote-debugging-port=0', f'--user-data-dir={profile}',
               '--disable-background-networking', '--disable-component-update', '--disable-sync',
               '--disable-default-apps', '--no-first-run', '--no-default-browser-check',
               '--proxy-server=http://127.0.0.1:9', '--proxy-bypass-list=127.0.0.1;localhost',
               '--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE 127.0.0.1, EXCLUDE localhost', 'about:blank']
    process = subprocess.Popen(command, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        port_file = profile / 'DevToolsActivePort'
        deadline = time.monotonic() + 15
        while not port_file.is_file():
            assert process.poll() is None and time.monotonic() < deadline, 'Local Chrome failed to start'
            time.sleep(0.03)
        port = int(port_file.read_text(encoding='ascii').splitlines()[0])
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        with opener.open(f'http://127.0.0.1:{port}/json', timeout=5) as response:
            page = next(t for t in json.load(response) if t['type'] == 'page')
        websocket = connect(page['webSocketDebuggerUrl'], proxy=None, max_size=5_000_000)
        try:
            yield Browser(websocket)
        finally:
            try:   # fire-and-forget close; never wait on a reply that may not come
                websocket.send(json.dumps({'id': 10**9, 'method': 'Browser.close', 'params': {}}))
            except Exception:  # noqa: BLE001 - teardown must not mask the real result
                pass
            try:
                websocket.close()
            except Exception:  # noqa: BLE001
                pass
    finally:
        for stop in (lambda: None, process.terminate, process.kill):
            if process.poll() is not None:
                break
            stop()
            try:
                process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                continue


# Dispatch a real key event and wait for two animation frames: keypress -> overlay painted.
TIMED_KEY = """(async () => {
  const mc = window.TempoMatchCenter, before = mc.state.moment;
  const t0 = performance.now();
  document.dispatchEvent(new KeyboardEvent('keydown', {key: '%s', bubbles: true}));
  await new Promise(r => requestAnimationFrame(() => requestAnimationFrame(r)));
  return {ms: performance.now() - t0, before, after: mc.state.moment, sync: mc.state.metrics.lastJumpMs};
})()"""

# A point on the timeline halfway between two consecutive moments of one period (so a tap there is
# seconds away from any moment), plus the time that x maps to.
TAP_TARGET = """(() => {
  const mc = window.TempoMatchCenter, ms = mc.state.data.moments;
  let k = Math.floor(ms.length * %f);
  while (k + 1 < ms.length && (ms[k + 1].period !== ms[k].period || ms[k + 1].clock_s - ms[k].clock_s < 4)) k++;
  const a = ms[k], b = ms[k + 1], period = a.period;
  const track = [...document.querySelectorAll('.track')].find(t => Number(t.dataset.period) === period);
  track.scrollIntoView({block: 'center'});
  const dur = mc.state.data.match.periods.find(p => p.period === period).duration_s;
  const r = track.getBoundingClientRect(), t = (a.clock_s + b.clock_s) / 2;
  const x = Math.round(r.left + r.width * t / dur), y = Math.round(r.top + r.height / 2);
  return {x, y, period, intended: (x - r.left) / r.width * dur, s_per_px: dur / r.width,
          gap_s: b.clock_s - a.clock_s, coarse: matchMedia('(pointer: coarse)').matches};
})()"""

# A tick isolated enough (neighbours >= 13 px away) for precise selection on a fine pointer.
ISOLATED_TICK = """(() => {
  const mc = window.TempoMatchCenter, ms = mc.state.data.moments;
  for (const track of document.querySelectorAll('.track')) {
    const period = Number(track.dataset.period), r = track.getBoundingClientRect();
    const dur = mc.state.data.match.periods.find(p => p.period === period).duration_s, pxs = r.width / dur;
    const mine = ms.map((m, i) => [m, i]).filter(([m]) => m.period === period);
    for (let j = 0; j < mine.length; j++) {
      const prev = j ? mine[j - 1][0].clock_s : -1e9, next = j + 1 < mine.length ? mine[j + 1][0].clock_s : 1e9;
      const c = mine[j][0].clock_s;
      if ((c - prev) * pxs >= 13 && (next - c) * pxs >= 13) {
        track.scrollIntoView({block: 'center'});
        const rr = track.getBoundingClientRect();
        return {x: rr.left + rr.width * c / dur, y: rr.top + rr.height / 2, index: mine[j][1]};
      }
    }
  }
  return null;
})()"""

TAP_STATE = """(() => {
  const s = window.TempoMatchCenter.state, chip = document.getElementById('nearestChip');
  return {moment: s.moment, period: s.period, clock: s.clock, playing: s.playing, last: s.metrics.lastTimeline,
          meta: document.getElementById('momentMeta').textContent,
          chip_visible: !chip.hidden && chip.getBoundingClientRect().height > 0, chip: chip.textContent,
          chip_index: chip.dataset.index === '' ? null : Number(chip.dataset.index),
          nearest: (() => { let b = null, d = 1e9; s.data.moments.forEach((m, i) => {
            if (m.period === s.period && Math.abs(m.clock_s - s.clock) < d) { d = Math.abs(m.clock_s - s.clock); b = i; } });
            return b; })()};
})()"""

# Re-check 1 in the page: hold a frame request of match A, switch to match B, then fail A's request.
STALE_SEEK = """(async () => {
  const mc = window.TempoMatchCenter, real = window.fetch, A = mc.state.matchId;
  let reject = null, heldUrl = null;
  window.fetch = function (u) {
    if (!reject && String(u).includes('/' + A + '/frames?')) {
      heldUrl = String(u);
      return new Promise((_, rej) => { reject = rej; });
    }
    return real.apply(this, arguments);
  };
  const last = mc.state.data.match.periods[mc.state.data.match.periods.length - 1];
  mc.seek(last.period, last.duration_s - 2);
  await new Promise(r => setTimeout(r, 50));   // the chunk cache calls fetch on a microtask
  const held = !!reject;
  await mc.loadMatch('%s', null);
  window.fetch = real;
  reject(new TypeError('held request for the old match failed'));
  await new Promise(r => setTimeout(r, 300));
  return {held, heldUrl, match: mc.state.matchId, moment: mc.state.moment,
          status: document.getElementById('pitchStatus').textContent,
          title: document.getElementById('momentTitle').textContent};
})()"""


def reset_rate_limit() -> None:
    """The app allows 120 requests/min per IP; this scripted run is faster than any person, so each
    page load starts with a fresh window (the in-process server shares this module's limiter)."""
    from tempo.security import rate_limiter
    rate_limiter._history.clear()


def click_at(b, x: float, y: float, touch: bool) -> None:
    if touch:
        for kind, points in (('touchStart', [{'x': x, 'y': y}]), ('touchEnd', [])):
            b.call('Input.dispatchTouchEvent', type=kind, touchPoints=points)
    else:
        for kind in ('mousePressed', 'mouseReleased'):
            b.call('Input.dispatchMouseEvent', type=kind, x=x, y=y, button='left', clickCount=1)
    time.sleep(0.15)


def timeline_taps(b, receipt, match_id, width) -> None:
    """Re-check 2: a tap seeks to the tapped time; the chip then jumps to the nearest moment."""
    touch = width < 600
    t = b.js(TAP_TARGET % 0.35)
    assert t['coarse'] == touch, t
    click_at(b, t['x'], t['y'], touch)
    s = b.js(TAP_STATE)
    assert s['moment'] is None and s['last']['mode'] == 'seek' and s['period'] == t['period'], (t, s)
    assert abs(s['clock'] - t['intended']) <= t['s_per_px'] * 0.75, (t, s)   # where the tap landed
    assert s['meta'].startswith('Paused between moments'), s
    assert s['chip_visible'] and s['chip'].startswith('Nearest moment: ') and s['chip_index'] == s['nearest'], s
    if touch and match_id == 'DFL-MAT-J03WMX':
        time.sleep(0.3)
        name = f'mobile_{match_id}_tap_seek.png'
        receipt['screens'].append({'file': name, 'bytes': screenshot(b, name)})
    chip = b.js("(() => { const r = document.getElementById('nearestChip').getBoundingClientRect();"
                " return {x: r.left + r.width / 2, y: r.top + r.height / 2}; })()")
    click_at(b, chip['x'], chip['y'], touch)
    j = b.js(TAP_STATE)
    assert j['moment'] == s['chip_index'] and not j['chip_visible'], (s, j)
    entry = {'match': match_id, 'width': width, 'touch': touch, 'tap_s': round(t['intended'], 2),
             'seeked_to_s': round(s['clock'], 2), 'between_moments_gap_s': round(t['gap_s'], 2),
             'chip': s['chip'], 'chip_jumped_to': j['moment']}
    if not touch:
        iso = b.js(ISOLATED_TICK)
        if iso:
            click_at(b, iso['x'], iso['y'], False)
            k = b.js(TAP_STATE)
            assert k['moment'] == iso['index'] and k['last']['mode'] == 'moment', (iso, k)
        entry['isolated_tick_pick'] = None if not iso else iso['index']
    receipt['timeline_taps'].append(entry)


STATE = """(() => {
  const mc = window.TempoMatchCenter, s = mc.state, m = s.data && s.data.moments[s.moment];
  const html = document.documentElement;
  return {match: s.matchId, moment: m ? m.n : null, period: s.period, clock: s.clock, playing: s.playing,
          counts: document.getElementById('counts').getAttribute('aria-label'),
          risk: document.getElementById('riskValue').textContent,
          dev: getComputedStyle(document.getElementById('devTag')).display !== 'none',
          vertical: s.vertical,
          dir: document.getElementById('dirLegend').textContent,
          moment_dir: m ? m.direction : null, moment_team: m ? m.team : null,
          after_open: document.getElementById('afterPanel').open,
          nav: [...document.querySelectorAll('.nav a')].map(a => a.textContent.trim()),
          honesty: document.querySelector('.honesty').innerText,
          overflow: html.scrollWidth > innerWidth + 1};
})()"""


# SHA-256 of the pitch canvas pixels: the after panel must leave no trace once closed.
CANVAS_HASH = """(async () => {
  await new Promise(r => requestAnimationFrame(() => requestAnimationFrame(r)));
  const c = document.getElementById('pitch');
  const d = c.getContext('2d').getImageData(0, 0, c.width, c.height).data;
  const h = new Uint8Array(await crypto.subtle.digest('SHA-256', d));
  return {hash: Array.from(h.slice(0, 12)).join('.'), after_drawn: !!window.TempoMatchCenter.state.metrics.afterDrawn,
          open: document.getElementById('afterPanel').open};
})()"""

A11Y = """(() => {
  const s = window.TempoMatchCenter.state, t = document.getElementById('timeline'), h1 = document.getElementById('matchTitle');
  return {live: document.getElementById('liveSummary').textContent, role: t.getAttribute('role'),
          valuenow: Number(t.getAttribute('aria-valuenow')), valuemax: Number(t.getAttribute('aria-valuemax')),
          valuetext: t.getAttribute('aria-valuetext'), period: s.period, clock: s.clock, moment: s.moment,
          playing: s.playing, open: document.getElementById('afterPanel').open,
          title_attr: h1.title, title_clipped: h1.scrollWidth > h1.clientWidth,
          title_ellipsis: getComputedStyle(h1).textOverflow,
          mini_legend: getComputedStyle(document.getElementById('miniLegend')).display,
          risk_label: document.querySelector('.risk-label').innerText,
          risk_sub: document.querySelector('.risk-sub').innerText,
          meta: document.getElementById('momentMeta').textContent,
          tip: document.getElementById('riskTip').textContent,
          base_rate: s.data.risk_model && s.data.risk_model.base_rate};
})()"""


def press(browser, key: str, code: str, vk: int, text: str = '') -> None:
    """A real (trusted) key press through CDP, so native behaviour such as <summary> toggling runs."""
    for kind in ('keyDown', 'keyUp'):
        params = {'type': kind, 'key': key, 'code': code, 'windowsVirtualKeyCode': vk, 'nativeVirtualKeyCode': vk}
        if kind == 'keyDown' and text:
            params['text'] = text
        browser.call('Input.dispatchKeyEvent', **params)
    time.sleep(0.12)


def after_panel_round_trip(b, receipt, tag, match_id, width) -> None:
    """Finding 1: open shows the pass; closing repaints the exact pre-pass pixels."""
    pre = b.js(CANVAS_HASH)
    assert not pre['after_drawn'] and not pre['open'], pre
    b.js("document.getElementById('afterSummary').click()")
    b.until("window.TempoMatchCenter.state.metrics.afterDrawn === true", 10)
    opened = b.js(CANVAS_HASH)
    assert opened['open'] and opened['after_drawn'] and opened['hash'] != pre['hash'], (pre, opened)
    b.js("document.getElementById('afterSummary').click()")
    closed = b.js(CANVAS_HASH)
    assert not closed['open'] and not closed['after_drawn'] and closed['hash'] == pre['hash'], (pre, closed)
    receipt['after_round_trip'].append({'match': match_id, 'width': width, 'pre': pre['hash'],
                                        'open_differs': True, 'closed_equals_pre': True})


def keyboard_and_a11y(b, receipt, match_id, width) -> None:
    """Finding 5: Space/Enter on the disclosure toggle it without playback; the timeline is a slider."""
    a = b.js(A11Y)
    assert a['live'].startswith('Moment ') and ' safe, ' in a['live'] and 'estimated risk' in a['live'], a
    assert 'options: #' in a['live'], a
    assert a['role'] == 'slider' and a['valuemax'] > 0, a
    assert 'Pass detected ~0.2 s later (found from ball movement after the fact)' in a['meta'], a
    assert 'position and speed' in a['tip'] and 'only from where' not in a['tip'], a
    assert a['risk_label'].startswith('Chance of losing the ball around this pass'), a
    assert 'approximate timing' in a['risk_sub'], a
    assert a['base_rate'] is not None, a
    if width < 600:
        assert a['mini_legend'] != 'none' and a['title_ellipsis'] == 'ellipsis' and a['title_attr'], a
    b.js("document.getElementById('afterSummary').focus()")
    press(b, ' ', 'Space', 32, ' ')
    k1 = b.js(A11Y)
    assert k1['open'] and not k1['playing'], k1
    press(b, 'Enter', 'Enter', 13, '\r')
    k2 = b.js(A11Y)
    assert not k2['open'] and not k2['playing'], k2
    hashes = b.js(CANVAS_HASH)
    assert not hashes['after_drawn'], hashes
    b.js("document.getElementById('timeline').focus()")
    start = b.js(A11Y)
    press(b, 'ArrowRight', 'ArrowRight', 39)
    r = b.js(A11Y)
    assert r['moment'] is None and abs(r['valuenow'] - start['valuenow'] - 5) <= 1 and not r['playing'], (start, r)
    press(b, 'End', 'End', 35)
    e = b.js(A11Y)
    assert e['valuenow'] == e['valuemax'], e
    press(b, 'Home', 'Home', 36)
    h = b.js(A11Y)
    assert h['valuenow'] == 0 and h['period'] == 1 and h['clock'] == 0, h
    receipt['keyboard'].append({'match': match_id, 'width': width, 'summary_space_toggles': True,
                                'summary_enter_toggles': True, 'slider': [start['valuenow'], r['valuenow'],
                                                                         e['valuenow'], h['valuenow']],
                                'live': a['live'][:160]})


def screenshot(browser, name: str) -> int:
    path = OUT / name
    browser.shot(OUT, name)
    return path.stat().st_size


def run(executable: Path) -> dict:
    OUT.mkdir(parents=True, exist_ok=True)
    receipt = {'screens': [], 'jumps_ms': [], 'jumps_sync_ms': [], 'checks': [], 'after_round_trip': [],
               'keyboard': [], 'timeline_taps': [], 'stale_seek': []}
    with TemporaryDirectory(prefix='tempo-064-') as temp, live_workstation(Path(temp)) as origin:
        with robust_chrome(executable, Path(temp)) as b:
            for domain in ('Runtime', 'Network', 'Page', 'Log'):
                b.call(domain + '.enable')
            for width, height in WIDTHS:
                b.call('Emulation.setDeviceMetricsOverride', width=width, height=height,
                       deviceScaleFactor=1, mobile=width < 600)
                b.call('Emulation.setTouchEmulationEnabled', enabled=width < 600, maxTouchPoints=5)
                for match_id, kind in MATCHES:
                    if width < 600 and kind == 'metrica-development':
                        continue
                    reset_rate_limit()
                    b.call('Page.navigate', url=f'{origin}/matches?match={match_id}')
                    b.until("document.readyState === 'complete' && !!window.TempoMatchCenter", 20)
                    b.until(f"window.TempoMatchCenter.state.matchId === '{match_id}' && "
                            "window.TempoMatchCenter.state.moment === 0", 30)
                    # Keyboard: next x3, previous x1; each must pause on a moment.
                    for key in ('ArrowRight', 'ArrowRight', 'ArrowRight', 'ArrowLeft'):
                        r = b.js(TIMED_KEY % key)
                        assert r['after'] == r['before'] + (1 if key == 'ArrowRight' else -1), r
                        receipt['jumps_ms'].append(round(r['ms'], 2))
                        receipt['jumps_sync_ms'].append(round(r['sync'], 2))
                    # Timeline: a tap seeks to the tapped time (never a distant moment); the chip
                    # jumps to the nearest moment; isolated ticks are still picked on desktop.
                    timeline_taps(b, receipt, match_id, width)
                    click = receipt['timeline_taps'][-1]
                    s = b.js(STATE)
                    assert s['nav'] == ['Match Center', 'Replay', 'Research case'], s['nav']
                    assert 'Not validated for live use' in s['honesty'] and not s['overflow'], s
                    assert s['dev'] == (kind == 'metrica-development'), s
                    arrows = {('left_to_right', False): '\u2192', ('right_to_left', False): '\u2190',
                              ('left_to_right', True): '\u2191', ('right_to_left', True): '\u2193'}
                    assert s['vertical'] == (width < 600), s
                    expected = arrows[(s['moment_dir'], s['vertical'])]
                    assert expected in s['dir'], s
                    receipt['checks'].append({'match': match_id, 'width': width, 'moment': s['moment'],
                                              'counts': s['counts'], 'risk': s['risk'], 'dir': s['dir'],
                                              'timeline_click': click})
                    tag = 'desktop' if width > 600 else 'mobile'
                    after_panel_round_trip(b, receipt, tag, match_id, width)
                    time.sleep(0.25)
                    name = f'{tag}_{match_id}_moment.png'
                    receipt['screens'].append({'file': name, 'bytes': screenshot(b, name)})
                    if kind == 'idsse' and match_id == 'DFL-MAT-J03WMX':
                        b.js("document.getElementById('riskInfo').click()")
                        b.js("document.getElementById('afterSummary').click()")
                        b.until("document.getElementById('afterBody').innerText.includes('urnover') || "
                                "document.getElementById('afterBody').innerText.includes('Ball lost')", 10)
                        if width < 600:
                            b.js("document.getElementById('afterPanel').scrollIntoView()")
                        time.sleep(0.25)
                        name = f'{tag}_{match_id}_after_open.png'
                        receipt['screens'].append({'file': name, 'bytes': screenshot(b, name)})
                        b.js("document.getElementById('afterSummary').click()")
                        b.js("document.getElementById('riskInfo').click()")
                        b.until("window.TempoMatchCenter.state.metrics.afterDrawn === false", 5)
                        if width < 600:
                            b.js("window.scrollTo(0, 0)")
                        time.sleep(0.25)
                        name = f'{tag}_{match_id}_after_closed.png'
                        receipt['screens'].append({'file': name, 'bytes': screenshot(b, name)})
                    keyboard_and_a11y(b, receipt, match_id, width)
                    if kind == 'metrica' and width > 600:
                        b.js('window.TempoMatchCenter.play()')
                        time.sleep(1.5)
                        b.js('window.TempoMatchCenter.stop()')
                        time.sleep(0.2)
                        name = f'{tag}_{match_id}_playing.png'
                        receipt['screens'].append({'file': name, 'bytes': screenshot(b, name)})
            # Re-check 1 at 390 px: a held old-match frame request failing after a switch shows nothing.
            b.call('Emulation.setDeviceMetricsOverride', width=390, height=844, deviceScaleFactor=1, mobile=True)
            reset_rate_limit()
            b.call('Page.navigate', url=f'{origin}/matches?match=DFL-MAT-J03WMX')
            b.until("!!window.TempoMatchCenter && window.TempoMatchCenter.state.matchId === 'DFL-MAT-J03WMX' && "
                    "window.TempoMatchCenter.state.moment === 0", 30)
            st = b.js(STALE_SEEK % 'metrica_game_2')
            assert st['held'] and st['match'] == 'metrica_game_2' and st['moment'] == 0, st
            assert st['status'] == '' and 'failed' not in st['title'], st
            receipt['stale_seek'].append(st)
            errors = [e for e in b.events if e['method'] == 'Runtime.exceptionThrown'
                      or (e['method'] == 'Runtime.consoleAPICalled' and e['params']['type'] == 'error')
                      or (e['method'] == 'Log.entryAdded' and e['params']['entry']['level'] == 'error')]
            failed = [e['params'].get('errorText') for e in b.events if e['method'] == 'Network.loadingFailed'
                      and not e['params'].get('canceled')]
            external = sorted({e['params']['request']['url'] for e in b.events
                               if e['method'] == 'Network.requestWillBeSent'
                               and not e['params']['request']['url'].startswith((origin + '/', 'data:', 'blob:'))})
            receipt.update({'browser': b.call('Browser.getVersion')['product'], 'console_errors': len(errors),
                            'error_samples': [json.dumps(e)[:400] for e in errors[:3]],
                            'failed_requests': failed, 'external_requests': external})
    j = receipt['jumps_ms']
    receipt['jump_summary_ms'] = {'n': len(j), 'median': round(statistics.median(j), 2),
                                  'p95': round(sorted(j)[max(0, int(0.95 * len(j)) - 1)], 2), 'max': max(j)}
    big = [s for s in receipt['screens'] if s['bytes'] >= 1_000_000]
    assert not big, big
    assert receipt['console_errors'] == 0 and not receipt['external_requests'] and not failed, receipt
    assert receipt['jump_summary_ms']['max'] < 150, receipt['jump_summary_ms']
    return receipt


if __name__ == '__main__':
    print(json.dumps(run(Path(sys.argv[1])), indent=1))
