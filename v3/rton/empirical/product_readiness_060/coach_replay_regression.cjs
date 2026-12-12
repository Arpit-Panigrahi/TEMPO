// Synthetic DOM and deferred fetch harness for the production Coach and Replay handlers.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const test = require('node:test');
const vm = require('node:vm');

const staticDir = path.resolve(__dirname, '../../../../app/static');
const source = (name) => fs.readFileSync(path.join(staticDir, name), 'utf8');
const episode = (id) => ({episode_id: id, domino_frame_idx: 1, threat_frame_idx: 2,
  lead_time_sec: 1, shot_zone_ppcf_actual: 0.7, shot_zone_ppcf_cf: 0.5, defending_team: 'Home'});
const observed = (id) => ({
  episode_id: id, pitch_dims: {length: 105, width: 68}, match_id: 'synthetic',
  total_frames: 2, times_sec: [0, 0.04], source_frame_ids: [1, 2], periods: [1, 1],
  home_player_ids: ['home:1'], away_player_ids: ['away:1'], home_jerseys: [1], away_jerseys: [1],
  home_coords: [[[0, 0]], [[1, 1]]], away_coords: [[[105, 68]], [[104, 67]]],
  home_xy_valid: [[true], [true]], away_xy_valid: [[true], [true]],
  ball_coords: [[50, 34], null], ball_xy_valid: [true, false],
});
const tick = () => new Promise((resolve) => setImmediate(resolve));

function eventTarget() {
  const handlers = new Map();
  return {
    addEventListener(name, fn) { handlers.set(name, [...(handlers.get(name) || []), fn]); },
    async fire(name, event = {}) {
      return Promise.all((handlers.get(name) || []).map((handler) => handler(event)));
    },
  };
}

function element(tagName) {
  return {
    ...eventTarget(), tagName: tagName?.toUpperCase(), style: {display: ''}, children: [],
    classList: {toggle() {}, remove() {}}, disabled: false, hidden: false, value: '',
    attributes: new Map(), text: '',
    get options() { return this.children; },
    get textContent() { return this.text + this.children.map((child) => child.textContent).join(''); },
    set textContent(text) { this.text = text; this.replaceChildren(); },
    setAttribute(name, value) { this.attributes.set(name, value); },
    removeAttribute(name) { this.attributes.delete(name); },
    appendChild(child) { this.append(child); },
    append(...children) {
      children.forEach((child) => {
        const node = typeof child === 'string' ? Object.assign(element(), {text: child}) : child;
        node.remove();
        node.parent = this;
        this.children.push(node);
      });
    },
    replaceChildren(...children) {
      this.children.forEach((child) => { child.parent = null; });
      this.children.length = 0;
      this.append(...children);
    },
    remove() {
      if (this.parent) this.parent.children.splice(this.parent.children.indexOf(this), 1);
      this.parent = null;
    },
  };
}

function harness(ids) {
  const elements = Object.fromEntries(ids.map((id) => [id, element()]));
  const pending = new Map();
  const requests = [];
  const quick = element('button');
  return {
    elements, quick, requests,
    document: {
      ...eventTarget(), body: element('body'), createElement: element,
      getElementById: (id) => elements[id] || null,
      querySelectorAll: (selector) => selector === '.quick-btn' ? [quick] : [],
    },
    fetch(url, options) {
      requests.push({url, options});
      assert(!pending.has(url), `Duplicate pending request for ${url}`);
      return new Promise((resolve) => pending.set(url, resolve));
    },
    respond(url, data, status = 200) {
      assert(pending.has(url), `No request for ${url}`);
      const resolve = pending.get(url);
      pending.delete(url);
      resolve({ok: status < 400, status, json: async () => data});
    },
  };
}

function coach() {
  const h = harness(['coachInitTitle', 'coachInitSummary', 'coachInitModeChip',
    'coachInitChips', 'coachScenarioChip', 'coachMatchesLink', 'coachWarroomLink',
    'coachAnalyticsLink', 'coachContextLinks', 'coachLoadError', 'coachLoadErrorText',
    'coachRetryBtn', 'coachSendBtn', 'coachInputText', 'coachEpisodeSelect',
    'coachChatStream', 'coachInitialCard', 'coachSendLabel']);
  h.elements.coachChatStream.append(h.elements.coachInitialCard);
  const window = {location: {search: '?episode=episode-a&scenario_id=scenario-a'}};
  const ctx = vm.createContext({document: h.document, window, URLSearchParams, AbortController, fetch: h.fetch});
  const page = source('coach.html');
  const inline = [...page.matchAll(/<script>([\s\S]*?)<\/script>/g)].at(-1);
  // Give V8 the exact inline JS as a file so it measures the script rather than HTML markup.
  const coverageSource = process.env.TEMPO_COACH_COVERAGE_SOURCE;
  if (coverageSource && !fs.existsSync(coverageSource)) fs.writeFileSync(coverageSource, inline[1], {flag: 'wx'});
  vm.runInContext(inline[1], ctx, {filename: coverageSource || path.join(staticDir, 'coach.html')});
  return {...h, ctx};
}

test('Coach keeps the newest episode and scenario after out-of-order loads', async () => {
  const h = coach();
  const first = h.ctx.loadCoachEpisode('episode-a', 'scenario-a');
  const second = h.ctx.loadCoachEpisode('episode-b');
  assert(h.requests[0].options.signal.aborted);
  h.respond('/api/episode/episode-b', episode('episode-b'));
  await second;
  h.respond('/api/episode/episode-a', episode('episode-a'));
  h.respond('/api/scenarios/scenario-a', {episode_id: 'episode-a', scenario_id: 'scenario-a',
    shot_zone_delta_ppcf: 0.1});
  await first;
  assert.match(h.elements.coachInitTitle.textContent, /episode-b/);
  assert.equal(h.elements.coachMatchesLink.href, '/matches?episode=episode-b');
  assert.equal(h.elements.coachScenarioChip.style.display, 'none');
});

test('Coach disables questions while loading and discards stale query failures', async () => {
  const h = coach();
  const loaded = h.ctx.loadCoachEpisode('episode-a');
  const blocked = h.ctx.sendCoachQuery('Is the old episode active?');
  assert.equal(h.requests.filter((req) => req.url === '/api/coach_ai/query').length, 0);
  await blocked;
  assert(h.elements.coachSendBtn.disabled && h.elements.coachInputText.disabled && h.quick.disabled);
  h.respond('/api/episode/episode-a', episode('episode-a'));
  await loaded;
  const query = h.ctx.sendCoachQuery('Old question');
  const switching = h.ctx.loadCoachEpisode('episode-b');
  assert(h.requests.find((req) => req.url === '/api/coach_ai/query').options.signal.aborted);
  assert.match(h.elements.coachInitSummary.textContent, /Loading/);
  h.respond('/api/coach_ai/query', {detail: 'Stale error'}, 500);
  await query;
  assert(h.elements.coachSendBtn.disabled);
  assert.doesNotMatch(h.elements.coachChatStream.textContent, /Old question|Stale error|Querying TEMPO/);
  h.respond('/api/episode/episode-b', episode('episode-b'));
  await switching;
  const newQuery = h.ctx.sendCoachQuery('Current question');
  const {url, options} = h.requests.at(-1);
  assert.equal(url, '/api/coach_ai/query');
  assert.equal(JSON.parse(options.body).episode_id, 'episode-b');
  h.respond(url, {answer: 'Current answer', episode_id: 'episode-b'});
  await newQuery;
  assert.match(h.elements.coachChatStream.textContent, /Current answer/);
  assert.equal(h.elements.coachSendBtn.disabled, false);
});

test('Coach keeps its current failure visible and retries the selected context', async () => {
  const h = coach();
  const init = h.document.fire('DOMContentLoaded');
  h.respond('/api/llm_status', {});
  h.respond('/api/episodes', {episodes: [{id: 'episode-a', label: 'A'}, {id: 'episode-b', label: 'B'}]});
  await tick();
  h.respond('/api/episode/episode-a', episode('episode-a'));
  h.respond('/api/scenarios/scenario-a', {episode_id: 'episode-a', scenario_id: 'scenario-a',
    shot_zone_delta_ppcf: 0.1});
  await init;
  h.elements.coachEpisodeSelect.value = 'episode-b';
  const selection = h.elements.coachEpisodeSelect.fire('change', {target: h.elements.coachEpisodeSelect});
  h.respond('/api/episode/episode-b', {}, 404);
  await selection;
  await tick();
  assert.equal(h.elements.coachLoadError.style.display, 'flex');
  assert(h.elements.coachSendBtn.disabled);
  const retry = h.elements.coachRetryBtn.fire('click');
  assert.equal(h.requests.at(-1).url, '/api/episode/episode-b');
  h.respond('/api/episode/episode-b', episode('episode-b'));
  await retry;
  await tick();
  assert.equal(h.elements.coachLoadError.style.display, 'none');
  assert.equal(h.elements.coachSendBtn.disabled, false);
});

test('Coach marks an unavailable scenario and keeps the valid episode queryable', async () => {
  const h = coach();
  const loaded = h.ctx.loadCoachEpisode('episode-a', 'scenario-a');
  h.respond('/api/episode/episode-a', episode('episode-a'));
  h.respond('/api/scenarios/scenario-a', {}, 404);
  await loaded;
  assert.equal(h.elements.coachScenarioChip.textContent, 'Scenario unavailable');
  assert.equal(h.elements.coachMatchesLink.href, '/matches?episode=episode-a');
  const query = h.ctx.sendCoachQuery('Current episode question');
  assert.equal(JSON.parse(h.requests.at(-1).options.body).scenario_id, undefined);
  h.respond('/api/coach_ai/query', {detail: 'Current API error'}, 503);
  await query;
  assert.match(h.elements.coachChatStream.textContent, /Current API error/);
  assert.equal(h.elements.coachSendBtn.disabled, false);
});

function replay({failRendering = false} = {}) {
  const h = harness(['tempoStatus', 'tempoEpisodes', 'tempoLayers', 'tempoRetry',
    'tempoProvenance', 'tempoTransport', 'toggleTrails', 'mainArea', 'stepBackBtn',
    'stepFwdBtn', 'playBtn', 'speedSelect']);
  const renders = [];
  h.elements.tempoEpisodes.append(element('option'));
  const window = {__viewer: {
    state: {playing: false, pos: 0, validIdx: []},
    pause() { this.state.playing = false; },
    setPendingMatchJson() {},
    async finishLoad(frames) {
      this.state.validIdx = frames.map((_, index) => index);
      if (failRendering) {
        failRendering = false;
        throw new Error('Synthetic renderer failure');
      }
    },
    renderFrame() { renders.push(this.state.pos); },
  }};
  const location = {search: '?frame=1', href: 'http://local.test/replay?frame=1'};
  const ctx = vm.createContext({document: h.document, window, URL, URLSearchParams,
    AbortController, fetch: h.fetch, location, history: {replaceState() {}},
    setTimeout: (callback) => setImmediate(callback)});
  const started = vm.runInContext(source('replay_adapter.js'), ctx, {filename: path.join(staticDir, 'replay_adapter.js')});
  return {...h, ctx, started, window, renders};
}

test('Replay announces its empty catalog and keeps unavailable transport disabled', async () => {
  const h = replay();
  h.respond('/api/episodes', {episodes: []});
  await h.started;
  assert.match(h.elements.tempoStatus.textContent, /No episodes/);
  assert.equal(h.elements.tempoEpisodes.disabled, true);
  assert.match(source('replay.html'), /id="tempoStatus"[^>]+role="status"/);
  assert.match(source('replay.html'), /id="playBtn"[^>]+\bdisabled\b/);
  assert.equal(h.requests.length, 1);
});

test('Replay recovers from catalog and episode failures and restores transport', async () => {
  const h = replay();
  h.respond('/api/episodes', {}, 503);
  await h.started;
  assert.match(h.elements.tempoStatus.textContent, /Episode catalog unavailable/);
  assert.equal(h.elements.tempoRetry.hidden, false);
  const retryCatalog = h.elements.tempoRetry.fire('click');
  h.respond('/api/episodes', {episodes: [{id: 'episode-a', label: 'A'}]});
  await tick();
  h.respond('/api/episode/episode-a', {}, 503);
  await retryCatalog;
  await tick();
  assert.match(h.elements.tempoStatus.textContent, /Episode request failed/);
  assert.equal(h.elements.tempoEpisodes.disabled, false);
  assert.equal(h.elements.tempoRetry.hidden, false);
  assert(h.elements.playBtn.disabled);
  const retryEpisode = h.elements.tempoRetry.fire('click');
  h.respond('/api/episode/episode-a', observed('episode-a'));
  await tick();
  if (h.requests.at(-1).url.includes('PROVENANCE')) {
    h.respond(h.requests.at(-1).url, {build_sha256: '1234567890ab'});
  }
  await retryEpisode;
  await tick();
  assert.match(h.elements.tempoStatus.textContent, /episode-a.*observed tracking/);
  assert.equal(h.elements.tempoEpisodes.disabled, false);
  assert.equal(h.elements.playBtn.disabled, false);
  assert(h.renders.includes(1));
});

test('Replay hides a partially rendered episode, surfaces the error and allows retry', async () => {
  const h = replay({failRendering: true});
  h.respond('/api/episodes', {episodes: [{id: 'episode-a', label: 'A'}]});
  await tick();
  h.respond('/api/episode/episode-a', observed('episode-a'));
  await h.started;
  assert.match(h.elements.tempoStatus.textContent, /Synthetic renderer failure/);
  assert.equal(h.elements.tempoRetry.hidden, false);
  assert.equal(h.elements.mainArea.style.display, 'none');
  assert.equal(h.elements.playBtn.disabled, true);
  const retry = h.elements.tempoRetry.fire('click');
  h.respond('/api/episode/episode-a', observed('episode-a'));
  await retry;
  h.respond('/static/vendor/skillcorner/PROVENANCE.json', {build_sha256: '1234567890ab'});
  assert.match(h.elements.tempoStatus.textContent, /episode-a.*observed tracking/);
  assert.equal(h.elements.playBtn.disabled, false);
});

test('Replay renderer rejects a deferred drawing failure and clears progress', async () => {
  const page = source('replay.html');
  const start = page.indexOf('  async function finishLoad(frames){');
  const end = page.indexOf('  // Team A/B are', start);
  assert(start >= 0 && end > start);
  let progress = false;
  const context = vm.createContext({
    state: {fps: 25}, pendingMatchJson: null, setTimeout,
    els: {pitchLenInput: {value: 105}, pitchWidInput: {value: 68},
      matchWarning: element(), loadArea: element(), mainArea: element(), closeFileBtn: element(),
      fileStatus: element()},
    showProgress() { progress = true; },
    hideProgress() { progress = false; },
    buildLegend() {}, resizeCanvases() {}, drawTimeline() {},
    renderFrame() { throw new Error('Deferred drawing failure'); },
  });
  vm.runInContext(page.slice(start, end), context);
  const pending = context.finishLoad([{t: 0, players: [], period: 1}]);
  assert.equal(progress, true);
  await assert.rejects(pending, /Deferred drawing failure/);
  assert.equal(progress, false);
});

test('Replay shortcut handlers step both ways and leave focused controls to the browser', async () => {
  const page = source('replay.html');
  const start = page.indexOf('  document.addEventListener("keydown", function(e){');
  const end = page.indexOf('  window.addEventListener("resize"', start);
  assert(start >= 0 && end > start);
  const doc = eventTarget();
  const state = {validIdx: [0, 1, 2], pos: 1, playing: false};
  const els = {mainArea: {style: {display: 'flex'}}, playBtn: {disabled: false}};
  vm.runInNewContext(page.slice(start, end), {
    document: doc, state, els,
    renderFrame() {},
    play() { state.playing = true; },
    pause() { state.playing = false; },
  });
  let prevented = false;
  const press = (code, interactive = false) => doc.fire('keydown', {
    code, target: {closest: () => interactive},
    preventDefault() { prevented = true; },
  });
  await press('ArrowRight');
  assert.equal(state.pos, 2);
  await press('ArrowLeft');
  assert.equal(state.pos, 1);
  await press('Space', true);
  assert(!state.playing && !prevented);
  await press('Space');
  assert(state.playing && prevented);
  els.playBtn.disabled = true;
  await press('ArrowRight');
  assert.equal(state.pos, 1);
  assert.match(page, /#tempoControls\{[^}]*flex-wrap:wrap/);
  assert.match(page, /#tempoControls :focus-visible\{[^}]*outline:2px solid var\(--accent\)/);
});
