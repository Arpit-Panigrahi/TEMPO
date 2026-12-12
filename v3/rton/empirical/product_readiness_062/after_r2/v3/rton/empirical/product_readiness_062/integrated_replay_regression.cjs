// Targeted TDD regression suite for unified SkillCorner replay integration across Match Center & Replay.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const test = require('node:test');
const vm = require('node:vm');

const staticDir = path.resolve(__dirname, '../../../../app/static');
const readStatic = (name) => fs.readFileSync(path.join(staticDir, name), 'utf8');

function makeSyntheticEpisode(id, attackingTeam = 'Home') {
  return {
    episode_id: id,
    match_id: 'metrica_game_1',
    period: attackingTeam === 'Home' ? 2 : 1,
    fps: 25,
    total_frames: 4,
    domino_frame_idx: 1,
    threat_frame_idx: 3,
    lead_time_sec: 0.08,
    attacking_team: attackingTeam,
    defending_team: attackingTeam === 'Home' ? 'Away' : 'Home',
    direction_flipped: attackingTeam === 'Away',
    pitch_dims: { length: 105.0, width: 68.0 },
    times_sec: [10.0, 10.04, 10.08, 10.12],
    source_frame_ids: [250, 251, 252, 253],
    periods: [attackingTeam === 'Home' ? 2 : 1, attackingTeam === 'Home' ? 2 : 1, attackingTeam === 'Home' ? 2 : 1, attackingTeam === 'Home' ? 2 : 1],
    home_player_ids: ['m:home:1', 'm:home:10'],
    away_player_ids: ['m:away:11', 'm:away:21'],
    home_jerseys: ['1', '10'],
    away_jerseys: ['11', '21'],
    home_coords: [
      [[10, 34], [80, 30]],
      [[11, 34], [82, 32]],
      [[12, 34], null],
      [[13, 34], [86, 36]],
    ],
    away_coords: [
      [[98, 34], [85, 34]],
      [[98, 34], [84, 34]],
      [[98, 34], [85, 35]],
      [[98, 34], [86, 36]],
    ],
    home_xy_valid: [[true, true], [true, true], [true, false], [true, true]],
    away_xy_valid: [[true, true], [true, true], [true, true], [true, true]],
    ball_coords: [[80, 30], [82, 32], null, [86, 36]],
    ball_xy_valid: [true, true, false, true],
    cf_def_coords: [
      [[98, 34], [88, 34]],
      [[98, 34], [88, 34]],
      [[98, 34], [88, 34]],
      [[98, 34], [88, 34]],
    ],
    backline_indices: [1],
    causal_defender_idx: 1,
    causal_defender_jersey: '21',
    causal_defender_player_id: attackingTeam === 'Home' ? 'm:away:21' : 'm:home:10',
    actual_gap_width_m: 8.5,
    cf_gap_width_m: 6.2,
    shot_zone_ppcf_actual: 0.45,
    shot_zone_ppcf_cf: 0.31,
    shot_zone_delta_ppcf: 0.14,
    risk_reduction_pct: 31.1,
    danger_space_actual_m2: 120.0,
    danger_space_cf_m2: 95.0,
    danger_space_delta_m2: 25.0,
    meta: { id, label: `00:10 - GOAL (${attackingTeam})`, team: attackingTeam, is_goal: true },
    cf_dossier: { executive_summary: 'Synthetic summary.' },
  };
}

test('SkillCornerReplayCore provides shared coordinate transform, pitch rendering, Voronoi, and canonical adapter', () => {
  const core = require(path.join(staticDir, 'skillcorner_replay_core.js'));
  assert.equal(typeof core.getCenteredTransform, 'function');
  assert.equal(typeof core.getNormalizedBounds, 'function');
  assert.equal(typeof core.adaptEpisodeToSkillCorner, 'function');
  assert.equal(typeof core.computeFpsFromFrames, 'function');
  assert.equal(typeof core.computeVoronoiCells, 'function');
  assert.equal(typeof core.fmtClock, 'function');

  // Verify exact pixel alignment between centered SkillCorner coords and normalized [0..L, 0..W] coords
  const tr = core.getCenteredTransform(1050, 680, 105, 68, 0.06);
  const b = core.getNormalizedBounds(1050, 680, 105, 68, 0.06);
  for (const [xm, ym] of [[0, 0], [52.5, 34], [105, 68], [86.5, 22.3]]) {
    const [cx, cy] = tr.toPx(xm - 52.5, ym - 34);
    assert(Math.abs(cx - b.toX(xm)) < 1e-6, `X mismatch at ${xm}: ${cx} vs ${b.toX(xm)}`);
    assert(Math.abs(cy - b.toY(ym)) < 1e-6, `Y mismatch at ${ym}: ${cy} vs ${b.toY(ym)}`);
  }

  // Verify canonical episode adaptation preserves missing ball, missing players, FPS, and both teams
  const epHome = makeSyntheticEpisode('ep_home', 'Home');
  const adapted = core.adaptEpisodeToSkillCorner(epHome);
  assert.equal(adapted.frames.length, 4);
  assert.equal(adapted.frames[0].frame, 250);
  assert.equal(adapted.frames[0].t, 10.0);
  assert.deepEqual(adapted.frames[0].ball, { x: 80 - 52.5, y: 30 - 34, detected: true });
  assert.equal(adapted.frames[2].ball, null);
  assert.equal(adapted.frames[2].players.length, 3); // home player 10 invalid at frame 2
  assert.equal(core.computeFpsFromFrames(adapted.frames), 25);

  // Verify away-attacking direction preserves canonical coordinates and team assignment
  const epAway = makeSyntheticEpisode('ep_away', 'Away');
  const adaptedAway = core.adaptEpisodeToSkillCorner(epAway);
  assert.equal(adaptedAway.match.players.find((p) => p.id === 'm:away:21').team_id, 'away');
  assert.equal(adaptedAway.match.players.find((p) => p.id === 'm:home:10').team_id, 'home');
});

test('TempoPitchReplay uses SkillCornerReplayCore, supports activeScenario coords, and resets cross-episode state', () => {
  const core = require(path.join(staticDir, 'skillcorner_replay_core.js'));
  const TempoPitchReplay = require(path.join(staticDir, 'tempo_pitch_replay.js'));
  const ep = makeSyntheticEpisode('ep_scn', 'Home');
  const replay = new TempoPitchReplay({ data: ep });

  assert.equal(replay.usesSkillCornerCore(), true);

  // Scenario modified_def_coords and modified_att_coords take precedence in counterfactualMode
  replay.counterfactualMode = true;
  replay.activeScenario = {
    episode_id: 'ep_scn',
    scenario_id: 'scn_000000000000000000000001',
    modified_def_coords: [
      [[98, 34], [91.5, 31.0]],
      [[98, 34], [91.5, 31.0]],
      [[98, 34], [91.5, 31.0]],
      [[98, 34], [91.5, 31.0]],
    ],
    modified_att_coords: [
      [[10, 34], [79.0, 29.0]],
      [[11, 34], [81.0, 31.0]],
      [[12, 34], [83.0, 33.0]],
      [[13, 34], [85.0, 35.0]],
    ],
  };

  const ctx = replay.getInterpolatedContext(1, false);
  assert.deepEqual(ctx.cfFrame[1], [91.5, 31.0]);
  assert.deepEqual(ctx.attCoords[1], [81.0, 31.0]);

  // Gap integrity: frame 2 ball is null, never interpolated or invented
  const gapCtx = replay.getInterpolatedContext(1.5, true);
  assert.deepEqual(gapCtx.ballCoord, [82, 32]); // held at f0=1, not extrapolated to null
  const missingCtx = replay.getInterpolatedContext(2.0, true);
  assert.equal(missingCtx.ballCoord, null);

  // Sequence mode step wraps cleanly without throwing on self.loopBounds
  replay.mode = 'sequence';
  replay.seek(3);
  replay.step(1);
  assert.equal(replay.currentFrame, ep.domino_frame_idx);

  // Switching episode clears prior scenario, custom positions, selection, and PPCF cache
  replay.selectedPlayer = { team: 'def', index: 1 };
  replay.customDefenderPos = [90, 30];
  replay.pcSurfaceCache['ep_scn:1:0:base'] = { status: 'ready', ppcf: [[0.5]] };
  replay.setData(makeSyntheticEpisode('ep_next', 'Away'));
  assert.equal(replay.selectedPlayer, null);
  assert.equal(replay.customDefenderPos, null);
  assert.equal(replay.activeScenario, null);
  assert.deepEqual(replay.pcSurfaceCache, {});
  assert.equal(core.PALETTE.teamA, '#32fe6b');
});

test('Match Center integration removes floating experimental banner, integrates SkillCorner transport, and prevents double loops', () => {
  const matchesHtml = readStatic('matches.html');
  const matchesJs = readStatic('matches.js');

  assert.doesNotMatch(matchesHtml, /id="upstreamReplayLink"/);
  assert.match(matchesHtml, /src="\/static\/skillcorner_replay_core\.js"/);
  assert.match(matchesHtml, /id="focusedReplayLink"/);
  assert.match(matchesHtml, /id="pitchHud"/);
  assert.match(matchesHtml, /id="pitchScrubber"/);
  assert.match(matchesHtml, /data-layer="voronoi"/);
  assert.match(matchesHtml, /id="stepBackBtn"/);
  assert.match(matchesHtml, /id="playTimelineBtn"/);
  assert.match(matchesHtml, /id="stepForwardBtn"/);
  assert.match(matchesHtml, /id="replaySpeedSelect"/);

  // Check Match Center uses TempoPitchReplay without duplicating requestAnimationFrame loops when replay is active
  const eventTarget = () => {
    const handlers = new Map();
    return {
      addEventListener(name, fn) { handlers.set(name, [...(handlers.get(name) || []), fn]); },
      async fire(name, ev = {}) {
        for (const fn of handlers.get(name) || []) await fn(ev);
      },
    };
  };
  const elements = new Map();
  const makeEl = (id) => {
    const el = {
      ...eventTarget(),
      id,
      tagName: 'DIV',
      style: {},
      classList: {
        _set: new Set(),
        add(c) { this._set.add(c); },
        remove(c) { this._set.delete(c); },
        toggle(c, force) {
          if (force === undefined) {
            if (this._set.has(c)) this._set.delete(c); else this._set.add(c);
          } else if (force) this._set.add(c);
          else this._set.delete(c);
        },
        contains(c) { return this._set.has(c); },
      },
      attributes: new Map(),
      dataset: {},
      children: [],
      attributes: new Map(),
    dataset: {},
    textContent: '',
      innerHTML: '',
      value: '',
      disabled: false,
      clientWidth: 720,
      width: 720,
      height: 466,
      setAttribute(k, v) { this.attributes.set(k, String(v)); },
      getAttribute(k) { return this.attributes.get(k) ?? null; },
      append(...nodes) { this.children.push(...nodes); },
      appendChild(node) { this.children.push(node); },
      querySelectorAll() { return []; },
      getBoundingClientRect: () => ({ left: 0, top: 0, width: 720, height: 466 }),
      getContext: () => new Proxy({}, { get: (t, k) => k === 'measureText' ? () => ({ width: 40 }) : () => {} }),
    };
    return el;
  };
  const getEl = (id) => {
    if (!elements.has(id)) elements.set(id, makeEl(id));
    return elements.get(id);
  };
  const docTarget = eventTarget();
  const pendingFetches = [];
  const win = {
    ...eventTarget(),
    location: { search: '?episode=ep_1', href: 'http://local.test/matches?episode=ep_1', toString() { return this.href; } },
    history: { replaceState() {} },
    localStorage: { getItem: () => null, setItem() {}, removeItem() {} },
    devicePixelRatio: 1,
    TempoScenarioClient: require(path.join(staticDir, 'scenario_client.js')),
    TempoUI: require(path.join(staticDir, 'tempo_ui.js')),
  };
  win.document = {
    ...docTarget,
    activeElement: { tagName: 'BODY', isContentEditable: false },
    createElement: (tag) => makeEl(tag),
    createTextNode: (txt) => ({ textContent: String(txt) }),
    querySelector(sel) {
      if (sel.startsWith('#')) return getEl(sel.slice(1));
      return null;
    },
    querySelectorAll() { return []; },
    getElementById: (id) => getEl(id),
  };
  let rafCount = 0;
  const ctx = vm.createContext({
    window: win,
    self: win,
    document: win.document,
    URL,
    URLSearchParams,
    AbortController,
    Blob: function () {},
    performance: { now: () => 0 },
    requestAnimationFrame: () => ++rafCount,
    cancelAnimationFrame() {},
    setTimeout: () => 0,
    fetch: (url, opts) => new Promise((resolve) => pendingFetches.push({ url, opts, resolve })),
    D3SoccerPitch: require(path.join(staticDir, 'vendor/d3_soccer_pitch.js')),
    console,
  });
  vm.runInContext(readStatic('skillcorner_replay_core.js'), ctx, { filename: path.join(staticDir, 'skillcorner_replay_core.js') });
  vm.runInContext(readStatic('tempo_pitch_replay.js'), ctx, { filename: path.join(staticDir, 'tempo_pitch_replay.js') });
  ctx.SkillCornerReplayCore = win.SkillCornerReplayCore;
  ctx.TempoPitchReplay = win.TempoPitchReplay;
  vm.runInContext(matchesJs, ctx, { filename: path.join(staticDir, 'matches.js') });
  win.fire('DOMContentLoaded');

  const ep1 = makeSyntheticEpisode('ep_1', 'Home');
  const ep2 = makeSyntheticEpisode('ep_2', 'Away');
  assert.equal(pendingFetches[0].url, '/api/episodes');
  pendingFetches[0].resolve({ ok: true, status: 200, json: async () => ({ episodes: [{ id: 'ep_1', label: 'Ep 1' }, { id: 'ep_2', label: 'Ep 2' }] }) });

  return new Promise((r) => setImmediate(r)).then(async () => {
    const epReq = pendingFetches.find((f) => f.url === '/api/episode/ep_1');
    assert(epReq);
    epReq.resolve({ ok: true, status: 200, json: async () => ep1 });
    await new Promise((r) => setImmediate(r));
    await new Promise((r) => setImmediate(r));

    const st = win.TempoMatchCenter.getState();
    assert.equal(st.activeEpisodeId, 'ep_1');
    assert(st.replay, 'TempoPitchReplay instance must be active');
    assert.equal(st.replay.currentFrame, ep1.domino_frame_idx);
    assert.equal(getEl('pitchHudBall').textContent, '');

    // Step to missing-ball frame 2 -> HUD indicates Ball missing - hidden
    st.replay.seek(2);
    assert.match(getEl('pitchHudBall').textContent, /Ball missing - hidden/i);
    assert.match(getEl('pitchHudMeta').textContent, /Frame 252/);

    // Play invokes exactly one RAF loop (owned by TempoPitchReplay, no duplicate loop in matches.js)
    const beforeRaf = rafCount;
    win.TempoMatchCenter.startPlayback();
    assert.equal(rafCount - beforeRaf, 1);
    win.TempoMatchCenter.stopPlayback();

    // Verify stale episode fetch abort when switching rapidly
    const pA = win.TempoMatchCenter.loadEpisode('ep_2');
    const f2 = pendingFetches.at(-1);
    assert.equal(f2.url, '/api/episode/ep_2');
    assert.equal(f2.opts.signal.aborted, false);
    const pB = win.TempoMatchCenter.loadEpisode('ep_1');
    assert.equal(f2.opts.signal.aborted, true);
    pendingFetches.at(-1).resolve({ ok: true, status: 200, json: async () => ep1 });
    await pB;
    f2.resolve({ ok: true, status: 200, json: async () => ep2 });
    await Promise.all([pA, pB]);
    assert.equal(win.TempoMatchCenter.getState().activeEpisodeId, 'ep_1');
    assert.equal(st.replay.currentFrame, ep1.domino_frame_idx);

    const oldLoad = win.TempoMatchCenter.loadEpisode('ep_1');
    const oldRequest = pendingFetches.at(-1);
    const newLoad = win.TempoMatchCenter.loadEpisode('ep_2');
    pendingFetches.at(-1).resolve({ ok: false, status: 503 });
    await newLoad;
    oldRequest.resolve({ ok: true, status: 200, json: async () => ep1 });
    await oldLoad;
    assert.equal(st.data, null);
    await getEl('matchesRetryBtn').fire('click');
    const retry = pendingFetches.at(-1);
    assert.equal(retry.url, '/api/episode/ep_2');
    retry.resolve({ ok: true, status: 200, json: async () => ep2 });
    await new Promise((r) => setImmediate(r));
    assert.equal(st.activeEpisodeId, 'ep_2');

    const bounds = st.replay.getBounds();
    const pointerAt = (x, y) => ({ clientX: bounds.toX(x), clientY: bounds.toY(y) });
    const track = st.replay.getInterpolatedContext(st.replay.currentFrame, false);
    await getEl('pitchCanvas').fire('pointermove', pointerAt(...track.defCoords[0]));
    assert.equal(getEl('pitchCanvas').style.cursor, 'pointer');
    await getEl('pitchCanvas').fire('pointerdown', pointerAt(...track.defCoords[0]));
    assert.equal(st.replay.selectedPlayer.index, 0);
    await getEl('pitchCanvas').fire('pointermove', pointerAt(35, 40));
    assert.equal(st.customDefenderPos, null);
    assert.equal(st.replay.customPositions[0], undefined);
    await win.fire('pointerup');
    await getEl('pitchCanvas').fire('pointerdown', pointerAt(...track.defCoords[1]));
    await getEl('pitchCanvas').fire('pointermove', pointerAt(70, 40));
    assert.deepEqual(Array.from(st.customDefenderPos), [70, 40]);
    await win.fire('pointerup');
    assert.equal(st.replay.dragTarget, null);
    st.replay.customDefenderPos = null; // same preview reset performed by Match Center on mode change
    assert.equal(st.replay._findPlayerAt(bounds.toX(70), bounds.toY(40)), null);
    assert.equal(st.replay._findPlayerAt(bounds.toX(track.defCoords[1][0]), bounds.toY(track.defCoords[1][1])).index, 1);
    await getEl('pitchCanvas').fire('pointermove', pointerAt(...track.attCoords[0]));
    assert.equal(st.replay.hoveredPlayer.team, 'att');
    await getEl('pitchCanvas').fire('pointerdown', pointerAt(50, 10));
    assert.equal(st.replay.selectedPlayer, null);

    // Scrubber input while playing stops playback cleanly and seeks to the target value
    win.TempoMatchCenter.startPlayback();
    const scrubber = getEl('pitchScrubber');
    await scrubber.fire('input', { target: { value: '1' } });
    assert.equal(win.TempoMatchCenter.getState().replay.currentFrame, 1);
    assert.equal(win.TempoMatchCenter.getState().replay.isPlaying, false);
  });
});

test('Match Center empty catalog and 503 failure recover cleanly via matchesRetryBtn', async () => {
  const matchesJs = readStatic('matches.js');
  const handlers = (t) => {
    const map = new Map();
    return {
      addEventListener(n, fn) { map.set(n, [...(map.get(n) || []), fn]); },
      async fire(n, ev = {}) { for (const fn of map.get(n) || []) await fn(ev); },
    };
  };
  const els = new Map();
  const makeEl = (id) => ({
    ...handlers(),
    id,
    tagName: 'DIV',
    style: {},
    classList: {
      _s: new Set(),
      add(c) { this._s.add(c); },
      remove(c) { this._s.delete(c); },
      toggle(c, f) { if (f === undefined) (this._s.has(c) ? this._s.delete(c) : this._s.add(c)); else if (f) this._s.add(c); else this._s.delete(c); },
      contains(c) { return this._s.has(c); },
    },
    attributes: new Map(),
    dataset: {},
    textContent: '',
    innerHTML: '',
    value: '',
    disabled: false,
    clientWidth: 720,
    width: 720,
    height: 466,
    setAttribute() {},
    getAttribute() { return null; },
    append() {},
    appendChild() {},
    querySelectorAll() { return []; },
    getBoundingClientRect: () => ({ left: 0, top: 0, width: 720, height: 466 }),
    getContext: () => new Proxy({}, { get: (_t, k) => k === 'measureText' ? () => ({ width: 20 }) : () => {} }),
  });
  const getEl = (id) => { if (!els.has(id)) els.set(id, makeEl(id)); return els.get(id); };
  const fetches = [];
  const win = {
    ...handlers(),
    location: { search: '', href: 'http://local.test/matches', toString() { return this.href; } },
    history: { replaceState() {} },
    localStorage: { getItem: () => null, setItem() {}, removeItem() {} },
    devicePixelRatio: 1,
    TempoScenarioClient: require(path.join(staticDir, 'scenario_client.js')),
    TempoUI: require(path.join(staticDir, 'tempo_ui.js')),
    document: {
      ...handlers(),
      activeElement: { tagName: 'BODY', isContentEditable: false },
      createElement: (t) => makeEl(t),
      createTextNode: (t) => ({ textContent: String(t) }),
      querySelector: (s) => s.startsWith('#') ? getEl(s.slice(1)) : null,
      querySelectorAll: () => [],
      getElementById: (id) => getEl(id),
    },
  };
  const ctx = vm.createContext({
    window: win, self: win, document: win.document, URL, URLSearchParams, AbortController,
    Blob: function () {}, performance: { now: () => 0 }, requestAnimationFrame: () => 1,
    cancelAnimationFrame() {}, setTimeout: () => 0, console,
    fetch: (url, opts) => new Promise((resolve) => fetches.push({ url, opts, resolve })),
    D3SoccerPitch: require(path.join(staticDir, 'vendor/d3_soccer_pitch.js')),
  });
  vm.runInContext(readStatic('skillcorner_replay_core.js'), ctx);
  vm.runInContext(readStatic('tempo_pitch_replay.js'), ctx);
  ctx.SkillCornerReplayCore = win.SkillCornerReplayCore;
  ctx.TempoPitchReplay = win.TempoPitchReplay;
  vm.runInContext(matchesJs, ctx);

  await win.fire('DOMContentLoaded');
  // 1) Initial 503 catalog failure shows retry banner
  fetches[0].resolve({ ok: false, status: 503, json: async () => ({ detail: 'Catalog down' }) });
  await new Promise((r) => setImmediate(r));
  await new Promise((r) => setImmediate(r));
  assert.equal(getEl('matchesErrorBanner').style.display, 'flex');
  assert.match(getEl('matchesErrorText').textContent, /503|Catalog down|Failed/i);
  assert.equal(getEl('playTimelineBtn').disabled, true);

  // 2) Retry returns empty catalog -> banner hides and empty-catalog state is announced with transport disabled
  await getEl('matchesRetryBtn').fire('click');
  fetches[1].resolve({ ok: true, status: 200, json: async () => ({ episodes: [] }) });
  await new Promise((r) => setImmediate(r));
  await new Promise((r) => setImmediate(r));
  assert.equal(getEl('matchesErrorBanner').style.display, 'none');
  assert.equal(getEl('episodeSelect').disabled, true);
  assert.match(getEl('pitchHudMeta').textContent, /No episodes available/i);
  assert.match(getEl('findingTitle').textContent, /No indexed episodes available/i);

  // 3) Retry via direct catalog reload / episode failure & retry recovers cleanly
  await getEl('matchesRetryBtn').fire('click');
  fetches[2].resolve({ ok: true, status: 200, json: async () => ({ episodes: [{ id: 'ep_ok', label: 'Ok' }] }) });
  await new Promise((r) => setImmediate(r));
  await new Promise((r) => setImmediate(r));
  const epReq = fetches.find((f) => f.url === '/api/episode/ep_ok');
  assert(epReq);
  epReq.resolve({ ok: true, status: 200, json: async () => makeSyntheticEpisode('ep_ok', 'Home') });
  await new Promise((r) => setImmediate(r));
  await new Promise((r) => setImmediate(r));
  assert.equal(getEl('matchesErrorBanner').style.display, 'none');
  assert.equal(getEl('episodeSelect').disabled, false);
  assert.equal(getEl('playTimelineBtn').disabled, false);
  assert.equal(win.TempoMatchCenter.getState().activeEpisodeId, 'ep_ok');
});

test('SkillCornerReplayCore derives data-driven FPS without inventing missing samples or ball data', () => {
  const core = require(path.join(staticDir, 'skillcorner_replay_core.js'));
  const frames10Hz = [
    { frame: 0, t: 0.0, players: [], ball: null },
    { frame: 1, t: 0.1, players: [], ball: null },
    { frame: 2, t: 0.2, players: [], ball: null },
  ];
  assert.equal(core.computeFpsFromFrames(frames10Hz), 10);
  assert.equal(core.computeFpsFromFrames([{ frame: 0, t: 0, players: [], ball: null }]), 25);

  // Missing sample in ball_coords or ball_xy_valid=false stays null across adaptation
  const ep = makeSyntheticEpisode('ep_gap', 'Away');
  ep.fps = 10;
  ep.times_sec = [0.0, 0.1, 0.2, 0.3];
  ep.ball_xy_valid = [false, true, false, false];
  ep.ball_coords = [[80, 30], [82, 32], [84, 34], null];
  const adapted = core.adaptEpisodeToSkillCorner(ep);
  assert.equal(core.computeFpsFromFrames(adapted.frames), 10);
  assert.equal(adapted.frames[0].ball, null);
  assert.deepEqual(adapted.frames[1].ball, { x: 82 - 52.5, y: 32 - 34, detected: true });
  assert.equal(adapted.frames[2].ball, null);
  assert.equal(adapted.frames[3].ball, null);
});

test('SkillCornerReplayCore drawing primitives, Voronoi space-control, and TempoPitchReplay draw cycle execute cleanly', () => {
  const core = require(path.join(staticDir, 'skillcorner_replay_core.js'));
  const TempoPitchReplay = require(path.join(staticDir, 'tempo_pitch_replay.js'));

  assert.equal(core.lerp(10, 20, 0.25), 12.5);
  assert.equal(core.parseTimestamp('00:01:30.5'), 90.5);
  assert.equal(core.parseTimestamp('invalid'), null);
  assert.equal(core.fmtClock(null), '--:--');
  assert.equal(core.fmtClock(72.3), '01:12.3');
  assert.equal(core.fmtClockShort(null), '--:--');
  assert.equal(core.fmtClockShort(72.9), '01:12');

  const drawOps = [];
  const makeCtx = () => new Proxy({}, {
    get(_t, k) {
      if (k === 'measureText') return () => ({ width: 24 });
      return (...args) => { drawOps.push(String(k)); return args; };
    },
    set(_t, _k, _v) { return true; },
  });
  const ctx = makeCtx();

  const tr = core.drawPitchField(ctx, 720, 466, 105, 68, { marginFrac: 0.06 });
  assert.equal(tr.W, 720);
  const cells = core.computeVoronoiCells([
    { id: 'h1', team: 'A', x: -10, y: 0 },
    { id: 'a1', team: 'B', x: 10, y: 0 },
  ], 105, 68);
  assert.equal(cells.length, 2);
  const areas = core.drawVoronoiCells(ctx, cells, tr.toPx, (c) => (c.team === 'A' ? core.PALETTE.teamA : core.PALETTE.teamB));
  assert(Math.abs(areas.aArea + areas.bArea - 105 * 68) < 1e-3, 'Voronoi areas should partition pitch area');

  core.drawBallTrail(ctx, [{ x: -5, y: 0 }, null, { x: 0, y: 1 }, { x: 2, y: 2 }], tr.toPx, 1.4);
  core.drawPlayerDisc(ctx, 200, 200, { radius: 8, fillColor: core.PALETTE.teamA, detected: false, selected: true, isCausal: true, isWide: true, label: '10', tag: 'CAUSAL' });
  core.drawPlayerDisc(ctx, 240, 220, { radius: 8, fillColor: core.PALETTE.teamB, detected: true, isCausal: true, isWide: false, label: '21' });
  core.drawBall(ctx, 300, 210, 4, true);
  core.drawBall(ctx, 310, 210, 4, false);
  assert(drawOps.includes('fillRect') && drawOps.includes('arc'));

  const fakeCanvas = {
    width: 720,
    height: 466,
    clientWidth: 720,
    style: {},
    parentElement: { clientWidth: 720 },
    getContext: () => ctx,
    setAttribute() {},
    addEventListener() {},
    removeEventListener() {},
    getBoundingClientRect: () => ({ left: 0, top: 0, width: 720, height: 466 }),
  };
  const replay = new TempoPitchReplay({
    canvas: fakeCanvas,
    data: makeSyntheticEpisode('ep_draw', 'Home'),
    layers: { voronoi: true, labels: true, ghost: true, ballTrail: true, danger: true, passing: true, corridor: true },
  });
  replay.counterfactualMode = true;
  replay.selectedPlayer = { team: 'def', index: 1 };
  replay.resize();
  replay.render();
  // Frame 2 has missing ball and missing home player 10 -> render cleanly without inventing coords
  replay.seek(2);
  replay.render();

  // Exercise transport + keyboard shortcuts on canvas with stopPropagation preserved
  let prevented = 0;
  let stopped = 0;
  const keyEv = (code, key) => ({ code, key, preventDefault: () => { prevented++; }, stopPropagation: () => { stopped++; } });
  const prevRaf = global.requestAnimationFrame;
  const prevCancel = global.cancelAnimationFrame;
  let animCb = null;
  global.requestAnimationFrame = (cb) => { animCb = cb; return 42; };
  global.cancelAnimationFrame = () => {};
  try {
    replay.setSpeed(1.5);
    assert.equal(replay.playSpeed, 1.5);
    replay._onKeyDown(keyEv('BracketLeft', '['));
    assert.equal(replay.playSpeed, 1.0);
    replay._onKeyDown(keyEv('BracketRight', ']'));
    assert.equal(replay.playSpeed, 1.5);
    replay._onKeyDown(keyEv('Space', ' '));
    assert.equal(replay.isPlaying, true);
    if (animCb) animCb(performance.now() + 20);
    replay._onKeyDown(keyEv('Space', ' '));
    assert.equal(replay.isPlaying, false);
    replay._onKeyDown(keyEv('ArrowRight', 'ArrowRight'));
    replay._onKeyDown(keyEv('ArrowLeft', 'ArrowLeft'));
    replay._onKeyDown(keyEv('Home', 'Home'));
    assert.equal(replay.currentFrame, 0);
    replay.seekTime(0.08);
    assert(prevented >= 4 && stopped >= 6);
  } finally {
    global.requestAnimationFrame = prevRaf;
    global.cancelAnimationFrame = prevCancel;
  }
  replay.destroy();
});

test('PPCF draws the selected scenario grid and rejects an old response after reloading', async () => {
  const TempoPitchReplay = require(path.join(staticDir, 'tempo_pitch_replay.js'));
  const episode = makeSyntheticEpisode('ep_control');
  const pending = [];
  const originalFetch = global.fetch;
  global.fetch = (url) => new Promise((resolve) => pending.push({ url, resolve }));
  try {
    const replay = new TempoPitchReplay({ data: episode, counterfactualMode: true });
    const calls = [];
    const ctx = {
      save() {},
      restore() {},
      fillRect(...rect) { calls.push([this.fillStyle, ...rect]); },
    };
    const bounds = replay.getBounds();
    const drawGrid = () => replay._renderPitchControl(ctx, bounds, replay.getInterpolatedContext(0, false));
    const selectScenario = () => {
      replay.activeScenario = { episode_id: episode.episode_id, scenario_id: 'scn_test' };
    };
    selectScenario();
    drawGrid();
    assert.equal(pending[0].url, '/api/pitch_control/ep_control/0?counterfactual=true&scenario_id=scn_test');
    replay.setData(episode);
    selectScenario();
    drawGrid();
    pending[0].resolve({ ok: true, json: async () => ({ ppcf: [[0.9]] }) });
    await new Promise((resolve) => setImmediate(resolve));
    drawGrid();
    assert.equal(calls.length, 0, 'Old response must not color the new replay');

    pending[1].resolve({ ok: true, json: async () => ({ ppcf: [[0.9, 0.5], [0.1, 0.5]] }) });
    await new Promise((resolve) => setImmediate(resolve));
    drawGrid();
    assert.equal(calls.length, 2, 'Neutral cells stay transparent');
    assert.match(calls[0][0], /248, 81, 73/);
    assert.match(calls[1][0], /50, 254, 107/);
    assert(calls[0][2] > calls[1][2], 'First grid row is at the bottom of the pitch');
  } finally {
    global.fetch = originalFetch;
  }
});
