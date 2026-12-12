/* TEMPO V2 Single-Workspace Factual Replay Controller (V2-001D-1).
 * Owns single frame store, single RAF playback loop (active only while playing),
 * bounded chunk requests, keyboard navigation, and accessible DOM inspector sync.
 */
(function () {
  'use strict';

  var geomApi = window.TempoV2PitchGeometry;
  var bufApi = window.TempoV2FrameBuffer;
  var clockApi = window.TempoV2PlaybackClock;
  var rendererApi = window.TempoV2PitchRenderer;
  var eventNavApi = window.TempoV2EventNav;

  var els = {
    matchSelect: document.getElementById('matchSelect'),
    providerCaption: document.getElementById('providerCaption'),
    half1Btn: document.getElementById('half1Btn'),
    half2Btn: document.getElementById('half2Btn'),
    primaryClock: document.getElementById('primaryClock'),
    clockCaption: document.getElementById('clockCaption'),
    statusBanner: document.getElementById('statusBanner'),
    statusBannerText: document.getElementById('statusBannerText'),
    retryBtn: document.getElementById('retryBtn'),
    liveAnnouncer: document.getElementById('liveAnnouncer'),
    orientationPill: document.getElementById('orientationPill'),
    pitchDimsLabel: document.getElementById('pitchDimsLabel'),
    pitchCanvas: document.getElementById('pitchCanvas'),
    scrubBar: document.getElementById('scrubBar'),
    scrubStartLabel: document.getElementById('scrubStartLabel'),
    scrubEndLabel: document.getElementById('scrubEndLabel'),
    prevFrameBtn: document.getElementById('prevFrameBtn'),
    playPauseBtn: document.getElementById('playPauseBtn'),
    nextFrameBtn: document.getElementById('nextFrameBtn'),
    speedSelect: document.getElementById('speedSelect'),
    flipViewBtn: document.getElementById('flipViewBtn'),
    legendHome: document.getElementById('legendHome'),
    legendAway: document.getElementById('legendAway'),
    playerEmptyPrompt: document.getElementById('playerEmptyPrompt'),
    playerFacts: document.getElementById('playerFacts'),
    factPlayerTeam: document.getElementById('factPlayerTeam'),
    factPlayerLabel: document.getElementById('factPlayerLabel'),
    factPlayerPos: document.getElementById('factPlayerPos'),
    factPlayerVel: document.getElementById('factPlayerVel'),
    factPlayerStatus: document.getElementById('factPlayerStatus'),
    playerUnavailableNotice: document.getElementById('playerUnavailableNotice'),
    factBallState: document.getElementById('factBallState'),
    factBallZ: document.getElementById('factBallZ'),
    factBallPlay: document.getElementById('factBallPlay'),
    factObservedCount: document.getElementById('factObservedCount'),
    factDirection: document.getElementById('factDirection'),
    factPitchProv: document.getElementById('factPitchProv'),
    ballUnavailableNotice: document.getElementById('ballUnavailableNotice'),
    frameQualityNotice: document.getElementById('frameQualityNotice'),
    rosterDisclosure: document.getElementById('rosterDisclosure'),
    rosterSummaryCount: document.getElementById('rosterSummaryCount'),
    rosterList: document.getElementById('rosterList'),
    detailProvider: document.getElementById('detailProvider'),
    detailMatchId: document.getElementById('detailMatchId'),
    detailFrameId: document.getElementById('detailFrameId'),
    detailSourceTs: document.getElementById('detailSourceTs'),
    detailVelMethod: document.getElementById('detailVelMethod'),
    detailSelectedEvent: document.getElementById('detailSelectedEvent'),
    detailSnapshotPolicy: document.getElementById('detailSnapshotPolicy'),
    detailQualityFlags: document.getElementById('detailQualityFlags'),
    eventMarkerRail: document.getElementById('eventMarkerRail'),
    eventsDisclosure: document.getElementById('eventsDisclosure'),
    eventsSummaryCount: document.getElementById('eventsSummaryCount'),
    eventSearchInput: document.getElementById('eventSearchInput'),
    eventCategorySelect: document.getElementById('eventCategorySelect'),
    eventsThisHalfBtn: document.getElementById('eventsThisHalfBtn'),
    eventsBothHalvesBtn: document.getElementById('eventsBothHalvesBtn'),
    eventsStatusText: document.getElementById('eventsStatusText'),
    eventsRetryBtn: document.getElementById('eventsRetryBtn'),
    eventsList: document.getElementById('eventsList'),
    moreEventsBtn: document.getElementById('moreEventsBtn'),
  };

  var buffer = bufApi.createFrameBuffer({ chunkSize: 200, maxChunks: 5, fetchImpl: pinnedFetch });
  var eventLoader = eventNavApi.createEventLoader({ pageSize: 200, fetchImpl: pinnedFetch });
  var renderer = rendererApi.createPitchRenderer(els.pitchCanvas, geomApi);

  var state = {
    catalog: [],
    activeMatchId: null,
    matchMeta: null,
    rosterMap: {},
    teamLabels: { home: 'Home team', away: 'Away team' },
    activePeriodNum: 1,
    activePeriodInfo: null,
    currentIndex: 0,
    currentFrame: null,
    selectedPlayerId: null,
    hoveredPlayerId: null,
    flip180: false,
    rosterSignature: '',
    retryAction: null,
    lastEndNoticePeriod: null,
    eventPeriodFilter: 'current',
    eventCategory: 'all',
    eventQuery: '',
    eventVisibleLimit: eventNavApi.DEFAULT_VISIBLE_ROWS,
    selectedEvent: null,
    selectedEventTargetIndex: null,
    navSeq: 0,
    activeNavController: null,
  };

  function abortActiveNavigation() {
    if (state.activeNavController) {
      try { state.activeNavController.abort(); } catch (_e) {}
      state.activeNavController = null;
    }
  }

  function startNavToken() {
    if (analysis) analysis.invalidate();
    abortActiveNavigation();
    state.navSeq += 1;
    var ctrl = typeof AbortController === 'function' ? new AbortController() : null;
    state.activeNavController = ctrl;
    if (analysis) renderCurrentFrame();
    return { seq: state.navSeq, ctrl: ctrl };
  }

  function clearActiveNavController(ctrl) {
    if (ctrl && state.activeNavController === ctrl) {
      state.activeNavController = null;
      if (analysis) analysis.sync();
    }
  }

  var recoveringSnapshot = false;
  var analysis = null;
  var directionStore = null;
  var directionFrameKey = null;
  if (window.TempoV2Direction) {
    var directionStorage;
    try { directionStorage = window.localStorage; } catch (e) { directionStorage = null; }
    directionStore = window.TempoV2Direction.create(directionStorage);
  }
  function displayDirection(frame) { return directionStore ? directionStore.read(frame) : null; }

  async function recoverSnapshot() {
    if (recoveringSnapshot || !state.activeMatchId) return;
    recoveringSnapshot = true;
    clock.pause('paused');
    if (analysis) analysis.invalidate();
    buffer.clearCache(); eventLoader.cancel();
    var mid = state.activeMatchId, index = state.currentIndex;
    try { await loadMatch(mid, index); } finally { recoveringSnapshot = false; if (analysis) analysis.sync(); }
  }
  async function pinnedFetch(path, options) {
    var expected = null;
    var parts = String(path).split('?');
    var matchPath = '/api/v2/matches/' + encodeURIComponent(state.activeMatchId || '') + '/';
    if (state.matchMeta && state.matchMeta.snapshot_protocol === 'v2-003p.1' && parts[0].indexOf(matchPath) === 0 && !String(path).includes('snapshot_id=')) {
      expected = state.matchMeta.snapshot_id;
      if (expected) path += (String(path).includes('?') ? '&' : '?') + 'snapshot_id=' + encodeURIComponent(expected);
    } else if (String(path).includes('snapshot_id=')) {
      expected = new URLSearchParams(parts[1]).get('snapshot_id');
    }
    var response = await fetch(path, options);
    if (response.status === 409 && expected && !(options && options.signal && options.signal.aborted)) {
      // Event unresolved 409 is distinct from snapshot expiration.
      var problem = await response.clone().json();
      if (problem.error && problem.error.code === 'snapshot_expired' && state.matchMeta && expected === state.matchMeta.snapshot_id) setTimeout(recoverSnapshot, 0);
    }
    if (response.ok && expected) {
      var body = await response.clone().json();
      if (body.snapshot_id !== expected) { var error = new Error('Response snapshot mismatch'); error.status=409; throw error; }
    }
    return response;
  }
  var telemetry = {
    totalCanvasRenders: 0,
    playingRenders: 0,
    duplicatePlayingRenders: 0,
    skippedPlayingSteps: 0,
    bufferingPauses: 0,
    lagPauses: 0,
    lastRenderedIndex: null,
    transitions: [],
  };

  function recordRenderTelemetry(frame) {
    if (!frame || typeof frame.index !== 'number') return;
    telemetry.totalCanvasRenders += 1;
    var isPlay = clock.isPlaying();
    if (isPlay) {
      telemetry.playingRenders += 1;
      if (telemetry.lastRenderedIndex !== null) {
        if (frame.index === telemetry.lastRenderedIndex) {
          telemetry.duplicatePlayingRenders += 1;
        } else if (frame.index > telemetry.lastRenderedIndex + 1) {
          telemetry.skippedPlayingSteps += (frame.index - telemetry.lastRenderedIndex - 1);
        }
      }
    }
    if (telemetry.lastRenderedIndex !== frame.index) {
      telemetry.transitions.push({
        index: frame.index,
        period: frame.period,
        ts: frame.source_timestamp_s,
        wallMs: Math.round(performance.now()),
        playing: isPlay,
      });
      if (telemetry.transitions.length > 256) {
        telemetry.transitions.shift();
      }
      telemetry.lastRenderedIndex = frame.index;
    }
  }

  window.__tempoV2Telemetry = function () {
    return {
      totalCanvasRenders: telemetry.totalCanvasRenders,
      playingRenders: telemetry.playingRenders,
      duplicatePlayingRenders: telemetry.duplicatePlayingRenders,
      skippedPlayingSteps: telemetry.skippedPlayingSteps,
      bufferingPauses: telemetry.bufferingPauses,
      lagPauses: telemetry.lagPauses,
      lastRenderedIndex: telemetry.lastRenderedIndex,
      clockStats: clock.getStats(),
      transitions: telemetry.transitions.slice(),
      bufferStats: buffer.stats(),
      eventStats: eventLoader.cacheStats(),
    };
  };

  function announceRestrained(msg) {
    if (!els.liveAnnouncer || !msg) return;
    els.liveAnnouncer.textContent = '';
    setTimeout(function () {
      if (els.liveAnnouncer) els.liveAnnouncer.textContent = msg;
    }, 20);
  }

  function showBanner(kind, message, retryFn) {
    els.statusBanner.className = 'status-banner is-' + (kind || 'info');
    els.statusBannerText.textContent = message;
    state.retryAction = typeof retryFn === 'function' ? retryFn : null;
    els.retryBtn.hidden = !state.retryAction;
    els.statusBanner.hidden = false;
  }

  function hideBanner() {
    els.statusBanner.hidden = true;
    els.statusBannerText.textContent = '';
    state.retryAction = null;
    els.retryBtn.hidden = true;
  }

  function formatDuration(sec, includeCentis) {
    if (typeof sec !== 'number' || !Number.isFinite(sec) || sec < 0) {
      return includeCentis ? '--:--.--' : '--:--';
    }
    var totalCentis = Math.round(sec * 100);
    var mins = Math.floor(totalCentis / 6000);
    var secs = Math.floor((totalCentis % 6000) / 100);
    var centis = totalCentis % 100;
    var base = String(mins).padStart(2, '0') + ':' + String(secs).padStart(2, '0');
    return includeCentis ? (base + '.' + String(centis).padStart(2, '0')) : base;
  }

  function parseTeamLabels(displayName) {
    if (typeof displayName === 'string' && displayName.indexOf(' vs ') !== -1) {
      var parts = displayName.split(' vs ');
      if (parts.length === 2 && parts[0].trim() && parts[1].trim()) {
        return { home: parts[0].trim(), away: parts[1].trim() };
      }
    }
    return { home: 'Home team', away: 'Away team' };
  }

  function providerFriendlyName(provider) {
    if (provider === 'idsse') return 'DFL / IDSSE optical tracking';
    if (provider === 'metrica') return 'Metrica open tracking';
    return 'Optical tracking';
  }

  function halfDisplayName(periodNum) {
    if (periodNum === 1) return 'First half';
    if (periodNum === 2) return 'Second half';
    return 'Period ' + periodNum;
  }

  function updateControlsEnabled(enabled) {
    els.prevFrameBtn.disabled = !enabled;
    els.playPauseBtn.disabled = !enabled;
    els.nextFrameBtn.disabled = !enabled;
    els.scrubBar.disabled = !enabled;
    els.speedSelect.disabled = !enabled;
    els.flipViewBtn.disabled = !enabled;

    var hasP1 = Boolean(state.matchMeta && state.matchMeta.periods && state.matchMeta.periods.some(function (p) { return p.period === 1; }));
    var hasP2 = Boolean(state.matchMeta && state.matchMeta.periods && state.matchMeta.periods.some(function (p) { return p.period === 2; }));
    els.half1Btn.disabled = !enabled || !hasP1;
    els.half2Btn.disabled = !enabled || !hasP2;
  }

  function formatSnapshotPolicyText(meta) {
    var base = 'Playing loaded match data. Changes to source files require reloading the match.';
    if (!meta || !meta.snapshot_id) return base;
    var shortId = String(meta.snapshot_id).slice(0, 12);
    var when = meta.loaded_at_utc ? (' · verified on load ' + meta.loaded_at_utc) : '';
    return base + ' (Snapshot ' + shortId + when + ')';
  }

  function formatDirectionText(frame) {
    if (!frame || !frame.attacking_direction || typeof frame.attacking_direction !== 'object') {
      return 'Attacking direction: unknown';
    }
    var vals = Object.keys(frame.attacking_direction).map(function (k) { return frame.attacking_direction[k]; });
    var known = vals.some(function (v) { return v && v !== 'unknown'; });
    if (!known) return 'Attacking direction: unknown';
    return 'Attacking direction: ' + Object.keys(frame.attacking_direction).map(function (k) {
      return k + ' ' + frame.attacking_direction[k];
    }).join(', ');
  }

  function updateOrientationUi(frame) {
    var d = displayDirection(frame);
    var known = d && d.home;
    var baseText = known ? 'Home attacks ' + (window.TempoV2Direction.screenRight(d.home,state.flip180) ? 'right' : 'left') + ' on screen (user confirmed)' : 'Attacking direction unknown';
    els.factDirection.textContent = known ? 'User confirmed: home toward ' + (d.home === 'max' ? 'x = pitch length' : 'x = 0') + '; away opposite.' : formatDirectionText(frame);
    els.orientationPill.textContent = baseText + (state.flip180 ? ' / view flipped' : '');
    if(state.flip180) els.orientationPill.classList.add('is-flipped'); else els.orientationPill.classList.remove('is-flipped');
    els.flipViewBtn.setAttribute('aria-pressed',String(state.flip180));
    var home = document.getElementById('directionHome'), view = document.getElementById('directionView');
    if (home && d) {
      home.value = d.home || 'unknown'; view.value = state.flip180 && d.mode === 'recorded' ? 'flipped' : d.mode;
      view.options[1].disabled = !known;
      document.getElementById('directionEvidence').textContent = d.evidence;
    }
  }

  function updateInspectorDom(frame) {
    var meta = state.matchMeta;
    if (!frame) {
      els.primaryClock.textContent = '--:--.--';
      els.clockCaption.textContent = state.activeMatchId ? 'Paused' : 'Unavailable';
      els.factBallState.textContent = 'Not available';
      els.factBallZ.textContent = 'Not available';
      els.factBallPlay.textContent = 'Not available';
      els.factObservedCount.textContent = 'Not available';
      els.ballUnavailableNotice.hidden = true;
      els.frameQualityNotice.hidden = true;
      els.playerEmptyPrompt.hidden = false;
      els.playerFacts.hidden = true;
      els.playerUnavailableNotice.hidden = true;
      els.factPlayerTeam.textContent = 'Not available';
      els.factPlayerLabel.textContent = 'Not available';
      els.factPlayerPos.textContent = 'Not available';
      els.factPlayerVel.textContent = 'Not available';
      els.factPlayerStatus.textContent = 'Not available';
      els.detailProvider.textContent = 'Not available';
      els.detailMatchId.textContent = 'Not available';
      els.detailFrameId.textContent = 'Not available';
      els.detailSourceTs.textContent = 'Not available';
      els.detailVelMethod.textContent = 'Not available';
      els.detailQualityFlags.textContent = 'Not available';
      if (els.detailSnapshotPolicy) {
        els.detailSnapshotPolicy.textContent = formatSnapshotPolicyText(null);
      }
      updateOrientationUi(null);
      syncRosterList(null);
      return;
    }

    var pName = halfDisplayName(frame.period);
    var statusWord = clock.isPlaying() ? 'Playing' : 'Paused';
    els.primaryClock.textContent = formatDuration(frame.period_elapsed_s, true);
    els.clockCaption.textContent = pName + ' · ' + statusWord + ' · Source clock: ' + frame.source_timestamp_s.toFixed(2) + ' s';

    // Update scrubber slider without touching listeners
    if (state.activePeriodInfo) {
      var rel = frame.index - state.activePeriodInfo.first_index;
      els.scrubBar.value = String(rel);
      els.scrubBar.setAttribute('aria-valuetext', pName + ', ' + formatDuration(frame.period_elapsed_s, true));
    }

    // Ball facts
    var ball = frame.ball || {};
    if (ball.observed === true && geomApi.isFinitePair(ball.xy_m)) {
      els.factBallState.textContent = ball.xy_m[0].toFixed(2) + ' m, ' + ball.xy_m[1].toFixed(2) + ' m';
      els.ballUnavailableNotice.hidden = true;
    } else {
      els.factBallState.textContent = 'Not available';
      els.ballUnavailableNotice.hidden = false;
    }

    var caps = (meta && meta.capabilities) || {};
    if (caps.ball_z_m === false) {
      els.factBallZ.textContent = 'Not supplied by this feed';
    } else if (typeof ball.z_m === 'number' && Number.isFinite(ball.z_m)) {
      els.factBallZ.textContent = ball.z_m.toFixed(2) + ' m';
    } else {
      els.factBallZ.textContent = 'Not available';
    }

    var q = frame.quality_flags || {};
    if (caps.ball_in_play === false) {
      els.factBallPlay.textContent = 'Not supplied by this feed';
    } else if (q.ball_in_play === true) {
      els.factBallPlay.textContent = 'In play';
    } else if (q.ball_in_play === false) {
      els.factBallPlay.textContent = 'Play stopped';
    } else {
      els.factBallPlay.textContent = 'Not available';
    }

    els.factObservedCount.textContent = String(frame.observed_player_count) + ' observed';

    // Frame-level quality warning
    var warnParts = [];
    if (q.missing_team_rows) {
      if (q.missing_team_rows.home) warnParts.push(state.teamLabels.home + ' tracking row missing');
      if (q.missing_team_rows.away) warnParts.push(state.teamLabels.away + ' tracking row missing');
    }
    if (q.ball_conflict) warnParts.push('conflicting ball sources');
    if (warnParts.length > 0) {
      els.frameQualityNotice.textContent = 'Frame notice: ' + warnParts.join('; ') + '.';
      els.frameQualityNotice.hidden = false;
    } else {
      els.frameQualityNotice.hidden = true;
    }

    // Selected player inspection
    var selId = state.selectedPlayerId;
    var pMap = frame.players || {};
    if (!selId || !pMap[selId]) {
      els.playerEmptyPrompt.hidden = false;
      els.playerFacts.hidden = true;
      els.playerUnavailableNotice.hidden = true;
      els.factPlayerTeam.textContent = 'Not available';
      els.factPlayerLabel.textContent = 'Not available';
      els.factPlayerPos.textContent = 'Not available';
      els.factPlayerVel.textContent = 'Not available';
      els.factPlayerStatus.textContent = 'Not available';
    } else {
      els.playerEmptyPrompt.hidden = true;
      els.playerFacts.hidden = false;
      var p = pMap[selId];
      var rMeta = state.rosterMap[selId];
      var tName = p.team_id === 'home' ? state.teamLabels.home : state.teamLabels.away;
      var shirtTxt = p.shirt_number ? ('#' + p.shirt_number) : 'No number';
      if (rMeta && rMeta.source_label && rMeta.source_label !== ('Player' + p.shirt_number)) {
        shirtTxt += ' (' + rMeta.source_label + ')';
      }
      els.factPlayerTeam.textContent = tName;
      els.factPlayerLabel.textContent = shirtTxt;

      if (p.observed === true && geomApi.isFinitePair(p.xy_m)) {
        els.factPlayerPos.textContent = p.xy_m[0].toFixed(2) + ' m, ' + p.xy_m[1].toFixed(2) + ' m';
        els.factPlayerStatus.textContent = 'Observed';
        els.playerUnavailableNotice.hidden = true;
      } else {
        els.factPlayerPos.textContent = 'Not available';
        els.factPlayerStatus.textContent = 'Position unavailable in this frame';
        els.playerUnavailableNotice.hidden = false;
      }

      if (Array.isArray(p.velocity_mps) && p.velocity_mps.length >= 2 && Number.isFinite(p.velocity_mps[0]) && Number.isFinite(p.velocity_mps[1])) {
        var speedMps = Math.hypot(p.velocity_mps[0], p.velocity_mps[1]);
        els.factPlayerVel.textContent = speedMps.toFixed(2) + ' m/s (estimated from previous frames)';
      } else {
        els.factPlayerVel.textContent = 'Not available';
      }
    }

    // Technical disclosure (rendered via textContent only)
    els.detailProvider.textContent = providerFriendlyName(frame.provider);
    els.detailMatchId.textContent = frame.match_id || 'Not available';
    els.detailFrameId.textContent = String(frame.source_frame_id) + ' (canonical #' + frame.index + ')';
    els.detailSourceTs.textContent = frame.source_timestamp_s.toFixed(2) + ' s (' + frame.period_elapsed_s.toFixed(2) + ' s in half)';
    els.detailVelMethod.textContent = (frame.provenance && frame.provenance.velocity_method) || 'Not available';
    if (els.detailSnapshotPolicy) {
      els.detailSnapshotPolicy.textContent = formatSnapshotPolicyText(meta);
    }
    els.detailQualityFlags.textContent = JSON.stringify(q);

    updateOrientationUi(frame);
    syncRosterList(frame);
  }

  function syncCommittedUiFromState() {
    var meta = state.matchMeta;
    var fr = state.currentFrame;
    var pInfo = state.activePeriodInfo;
    if (!fr || !meta || !pInfo || !state.activeMatchId) {
      if (els.matchSelect && state.catalog && state.catalog.length > 0 && state.activeMatchId) {
        els.matchSelect.value = state.activeMatchId;
      }
      els.half1Btn.setAttribute('aria-pressed', 'false');
      els.half2Btn.setAttribute('aria-pressed', 'false');
      els.scrubBar.min = '0';
      els.scrubBar.max = '0';
      els.scrubBar.value = '0';
      els.scrubStartLabel.textContent = '00:00';
      els.scrubEndLabel.textContent = '00:00';
      els.providerCaption.textContent = '';
      els.pitchDimsLabel.textContent = 'Pitch dimensions: unavailable';
      els.factPitchProv.textContent = 'Not available';
      updateControlsEnabled(false);
      updateSelectedEventDetail();
      renderCurrentFrame();
      updateInspectorDom(null);
      renderTimelineMarkers();
      renderEventsList();
      return;
    }

    if (els.matchSelect) {
      els.matchSelect.value = state.activeMatchId;
    }
    els.legendHome.textContent = state.teamLabels.home + ' (circle)';
    els.legendAway.textContent = state.teamLabels.away + ' (square)';
    els.providerCaption.textContent = (meta.competition ? (meta.competition + ' · ') : '') + providerFriendlyName(meta.provider);

    var dims = meta.pitch_dimensions_m || [105.0, 68.0];
    var pStatus = meta.pitch_provenance && meta.pitch_provenance.status;
    var provLabel = pStatus === 'provider_documented'
      ? ('Documented pitch: ' + dims[0] + ' m × ' + dims[1] + ' m')
      : ('Assumed standard pitch: ' + dims[0] + ' m × ' + dims[1] + ' m (unverified)');
    els.pitchDimsLabel.textContent = provLabel;
    els.factPitchProv.textContent = provLabel;

    els.half1Btn.setAttribute('aria-pressed', String(state.activePeriodNum === 1));
    els.half2Btn.setAttribute('aria-pressed', String(state.activePeriodNum === 2));

    var maxOffset = Math.max(0, pInfo.last_index - pInfo.first_index);
    els.scrubBar.min = '0';
    els.scrubBar.max = String(maxOffset);
    els.scrubBar.value = String(Math.max(0, Math.min(maxOffset, fr.index - pInfo.first_index)));
    els.scrubStartLabel.textContent = formatDuration(0, false);
    els.scrubEndLabel.textContent = formatDuration(pInfo.observed_span_s, false);

    updateControlsEnabled(true);
    updateSelectedEventDetail();
    renderCurrentFrame();
    renderTimelineMarkers();
    renderEventsList();
  }

  function syncRosterList(frame) {
    var playersObj = (frame && frame.players) || {};
    var observedIds = Object.keys(playersObj).filter(function (pid) {
      return playersObj[pid] && playersObj[pid].observed === true;
    });
    observedIds.sort(function (a, b) {
      var pa = playersObj[a], pb = playersObj[b];
      if (pa.team_id !== pb.team_id) return pa.team_id === 'home' ? -1 : 1;
      var na = Number(pa.shirt_number) || 999;
      var nb = Number(pb.shirt_number) || 999;
      if (na !== nb) return na - nb;
      return a.localeCompare(b);
    });

    els.rosterSummaryCount.textContent = String(observedIds.length);
    var sig = observedIds.join('|');
    if (sig !== state.rosterSignature) {
      state.rosterSignature = sig;
      var frag = document.createDocumentFragment();
      for (var i = 0; i < observedIds.length; i++) {
        (function (pid) {
          var p = playersObj[pid];
          var btn = document.createElement('button');
          btn.type = 'button';
          btn.className = 'roster-btn';
          btn.dataset.playerId = pid;
          btn.setAttribute('aria-pressed', String(pid === state.selectedPlayerId));

          var sw = document.createElement('span');
          sw.className = p.team_id === 'home' ? 'swatch-home' : 'swatch-away';
          sw.setAttribute('aria-hidden', 'true');

          var txt = document.createElement('span');
          var tShort = p.team_id === 'home' ? state.teamLabels.home : state.teamLabels.away;
          txt.textContent = tShort + (p.shirt_number ? ' #' + p.shirt_number : '');

          btn.appendChild(sw);
          btn.appendChild(txt);
          btn.addEventListener('click', function () {
            selectPlayer(pid, true);
          });
          frag.appendChild(btn);
        })(observedIds[i]);
      }
      els.rosterList.textContent = '';
      els.rosterList.appendChild(frag);
    } else {
      // Just sync pressed state without rebuilding nodes during 25Hz playback
      var buttons = els.rosterList.querySelectorAll('button.roster-btn');
      for (var k = 0; k < buttons.length; k++) {
        var b = buttons[k];
        b.setAttribute('aria-pressed', String(b.dataset.playerId === state.selectedPlayerId));
      }
    }
  }

  function renderCurrentFrame() {
    var direction = displayDirection(state.currentFrame);
    if (direction) {
      var directionKey = JSON.stringify([direction.match_id,direction.snapshot_id,direction.period]);
      if (directionKey !== directionFrameKey) { state.flip180=false; directionFrameKey=directionKey; }
    }
    if (direction && direction.home && direction.mode === 'home_right') state.flip180 = direction.home === 'min';
    if (analysis) analysis.sync();
    if (!state.currentFrame) {
      renderer.render(null, {
        pitchDims: state.matchMeta ? state.matchMeta.pitch_dimensions_m : [105.0, 68.0],
        flip180: state.flip180,
      });
      return;
    }
    renderer.render(state.currentFrame, {
      flip180: state.flip180,
      analysis: analysis && analysis.result(),
      direction: direction,
      selectedPlayerId: state.selectedPlayerId,
      hoveredPlayerId: state.hoveredPlayerId,
      rosterMap: state.rosterMap,
      homeLabel: state.teamLabels.home,
      awayLabel: state.teamLabels.away,
    });
    recordRenderTelemetry(state.currentFrame);
    updateInspectorDom(state.currentFrame);
  }

  function updateSelectedEventDetail() {
    if (!els.detailSelectedEvent) return;
    var ev = state.selectedEvent;
    if (!ev) {
      els.detailSelectedEvent.textContent = 'None selected';
      return;
    }
    var parts = [
      'ID ' + ev.event_id,
      'raw type ' + ev.event_type,
      'anchor ' + ev.anchor_status,
    ];
    if (typeof ev.time_delta_s === 'number' && Number.isFinite(ev.time_delta_s)) {
      parts.push('delta ' + ev.time_delta_s.toFixed(3) + ' s');
    }
    if (typeof ev.target_index === 'number') {
      parts.push('frame #' + ev.target_source_frame_id + ' (canonical #' + ev.target_index + ')');
    }
    els.detailSelectedEvent.textContent = parts.join(' · ');
  }

  function clearEventSelectionIfMoved(targetIdx, periodNum) {
    if (!state.selectedEvent) return;
    if (state.selectedEvent.period !== periodNum || state.selectedEventTargetIndex !== targetIdx) {
      state.selectedEvent = null;
      state.selectedEventTargetIndex = null;
      updateSelectedEventDetail();
      renderTimelineMarkers();
      renderEventsList();
    }
  }

  function getFilteredEvents() {
    return eventNavApi.filterEvents(
      eventLoader.getEvents(),
      {
        periodFilter: state.eventPeriodFilter,
        activePeriod: state.activePeriodNum,
        category: state.eventCategory,
        query: state.eventQuery,
      },
      state.teamLabels
    );
  }

  function populateEventCategoryOptions() {
    if (!els.eventCategorySelect) return;
    var prevVal = state.eventCategory;
    var cats = eventNavApi.collectCategories(eventLoader.getEvents());
    els.eventCategorySelect.textContent = '';
    var allOpt = document.createElement('option');
    allOpt.value = 'all';
    allOpt.textContent = 'All events';
    els.eventCategorySelect.appendChild(allOpt);
    for (var i = 0; i < cats.length; i++) {
      var opt = document.createElement('option');
      opt.value = cats[i].key;
      opt.textContent = cats[i].label + ' (' + cats[i].count + ')';
      els.eventCategorySelect.appendChild(opt);
    }
    var hasPrev = prevVal === 'all' || cats.some(function (c) { return c.key === prevVal; });
    state.eventCategory = hasPrev ? prevVal : 'all';
    els.eventCategorySelect.value = state.eventCategory;
  }

  function renderTimelineMarkers() {
    if (!els.eventMarkerRail) return;
    els.eventMarkerRail.textContent = '';
    if (!state.activePeriodInfo) return;
    var filtered = getFilteredEvents();
    var selId = state.selectedEvent ? state.selectedEvent.event_id : null;
    var clusters = eventNavApi.clusterTimelineMarkers(
      filtered,
      state.activePeriodInfo,
      eventNavApi.DEFAULT_TIMELINE_BINS,
      selId
    );
    var frag = document.createDocumentFragment();
    for (var i = 0; i < clusters.length; i++) {
      var cl = clusters[i];
      var tick = document.createElement('span');
      if (cl.hasSelected && typeof cl.selectedPct === 'number') {
        tick.className = 'event-tick is-selected';
        tick.style.left = cl.selectedPct + '%';
      } else {
        tick.className = 'event-tick' + (cl.count >= 5 ? ' is-dense' : '');
        tick.style.left = cl.pct + '%';
      }
      frag.appendChild(tick);
    }
    els.eventMarkerRail.appendChild(frag);
  }

  function renderEventsList() {
    if (!els.eventsList) return;
    var stats = eventLoader.cacheStats();
    var allCount = eventLoader.getEvents().length;
    if (stats.loading && allCount === 0) {
      els.eventsSummaryCount.textContent = 'loading...';
      els.eventsStatusText.textContent = 'Loading match events...';
      els.eventsRetryBtn.hidden = true;
      els.moreEventsBtn.hidden = true;
      els.eventsList.textContent = '';
      return;
    }
    if (stats.error) {
      els.eventsSummaryCount.textContent = 'unavailable';
      els.eventsStatusText.textContent = stats.error;
      els.eventsRetryBtn.hidden = false;
      els.moreEventsBtn.hidden = true;
      els.eventsList.textContent = '';
      return;
    }
    els.eventsRetryBtn.hidden = true;
    els.eventsSummaryCount.textContent = String(allCount);

    var filtered = getFilteredEvents();
    var visible = filtered.slice(0, state.eventVisibleLimit);
    var scopeLabel = state.eventPeriodFilter === 'current'
      ? (' in ' + halfDisplayName(state.activePeriodNum))
      : ' across both halves';

    if (allCount === 0) {
      els.eventsStatusText.textContent = 'No event records are listed for this match.';
    } else if (filtered.length === 0) {
      els.eventsStatusText.textContent = 'No events match your current search or filter' + scopeLabel + '.';
    } else {
      els.eventsStatusText.textContent = 'Showing ' + visible.length + ' of ' + filtered.length + ' matching events' + scopeLabel + '.';
    }

    var frag = document.createDocumentFragment();
    for (var i = 0; i < visible.length; i++) {
      (function (ev) {
        var li = document.createElement('li');
        var isSelected = Boolean(state.selectedEvent && state.selectedEvent.event_id === ev.event_id);
        li.className = 'event-row' + (isSelected ? ' is-selected' : '') + (ev.jump_allowed ? '' : ' is-unavailable');

        var mainDiv = document.createElement('div');
        mainDiv.className = 'event-row-main';

        var titleSpan = document.createElement('span');
        titleSpan.className = 'event-row-title';
        var desc = eventNavApi.describeEventType(ev.event_type);
        var titleBits = [desc.label];
        if (ev.team_id === 'home' || ev.team_id === 'away') {
          var tLabel = ev.team_id === 'home' ? state.teamLabels.home : state.teamLabels.away;
          if (ev.actor_shirt_number) tLabel += ' #' + ev.actor_shirt_number;
          titleBits.push(tLabel);
        } else if (ev.actor_shirt_number) {
          titleBits.push('Player #' + ev.actor_shirt_number);
        }
        titleSpan.textContent = titleBits.join(' — ');

        var subSpan = document.createElement('span');
        subSpan.className = 'event-row-sub';
        var halfTxt = eventNavApi.formatHalfWord(ev.period);
        var timeTxt = typeof ev.target_period_elapsed_s === 'number'
          ? (eventNavApi.formatHalfClock(ev.target_period_elapsed_s) + ' in half')
          : (typeof ev.source_timestamp_s === 'number' ? ('Source clock ' + ev.source_timestamp_s.toFixed(2) + ' s') : 'Time unavailable');
        subSpan.textContent = halfTxt + ' · ' + timeTxt;

        mainDiv.appendChild(titleSpan);
        mainDiv.appendChild(subSpan);
        li.appendChild(mainDiv);

        if (ev.jump_allowed) {
          var btn = document.createElement('button');
          btn.type = 'button';
          btn.className = 'btn';
          btn.dataset.eventId = ev.event_id;
          btn.textContent = isSelected ? 'Viewing event' : 'Go to event';
          btn.addEventListener('click', function () {
            jumpToSelectedEvent(ev);
          });
          li.appendChild(btn);
        } else {
          var note = document.createElement('span');
          note.className = 'event-unavailable-note';
          note.textContent = eventNavApi.unavailableReason(ev);
          li.appendChild(note);
        }
        frag.appendChild(li);
      })(visible[i]);
    }
    els.eventsList.textContent = '';
    els.eventsList.appendChild(frag);

    if (filtered.length > visible.length) {
      els.moreEventsBtn.hidden = false;
      els.moreEventsBtn.textContent = 'More events (' + (filtered.length - visible.length) + ' more)';
    } else {
      els.moreEventsBtn.hidden = true;
    }
  }

  async function loadEventsForActiveMatch(matchId) {
    if (!matchId || state.activeMatchId !== matchId) return;
    renderEventsList();
    renderTimelineMarkers();
    try {
      await eventLoader.loadAll(matchId, function () {
        if (state.activeMatchId !== matchId) return;
        populateEventCategoryOptions();
        renderTimelineMarkers();
        renderEventsList();
      });
    } catch (err) {
      if (err && err.name === 'AbortError') return;
      if (state.activeMatchId !== matchId) return;
      renderEventsList();
    }
  }

  async function jumpToSelectedEvent(ev) {
    if (!ev || !ev.event_id || !state.activeMatchId || !state.matchMeta) {
      return { ok: false, status: 'error' };
    }
    clock.pause('paused');
    var tok = startNavToken();
    var mySeq = tok.seq;
    var reqMatch = state.activeMatchId;
    var reqMeta = state.matchMeta;
    showBanner('info', 'Opening selected event...');

    try {
      var payload = await buffer.fetchJsonWithSignal(
        '/api/v2/matches/' + encodeURIComponent(reqMatch) +
        '/events/' + encodeURIComponent(ev.event_id) + '/jump',
        tok.ctrl ? tok.ctrl.signal : null
      );
      if (mySeq !== state.navSeq) return { ok: false, status: 'stale' };

      if (!payload || payload.jump_allowed !== true || !payload.frame || !payload.event) {
        syncCommittedUiFromState();
        showBanner('error', 'Could not jump to that event. Your current frame was kept.', function () {
          jumpToSelectedEvent(ev);
        });
        return { ok: false, status: 'error' };
      }

      var rEv = payload.event;
      var rFrame = payload.frame;
      if (
        rFrame.match_id !== reqMatch ||
        rEv.target_index === null ||
        rFrame.index !== rEv.target_index ||
        rFrame.period !== rEv.period ||
        rFrame.source_frame_id !== rEv.target_source_frame_id
      ) {
        syncCommittedUiFromState();
        showBanner('error', 'Event response did not match the selected frame. Your current frame was kept.');
        return { ok: false, status: 'error' };
      }

      var pInfo = reqMeta.periods && reqMeta.periods.find(function (p) { return p.period === rFrame.period; });
      if (!pInfo) {
        syncCommittedUiFromState();
        showBanner('error', 'The half for that event was not found.');
        return { ok: false, status: 'error' };
      }

      var staged = await buffer.stageFrame(reqMatch, pInfo, rEv.target_index, tok.ctrl ? tok.ctrl.signal : null);
      if (mySeq !== state.navSeq) return { ok: false, status: 'stale' };

      var stagedFrame = staged && staged.frame;
      if (!stagedFrame || stagedFrame.index !== rEv.target_index || stagedFrame.period !== rEv.period || stagedFrame.source_frame_id !== rEv.target_source_frame_id) {
        syncCommittedUiFromState();
        showBanner('error', 'Loaded frame did not match target event key. Your current frame was kept.');
        return { ok: false, status: 'error' };
      }

      // Atomic commit of period, frame, buffer chunk, and event selection
      state.activePeriodNum = rEv.period;
      state.activePeriodInfo = pInfo;
      var commitFrame = buffer.commitFrameResult(reqMatch, rEv.period, staged);
      state.currentIndex = commitFrame.index;
      state.currentFrame = commitFrame;
      state.selectedEvent = rEv;
      state.selectedEventTargetIndex = commitFrame.index;

      hideBanner();
      syncCommittedUiFromState();
      buffer.maybePrefetchNext(reqMatch, pInfo, commitFrame.index);

      var canvasRect = els.pitchCanvas.getBoundingClientRect();
      if (canvasRect.top < 0 || canvasRect.bottom > window.innerHeight) {
        var reduceMotion = window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches;
        els.pitchCanvas.scrollIntoView({ block: 'nearest', behavior: reduceMotion ? 'auto' : 'smooth' });
      }

      var evDesc = eventNavApi.describeEventType(rEv.event_type).label;
      announceRestrained('Jumped to ' + evDesc + ' in ' + halfDisplayName(commitFrame.period));
      return { ok: true, status: 'ok', frame: commitFrame, event: rEv };
    } catch (err) {
      if (err && err.name === 'AbortError') return { ok: false, status: 'stale' };
      if (mySeq !== state.navSeq) return { ok: false, status: 'stale' };
      syncCommittedUiFromState();
      if (err && err.status === 409) {
        showBanner('warning', eventNavApi.unavailableReason((err.payload && err.payload.event) || ev) + '. Your current frame was kept.');
        return { ok: false, status: 'rejected_409', error: err };
      }
      showBanner('error', (err && err.message) || 'Could not open that event. Your current frame was kept.', function () {
        jumpToSelectedEvent(ev);
      });
      return { ok: false, status: 'error', error: err };
    } finally {
      clearActiveNavController(tok.ctrl);
    }
  }

  function selectPlayer(pid, announce) {
    state.selectedPlayerId = pid;
    renderCurrentFrame();
    if (announce && pid && state.currentFrame && state.currentFrame.players && state.currentFrame.players[pid]) {
      var p = state.currentFrame.players[pid];
      var tName = p.team_id === 'home' ? state.teamLabels.home : state.teamLabels.away;
      announceRestrained('Selected ' + tName + (p.shirt_number ? ' number ' + p.shirt_number : ''));
    }
  }

  var clock = clockApi.createPlaybackClock({
    getCurrentIndex: function () { return state.currentIndex; },
    getPeriodInfo: function () { return state.activePeriodInfo; },
    getFrame: function (idx) { return buffer.getCachedFrame(idx, state.activePeriodNum); },
    onAdvance: function (nextIdx) {
      state.currentIndex = nextIdx;
      var fr = buffer.getCachedFrame(nextIdx, state.activePeriodNum);
      if (fr) {
        state.currentFrame = fr;
        clearEventSelectionIfMoved(nextIdx, state.activePeriodNum);
        renderCurrentFrame();
        if (state.activeMatchId && state.activePeriodInfo) {
          buffer.maybePrefetchNext(state.activeMatchId, state.activePeriodInfo, nextIdx);
        }
      }
    },
    onStateChange: function (isPlayingNow, reason) {
      if (analysis) analysis.sync();
      els.playPauseBtn.textContent = isPlayingNow ? 'Pause' : 'Play';
      if (state.currentFrame) {
        updateInspectorDom(state.currentFrame);
      }
      if (!isPlayingNow && reason === 'period_end' && state.activePeriodInfo) {
        var halfWord = halfDisplayName(state.activePeriodNum);
        var msg = state.activePeriodNum === 1
          ? 'Reached end of First half. Select Second half at the top to continue.'
          : 'Reached end of ' + halfWord + '.';
        showBanner('info', msg);
        announceRestrained(msg);
      } else if (!isPlayingNow && reason === 'buffering' && state.activeMatchId && state.activePeriodInfo) {
        telemetry.bufferingPauses += 1;
        var targetIdx = state.currentIndex + 1;
        var myBufSeq = state.navSeq;
        var resumeMatch = state.activeMatchId;
        var resumePeriod = state.activePeriodNum;
        showBanner('info', 'Loading next frames...');
        goToFrame(targetIdx, { pauseFirst: false, expectedNavSeq: myBufSeq }).then(function (res) {
          if (res && res.ok && myBufSeq === state.navSeq - 1 && state.activeMatchId === resumeMatch && state.activePeriodNum === resumePeriod) {
            hideBanner();
            clock.play();
          }
        });
      } else if (!isPlayingNow && reason === 'lag_behind') {
        telemetry.lagPauses = (telemetry.lagPauses || 0) + 1;
        showBanner('warning', 'Playback paused because your device fell behind live speed. Press Play or lower speed to continue.');
        announceRestrained('Playback paused due to device speed');
      } else if (isPlayingNow) {
        if (els.statusBanner && els.statusBanner.classList.contains('is-info')) {
          hideBanner();
        }
        announceRestrained('Playback started');
      } else if (reason === 'paused') {
        announceRestrained('Playback paused');
      }
    },
  });

  async function goToFrame(targetIndex, pauseOrOpts) {
    if (!state.activeMatchId || !state.activePeriodInfo) {
      return { ok: false, status: 'error' };
    }
    var pauseFirst = typeof pauseOrOpts === 'boolean' ? pauseOrOpts : !(pauseOrOpts && pauseOrOpts.pauseFirst === false);
    var expectedNavSeq = (pauseOrOpts && typeof pauseOrOpts === 'object' && typeof pauseOrOpts.expectedNavSeq === 'number')
      ? pauseOrOpts.expectedNavSeq
      : null;

    if (pauseFirst) {
      clock.pause('paused');
    } else if (expectedNavSeq !== null && expectedNavSeq !== state.navSeq) {
      return { ok: false, status: 'stale' };
    }

    var tok = startNavToken();
    var mySeq = tok.seq;
    var reqMatch = state.activeMatchId;
    var reqPeriod = state.activePeriodNum;
    var pInfo = state.activePeriodInfo;
    var clamped = Math.max(pInfo.first_index, Math.min(pInfo.last_index, Math.round(targetIndex)));

    var cached = buffer.getCachedFrame(clamped, reqPeriod);
    if (cached && cached.period === reqPeriod && cached.index === clamped && (!cached.match_id || cached.match_id === reqMatch)) {
      if (mySeq !== state.navSeq) return { ok: false, status: 'stale' };
      clearActiveNavController(tok.ctrl);
      state.currentIndex = clamped;
      state.currentFrame = cached;
      clearEventSelectionIfMoved(clamped, reqPeriod);
      if (els.statusBanner && !els.statusBanner.hidden && els.statusBanner.classList.contains('is-info')) {
        hideBanner();
      }
      syncCommittedUiFromState();
      buffer.maybePrefetchNext(reqMatch, pInfo, clamped);
      return { ok: true, status: 'ok', frame: cached };
    }

    showBanner('info', 'Loading frames...');
    try {
      var staged = await buffer.stageFrame(reqMatch, pInfo, clamped, tok.ctrl ? tok.ctrl.signal : null);
      if (mySeq !== state.navSeq) return { ok: false, status: 'stale' };

      var commitFrame = buffer.commitFrameResult(reqMatch, reqPeriod, staged);
      if (!commitFrame || commitFrame.index !== clamped || commitFrame.period !== reqPeriod) {
        syncCommittedUiFromState();
        showBanner('error', 'Loaded frame did not match the requested position.', function () {
          goToFrame(clamped, false);
        });
        return { ok: false, status: 'error' };
      }

      state.currentIndex = commitFrame.index;
      state.currentFrame = commitFrame;
      clearEventSelectionIfMoved(commitFrame.index, reqPeriod);
      hideBanner();
      syncCommittedUiFromState();
      buffer.maybePrefetchNext(reqMatch, pInfo, commitFrame.index);
      return { ok: true, status: 'ok', frame: commitFrame };
    } catch (err) {
      if (err && err.name === 'AbortError') return { ok: false, status: 'stale' };
      if (mySeq !== state.navSeq) return { ok: false, status: 'stale' };
      syncCommittedUiFromState();
      showBanner('error', (err && err.message) || 'Unable to load frames.', function () {
        goToFrame(clamped, false);
      });
      return { ok: false, status: 'error', error: err };
    } finally {
      clearActiveNavController(tok.ctrl);
    }
  }

  async function selectHalf(periodNum, initialIndexOverride) {
    if (!state.activeMatchId || !state.matchMeta || !Array.isArray(state.matchMeta.periods)) {
      return { ok: false, status: 'error' };
    }
    var pInfo = state.matchMeta.periods.find(function (p) { return p.period === periodNum; });
    if (!pInfo) return { ok: false, status: 'error' };

    clock.pause('paused');
    var tok = startNavToken();
    var mySeq = tok.seq;
    var reqMatch = state.activeMatchId;
    var targetIdx = pInfo.first_index;
    if (typeof initialIndexOverride === 'number' && initialIndexOverride >= pInfo.first_index && initialIndexOverride <= pInfo.last_index) {
      targetIdx = initialIndexOverride;
    }

    showBanner('info', 'Loading frames...');
    try {
      var staged = await buffer.stageFrame(reqMatch, pInfo, targetIdx, tok.ctrl ? tok.ctrl.signal : null);
      if (mySeq !== state.navSeq) return { ok: false, status: 'stale' };

      var stagedFrame = staged && staged.frame;
      if (!stagedFrame || stagedFrame.period !== pInfo.period || stagedFrame.index !== targetIdx || (stagedFrame.match_id && stagedFrame.match_id !== reqMatch)) {
        syncCommittedUiFromState();
        showBanner('error', 'Loaded half data did not match the requested half.', function () {
          selectHalf(periodNum, initialIndexOverride);
        });
        return { ok: false, status: 'error' };
      }

      // Atomic commit after target half frame succeeded & validated
      state.activePeriodNum = pInfo.period;
      state.activePeriodInfo = pInfo;
      state.eventVisibleLimit = eventNavApi.DEFAULT_VISIBLE_ROWS;
      state.selectedEvent = null;
      state.selectedEventTargetIndex = null;
      var commitFrame = buffer.commitFrameResult(reqMatch, pInfo.period, staged);
      state.currentIndex = commitFrame.index;
      state.currentFrame = commitFrame;

      hideBanner();
      syncCommittedUiFromState();
      buffer.maybePrefetchNext(reqMatch, pInfo, commitFrame.index);
      announceRestrained(halfDisplayName(pInfo.period) + ' loaded');
      return { ok: true, status: 'ok', frame: commitFrame };
    } catch (err) {
      if (err && err.name === 'AbortError') return { ok: false, status: 'stale' };
      if (mySeq !== state.navSeq) return { ok: false, status: 'stale' };
      syncCommittedUiFromState();
      showBanner('error', (err && err.message) || 'Unable to load frames for that half.', function () {
        selectHalf(periodNum, initialIndexOverride);
      });
      return { ok: false, status: 'error', error: err };
    } finally {
      clearActiveNavController(tok.ctrl);
    }
  }

  async function loadMatch(matchId, requestedFrameIdx) {
    if (!matchId) return { ok: false, status: 'error' };
    clock.pause('paused');
    var tok = startNavToken();
    var mySeq = tok.seq;
    var signal = tok.ctrl ? tok.ctrl.signal : null;

    var catItem = state.catalog.find(function (m) { return m.match_id === matchId; });
    var loadNotice = (catItem && catItem.availability === 'not_loaded')
      ? 'Preparing match tracking files for first viewing. This may take a moment...'
      : 'Loading match metadata...';
    showBanner('info', loadNotice);
    if (!state.currentFrame) {
      els.clockCaption.textContent = 'Loading match...';
    }

    try {
      var meta = await buffer.fetchJsonWithSignal('/api/v2/matches/' + encodeURIComponent(matchId), signal);
      if (mySeq !== state.navSeq) return { ok: false, status: 'stale' };

      if (!meta || meta.match_id !== matchId || !Array.isArray(meta.periods) || meta.periods.length === 0) {
        throw new Error('Match metadata was incomplete or invalid.');
      }

      var defaultPeriodInfo = meta.periods[0];
      var targetIdx = defaultPeriodInfo.first_index;
      if (typeof requestedFrameIdx === 'number' && Number.isFinite(requestedFrameIdx)) {
        var foundP = meta.periods.find(function (pr) {
          return requestedFrameIdx >= pr.first_index && requestedFrameIdx <= pr.last_index;
        });
        if (foundP) {
          defaultPeriodInfo = foundP;
          targetIdx = requestedFrameIdx;
        }
      }

      var staged = await buffer.stageFrame(matchId, defaultPeriodInfo, targetIdx, signal, meta.snapshot_protocol === 'v2-003p.1' ? meta.snapshot_id : undefined);
      if (mySeq !== state.navSeq) return { ok: false, status: 'stale' };

      var stagedFrame = staged && staged.frame;
      if (!stagedFrame || stagedFrame.period !== defaultPeriodInfo.period || stagedFrame.index !== targetIdx || (stagedFrame.match_id && stagedFrame.match_id !== matchId)) {
        throw new Error('Initial match frame did not match metadata.');
      }

      // Atomic commit of match metadata, initial half, buffer, and controls
      state.activeMatchId = matchId;
      state.matchMeta = meta;
      state.teamLabels = parseTeamLabels(meta.display_name);
      state.rosterMap = {};
      if (Array.isArray(meta.roster)) {
        meta.roster.forEach(function (r) { state.rosterMap[r.player_id] = r; });
      }
      state.selectedPlayerId = null;
      state.hoveredPlayerId = null;
      state.rosterSignature = '';
      state.selectedEvent = null;
      state.selectedEventTargetIndex = null;
      state.eventCategory = 'all';
      state.eventQuery = '';
      state.eventVisibleLimit = eventNavApi.DEFAULT_VISIBLE_ROWS;
      if (els.eventSearchInput) els.eventSearchInput.value = '';
      if (els.eventCategorySelect) els.eventCategorySelect.value = 'all';

      state.activePeriodNum = defaultPeriodInfo.period;
      state.activePeriodInfo = defaultPeriodInfo;
      var commitFrame = buffer.commitFrameResult(matchId, defaultPeriodInfo.period, staged);
      state.currentIndex = commitFrame.index;
      state.currentFrame = commitFrame;

      eventLoader.resetForMatch(matchId);
      hideBanner();
      syncCommittedUiFromState();
      buffer.maybePrefetchNext(matchId, defaultPeriodInfo, commitFrame.index);
      announceRestrained('Loaded ' + meta.display_name);
      loadEventsForActiveMatch(matchId);
      return { ok: true, status: 'ok', frame: commitFrame, meta: meta };
    } catch (err) {
      if (err && err.name === 'AbortError') return { ok: false, status: 'stale' };
      if (mySeq !== state.navSeq) return { ok: false, status: 'stale' };
      syncCommittedUiFromState();
      showBanner('error', (err && err.message) || 'Could not load this match.', function () {
        loadMatch(matchId, requestedFrameIdx);
      });
      return { ok: false, status: 'error', error: err };
    } finally {
      clearActiveNavController(tok.ctrl);
    }
  }

  async function initCatalog() {
    var params = new URLSearchParams(window.location.search);
    var reqMatch = params.get('match');
    var reqFrame = params.has('frame') ? Number(params.get('frame')) : null;
    var tok = startNavToken();
    var mySeq = tok.seq;

    showBanner('info', 'Loading match catalog...');
    try {
      var payload = await buffer.fetchJsonWithSignal('/api/v2/matches', tok.ctrl ? tok.ctrl.signal : null);
      if (mySeq !== state.navSeq) return { ok: false, status: 'stale' };
      var matches = Array.isArray(payload.matches) ? payload.matches : [];
      state.catalog = matches;
      els.matchSelect.textContent = '';

      if (matches.length === 0) {
        var emptyOpt = document.createElement('option');
        emptyOpt.value = '';
        emptyOpt.textContent = 'No matches available';
        els.matchSelect.appendChild(emptyOpt);
        els.matchSelect.disabled = true;
        syncCommittedUiFromState();
        showBanner('warning', 'No local match files were found in the catalog.', initCatalog);
        return { ok: false, status: 'error' };
      }

      matches.forEach(function (m) {
        var opt = document.createElement('option');
        opt.value = m.match_id;
        var label = m.display_name || m.match_id;
        var metaBits = [];
        if (m.match_date) metaBits.push(m.match_date);
        metaBits.push(m.provider === 'idsse' ? 'DFL/IDSSE' : 'Metrica');
        opt.textContent = label + ' (' + metaBits.join(' · ') + ')';
        els.matchSelect.appendChild(opt);
      });

      var initialId = matches.some(function (m) { return m.match_id === reqMatch; })
        ? reqMatch
        : matches[0].match_id;
      els.matchSelect.value = initialId;
      clearActiveNavController(tok.ctrl);
      return await loadMatch(initialId, reqFrame);
    } catch (err) {
      if (err && err.name === 'AbortError') return { ok: false, status: 'stale' };
      if (mySeq !== state.navSeq) return { ok: false, status: 'stale' };
      syncCommittedUiFromState();
      showBanner('error', (err && err.message) || 'Unable to reach the local match server.', initCatalog);
      return { ok: false, status: 'error', error: err };
    } finally {
      clearActiveNavController(tok.ctrl);
    }
  }

  /* Event Bindings */
  els.retryBtn.addEventListener('click', function () {
    if (typeof state.retryAction === 'function') state.retryAction();
  });

  els.matchSelect.addEventListener('change', function () {
    loadMatch(els.matchSelect.value, null);
  });

  els.half1Btn.addEventListener('click', function () {
    if (state.activePeriodNum !== 1) selectHalf(1);
  });

  els.half2Btn.addEventListener('click', function () {
    if (state.activePeriodNum !== 2) selectHalf(2);
  });

  els.playPauseBtn.addEventListener('click', function () {
    if (clock.isPlaying()) clock.pause('paused');
    else clock.play();
  });

  els.prevFrameBtn.addEventListener('click', function () {
    goToFrame(state.currentIndex - 1, true);
  });

  els.nextFrameBtn.addEventListener('click', function () {
    goToFrame(state.currentIndex + 1, true);
  });

  els.speedSelect.addEventListener('change', function () {
    clock.setSpeed(els.speedSelect.value);
  });

  els.flipViewBtn.addEventListener('click', function () {
    if (directionStore) directionStore.view(state.currentFrame, "recorded");
    state.flip180 = !state.flip180;
    renderCurrentFrame();
    announceRestrained(state.flip180 ? 'View flipped 180 degrees, display only' : 'View restored to source orientation');
  });

  els.scrubBar.addEventListener('input', function () {
    if (!state.activePeriodInfo) return;
    var offset = Number(els.scrubBar.value) || 0;
    goToFrame(state.activePeriodInfo.first_index + offset, true);
  });

  if (els.eventSearchInput) {
    els.eventSearchInput.addEventListener('input', function () {
      state.eventQuery = els.eventSearchInput.value || '';
      state.eventVisibleLimit = eventNavApi.DEFAULT_VISIBLE_ROWS;
      renderTimelineMarkers();
      renderEventsList();
    });
  }

  if (els.eventCategorySelect) {
    els.eventCategorySelect.addEventListener('change', function () {
      state.eventCategory = els.eventCategorySelect.value || 'all';
      state.eventVisibleLimit = eventNavApi.DEFAULT_VISIBLE_ROWS;
      renderTimelineMarkers();
      renderEventsList();
    });
  }

  if (els.eventsThisHalfBtn) {
    els.eventsThisHalfBtn.addEventListener('click', function () {
      state.eventPeriodFilter = 'current';
      state.eventVisibleLimit = eventNavApi.DEFAULT_VISIBLE_ROWS;
      els.eventsThisHalfBtn.setAttribute('aria-pressed', 'true');
      els.eventsBothHalvesBtn.setAttribute('aria-pressed', 'false');
      renderTimelineMarkers();
      renderEventsList();
    });
  }

  if (els.eventsBothHalvesBtn) {
    els.eventsBothHalvesBtn.addEventListener('click', function () {
      state.eventPeriodFilter = 'all';
      state.eventVisibleLimit = eventNavApi.DEFAULT_VISIBLE_ROWS;
      els.eventsThisHalfBtn.setAttribute('aria-pressed', 'false');
      els.eventsBothHalvesBtn.setAttribute('aria-pressed', 'true');
      renderTimelineMarkers();
      renderEventsList();
    });
  }

  if (els.moreEventsBtn) {
    els.moreEventsBtn.addEventListener('click', function () {
      state.eventVisibleLimit += eventNavApi.DEFAULT_VISIBLE_ROWS;
      renderEventsList();
    });
  }

  if (els.eventsRetryBtn) {
    els.eventsRetryBtn.addEventListener('click', function () {
      if (state.activeMatchId) loadEventsForActiveMatch(state.activeMatchId);
    });
  }

  els.pitchCanvas.addEventListener('click', function (e) {
    if (!state.currentFrame || !state.currentFrame.players) return;
    var tr = renderer.getLastTransform();
    if (!tr) return;
    var rect = els.pitchCanvas.getBoundingClientRect();
    var sx = rect.width > 0 ? (tr.W / rect.width) : 1;
    var sy = rect.height > 0 ? (tr.H / rect.height) : 1;
    var cx = (e.clientX - rect.left) * sx;
    var cy = (e.clientY - rect.top) * sy;
    var hitId = geomApi.findPlayerAtPoint(state.currentFrame.players, cx, cy, tr, 44);
    selectPlayer(hitId, Boolean(hitId));
  });

  els.pitchCanvas.addEventListener('mousemove', function (e) {
    if (!state.currentFrame || !state.currentFrame.players) return;
    var tr = renderer.getLastTransform();
    if (!tr) return;
    var rect = els.pitchCanvas.getBoundingClientRect();
    var sx = rect.width > 0 ? (tr.W / rect.width) : 1;
    var sy = rect.height > 0 ? (tr.H / rect.height) : 1;
    var cx = (e.clientX - rect.left) * sx;
    var cy = (e.clientY - rect.top) * sy;
    var hitId = geomApi.findPlayerAtPoint(state.currentFrame.players, cx, cy, tr, 44);
    if (hitId !== state.hoveredPlayerId) {
      state.hoveredPlayerId = hitId;
      els.pitchCanvas.style.cursor = hitId ? 'pointer' : 'default';
      if (!clock.isPlaying()) renderCurrentFrame();
    }
  });

  els.pitchCanvas.addEventListener('mouseleave', function () {
    if (state.hoveredPlayerId !== null) {
      state.hoveredPlayerId = null;
      els.pitchCanvas.style.cursor = 'default';
      if (!clock.isPlaying()) renderCurrentFrame();
    }
  });

  function onGlobalKeyDown(e) {
    var active = document.activeElement;
    var tag = active ? String(active.tagName).toUpperCase() : '';
    var isNativeInteractive = (tag === 'SELECT' || tag === 'TEXTAREA' || (tag === 'INPUT' && active !== els.scrubBar));
    if (isNativeInteractive) return;

    if (e.code === 'Space') {
      // Do not hijack Space when focused on a different button or summary disclosure
      if (active && (tag === 'BUTTON' || tag === 'SUMMARY' || tag === 'A') && active !== els.playPauseBtn) {
        return;
      }
      e.preventDefault();
      if (els.playPauseBtn.disabled) return;
      if (clock.isPlaying()) clock.pause('paused');
      else clock.play();
    } else if (e.code === 'ArrowLeft') {
      e.preventDefault();
      if (!els.prevFrameBtn.disabled) goToFrame(state.currentIndex - 1, true);
    } else if (e.code === 'ArrowRight') {
      e.preventDefault();
      if (!els.nextFrameBtn.disabled) goToFrame(state.currentIndex + 1, true);
    } else if (e.code === 'Home') {
      if (state.activePeriodInfo && active !== els.scrubBar) {
        e.preventDefault();
        goToFrame(state.activePeriodInfo.first_index, true);
      }
    } else if (e.code === 'End') {
      if (state.activePeriodInfo && active !== els.scrubBar) {
        e.preventDefault();
        goToFrame(state.activePeriodInfo.last_index, true);
      }
    }
  }

  var resizeRaf = null;
  function onResize() {
    if (resizeRaf !== null) cancelAnimationFrame(resizeRaf);
    resizeRaf = requestAnimationFrame(function () {
      resizeRaf = null;
      if (!clock.isPlaying()) renderCurrentFrame();
    });
  }

  var resizeObserver = null;
  var canvasContainerEl = document.getElementById('canvasContainer');
  if (typeof ResizeObserver === 'function' && canvasContainerEl) {
    resizeObserver = new ResizeObserver(function () { onResize(); });
    resizeObserver.observe(canvasContainerEl);
  }

  function onVisibilityChange() {
    if (document.visibilityState === 'hidden' && clock.isPlaying()) {
      clock.pause('paused');
    }
  }

  function onTeardown() {
    clock.destroy();
    buffer.clearCache();
    eventLoader.cancel();
    if (resizeRaf !== null) {
      cancelAnimationFrame(resizeRaf);
      resizeRaf = null;
    }
    if (resizeObserver) {
      resizeObserver.disconnect();
      resizeObserver = null;
    }
    abortActiveNavigation();
    window.removeEventListener('resize', onResize);
    document.removeEventListener('keydown', onGlobalKeyDown);
    document.removeEventListener('visibilitychange', onVisibilityChange);
  }

  if (window.TempoV2Analysis && document.getElementById('analysisSelect')) {
    analysis = window.TempoV2Analysis.createUI({document: document,
      context: function () { return {frame:state.currentFrame,player_id:state.selectedPlayerId,playing:clock.isPlaying(),busy:!!state.activeNavController || recoveringSnapshot}; },
      selectPlayer: function (id) { selectPlayer(id, false); },
      redraw: function () { renderCurrentFrame(); }, onConflict: recoverSnapshot});
  }
  if (directionStore && document.getElementById('directionHome')) {
    document.getElementById('directionHome').addEventListener('change', function(e) { directionStore.confirm(state.currentFrame,e.target.value); state.flip180=false; renderCurrentFrame(); });
    document.getElementById('directionView').addEventListener('change', function(e) { directionStore.view(state.currentFrame,e.target.value); state.flip180=e.target.value==='flipped'; renderCurrentFrame(); });
    document.getElementById('directionReset').addEventListener('click', function() { directionStore.confirm(state.currentFrame,'unknown'); state.flip180=false; renderCurrentFrame(); });
  }
  document.addEventListener('keydown', onGlobalKeyDown);
  document.addEventListener('visibilitychange', onVisibilityChange);
  window.addEventListener('resize', onResize);
  window.addEventListener('pagehide', onTeardown);

  window.TempoV2App = {
    loadMatch: loadMatch,
    selectHalf: selectHalf,
    goToFrame: goToFrame,
    jumpToSelectedEvent: jumpToSelectedEvent,
    initCatalog: initCatalog,
    getCommittedState: function () {
      return {
        activeMatchId: state.activeMatchId,
        activePeriodNum: state.activePeriodNum,
        currentIndex: state.currentIndex,
        currentFrame: state.currentFrame,
        selectedEvent: state.selectedEvent,
        selectedPlayerId: state.selectedPlayerId,
        playing: clock.isPlaying(),
        navSeq: state.navSeq,
        bufferStats: buffer.stats(),
        eventStats: eventLoader.cacheStats(),
      };
    },
  };

  if (window.__tempoV2AutoInit !== false) {
    initCatalog();
  }
})();
