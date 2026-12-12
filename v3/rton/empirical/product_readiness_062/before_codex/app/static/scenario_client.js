/**
 * TEMPO Phase 06 Unified Scenario Client Helpers.
 * Works cleanly in both Browser (<script src="/static/scenario_client.js">) and Node.js tests.
 */
(function (root, factory) {
  if (typeof module === 'object' && module.exports) {
    module.exports = factory();
  } else {
    root.TempoScenarioClient = factory();
  }
}(typeof globalThis !== 'undefined' ? globalThis : this, function () {
  'use strict';

  const STORAGE_KEY = 'tempo_active_scenario_v6';
  const MAX_HORIZON_FRAMES = 600; // ScenarioRequest.horizon_frames API limit.
  const MODE_LABELS = new Map([
    ['observed', 'Observed No-Op Replay'],
    ['fixed_context_illustrative', 'Fixed-Context Illustrative (Physically Unconstrained)'],
    ['physics_constrained_v1', 'Physics-Constrained Simulation (Other Players Unreactive)'],
    ['reactive_multi_agent_v1', 'Reactive Multi-Agent Simulation (Uncalibrated Policy)'],
  ]);

  function resolveDefendingPlayerId(epData, rosterIdx) {
    if (!epData || typeof rosterIdx !== 'number' || rosterIdx < 0) return null;
    const attIsHome = (epData.attacking_team || 'Home').toLowerCase() === 'home';
    const defIds = attIsHome ? (epData.away_player_ids || []) : (epData.home_player_ids || []);
    return rosterIdx < defIds.length ? defIds[rosterIdx] : null;
  }

  function resolveHorizonFrames(opts, fps, remainingFrames) {
    if (opts.horizonFrames !== undefined) return opts.horizonFrames;
    if (opts.horizonS === undefined) return remainingFrames;
    if (!Number.isFinite(opts.horizonS) || opts.horizonS < 0.5 || opts.horizonS > 15) {
      throw new Error('Choose a horizon between 0.5 and 15 seconds.');
    }
    if (!Number.isFinite(fps) || fps <= 0) {
      throw new Error('The episode frame rate is unavailable.');
    }
    return Math.max(1, Math.min(MAX_HORIZON_FRAMES, remainingFrames, Math.round(opts.horizonS * fps)));
  }

  function buildScenarioRequestPayload(opts) {
    const ep = opts && opts.episodeData;
    if (!ep || !ep.episode_id) {
      throw new Error('episodeData with episode_id is required.');
    }
    const total = ep.total_frames || (ep.source_frame_ids ? ep.source_frame_ids.length : 1);
    const fIdx = Math.max(0, Math.min(total - 1, opts.frameIdx !== undefined ? opts.frameIdx : (ep.domino_frame_idx || 0)));
    const sFid = Array.isArray(ep.source_frame_ids) && fIdx < ep.source_frame_ids.length ? ep.source_frame_ids[fIdx] : undefined;
    const rIdx = opts.playerRosterIdx !== undefined ? opts.playerRosterIdx : ep.causal_defender_idx;
    const playerId = opts.playerId || resolveDefendingPlayerId(ep, rIdx);
    if (!playerId) {
      throw new Error('Unable to resolve canonical defending player_id for scenario.');
    }
    const actionType = opts.actionType || 'fixed_context_target_position';
    const horizonFrames = resolveHorizonFrames(opts, ep.fps, Math.max(1, total - fIdx));

    const intervention = {
      player_id: playerId,
      action_type: actionType,
      coordinate_frame: opts.coordinateFrame || 'normalized_attack_ltr'
    };
    if (
      actionType === 'fixed_context_target_position' ||
      actionType === 'physics_target_position' ||
      actionType === 'reactive_target_position'
    ) {
      if (!Array.isArray(opts.targetXY) || opts.targetXY.length < 2 || !Number.isFinite(opts.targetXY[0]) || !Number.isFinite(opts.targetXY[1])) {
        throw new Error(`Finite targetXY [x, y] required for ${actionType}.`);
      }
      intervention.target_xy_m = [Number(opts.targetXY[0]), Number(opts.targetXY[1])];
    }

    const payload = {
      schema_version: '6.0.0',
      episode_id: ep.episode_id,
      match_id: ep.match_id || null,
      period: ep.period || 1,
      intervention_frame_idx: fIdx,
      intervention_source_frame_id: sFid,
      horizon_frames: horizonFrames,
      feature_mode: opts.featureMode || ep.feature_mode || 'retrospective_centered',
      seed: opts.seed || 0,
      intervention: intervention
    };
    if (opts.reactivePolicy) {
      payload.reactive_policy = opts.reactivePolicy;
    }
    if (typeof opts.sensitivitySamples === 'number' && opts.sensitivitySamples > 0) {
      payload.sensitivity_samples = opts.sensitivitySamples;
    }
    return payload;
  }

  function saveActiveScenarioState(storage, scenarioResult) {
    if (!storage || !scenarioResult || !scenarioResult.scenario_id) return false;
    const payload = {
      scenario_id: scenarioResult.scenario_id,
      episode_id: scenarioResult.episode_id,
      match_id: scenarioResult.match_id,
      intervention_frame_idx: scenarioResult.intervention_frame_idx,
      player_id: scenarioResult.player_id,
      action_type: scenarioResult.action_type,
      horizon_frames: scenarioResult.horizon_frames,
      target_xy_normalized_m: scenarioResult.target_xy_normalized_m
    };
    storage.setItem(STORAGE_KEY, JSON.stringify(payload));
    return true;
  }

  function loadActiveScenarioState(storage, expectedEpisodeId) {
    if (!storage) return null;
    try {
      const raw = storage.getItem(STORAGE_KEY);
      if (!raw) return null;
      const parsed = JSON.parse(raw);
      if (!parsed || !parsed.scenario_id) return null;
      if (expectedEpisodeId && parsed.episode_id !== expectedEpisodeId) return null;
      return parsed;
    } catch (_e) {
      return null;
    }
  }

  function clearActiveScenarioState(storage) {
    if (storage) storage.removeItem(STORAGE_KEY);
  }

  function buildMatchCenterUrl(scenarioResult) {
    if (!scenarioResult || !scenarioResult.episode_id) return '/matches';
    const params = new URLSearchParams();
    params.set('episode', scenarioResult.episode_id);
    if (scenarioResult.scenario_id) params.set('scenario_id', scenarioResult.scenario_id);
    if (typeof scenarioResult.intervention_frame_idx === 'number') {
      params.set('frame', String(scenarioResult.intervention_frame_idx));
    }
    params.set('compare', '1');
    return '/matches?' + params.toString();
  }

  function buildSportscodeUrl(episodeId, scenarioId) {
    const base = '/api/export/sportscode/' + encodeURIComponent(episodeId);
    if (!scenarioId) return base;
    return base + '?scenario_id=' + encodeURIComponent(scenarioId);
  }

  function formatScenarioModeLabel(realismLabel) {
    return MODE_LABELS.get(realismLabel) || 'Scenario Mode Unavailable';
  }

  function formatScenarioStatusText(res) {
    if (!res) return 'Unavailable';
    const modeLabel = formatScenarioModeLabel(res.realism_label);
    const dPpcf = Number.isFinite(res.shot_zone_delta_ppcf)
      ? (res.shot_zone_delta_ppcf >= 0 ? '+' : '') + res.shot_zone_delta_ppcf.toFixed(4)
      : 'Unavailable';
    const dDanger = Number.isFinite(res.danger_space_delta_m2)
      ? (res.danger_space_delta_m2 >= 0 ? '+' : '') + res.danger_space_delta_m2.toFixed(1) + ' m2'
      : 'Unavailable';
    return `${modeLabel} · Shot-Zone ΔPPCF ${dPpcf} · Danger Δ ${dDanger}`;
  }

  return {
    STORAGE_KEY,
    resolveDefendingPlayerId,
    buildScenarioRequestPayload,
    saveActiveScenarioState,
    loadActiveScenarioState,
    clearActiveScenarioState,
    buildMatchCenterUrl,
    buildSportscodeUrl,
    formatScenarioModeLabel,
    formatScenarioStatusText
  };
}));
