/* TEMPO adapter for SkillCorner Tracking Viewer, MIT. See vendor/skillcorner/PROVENANCE.json. */
(async function () {
  'use strict';
  const viewer = window.__viewer;
  const status = document.getElementById('tempoStatus');
  const select = document.getElementById('tempoEpisodes');
  const retry = document.getElementById('tempoRetry');
  const mainArea = document.getElementById('mainArea');
  const transport = ['stepBackBtn', 'playBtn', 'stepFwdBtn', 'speedSelect'].map((id) => document.getElementById(id));
  const params = new URLSearchParams(location.search);
  const valid = (point, flag) => flag === true && Array.isArray(point) && point.length >= 2 && point.slice(0, 2).every(Number.isFinite);
  function adapt(ep) {
    if (typeof window !== 'undefined' && window.SkillCornerReplayCore && typeof window.SkillCornerReplayCore.adaptEpisodeToSkillCorner === 'function') {
      return window.SkillCornerReplayCore.adaptEpisodeToSkillCorner(ep);
    }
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

  let retryAction = null;
  let provenanceRequested = false;

  function setRetry(action) {
    retryAction = action;
    retry.hidden = !action;
  }

  function setTransportReady(ready) {
    transport.forEach((control) => { control.disabled = !ready; });
    mainArea.inert = !ready;
  }

  async function loadProvenance() {
    if (provenanceRequested) return;
    provenanceRequested = true;
    try {
      const response = await fetch('/static/vendor/skillcorner/PROVENANCE.json');
      if (!response.ok) throw new Error(`HTTP ${response.status}`);
      const provenance = await response.json();
      document.getElementById('tempoProvenance').append(' | build ' + provenance.build_sha256.slice(0, 12));
    } catch (error) {
      console.warn('Replay build identifier unavailable:', error.message);
    }
  }

  async function load(id) {
    select.disabled = true;
    setRetry(null);
    viewer.pause();
    setTransportReady(false);
    status.textContent = 'Loading observed tracking…';
    let renderStarted = false;
    try {
      const response = await fetch('/api/episode/' + encodeURIComponent(id), {cache: 'no-store'});
      if (!response.ok) throw new Error('Episode request failed: HTTP ' + response.status);
      const ep = await response.json();
      if (ep.episode_id !== id) throw new Error('The replay does not match the selected episode.');
      const adapted = adapt(ep);
      if (!adapted.frames.length) throw new Error('No observed frames are available for this episode.');
      renderStarted = true;
      viewer.state.playerTeam = new Map();
      viewer.setPendingMatchJson(adapted.match);
      await viewer.finishLoad(adapted.frames);
      const lastPosition = Math.max(0, viewer.state.validIdx.length - 1);
      viewer.state.pos = Math.min(Math.max(0, Math.floor(Number(params.get('frame')) || 0)), lastPosition);
      viewer.state.showTrails = false;
      document.getElementById('toggleTrails').classList.remove('on');
      viewer.renderFrame();
      window.tempoEpisode = ep;
      select.value = id;
      status.textContent = ep.episode_id + ' | observed tracking | no modelled positions';
      const url = new URL(location.href); url.searchParams.set('episode', id); history.replaceState(null, '', url);
      void loadProvenance();
    } catch (error) {
      if (renderStarted) {
        window.tempoEpisode = null;
        viewer.state.validIdx = [];
        mainArea.style.display = 'none';
      }
      const shownId = window.tempoEpisode?.episode_id;
      if (shownId) select.value = shownId;
      const previous = shownId ? ` Showing ${shownId}.` : '';
      status.textContent = `Replay unavailable for ${id}. ${error.message}${previous}`;
      setRetry(() => load(id));
    } finally {
      select.disabled = false;
      setTransportReady(viewer.state.validIdx.length > 0);
    }
  }

  async function loadCatalog() {
    select.disabled = true;
    setRetry(null);
    status.textContent = 'Loading episodes…';
    try {
      const response = await fetch('/api/episodes', {cache: 'no-store'});
      if (!response.ok) throw new Error('Episode catalog unavailable: HTTP ' + response.status);
      const catalog = await response.json();
      if (!Array.isArray(catalog.episodes)) throw new Error('Episode catalog unavailable: invalid response.');
      if (!catalog.episodes.length) {
        status.textContent = 'No episodes are available for replay.';
        select.options[0].textContent = 'No episodes available';
        return;
      }
      select.textContent = '';
      catalog.episodes.forEach((ep) => {
        const option = document.createElement('option');
        option.value = ep.id;
        option.textContent = ep.label;
        select.append(option);
      });
      const requested = params.get('episode');
      const initial = catalog.episodes.find((ep) => ep.id === requested) || catalog.episodes[0];
      select.value = initial.id;
      await load(initial.id);
    } catch (error) {
      status.textContent = error.message;
      setRetry(loadCatalog);
    }
  }

  setTransportReady(false);
  document.getElementById('tempoLayers').addEventListener('click', () => {document.body.classList.toggle('layers'); window.dispatchEvent(new Event('resize'));});
  retry.addEventListener('click', () => retryAction?.());
  select.addEventListener('change', () => { if (!select.disabled && select.value) return load(select.value); });
  await loadCatalog();
})();
