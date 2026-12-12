const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const test = require('node:test');
const vm = require('node:vm');
const {pathToFileURL} = require('node:url');

const staticDir = path.resolve(__dirname, '../../../../app/static');
const htmlPath = path.join(staticDir, 'warroom.html');
const html = fs.readFileSync(htmlPath, 'utf8');
const inline = /<script>([\s\S]*?)<\/script>/.exec(html);
const prefix = html.slice(0, inline.index + '<script>'.length).replace(/[^\r\n]/g, ' ');
const scenarioClient = require(path.join(staticDir, 'scenario_client.js'));
const tempoUI = require(path.join(staticDir, 'tempo_ui.js'));
const noop = () => {};

function mountWarRoom() {
  const requests = [];
  const elements = new Map();
  const renders = new Proxy({}, {get: (target, key) => target[key] ?? noop});
  const eventTarget = () => {
    const handlers = new Map();
    return {
      addEventListener: (name, handler) => handlers.set(name, handler),
      fire(name, event) { return handlers.get(name)?.(event); },
    };
  };
  const makeElement = () => ({
    ...eventTarget(),
    style: {},
    classList: {add: noop, remove: noop, toggle: noop},
    appendChild: noop,
    setAttribute: noop,
    querySelector: () => ({}),
    getContext: () => renders,
    getBoundingClientRect: () => ({width: 1050, height: 680}),
  });
  const el = (id) => {
    if (!elements.has(id)) elements.set(id, makeElement());
    return elements.get(id);
  };
  el('warroomHorizon').value = '2.5';
  el('warroomSimMode').value = 'reactive_target_position';
  el('warroomPolicyMode').value = 'reactive_balanced_cover';
  el('warroomSeed').value = '42';
  const local = new Map();
  const window = {
    ...eventTarget(),
    location: {search: ''},
    localStorage: {setItem: (k, v) => local.set(k, v), getItem: (k) => local.get(k)},
    TempoScenarioClient: scenarioClient,
    TempoUI: {...tempoUI, initSidebarNavigation: noop},
  };
  const fetch = (url, options) => new Promise((resolve) => requests.push({
    url, options, respond: (payload, status = 200) => resolve({
      ok: status >= 200 && status < 300, status, json: async () => payload,
    }),
  }));
  const errors = [];
  const context = vm.createContext({
    window, document: {...eventTarget(), getElementById: el, createElement: makeElement, querySelectorAll: () => []},
    URLSearchParams, fetch, setTimeout: noop, console: {error: (...args) => errors.push(args)},
  });
  vm.runInContext(prefix + inline[1], context, {filename: pathToFileURL(htmlPath).href});
  return {window, requests, el, errors, run: (code) => vm.runInContext(code, context)};
}

function episode(id, fps = 30) {
  return {
    episode_id: id, match_id: 'synthetic', period: 1, total_frames: 281, fps,
    attacking_team: 'Away', defending_team: 'Home', source_frame_ids: [100, 101],
    home_player_ids: ['synthetic:home:4'], home_jerseys: ['4'], away_jerseys: ['8'],
    home_coords: [[[86, 30]]], away_coords: [[[81, 30]]], cf_def_coords: [[[88, 30]]],
    ball_coords: [[86, 25]], backline_indices: [0], domino_frame_idx: 0,
    shot_zone_ppcf_actual: 0.7, shot_zone_ppcf_cf: 0.5,
    meta: {label: id}, cf_dossier: {executive_summary: 'Synthetic fixture.'},
  };
}

const scenario = {
  scenario_id: 'scn_000000000000000000000001', episode_id: 'episode-a', horizon_frames: 75,
  realism_label: 'reactive_multi_agent_v1', simulation_status: 'reactive_multi_agent_simulated',
  physically_feasible: true, target_reachable: null, shot_zone_ppcf_observed: 0.7,
  shot_zone_ppcf_scenario: 0.5, shot_zone_delta_ppcf: 0.2,
};

async function load(page, id) {
  const pending = page.run(`loadEpisode('${id}')`);
  page.requests.at(-1).respond(episode(id));
  await pending;
}

test('latest episode wins across out-of-order success and error', async () => {
  const page = mountWarRoom();
  const first = page.run("loadEpisode('episode-a')");
  let completeJson;
  page.requests[0].respond(new Promise((resolve) => { completeJson = resolve; }));
  await new Promise((resolve) => setImmediate(resolve));
  const lateError = page.run("loadEpisode('episode-error')");
  const last = page.run("loadEpisode('episode-b')");
  page.requests[2].respond(episode('episode-b'));
  await last;
  assert.equal(page.run('sbState.activeEpisode.episode_id'), 'episode-b');
  completeJson(episode('episode-a'));
  page.requests[1].respond({}, 404);
  await Promise.all([first, lateError]);
  assert.equal(page.run('sbState.activeEpisode.episode_id'), 'episode-b');
  assert.equal(page.el('warroomEpisodeSelect').value, 'episode-b');
  assert.equal(page.el('warroomMatchesLink').href, '/matches?episode=episode-b');
  assert.equal(page.el('warroomErrorBanner').style.display, 'none');
  assert.equal(page.requests[0].options.signal.aborted, true);
  assert.equal(page.requests[1].options.signal.aborted, true);
});

test('switching episodes cancels the older scenario without persisting or redirecting', async () => {
  const page = mountWarRoom();
  await load(page, 'episode-a');
  const evaluation = page.run('evaluateScenario(true)');
  assert.equal(page.el('applyWarRoomBtn').disabled, true);
  const pending = page.run("loadEpisode('episode-b')");
  assert.equal(page.el('evaluateScenarioBtn').disabled, true);
  assert.equal(page.run('sbState.activeEpisode'), null);
  assert.match(page.el('warroomLiveStatusText').textContent, /Loading/);
  page.requests[2].respond(episode('episode-b'));
  await pending;
  page.requests[1].respond(scenario);
  await evaluation;
  assert.equal(page.requests[1].options.signal.aborted, true);
  assert.equal(page.run('sbState.activeEpisode.episode_id'), 'episode-b');
  assert.equal(page.window.location.href, undefined);
  assert.equal(scenarioClient.loadActiveScenarioState(page.window.localStorage), null);
  assert.equal(page.el('warroomScenarioOutput').style.display, 'none');
  assert.equal(page.el('applyWarRoomBtn').disabled, false);
});

test('canonical horizon, signed delta, reachability and scenario label survive handoff', async () => {
  const page = mountWarRoom();
  await load(page, 'episode-a');
  page.el('warroomInputX').fire('change', {target: {value: '90'}});
  const evaluation = page.run('evaluateScenario(true)');
  const request = JSON.parse(page.requests[1].options.body);
  assert.equal(request.horizon_frames, 75);
  assert.deepEqual(request.intervention.target_xy_m, [90, 30]);
  assert.equal(request.intervention.action_type, 'reactive_target_position');
  page.requests[1].respond(scenario);
  await evaluation;
  assert.equal(page.el('scnOutPpcf').textContent, '0.700 -> 0.500 (+0.200)');
  assert.equal(page.el('scnOutFeas').textContent, 'yes / not evaluated');
  assert.match(page.el('scnOutStatus').textContent, /Reactive Multi-Agent/);
  assert.equal(page.el('scnOutHorizon').textContent, '2.50 s (75 frames)');
  assert.match(page.el('warroomAiText').textContent, /uncalibrated/i);
  assert.equal(scenarioClient.loadActiveScenarioState(page.window.localStorage, 'episode-a').horizon_frames, 75);
  assert.match(page.window.location.href, /episode=episode-a&scenario_id=scn_000000000000000000000001&compare=1/);
  page.run('renderScenarioPreviewBox({physically_feasible: false, target_reachable: false})');
  assert.equal(page.el('scnOutPpcf').textContent, 'Unavailable');
  assert.equal(page.el('scnOutFeas').textContent, 'no / unreachable');
});

test('late rejection leaves a useful error and keeps actions disabled until a new episode loads', async () => {
  const page = mountWarRoom();
  await load(page, 'episode-a');
  const pending = page.run("loadEpisode('episode-missing')");
  page.requests[1].respond({}, 404);
  await pending;
  assert.equal(page.run('sbState.activeEpisode'), null);
  assert.equal(page.el('evaluateScenarioBtn').disabled, true);
  assert.equal(page.el('warroomMatchesLink').href, '/matches');
  assert.match(page.el('warroomErrorText').textContent, /load.*moment/i);
  assert.equal(page.el('warroomErrorBanner').style.display, 'flex');
  await load(page, 'episode-b');
  assert.equal(page.el('warroomErrorBanner').style.display, 'none');
  assert.equal(page.el('applyWarRoomBtn').disabled, false);
});

test('empty catalog disables unavailable controls and announces the empty state', async () => {
  const page = mountWarRoom();
  const initialized = page.window.fire('DOMContentLoaded');
  page.requests[0].respond({episodes: []});
  await initialized;
  assert.equal(page.el('warroomEpisodeSelect').disabled, true);
  assert.equal(page.el('evaluateScenarioBtn').disabled, true);
  assert.match(page.el('warroomLiveStatusText').textContent, /No indexed episodes/);
  assert.equal(page.requests.length, 1);
  assert.match(html, /id="warroomLiveStatusText" role="status"/);
  assert.match(html, /id="warroomErrorBanner"[^>]*role="alert"/);
});

test('catalog selects the requested moment and a wrong episode response stays unavailable', async () => {
  const page = mountWarRoom();
  page.window.location.search = '?episode=episode-b';
  const initialized = page.window.fire('DOMContentLoaded');
  page.requests[0].respond({episodes: [{id: 'episode-a', label: 'A'}, {id: 'episode-b', label: 'B'}]});
  await new Promise((resolve) => setImmediate(resolve));
  assert.equal(page.requests[1].url, '/api/episode/episode-b');
  page.requests[1].respond(episode('episode-a'));
  await initialized;
  assert.equal(page.run('sbState.activeEpisode'), null);
  assert.equal(page.el('applyWarRoomBtn').disabled, true);
  assert.equal(page.el('warroomEpisodeSelect').disabled, false);
  const switched = page.el('warroomEpisodeSelect').fire('change', {target: {value: 'episode-a'}});
  page.requests[2].respond(episode('episode-a'));
  await switched;
  assert.equal(page.el('warroomEpisodeSelect').value, 'episode-a');
  assert.equal(page.el('evaluateScenarioBtn').disabled, false);
});

test('invalid horizon and wrong scenario provenance leave evaluation recoverable', async () => {
  const page = mountWarRoom();
  await load(page, 'episode-a');
  page.el('warroomHorizon').value = '';
  await page.run('evaluateScenario(false)');
  assert.match(page.el('warroomErrorText').textContent, /between 0.5 and 15 seconds/);
  assert.equal(page.requests.length, 1);
  page.el('warroomHorizon').value = '2.75';
  page.el('warroomHorizon').validity = {stepMismatch: true};
  await page.run('evaluateScenario(false)');
  assert.match(page.el('warroomErrorText').textContent, /half-second/);
  assert.equal(page.requests.length, 1);
  assert.equal(page.el('evaluateScenarioBtn').disabled, false);
  page.el('warroomHorizon').value = '2.5';
  page.el('warroomHorizon').validity = {stepMismatch: false};
  const pending = page.run('evaluateScenario(true)');
  page.requests[1].respond({...scenario, horizon_frames: 1});
  await pending;
  assert.match(page.el('warroomErrorText').textContent, /requested episode and horizon/);
  assert.equal(scenarioClient.loadActiveScenarioState(page.window.localStorage), null);
  assert.equal(page.window.location.href, undefined);
  assert.equal(page.el('evaluateScenarioBtn').disabled, false);
});

test('scenario client preserves frame callers and bounds a seconds selection to the real episode', () => {
  const request = (overrides = {}) => scenarioClient.buildScenarioRequestPayload({
    episodeData: episode('episode-a'), targetXY: [90, 30], playerRosterIdx: 0, ...overrides,
  });
  assert.equal(request().horizon_frames, 281);
  assert.equal(request({horizonFrames: 25}).horizon_frames, 25);
  assert.equal(request({horizonS: 0.5}).horizon_frames, 15);
  assert.equal(request({horizonS: 4, frameIdx: 280}).horizon_frames, 1);
  assert.equal(request({horizonS: 15, episodeData: {...episode('episode-a', 120), total_frames: 1000}}).horizon_frames, 600);
  assert.throws(() => request({horizonS: 0.2}), /between 0.5 and 15 seconds/);
  assert.throws(() => request({horizonS: NaN}), /between 0.5 and 15 seconds/);
  assert.throws(() => request({horizonS: 4, episodeData: episode('episode-a', 0)}), /frame rate/);
});

test('scenario descriptions preserve the distinction between observed, illustration and simulation', () => {
  const format = (realism_label) => scenarioClient.formatScenarioStatusText({realism_label});
  assert.match(format('observed'), /^Observed No-Op Replay/);
  assert.match(format('fixed_context_illustrative'), /^Fixed-Context Illustrative/);
  assert.match(format('physics_constrained_v1'), /^Physics-Constrained Simulation/);
  assert.match(format('reactive_multi_agent_v1'), /^Reactive Multi-Agent Simulation/);
  assert.match(format('unrecognized'), /^Scenario Mode Unavailable/);
});
