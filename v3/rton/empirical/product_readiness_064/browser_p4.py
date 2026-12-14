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
from v3.rton.empirical.product_readiness_062.browser_check import installed_chrome  # noqa: E402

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


# Dispatch a real key event and wait for two animation frames: keypress -> overlay painted.
TIMED_KEY = """(async () => {
  const mc = window.TempoMatchCenter, before = mc.state.moment;
  const t0 = performance.now();
  document.dispatchEvent(new KeyboardEvent('keydown', {key: '%s', bubbles: true}));
  await new Promise(r => requestAnimationFrame(() => requestAnimationFrame(r)));
  return {ms: performance.now() - t0, before, after: mc.state.moment, sync: mc.state.metrics.lastJumpMs};
})()"""

CLICK_TICK = """(() => {
  const mc = window.TempoMatchCenter, ms = mc.state.data.moments;
  const target = ms[Math.floor(ms.length * %f)];
  const track = [...document.querySelectorAll('.track')].find(t => Number(t.dataset.period) === target.period);
  const dur = mc.state.data.match.periods.find(p => p.period === target.period).duration_s;
  const r = track.getBoundingClientRect();
  const x = r.left + r.width * target.clock_s / dur, y = r.top + r.height / 2;
  track.dispatchEvent(new MouseEvent('click', {clientX: x, clientY: y, bubbles: true}));
  const got = mc.state.moment == null ? null : ms[mc.state.moment];
  return {target: target.n, got: got && got.n, near: got ? Math.abs(got.clock_s - target.clock_s) : null,
          paused: !mc.state.playing};
})()"""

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
               'keyboard': []}
    with TemporaryDirectory(prefix='tempo-064-') as temp, live_workstation(Path(temp)) as origin:
        with installed_chrome(executable, Path(temp)) as b:
            for domain in ('Runtime', 'Network', 'Page', 'Log'):
                b.call(domain + '.enable')
            for width, height in WIDTHS:
                b.call('Emulation.setDeviceMetricsOverride', width=width, height=height,
                       deviceScaleFactor=1, mobile=width < 600)
                for match_id, kind in MATCHES:
                    if width < 600 and kind == 'metrica-development':
                        continue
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
                    # Timeline: click a tick a third of the way in; it must jump there and pause.
                    click = b.js(CLICK_TICK % 0.35)
                    assert click['got'] is not None and click['paused'] and click['near'] < 30, click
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
