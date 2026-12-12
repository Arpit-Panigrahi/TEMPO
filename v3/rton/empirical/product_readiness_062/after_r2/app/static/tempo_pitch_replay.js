/**
 * TEMPO Machine Football — Unified Tactical Pitch Replay Engine
 *
 * Uses SkillCornerReplayCore for approved SkillCorner-style pitch geometry,
 * turf stripes, Voronoi space-control, filled player discs, and crisp match ball,
 * combined with sub-frame linear interpolation between adjacent valid samples,
 * strict missing-gap safety, tactical/scenario overlays, and interactive inspection.
 */

(function (root, factory) {
  if (typeof define === 'function' && define.amd) {
    define(['./vendor/d3_soccer_pitch', './skillcorner_replay_core'], factory);
  } else if (typeof module === 'object' && module.exports) {
    var d3Pitch = null;
    var scCore = null;
    try { d3Pitch = require('./vendor/d3_soccer_pitch'); } catch (_e) {}
    try { scCore = require('./skillcorner_replay_core'); } catch (_e) {}
    module.exports = factory(d3Pitch, scCore);
  } else {
    root.TempoPitchReplay = factory(root.D3SoccerPitch, root.SkillCornerReplayCore);
  }
}(typeof self !== 'undefined' ? self : this, function (D3SoccerPitch, SkillCornerReplayCore) {
  'use strict';

  function isFiniteCoord(pt) {
    return Array.isArray(pt) && pt.length >= 2 && Number.isFinite(pt[0]) && Number.isFinite(pt[1]);
  }

  function isValidPoint(pt, validFlag) {
    if (validFlag === false) return false;
    return isFiniteCoord(pt);
  }

  function lerp(a, b, t) {
    return a + (b - a) * t;
  }

  function TempoPitchReplay(options) {
    var opts = options || {};
    this.canvas = opts.canvas || null;
    this.ctx = this.canvas ? this.canvas.getContext('2d') : null;
    this.data = opts.data || null;

    this.pitchDims = {
      length: (opts.pitchDims && opts.pitchDims.length) || 105.0,
      width: (opts.pitchDims && opts.pitchDims.width) || 68.0
    };

    this.isPlaying = false;
    this.currentFrame = typeof opts.initialFrame === 'number' ? opts.initialFrame : 0;
    this.playSpeed = typeof opts.initialSpeed === 'number' ? opts.initialSpeed : 1.0;
    this.fps = (opts.data && opts.data.fps) || 25;
    this.animId = null;
    this.lastTick = 0;
    this.mode = opts.mode || 'full';
    this.loopBounds = { start: 0, end: 0 };

    this.layers = Object.assign({
      lines: true,
      turfStripes: true,
      control: false,
      voronoi: false,
      tactical: true,
      gapCorridor: true,
      offsideLine: true,
      trails: true,
      ballTrail: true,
      labels: true,
      players: true,
      ball: true,
      inspector: true,
      zone14: false
    }, opts.layers || {});

    this.selectedPlayer = null;
    this.hoveredPlayer = null;
    this.dragTarget = null;
    this.dragCausalOnly = Boolean(opts.dragCausalOnly);
    this.customPositions = {};
    this.customDefenderPos = null;
    this.counterfactualMode = Boolean(opts.counterfactualMode);
    this.activeScenario = null;

    this.pcSurfaceCache = {};
    this._pitchCache = null;
    this._pitchCacheKey = '';

    this.onFrameChange = typeof opts.onFrameChange === 'function' ? opts.onFrameChange : null;
    this.onPlayerSelect = typeof opts.onPlayerSelect === 'function' ? opts.onPlayerSelect : null;
    this.onDefenderDrag = typeof opts.onDefenderDrag === 'function' ? opts.onDefenderDrag : null;
    this.onPlaybackStateChange = typeof opts.onPlaybackStateChange === 'function' ? opts.onPlaybackStateChange : null;

    this._handlePointerDown = this._onPointerDown.bind(this);
    this._handlePointerMove = this._onPointerMove.bind(this);
    this._handlePointerUp = this._onPointerUp.bind(this);
    this._handleKeyDown = this._onKeyDown.bind(this);

    if (this.canvas) {
      this.initEvents();
      this.resize();
    }
    if (this.data) {
      this.setData(this.data);
    }
  }

  TempoPitchReplay.prototype.usesSkillCornerCore = function () {
    return Boolean(SkillCornerReplayCore);
  };

  TempoPitchReplay.prototype._deriveFps = function (data) {
    if (!data) return 25;
    if (typeof data.fps === 'number' && Number.isFinite(data.fps) && data.fps > 0) return data.fps;
    if (SkillCornerReplayCore && Array.isArray(data.times_sec) && data.times_sec.length >= 2) {
      var frames = data.times_sec.map(function (t) { return { t: t }; });
      return SkillCornerReplayCore.computeFpsFromFrames(frames, 25);
    }
    return 25;
  };

  TempoPitchReplay.prototype.setData = function (data) {
    this.pause();
    this.data = data;
    this.selectedPlayer = null;
    this.hoveredPlayer = null;
    this.dragTarget = null;
    this.customPositions = {};
    this.customDefenderPos = null;
    this.activeScenario = null;
    this.pcSurfaceCache = {};
    this._pitchCache = null;
    this._pitchCacheKey = '';

    if (data) {
      if (data.pitch_dims && typeof data.pitch_dims.length === 'number') {
        this.pitchDims.length = data.pitch_dims.length;
        this.pitchDims.width = data.pitch_dims.width || 68.0;
      }
      this.fps = this._deriveFps(data);
      var totalFrames = this.getTotalFrames();
      this.loopBounds.start = data.domino_frame_idx ?? 0;
      this.loopBounds.end = data.threat_frame_idx ?? Math.max(0, totalFrames - 1);
      if (this.currentFrame >= totalFrames) {
        this.currentFrame = 0;
      }
    }
    this.render();
    this._notifyFrameChange(false);
  };

  TempoPitchReplay.prototype.getTotalFrames = function () {
    if (!this.data) return 0;
    if (typeof this.data.total_frames === 'number') return this.data.total_frames;
    if (Array.isArray(this.data.times_sec)) return this.data.times_sec.length;
    if (Array.isArray(this.data.home_coords)) return this.data.home_coords.length;
    if (Array.isArray(this.data.def_tracking)) return this.data.def_tracking.length;
    return 0;
  };

  TempoPitchReplay.prototype.getBounds = function () {
    var L = this.pitchDims.length;
    var W_m = this.pitchDims.width;
    var W = this.canvas ? Math.max(300, this.canvas.clientWidth || this.canvas.width || 720) : 720;
    var H = W / (L / W_m);
    if (SkillCornerReplayCore) {
      return SkillCornerReplayCore.getNormalizedBounds(W, H, L, W_m, 0.06);
    }
    var padX = W * 0.045;
    var padY = H * 0.075;
    var fw = W - 2 * padX;
    var fh = H - 2 * padY;
    return {
      L: L, W_m: W_m, W: W, H: H, padX: padX, padY: padY, fw: fw, fh: fh,
      scale: fw / L,
      toX: function (x) { return padX + (x / L) * fw; },
      toY: function (y) { return padY + ((W_m - y) / W_m) * fh; },
      fromX: function (px) { return Math.max(0, Math.min(L, ((px - padX) / fw) * L)); },
      fromY: function (py) { return Math.max(0, Math.min(W_m, W_m - ((py - padY) / fh) * W_m)); }
    };
  };

  TempoPitchReplay.prototype.resize = function () {
    if (!this.canvas || !this.ctx) return;
    var bounds = this.getBounds();
    var dpr = Math.min((typeof window !== 'undefined' && window.devicePixelRatio) || 1, 2);
    this.canvas.width = Math.round(bounds.W * dpr);
    this.canvas.height = Math.round(bounds.H * dpr);
    this.canvas.style.height = bounds.H + 'px';
    this.ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    this._pitchCache = null;
    this._pitchCacheKey = '';
    this.render();
  };

  TempoPitchReplay.prototype.getInterpolatedContext = function (frameFloat, isContinuousPlayback) {
    if (!this.data) return null;
    var ep = this.data;
    var totalFrames = this.getTotalFrames();
    if (totalFrames <= 0) return null;

    var clampedF = Math.max(0, Math.min(totalFrames - 1, frameFloat));
    var f0 = Math.floor(clampedF);
    var f1 = Math.min(totalFrames - 1, f0 + 1);
    var alpha = (isContinuousPlayback && f1 > f0) ? (clampedF - f0) : 0.0;

    var attIsHome = (ep.attacking_team || 'Home').toLowerCase() === 'home';
    var hasActiveScn = Boolean(this.counterfactualMode && this.activeScenario && this.activeScenario.episode_id === ep.episode_id);
    var scnAtt = hasActiveScn && Array.isArray(this.activeScenario.modified_att_coords) ? this.activeScenario.modified_att_coords : null;
    var scnDef = hasActiveScn && Array.isArray(this.activeScenario.modified_def_coords) ? this.activeScenario.modified_def_coords : null;

    var baseAttFrames = attIsHome ? (ep.home_coords || ep.att_tracking) : (ep.away_coords || ep.att_tracking);
    var baseDefFrames = attIsHome ? (ep.away_coords || ep.def_tracking) : (ep.home_coords || ep.def_tracking);
    var attValidFrames = attIsHome ? ep.home_xy_valid : ep.away_xy_valid;
    var defValidFrames = attIsHome ? ep.away_xy_valid : ep.home_xy_valid;

    var attFrames = scnAtt || baseAttFrames;
    var defFrames = baseDefFrames;

    var attCoords0 = (attFrames && attFrames[f0]) || [];
    var attCoords1 = (attFrames && attFrames[f1]) || [];
    var defCoords0 = (defFrames && defFrames[f0]) || [];
    var defCoords1 = (defFrames && defFrames[f1]) || [];

    var attValid0 = (!scnAtt && attValidFrames && attValidFrames[f0]) || null;
    var attValid1 = (!scnAtt && attValidFrames && attValidFrames[f1]) || null;
    var defValid0 = (defValidFrames && defValidFrames[f0]) || null;
    var defValid1 = (defValidFrames && defValidFrames[f1]) || null;

    var attJerseys = (attIsHome ? (ep.home_jerseys || ep.att_jerseys) : (ep.away_jerseys || ep.att_jerseys)) || [];
    var defJerseys = (attIsHome ? (ep.away_jerseys || ep.def_jerseys) : (ep.home_jerseys || ep.def_jerseys)) || [];
    var attIds = (attIsHome ? ep.home_player_ids : ep.away_player_ids) || [];
    var defIds = (attIsHome ? ep.away_player_ids : ep.home_player_ids) || [];

    var ballFrames = ep.ball_coords || ep.ball_tracking;
    var ball0 = ballFrames ? ballFrames[f0] : null;
    var ball1 = ballFrames ? ballFrames[f1] : null;
    var ballValid0 = ep.ball_xy_valid ? ep.ball_xy_valid[f0] : undefined;
    var ballValid1 = ep.ball_xy_valid ? ep.ball_xy_valid[f1] : undefined;

    var dt = 1.0 / this.fps;
    var numAtt = Math.max(attCoords0.length, attCoords1.length);
    var interpolatedAtt = [];
    var attVelocities = [];
    for (var i = 0; i < numAtt; i++) {
      var p0 = attCoords0[i];
      var p1 = attCoords1[i];
      var v0 = isValidPoint(p0, attValid0 ? attValid0[i] : undefined);
      var v1 = isValidPoint(p1, attValid1 ? attValid1[i] : undefined);
      if (v0 && v1) {
        interpolatedAtt.push([lerp(p0[0], p1[0], alpha), lerp(p0[1], p1[1], alpha)]);
        attVelocities.push([(p1[0] - p0[0]) / dt, (p1[1] - p0[1]) / dt]);
      } else if (v0) {
        interpolatedAtt.push([p0[0], p0[1]]);
        attVelocities.push([0, 0]);
      } else {
        interpolatedAtt.push(null);
        attVelocities.push(null);
      }
    }

    var numDef = Math.max(defCoords0.length, defCoords1.length);
    var interpolatedDef = [];
    var defVelocities = [];
    for (var j = 0; j < numDef; j++) {
      var dp0 = defCoords0[j];
      var dp1 = defCoords1[j];
      var dv0 = isValidPoint(dp0, defValid0 ? defValid0[j] : undefined);
      var dv1 = isValidPoint(dp1, defValid1 ? defValid1[j] : undefined);
      if (dv0 && dv1) {
        interpolatedDef.push([lerp(dp0[0], dp1[0], alpha), lerp(dp0[1], dp1[1], alpha)]);
        defVelocities.push([(dp1[0] - dp0[0]) / dt, (dp1[1] - dp0[1]) / dt]);
      } else if (dv0) {
        interpolatedDef.push([dp0[0], dp0[1]]);
        defVelocities.push([0, 0]);
      } else {
        interpolatedDef.push(null);
        defVelocities.push(null);
      }
    }

    var interpolatedBall = null;
    var ballVelocity = null;
    var bv0 = isValidPoint(ball0, ballValid0);
    var bv1 = isValidPoint(ball1, ballValid1);
    if (bv0 && bv1) {
      interpolatedBall = [lerp(ball0[0], ball1[0], alpha), lerp(ball0[1], ball1[1], alpha)];
      ballVelocity = [(ball1[0] - ball0[0]) / dt, (ball1[1] - ball0[1]) / dt];
    } else if (bv0) {
      interpolatedBall = [ball0[0], ball0[1]];
      ballVelocity = [0, 0];
    }

    var backlineIndices = Array.isArray(ep.backline_indices) ? ep.backline_indices : [];
    var causalIdx = typeof ep.causal_defender_idx === 'number'
      ? ep.causal_defender_idx
      : (backlineIndices[0] ?? -1);
    var attackerIdx = typeof ep.lead_attacker_idx === 'number' ? ep.lead_attacker_idx : -1;
    if (attackerIdx < 0 && ep.meta && ep.meta.player) {
      var jm = String(ep.meta.player).match(/\d+/);
      if (jm) attackerIdx = attJerseys.findIndex(function (jr) { return String(jr) === jm[0]; });
    }

    var cfFrame0 = scnDef && scnDef[f0]
      ? scnDef[f0]
      : ((ep.cf_def_coords && ep.cf_def_coords[f0])
        ? ep.cf_def_coords[f0]
        : ((ep.cf_tracking && ep.cf_tracking[f0]) ? ep.cf_tracking[f0] : null));
    var cfFrame1 = scnDef && scnDef[f1]
      ? scnDef[f1]
      : ((ep.cf_def_coords && ep.cf_def_coords[f1]) ? ep.cf_def_coords[f1] : null);
    var cfFrame = cfFrame0;
    if (cfFrame0 && cfFrame1 && alpha > 0) {
      cfFrame = cfFrame0.map(function (pt0, k) {
        var pt1 = cfFrame1[k];
        if (isFiniteCoord(pt0) && isFiniteCoord(pt1)) {
          return [lerp(pt0[0], pt1[0], alpha), lerp(pt0[1], pt1[1], alpha)];
        }
        return isFiniteCoord(pt0) ? pt0 : null;
      });
    }

    return {
      f: f0,
      frameFloat: clampedF,
      alpha: alpha,
      sourceFrameId: Array.isArray(ep.source_frame_ids) && f0 < ep.source_frame_ids.length ? ep.source_frame_ids[f0] : f0,
      period: Array.isArray(ep.periods) && f0 < ep.periods.length ? ep.periods[f0] : (ep.period || 1),
      attIsHome: attIsHome,
      timeSec: (ep.times_sec && ep.times_sec[f0] !== undefined)
        ? (alpha > 0 && ep.times_sec[f1] !== undefined
          ? lerp(ep.times_sec[f0], ep.times_sec[f1], alpha)
          : ep.times_sec[f0])
        : (clampedF / this.fps),
      attCoords: interpolatedAtt,
      attVelocities: attVelocities,
      defCoords: interpolatedDef,
      defVelocities: defVelocities,
      ballCoord: interpolatedBall,
      ballVelocity: ballVelocity,
      attJerseys: attJerseys,
      defJerseys: defJerseys,
      attIds: attIds,
      defIds: defIds,
      backlineIndices: backlineIndices,
      causalIdx: causalIdx,
      attackerIdx: attackerIdx,
      cfFrame: cfFrame,
      rawAttCoords: attCoords0,
      rawDefCoords: defCoords0,
      rawBallCoord: bv0 ? ball0 : null
    };
  };

  TempoPitchReplay.prototype._ensurePitchCache = function (bounds) {
    var dpr = Math.min((typeof window !== 'undefined' && window.devicePixelRatio) || 1, 2);
    var key = Math.round(bounds.W) + 'x' + Math.round(bounds.H) + ':' + bounds.L + 'x' + bounds.W_m + '@' + dpr + ':' + (this.layers.turfStripes ? 1 : 0) + ':' + (this.layers.lines ? 1 : 0);
    if (this._pitchCache && this._pitchCacheKey === key) return this._pitchCache;
    if (SkillCornerReplayCore && typeof document !== 'undefined') {
      var oc = SkillCornerReplayCore.buildPitchCache(
        Math.round(bounds.W * dpr),
        Math.round(bounds.H * dpr),
        bounds.L,
        bounds.W_m,
        { marginFrac: 0.06 }
      );
      this._pitchCache = oc;
      this._pitchCacheKey = key;
      return oc;
    }
    return null;
  };

  TempoPitchReplay.prototype.render = function () {
    if (!this.canvas || !this.ctx) return;
    var bounds = this.getBounds();
    var ctx = this.ctx;
    var W = bounds.W;
    var H = bounds.H;

    ctx.clearRect(0, 0, W, H);

    var cache = this._ensurePitchCache(bounds);
    if (cache) {
      ctx.drawImage(cache, 0, 0, W, H);
    } else if (SkillCornerReplayCore) {
      SkillCornerReplayCore.drawPitchField(ctx, W, H, bounds.L, bounds.W_m, { marginFrac: 0.06 });
    } else if (D3SoccerPitch && typeof D3SoccerPitch.drawPitchMarkings === 'function') {
      ctx.fillStyle = '#141414';
      ctx.fillRect(0, 0, W, H);
      D3SoccerPitch.drawPitchMarkings(ctx, bounds, {
        lineColor: 'rgba(236, 234, 228, 0.9)',
        lineWidth: 1.3,
        goalColor: 'rgba(236, 234, 228, 0.9)'
      });
    }

    var trackCtx = this.getInterpolatedContext(this.currentFrame, this.isPlaying);
    if (!trackCtx) return;

    var activeCausalPt = this._getActiveCausalPos(trackCtx);
    var factualCausalPt = (trackCtx.causalIdx >= 0 && isFiniteCoord(trackCtx.defCoords[trackCtx.causalIdx]))
      ? trackCtx.defCoords[trackCtx.causalIdx]
      : null;

    var backlinePts = [];
    trackCtx.backlineIndices.forEach(function (idx) {
      var pt = (idx === trackCtx.causalIdx && isFiniteCoord(activeCausalPt))
        ? activeCausalPt
        : (this.customPositions[idx] || (this.counterfactualMode && trackCtx.cfFrame && isFiniteCoord(trackCtx.cfFrame[idx]) ? trackCtx.cfFrame[idx] : trackCtx.defCoords[idx]));
      if (isFiniteCoord(pt)) {
        backlinePts.push({ idx: idx, x: pt[0], y: pt[1] });
      }
    }, this);
    backlinePts.sort(function (a, b) { return a.y - b.y; });
    var gapInfo = this._computeBacklineGap(backlinePts);

    // Optional Voronoi space-control layer (under PPCF/overlays/players)
    if (this.layers.voronoi && SkillCornerReplayCore) {
      this._renderVoronoi(ctx, bounds, trackCtx, activeCausalPt);
    }

    // Backend PPCF Pitch Control Heatmap
    if (this.layers.control && this.data && this.data.episode_id) {
      this._renderPitchControl(ctx, bounds, trackCtx);
    }

    // Tactical Overlays (Def chain, max gap corridor, DEF LINE, Zone 14)
    if (this.layers.tactical) {
      this._renderTacticalOverlays(ctx, bounds, trackCtx, backlinePts, gapInfo);
    }

    // Movement & Ball Trails (strictly valid samples, never bridges missing ball)
    if (this.layers.trails || this.layers.ballTrail) {
      this._renderMovementAndBallTrails(ctx, bounds, trackCtx);
    }

    // Players (SkillCorner filled discs + crisp labels + causal ring)
    if (this.layers.players) {
      this._renderPlayers(ctx, bounds, trackCtx, activeCausalPt, factualCausalPt, gapInfo);
    }

    // Match Ball (Crisp SkillCorner white ball on topmost layer; hidden when null)
    if (this.layers.ball && isFiniteCoord(trackCtx.ballCoord)) {
      this._renderBall(ctx, bounds, trackCtx.ballCoord);
    }

    // Selection Halo & Inspector Telemetry Card
    if (this.layers.inspector && (this.selectedPlayer || this.hoveredPlayer)) {
      this._renderInspector(ctx, bounds, trackCtx);
    }
  };

  TempoPitchReplay.prototype._renderVoronoi = function (ctx, bounds, trackCtx, activeCausalPt) {
    var L = bounds.L;
    var Wd = bounds.W_m;
    var pts = [];
    var homeTeamChar = trackCtx.attIsHome ? 'A' : 'B';
    var awayTeamChar = trackCtx.attIsHome ? 'B' : 'A';

    trackCtx.attCoords.forEach(function (pt, idx) {
      if (!isFiniteCoord(pt)) return;
      pts.push({ id: 'att:' + idx, team: homeTeamChar, x: pt[0] - L / 2, y: pt[1] - Wd / 2 });
    });
    trackCtx.defCoords.forEach(function (pt, idx) {
      var currPt = (idx === trackCtx.causalIdx && isFiniteCoord(activeCausalPt))
        ? activeCausalPt
        : (this.customPositions[idx] || (this.counterfactualMode && trackCtx.cfFrame && isFiniteCoord(trackCtx.cfFrame[idx]) ? trackCtx.cfFrame[idx] : pt));
      if (!isFiniteCoord(currPt)) return;
      pts.push({ id: 'def:' + idx, team: awayTeamChar, x: currPt[0] - L / 2, y: currPt[1] - Wd / 2 });
    }, this);

    if (pts.length < 2) return;
    var cells = SkillCornerReplayCore.computeVoronoiCells(pts, L, Wd);
    SkillCornerReplayCore.drawVoronoiCells(
      ctx,
      cells,
      function (cx, cy) { return [bounds.toX(cx + L / 2), bounds.toY(cy + Wd / 2)]; },
      function (c) {
        return c.team === 'A' ? SkillCornerReplayCore.PALETTE.teamA : SkillCornerReplayCore.PALETTE.teamB;
      }
    );
  };

  TempoPitchReplay.prototype._renderPitchControl = function (ctx, bounds, trackCtx) {
    if (isFiniteCoord(this.customDefenderPos)) {
      ctx.save();
      ctx.fillStyle = 'rgba(15, 15, 15, 0.88)';
      ctx.fillRect(bounds.padX + 10, bounds.padY + 10, 275, 20);
      ctx.fillStyle = '#E3B341';
      ctx.font = "600 10px 'Cascadia Mono', monospace";
      ctx.fillText('PPCF paused during manual position preview', bounds.padX + 16, bounds.padY + 24);
      ctx.restore();
      return;
    }

    var epId = this.data.episode_id;
    var f = trackCtx.f;
    var useCf = this.counterfactualMode;
    var scnId = (useCf && this.activeScenario && this.activeScenario.episode_id === epId)
      ? this.activeScenario.scenario_id
      : null;
    var cacheKey = epId + ':' + f + ':' + (useCf ? 1 : 0) + ':' + (scnId || 'base');
    var entry = this.pcSurfaceCache[cacheKey];

    if (!entry) {
      this._fetchPitchControlGrid(epId, f, useCf, scnId);
    } else if (entry.status === 'ready' && Array.isArray(entry.ppcf) && entry.ppcf.length > 0 && Array.isArray(entry.ppcf[0])) {
      var grid = entry.ppcf;
      var ny = grid.length;
      var nx = grid[0].length;
      var cellW = bounds.fw / nx;
      var cellH = bounds.fh / ny;

      ctx.save();
      for (var r = 0; r < ny; r++) {
        for (var col = 0; col < nx; col++) {
          var p = grid[r][col];
          var py = bounds.padY + bounds.fh - (r + 1) * cellH;
          var px = bounds.padX + col * cellW;
          if (p >= 0.55) {
            ctx.fillStyle = 'rgba(248, 81, 73, ' + Math.min(0.30, (p - 0.5) * 0.58) + ')';
            ctx.fillRect(px, py, cellW + 0.5, cellH + 0.5);
          } else if (p <= 0.45) {
            ctx.fillStyle = 'rgba(50, 254, 107, ' + Math.min(0.24, (0.5 - p) * 0.45) + ')';
            ctx.fillRect(px, py, cellW + 0.5, cellH + 0.5);
          }
        }
      }
      ctx.restore();
    }
  };

  TempoPitchReplay.prototype._fetchPitchControlGrid = function (epId, f, isCf, scnId) {
    var self = this;
    var key = epId + ':' + f + ':' + (isCf ? 1 : 0) + ':' + (scnId || 'base');
    var cache = this.pcSurfaceCache;
    if (cache[key]) return;

    cache[key] = { status: 'loading', ppcf: null };
    var qs = 'counterfactual=' + (isCf ? 'true' : 'false') + (scnId ? '&scenario_id=' + encodeURIComponent(scnId) : '');
    fetch('/api/pitch_control/' + encodeURIComponent(epId) + '/' + f + '?' + qs)
      .then(function (res) { return res.ok ? res.json() : null; })
      .then(function (json) {
        if (self.pcSurfaceCache !== cache) return;
        if (!json || json.available === false || !Array.isArray(json.ppcf)) {
          cache[key] = { status: 'unavailable', ppcf: null };
        } else {
          cache[key] = {
            status: 'ready',
            ppcf: json.ppcf,
            attAreaM2: json.att_area_m2,
            defAreaM2: json.def_area_m2
          };
          if (!self.isPlaying && Math.floor(self.currentFrame) === f) {
            self.render();
          }
        }
      })
      .catch(function () {
        if (self.pcSurfaceCache === cache) cache[key] = { status: 'error', ppcf: null };
      });
  };

  TempoPitchReplay.prototype._renderTacticalOverlays = function (ctx, bounds, trackCtx, backlinePts, gapInfo) {
    var toX = bounds.toX;
    var toY = bounds.toY;

    if (this.layers.offsideLine && backlinePts.length >= 2) {
      ctx.save();
      ctx.beginPath();
      ctx.moveTo(toX(backlinePts[0].x), toY(backlinePts[0].y));
      for (var i = 1; i < backlinePts.length; i++) {
        ctx.lineTo(toX(backlinePts[i].x), toY(backlinePts[i].y));
      }
      ctx.strokeStyle = 'rgba(201, 240, 181, 0.55)';
      ctx.lineWidth = 1.5;
      ctx.setLineDash([4, 4]);
      ctx.stroke();
      ctx.restore();
    }

    if (this.layers.gapCorridor && gapInfo && gapInfo.pairA && gapInfo.pairB && gapInfo.maxGap !== null) {
      var pA = gapInfo.pairA;
      var pB = gapInfo.pairB;
      var cAx = toX(pA.x);
      var cAy = toY(pA.y);
      var cBx = toX(pB.x);
      var cBy = toY(pB.y);
      var isWide = gapInfo.maxGap > 6.5;

      ctx.save();
      ctx.fillStyle = isWide ? 'rgba(248, 81, 73, 0.16)' : 'rgba(50, 254, 107, 0.12)';
      ctx.strokeStyle = isWide ? '#F85149' : '#32fe6b';
      ctx.lineWidth = 1.6;

      ctx.beginPath();
      ctx.moveTo(cAx, cAy);
      ctx.lineTo(cBx, cBy);
      ctx.stroke();

      var perpX = -(cBy - cAy) * 0.25;
      var perpY = (cBx - cAx) * 0.25;
      ctx.beginPath();
      ctx.moveTo(cAx - perpX, cAy - perpY);
      ctx.lineTo(cBx - perpX, cBy - perpY);
      ctx.lineTo(cBx + perpX, cBy + perpY);
      ctx.lineTo(cAx + perpX, cAy + perpY);
      ctx.closePath();
      ctx.fill();

      var midX = (cAx + cBx) / 2;
      var midY = (cAy + cBy) / 2;
      ctx.fillStyle = 'rgba(15, 15, 15, 0.85)';
      ctx.strokeStyle = isWide ? '#F85149' : '#32fe6b';
      ctx.lineWidth = 1;
      ctx.fillRect(midX - 38, midY - 19, 76, 16);
      ctx.strokeRect(midX - 38, midY - 19, 76, 16);
      ctx.fillStyle = isWide ? '#FF7B72' : '#C9F0B1';
      ctx.font = "bold 9.5px 'Cascadia Mono', monospace";
      ctx.textAlign = 'center';
      ctx.textBaseline = 'middle';
      ctx.fillText('GAP ' + gapInfo.maxGap.toFixed(1) + 'm', midX, midY - 11);
      ctx.restore();
    }

    if (this.layers.offsideLine && backlinePts.length > 0) {
      var sortedX = backlinePts.map(function (p) { return p.x; }).sort(function (a, b) { return b - a; });
      var offsideX = sortedX[1] !== undefined ? sortedX[1] : sortedX[0];
      var offPx = toX(offsideX);

      ctx.save();
      ctx.strokeStyle = 'rgba(122, 203, 255, 0.55)';
      ctx.lineWidth = 1.3;
      ctx.setLineDash([5, 4]);
      ctx.beginPath();
      ctx.moveTo(offPx, bounds.padY);
      ctx.lineTo(offPx, bounds.padY + bounds.fh);
      ctx.stroke();

      ctx.fillStyle = '#7acbff';
      ctx.font = "600 9.5px 'Cascadia Mono', monospace";
      ctx.fillText('DEF LINE ' + offsideX.toFixed(1) + 'm', Math.min(bounds.padX + bounds.fw - 95, offPx + 5), bounds.padY + 14);
      ctx.restore();
    }

    if (this.layers.zone14) {
      ctx.save();
      var z14X1 = toX(68.6);
      var z14X2 = toX(88.5);
      var z14Y1 = toY(20.0);
      var z14Y2 = toY(48.0);
      var zMinX = Math.min(z14X1, z14X2);
      var zMinY = Math.min(z14Y1, z14Y2);
      var zW = Math.abs(z14X2 - z14X1);
      var zH = Math.abs(z14Y2 - z14Y1);
      ctx.fillStyle = 'rgba(122, 203, 255, 0.08)';
      ctx.fillRect(zMinX, zMinY, zW, zH);
      ctx.strokeStyle = 'rgba(122, 203, 255, 0.35)';
      ctx.lineWidth = 1.2;
      ctx.setLineDash([4, 4]);
      ctx.strokeRect(zMinX, zMinY, zW, zH);
      ctx.fillStyle = '#7acbff';
      ctx.font = "600 9.5px 'Cascadia Mono', monospace";
      ctx.textAlign = 'center';
      ctx.fillText('ZONE 14', zMinX + zW / 2, zMinY + 16);
      ctx.restore();
    }
  };

  TempoPitchReplay.prototype._renderMovementAndBallTrails = function (ctx, bounds, trackCtx) {
    if (!this.data) return;
    var ep = this.data;
    var toX = bounds.toX;
    var toY = bounds.toY;
    var f = trackCtx.f;
    var trailCount = 12;

    if (this.layers.ballTrail && Array.isArray(ep.ball_coords)) {
      var ballPts = [];
      for (var k = 0; k < trailCount; k++) {
        var bf = f - k;
        if (bf < 0) break;
        var bpt = ep.ball_coords[bf];
        var bv = ep.ball_xy_valid ? ep.ball_xy_valid[bf] : true;
        ballPts.push(isValidPoint(bpt, bv) ? { x: bpt[0], y: bpt[1] } : null);
      }
      if (SkillCornerReplayCore) {
        SkillCornerReplayCore.drawBallTrail(
          ctx,
          ballPts,
          function (x, y) { return [toX(x), toY(y)]; },
          Math.max(1.1, bounds.scale * 0.14)
        );
      }
    }

    if (this.layers.trails) {
      var attFrames = trackCtx.attIsHome ? (ep.home_coords || ep.att_tracking) : (ep.away_coords || ep.att_tracking);
      var defFrames = trackCtx.attIsHome ? (ep.away_coords || ep.def_tracking) : (ep.home_coords || ep.def_tracking);
      var attCol = trackCtx.attIsHome ? '#32fe6b' : '#7acbff';
      var defCol = trackCtx.attIsHome ? '#7acbff' : '#32fe6b';

      ctx.save();
      for (var step = 1; step <= 4; step++) {
        var prevF = Math.max(0, f - step * 2);
        var alpha = (5 - step) * 0.08;
        if (trackCtx.causalIdx >= 0 && defFrames && defFrames[prevF]) {
          var ptDef = defFrames[prevF][trackCtx.causalIdx];
          if (isFiniteCoord(ptDef)) {
            ctx.globalAlpha = alpha;
            ctx.beginPath();
            ctx.arc(toX(ptDef[0]), toY(ptDef[1]), 4.5, 0, Math.PI * 2);
            ctx.fillStyle = defCol;
            ctx.fill();
          }
        }
        if (trackCtx.attackerIdx >= 0 && attFrames && attFrames[prevF]) {
          var ptAtt = attFrames[prevF][trackCtx.attackerIdx];
          if (isFiniteCoord(ptAtt)) {
            ctx.globalAlpha = alpha;
            ctx.beginPath();
            ctx.arc(toX(ptAtt[0]), toY(ptAtt[1]), 4.5, 0, Math.PI * 2);
            ctx.fillStyle = attCol;
            ctx.fill();
          }
        }
      }
      ctx.restore();
    }
  };

  TempoPitchReplay.prototype._renderPlayers = function (ctx, bounds, trackCtx, activeCausalPt, factualCausalPt, gapInfo) {
    var toX = bounds.toX;
    var toY = bounds.toY;
    var isWide = gapInfo && gapInfo.maxGap !== null && gapInfo.maxGap > 6.5;
    var radius = Math.max(5.0, Math.min(9.0, bounds.scale * 0.88));
    var homeCol = SkillCornerReplayCore ? SkillCornerReplayCore.PALETTE.teamA : '#32fe6b';
    var awayCol = SkillCornerReplayCore ? SkillCornerReplayCore.PALETTE.teamB : '#7acbff';
    var attFill = trackCtx.attIsHome ? homeCol : awayCol;
    var defFill = trackCtx.attIsHome ? awayCol : homeCol;
    var hasFocus = Boolean(this.selectedPlayer);

    // Attacking Players
    trackCtx.attCoords.forEach(function (pt, idx) {
      if (!isFiniteCoord(pt)) return;
      var px = toX(pt[0]);
      var py = toY(pt[1]);
      var jersey = trackCtx.attJerseys[idx] || String(idx + 1);
      var isSel = hasFocus && this.selectedPlayer.team === 'att' && this.selectedPlayer.index === idx;
      var alpha = hasFocus && !isSel ? 0.45 : 1.0;

      if (SkillCornerReplayCore) {
        SkillCornerReplayCore.drawPlayerDisc(ctx, px, py, {
          radius: isSel ? radius * 1.25 : radius,
          fillColor: attFill,
          label: this.layers.labels || isSel ? jersey : '',
          selected: isSel,
          alpha: alpha
        });
      } else {
        ctx.save();
        ctx.beginPath();
        ctx.arc(px, py, radius, 0, Math.PI * 2);
        ctx.fillStyle = attFill;
        ctx.fill();
        ctx.strokeStyle = 'rgba(236, 234, 228, 0.85)';
        ctx.lineWidth = 1.5;
        ctx.stroke();
        ctx.restore();
      }
    }, this);

    // Defending Players
    trackCtx.defCoords.forEach(function (pt, idx) {
      var isCausal = (idx === trackCtx.causalIdx);
      var currPt = (isCausal && isFiniteCoord(activeCausalPt))
        ? activeCausalPt
        : (this.customPositions[idx] || (this.counterfactualMode && trackCtx.cfFrame && isFiniteCoord(trackCtx.cfFrame[idx]) ? trackCtx.cfFrame[idx] : pt));
      if (!isFiniteCoord(currPt)) return;

      var px = toX(currPt[0]);
      var py = toY(currPt[1]);
      var jersey = trackCtx.defJerseys[idx] || String(idx + 1);
      var isSel = hasFocus && this.selectedPlayer.team === 'def' && this.selectedPlayer.index === idx;
      var alpha = hasFocus && !isSel && !isCausal ? 0.45 : 1.0;

      if (isCausal && (isFiniteCoord(this.customDefenderPos) || this.counterfactualMode) && isFiniteCoord(factualCausalPt)) {
        var fpx = toX(factualCausalPt[0]);
        var fpy = toY(factualCausalPt[1]);
        ctx.save();
        ctx.strokeStyle = 'rgba(248, 81, 73, 0.65)';
        ctx.lineWidth = 1.4;
        ctx.setLineDash([3, 3]);
        ctx.beginPath();
        ctx.moveTo(fpx, fpy);
        ctx.lineTo(px, py);
        ctx.stroke();
        ctx.setLineDash([]);
        ctx.beginPath();
        ctx.arc(fpx, fpy, radius * 0.8, 0, Math.PI * 2);
        ctx.fillStyle = 'rgba(248, 81, 73, 0.25)';
        ctx.fill();
        ctx.stroke();
        ctx.restore();
      }

      if (SkillCornerReplayCore) {
        SkillCornerReplayCore.drawPlayerDisc(ctx, px, py, {
          radius: isSel ? radius * 1.25 : (isCausal ? radius * 1.12 : radius),
          fillColor: defFill,
          label: this.layers.labels || isSel || isCausal ? jersey : '',
          selected: isSel,
          isCausal: isCausal,
          isWide: isWide,
          tag: isCausal ? ('DEF #' + jersey + (isWide ? ' [RISK]' : ' [HELD]')) : '',
          alpha: alpha
        });
      } else {
        ctx.save();
        ctx.beginPath();
        ctx.arc(px, py, radius, 0, Math.PI * 2);
        ctx.fillStyle = defFill;
        ctx.fill();
        ctx.strokeStyle = isCausal ? (isWide ? '#FF3B30' : '#C9F0B1') : 'rgba(236, 234, 228, 0.85)';
        ctx.lineWidth = isCausal ? 2.2 : 1.5;
        ctx.stroke();
        ctx.restore();
      }
    }, this);
  };

  TempoPitchReplay.prototype._renderBall = function (ctx, bounds, ballPt) {
    var bx = bounds.toX(ballPt[0]);
    var by = bounds.toY(ballPt[1]);
    var br = Math.max(3.0, Math.min(5.0, bounds.scale * 0.42));
    if (SkillCornerReplayCore) {
      SkillCornerReplayCore.drawBall(ctx, bx, by, br, true);
      return;
    }
    ctx.save();
    ctx.beginPath();
    ctx.arc(bx, by, br, 0, Math.PI * 2);
    ctx.fillStyle = '#ecebe4';
    ctx.fill();
    ctx.strokeStyle = '#111111';
    ctx.lineWidth = 1.3;
    ctx.stroke();
    ctx.restore();
  };

  TempoPitchReplay.prototype._renderInspector = function (ctx, bounds, trackCtx) {
    var target = this.selectedPlayer || this.hoveredPlayer;
    if (!target) return;

    var coords = target.team === 'att'
      ? trackCtx.attCoords[target.index]
      : ((target.index === trackCtx.causalIdx && isFiniteCoord(this.customDefenderPos))
        ? this.customDefenderPos
        : (this.customPositions[target.index] || (this.counterfactualMode && trackCtx.cfFrame && isFiniteCoord(trackCtx.cfFrame[target.index]) ? trackCtx.cfFrame[target.index] : trackCtx.defCoords[target.index])));
    if (!isFiniteCoord(coords)) return;

    var px = bounds.toX(coords[0]);
    var py = bounds.toY(coords[1]);
    var jersey = (target.team === 'att' ? trackCtx.attJerseys : trackCtx.defJerseys)[target.index] || String(target.index + 1);
    var vel = (target.team === 'att' ? trackCtx.attVelocities : trackCtx.defVelocities)[target.index];
    var speed = (vel && isFiniteCoord(vel)) ? Math.hypot(vel[0], vel[1]).toFixed(1) + ' m/s' : '0.0 m/s';

    var distToBall = '—';
    if (isFiniteCoord(trackCtx.ballCoord)) {
      distToBall = Math.hypot(coords[0] - trackCtx.ballCoord[0], coords[1] - trackCtx.ballCoord[1]).toFixed(1) + 'm';
    }

    ctx.save();
    ctx.beginPath();
    ctx.arc(px, py, 14, 0, Math.PI * 2);
    ctx.strokeStyle = '#ecebe4';
    ctx.lineWidth = 2.0;
    ctx.stroke();

    var label = (target.team === 'att' ? 'ATT #' : 'DEF #') + jersey + '  ' + speed + '  dist ' + distToBall;
    ctx.font = "600 10px 'Cascadia Mono', monospace";
    var tw = ctx.measureText(label).width;
    var pillX = Math.max(bounds.padX + 5, Math.min(bounds.padX + bounds.fw - tw - 16, px - tw / 2 - 8));
    var pillY = py > bounds.padY + 45 ? py - 28 : py + 24;

    ctx.fillStyle = 'rgba(15, 15, 15, 0.92)';
    ctx.strokeStyle = '#ecebe4';
    ctx.lineWidth = 1;
    ctx.fillRect(pillX, pillY - 12, tw + 16, 20);
    ctx.strokeRect(pillX, pillY - 12, tw + 16, 20);

    ctx.fillStyle = '#FFFFFF';
    ctx.fillText(label, pillX + 8, pillY + 2);
    ctx.restore();
  };

  TempoPitchReplay.prototype._computeBacklineGap = function (backlinePts) {
    if (!Array.isArray(backlinePts) || backlinePts.length < 2) {
      return { maxGap: null, pairA: null, pairB: null };
    }
    var maxGap = -1;
    var pairA = null;
    var pairB = null;
    for (var i = 0; i < backlinePts.length - 1; i++) {
      var d = Math.hypot(backlinePts[i + 1].x - backlinePts[i].x, backlinePts[i + 1].y - backlinePts[i].y);
      if (d > maxGap) {
        maxGap = d;
        pairA = backlinePts[i];
        pairB = backlinePts[i + 1];
      }
    }
    return {
      maxGap: maxGap >= 0 ? maxGap : null,
      pairA: pairA,
      pairB: pairB
    };
  };

  TempoPitchReplay.prototype._getActiveCausalPos = function (trackCtx) {
    if (!trackCtx || trackCtx.causalIdx < 0) return null;
    if (isFiniteCoord(this.customDefenderPos)) {
      return this.customDefenderPos;
    }
    if (this.counterfactualMode && trackCtx.cfFrame && isFiniteCoord(trackCtx.cfFrame[trackCtx.causalIdx])) {
      return trackCtx.cfFrame[trackCtx.causalIdx];
    }
    return isFiniteCoord(trackCtx.defCoords[trackCtx.causalIdx]) ? trackCtx.defCoords[trackCtx.causalIdx] : null;
  };

  TempoPitchReplay.prototype.play = function () {
    if (this.isPlaying || !this.data) return;
    this.isPlaying = true;
    this.lastTick = performance.now();
    var self = this;

    function loop(now) {
      if (!self.isPlaying) return;
      var dt = Math.min(0.1, Math.max(0, (now - self.lastTick) / 1000));
      self.lastTick = now;

      var frameDelta = dt * self.fps * self.playSpeed;
      var totalFrames = self.getTotalFrames();

      if (self.mode === 'sequence') {
        self.currentFrame += frameDelta;
        if (self.currentFrame > self.loopBounds.end || self.currentFrame < self.loopBounds.start) {
          self.currentFrame = self.loopBounds.start;
        }
      } else {
        self.currentFrame += frameDelta;
        if (self.currentFrame >= totalFrames) {
          self.currentFrame = 0;
        }
      }

      self.render();
      self._notifyFrameChange(true);
      self.animId = requestAnimationFrame(loop);
    }

    this.animId = requestAnimationFrame(loop);
    if (this.onPlaybackStateChange) this.onPlaybackStateChange(true);
  };

  TempoPitchReplay.prototype.pause = function () {
    var wasPlaying = this.isPlaying;
    this.isPlaying = false;
    if (this.animId) {
      cancelAnimationFrame(this.animId);
      this.animId = null;
    }
    this.currentFrame = Math.floor(this.currentFrame);
    this.render();
    this._notifyFrameChange(false);
    if (wasPlaying && this.onPlaybackStateChange) this.onPlaybackStateChange(false);
  };

  TempoPitchReplay.prototype.togglePlay = function () {
    if (this.isPlaying) {
      this.pause();
    } else {
      this.play();
    }
  };

  TempoPitchReplay.prototype.step = function (deltaFrames) {
    this.pause();
    var totalFrames = this.getTotalFrames();
    if (totalFrames <= 0) return;
    var nextF = Math.floor(this.currentFrame) + (deltaFrames || 1);
    if (this.mode === 'sequence') {
      if (nextF > this.loopBounds.end) nextF = this.loopBounds.start;
      if (nextF < this.loopBounds.start) nextF = this.loopBounds.end;
    } else {
      if (nextF >= totalFrames) nextF = 0;
      if (nextF < 0) nextF = totalFrames - 1;
    }
    this.seek(nextF);
  };

  TempoPitchReplay.prototype.seek = function (frameIndex) {
    var totalFrames = this.getTotalFrames();
    if (totalFrames <= 0) return;
    this.currentFrame = Math.max(0, Math.min(totalFrames - 1, frameIndex));
    this.render();
    this._notifyFrameChange(this.isPlaying);
  };

  TempoPitchReplay.prototype.seekTime = function (seconds) {
    var f = Math.round(seconds * this.fps);
    this.seek(f);
  };

  TempoPitchReplay.prototype.setSpeed = function (speedMultiplier) {
    this.playSpeed = Math.max(0.1, Math.min(5.0, Number(speedMultiplier) || 1.0));
  };

  TempoPitchReplay.prototype._notifyFrameChange = function (isContinuous) {
    if (this.onFrameChange) {
      var trackCtx = this.getInterpolatedContext(this.currentFrame, isContinuous);
      var timeSec = trackCtx ? trackCtx.timeSec : (this.currentFrame / this.fps);
      this.onFrameChange(Math.floor(this.currentFrame), timeSec, this.currentFrame, trackCtx);
    }
  };

  TempoPitchReplay.prototype.initEvents = function () {
    if (!this.canvas) return;
    this.canvas.addEventListener('pointerdown', this._handlePointerDown);
    this.canvas.addEventListener('pointermove', this._handlePointerMove);
    if (typeof window !== 'undefined' && window.addEventListener) {
      window.addEventListener('pointerup', this._handlePointerUp);
    }
    this.canvas.addEventListener('keydown', this._handleKeyDown);
    this.canvas.setAttribute('tabindex', '0');
  };

  TempoPitchReplay.prototype.destroy = function () {
    this.pause();
    if (this.canvas) {
      this.canvas.removeEventListener('pointerdown', this._handlePointerDown);
      this.canvas.removeEventListener('pointermove', this._handlePointerMove);
      this.canvas.removeEventListener('keydown', this._handleKeyDown);
    }
    if (typeof window !== 'undefined' && window.removeEventListener) {
      window.removeEventListener('pointerup', this._handlePointerUp);
    }
  };

  TempoPitchReplay.prototype._findPlayerAt = function (canvasX, canvasY) {
    var trackCtx = this.getInterpolatedContext(this.currentFrame, false);
    if (!trackCtx) return null;
    var bounds = this.getBounds();
    var toX = bounds.toX;
    var toY = bounds.toY;
    var hitRadius = 14;

    for (var i = 0; i < trackCtx.defCoords.length; i++) {
      var pt = (i === trackCtx.causalIdx && isFiniteCoord(this.customDefenderPos))
        ? this.customDefenderPos
        : (this.customPositions[i] || (this.counterfactualMode && trackCtx.cfFrame && isFiniteCoord(trackCtx.cfFrame[i]) ? trackCtx.cfFrame[i] : trackCtx.defCoords[i]));
      if (isFiniteCoord(pt)) {
        var dx = toX(pt[0]) - canvasX;
        var dy = toY(pt[1]) - canvasY;
        if (dx * dx + dy * dy <= hitRadius * hitRadius) {
          return { team: 'def', index: i, coords: pt };
        }
      }
    }

    for (var j = 0; j < trackCtx.attCoords.length; j++) {
      var apt = trackCtx.attCoords[j];
      if (isFiniteCoord(apt)) {
        var adx = toX(apt[0]) - canvasX;
        var ady = toY(apt[1]) - canvasY;
        if (adx * adx + ady * ady <= hitRadius * hitRadius) {
          return { team: 'att', index: j, coords: apt };
        }
      }
    }

    return null;
  };

  TempoPitchReplay.prototype._canDragPlayer = function (hit) {
    if (!hit || hit.team !== 'def') return false;
    if (!this.dragCausalOnly) return true;
    var trackCtx = this.getInterpolatedContext(this.currentFrame, false);
    return trackCtx && hit.index === trackCtx.causalIdx;
  };

  TempoPitchReplay.prototype._onPointerDown = function (e) {
    var rect = this.canvas.getBoundingClientRect();
    var cx = e.clientX - rect.left;
    var cy = e.clientY - rect.top;

    var hit = this._findPlayerAt(cx, cy);
    if (hit) {
      var sameSelection = this.selectedPlayer && this.selectedPlayer.team === hit.team && this.selectedPlayer.index === hit.index;
      this.selectedPlayer = sameSelection ? null : hit;
      if (this._canDragPlayer(hit)) {
        this.dragTarget = hit;
      }
      if (this.onPlayerSelect) this.onPlayerSelect(this.selectedPlayer);
      this.render();
    } else if (this.selectedPlayer) {
      this.selectedPlayer = null;
      if (this.onPlayerSelect) this.onPlayerSelect(null);
      this.render();
    }
  };

  TempoPitchReplay.prototype._onPointerMove = function (e) {
    var rect = this.canvas.getBoundingClientRect();
    var cx = e.clientX - rect.left;
    var cy = e.clientY - rect.top;
    var bounds = this.getBounds();

    if (this.dragTarget) {
      var newX = bounds.fromX(cx);
      var newY = bounds.fromY(cy);
      var pt = [Number(newX.toFixed(2)), Number(newY.toFixed(2))];
      var trackCtx = this.getInterpolatedContext(this.currentFrame, false);
      if (trackCtx && this.dragTarget.index === trackCtx.causalIdx) {
        this.customDefenderPos = pt;
      } else {
        this.customPositions = Object.assign({}, this.customPositions, { [this.dragTarget.index]: pt });
      }

      if (this.onDefenderDrag) {
        this.onDefenderDrag(this.dragTarget.index, pt);
      }
      this.render();
      return;
    }

    var hover = this._findPlayerAt(cx, cy);
    if ((hover && !this.hoveredPlayer) || (!hover && this.hoveredPlayer) ||
        (hover && this.hoveredPlayer && (hover.team !== this.hoveredPlayer.team || hover.index !== this.hoveredPlayer.index))) {
      this.hoveredPlayer = hover;
      this.canvas.style.cursor = hover ? (this._canDragPlayer(hover) ? 'grab' : 'pointer') : 'default';
      this.render();
    }
  };

  TempoPitchReplay.prototype._onPointerUp = function () {
    if (this.dragTarget) {
      this.dragTarget = null;
      this.canvas.style.cursor = 'default';
      this.render();
    }
  };

  TempoPitchReplay.prototype._onKeyDown = function (e) {
    if (e.code === 'Space') {
      e.preventDefault();
      e.stopPropagation();
      this.togglePlay();
    } else if (e.code === 'ArrowLeft') {
      e.preventDefault();
      e.stopPropagation();
      this.step(-1);
    } else if (e.code === 'ArrowRight') {
      e.preventDefault();
      e.stopPropagation();
      this.step(1);
    } else if (e.code === 'Home') {
      e.preventDefault();
      e.stopPropagation();
      this.seek(0);
    } else if (e.key === '[') {
      e.stopPropagation();
      var speeds = [0.25, 0.5, 1.0, 1.5, 2.0];
      var idx = speeds.indexOf(this.playSpeed);
      if (idx > 0) this.setSpeed(speeds[idx - 1]);
    } else if (e.key === ']') {
      e.stopPropagation();
      var speedsUp = [0.25, 0.5, 1.0, 1.5, 2.0];
      var sIdx = speedsUp.indexOf(this.playSpeed);
      if (sIdx >= 0 && sIdx < speedsUp.length - 1) this.setSpeed(speedsUp[sIdx + 1]);
    }
  };

  return TempoPitchReplay;
}));
