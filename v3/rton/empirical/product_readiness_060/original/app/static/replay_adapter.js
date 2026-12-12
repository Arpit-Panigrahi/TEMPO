/* TEMPO adapter for SkillCorner Tracking Viewer, MIT. See vendor/skillcorner/PROVENANCE.json. */
(async function () {
  'use strict';
  const viewer = window.__viewer;
  const status = document.getElementById('tempoStatus');
  const select = document.getElementById('tempoEpisodes');
  const params = new URLSearchParams(location.search);
  const valid = (point, flag) => flag === true && Array.isArray(point) && point.length >= 2 && point.slice(0, 2).every(Number.isFinite);
  function adapt(ep) {
    const length = ep.pitch_dims.length, width = ep.pitch_dims.width;
    const players = ['home', 'away'].flatMap(team => ep[team + '_player_ids'].map((id, i) => ({id, team_id: team, number: ep[team + '_jerseys'][i], short_name: id})).filter(p => p.id));
    const frames = ep.times_sec.map((time, i) => ({
      frame: ep.source_frame_ids[i], t: time, tStr: time.toFixed(2) + ' s', period: ep.periods[i],
      players: ['home', 'away'].flatMap(team => ep[team + '_coords'][i].flatMap((point, j) => valid(point, ep[team + '_xy_valid'][i][j]) ? [{id: ep[team + '_player_ids'][j], x: point[0] - length / 2, y: point[1] - width / 2, detected: true}] : [])),
      ball: valid(ep.ball_coords[i], ep.ball_xy_valid[i]) ? {x: ep.ball_coords[i][0] - length / 2, y: ep.ball_coords[i][1] - width / 2, detected: true} : null,
      possPlayer: null, possGroup: null
    }));
    return {frames, match: {id: ep.match_id, home_team: {id: 'home', name: 'Home'}, away_team: {id: 'away', name: 'Away'}, pitch_length: length, pitch_width: width, players}};
  }
  window.tempoAdapt = adapt;
  let loadGeneration = 0;
  async function load(id) {
    const generation = ++loadGeneration;
    select.disabled = true;
    status.textContent = 'Loading observed tracking...';
    const response = await fetch('/api/episode/' + encodeURIComponent(id), {cache: 'no-store'});
    if (!response.ok) throw new Error('Episode request failed: ' + response.status);
    const ep = await response.json();
    if (generation !== loadGeneration) return;
    const adapted = adapt(ep);
    viewer.state.playing = false;
    viewer.state.playerTeam = new Map();
    viewer.setPendingMatchJson(adapted.match);
    viewer.finishLoad(adapted.frames);
    window.tempoEpisode = ep;
    setTimeout(() => {
      if (generation !== loadGeneration) return;
      viewer.state.pos = Math.min(Math.max(0, Math.floor(Number(params.get('frame')) || 0)), ep.total_frames - 1);
      viewer.state.showTrails = false;
      document.getElementById('toggleTrails').classList.remove('on');
      viewer.renderFrame();
      select.disabled = false;
      status.textContent = ep.episode_id + ' | observed tracking | no modelled positions';
      const url = new URL(location.href); url.searchParams.set('episode', id); history.replaceState(null, '', url);
    }, 40);
  }
  document.getElementById('tempoLayers').addEventListener('click', () => {document.body.classList.toggle('layers'); window.dispatchEvent(new Event('resize'));});
  try {
    const response = await fetch('/api/episodes', {cache: 'no-store'});
    if (!response.ok) throw new Error('Episode catalog unavailable');
    const catalog = await response.json();
    catalog.episodes.forEach(ep => {const option = document.createElement('option');option.value = ep.id;option.textContent = ep.label;select.append(option);});
    const id = catalog.episodes.some(ep => ep.id === params.get('episode')) ? params.get('episode') : catalog.episodes[0].id;
    select.value = id;
    select.addEventListener('change', () => load(select.value).catch(error => {select.disabled = false; status.textContent = error.message;}));
    await load(id);
    const provenance = await (await fetch('/static/vendor/skillcorner/PROVENANCE.json')).json();
    document.getElementById('tempoProvenance').append(' | build ' + provenance.build_sha256.slice(0, 12));
  } catch (error) {select.disabled = false; status.textContent = 'Replay unavailable: ' + error.message;}
})();
