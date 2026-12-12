/**
 * TEMPO Machine Football — Unified Tactical Pitch Replay Engine
 * 
 * Provides high-DPR Canvas rendering, FIFA regulation pitch geometry
 * (vendored via D3SoccerPitch), sub-frame 25 FPS linear visual interpolation,
 * refresh-rate-independent clock manager, interactive player inspection,
 * tactical overlays, and pitch control heatmap integration.
 */

(function (root, factory) {
  if (typeof define === 'function' && define.amd) {
    define(['./vendor/d3_soccer_pitch'], factory);
  } else if (typeof module === 'object' && module.exports) {
    var d3Pitch = null;
    try {
      d3Pitch = require('./vendor/d3_soccer_pitch');
    } catch (e) {
      // optional in non-bundled node
    }
    module.exports = factory(d3Pitch);
  } else {
    root.TempoPitchReplay = factory(root.D3SoccerPitch);
  }
})(typeof self !== 'undefined' ? self : this, function (D3SoccerPitch) {
  'use strict';

  function isFiniteCoord(pt) {
    return Array.isArray(pt) && pt.length >= 2 && Number.isFinite(pt[0]) && Number.isFinite(pt[1]);
  }

  function lerp(a, b, t) {
    return a + (b - a) * t;
  }

  function formatTime(sec) {
    if (typeof sec !== 'number' || !Number.isFinite(sec)) return '--:--';
    var totalSeconds = Math.max(0, Math.floor(sec));
    var mins = Math.floor(totalSeconds / 60);
    var remainingSecs = totalSeconds % 60;
    var fraction = Math.floor((sec - Math.floor(sec)) * 10);
    return (
      (mins < 10 ? '0' : '') + mins + ':' +
      (remainingSecs < 10 ? '0' : '') + remainingSecs + '.' + fraction
    );
  }

  /**
   * TempoPitchReplay Constructor
   * @param {Object} options Configuration options
   */
  function TempoPitchReplay(options) {
    var opts = options || {};
    this.canvas = opts.canvas || null;
    this.ctx = this.canvas ? this.canvas.getContext('2d') : null;
    this.data = opts.data || null;

    // Pitch Dimensions in meters (FIFA default 105 x 68)
    this.pitchDims = {
      length: (opts.pitchDims && opts.pitchDims.length) || 105.0,
      width: (opts.pitchDims && opts.pitchDims.width) || 68.0
    };

    // Playback state
    this.isPlaying = false;
    this.currentFrame = typeof opts.initialFrame === 'number' ? opts.initialFrame : 0;
    this.playSpeed = typeof opts.initialSpeed === 'number' ? opts.initialSpeed : 1.0;
    this.fps = (opts.data && opts.data.fps) || 25;
    this.animId = null;
    this.lastTick = 0;
    this.mode = opts.mode || 'full'; // 'full' or 'sequence'
    this.loopBounds = { start: 0, end: 0 };

    // Display & Layer Toggles
    this.layers = Object.assign({
      lines: true,
      turfStripes: true,
      control: true,
      tactical: true,
      gapCorridor: true,
      offsideLine: true,
      convexHull: false,
      passingVectors: false,
      trails: true,
      players: true,
      ball: true,
      inspector: true,
      zone14: false
    }, opts.layers || {});

    // Interactive State
    this.selectedPlayer = null; // { team: 'att'|'def', index: number }
    this.hoveredPlayer = null;
    this.dragTarget = null;
    this.customPositions = {}; // { [defIndex]: [x, y] }
    this.customDefenderPos = null; // active drag pos for causal defender
    this.counterfactualMode = Boolean(opts.counterfactualMode);
    this.activeScenario = null;

    // Heatmap Cache
    this.pcSurfaceCache = {};

    // Callbacks
    this.onFrameChange = typeof opts.onFrameChange === 'function' ? opts.onFrameChange : null;
    this.onPlayerSelect = typeof opts.onPlayerSelect === 'function' ? opts.onPlayerSelect : null;
    this.onDefenderDrag = typeof opts.onDefenderDrag === 'function' ? opts.onDefenderDrag : null;
    this.onPlaybackStateChange = typeof opts.onPlaybackStateChange === 'function' ? opts.onPlaybackStateChange : null;

    // Bound handlers for clean cleanup
    this._handlePointerDown = this._onPointerDown.bind(this);
    this._handlePointerMove = this._onPointerMove.bind(this);
    this._handlePointerUp = this._onPointerUp.bind(this);
    this._handleKeyDown = this._onKeyDown.bind(this);

    if (this.canvas) {
      this.initEvents();
      this.resize();
    }
  }

  TempoPitchReplay.prototype.setData = function (data) {
    this.data = data;
    if (data) {
      if (data.pitch_dims && typeof data.pitch_dims.length === 'number') {
        this.pitchDims.length = data.pitch_dims.length;
        this.pitchDims.width = data.pitch_dims.width || 68.0;
      }
      this.fps = data.fps || 25;
      var totalFrames = this.getTotalFrames();
      this.loopBounds.start = data.domino_frame_idx ?? 0;
      this.loopBounds.end = data.threat_frame_idx ?? Math.max(0, totalFrames - 1);
      if (this.currentFrame >= totalFrames) {
        this.currentFrame = 0;
      }
    }
    this.customPositions = {};
    this.customDefenderPos = null;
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
    if (!this.canvas) {
      return {
        L: L, W_m: W_m, W: 720, H: 450, padX: 30, padY: 30, fw: 660, fh: 390,
        toX: function (x) { return x; },
        toY: function (y) { return y; },
        fromX: function (x) { return x; },
        fromY: function (y) { return y; }
      };
    }

    var W = Math.max(300, this.canvas.clientWidth || this.canvas.width || 720);
    // Aspect ratio 105 / 68 ~ 1.544; maintain pitch proportion
    var pitchRatio = L / W_m;
    var H = W / pitchRatio;

    // Padding for goals, labels, out-of-bounds space (approx 4.5% horizontal, 7.5% vertical)
    var padX = W * 0.045;
    var padY = H * 0.075;
    var fw = W - 2 * padX;
    var fh = H - 2 * padY;

    return {
      L: L,
      W_m: W_m,
      W: W,
      H: H,
      padX: padX,
      padY: padY,
      fw: fw,
      fh: fh,
      toX: function (x) {
        return padX + (x / L) * fw;
      },
      toY: function (y) {
        // Football Y=0 is bottom touchline in metric space, canvas Y=0 is top
        return padY + ((W_m - y) / W_m) * fh;
      },
      fromX: function (px) {
        return Math.max(0, Math.min(L, ((px - padX) / fw) * L));
      },
      fromY: function (py) {
        return Math.max(0, Math.min(W_m, W_m - ((py - padY) / fh) * W_m));
      }
    };
  };

  TempoPitchReplay.prototype.resize = function () {
    if (!this.canvas || !this.ctx) return;
    var bounds = this.getBounds();
    var dpr = Math.min(window.devicePixelRatio || 1, 2);
    this.canvas.width = Math.round(bounds.W * dpr);
    this.canvas.height = Math.round(bounds.H * dpr);
    this.canvas.style.height = bounds.H + 'px';
    this.ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    this.render();
  };

  /**
   * Sub-frame Visual Interpolation
   * Calculates smoothly interpolated positions for players and ball between
   * adjacent valid frames (f0, f1).
   *
   * STRICT INTEGRITY RULE:
   * - Only interpolate between adjacent VALID observations during continuous replay.
   * - On seek, step, or pause, snap to exact discrete sample (alpha = 0).
   * - Never interpolate through missing/null frames (do not invent coordinates).
   * - Never attach the ball to the nearest player.
   */
  TempoPitchReplay.prototype.getInterpolatedContext = function (frameFloat, isContinuousPlayback) {
    if (!this.data) return null;
    var ep = this.data;
    var totalFrames = this.getTotalFrames();
    if (totalFrames <= 0) return null;

    var clampedF = Math.max(0, Math.min(totalFrames - 1, frameFloat));
    var f0 = Math.floor(clampedF);
    var f1 = Math.min(totalFrames - 1, f0 + 1);
    var alpha = (isContinuousPlayback && f1 > f0) ? (clampedF - f0) : 0.0;

    // Team mappings
    var attIsHome = (ep.attacking_team || 'Home') === 'Home';
    var attCoords0 = (attIsHome ? (ep.home_coords || ep.att_tracking) : (ep.away_coords || ep.att_tracking))?.[f0] || [];
    var attCoords1 = (attIsHome ? (ep.home_coords || ep.att_tracking) : (ep.away_coords || ep.att_tracking))?.[f1] || [];
    var defCoords0 = (attIsHome ? (ep.away_coords || ep.def_tracking) : (ep.home_coords || ep.def_tracking))?.[f0] || [];
    var defCoords1 = (attIsHome ? (ep.away_coords || ep.def_tracking) : (ep.home_coords || ep.def_tracking))?.[f1] || [];

    var attJerseys = (attIsHome ? (ep.home_jerseys || ep.att_jerseys) : (ep.away_jerseys || ep.att_jerseys)) || [];
    var defJerseys = (attIsHome ? (ep.away_jerseys || ep.def_jerseys) : (ep.home_jerseys || ep.def_jerseys)) || [];

    var ball0 = (ep.ball_coords || ep.ball_tracking)?.[f0] || null;
    var ball1 = (ep.ball_coords || ep.ball_tracking)?.[f1] || null;

    // Interpolate attacking players
    var numAtt = Math.max(attCoords0.length, attCoords1.length);
    var interpolatedAtt = [];
    var attVelocities = [];
    for (var i = 0; i < numAtt; i++) {
      var p0 = attCoords0[i];
      var p1 = attCoords1[i];
      if (isFiniteCoord(p0) && isFiniteCoord(p1)) {
        interpolatedAtt.push([lerp(p0[0], p1[0], alpha), lerp(p0[1], p1[1], alpha)]);
        var dt = (1.0 / this.fps);
        attVelocities.push([(p1[0] - p0[0]) / dt, (p1[1] - p0[1]) / dt]);
      } else if (isFiniteCoord(p0)) {
        // Gap starting: hold sample, do not interpolate to invalid
        interpolatedAtt.push([p0[0], p0[1]]);
        attVelocities.push([0, 0]);
      } else {
        interpolatedAtt.push(null);
        attVelocities.push(null);
      }
    }

    // Interpolate defending players
    var numDef = Math.max(defCoords0.length, defCoords1.length);
    var interpolatedDef = [];
    var defVelocities = [];
    for (var j = 0; j < numDef; j++) {
      var dp0 = defCoords0[j];
      var dp1 = defCoords1[j];
      if (isFiniteCoord(dp0) && isFiniteCoord(dp1)) {
        interpolatedDef.push([lerp(dp0[0], dp1[0], alpha), lerp(dp0[1], dp1[1], alpha)]);
        var vdt = (1.0 / this.fps);
        defVelocities.push([(dp1[0] - dp0[0]) / vdt, (dp1[1] - dp0[1]) / vdt]);
      } else if (isFiniteCoord(dp0)) {
        interpolatedDef.push([dp0[0], dp0[1]]);
        defVelocities.push([0, 0]);
      } else {
        interpolatedDef.push(null);
        defVelocities.push(null);
      }
    }

    // Interpolate ball (strictly independent, no attaching to players)
    var interpolatedBall = null;
    var ballVelocity = null;
    if (isFiniteCoord(ball0) && isFiniteCoord(ball1)) {
      interpolatedBall = [lerp(ball0[0], ball1[0], alpha), lerp(ball0[1], ball1[1], alpha)];
      var bdt = (1.0 / this.fps);
      ballVelocity = [(ball1[0] - ball0[0]) / bdt, (ball1[1] - ball0[1]) / bdt];
    } else if (isFiniteCoord(ball0)) {
      interpolatedBall = [ball0[0], ball0[1]];
      ballVelocity = [0, 0];
    }

    var backlineIndices = Array.isArray(ep.backline_indices) ? ep.backline_indices : [];
    var causalIdx = typeof ep.causal_defender_idx === 'number'
      ? ep.causal_defender_idx
      : (backlineIndices[0] ?? -1);
    var attackerIdx = typeof ep.lead_attacker_idx === 'number' ? ep.lead_attacker_idx : -1;

    // Counterfactual coords if compare mode
    var cfFrame = (ep.cf_def_coords && ep.cf_def_coords[f0])
      ? ep.cf_def_coords[f0]
      : ((ep.cf_tracking && ep.cf_tracking[f0]) ? ep.cf_tracking[f0] : null);

    return {
      f: f0,
      frameFloat: clampedF,
      alpha: alpha,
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
      backlineIndices: backlineIndices,
      causalIdx: causalIdx,
      attackerIdx: attackerIdx,
      cfFrame: cfFrame,
      rawAttCoords: attCoords0,
      rawDefCoords: defCoords0,
      rawBallCoord: ball0
    };
  };

  /**
   * Main Render Method
   */
  TempoPitchReplay.prototype.render = function () {
    if (!this.canvas || !this.ctx) return;
    var bounds = this.getBounds();
    var ctx = this.ctx;
    var W = bounds.W;
    var H = bounds.H;
    var padX = bounds.padX;
    var padY = bounds.padY;
    var fw = bounds.fw;
    var fh = bounds.fh;
    var toX = bounds.toX;
    var toY = bounds.toY;

    // Clear canvas
    ctx.clearRect(0, 0, W, H);

    // 1. Grass Background
    ctx.fillStyle = '#080E09';
    ctx.fillRect(0, 0, W, H);

    // Pitch Turf Area with subtle border glow
    ctx.fillStyle = '#0B130D';
    ctx.fillRect(padX, padY, fw, fh);

    // Mowing Striping Bands
    if (this.layers.turfStripes) {
      if (D3SoccerPitch && typeof D3SoccerPitch.drawTurfStripes === 'function') {
        D3SoccerPitch.drawTurfStripes(ctx, bounds, {
          numStripes: 10,
          stripeColor1: 'rgba(46, 160, 67, 0.022)',
          stripeColor2: 'rgba(46, 160, 67, 0.052)'
        });
      } else {
        for (var s = 0; s < 10; s++) {
          ctx.fillStyle = s % 2 === 0 ? 'rgba(46, 160, 67, 0.022)' : 'rgba(46, 160, 67, 0.052)';
          ctx.fillRect(padX + (s * fw) / 10, padY, fw / 10 + 0.5, fh);
        }
      }
    }

    // Get Interpolated Tracking Context
    var trackCtx = this.getInterpolatedContext(this.currentFrame, this.isPlaying);

    // 2. Pitch Control Heatmap (Under pitch lines & players)
    if (this.layers.control && trackCtx && this.data && this.data.episode_id) {
      this._renderPitchControl(ctx, bounds, trackCtx);
    }

    // 3. Regulation Pitch Markings (D3SoccerPitch geometry)
    if (this.layers.lines) {
      if (D3SoccerPitch && typeof D3SoccerPitch.drawPitchMarkings === 'function') {
        D3SoccerPitch.drawPitchMarkings(ctx, bounds, {
          lineColor: 'rgba(230, 237, 243, 0.32)',
          lineWidth: 1.3,
          goalColor: 'rgba(230, 237, 243, 0.45)'
        });
      } else {
        this._fallbackDrawPitchMarkings(ctx, bounds);
      }
    }

    if (!trackCtx) return;

    // Apply Active Defender Position Override (e.g. dragging or custom)
    var activeCausalPt = this._getActiveCausalPos(trackCtx);
    var factualCausalPt = (trackCtx.causalIdx >= 0 && isFiniteCoord(trackCtx.defCoords[trackCtx.causalIdx]))
      ? trackCtx.defCoords[trackCtx.causalIdx]
      : null;

    // Compute Backline Metrics
    var backlinePts = [];
    trackCtx.backlineIndices.forEach(function (idx) {
      var pt = (idx === trackCtx.causalIdx && isFiniteCoord(activeCausalPt))
        ? activeCausalPt
        : (this.customPositions[idx] || trackCtx.defCoords[idx]);
      if (isFiniteCoord(pt)) {
        backlinePts.push({ idx: idx, x: pt[0], y: pt[1] });
      }
    }, this);

    backlinePts.sort(function (a, b) { return a.y - b.y; });
    var gapInfo = this._computeBacklineGap(backlinePts);

    // 4. Tactical Overlays
    if (this.layers.tactical) {
      this._renderTacticalOverlays(ctx, bounds, trackCtx, backlinePts, gapInfo);
    }

    // 5. Player Movement Trails
    if (this.layers.trails && this.isPlaying) {
      this._renderMovementTrails(ctx, bounds, trackCtx);
    }

    // 6. Players
    if (this.layers.players) {
      this._renderPlayers(ctx, bounds, trackCtx, activeCausalPt, factualCausalPt, gapInfo);
    }

    // 7. Ball (Topmost layer, high contrast white fill with dark outline)
    if (this.layers.ball && isFiniteCoord(trackCtx.ballCoord)) {
      this._renderBall(ctx, bounds, trackCtx.ballCoord);
    }

    // 8. Player Selection Halo & Inspector Tooltip
    if (this.layers.inspector && (this.selectedPlayer || this.hoveredPlayer)) {
      this._renderInspector(ctx, bounds, trackCtx);
    }
  };

  TempoPitchReplay.prototype._renderPitchControl = function (ctx, bounds, trackCtx) {
    if (isFiniteCoord(this.customDefenderPos)) {
      // PPCF pause indicator during drag
      ctx.save();
      ctx.fillStyle = 'rgba(13, 15, 12, 0.85)';
      ctx.fillRect(bounds.padX + 10, bounds.padY + 10, 275, 20);
      ctx.fillStyle = '#D97706';
      ctx.font = "600 10px 'JetBrains Mono', monospace";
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
            ctx.fillStyle = 'rgba(248, 81, 73, ' + Math.min(0.32, (p - 0.5) * 0.6) + ')';
            ctx.fillRect(px, py, cellW + 0.5, cellH + 0.5);
          } else if (p <= 0.45) {
            ctx.fillStyle = 'rgba(46, 160, 67, ' + Math.min(0.28, (0.5 - p) * 0.5) + ')';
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
    if (this.pcSurfaceCache[key]) return;

    this.pcSurfaceCache[key] = { status: 'loading', ppcf: null };
    var qs = 'counterfactual=' + (isCf ? 'true' : 'false') + (scnId ? '&scenario_id=' + encodeURIComponent(scnId) : '');
    fetch('/api/pitch_control/' + encodeURIComponent(epId) + '/' + f + '?' + qs)
      .then(function (res) { return res.ok ? res.json() : null; })
      .then(function (json) {
        if (!json || json.available === false || !Array.isArray(json.ppcf)) {
          self.pcSurfaceCache[key] = { status: 'unavailable', ppcf: null };
        } else {
          self.pcSurfaceCache[key] = {
            status: 'ready',
            ppcf: json.ppcf,
            attAreaM2: json.att_area_m2,
            defAreaM2: json.def_area_m2
          };
          if (!self.isPlaying && self.currentFrame === f) {
            self.render();
          }
        }
      })
      .catch(function () {
        self.pcSurfaceCache[key] = { status: 'error', ppcf: null };
      });
  };

  TempoPitchReplay.prototype._renderTacticalOverlays = function (ctx, bounds, trackCtx, backlinePts, gapInfo) {
    var toX = bounds.toX;
    var toY = bounds.toY;

    // 1. Backline Chain Link
    if (backlinePts.length >= 2) {
      ctx.save();
      ctx.beginPath();
      ctx.moveTo(toX(backlinePts[0].x), toY(backlinePts[0].y));
      for (var i = 1; i < backlinePts.length; i++) {
        ctx.lineTo(toX(backlinePts[i].x), toY(backlinePts[i].y));
      }
      ctx.strokeStyle = 'rgba(46, 160, 67, 0.65)';
      ctx.lineWidth = 1.6;
      ctx.setLineDash([4, 4]);
      ctx.stroke();
      ctx.restore();
    }

    // 2. Max Gap Corridor Highlight
    if (this.layers.gapCorridor && gapInfo && gapInfo.pairA && gapInfo.pairB && gapInfo.maxGap !== null) {
      var pA = gapInfo.pairA;
      var pB = gapInfo.pairB;
      var cAx = toX(pA.x);
      var cAy = toY(pA.y);
      var cBx = toX(pB.x);
      var cBy = toY(pB.y);
      var isWide = gapInfo.maxGap > 6.5;

      ctx.save();
      ctx.fillStyle = isWide ? 'rgba(248, 81, 73, 0.15)' : 'rgba(46, 160, 67, 0.12)';
      ctx.strokeStyle = isWide ? '#F85149' : '#2EA043';
      ctx.lineWidth = 1.8;

      ctx.beginPath();
      ctx.moveTo(cAx, cAy);
      ctx.lineTo(cBx, cBy);
      ctx.stroke();

      // Shaded corridor channel polygon
      var perpX = -(cBy - cAy) * 0.25;
      var perpY = (cBx - cAx) * 0.25;
      ctx.beginPath();
      ctx.moveTo(cAx - perpX, cAy - perpY);
      ctx.lineTo(cBx - perpX, cBy - perpY);
      ctx.lineTo(cBx + perpX, cBy + perpY);
      ctx.lineTo(cAx + perpX, cAy + perpY);
      ctx.closePath();
      ctx.fill();

      // Gap Label
      var midX = (cAx + cBx) / 2;
      var midY = (cAy + cBy) / 2;
      ctx.fillStyle = isWide ? '#FF7B72' : '#7EE787';
      ctx.font = "bold 10px 'JetBrains Mono', monospace";
      ctx.textAlign = 'center';
      ctx.textBaseline = 'bottom';
      ctx.fillText('GAP ' + gapInfo.maxGap.toFixed(1) + 'm', midX, midY - 6);
      ctx.restore();
    }

    // 3. Offside Reference Line (Second deepest defender)
    if (this.layers.offsideLine && backlinePts.length > 0) {
      var sortedX = backlinePts.map(function (p) { return p.x; }).sort(function (a, b) { return b - a; });
      var offsideX = sortedX[1] !== undefined ? sortedX[1] : sortedX[0];
      var offPx = toX(offsideX);

      ctx.save();
      ctx.strokeStyle = 'rgba(88, 166, 255, 0.55)';
      ctx.lineWidth = 1.3;
      ctx.setLineDash([5, 4]);
      ctx.beginPath();
      ctx.moveTo(offPx, bounds.padY);
      ctx.lineTo(offPx, bounds.padY + bounds.fh);
      ctx.stroke();

      ctx.fillStyle = '#58A6FF';
      ctx.font = "600 9.5px 'JetBrains Mono', monospace";
      ctx.fillText('DEF LINE ' + offsideX.toFixed(1) + 'm', offPx + 5, bounds.padY + 14);
      ctx.restore();
    }

    // 4. Zone 14 Aperture Box (Hazard zone outside penalty arc)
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

      ctx.fillStyle = 'rgba(88, 166, 255, 0.08)';
      ctx.fillRect(zMinX, zMinY, zW, zH);
      ctx.strokeStyle = 'rgba(88, 166, 255, 0.35)';
      ctx.lineWidth = 1.2;
      ctx.setLineDash([4, 4]);
      ctx.strokeRect(zMinX, zMinY, zW, zH);

      ctx.fillStyle = '#58A6FF';
      ctx.font = "600 9.5px 'JetBrains Mono', monospace";
      ctx.textAlign = 'center';
      ctx.fillText('ZONE 14', zMinX + zW / 2, zMinY + 16);
      ctx.restore();
    }
  };

  TempoPitchReplay.prototype._renderMovementTrails = function (ctx, bounds, trackCtx) {
    if (!this.data) return;
    var ep = this.data;
    var toX = bounds.toX;
    var toY = bounds.toY;
    var f = trackCtx.f;
    var attIsHome = (ep.attacking_team || 'Home') === 'Home';
    var attFrames = attIsHome ? (ep.home_coords || ep.att_tracking) : (ep.away_coords || ep.att_tracking);
    var defFrames = attIsHome ? (ep.away_coords || ep.def_tracking) : (ep.home_coords || ep.def_tracking);

    ctx.save();
    for (var step = 1; step <= 3; step++) {
      var prevF = Math.max(0, f - step * 2);
      var alpha = (4 - step) * 0.12;

      // Causal Defender Trail
      if (trackCtx.causalIdx >= 0 && defFrames && defFrames[prevF]) {
        var ptDef = defFrames[prevF][trackCtx.causalIdx];
        if (isFiniteCoord(ptDef)) {
          ctx.beginPath();
          ctx.arc(toX(ptDef[0]), toY(ptDef[1]), 5, 0, Math.PI * 2);
          ctx.fillStyle = 'rgba(88, 166, 255, ' + alpha + ')';
          ctx.fill();
        }
      }

      // Striker / Lead Attacker Trail
      if (trackCtx.attackerIdx >= 0 && attFrames && attFrames[prevF]) {
        var ptAtt = attFrames[prevF][trackCtx.attackerIdx];
        if (isFiniteCoord(ptAtt)) {
          ctx.beginPath();
          ctx.arc(toX(ptAtt[0]), toY(ptAtt[1]), 5, 0, Math.PI * 2);
          ctx.fillStyle = 'rgba(248, 81, 73, ' + alpha + ')';
          ctx.fill();
        }
      }
    }
    ctx.restore();
  };

  TempoPitchReplay.prototype._renderPlayers = function (ctx, bounds, trackCtx, activeCausalPt, factualCausalPt, gapInfo) {
    var toX = bounds.toX;
    var toY = bounds.toY;
    var isWide = gapInfo && gapInfo.maxGap !== null && gapInfo.maxGap > 6.5;

    // Attacking Players (Red discs)
    trackCtx.attCoords.forEach(function (pt, idx) {
      if (!isFiniteCoord(pt)) return;
      var px = toX(pt[0]);
      var py = toY(pt[1]);
      var jersey = trackCtx.attJerseys[idx] || String(idx + 1);
      var isLead = (idx === trackCtx.attackerIdx);

      ctx.save();
      ctx.beginPath();
      ctx.arc(px, py, isLead ? 8.5 : 7.5, 0, Math.PI * 2);
      ctx.fillStyle = '#2A1016';
      ctx.fill();
      ctx.strokeStyle = isLead ? '#FF7B72' : '#F85149';
      ctx.lineWidth = isLead ? 2.2 : 1.8;
      ctx.stroke();

      ctx.fillStyle = '#FFFFFF';
      ctx.font = "bold 8.5px 'JetBrains Mono', monospace";
      ctx.textAlign = 'center';
      ctx.textBaseline = 'middle';
      ctx.fillText(jersey, px, py);

      if (isLead) {
        ctx.fillStyle = '#FF7B72';
        ctx.font = "600 8.5px 'JetBrains Mono', monospace";
        ctx.fillText('ATT #' + jersey, px, py - 13);
      }
      ctx.restore();
    });

    // Defending Players (Green discs, Causal highlighted)
    trackCtx.defCoords.forEach(function (pt, idx) {
      var isCausal = (idx === trackCtx.causalIdx);
      var currPt = (isCausal && isFiniteCoord(activeCausalPt))
        ? activeCausalPt
        : (this.customPositions[idx] || pt);
      if (!isFiniteCoord(currPt)) return;

      var px = toX(currPt[0]);
      var py = toY(currPt[1]);
      var jersey = trackCtx.defJerseys[idx] || String(idx + 1);

      ctx.save();
      if (isCausal) {
        // Counterfactual displacement dashed connector
        if ((isFiniteCoord(this.customDefenderPos) || this.counterfactualMode) && isFiniteCoord(factualCausalPt)) {
          var fpx = toX(factualCausalPt[0]);
          var fpy = toY(factualCausalPt[1]);
          ctx.strokeStyle = 'rgba(248, 81, 73, 0.55)';
          ctx.lineWidth = 1.4;
          ctx.setLineDash([3, 3]);
          ctx.beginPath();
          ctx.moveTo(fpx, fpy);
          ctx.lineTo(px, py);
          ctx.stroke();
          ctx.setLineDash([]);

          ctx.beginPath();
          ctx.arc(fpx, fpy, 6, 0, Math.PI * 2);
          ctx.fillStyle = 'rgba(248, 81, 73, 0.2)';
          ctx.fill();
          ctx.stroke();
        }

        // Causal Defender Outer Halo Ring
        ctx.beginPath();
        ctx.arc(px, py, 13, 0, Math.PI * 2);
        ctx.strokeStyle = isWide ? 'rgba(248, 81, 73, 0.45)' : 'rgba(201, 240, 181, 0.45)';
        ctx.lineWidth = 2.5;
        ctx.stroke();

        // Main Disc
        ctx.beginPath();
        ctx.arc(px, py, 8.5, 0, Math.PI * 2);
        ctx.fillStyle = isWide ? '#2A1016' : '#0F2416';
        ctx.fill();
        ctx.strokeStyle = isWide ? '#FF3B30' : '#C9F0B1';
        ctx.lineWidth = 2.2;
        ctx.stroke();

        ctx.fillStyle = '#FFFFFF';
        ctx.font = "bold 9px 'JetBrains Mono', monospace";
        ctx.textAlign = 'center';
        ctx.textBaseline = 'middle';
        ctx.fillText(jersey, px, py);

        ctx.fillStyle = isWide ? '#FF7B72' : '#C9F0B1';
        ctx.font = "bold 9px 'JetBrains Mono', monospace";
        ctx.fillText('DEF #' + jersey + (isWide ? ' [RISK]' : ' [HELD]'), px, py - 16);
      } else {
        // Standard Defender
        ctx.beginPath();
        ctx.arc(px, py, 7.5, 0, Math.PI * 2);
        ctx.fillStyle = '#0D2316';
        ctx.fill();
        ctx.strokeStyle = '#2EA043';
        ctx.lineWidth = 1.8;
        ctx.stroke();

        ctx.fillStyle = '#E6EDF3';
        ctx.font = "bold 8.5px 'JetBrains Mono', monospace";
        ctx.textAlign = 'center';
        ctx.textBaseline = 'middle';
        ctx.fillText(jersey, px, py);
      }
      ctx.restore();
    }, this);
  };

  /**
   * Match Ball Rendering:
   * Crisp white fill (#FFFFFF) with sharp dark contrast stroke (#111827, 1.5px).
   * Rendered on topmost layer so it is never occluded or smudged.
   */
  TempoPitchReplay.prototype._renderBall = function (ctx, bounds, ballPt) {
    var bx = bounds.toX(ballPt[0]);
    var by = bounds.toY(ballPt[1]);

    ctx.save();
    ctx.beginPath();
    ctx.arc(bx, by, 4.5, 0, Math.PI * 2);
    ctx.fillStyle = '#FFFFFF';
    ctx.fill();
    ctx.strokeStyle = '#111827';
    ctx.lineWidth = 1.5;
    ctx.stroke();

    // Subtle inner specular tick
    ctx.beginPath();
    ctx.arc(bx - 1.2, by - 1.2, 1.2, 0, Math.PI * 2);
    ctx.fillStyle = 'rgba(255, 255, 255, 0.9)';
    ctx.fill();
    ctx.restore();
  };

  TempoPitchReplay.prototype._renderInspector = function (ctx, bounds, trackCtx) {
    var target = this.selectedPlayer || this.hoveredPlayer;
    if (!target) return;

    var coords = (target.team === 'att' ? trackCtx.attCoords : trackCtx.defCoords)[target.index];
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
    // Selection Halo Ring
    ctx.beginPath();
    ctx.arc(px, py, 14, 0, Math.PI * 2);
    ctx.strokeStyle = '#38BDF8';
    ctx.lineWidth = 2.0;
    ctx.stroke();

    // Floating telemetry pill
    var label = (target.team === 'att' ? 'ATT #' : 'DEF #') + jersey + '  ' + speed + '  dist ' + distToBall;
    ctx.font = "600 10px 'JetBrains Mono', monospace";
    var tw = ctx.measureText(label).width;
    var pillX = Math.max(bounds.padX + 5, Math.min(bounds.padX + bounds.fw - tw - 16, px - tw / 2 - 8));
    var pillY = py > bounds.padY + 45 ? py - 26 : py + 22;

    ctx.fillStyle = 'rgba(11, 15, 20, 0.92)';
    ctx.strokeStyle = '#38BDF8';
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

  TempoPitchReplay.prototype._fallbackDrawPitchMarkings = function (ctx, bounds) {
    var padX = bounds.padX;
    var padY = bounds.padY;
    var fw = bounds.fw;
    var fh = bounds.fh;

    ctx.save();
    ctx.strokeStyle = 'rgba(230, 237, 243, 0.32)';
    ctx.lineWidth = 1.3;

    ctx.strokeRect(padX, padY, fw, fh);
    ctx.beginPath();
    ctx.moveTo(padX + fw / 2, padY);
    ctx.lineTo(padX + fw / 2, padY + fh);
    ctx.stroke();

    ctx.beginPath();
    ctx.arc(padX + fw / 2, padY + fh / 2, fh * 0.1345, 0, Math.PI * 2);
    ctx.stroke();

    ctx.strokeRect(padX, padY + fh * 0.2035, fw * 0.157, fh * 0.593);
    ctx.strokeRect(padX + fw * 0.843, padY + fh * 0.2035, fw * 0.157, fh * 0.593);
    ctx.strokeRect(padX, padY + fh * 0.365, fw * 0.052, fh * 0.27);
    ctx.strokeRect(padX + fw * 0.948, padY + fh * 0.365, fw * 0.052, fh * 0.27);
    ctx.restore();
  };

  /**
   * Playback Controls
   */
  TempoPitchReplay.prototype.play = function () {
    if (this.isPlaying || !this.data) return;
    this.isPlaying = true;
    this.lastTick = performance.now();
    var self = this;

    function loop(now) {
      if (!self.isPlaying) return;
      var dt = (now - self.lastTick) / 1000;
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
    this.isPlaying = false;
    if (this.animId) {
      cancelAnimationFrame(this.animId);
      this.animId = null;
    }
    // Snap to exact discrete frame on pause
    this.currentFrame = Math.floor(this.currentFrame);
    this.render();
    this._notifyFrameChange(false);
    if (this.onPlaybackStateChange) this.onPlaybackStateChange(false);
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
      if (nextF > self.loopBounds.end) nextF = self.loopBounds.start;
      if (nextF < self.loopBounds.start) nextF = self.loopBounds.end;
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

  /**
   * Pointer & Keyboard Interactions
   */
  TempoPitchReplay.prototype.initEvents = function () {
    if (!this.canvas) return;
    this.canvas.addEventListener('pointerdown', this._handlePointerDown);
    this.canvas.addEventListener('pointermove', this._handlePointerMove);
    window.addEventListener('pointerup', this._handlePointerUp);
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
    window.removeEventListener('pointerup', this._handlePointerUp);
  };

  TempoPitchReplay.prototype._findPlayerAt = function (canvasX, canvasY) {
    var trackCtx = this.getInterpolatedContext(this.currentFrame, false);
    if (!trackCtx) return null;
    var bounds = this.getBounds();
    var toX = bounds.toX;
    var toY = bounds.toY;
    var hitRadius = 14;

    // Check Defending players
    for (var i = 0; i < trackCtx.defCoords.length; i++) {
      var pt = (i === trackCtx.causalIdx && isFiniteCoord(this.customDefenderPos))
        ? this.customDefenderPos
        : (this.customPositions[i] || trackCtx.defCoords[i]);
      if (isFiniteCoord(pt)) {
        var dx = toX(pt[0]) - canvasX;
        var dy = toY(pt[1]) - canvasY;
        if (dx * dx + dy * dy <= hitRadius * hitRadius) {
          return { team: 'def', index: i, coords: pt };
        }
      }
    }

    // Check Attacking players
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

  TempoPitchReplay.prototype._onPointerDown = function (e) {
    var rect = this.canvas.getBoundingClientRect();
    var cx = e.clientX - rect.left;
    var cy = e.clientY - rect.top;

    var hit = this._findPlayerAt(cx, cy);
    if (hit) {
      this.selectedPlayer = hit;
      if (hit.team === 'def') {
        this.dragTarget = hit;
      }
      if (this.onPlayerSelect) this.onPlayerSelect(hit);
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
      this.customPositions[this.dragTarget.index] = pt;

      var trackCtx = this.getInterpolatedContext(this.currentFrame, false);
      if (trackCtx && this.dragTarget.index === trackCtx.causalIdx) {
        this.customDefenderPos = pt;
      }

      if (this.onDefenderDrag) {
        this.onDefenderDrag(this.dragTarget.index, pt);
      }
      this.render();
      return;
    }

    var hover = this._findPlayerAt(cx, cy);
    if (hover !== this.hoveredPlayer) {
      this.hoveredPlayer = hover;
      this.canvas.style.cursor = hover ? (hover.team === 'def' ? 'grab' : 'pointer') : 'default';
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
      this.togglePlay();
    } else if (e.code === 'ArrowLeft') {
      e.preventDefault();
      this.step(-1);
    } else if (e.code === 'ArrowRight') {
      e.preventDefault();
      this.step(1);
    } else if (e.code === 'Home') {
      e.preventDefault();
      this.seek(0);
    } else if (e.key === '[') {
      var speeds = [0.25, 0.5, 1.0, 1.5, 2.0];
      var idx = speeds.indexOf(this.playSpeed);
      if (idx > 0) this.setSpeed(speeds[idx - 1]);
    } else if (e.key === ']') {
      var speedsUp = [0.25, 0.5, 1.0, 1.5, 2.0];
      var sIdx = speedsUp.indexOf(this.playSpeed);
      if (sIdx >= 0 && sIdx < speedsUp.length - 1) this.setSpeed(speedsUp[sIdx + 1]);
    }
  };

  return TempoPitchReplay;
});
