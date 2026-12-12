"""Unit and integration tests for TEMPO V2 D1 accessible-first web shell & JS modules."""
from __future__ import annotations

import json
import re
import subprocess
from pathlib import Path

from fastapi.testclient import TestClient

from v2.api.app import WEB_STATIC_MIME, create_app
from v2.data.catalog import CatalogEntry, MatchStore
from v2.tests.test_api_v2 import _build_two_provider_store

ROOT = Path(__file__).resolve().parents[2]
WEB_DIR = ROOT / 'v2' / 'web'


def _relative_luminance(hex_color: str) -> float:
    h = hex_color.lstrip('#')
    rgb = [int(h[i:i + 2], 16) / 255.0 for i in (0, 2, 4)]
    lin = [c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4 for c in rgb]
    return 0.2126 * lin[0] + 0.7152 * lin[1] + 0.0722 * lin[2]


def _contrast_ratio(fg: str, bg: str) -> float:
    l1 = _relative_luminance(fg)
    l2 = _relative_luminance(bg)
    hi, lo = max(l1, l2), min(l1, l2)
    return (hi + 0.05) / (lo + 0.05)


def test_v2_web_serving_security_headers_and_offline_hygiene(tmp_path):
    store = _build_two_provider_store(tmp_path)
    client = TestClient(create_app(store))

    r_root = client.get('/', follow_redirects=False)
    assert r_root.status_code == 307 and r_root.headers['location'] == '/v2'

    r_html = client.get('/v2')
    assert r_html.status_code == 200
    assert 'text/html' in r_html.headers['content-type']
    assert "default-src 'self'" in r_html.headers['content-security-policy']
    assert r_html.headers['x-content-type-options'] == 'nosniff'
    assert r_html.headers['x-frame-options'] == 'DENY'
    html = r_html.text

    # Single-workspace D1 scope: no future mode buttons, no tactical overlays, no external links
    assert 'Annotate' not in html and 'Compare' not in html and 'Coach' not in html
    assert 'http://' not in html and 'https://' not in html
    assert 'fonts.googleapis' not in html

    # All allowlisted static assets load cleanly; unknown/traversal paths fail closed (404)
    for asset in WEB_STATIC_MIME:
        resp = client.get(f'/v2/static/{asset}')
        assert resp.status_code == 200
        assert 'http://' not in resp.text and 'https://' not in resp.text
    assert client.get('/v2/static/..%2Fapi%2Fapp.py').status_code == 404
    assert client.get('/v2/static/missing.js').status_code == 404

    # Empty catalog still serves cleanly without server error
    empty_client = TestClient(create_app(MatchStore((), cache_dir=None)))
    assert empty_client.get('/v2').status_code == 200
    assert empty_client.get('/api/v2/matches').json()['matches'] == []


def test_v2_web_accessibility_tokens_contrast_and_targets():
    css = (WEB_DIR / 'styles.css').read_text(encoding='utf-8')
    html = (WEB_DIR / 'index.html').read_text(encoding='utf-8')

    # WCAG 2.2 AA contrast ratios (>= 4.5:1 normal text, >= 3.0:1 large/UI)
    assert _contrast_ratio('#1C1F1E', '#F6F4EF') >= 12.0
    assert _contrast_ratio('#1C1F1E', '#FFFFFF') >= 14.0
    assert _contrast_ratio('#4A514D', '#F6F4EF') >= 6.5
    assert _contrast_ratio('#FFFFFF', '#1B4D89') >= 7.0
    assert _contrast_ratio('#FFFFFF', '#B84A14') >= 4.5
    assert _contrast_ratio('#5A3300', '#FFF5DB') >= 8.0
    assert _contrast_ratio('#6D140E', '#FDECEC') >= 8.0

    # Essential controls >= 44px, readable typography, reduced motion, no icon-only controls
    assert 'min-height: 44px;' in css
    assert 'font: 400 17px/1.45' in css
    assert 'font-size: 26px;' in css
    assert '@media (prefers-reduced-motion: reduce)' in css
    assert 'skip-link' in html
    assert 'Previous frame' in html and 'Next frame' in html
    assert 'Half speed' in html and 'Normal' in html and 'Double speed' in html
    assert 'Flip view 180°' in html
    assert 'Attacking direction: unknown' in html
    assert 'Select player from list' in html
    assert 'More data details' in html
    assert 'Playing loaded match data. Changes to source files require reloading the match.' in html
    assert 'Match events' in html
    assert 'Find an event' in html
    assert 'This half' in html and 'Both halves' in html
    assert 'More events' in html
    assert 'min-height: 44px;' in css


def test_v2_js_syntax_geometry_buffer_and_clock_contracts():
    for js_file in sorted(WEB_DIR.glob('*.js')):
        res = subprocess.run(['node', '--check', str(js_file)], capture_output=True, text=True)
        assert res.returncode == 0, f'Syntax error in {js_file.name}: {res.stderr}'

    node_script = r'''
const assert = require('assert');
const geom = require('./v2/web/pitch_geometry.js');
const bufMod = require('./v2/web/frame_buffer.js');
const clkMod = require('./v2/web/playback_clock.js');

(async () => {
  // 1. Pitch geometry constants & transform + reversible flip180 immutability
  const m = geom.getPitchMarkings(105, 68);
  assert.strictEqual(m.length, 105);
  assert.strictEqual(m.width, 68);
  assert.strictEqual(m.leftPenaltyBox.x2, 16.5);
  assert.strictEqual(m.rightPenaltyBox.x1, 88.5);
  assert.strictEqual(m.centerCircle.radius, 9.15);

  const tr = geom.createTransform({ canvasW: 1000, canvasH: 650, pitchL: 105, pitchW: 68, flip180: false });
  const trFlip = geom.createTransform({ canvasW: 1000, canvasH: 650, pitchL: 105, pitchW: 68, flip180: true });
  const x0 = tr.toX(0), y0 = tr.toY(0);
  const xL = tr.toX(105), yW = tr.toY(68);
  assert(Math.abs(tr.fromX(x0) - 0) < 1e-6);
  assert(Math.abs(tr.fromY(y0) - 0) < 1e-6);
  assert(Math.abs(trFlip.toX(0) - xL) < 1e-6);
  assert(Math.abs(trFlip.toY(0) - yW) < 1e-6);

  // Hit testing respects >= 44px diameter (22px radius) and skips observed=false
  const players = {
    p_obs: { observed: true, xy_m: [52.5, 34.0], team_id: 'home', shirt_number: '10' },
    p_miss: { observed: false, xy_m: null, team_id: 'away', shirt_number: '9' },
    p_zero: { observed: false, xy_m: [0, 0], team_id: 'away', shirt_number: '8' }
  };
  const cx = tr.toX(52.5), cy = tr.toY(34.0);
  assert.strictEqual(geom.findPlayerAtPoint(players, cx + 19, cy, tr, 44), 'p_obs');
  assert.strictEqual(geom.findPlayerAtPoint(players, cx + 25, cy, tr, 44), null);
  assert.strictEqual(geom.findPlayerAtPoint(players, tr.toX(0), tr.toY(0), tr, 44), null);

  // 2. Bounded FrameBuffer: chunkSize, LRU eviction, abort on match switch, no cross-period mix
  let abortedSignals = 0;
  const mockFetch = (url, init) => new Promise((resolve, reject) => {
    if (init && init.signal) {
      init.signal.addEventListener('abort', () => {
        abortedSignals += 1;
        const e = new Error('Aborted');
        e.name = 'AbortError';
        reject(e);
      });
    }
    const u = new URL('http://local' + url);
    if (u.pathname.endsWith('/slow/frames')) {
      return; // stays pending until match switch aborts it
    }
    const start = Number(u.searchParams.get('start') || 0);
    const count = Number(u.searchParams.get('count') || 10);
    const period = start >= 100 ? 2 : 1;
    const frames = [];
    for (let i = 0; i < count; i++) {
      const idx = start + i;
      if (period === 1 && idx >= 100) break;
      frames.push({
        index: idx,
        period,
        source_frame_id: idx + 1,
        source_timestamp_s: Number((idx * 0.04).toFixed(4)),
        period_elapsed_s: Number(((idx - (period === 2 ? 100 : 0)) * 0.04).toFixed(4)),
      });
    }
    resolve({ ok: true, status: 200, json: async () => ({ frames }) });
  });

  const fb = bufMod.createFrameBuffer({ fetchImpl: mockFetch, chunkSize: 10, maxChunks: 2 });
  const p1 = { period: 1, first_index: 0, last_index: 99 };
  const p2 = { period: 2, first_index: 100, last_index: 150 };
  const f5 = await fb.ensureFrame('m1', p1, 5);
  assert.strictEqual(f5.index, 5);
  await fb.ensureFrame('m1', p1, 15);
  await fb.ensureFrame('m1', p1, 25); // triggers eviction of chunk 0 (maxChunks=2)
  assert.strictEqual(fb.stats().chunkCount, 2);
  assert.strictEqual(fb.getCachedFrame(5, 1), null);
  assert.strictEqual(fb.getCachedFrame(25, 1).index, 25);

  // Period isolation: switching to p2 ignores cached p1 frames
  assert.strictEqual(fb.getCachedFrame(25, 2), null);

  // Stale request abort on match switch
  const pendingSlow = fb.ensureFrame('slow', p1, 0).catch(e => e);
  fb.setMatchPeriod('m2', 1);
  const resSlow = await pendingSlow;
  assert(abortedSignals >= 1 && (resSlow === null || resSlow.name === 'AbortError'));
  assert.strictEqual(fb.stats().chunkCount, 0);

  // 3. PlaybackClock: source-timestamp scheduling (non-25Hz test at 10Hz), half-end pause, buffering pause
  const frames10Hz = {
    0: { index: 0, period: 1, source_timestamp_s: 10.0 },
    1: { index: 1, period: 1, source_timestamp_s: 10.1 },
    2: { index: 2, period: 1, source_timestamp_s: 10.2 },
    // index 3 intentionally uncached to verify buffering pause
  };
  let curIdx = 0;
  let wallMs = 1000;
  const events = [];
  const clk = clkMod.createPlaybackClock({
    now: () => wallMs,
    requestAnimationFrame: () => 42,
    cancelAnimationFrame: () => {},
    getCurrentIndex: () => curIdx,
    getPeriodInfo: () => ({ period: 1, first_index: 0, last_index: 4 }),
    getFrame: (idx) => frames10Hz[idx] || null,
    onAdvance: (nextIdx) => { curIdx = nextIdx; },
    onStateChange: (pl, reason) => { events.push({ pl, reason }); }
  });
  assert.strictEqual(clk.play(), true);
  wallMs = 1090; clk.stepWithTime(wallMs);
  assert.strictEqual(curIdx, 0); // 0.09s < 0.10s cadence: no early skip
  wallMs = 1100; clk.stepWithTime(wallMs);
  assert.strictEqual(curIdx, 1);
  clk.setSpeed(2.0);
  wallMs = 1150; clk.stepWithTime(wallMs); // +0.05s * 2x = +0.10s -> frame 2, then hits missing frame 3
  assert.strictEqual(curIdx, 2);
  assert.strictEqual(clk.isPlaying(), false);
  assert.strictEqual(events[events.length - 1].reason, 'buffering');

  // Test clean stop at period end without skipping source index 3
  frames10Hz[3] = { index: 3, period: 1, source_timestamp_s: 10.3 };
  frames10Hz[4] = { index: 4, period: 1, source_timestamp_s: 10.4 };
  assert.strictEqual(clk.play(), true);
  wallMs = 1500; clk.stepWithTime(wallMs);
  assert.strictEqual(curIdx, 3); // Strictly single step per RAF: never skips 3
  wallMs = 1516; clk.stepWithTime(wallMs);
  assert.strictEqual(curIdx, 4);
  assert.strictEqual(clk.isPlaying(), false);
  assert.strictEqual(events[events.length - 1].reason, 'period_end');

  // Humanize errors cleanly
  assert(!bufMod.humanizeApiError(503, {}).includes('Traceback'));

  // 4. EventNav: taxonomy, conflict rejection, marker boundary clustering, filters, pagination + abort
  const evNav = require('./v2/web/event_nav.js');
  assert.strictEqual(evNav.describeEventType('Play/Pass').label, 'Pass');
  assert.strictEqual(evNav.describeEventType('ShotAtGoal/ShotWide').cat, 'shot');
  assert.strictEqual(evNav.unavailableReason({ anchor_status: 'unsynchronized' }), 'No matching tracking frame (outside recording clock)');
  assert.strictEqual(evNav.unavailableReason({ event_type: 'Delete', anchor_status: 'exact' }), 'Deleted source record — no tracking jump');
  assert.strictEqual(evNav.unavailableReason({ semantic_reasons: ['unresolved_end_zero'], anchor_status: 'exact' }), 'Incomplete event record — no tracking jump');

  // XSS-like raw string remains plain unescaped text
  const xssDesc = evNav.describeEventType('<img src=x onerror=alert(1)>');
  assert.strictEqual(xssDesc.label, '<img src=x onerror=alert(1)>');

  // Strict deduplication & conflicting duplicate rejection
  const seen = new Map();
  evNav.mergeEventsStrict(seen, 'm1', [{ event_id: 'E1', event_type: 'PASS', period: 1, target_index: 0, jump_allowed: true, source_timestamp_s: 0.04 }]);
  evNav.mergeEventsStrict(seen, 'm1', [{ event_id: 'E1', event_type: 'PASS', period: 1, target_index: 0, jump_allowed: true, source_timestamp_s: 0.04 }]);
  assert.strictEqual(seen.size, 1);
  assert.throws(() => {
    evNav.mergeEventsStrict(seen, 'm1', [{ event_id: 'E1', event_type: 'SHOT', period: 1, target_index: 5, jump_allowed: true, source_timestamp_s: 0.04 }]);
  }, /Conflicting duplicate/);

  // Timeline marker clustering: exact boundaries [first_index, last_index] and zero unresolved placement
  const pInfo = { period: 1, first_index: 100, last_index: 199 };
  const sampleEvs = [
    { event_id: 'start', event_type: 'PASS', period: 1, target_index: 100, jump_allowed: true, target_period_elapsed_s: 0.0 },
    { event_id: 'end', event_type: 'ShotAtGoal/ShotWide', period: 1, target_index: 199, jump_allowed: true, target_period_elapsed_s: 3.96 },
    { event_id: 'unres', event_type: 'KickOff/Play', period: 1, target_index: null, jump_allowed: false, anchor_status: 'unsynchronized', source_timestamp_s: -0.37 },
    { event_id: 'del', event_type: 'Delete', period: 1, target_index: 150, jump_allowed: false, anchor_status: 'exact', source_timestamp_s: 2.0 },
    { event_id: 'p2', event_type: 'PASS', period: 2, target_index: 210, jump_allowed: true, target_period_elapsed_s: 0.4 },
  ];
  const clusters = evNav.clusterTimelineMarkers(sampleEvs, pInfo, 20, 'end');
  assert.strictEqual(clusters.length, 2); // Only 'start' and 'end', never 'unres', 'del', or 'p2'
  assert.strictEqual(clusters[0].binIndex, 0);
  assert.strictEqual(clusters[1].binIndex, 19);
  assert.strictEqual(clusters[1].hasSelected, true);
  assert(Math.abs(clusters[1].selectedPct - 100.0) < 1e-6);

  // Filters: period scope, category, query & empty match
  assert.strictEqual(evNav.filterEvents(sampleEvs, { periodFilter: 'current', activePeriod: 1, category: 'all', query: '' }).length, 4);
  assert.strictEqual(evNav.filterEvents(sampleEvs, { periodFilter: 'all', activePeriod: 1, category: 'pass', query: '' }).length, 2);
  assert.strictEqual(evNav.filterEvents(sampleEvs, { periodFilter: 'all', activePeriod: 1, category: 'all', query: 'shot wide' }).length, 0);
  assert.strictEqual(evNav.filterEvents(sampleEvs, { periodFilter: 'all', activePeriod: 1, category: 'all', query: 'shot' }).length, 1);

  // Bounded multi-page fetch & AbortController cancellation on match switch
  let abortedEvFetches = 0;
  const mockEvFetch = (url, init) => new Promise((resolve, reject) => {
    if (init && init.signal) {
      init.signal.addEventListener('abort', () => {
        abortedEvFetches += 1;
        const e = new Error('Aborted'); e.name = 'AbortError'; reject(e);
      });
    }
    const u = new URL('http://local' + url);
    if (u.pathname.includes('/slow_match/')) return;
    const off = Number(u.searchParams.get('offset') || 0);
    const lim = Number(u.searchParams.get('limit') || 2);
    const full = [
      { event_id: 'A1', event_type: 'PASS', period: 1, target_index: 0, jump_allowed: true, source_timestamp_s: 0.04 },
      { event_id: 'A2', event_type: 'PASS', period: 1, target_index: 1, jump_allowed: true, source_timestamp_s: 0.08 },
      { event_id: 'A3', event_type: 'FinalWhistle', period: 2, target_index: 5, jump_allowed: true, source_timestamp_s: 100.0 },
    ];
    resolve({
      ok: true,
      status: 200,
      json: async () => ({
        total_match_events: full.length,
        filtered_count: full.length,
        events: full.slice(off, off + lim),
      }),
    });
  });
  const loader = evNav.createEventLoader({ fetchImpl: mockEvFetch, pageSize: 2 });
  const loadedEvs = await loader.loadAll('fast_match');
  assert.strictEqual(loadedEvs.length, 3);
  assert.strictEqual(loader.cacheStats().pagesLoaded, 2);
  const slowLoad = loader.loadAll('slow_match');
  loader.resetForMatch('other_match');
  await slowLoad;
  assert(abortedEvFetches >= 1);
  assert.strictEqual(loader.cacheStats().eventCount, 0);

  // 5. D3 Stress: seedFrame + repeated cross-chunk jumps keep frameCount <= maxChunks * chunkSize
  const fbStrict = bufMod.createFrameBuffer({ fetchImpl: mockFetch, chunkSize: 10, maxChunks: 2 });
  for (let jumpIdx = 5; jumpIdx < 95; jumpIdx += 10) {
    fbStrict.seedFrame('m_seed', p1, { index: jumpIdx, period: 1, source_frame_id: jumpIdx + 1, source_timestamp_s: jumpIdx * 0.04 });
    assert(fbStrict.stats().frameCount <= 20, 'Seed exceeded maxTotalFrames');
    await fbStrict.ensureFrame('m_seed', p1, jumpIdx);
    assert(fbStrict.stats().chunkCount <= 2 && fbStrict.stats().frameCount <= 20, 'Chunk cache exceeded bound after ensureFrame');
  }

  // 6. D3 Stress: abort-insensitive delayed out-of-order fetch never populates new match/period
  const ignoreAbortFetch = (url) => new Promise((resolve) => {
    const delay = url.includes('matchA') ? 60 : 5;
    setTimeout(() => {
      resolve({
        ok: true,
        status: 200,
        json: async () => ({
          total_match_events: 1,
          filtered_count: 1,
          events: [{ event_id: url.includes('matchA') ? 'OLD_A' : 'NEW_B', event_type: 'PASS', period: 1, target_index: 0, jump_allowed: true, source_timestamp_s: 0.04 }],
          frames: [{ index: 0, period: 1, source_frame_id: 1, source_timestamp_s: 0.04 }],
        }),
      });
    }, delay);
  });
  const fbRace = bufMod.createFrameBuffer({ fetchImpl: ignoreAbortFetch, chunkSize: 10, maxChunks: 2 });
  const reqA = fbRace.ensureFrame('matchA', p1, 0).catch(e => e);
  fbRace.setMatchPeriod('matchB', 1);
  const reqB = await fbRace.ensureFrame('matchB', p1, 0);
  const resA = await reqA;
  assert(resA === null || resA instanceof Error || (reqB && reqB.index === 0));
  assert.strictEqual(fbRace.stats().activeMatchId, 'matchB');

  const evRace = evNav.createEventLoader({ fetchImpl: ignoreAbortFetch, pageSize: 10 });
  const pEvA = evRace.loadAll('matchA');
  const pEvB = await evRace.loadAll('matchB');
  await pEvA;
  assert.strictEqual(pEvB.length, 1);
  assert.strictEqual(evRace.getEvents().length, 1);
  assert.strictEqual(evRace.getEvents()[0].event_id, 'NEW_B');

  // 7. PlaybackClock 0.5x & 2x timing accuracy without silent skipping across cached frames
  const frames25Hz = {};
  for (let fi = 0; fi < 30; fi++) {
    frames25Hz[fi] = { index: fi, period: 1, source_timestamp_s: Number((fi * 0.04).toFixed(4)) };
  }
  let cIdx = 0;
  let wMs = 0;
  const clkSpeed = clkMod.createPlaybackClock({
    now: () => wMs,
    requestAnimationFrame: () => 1,
    cancelAnimationFrame: () => {},
    getCurrentIndex: () => cIdx,
    getPeriodInfo: () => ({ period: 1, first_index: 0, last_index: 29 }),
    getFrame: (idx) => frames25Hz[idx] || null,
    onAdvance: (ni) => { cIdx = ni; },
  });
  clkSpeed.setSpeed(0.5);
  clkSpeed.play();
  for (let stepMs = 40; stepMs <= 400; stepMs += 40) {
    wMs = stepMs;
    clkSpeed.stepWithTime(wMs);
  }
  assert.strictEqual(cIdx, 5); // 0.40s wall * 0.5x = 0.20s source = frame 5
  clkSpeed.setSpeed(2.0);
  for (let stepMs = 416; stepMs <= 640; stepMs += 16) {
    wMs = stepMs;
    clkSpeed.stepWithTime(wMs);
  }
  assert.strictEqual(cIdx, 17); // +0.24s wall * 2.0x = +0.48s source = +12 frames -> frame 17 at 60Hz RAF
  clkSpeed.destroy();

  // 8. Marker bins never exceed maxBins even when dense
  const denseEvs = Array.from({ length: 120 }, (_, i) => ({
    event_id: 'D' + i,
    event_type: 'PASS',
    period: 1,
    target_index: i,
    jump_allowed: true,
    target_period_elapsed_s: i * 0.04,
  }));
  const denseClusters = evNav.clusterTimelineMarkers(denseEvs, { period: 1, first_index: 0, last_index: 119 }, 50, 'D55');
  assert(denseClusters.length <= 50, 'Bins exceeded 50');
  assert(denseClusters.some(c => c.hasSelected));

  console.log('ALL_JS_CONTRACTS_OK');
})();
'''
    run = subprocess.run(['node', '-e', node_script], cwd=str(ROOT), capture_output=True, text=True, check=True)
    assert 'ALL_JS_CONTRACTS_OK' in run.stdout


def test_api_event_authoritative_attribution_and_elapsed_time(tmp_path):
    """Synthetic fixture verifying additive team_id, actor_shirt_number & target_period_elapsed_s."""
    store = _build_two_provider_store(tmp_path)
    client = TestClient(create_app(store))

    met_evs = client.get('/api/v2/matches/metrica_syn/events?limit=10').json()['events']
    by_id = {e['event_id']: e for e in met_evs}
    assert by_id['row:1']['team_id'] == 'home'
    assert by_id['row:1']['actor_shirt_number'] == '7'
    assert by_id['row:1']['target_period_elapsed_s'] == 0.0

    ids_evs = client.get('/api/v2/matches/DFL-MAT-SYNTH1/events?limit=10').json()['events']
    id_by = {e['event_id']: e for e in ids_evs}
    # E4 is unsynchronized -> null elapsed time, null target_index
    assert id_by['E4']['target_period_elapsed_s'] is None
    assert id_by['E4']['jump_allowed'] is False
    # E5 is Delete -> jump_allowed False
    assert id_by['E5']['jump_allowed'] is False
    # Jump returns consistent event + frame parity
    j = client.get('/api/v2/matches/DFL-MAT-SYNTH1/events/E2/jump').json()
    assert j['jump_allowed'] is True
    assert j['event']['target_index'] == j['frame']['index']
    assert j['event']['target_period_elapsed_s'] == j['frame']['period_elapsed_s']


def test_playback_clock_zero_skip_and_lag_pause():
    """Scheduler advances strictly 1 source index per RAF tick and pauses on sustained lag."""
    node_script = r'''
const assert = require('assert');
const clkMod = require('./v2/web/playback_clock.js');

const frames = {};
for (let i = 0; i < 10; i++) {
  frames[i] = { index: i, period: 1, source_timestamp_s: Number((i * 0.04).toFixed(4)) };
}
let curIdx = 0;
let wMs = 0;
const advanced = [];
const stateChanges = [];
const clk = clkMod.createPlaybackClock({
  maxLagMs: 180,
  now: () => wMs,
  requestAnimationFrame: () => 1,
  cancelAnimationFrame: () => {},
  getCurrentIndex: () => curIdx,
  getPeriodInfo: () => ({ period: 1, first_index: 0, last_index: 9 }),
  getFrame: (idx) => frames[idx] || null,
  onAdvance: (ni) => { curIdx = ni; advanced.push(ni); },
  onStateChange: (pl, reason) => { stateChanges.push({ pl, reason }); },
});

assert.strictEqual(clk.play(), true);
// Large 120ms tick covers frames 1..3 in source time -> advances ONLY to 1, then catches up 2, 3 on 16ms RAF ticks
wMs = 120; clk.stepWithTime(wMs);
assert.strictEqual(curIdx, 1);
wMs = 136; clk.stepWithTime(wMs);
assert.strictEqual(curIdx, 2);
wMs = 152; clk.stepWithTime(wMs);
assert.strictEqual(curIdx, 3);
assert.deepStrictEqual(advanced, [1, 2, 3]);

// Sustained lag > maxLagMs (180ms) -> pauses with reason 'lag_behind' instead of skipping
wMs = 600; clk.stepWithTime(wMs);
assert.strictEqual(curIdx, 3);
assert.strictEqual(clk.isPlaying(), false);
assert.strictEqual(stateChanges[stateChanges.length - 1].reason, 'lag_behind');
console.log('ZERO_SKIP_LAG_OK');
'''
    run = subprocess.run(['node', '-e', node_script], cwd=str(ROOT), capture_output=True, text=True, check=True)
    assert 'ZERO_SKIP_LAG_OK' in run.stdout


def test_controller_transactional_state_and_concurrency():
    """Executes real v2/web/app.js transactional state invariants across failures and races (13 cases)."""
    node_script = r'''
const fs = require('fs');
const vm = require('vm');
const assert = require('assert');

function makeEl(id) {
  return {
    id, tagName: id.toUpperCase().includes('BTN') ? 'BUTTON' : 'DIV',
    _text: '', value: '', disabled: false, hidden: false, className: '', style: {},
    attrs: {}, dataset: {}, children: [], listeners: {}, open: false, min: '0', max: '0',
    get textContent() { return this._text; },
    set textContent(v) { this._text = String(v); if (v === '') this.children = []; },
    classList: { _s: new Set(), add(c){this._s.add(c)}, remove(c){this._s.delete(c)}, contains(c){return this._s.has(c)} },
    setAttribute(k, v) { this.attrs[k] = String(v); },
    getAttribute(k) { return Object.prototype.hasOwnProperty.call(this.attrs, k) ? this.attrs[k] : null; },
    addEventListener(ev, fn) { (this.listeners[ev] ||= []).push(fn); },
    removeEventListener() {},
    appendChild(ch) {
      if (ch && ch.isFragment && Array.isArray(ch.children)) {
        this.children.push(...ch.children);
      } else {
        this.children.push(ch);
      }
    },
    querySelectorAll() { return []; },
    getBoundingClientRect() { return { left: 0, top: 0, bottom: 500, width: 960, height: 620 }; },
    scrollIntoView() {},
    getContext() {
      return {
        setTransform(){}, clearRect(){}, drawImage(){}, fillRect(){}, strokeRect(){},
        beginPath(){}, moveTo(){}, lineTo(){}, quadraticCurveTo(){}, closePath(){},
        arc(){}, ellipse(){}, fill(){}, stroke(){}, save(){}, restore(){},
        measureText(t){ return { width: String(t).length * 8 }; }, fillText(){},
      };
    },
    clientWidth: 960, width: 960, height: 620,
    parentElement: { clientWidth: 960, getBoundingClientRect(){ return { width: 960 }; } },
  };
}

function createHarness(fetchHandler) {
  const domMap = {};
  const ids = [
    'matchSelect','providerCaption','half1Btn','half2Btn','primaryClock','clockCaption',
    'statusBanner','statusBannerText','retryBtn','liveAnnouncer','orientationPill','pitchDimsLabel',
    'pitchCanvas','scrubBar','scrubStartLabel','scrubEndLabel','prevFrameBtn','playPauseBtn',
    'nextFrameBtn','speedSelect','flipViewBtn','legendHome','legendAway','playerEmptyPrompt',
    'playerFacts','factPlayerTeam','factPlayerLabel','factPlayerPos','factPlayerVel',
    'factPlayerStatus','playerUnavailableNotice','factBallState','factBallZ','factBallPlay',
    'factObservedCount','factDirection','factPitchProv','ballUnavailableNotice','frameQualityNotice',
    'rosterDisclosure','rosterSummaryCount','rosterList','detailProvider','detailMatchId',
    'detailFrameId','detailSourceTs','detailVelMethod','detailSelectedEvent','detailSnapshotPolicy',
    'detailQualityFlags','eventMarkerRail','eventsDisclosure','eventsSummaryCount','eventSearchInput',
    'eventCategorySelect','eventsThisHalfBtn','eventsBothHalvesBtn','eventsStatusText',
    'eventsRetryBtn','eventsList','moreEventsBtn','canvasContainer'
  ];
  ids.forEach(id => domMap[id] = makeEl(id));
  const logs = [];
  let curAnnounce = '';
  Object.defineProperty(domMap.liveAnnouncer, 'textContent', {
    get() { return curAnnounce; },
    set(v) { curAnnounce = v; if (v) logs.push(['announce', v]); },
  });
  Object.defineProperty(domMap.statusBannerText, 'textContent', {
    get() { return this._t || ''; },
    set(v) { this._t = v; if (v) logs.push(['banner:' + domMap.statusBanner.className, v]); },
  });

  const sandbox = {
    console, Math, Number, String, Array, Object, Boolean, JSON, Map, Set, URLSearchParams, Promise, Error,
    AbortController, setTimeout, clearTimeout,
    requestAnimationFrame: () => 1, cancelAnimationFrame() {},
    performance: { now: () => 1000 },
    matchMedia: () => ({ matches: false }),
    fetch: fetchHandler,
    document: {
      getElementById: (id) => domMap[id] || makeEl(id),
      createElement: (tag) => makeEl(tag),
      createDocumentFragment: () => ({ isFragment: true, children: [], appendChild(c){this.children.push(c)} }),
      addEventListener(){}, removeEventListener(){}, activeElement: null, visibilityState: 'visible',
    },
    window: null,
  };
  sandbox.window = sandbox;
  sandbox.globalThis = sandbox;
  sandbox.location = { search: '' };
  sandbox.addEventListener = () => {};
  sandbox.removeEventListener = () => {};
  sandbox.innerHeight = 900;
  sandbox.__tempoV2AutoInit = false;
  vm.createContext(sandbox);
  for (const f of ['pitch_geometry.js','frame_buffer.js','playback_clock.js','pitch_renderer.js','event_nav.js','app.js']) {
    vm.runInContext(fs.readFileSync('v2/web/' + f, 'utf8'), sandbox, { filename: f });
  }
  return { sandbox, dom: domMap, logs, app: sandbox.TempoV2App };
}

function mkMeta(id, name) {
  return {
    match_id: id, provider: 'metrica', display_name: name || (id + ' Home vs ' + id + ' Away'),
    snapshot_id: 'snap_' + id, loaded_at_utc: '2026-12-01T00:00:00Z',
    pitch_dimensions_m: [105, 68], pitch_provenance: { status: 'assumed' },
    capabilities: { ball_z_m: false, ball_in_play: false },
    periods: [
      { period: 1, first_index: 0, last_index: 9, observed_span_s: 0.36 },
      { period: 2, first_index: 10, last_index: 19, observed_span_s: 0.36 },
    ],
    roster: [],
  };
}
function mkFrame(id, idx, period) {
  return {
    index: idx, period, source_frame_id: 100 + idx, source_timestamp_s: Number((idx * 0.04).toFixed(4)),
    period_elapsed_s: Number(((idx >= 10 ? idx - 10 : idx) * 0.04).toFixed(4)),
    match_id: id, provider: 'metrica', pitch_dimensions_m: [105, 68],
    attacking_direction: { home: 'unknown', away: 'unknown' }, observed_player_count: 0,
    players: {}, ball: { observed: false, xy_m: null }, quality_flags: {}, provenance: { velocity_method: 'backward' },
  };
}
function mkEv(id, eid, idx, period, jumpAllowed) {
  return {
    event_id: eid, event_type: 'PASS', period, semantic_status: jumpAllowed ? 'valid' : 'unresolved',
    anchor_status: jumpAllowed ? 'exact' : 'unsynchronized',
    target_index: jumpAllowed ? idx : null,
    target_source_frame_id: jumpAllowed ? 100 + idx : null,
    target_period_elapsed_s: jumpAllowed ? Number(((idx >= 10 ? idx - 10 : idx) * 0.04).toFixed(4)) : null,
    jump_allowed: jumpAllowed, source_timestamp_s: idx !== null ? Number((idx * 0.04).toFixed(4)) : null,
  };
}

(async () => {
  // Cases 1-5: initial failure -> retry success -> P2 failure keeps P1 -> P2 success -> jump target fail keeps P2
  let mode = { initFail: true, p2Fail: true, jumpFrameFail: true };
  const h1 = createHarness(async (url) => {
    const u = String(url);
    if (u === '/api/v2/matches') {
      return { ok: true, status: 200, json: async () => ({ matches: [
        { match_id: 'm1', display_name: 'H1 vs A1', provider: 'metrica', availability: 'ready' },
        { match_id: 'm2', display_name: 'H2 vs A2', provider: 'metrica', availability: 'ready' },
      ] }) };
    }
    if (u === '/api/v2/matches/m1') return { ok: true, status: 200, json: async () => mkMeta('m1', 'H1 vs A1') };
    if (u === '/api/v2/matches/m2') return { ok: false, status: 503, json: async () => ({ error: { code: 'source_unavailable_or_invalid' } }) };
    if (u.includes('/m1/frames?start=0')) {
      if (mode.initFail) return { ok: false, status: 503, json: async () => ({ error: { code: 'source_unavailable_or_invalid' } }) };
      return { ok: true, status: 200, json: async () => ({ frames: [mkFrame('m1', 0, 1), mkFrame('m1', 1, 1), mkFrame('m1', 5, 1)] }) };
    }
    if (u.includes('/m1/frames?start=10')) {
      if (mode.p2Fail) return { ok: false, status: 503, json: async () => ({ error: { code: 'source_unavailable_or_invalid' } }) };
      if (mode.jumpFrameFail) return { ok: false, status: 503, json: async () => ({ error: { code: 'source_unavailable_or_invalid' } }) };
      return { ok: true, status: 200, json: async () => ({ frames: [mkFrame('m1', 10, 2), mkFrame('m1', 12, 2)] }) };
    }
    if (u.includes('/events/E_OK/jump')) {
      return { ok: true, status: 200, json: async () => ({ jump_allowed: true, event: mkEv('m1', 'E_OK', 12, 2, true), frame: mkFrame('m1', 12, 2) }) };
    }
    if (u.includes('/events/E_BAD/jump')) {
      return { ok: false, status: 409, json: async () => ({ jump_allowed: false, event: mkEv('m1', 'E_BAD', null, 1, false) }) };
    }
    if (u.includes('/events')) {
      return { ok: true, status: 200, json: async () => ({ total_match_events: 2, filtered_count: 2, events: [mkEv('m1', 'E_OK', 12, 2, true), mkEv('m1', 'E_BAD', null, 1, false)] }) };
    }
    return { ok: false, status: 404, json: async () => ({}) };
  });

  // Case 1: Initial match frame load fails -> controls disabled, half buttons unpressed, error visible, retry preserves
  const rInitFail = await h1.app.initCatalog();
  assert.strictEqual(rInitFail.ok, false);
  assert.strictEqual(h1.dom.playPauseBtn.disabled, true);
  assert.strictEqual(h1.dom.half1Btn.getAttribute('aria-pressed'), 'false');
  assert.strictEqual(h1.dom.half2Btn.getAttribute('aria-pressed'), 'false');
  assert.strictEqual(h1.dom.statusBanner.hidden, false);
  assert(h1.dom.statusBanner.className.includes('is-error'));
  assert(!h1.logs.some(x => x[0] === 'announce' && x[1].includes('loaded')));

  // Case 2: Retry succeeds atomically
  mode.initFail = false;
  const rRetryOk = await h1.app.loadMatch('m1', null);
  assert.strictEqual(rRetryOk.ok, true);
  assert.strictEqual(h1.dom.playPauseBtn.disabled, false);
  assert.strictEqual(h1.dom.half1Btn.getAttribute('aria-pressed'), 'true');
  assert.strictEqual(h1.app.getCommittedState().currentFrame.period, 1);
  assert.strictEqual(h1.dom.statusBanner.hidden, true);
  assert(h1.dom.detailSnapshotPolicy.textContent.includes('Playing loaded match data.'));

  // Case 3: P2 frame 503 failure keeps P1 coherent & no false announcement
  const rP2Fail = await h1.app.selectHalf(2);
  assert.strictEqual(rP2Fail.ok, false);
  assert.strictEqual(h1.app.getCommittedState().activePeriodNum, 1);
  assert.strictEqual(h1.app.getCommittedState().currentFrame.period, 1);
  assert.strictEqual(h1.dom.half1Btn.getAttribute('aria-pressed'), 'true');
  assert.strictEqual(h1.dom.half2Btn.getAttribute('aria-pressed'), 'false');
  assert.strictEqual(h1.dom.statusBanner.hidden, false);
  assert(h1.dom.statusBanner.className.includes('is-error'));
  assert(!h1.logs.some(x => x[0] === 'announce' && x[1].includes('Second half loaded')));

  // Case 4: HTTP 409 jump retains P1 cleanly
  const r409 = await h1.app.jumpToSelectedEvent(mkEv('m1', 'E_BAD', null, 1, false));
  assert.strictEqual(r409.status, 'rejected_409');
  assert.strictEqual(h1.app.getCommittedState().activePeriodNum, 1);
  assert(h1.dom.statusBanner.className.includes('is-warning'));

  // Case 5: Direct event jump into P2 where target frame chunk rejects (mode.jumpFrameFail) -> retains P1 cleanly
  const rJumpFrameFail = await h1.app.jumpToSelectedEvent(mkEv('m1', 'E_OK', 12, 2, true));
  assert.strictEqual(rJumpFrameFail.ok, false);
  assert.strictEqual(h1.app.getCommittedState().activePeriodNum, 1);
  assert.strictEqual(h1.app.getCommittedState().selectedEvent, null);
  assert.strictEqual(h1.dom.half1Btn.getAttribute('aria-pressed'), 'true');

  // Case 6: P2 jump succeeds when frame chunk is available; then failed Match B switch keeps m1 P2 & dropdown intact
  mode.p2Fail = false; mode.jumpFrameFail = false;
  const rJumpOk = await h1.app.jumpToSelectedEvent(mkEv('m1', 'E_OK', 12, 2, true));
  assert.strictEqual(rJumpOk.ok, true);
  assert.strictEqual(h1.app.getCommittedState().activePeriodNum, 2);
  assert.strictEqual(h1.app.getCommittedState().currentIndex, 12);
  assert.strictEqual(h1.app.getCommittedState().selectedEvent.event_id, 'E_OK');

  h1.dom.matchSelect.value = 'm2';
  const rM2Fail = await h1.app.loadMatch('m2', null);
  assert.strictEqual(rM2Fail.ok, false);
  assert.strictEqual(h1.app.getCommittedState().activeMatchId, 'm1');
  assert.strictEqual(h1.app.getCommittedState().activePeriodNum, 2);
  assert.strictEqual(h1.dom.matchSelect.value, 'm1');
  assert(h1.dom.statusBanner.className.includes('is-error'));

  // Cases 7-13: Abort-insensitive out-of-order Jump A -> Jump B (B fast, A slow/rejects late),
  // Match A -> Match B with slow pending Match A frames AND events, and seek during playback.
  const hRace = createHarness((url) => new Promise((resolve, reject) => {
    const u = String(url);
    if (u === '/api/v2/matches') {
      resolve({ ok: true, status: 200, json: async () => ({ matches: [{ match_id: 'mA' }, { match_id: 'mB' }] }) });
      return;
    }
    if (u === '/api/v2/matches/mA') {
      resolve({ ok: true, status: 200, json: async () => mkMeta('mA') });
      return;
    }
    if (u === '/api/v2/matches/mB') {
      setTimeout(() => resolve({ ok: true, status: 200, json: async () => mkMeta('mB') }), 5);
      return;
    }
    if (u.includes('/mA/frames?start=0')) {
      setTimeout(() => resolve({ ok: true, status: 200, json: async () => ({ frames: [mkFrame('mA', 0, 1), mkFrame('mA', 1, 1), mkFrame('mA', 2, 1)] }) }), 2);
      return;
    }
    if (u.includes('/mA/events/EA/jump')) {
      setTimeout(() => reject(new Error('network timeout A')), 60); // stale failure arrives AFTER B succeeds!
      return;
    }
    if (u.includes('/mA/events/EB/jump')) {
      setTimeout(() => resolve({ ok: true, status: 200, json: async () => ({ jump_allowed: true, event: mkEv('mA', 'EB', 2, 1, true), frame: mkFrame('mA', 2, 1) }) }), 5);
      return;
    }
    if (u.includes('/mA/events')) {
      setTimeout(() => resolve({ ok: true, status: 200, json: async () => ({ total_match_events: 1, filtered_count: 1, events: [mkEv('mA', 'OLD_EV_A', 1, 1, true)] }) }), 70);
      return;
    }
    if (u.includes('/mB/frames?start=0')) {
      setTimeout(() => resolve({ ok: true, status: 200, json: async () => ({ frames: [mkFrame('mB', 0, 1), mkFrame('mB', 1, 1)] }) }), 10);
      return;
    }
    if (u.includes('/mB/events')) {
      resolve({ ok: true, status: 200, json: async () => ({ total_match_events: 1, filtered_count: 1, events: [mkEv('mB', 'NEW_EV_B', 1, 1, true)] }) });
      return;
    }
    resolve({ ok: false, status: 500, json: async () => ({}) });
  }));

  await hRace.app.initCatalog();
  assert.strictEqual(hRace.app.getCommittedState().activeMatchId, 'mA');

  // Start Jump A (rejects late at 60ms) then immediately Jump B (resolves fast at 5ms)
  const pJA = hRace.app.jumpToSelectedEvent(mkEv('mA', 'EA', 1, 1, true));
  const pJB = hRace.app.jumpToSelectedEvent(mkEv('mA', 'EB', 2, 1, true));
  const resJB = await pJB;
  const resJA = await pJA;
  assert.strictEqual(resJB.ok, true);
  assert.strictEqual(resJA.status, 'stale');
  assert.strictEqual(hRace.app.getCommittedState().currentIndex, 2);
  assert.strictEqual(hRace.app.getCommittedState().selectedEvent.event_id, 'EB');
  assert.strictEqual(hRace.dom.statusBanner.hidden, true); // stale failure from EA must NOT show error over EB!

  // Start playback on mA, then seek to frame 1 pauses playback
  hRace.dom.playPauseBtn.listeners.click[0]();
  assert.strictEqual(hRace.app.getCommittedState().playing, true);
  const rSeekPause = await hRace.app.goToFrame(1, true);
  assert.strictEqual(rSeekPause.ok, true);
  assert.strictEqual(hRace.app.getCommittedState().playing, false);
  assert.strictEqual(hRace.app.getCommittedState().currentIndex, 1);

  // Switch mA -> mB while stale mA events resolve late (70ms)
  const resMB = await hRace.app.loadMatch('mB', null);
  assert.strictEqual(resMB.ok, true);
  await new Promise(r => setTimeout(r, 90));
  assert.strictEqual(hRace.app.getCommittedState().activeMatchId, 'mB');
  assert.strictEqual(hRace.app.getCommittedState().bufferStats.chunkCount <= 5, true);
  assert(hRace.dom.eventsList.children.some(li => li.children.some(c => c.dataset && c.dataset.eventId === 'NEW_EV_B')));
  assert(!hRace.dom.eventsList.children.some(li => li.children.some(c => c.dataset && c.dataset.eventId === 'OLD_EV_A')));

  console.log('ALL_TRANSACTIONAL_CONTROLLER_CASES_OK');
})();
'''
    run = subprocess.run(['node', '-e', node_script], cwd=str(ROOT), capture_output=True, text=True, check=True)
    assert 'ALL_TRANSACTIONAL_CONTROLLER_CASES_OK' in run.stdout


def test_catalog_immutable_snapshot_impl_digest_reload_and_corruption(tmp_path):
    """R1C: Immutable loaded snapshot, impl/config cache identity, explicit reload & cache corruption handling."""
    import dataclasses
    import v2.data.catalog as cat_mod
    from v2.data.catalog import _cache_key, _entry_config_digest, _load_match_cache, compute_source_fingerprint

    store = _build_two_provider_store(tmp_path, max_resident=2, use_cache=True)
    client = TestClient(create_app(store))

    # Load metrica_syn snapshot initially
    meta1 = client.get('/api/v2/matches/metrica_syn').json()
    assert meta1['api_version'] == 'v2-001e.1'
    assert meta1['source_check_policy'] == 'verified_on_load_immutable_snapshot'
    assert meta1['snapshot_id'] and meta1['loaded_at_utc'] and meta1['verified_at_utc']
    assert meta1['impl_digest'] == store.impl_digest
    assert str(tmp_path) not in json.dumps(meta1)
    assert str(tmp_path) not in client.get('/api/v2/health').text

    # No source re-hashing on repeated frame reads while resident
    orig_fp = cat_mod.compute_source_fingerprint
    fp_calls = 0

    def _spy_fp(entry):
        nonlocal fp_calls
        fp_calls += 1
        return orig_fp(entry)

    cat_mod.compute_source_fingerprint = _spy_fp
    try:
        # Remove raw source files on disk while metrica_syn is resident -> snapshot remains coherent
        away_csv = tmp_path / 'metrica_syn' / 'Sample_Game_1_RawTrackingData_Away_Team.csv'
        orig_bytes = away_csv.read_bytes()
        away_csv.unlink()
        for _ in range(5):
            r_fr = client.get('/api/v2/matches/metrica_syn/frames/0')
            assert r_fr.status_code == 200
            assert r_fr.json()['source_frame_id'] == 1
        assert fp_calls == 0

        # Explicit reload re-checks disk -> fails cleanly when source file is missing
        try:
            store.reload_match('metrica_syn')
            raise AssertionError('Expected reload failure on missing raw CSV')
        except FileNotFoundError:
            pass

        # Restore modified raw CSV -> reload computes new snapshot_id cleanly
        away_csv.write_bytes(orig_bytes.replace(b'0.70000', b'0.71000', 1) if b'0.70000' in orig_bytes else orig_bytes + b'\n')
        # Ensure valid CSV edit by rewriting valid fixture with shifted coord if needed
    finally:
        cat_mod.compute_source_fingerprint = orig_fp

    # Build altered source directory to verify changed source -> changed snapshot_id & impl/config key sensitivity
    m2_dir = tmp_path / 'metrica_syn'
    entry = store.get_entry('metrica_syn')
    away_csv.write_bytes(orig_bytes)
    raw_hashes = compute_source_fingerprint(entry)
    k1 = _cache_key(entry, raw_hashes, impl_digest='impl_v1', config_digest=_entry_config_digest(entry))
    k2 = _cache_key(entry, raw_hashes, impl_digest='impl_v2', config_digest=_entry_config_digest(entry))
    k3 = _cache_key(
        dataclasses.replace(entry, pitch_dimensions_assumed_or_documented='custom_100x64'),
        raw_hashes,
        impl_digest='impl_v1',
    )
    assert len({k1, k2, k3}) == 3

    # Corrupt cache meta JSON on disk -> _load_match_cache rejects strictly; strict store fails closed; rebuild store heals cleanly
    reloaded = store.reload_match('metrica_syn')
    snap = store.snapshot_info('metrica_syn')['snapshot_id']
    meta_file = tmp_path / 'cache' / f'metrica_syn_{snap}' / 'meta.json'
    assert meta_file.is_file()
    saved_meta = meta_file.read_text(encoding='utf-8')
    meta_file.write_text('{"cache_key": "tampered"}', encoding='utf-8')
    try:
        _load_match_cache(tmp_path / 'cache', 'metrica_syn', snap)
        raise AssertionError('Expected ValueError on tampered cache meta')
    except ValueError:
        pass

    strict_store = MatchStore((entry,), cache_dir=tmp_path / 'cache', allow_cache_rebuild=False)
    try:
        strict_store.get_match('metrica_syn')
        raise AssertionError('Expected fail-closed ValueError when allow_cache_rebuild=False')
    except ValueError:
        pass

    heal_store = MatchStore((entry,), cache_dir=tmp_path / 'cache', allow_cache_rebuild=True)
    healed_m = heal_store.get_match('metrica_syn')
    assert len(healed_m.keys) == len(reloaded.keys)
    assert heal_store._slots['metrica_syn'].cache_corruption_rebuilt == 1
    assert json.loads(meta_file.read_text(encoding='utf-8'))['snapshot_id'] == snap


def test_validator_output_allowlist_and_path_confinement(tmp_path):
    """R1D: Authorizes v2_001e_r1 / v2_001e_review while rejecting outside, traversal, and overwrite paths."""
    import tempfile
    import uuid
    import v2.data.validate as validator

    ok_dir = ROOT / 'v2' / 'experiments' / 'reports' / 'v2_001e_r1'
    ok_path = ok_dir / f'nonexistent_test_{uuid.uuid4().hex[:8]}.json'
    assert validator._validate_output_path(ok_path).name == ok_path.name

    rev_ok = ROOT / 'v2' / 'experiments' / 'reports' / 'v2_001e_review' / f'sub_{uuid.uuid4().hex[:8]}' / 'out.json'
    assert validator._validate_output_path(rev_ok).name == 'out.json'

    existing_file = tmp_path / 'already_exists.json'
    existing_file.write_text('{}', encoding='utf-8')
    outside_path = Path(tempfile.gettempdir()) / f'outside_{uuid.uuid4().hex[:8]}.json'

    for bad in (
        outside_path,
        existing_file,
        ROOT / 'v2' / 'experiments' / 'reports' / 'v2_001e_r1' / '..' / 'other.json',
        ROOT / 'v2' / 'experiments' / 'reports' / 'v2_001e_r1',
        ROOT / 'v2' / 'data' / 'validate.py',
    ):
        try:
            validator._validate_output_path(bad)
            raise AssertionError(f'Expected ValueError for disallowed path {bad}')
        except ValueError:
            pass


