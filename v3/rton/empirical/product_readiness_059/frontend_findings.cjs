// Reproduce the current protected frontend behaviors with synthetic responses in Node.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const staticDir = path.resolve(__dirname, '../../../../app/static');
const source = (name) => fs.readFileSync(path.join(staticDir, name), 'utf8');
const scenarioClient = require(path.join(staticDir, 'scenario_client.js'));

function between(text, start, end) {
  const begin = text.indexOf(start);
  const finish = text.indexOf(end, begin + start.length);
  assert(begin >= 0 && finish > begin);
  return text.slice(begin, finish);
}

function controlledFetch() {
  const requests = new Map();
  return {
    fetch: (url) => new Promise((resolve) => {
      assert(!requests.has(url), url);
      requests.set(url, resolve);
    }),
    finish: (url, payload) => {
      assert(requests.has(url), url);
      requests.get(url)({ok: true, json: async () => payload});
      requests.delete(url);
    },
  };
}

async function warRoom() {
  const warroom = source('warroom.html');
  const transport = controlledFetch();
  const elements = Object.fromEntries(
    ['warroomScenarioOutput', 'scnOutPpcf', 'scnOutFeas'].map((id) => [id, {style: {}}])
  );
  const persisted = [];
  const sbState = {activeEpisode: null};
  const context = vm.createContext({
    fetch: transport.fetch,
    document: {getElementById: (id) => elements[id] || null},
    window: {location: {}, TempoScenarioClient: {
      buildScenarioRequestPayload(options) {
        const payload = scenarioClient.buildScenarioRequestPayload(options);
        context.scenarioRequest = payload;
        return payload;
      },
      buildMatchCenterUrl: scenarioClient.buildMatchCenterUrl,
      formatScenarioStatusText: scenarioClient.formatScenarioStatusText,
      saveActiveScenarioState: (_, result) => persisted.push(result.episode_id),
    }},
    sbState,
    scenarioRequestSeq: 0,
    scenarioAbortSlot: null,
    applyBtn: null,
    evalBtn: null,
    errBanner: null,
    getWarRoomTeams: () => ({
      defCoords: [[86, 30]], defJerseys: ['4'], backlineIndices: [0], causalIdx: 0, cfFrame: [[88, 30]],
    }),
    isFinitePt: (point) => point.every(Number.isFinite),
    renderWarRoom() {},
    showToast(message) {
      assert.doesNotMatch(message, /Unable to|Error|failed/i);
    },
    updateSelectedDefChips() {},
    console: {error: (message, error) => { throw Error(message, {cause: error}); }},
  });
  vm.runInContext([
    between(warroom, '    function renderScenarioPreviewBox(', '    if (evalBtn) evalBtn.addEventListener'),
    between(warroom, '    async function loadEpisode(', '    async function initWarRoom('),
  ].join('\n'), context);

  const episode = (id) => ({
    episode_id: id, match_id: 'synthetic', period: 1, total_frames: 281,
    source_frame_ids: [100], attacking_team: 'Away', defending_team: 'Home',
    home_player_ids: ['synthetic:home:4'], domino_frame_idx: 0,
  });
  const first = context.loadEpisode('episode-a');
  const second = context.loadEpisode('episode-b');
  transport.finish('/api/episode/episode-b', episode('episode-b'));
  await second;
  assert.equal(sbState.activeEpisode.episode_id, 'episode-b');
  transport.finish('/api/episode/episode-a', episode('episode-a'));
  await first;
  assert.equal(sbState.activeEpisode.episode_id, 'episode-a');

  const evaluation = context.evaluateScenario(true);
  assert.equal(context.scenarioRequest.horizon_frames, 281);
  const newer = context.loadEpisode('episode-b');
  transport.finish('/api/episode/episode-b', episode('episode-b'));
  await newer;
  const scenario = {
    scenario_id: 'scn_000000000000000000000001', episode_id: 'episode-a',
    simulation_status: 'fixed_context', physically_feasible: false, target_reachable: null,
    shot_zone_ppcf_observed: 0.7, shot_zone_ppcf_scenario: 0.5, shot_zone_delta_ppcf: 0.2,
  };
  transport.finish('/api/scenarios/evaluate', scenario);
  await evaluation;
  assert.equal(sbState.activeEpisode.episode_id, 'episode-b');
  assert.deepEqual(persisted, ['episode-a']);
  assert.match(context.window.location.href, /episode=episode-a/);
  assert.equal(elements.scnOutPpcf.textContent, '0.700 -> 0.500 (-0.200)');
  assert.equal(elements.scnOutFeas.textContent, 'no / reachable');
  return {
    final_episode_after_out_of_order_load: 'episode-a',
    active_episode_when_old_evaluation_redirects: sbState.activeEpisode.episode_id,
    stale_redirect: context.window.location.href,
    api_delta: scenario.shot_zone_delta_ppcf,
    displayed_ppcf: elements.scnOutPpcf.textContent,
    api_reachability: scenario.target_reachable,
    displayed_feasibility: elements.scnOutFeas.textContent,
    default_horizon_control_seconds: 4,
    requested_horizon_frames: context.scenarioRequest.horizon_frames,
    reactive_status_text: scenarioClient.formatScenarioStatusText({realism_label: 'reactive_multi_agent_v1'}),
  };
}

async function coach() {
  const transport = controlledFetch();
  const title = {};
  const context = vm.createContext({
    fetch: transport.fetch,
    document: {getElementById: (id) => id === 'coachInitTitle' ? title : null},
    activeEpisodeData: null,
    activeScenarioData: null,
  });
  vm.runInContext(between(
    source('coach.html'), '    async function loadCoachEpisode(', '    async function sendCoachQuery('
  ), context);
  const first = context.loadCoachEpisode('episode-a');
  const second = context.loadCoachEpisode('episode-b');
  transport.finish('/api/episode/episode-b', {episode_id: 'episode-b'});
  await second;
  assert.equal(context.activeEpisodeData.episode_id, 'episode-b');
  transport.finish('/api/episode/episode-a', {episode_id: 'episode-a'});
  await first;
  assert.equal(context.activeEpisodeData.episode_id, 'episode-a');
  assert.match(title.textContent, /episode-a/);
  return {final_episode_after_out_of_order_load: context.activeEpisodeData.episode_id};
}

async function replay() {
  const status = {};
  const select = {};
  await vm.runInNewContext(source('replay_adapter.js'), {
    window: {},
    location: {search: ''},
    URLSearchParams,
    document: {getElementById: (id) => ({
      tempoStatus: status, tempoEpisodes: select, tempoLayers: {addEventListener() {}},
    })[id]},
    fetch: async (url) => {
      assert.equal(url, '/api/episodes');
      return {ok: true, json: async () => ({episodes: []})};
    },
  });
  assert.match(status.textContent, /undefined.*'id'/);
  return {empty_catalog_status: status.textContent};
}

async function main() {
  const findings = {war_room: await warRoom(), coach: await coach(), replay: await replay()};
  assert.match(findings.war_room.reactive_status_text, /Fixed-Context Illustrative/);
  console.log(JSON.stringify(findings, null, 2));
}

main().catch((error) => {
  console.error(error);
  process.exitCode = 1;
});
