/**
 * TEMPO — Tactical Workstation Engine (matches.js)
 * Connected to /api/episodes and /api/episode/{id}.
 * Renders 25 FPS tracking coordinates with proper attacking/defending team resolution,
 * [frame][defender][xy] counterfactual shape handling, and honest observed/modelled metrics.
 */
(() => {
  'use strict';

  const $ = (s, root = document) => root.querySelector(s);
  const $$ = (s, root = document) => [...root.querySelectorAll(s)];
  const icon = name => `<svg class="icon"><use href="#i-${name}"/></svg>`;

  function isFiniteCoord(pt) {
    return Array.isArray(pt) && pt.length >= 2 && Number.isFinite(pt[0]) && Number.isFinite(pt[1]);
  }

  function fmtClock(sec) {
    if (!Number.isFinite(sec)) return '—';
    const mins = Math.floor(sec / 60);
    const rem = sec - mins * 60;
    return `${String(mins).padStart(2, '0')}:${rem.toFixed(1).padStart(4, '0')}`;
  }

  function toast(title, msg) {
    const reg = $('#toastRegion');
    if (!reg) return;
    const t = document.createElement('div');
    t.className = 'toast';
    const titleEl = document.createElement('div');
    titleEl.className = 'toast-title';
    titleEl.textContent = title;
    t.appendChild(titleEl);
    if (msg) {
      const msgEl = document.createElement('div');
      msgEl.className = 'toast-msg';
      msgEl.textContent = msg;
      t.appendChild(msgEl);
    }
    reg.appendChild(t);
    setTimeout(() => {
      t.style.opacity = '0';
      t.style.transform = 'translateY(8px)';
      setTimeout(() => t.remove(), 250);
    }, 2800);
  }

  const state = {
    episodes: [],
    activeEpisodeId: null,
    data: null,
    currentFrame: 0,
    totalFrames: 0,
    isPlaying: false,
    playSpeed: 1.0,
    animId: null,
    lastTick: 0,
    mode: 'tactical', // 'tactical' (factual), 'compare' (fixed-context CF), 'sequence' (lead window)
    customDefenderPos: null, // [x, y] local geometric override when dragging or sliding
    isDragging: false,
    pcSurfaceCache: {}, // `${epId}:${f}:${cf}:${scnId}` -> ppcf grid
    activeScenario: null,
    scenarioFetchSeq: 0,
    episodeLoadSeq: 0,
    requestedEpisodeId: null,
    fetchSlot: window.TempoUI ? window.TempoUI.createAbortControllerSlot() : null,
    activeTrapCleanup: null,
    replay: null,
    layers: {
      players: true,
      labels: true,
      movement: true,
      channels: true,
      control: false,
      voronoi: false,
      line: true
    }
  };

  const canvas = $('#pitchCanvas');
  const c = canvas ? canvas.getContext('2d') : null;

  function initPitchReplay() {
    if (state.replay || !canvas) return;
    if (typeof TempoPitchReplay !== 'function') return;

    state.replay = new TempoPitchReplay({
      canvas: canvas,
      initialFrame: state.currentFrame,
      initialSpeed: state.playSpeed,
      dragCausalOnly: true,
      layers: {
        players: state.layers.players,
        labels: state.layers.labels,
        tactical: state.layers.channels || state.layers.line,
        gapCorridor: state.layers.channels,
        offsideLine: state.layers.line,
        control: state.layers.control,
        voronoi: state.layers.voronoi,
        trails: state.layers.movement,
        ballTrail: state.layers.movement,
        lines: true,
        turfStripes: true,
        inspector: true
      },
      onFrameChange: function (frameIdx, timeSec, frameFloat) {
        state.currentFrame = frameFloat;
        updateTelemetry();
      },
      onDefenderDrag: function (defIdx, newPos) {
        state.customDefenderPos = newPos;
        const slider = $('#anchorSlider');
        const sliderOut = $('#anchorValue');
        if (slider && document.activeElement !== slider) slider.value = newPos[0].toFixed(1);
        if (sliderOut) sliderOut.textContent = `${newPos[0].toFixed(1)} m`;
        updateTelemetry();
      },
      onPlaybackStateChange: function (isPlaying) {
        state.isPlaying = isPlaying;
        const btn = $('#playTimelineBtn');
        if (btn) {
          btn.innerHTML = isPlaying ? icon('pause') : icon('play');
          btn.setAttribute('aria-label', isPlaying ? 'Pause timeline' : 'Preview timeline');
        }
      }
    });
  }

  /**
   * Resolves attacking and defending team arrays/jerseys dynamically from episode metadata.
   */
  function getTeamContext(ep, frameIdx) {
    if (!ep) return null;
    const attIsHome = (ep.attacking_team || 'Home') === 'Home';
    const attFrames = attIsHome ? (ep.home_coords || []) : (ep.away_coords || []);
    const defFrames = attIsHome ? (ep.away_coords || []) : (ep.home_coords || []);
    const attJerseys = attIsHome ? (ep.home_jerseys || []) : (ep.away_jerseys || []);
    const defJerseys = attIsHome ? (ep.away_jerseys || []) : (ep.home_jerseys || []);

    const f = Math.max(0, Math.min(frameIdx, Math.max(0, (ep.total_frames || defFrames.length) - 1)));
    const rawAttCoords = attFrames[f] || [];
    const defCoords = defFrames[f] || [];
    const hasActiveScn = Boolean(state.activeScenario && state.activeScenario.episode_id === ep.episode_id);
    const scnCoords = (hasActiveScn && state.activeScenario.modified_def_coords)
      ? state.activeScenario.modified_def_coords[f]
      : null;
    const scnAttCoords = (hasActiveScn && state.activeScenario.modified_att_coords)
      ? state.activeScenario.modified_att_coords[f]
      : null;
    const attCoords = (state.mode === 'compare' && scnAttCoords) ? scnAttCoords : rawAttCoords;
    const cfFrame = scnCoords || ((ep.cf_def_coords && ep.cf_def_coords[f]) ? ep.cf_def_coords[f] : null);
    const ballPt = (ep.ball_coords && ep.ball_coords[f]) || null;

    const causalIdx = (typeof ep.causal_defender_idx === 'number' && ep.causal_defender_idx >= 0 && ep.causal_defender_idx < defCoords.length)
      ? ep.causal_defender_idx
      : -1;

    const backlineIndices = Array.isArray(ep.backline_indices)
      ? ep.backline_indices.filter(idx => typeof idx === 'number' && idx >= 0 && idx < defCoords.length)
      : [];

    // Resolve shooter/primary attacker index from ep.meta.player (e.g. "Player10" -> "10")
    let attackerIdx = -1;
    const playerTag = ep.meta && ep.meta.player ? String(ep.meta.player) : '';
    const jerseyMatch = playerTag.match(/\d+/);
    if (jerseyMatch) {
      attackerIdx = attJerseys.findIndex(j => String(j) === jerseyMatch[0]);
    }

    return {
      f,
      attIsHome,
      attFrames,
      defFrames,
      attCoords,
      defCoords,
      attJerseys,
      defJerseys,
      cfFrame,
      ballPt,
      causalIdx,
      backlineIndices,
      attackerIdx
    };
  }

  /**
   * Computes max 2D Euclidean distance (m) between y-sorted valid backline defenders
   * matching the backend definition in scm_domino.compute_backline_gap_m.
   */
  function computeBacklineGapAndPair(defCoords, backlineIndices, causalIdx, activeCausalPt) {
    const pts = [];
    for (const idx of backlineIndices) {
      const pt = (idx === causalIdx && isFiniteCoord(activeCausalPt)) ? activeCausalPt : defCoords[idx];
      if (isFiniteCoord(pt)) {
        pts.push({ idx, x: pt[0], y: pt[1] });
      }
    }
    if (pts.length < 2) return { maxGap: null, pairA: null, pairB: null, backlinePts: pts };
    pts.sort((a, b) => a.y - b.y);
    let maxGap = -1;
    let pairA = null;
    let pairB = null;
    for (let i = 0; i < pts.length - 1; i++) {
      const d = Math.hypot(pts[i + 1].x - pts[i].x, pts[i + 1].y - pts[i].y);
      if (d > maxGap) {
        maxGap = d;
        pairA = pts[i];
        pairB = pts[i + 1];
      }
    }
    return { maxGap: maxGap >= 0 ? maxGap : null, pairA, pairB, backlinePts: pts };
  }

  function getActiveCausalPos(ctx) {
    if (!ctx || ctx.causalIdx < 0) return null;
    const factual = isFiniteCoord(ctx.defCoords[ctx.causalIdx]) ? ctx.defCoords[ctx.causalIdx] : null;
    if (isFiniteCoord(state.customDefenderPos)) {
      return state.customDefenderPos;
    }
    if (state.mode === 'compare' && ctx.cfFrame && isFiniteCoord(ctx.cfFrame[ctx.causalIdx])) {
      return ctx.cfFrame[ctx.causalIdx];
    }
    return factual;
  }

  function getPitchBounds() {
    const L = (state.data && state.data.pitch_dims && state.data.pitch_dims.length) || 105.0;
    const W_m = (state.data && state.data.pitch_dims && state.data.pitch_dims.width) || 68.0;
    if (!canvas) return { L, W_m, W: 720, H: 450, padX: 30, padY: 30, fw: 660, fh: 390, toX: x => x, toY: y => y, fromX: x => x, fromY: y => y };
    const W = Math.max(320, canvas.clientWidth || 720);
    const H = W / (L / W_m);
    const padX = W * 0.045;
    const padY = H * 0.075;
    const fw = W - 2 * padX;
    const fh = H - 2 * padY;
    return {
      L, W_m, W, H, padX, padY, fw, fh,
      toX: x => padX + (x / L) * fw,
      toY: y => padY + ((W_m - y) / W_m) * fh,
      fromX: px => Math.max(0, Math.min(L, ((px - padX) / fw) * L)),
      fromY: py => Math.max(0, Math.min(W_m, W_m - ((py - padY) / fh) * W_m))
    };
  }

  function fitCanvas() {
    if (!canvas || !c) return;
    if (state.replay) {
      state.replay.resize();
      return;
    }
    const bounds = getPitchBounds();
    const dpr = Math.min(window.devicePixelRatio || 1, 2);
    canvas.width = Math.round(bounds.W * dpr);
    canvas.height = Math.round(bounds.H * dpr);
    canvas.style.height = bounds.H + 'px';
    c.setTransform(dpr, 0, 0, dpr, 0, 0);
    drawPitch();
  }

  async function ensurePitchControlGrid(epId, f, isCf) {
    const scnId = (isCf && state.activeScenario && state.activeScenario.episode_id === epId)
      ? state.activeScenario.scenario_id
      : null;
    const key = `${epId}:${f}:${isCf ? 1 : 0}:${scnId || 'base'}`;
    const existing = state.pcSurfaceCache[key];
    if (existing && (existing.status === 'loading' || existing.status === 'ready' || existing.status === 'unavailable')) {
      return existing;
    }
    state.pcSurfaceCache[key] = { status: 'loading', ppcf: null };
    try {
      const qs = `counterfactual=${isCf ? 'true' : 'false'}${scnId ? `&scenario_id=${encodeURIComponent(scnId)}` : ''}`;
      const res = await fetch(`/api/pitch_control/${encodeURIComponent(epId)}/${f}?${qs}`);
      if (!res.ok) {
        state.pcSurfaceCache[key] = { status: 'error', ppcf: null };
      } else {
        const json = await res.json();
        if (json.available === false || !Array.isArray(json.ppcf)) {
          state.pcSurfaceCache[key] = {
            status: 'unavailable',
            ppcf: null,
            metaStatus: json.status || 'unavailable'
          };
        } else {
          state.pcSurfaceCache[key] = {
            status: 'ready',
            ppcf: json.ppcf,
            attAreaM2: json.att_area_m2,
            defAreaM2: json.def_area_m2,
            spatialAuthority: Boolean(json.spatial_authority),
            modelVersion: json.model_version || null,
            scenarioId: json.scenario_id || null
          };
        }
      }
    } catch (err) {
      console.warn('Pitch control fetch failed:', err);
      state.pcSurfaceCache[key] = { status: 'error', ppcf: null };
    }
    const curScnId = (isCf && state.activeScenario && state.activeScenario.episode_id === epId)
      ? state.activeScenario.scenario_id
      : null;
    // Ignore stale response if user navigated to another episode/frame/mode/scenario while fetching
    if (state.activeEpisodeId === epId && Math.floor(state.currentFrame) === f && (state.mode === 'compare') === isCf && curScnId === scnId) {
      drawPitch();
    }
    return state.pcSurfaceCache[key];
  }

  function drawPitch() {
    if (!canvas || !c) return;
    if (state.replay) {
      state.replay.layers.players = state.layers.players;
      state.replay.layers.labels = state.layers.labels;
      state.replay.layers.tactical = state.layers.channels || state.layers.line;
      state.replay.layers.gapCorridor = state.layers.channels;
      state.replay.layers.offsideLine = state.layers.line;
      state.replay.layers.control = state.layers.control;
      state.replay.layers.voronoi = state.layers.voronoi;
      state.replay.layers.trails = state.layers.movement;
      state.replay.layers.ballTrail = state.layers.movement;
      state.replay.counterfactualMode = (state.mode === 'compare');
      state.replay.mode = (state.mode === 'sequence') ? 'sequence' : 'full';
      state.replay.activeScenario = state.activeScenario;
      state.replay.customDefenderPos = state.customDefenderPos;
      state.replay.currentFrame = state.currentFrame;
      state.replay.render();
      return;
    }
    const bounds = getPitchBounds();
    const { W, H, padX, padY, fw, fh, toX, toY } = bounds;

    c.clearRect(0, 0, W, H);
    c.fillStyle = '#08100A';
    c.fillRect(0, 0, W, H);

    for (let i = 0; i < 10; i++) {
      c.fillStyle = i % 2 === 0 ? 'rgba(46, 160, 67, 0.025)' : 'rgba(46, 160, 67, 0.055)';
      c.fillRect(padX + (i * fw) / 10, padY, fw / 10, fh);
    }

    c.strokeStyle = 'rgba(230, 237, 243, 0.28)';
    c.lineWidth = 1.2;
    c.strokeRect(padX, padY, fw, fh);

    c.beginPath();
    c.moveTo(padX + fw / 2, padY);
    c.lineTo(padX + fw / 2, padY + fh);
    c.stroke();

    c.beginPath();
    c.arc(padX + fw / 2, padY + fh / 2, fh * 0.15, 0, Math.PI * 2);
    c.stroke();

    c.strokeRect(padX, padY + fh * 0.20, fw * 0.16, fh * 0.60);
    c.strokeRect(padX, padY + fh * 0.35, fw * 0.055, fh * 0.30);
    c.strokeRect(padX + fw * 0.84, padY + fh * 0.20, fw * 0.16, fh * 0.60);
    c.strokeRect(padX + fw * 0.945, padY + fh * 0.35, fw * 0.055, fh * 0.30);

    c.strokeRect(padX - 5, padY + fh * 0.42, 5, fh * 0.16);
    c.strokeRect(padX + fw, padY + fh * 0.42, 5, fh * 0.16);

    c.fillStyle = 'rgba(230, 237, 243, 0.4)';
    c.beginPath();
    c.arc(padX + fw * 0.11, padY + fh * 0.5, 2, 0, Math.PI * 2);
    c.arc(padX + fw * 0.89, padY + fh * 0.5, 2, 0, Math.PI * 2);
    c.fill();

    if (!state.data) return;

    const ctx = getTeamContext(state.data, Math.floor(state.currentFrame));
    if (!ctx) return;

    const factualCausalPt = (ctx.causalIdx >= 0 && isFiniteCoord(ctx.defCoords[ctx.causalIdx]))
      ? ctx.defCoords[ctx.causalIdx]
      : null;
    const activeCausalPt = getActiveCausalPos(ctx);
    const { maxGap, pairA, pairB, backlinePts } = computeBacklineGapAndPair(
      ctx.defCoords,
      ctx.backlineIndices,
      ctx.causalIdx,
      activeCausalPt
    );

    // 1. Pitch Control Heatmap Layer (authoritative backend PPCF endpoint)
    if (state.layers.control && state.activeEpisodeId) {
      if (isFiniteCoord(state.customDefenderPos)) {
        c.save();
        c.fillStyle = 'rgba(13, 15, 12, 0.85)';
        c.fillRect(padX + 10, padY + 10, 295, 22);
        c.fillStyle = '#D97706';
        c.font = "600 10px 'JetBrains Mono', monospace";
        c.fillText('PPCF paused during manual drag preview', padX + 18, padY + 24);
        c.restore();
      } else {
        const useCf = state.mode === 'compare';
        const scnId = (useCf && state.activeScenario && state.activeScenario.episode_id === state.activeEpisodeId)
          ? state.activeScenario.scenario_id
          : null;
        const cacheKey = `${state.activeEpisodeId}:${ctx.f}:${useCf ? 1 : 0}:${scnId || 'base'}`;
        const entry = state.pcSurfaceCache[cacheKey];
        if (!entry) {
          ensurePitchControlGrid(state.activeEpisodeId, ctx.f, useCf);
        } else if (entry.status === 'ready' && Array.isArray(entry.ppcf) && entry.ppcf.length > 0 && Array.isArray(entry.ppcf[0])) {
          const grid = entry.ppcf;
          const ny = grid.length;
          const nx = grid[0].length;
          const cellW = fw / nx;
          const cellH = fh / ny;
          c.save();
          for (let r = 0; r < ny; r++) {
            for (let col = 0; col < nx; col++) {
              const p = grid[r][col];
              const py = padY + fh - (r + 1) * cellH;
              const px = padX + col * cellW;
              if (p >= 0.55) {
                c.fillStyle = `rgba(248, 81, 73, ${Math.min(0.32, (p - 0.5) * 0.6)})`;
                c.fillRect(px, py, cellW + 0.5, cellH + 0.5);
              } else if (p <= 0.45) {
                c.fillStyle = `rgba(46, 160, 67, ${Math.min(0.28, (0.5 - p) * 0.5)})`;
                c.fillRect(px, py, cellW + 0.5, cellH + 0.5);
              }
            }
          }
          c.restore();
        } else if (entry.status === 'unavailable' || entry.status === 'error') {
          c.save();
          c.fillStyle = 'rgba(13, 15, 12, 0.85)';
          c.fillRect(padX + 10, padY + 10, 225, 22);
          c.fillStyle = '#9AA4B2';
          c.font = "600 10px 'JetBrains Mono', monospace";
          c.fillText(entry.status === 'unavailable' ? 'PPCF unavailable at frame' : 'PPCF surface fetch failed', padX + 18, padY + 24);
          c.restore();
        }
      }
    }

    // 2. Backline Gap Layer
    if (state.layers.channels && pairA && pairB && maxGap !== null) {
      c.save();
      const aX = toX(pairA.x);
      const aY = toY(pairA.y);
      const bX = toX(pairB.x);
      const bY = toY(pairB.y);
      const isWide = maxGap > 6.5;

      c.fillStyle = isWide ? 'rgba(248, 81, 73, 0.16)' : 'rgba(46, 160, 67, 0.14)';
      c.strokeStyle = isWide ? '#FF3B30' : '#C9F0B1';
      c.lineWidth = 1.6;
      c.setLineDash([4, 4]);

      c.beginPath();
      c.moveTo(aX, aY);
      c.lineTo(bX, bY);
      c.lineTo(bX - 38, bY);
      c.lineTo(aX - 38, aY);
      c.closePath();
      c.fill();
      c.stroke();
      c.setLineDash([]);

      const midX = (aX + bX) / 2;
      const midY = (aY + bY) / 2;
      c.fillStyle = '#0D0F0C';
      c.strokeStyle = isWide ? '#FF3B30' : '#C9F0B1';
      c.lineWidth = 1;
      c.beginPath();
      c.roundRect(midX - 42, midY - 10, 84, 20, 4);
      c.fill();
      c.stroke();

      c.fillStyle = isWide ? '#FF3B30' : '#C9F0B1';
      c.font = "bold 9.5px 'JetBrains Mono', monospace";
      c.textAlign = 'center';
      c.textBaseline = 'middle';
      c.fillText(`GAP ${maxGap.toFixed(1)}m`, midX, midY);
      c.restore();
    }

    // 3. Defensive Chain & Second-Deepest Defender Reference Line
    if (state.layers.line && backlinePts.length >= 2) {
      c.save();
      c.lineWidth = 1.8;
      c.strokeStyle = (maxGap !== null && maxGap > 6.5) ? 'rgba(248, 81, 73, 0.7)' : 'rgba(46, 160, 67, 0.7)';
      c.beginPath();
      c.moveTo(toX(backlinePts[0].x), toY(backlinePts[0].y));
      for (let i = 1; i < backlinePts.length; i++) {
        c.lineTo(toX(backlinePts[i].x), toY(backlinePts[i].y));
      }
      c.stroke();

      const defDepths = backlinePts.map(p => p.x).sort((a, b) => b - a);
      const lineX = defDepths[1] !== undefined ? defDepths[1] : defDepths[0];
      const linePx = toX(lineX);

      c.strokeStyle = '#58A6FF';
      c.lineWidth = 1.3;
      c.setLineDash([5, 5]);
      c.beginPath();
      c.moveTo(linePx, padY);
      c.lineTo(linePx, padY + fh);
      c.stroke();
      c.setLineDash([]);

      c.fillStyle = '#0D0F0C';
      c.strokeStyle = '#58A6FF';
      c.lineWidth = 1;
      c.beginPath();
      c.roundRect(linePx - 54, padY + 8, 108, 20, 4);
      c.fill();
      c.stroke();

      c.fillStyle = '#58A6FF';
      c.font = "bold 9px 'JetBrains Mono', monospace";
      c.textAlign = 'center';
      c.textBaseline = 'middle';
      c.fillText(`DEF LINE ${lineX.toFixed(1)}m`, linePx, padY + 18);
      c.restore();
    }

    // 4. Movement Vectors Layer
    if (state.layers.movement) {
      c.save();
      const prevF = Math.max(0, ctx.f - 4);
      const prevDef = ctx.defFrames[prevF] || [];
      const prevAtt = ctx.attFrames[prevF] || [];

      if (ctx.causalIdx >= 0 && isFiniteCoord(prevDef[ctx.causalIdx]) && isFiniteCoord(activeCausalPt)) {
        c.strokeStyle = '#58A6FF';
        c.lineWidth = 1.6;
        c.beginPath();
        c.moveTo(toX(prevDef[ctx.causalIdx][0]), toY(prevDef[ctx.causalIdx][1]));
        c.lineTo(toX(activeCausalPt[0]), toY(activeCausalPt[1]));
        c.stroke();
      }

      if (ctx.attackerIdx >= 0 && isFiniteCoord(prevAtt[ctx.attackerIdx]) && isFiniteCoord(ctx.attCoords[ctx.attackerIdx])) {
        c.strokeStyle = '#F85149';
        c.lineWidth = 1.6;
        c.beginPath();
        c.moveTo(toX(prevAtt[ctx.attackerIdx][0]), toY(prevAtt[ctx.attackerIdx][1]));
        c.lineTo(toX(ctx.attCoords[ctx.attackerIdx][0]), toY(ctx.attCoords[ctx.attackerIdx][1]));
        c.stroke();
      }
      c.restore();
    }

    // 5. Players & Ball Layer
    if (state.layers.players) {
      // Attacking Team (Red)
      ctx.attCoords.forEach((pt, idx) => {
        if (!isFiniteCoord(pt)) return;
        const px = toX(pt[0]);
        const py = toY(pt[1]);
        const jersey = ctx.attJerseys[idx] || String(idx + 1);

        c.save();
        c.beginPath();
        c.arc(px, py, 7.5, 0, Math.PI * 2);
        c.fillStyle = '#2A1016';
        c.fill();
        c.strokeStyle = '#F85149';
        c.lineWidth = 1.8;
        c.stroke();

        c.fillStyle = '#FFFFFF';
        c.font = "bold 8px 'JetBrains Mono', monospace";
        c.textAlign = 'center';
        c.textBaseline = 'middle';
        c.fillText(jersey, px, py);
        c.restore();
      });

      // Defending Team (Green)
      ctx.defCoords.forEach((pt, idx) => {
        const isCausal = idx === ctx.causalIdx;
        const currPt = (isCausal && isFiniteCoord(activeCausalPt)) ? activeCausalPt : pt;
        if (!isFiniteCoord(currPt)) return;

        const px = toX(currPt[0]);
        const py = toY(currPt[1]);
        const jersey = ctx.defJerseys[idx] || String(idx + 1);

        c.save();
        if (isCausal) {
          if ((isFiniteCoord(state.customDefenderPos) || state.mode === 'compare') && isFiniteCoord(factualCausalPt)) {
            const fpx = toX(factualCausalPt[0]);
            const fpy = toY(factualCausalPt[1]);
            c.strokeStyle = 'rgba(248, 81, 73, 0.5)';
            c.lineWidth = 1.2;
            c.setLineDash([3, 3]);
            c.beginPath();
            c.moveTo(fpx, fpy);
            c.lineTo(px, py);
            c.stroke();
            c.setLineDash([]);

            c.beginPath();
            c.arc(fpx, fpy, 6, 0, Math.PI * 2);
            c.fillStyle = 'rgba(248, 81, 73, 0.2)';
            c.fill();
            c.stroke();
          }

          const isWide = maxGap !== null && maxGap > 6.5;
          c.beginPath();
          c.arc(px, py, 12, 0, Math.PI * 2);
          c.strokeStyle = isWide ? 'rgba(248, 81, 73, 0.4)' : 'rgba(46, 160, 67, 0.4)';
          c.lineWidth = 2.5;
          c.stroke();

          c.beginPath();
          c.arc(px, py, 8.5, 0, Math.PI * 2);
          c.fillStyle = isWide ? '#2A1016' : '#0F2416';
          c.fill();
          c.strokeStyle = isWide ? '#FF3B30' : '#C9F0B1';
          c.lineWidth = 2.2;
          c.stroke();

          c.fillStyle = '#FFFFFF';
          c.font = "bold 9px 'JetBrains Mono', monospace";
          c.textAlign = 'center';
          c.textBaseline = 'middle';
          c.fillText(jersey, px, py);

          c.fillStyle = isWide ? '#FF3B30' : '#C9F0B1';
          c.font = "bold 9px 'Inter', sans-serif";
          c.fillText(`DEF #${jersey}`, px, py - 16);
        } else {
          c.beginPath();
          c.arc(px, py, 7.5, 0, Math.PI * 2);
          c.fillStyle = '#0D2316';
          c.fill();
          c.strokeStyle = '#2EA043';
          c.lineWidth = 1.8;
          c.stroke();

          c.fillStyle = '#E6EDF3';
          c.font = "bold 8px 'JetBrains Mono', monospace";
          c.textAlign = 'center';
          c.textBaseline = 'middle';
          c.fillText(jersey, px, py);
        }
        c.restore();
      });

      if (isFiniteCoord(ctx.ballPt)) {
        c.save();
        const bx = toX(ctx.ballPt[0]);
        const by = toY(ctx.ballPt[1]);

        c.shadowColor = 'rgba(255, 230, 0, 0.8)';
        c.shadowBlur = 8;
        c.beginPath();
        c.arc(bx, by, 4.5, 0, Math.PI * 2);
        c.fillStyle = '#FFE600';
        c.fill();
        c.strokeStyle = '#FFFFFF';
        c.lineWidth = 1.5;
        c.stroke();
        c.restore();
      }
    }
  }

  function updateTelemetry() {
    if (!state.data) return;
    const ep = state.data;
    const ctx = getTeamContext(ep, Math.floor(state.currentFrame));
    if (!ctx) return;

    const activePt = getActiveCausalPos(ctx);
    const { maxGap, backlinePts } = computeBacklineGapAndPair(
      ctx.defCoords,
      ctx.backlineIndices,
      ctx.causalIdx,
      activePt
    );

    const causalJersey = ep.causal_defender_jersey || (ctx.causalIdx >= 0 ? ctx.defJerseys[ctx.causalIdx] : '—');
    const scn = (state.activeScenario && state.activeScenario.episode_id === ep.episode_id)
      ? state.activeScenario
      : null;
    const ppcfAct = scn && typeof scn.shot_zone_ppcf_observed === 'number'
      ? scn.shot_zone_ppcf_observed
      : (typeof ep.shot_zone_ppcf_actual === 'number' ? ep.shot_zone_ppcf_actual : null);
    const ppcfCf = scn && typeof scn.shot_zone_ppcf_scenario === 'number'
      ? scn.shot_zone_ppcf_scenario
      : (typeof ep.shot_zone_ppcf_cf === 'number' ? ep.shot_zone_ppcf_cf : null);
    const deltaPpcf = scn && typeof scn.shot_zone_delta_ppcf === 'number'
      ? scn.shot_zone_delta_ppcf
      : (typeof ep.shot_zone_delta_ppcf === 'number' ? ep.shot_zone_delta_ppcf : null);
    const riskRed = scn && ppcfAct && ppcfAct > 0 && typeof ppcfCf === 'number'
      ? ((ppcfAct - ppcfCf) / ppcfAct) * 100.0
      : (typeof ep.risk_reduction_pct === 'number' ? ep.risk_reduction_pct : null);

    // 3-Metric Summary Strip (strictly computed, scenario-aware)
    const mGap = $('#metricGap');
    if (mGap) {
      mGap.textContent = maxGap !== null ? `${maxGap.toFixed(1)} m` : 'Unavailable';
    }
    const mGapNote = $('#metricGapNote');
    if (mGapNote) {
      mGapNote.textContent = `Max adjacent 2D gap across ${backlinePts.length} valid backline defenders`;
    }

    const mXg = $('#metricXg');
    if (mXg) {
      if (state.mode === 'compare' && ppcfCf !== null) {
        mXg.textContent = `${ppcfCf.toFixed(3)} PPCF`;
      } else if (ppcfAct !== null) {
        mXg.textContent = `${ppcfAct.toFixed(3)} PPCF`;
      } else {
        mXg.textContent = 'Unavailable';
      }
    }
    const mPpcfNote = $('#metricPpcfNote');
    if (mPpcfNote) {
      if (isFiniteCoord(state.customDefenderPos)) {
        mPpcfNote.textContent = 'Local geometric drag preview (use War Room to evaluate full PPCF scenario)';
      } else if (state.mode === 'compare' && scn) {
        mPpcfNote.textContent = `Active scenario (${scn.action_type}, ${scn.simulation_status || scn.realism_label || 'evaluated'})`;
      } else if (state.mode === 'compare') {
        mPpcfNote.textContent = 'Fixed-context illustrative CF at shot frame (unreactive opponents)';
      } else {
        mPpcfNote.textContent = 'Observed attacking shot-zone PPCF at shot frame';
      }
    }

    const mConf = $('#metricConfidence');
    if (mConf) {
      mConf.textContent = typeof ep.lead_time_sec === 'number' ? `${ep.lead_time_sec.toFixed(2)} s` : '—';
    }
    const mLeadNote = $('#metricLeadNote');
    if (mLeadNote) {
      mLeadNote.textContent = 'Retrospective candidate lookback before shot';
    }

    // Comparison Card
    const actualXg = $('#actualXg');
    if (actualXg) {
      actualXg.textContent = ppcfAct !== null ? `${ppcfAct.toFixed(3)} PPCF` : 'Unavailable';
    }
    const actualDesc = $('#actualDesc');
    if (actualDesc) {
      const obsGapText = typeof ep.actual_gap_width_m === 'number' ? `${ep.actual_gap_width_m.toFixed(1)}m` : 'unavailable';
      actualDesc.textContent = `Observed candidate frame gap: ${obsGapText} · Shot-zone PPCF`;
    }

    const altXg = $('#alternateXg');
    if (altXg) {
      if (isFiniteCoord(state.customDefenderPos)) {
        altXg.textContent = 'Preview only';
      } else {
        altXg.textContent = ppcfCf !== null ? `${ppcfCf.toFixed(3)} PPCF` : 'Unavailable';
      }
    }
    const altDesc = $('#alternateDesc');
    if (altDesc) {
      if (isFiniteCoord(state.customDefenderPos)) {
        altDesc.textContent = `Manual anchor x=${state.customDefenderPos[0].toFixed(1)}m · local gap ${maxGap !== null ? maxGap.toFixed(1) + 'm' : 'unavailable'}`;
      } else if (scn) {
        const pctText = riskRed !== null ? `${riskRed >= 0 ? '+' : ''}${riskRed.toFixed(1)}%` : 'N/A';
        const deltaText = deltaPpcf !== null ? `${deltaPpcf >= 0 ? '+' : ''}${deltaPpcf.toFixed(3)}` : 'N/A';
        altDesc.textContent = `${scn.action_type} · delta ${deltaText} (${pctText} vs obs)`;
      } else {
        const cfGapText = typeof ep.cf_gap_width_m === 'number' ? `${ep.cf_gap_width_m.toFixed(1)}m` : 'unavailable';
        const pctText = riskRed !== null ? `${riskRed >= 0 ? '+' : ''}${riskRed.toFixed(1)}%` : 'N/A';
        const deltaText = deltaPpcf !== null ? `${deltaPpcf >= 0 ? '+' : ''}${deltaPpcf.toFixed(3)}` : 'N/A';
        altDesc.textContent = `Fixed-context CF gap ${cfGapText} · delta ${deltaText} (${pctText} reduction)`;
      }
    }

    const slider = $('#anchorSlider');
    const sliderOut = $('#anchorValue');
    if (slider && activePt && document.activeElement !== slider) {
      slider.value = activePt[0].toFixed(1);
    }
    if (sliderOut) {
      sliderOut.textContent = activePt ? `${activePt[0].toFixed(1)} m` : '—';
    }

    const matDepth = $('#matrixDepth');
    if (matDepth && activePt) matDepth.textContent = `${activePt[0].toFixed(1)} m`;

    const clock = $('#matchClock');
    const clockLabel = $('#matchClockLabel');
    const frameTimeSec = (ep.times_sec && ep.times_sec[ctx.f] !== undefined) ? ep.times_sec[ctx.f] : null;
    const endTimeSec = (ep.times_sec && ep.times_sec.length) ? ep.times_sec[ep.times_sec.length - 1] : null;
    const sourceFrameId = (Array.isArray(ep.source_frame_ids) && ctx.f < ep.source_frame_ids.length)
      ? ep.source_frame_ids[ctx.f]
      : ctx.f;
    const periodVal = (Array.isArray(ep.periods) && ctx.f < ep.periods.length)
      ? ep.periods[ctx.f]
      : (ep.period || 1);
    const ballValid = Array.isArray(ep.ball_xy_valid)
      ? (ep.ball_xy_valid[ctx.f] === true && isFiniteCoord(ctx.ballPt))
      : isFiniteCoord(ctx.ballPt);

    if (clock) clock.textContent = frameTimeSec !== null ? fmtClock(frameTimeSec) : `Frame ${ctx.f}`;
    if (clockLabel) clockLabel.textContent = `Optical Frame ${ctx.f} / ${state.totalFrames}`;

    const pitchHudClock = $('#pitchHudClock');
    const pitchHudMeta = $('#pitchHudMeta');
    const pitchHudBall = $('#pitchHudBall');
    if (pitchHudClock) pitchHudClock.textContent = frameTimeSec !== null ? fmtClock(frameTimeSec) : `Frame ${ctx.f}`;
    if (pitchHudMeta) pitchHudMeta.textContent = `Period ${periodVal} · Frame ${sourceFrameId}`;
    if (pitchHudBall) pitchHudBall.textContent = ballValid ? '' : 'Ball missing - hidden';

    const timelineCurrentTime = $('#timelineCurrentTime');
    if (timelineCurrentTime && frameTimeSec !== null) {
      timelineCurrentTime.textContent = fmtClock(frameTimeSec);
    }
    const pitchTimeEnd = $('#pitchTimeEnd');
    if (pitchTimeEnd) {
      pitchTimeEnd.textContent = endTimeSec !== null ? fmtClock(endTimeSec) : '—';
    }
    const scrubber = $('#pitchScrubber');
    if (scrubber) {
      scrubber.max = String(Math.max(0, state.totalFrames - 1));
      scrubber.value = String(ctx.f);
    }

    const focusedLink = $('#focusedReplayLink');
    if (focusedLink && state.activeEpisodeId) {
      focusedLink.setAttribute('href', `/replay?episode=${encodeURIComponent(state.activeEpisodeId)}&frame=${ctx.f}`);
    }

    const playhead = $('#trackPlayhead');
    const progress = $('#trackProgress');
    const track = $('#timelineTrack');
    const pct = ((ctx.f / Math.max(1, state.totalFrames - 1)) * 100).toFixed(2);
    if (playhead) playhead.style.left = `${pct}%`;
    if (progress) progress.style.width = `${pct}%`;
    if (track) {
      track.setAttribute('aria-valuemax', String(Math.max(0, state.totalFrames - 1)));
      track.setAttribute('aria-valuenow', String(ctx.f));
      track.setAttribute('aria-valuetext', frameTimeSec !== null ? `Frame ${ctx.f} (${fmtClock(frameTimeSec)})` : `Frame ${ctx.f}`);
    }

    const rosterBody = $('#backlineRosterBody');
    if (rosterBody) {
      rosterBody.textContent = '';
      ctx.backlineIndices.forEach(idx => {
        const pt = (idx === ctx.causalIdx && activePt)
          ? activePt
          : ((state.mode === 'compare' && ctx.cfFrame && isFiniteCoord(ctx.cfFrame[idx])) ? ctx.cfFrame[idx] : ctx.defCoords[idx]);
        const jersey = ctx.defJerseys[idx] || String(idx);
        const tr = document.createElement('tr');
        const distBall = (isFiniteCoord(pt) && isFiniteCoord(ctx.ballPt))
          ? `${Math.hypot(pt[0] - ctx.ballPt[0], pt[1] - ctx.ballPt[1]).toFixed(1)} m`
          : '—';
        [
          `#${jersey}`,
          idx === ctx.causalIdx ? 'Candidate Root' : 'Backline',
          isFiniteCoord(pt) ? pt[0].toFixed(1) : '—',
          isFiniteCoord(pt) ? pt[1].toFixed(1) : '—',
          distBall
        ].forEach(txt => {
          const td = document.createElement('td');
          td.textContent = txt;
          tr.appendChild(td);
        });
        rosterBody.appendChild(tr);
      });
    }

    const frameLabel = $('#frameLabel');
    if (frameLabel) frameLabel.textContent = `Frame ${ctx.f} / ${state.totalFrames}`;

    const selLabel = $('#canvasSelection');
    if (selLabel) {
      selLabel.textContent = activePt
        ? `${ep.defending_team || 'DEF'} #${causalJersey}: Depth ${activePt[0].toFixed(1)}m · Gap ${maxGap !== null ? maxGap.toFixed(1) + 'm' : 'N/A'}`
        : `No finite coordinates at frame ${ctx.f}`;
    }
    if (canvas) {
      const ariaDesc = activePt
        ? `Tactical pitch frame ${ctx.f} of ${state.totalFrames}. ${ep.defending_team || 'DEF'} defender #${causalJersey} at depth ${activePt[0].toFixed(1)} meters, max backline gap ${maxGap !== null ? maxGap.toFixed(1) + ' meters' : 'unavailable'}.`
        : `Tactical pitch frame ${ctx.f} of ${state.totalFrames}.`;
      canvas.setAttribute('aria-label', ariaDesc);
    }
    const scLink = $('#exportSportscodeLink');
    if (scLink && state.activeEpisodeId) {
      const scnId = (state.activeScenario && state.activeScenario.episode_id === state.activeEpisodeId)
        ? state.activeScenario.scenario_id
        : null;
      scLink.setAttribute('href', window.TempoScenarioClient
        ? window.TempoScenarioClient.buildSportscodeUrl(state.activeEpisodeId, scnId)
        : `/api/export/sportscode/${encodeURIComponent(state.activeEpisodeId)}`);
    }
  }

  function startPlayback() {
    if (state.replay) {
      state.replay.playSpeed = state.playSpeed;
      state.replay.mode = (state.mode === 'sequence') ? 'sequence' : 'full';
      state.replay.play();
      state.isPlaying = state.replay.isPlaying;
      return;
    }
    if (state.isPlaying || !state.data) return;
    state.isPlaying = true;
    state.lastTick = performance.now();
    const btn = $('#playTimelineBtn');
    if (btn) {
      btn.innerHTML = icon('pause');
      btn.setAttribute('aria-label', 'Pause timeline');
    }

    const dominoIdx = state.data.domino_frame_idx ?? 0;
    const threatIdx = state.data.threat_frame_idx ?? Math.max(0, state.totalFrames - 1);

    function loop(now) {
      if (!state.isPlaying) return;
      const dt = (now - state.lastTick) / 1000;
      state.lastTick = now;

      const fps = state.data ? state.data.fps || 25 : 25;
      const frameDelta = dt * fps * state.playSpeed;

      if (state.mode === 'sequence') {
        state.currentFrame += frameDelta;
        if (state.currentFrame > threatIdx || state.currentFrame < dominoIdx) {
          state.currentFrame = dominoIdx;
        }
      } else {
        state.currentFrame += frameDelta;
        if (state.currentFrame >= state.totalFrames) {
          state.currentFrame = 0;
        }
      }

      updateTelemetry();
      drawPitch();
      state.animId = requestAnimationFrame(loop);
    }
    state.animId = requestAnimationFrame(loop);
  }

  function stopPlayback() {
    if (state.replay) {
      state.replay.pause();
      state.isPlaying = false;
      return;
    }
    state.isPlaying = false;
    if (state.animId) cancelAnimationFrame(state.animId);
    state.animId = null;
    const btn = $('#playTimelineBtn');
    if (btn) {
      btn.innerHTML = icon('play');
      btn.setAttribute('aria-label', 'Play timeline');
    }
  }

  function togglePlayback() {
    if (state.replay) {
      state.replay.playSpeed = state.playSpeed;
      state.replay.mode = (state.mode === 'sequence') ? 'sequence' : 'full';
      state.replay.togglePlay();
      state.isPlaying = state.replay.isPlaying;
      toast(state.isPlaying ? '25 FPS Optical Playback active' : 'Playback paused');
      return;
    }
    if (state.isPlaying) {
      stopPlayback();
      toast('Playback paused');
    } else {
      startPlayback();
      toast('25 FPS Optical Playback active');
    }
  }

  function setupCanvasDrag() {
    if (!canvas) return;
    if (state.replay) return;

    canvas.addEventListener('mousedown', e => {
      if (!state.data) return;
      const ctx = getTeamContext(state.data, Math.floor(state.currentFrame));
      const curPt = getActiveCausalPos(ctx);
      if (!isFiniteCoord(curPt)) return;

      const bounds = getPitchBounds();
      const rect = canvas.getBoundingClientRect();
      const px = (e.clientX - rect.left) * (bounds.W / rect.width);
      const py = (e.clientY - rect.top) * (bounds.H / rect.height);

      const cPtX = bounds.toX(curPt[0]);
      const cPtY = bounds.toY(curPt[1]);

      if (Math.hypot(px - cPtX, py - cPtY) <= 24) {
        state.isDragging = true;
        canvas.style.cursor = 'grabbing';
        const jersey = state.data.causal_defender_jersey || ctx.defJerseys[ctx.causalIdx] || '';
        toast(`Defender #${jersey} Selected`, 'Drag to preview geometric backline spacing.');
      }
    });

    window.addEventListener('mousemove', e => {
      if (!state.data) return;
      const bounds = getPitchBounds();
      const rect = canvas.getBoundingClientRect();
      const px = (e.clientX - rect.left) * (bounds.W / rect.width);
      const py = (e.clientY - rect.top) * (bounds.H / rect.height);

      if (state.isDragging) {
        const x = Math.max(0.0, Math.min(bounds.L || 105.0, bounds.fromX(px)));
        const y = Math.max(2.0, Math.min((bounds.W_m || 68.0) - 2.0, bounds.fromY(py)));
        state.customDefenderPos = [x, y];
        updateTelemetry();
        drawPitch();
      } else {
        const ctx = getTeamContext(state.data, Math.floor(state.currentFrame));
        const curPt = getActiveCausalPos(ctx);
        if (isFiniteCoord(curPt)) {
          const cPtX = bounds.toX(curPt[0]);
          const cPtY = bounds.toY(curPt[1]);
          canvas.style.cursor = Math.hypot(px - cPtX, py - cPtY) <= 24 ? 'grab' : 'default';
        } else {
          canvas.style.cursor = 'default';
        }
      }
    });

    window.addEventListener('mouseup', () => {
      if (state.isDragging) {
        state.isDragging = false;
        canvas.style.cursor = 'default';
        if (isFiniteCoord(state.customDefenderPos)) {
          toast('Geometric Preview Updated', `Depth x=${state.customDefenderPos[0].toFixed(1)}m (evaluate full scenario in War Room)`);
        }
      }
    });
  }

  function populateEpisodeNarrative(data) {
    const causalJersey = data.causal_defender_jersey || '—';
    const defTeam = data.defending_team || 'Defending';
    const attTeam = data.attacking_team || 'Attacking';

    const badge = $('#episodeBadge');
    if (badge && data.meta) badge.textContent = data.meta.label.toUpperCase();
    const compLabel = $('#matchCompLabel');
    if (compLabel && data.meta) compLabel.textContent = `Metrica Sports · ${data.meta.label}`;
    const stampLabel = $('#matchStampLabel');
    if (stampLabel) stampLabel.textContent = `PERIOD ${data.period || 1} · ${data.direction_flipped ? 'NORMALIZED L→R' : 'NATIVE L→R'}`;

    const defLabel = $('#matchDefTeamLabel');
    if (defLabel) defLabel.textContent = `${defTeam} Defense`;
    const attLabel = $('#matchAttTeamLabel');
    if (attLabel) attLabel.textContent = `${attTeam} Attack`;
    const defBadge = $('#matchDefBadge');
    const attBadge = $('#matchAttBadge');
    if (defBadge) {
      defBadge.style.background = defTeam.toLowerCase() === 'home' ? '#32fe6b' : '#7acbff';
      defBadge.style.color = '#111111';
    }
    if (attBadge) {
      attBadge.style.background = attTeam.toLowerCase() === 'home' ? '#32fe6b' : '#7acbff';
      attBadge.style.color = '#111111';
    }
    const hudHome = $('#hudHomeLegend');
    const hudAway = $('#hudAwayLegend');
    if (hudHome) hudHome.textContent = attTeam.toLowerCase() === 'home' ? 'Home (Attack)' : 'Home (Defense)';
    if (hudAway) hudAway.textContent = attTeam.toLowerCase() === 'away' ? 'Away (Attack)' : 'Away (Defense)';
    const scoreLabel = $('#matchScoreLabel');
    if (scoreLabel && data.meta) {
      scoreLabel.textContent = data.meta.is_goal ? 'GOAL EVENT' : (data.meta.subtype || 'SHOT EVENT');
    }

    const momentLabel = $('#momentLabel');
    if (momentLabel) momentLabel.textContent = `${data.episode_id.toUpperCase()}`;
    const confidencePill = $('#confidencePill');
    if (confidencePill) confidencePill.textContent = 'Retrospective candidate';

    const findingTitle = $('#findingTitle');
    if (findingTitle) {
      findingTitle.textContent = `${defTeam} Defender #${causalJersey} flagged as candidate root.`;
    }
    const findingCopy = $('#findingCopy');
    if (findingCopy && data.cf_dossier) {
      findingCopy.textContent = data.cf_dossier.executive_summary || data.causal_error_desc || '';
    }

    const stepsEl = $('#causalSteps');
    if (stepsEl) {
      const obsGap = typeof data.actual_gap_width_m === 'number' ? `${data.actual_gap_width_m.toFixed(1)} m` : 'N/A';
      const cfGap = typeof data.cf_gap_width_m === 'number' ? `${data.cf_gap_width_m.toFixed(1)} m` : 'N/A';
      const steps = [
        {
          n: '01',
          key: true,
          title: `Candidate root: ${defTeam} #${causalJersey}`,
          copy: data.causal_error_desc || 'Backline depth divergence at candidate frame.',
          val: `Frame ${data.domino_frame_idx}`
        },
        {
          n: '02',
          key: false,
          title: 'Lookback lead time',
          copy: 'Retrospective interval from candidate inflection to terminal shot frame.',
          val: `${data.lead_time_sec.toFixed(2)} s`
        },
        {
          n: '03',
          key: false,
          title: 'Backline max 2D gap',
          copy: 'Observed adjacent backline spacing vs fixed-context CF hold.',
          val: `${obsGap} → ${cfGap}`
        },
        {
          n: '04',
          key: false,
          title: 'Shot-zone attacking PPCF',
          copy: 'Observed vs fixed-context illustrative CF at shot frame (unreactive opponents).',
          val: `${data.shot_zone_ppcf_actual.toFixed(3)} → ${data.shot_zone_ppcf_cf.toFixed(3)}`
        }
      ];

      stepsEl.textContent = '';
      steps.forEach(s => {
        const row = document.createElement('div');
        row.className = s.key ? 'causal-step is-key' : 'causal-step';
        const nDiv = document.createElement('div');
        nDiv.className = 'step-n';
        nDiv.textContent = s.n;
        const bodyDiv = document.createElement('div');
        const tDiv = document.createElement('div');
        tDiv.className = 'step-title';
        tDiv.textContent = s.title;
        const cDiv = document.createElement('div');
        cDiv.className = 'step-copy';
        cDiv.textContent = s.copy;
        bodyDiv.append(tDiv, cDiv);
        const vDiv = document.createElement('div');
        vDiv.className = 'step-value';
        vDiv.textContent = s.val;
        row.append(nDiv, bodyDiv, vDiv);
        stepsEl.appendChild(row);
      });
    }

    // Update Causal Drawer & Simulation Modal fields with real episode numbers
    const drawerSummary = $('#drawerSummaryText');
    if (drawerSummary && data.cf_dossier) {
      drawerSummary.textContent = data.cf_dossier.executive_summary || '';
    }
    const matrixBody = $('#stateComparisonBody');
    if (matrixBody) {
      const obsGap = typeof data.actual_gap_width_m === 'number' ? `${data.actual_gap_width_m.toFixed(1)} m` : 'Unavailable';
      const cfGap = typeof data.cf_gap_width_m === 'number' ? `${data.cf_gap_width_m.toFixed(1)} m` : 'Unavailable';
      const gapDelta = (typeof data.actual_gap_width_m === 'number' && typeof data.cf_gap_width_m === 'number')
        ? `${(data.cf_gap_width_m - data.actual_gap_width_m).toFixed(1)} m`
        : 'Unavailable';
      const redText = typeof data.risk_reduction_pct === 'number'
        ? `${data.risk_reduction_pct >= 0 ? '+' : ''}${data.risk_reduction_pct.toFixed(1)}%`
        : 'Unavailable';

      matrixBody.textContent = '';
      const rows = [
        ['Candidate frame', `Frame ${data.domino_frame_idx}`, `Frame ${data.domino_frame_idx}`, `${data.lead_time_sec.toFixed(2)}s lead`],
        ['Max backline 2D gap', obsGap, cfGap, gapDelta],
        ['Shot-zone PPCF', `${data.shot_zone_ppcf_actual.toFixed(3)}`, `${data.shot_zone_ppcf_cf.toFixed(3)}`, `${data.shot_zone_delta_ppcf >= 0 ? '+' : ''}${data.shot_zone_delta_ppcf.toFixed(4)} (${redText})`],
        ['Dangerous space (shot)', `${data.danger_space_actual_m2.toFixed(1)} m²`, `${data.danger_space_cf_m2.toFixed(1)} m²`, `${data.danger_space_delta_m2 >= 0 ? '+' : ''}${data.danger_space_delta_m2.toFixed(1)} m²`]
      ];
      rows.forEach(cols => {
        const tr = document.createElement('tr');
        cols.forEach(val => {
          const td = document.createElement('td');
          td.textContent = val;
          tr.appendChild(td);
        });
        matrixBody.appendChild(tr);
      });
    }

    const simObsPpcf = $('#simObsPpcf');
    const simCfPpcf = $('#simCfPpcf');
    const simModeVal = $('#simModeVal');
    if (simObsPpcf) simObsPpcf.textContent = `${data.shot_zone_ppcf_actual.toFixed(3)} PPCF`;
    if (simCfPpcf) simCfPpcf.textContent = `${data.shot_zone_ppcf_cf.toFixed(3)} PPCF`;
    if (simModeVal) simModeVal.textContent = 'Fixed-context';

    // Update event ribbon, timeline markers, and time scale from actual loaded episode
    const ribbon = $('#eventRibbon');
    const totalF = Math.max(1, (data.total_frames || 1) - 1);
    const timesSec = Array.isArray(data.times_sec) ? data.times_sec : [];
    const frameTime = fIdx => (timesSec[fIdx] !== undefined ? fmtClock(timesSec[fIdx]) : `F${fIdx}`);
    const dominoF = Math.max(0, Math.min(totalF, data.domino_frame_idx ?? 0));
    const threatF = Math.max(0, Math.min(totalF, data.threat_frame_idx ?? totalF));

    const keyMoments = [
      { frameIdx: 0, label: `${frameTime(0)} · Window start`, isRisk: false },
      { frameIdx: dominoF, label: `${frameTime(dominoF)} · Candidate inflection`, isRisk: true },
      { frameIdx: threatF, label: `${frameTime(threatF)} · Terminal shot`, isRisk: false },
      { frameIdx: totalF, label: `${frameTime(totalF)} · Window end`, isRisk: false }
    ];

    if (ribbon) {
      ribbon.textContent = '';
      keyMoments.forEach((km, idx) => {
        const chip = document.createElement('button');
        chip.className = 'event-chip' + (idx === 1 ? ' active risk' : '');
        chip.setAttribute('data-frame-idx', String(km.frameIdx));
        const dot = document.createElement('span');
        dot.className = 'mini-dot';
        const span = document.createElement('span');
        span.textContent = km.label;
        chip.append(dot, span);
        chip.addEventListener('click', () => {
          stopPlayback();
          state.currentFrame = km.frameIdx;
          if (state.replay) state.replay.seek(km.frameIdx);
          ribbon.querySelectorAll('.event-chip').forEach(c => c.classList.remove('active'));
          chip.classList.add('active');
          updateTelemetry();
          drawPitch();
        });
        ribbon.appendChild(chip);
      });
    }

    const track = $('#timelineTrack');
    if (track) {
      track.querySelectorAll('.track-marker').forEach(m => m.remove());
      keyMoments.slice(1, 3).forEach((km, idx) => {
        const marker = document.createElement('button');
        marker.type = 'button';
        marker.className = 'track-marker ' + (idx === 0 ? 'selected risk' : 'shot');
        marker.style.left = `${((km.frameIdx / totalF) * 100).toFixed(2)}%`;
        marker.setAttribute('aria-label', `Jump to ${km.label}`);
        marker.setAttribute('title', km.label);
        marker.addEventListener('click', ev => {
          ev.stopPropagation();
          stopPlayback();
          state.currentFrame = km.frameIdx;
          if (state.replay) state.replay.seek(km.frameIdx);
          updateTelemetry();
          drawPitch();
        });
        track.appendChild(marker);
      });
    }

    const scaleEl = $('#timelineScale');
    if (scaleEl) {
      scaleEl.textContent = '';
      const qMarks = [0, Math.floor(totalF * 0.25), Math.floor(totalF * 0.5), Math.floor(totalF * 0.75), totalF];
      qMarks.forEach(qIdx => {
        const sp = document.createElement('span');
        sp.textContent = frameTime(qIdx);
        scaleEl.appendChild(sp);
      });
    }

    const captionEl = $('#timelineCaption');
    if (captionEl) {
      captionEl.textContent = '';
      const strong = document.createElement('strong');
      strong.textContent = 'Selected episode: ';
      captionEl.append(strong, document.createTextNode(`${defTeam} Defender #${causalJersey} @ ${frameTime(dominoF)} (${data.lead_time_sec.toFixed(2)}s before shot)`));
    }

    const metaCountEl = $('#timelineMetaCount');
    if (metaCountEl) {
      metaCountEl.textContent = `${state.episodes.length} INDEXED EPISODES · ${data.total_frames} FRAMES`;
    }

    const shownEl = $('#eventsShownCount');
    if (shownEl) {
      shownEl.textContent = `${state.episodes.length} INDEXED`;
    }

    // Update episode navigator from actual manifest
    const eventsList = $('#eventsList');
    if (eventsList) {
      eventsList.textContent = '';
      state.episodes.forEach(ep => {
        const row = document.createElement('div');
        row.className = 'event-row' + (ep.id === data.episode_id ? ' selected risk' : '');
        const tSpan = document.createElement('span');
        tSpan.className = 'event-time';
        tSpan.textContent = fmtClock(ep.start_time_sec);
        const dot = document.createElement('span');
        dot.className = 'event-marker';
        const textWrap = document.createElement('div');
        textWrap.className = 'event-row-text';
        const title = document.createElement('div');
        title.className = 'event-row-title';
        title.textContent = ep.label;
        const sub = document.createElement('div');
        sub.className = 'event-row-sub';
        sub.textContent = `${ep.team} · Period ${ep.period}`;
        textWrap.append(title, sub);
        const arrow = document.createElement('span');
        arrow.className = 'event-row-arrow';
        arrow.textContent = '›';
        row.append(tSpan, dot, textWrap, arrow);
        row.addEventListener('click', () => loadEpisode(ep.id));
        eventsList.appendChild(row);
      });
    }
  }

  async function fetchEpisodeTacticalAndVideoStatus(epId) {
    const tacPill = $('#tacticalStatePill');
    const vidPill = $('#videoStatusPill');
    try {
      const [tacRes, vidRes] = await Promise.all([
        fetch(`/api/tactical_state/${encodeURIComponent(epId)}`),
        fetch(`/api/video/status/${encodeURIComponent(epId)}`),
      ]);
      if (state.activeEpisodeId !== epId) return;
      if (tacPill) {
        if (tacRes.ok) {
          const tac = await tacRes.json();
          const poss = tac.summary && tac.summary.dominant_possession ? tac.summary.dominant_possession : 'unknown';
          const phase = tac.summary && tac.summary.dominant_attacking_phase ? tac.summary.dominant_attacking_phase : 'unknown';
          tacPill.textContent = `PHASE: ${String(phase).toUpperCase()} · ${String(poss).toUpperCase()}`;
        } else {
          tacPill.textContent = 'PHASE: UNAVAILABLE';
        }
      }
      if (vidPill) {
        if (vidRes.ok) {
          const vid = await vidRes.json();
          if (vid.synchronized_playback_ready) {
            vidPill.textContent = `VIDEO: SYNCHRONIZED (${vid.source || 'local'})`;
          } else if (vid.asset_present_on_disk || vid.available) {
            vidPill.textContent = 'VIDEO: FILE PRESENT (UNSYNCHRONIZED)';
          } else {
            vidPill.textContent = 'VIDEO: UNAVAILABLE';
          }
        } else {
          vidPill.textContent = 'VIDEO: UNAVAILABLE';
        }
      }
    } catch (_err) {
      if (state.activeEpisodeId !== epId) return;
      if (tacPill) tacPill.textContent = 'PHASE: UNAVAILABLE';
      if (vidPill) vidPill.textContent = 'VIDEO: UNAVAILABLE';
    }
  }

  async function restoreActiveScenarioForEpisode(epId) {
    const seq = ++state.scenarioFetchSeq;
    const urlParams = new URLSearchParams(window.location.search);
    const urlScnId = urlParams.get('scenario_id');
    const saved = window.TempoScenarioClient ? window.TempoScenarioClient.loadActiveScenarioState(window.localStorage, epId) : null;
    const targetScnId = urlScnId || (saved && saved.scenario_id) || null;
    if (!targetScnId) {
      state.activeScenario = null;
      return;
    }
    try {
      const res = await fetch(`/api/scenarios/${encodeURIComponent(targetScnId)}`);
      if (seq !== state.scenarioFetchSeq || state.activeEpisodeId !== epId) return;
      if (!res.ok) {
        if (window.TempoScenarioClient) window.TempoScenarioClient.clearActiveScenarioState(window.localStorage);
        state.activeScenario = null;
        toast('Scenario Unavailable', 'Requested scenario expired or not found; showing baseline episode.');
        return;
      }
      const scn = await res.json();
      if (seq !== state.scenarioFetchSeq || scn.episode_id !== epId) return;
      state.activeScenario = scn;
      if (window.TempoScenarioClient) window.TempoScenarioClient.saveActiveScenarioState(window.localStorage, scn);

      const url = new URL(window.location);
      url.searchParams.set('episode', epId);
      url.searchParams.set('scenario_id', scn.scenario_id);
      window.history.replaceState({}, '', url);

      state.currentFrame = scn.intervention_frame_idx ?? state.currentFrame;
      state.mode = 'compare';
      $$('.segment[data-mode]').forEach(b => b.classList.toggle('active', b.getAttribute('data-mode') === 'compare'));
      const simModeVal = $('#simModeVal');
      const simStatus = $('#simulationStatus');
      if (simModeVal) {
        if (scn.realism_label === 'observed') simModeVal.textContent = 'Observed No-Op';
        else if (String(scn.action_type || '').startsWith('reactive_')) simModeVal.textContent = 'Reactive Multi-Agent-v1';
        else if (String(scn.action_type || '').startsWith('physics_')) simModeVal.textContent = 'Physics-v1 Bounded';
        else simModeVal.textContent = 'Fixed-Context Illustrative';
      }
      if (simStatus && window.TempoScenarioClient) simStatus.textContent = window.TempoScenarioClient.formatScenarioStatusText(scn);
      updateTelemetry();
      drawPitch();
      toast('Scenario Restored', `${scn.action_type} (${scn.scenario_id.slice(0, 12)})`);
    } catch (_err) {
      if (seq === state.scenarioFetchSeq) state.activeScenario = null;
    }
  }

  function setReplayTransportReady(ready) {
    ['#playTimelineBtn', '#stepBackBtn', '#stepForwardBtn', '#replaySpeedSelect', '#pitchScrubber', '#previousMomentBtn', '#nextMomentBtn']
      .forEach(sel => {
        const el = $(sel);
        if (el) el.disabled = !ready;
      });
  }

  async function loadEpisode(id) {
    const seq = ++state.episodeLoadSeq;
    state.requestedEpisodeId = id;
    state.scenarioFetchSeq++;
    stopPlayback();
    setReplayTransportReady(false);
    const errBanner = $('#matchesErrorBanner');
    const errText = $('#matchesErrorText');
    if (errBanner) errBanner.style.display = 'none';
    const signal = state.fetchSlot ? state.fetchSlot.next() : undefined;
    try {
      const res = await fetch(`/api/episode/${encodeURIComponent(id)}`, signal ? { signal } : undefined);
      if (!res.ok) throw new Error('HTTP ' + res.status);
      const data = await res.json();
      if (seq !== state.episodeLoadSeq) return;
      if (data.episode_id && data.episode_id !== id) {
        throw new Error('Episode payload mismatch.');
      }
      state.data = data;
      state.activeEpisodeId = data.episode_id || id;
      state.totalFrames = data.total_frames || (Array.isArray(data.times_sec) ? data.times_sec.length : 0);
      const initialFrame = data.domino_frame_idx ?? 0;
      state.currentFrame = initialFrame;
      state.customDefenderPos = null;
      state.pcSurfaceCache = {};
      state.activeScenario = null;
      state.mode = 'tactical';
      $$('.segment[data-mode]').forEach(b => b.classList.toggle('active', b.getAttribute('data-mode') === 'tactical'));

      initPitchReplay();
      if (state.replay) {
        state.replay.counterfactualMode = false;
        state.replay.mode = 'full';
        state.replay.setData(data);
        state.replay.seek(initialFrame);
      }

      const url = new URL(window.location);
      url.searchParams.set('episode', state.activeEpisodeId);
      window.history.replaceState({}, '', url);

      const select = $('#episodeSelect');
      if (select) select.value = state.activeEpisodeId;

      populateEpisodeNarrative(data);
      fitCanvas();
      updateTelemetry();
      setReplayTransportReady(state.totalFrames > 0);
      toast('Episode loaded', data.meta ? data.meta.label : state.activeEpisodeId);
      fetchEpisodeTacticalAndVideoStatus(state.activeEpisodeId);
      await restoreActiveScenarioForEpisode(state.activeEpisodeId);
    } catch (e) {
      if (seq !== state.episodeLoadSeq || (e && e.name === 'AbortError')) return;
      console.error('Error loading episode:', e);
      state.data = null;
      state.totalFrames = 0;
      if (state.replay) state.replay.setData(null);
      setReplayTransportReady(false);
      const pitchHudMeta = $('#pitchHudMeta');
      if (pitchHudMeta) pitchHudMeta.textContent = 'Replay unavailable';
      const findingTitle = $('#findingTitle');
      const findingCopy = $('#findingCopy');
      const selLabel = $('#canvasSelection');
      if (findingTitle) findingTitle.textContent = `Could not load episode "${id}"`;
      if (findingCopy) findingCopy.textContent = 'Backend episode payload request failed.';
      if (selLabel) selLabel.textContent = 'Episode unavailable';
      if (errBanner && errText) {
        errText.textContent = `Could not load episode "${id}" (${e.message || 'request error'}).`;
        errBanner.style.display = 'flex';
      }
      toast('Episode Load Error', `Could not load episode "${id}".`);
    }
  }

  async function initWorkstation() {
    try {
      const res = await fetch('/api/episodes');
      if (!res.ok) throw new Error('HTTP ' + res.status);
      const data = await res.json();
      state.episodes = data.episodes || [];

      $$('.side-count').forEach(el => {
        el.textContent = String(state.episodes.length);
      });

      const errBanner = $('#matchesErrorBanner');
      if (errBanner) errBanner.style.display = 'none';
      const select = $('#episodeSelect');
      if (select) {
        select.textContent = '';
        if (!state.episodes.length) {
          const emptyOpt = document.createElement('option');
          emptyOpt.value = '';
          emptyOpt.textContent = 'No episodes available';
          select.appendChild(emptyOpt);
          select.disabled = true;
        } else {
          state.episodes.forEach(ep => {
            const opt = document.createElement('option');
            opt.value = ep.id;
            opt.textContent = ep.label;
            select.appendChild(opt);
          });
          select.disabled = false;
        }
        if (!select.dataset.boundChange) {
          select.dataset.boundChange = '1';
          select.addEventListener('change', e => loadEpisode(e.target.value));
        }
      }

      const urlParams = new URLSearchParams(window.location.search);
      const urlEp = urlParams.get('episode');
      const targetEp = (urlEp && state.episodes.find(e => e.id === urlEp))
        ? urlEp
        : (state.episodes.find(e => e.id === 'ep_07_goal_player10') ? 'ep_07_goal_player10' : state.episodes[0]?.id);

      if (targetEp) {
        await loadEpisode(targetEp);
      } else {
        setReplayTransportReady(false);
        const pitchHudMeta = $('#pitchHudMeta');
        if (pitchHudMeta) pitchHudMeta.textContent = 'No episodes available';
        const findingTitle = $('#findingTitle');
        const eventsList = $('#eventsList');
        const shownEl = $('#eventsShownCount');
        if (findingTitle) findingTitle.textContent = 'No indexed episodes available';
        if (shownEl) shownEl.textContent = '0 INDEXED';
        if (eventsList) eventsList.textContent = 'No match episodes found in catalog.';
      }
    } catch (err) {
      console.error('Init workstation failed:', err);
      setReplayTransportReady(false);
      const select = $('#episodeSelect');
      if (select) select.disabled = true;
      const pitchHudMeta = $('#pitchHudMeta');
      if (pitchHudMeta) pitchHudMeta.textContent = 'Episode catalog unavailable';
      const errBanner = $('#matchesErrorBanner');
      const errText = $('#matchesErrorText');
      if (errBanner && errText) {
        errText.textContent = `Could not load episode catalog (${err.message || 'request error'}).`;
        errBanner.style.display = 'flex';
      }
      const findingTitle = $('#findingTitle');
      const eventsList = $('#eventsList');
      const shownEl = $('#eventsShownCount');
      if (findingTitle) findingTitle.textContent = 'Failed to load episodes manifest';
      if (shownEl) shownEl.textContent = 'Unavailable';
      if (eventsList) eventsList.textContent = 'Could not load indexed episodes from backend.';
      toast('Initialization Error', 'Could not load episodes manifest.');
    }
  }

  function releaseTrap() {
    if (state.activeTrapCleanup && typeof state.activeTrapCleanup === 'object') {
      if (typeof state.activeTrapCleanup.onClose === 'function') state.activeTrapCleanup.onClose();
      if (typeof state.activeTrapCleanup.destroy === 'function') state.activeTrapCleanup.destroy();
      state.activeTrapCleanup = null;
    } else if (typeof state.activeTrapCleanup === 'function') {
      state.activeTrapCleanup();
      state.activeTrapCleanup = null;
    }
  }
  function openOverlay(id) {
    releaseTrap();
    const o = document.getElementById(id);
    if (o) {
      o.classList.add('open');
      if (window.TempoUI && typeof window.TempoUI.initFocusTrap === 'function') {
        const trap = window.TempoUI.initFocusTrap(o, () => closeOverlay(id));
        trap.onOpen();
        state.activeTrapCleanup = trap;
      }
    }
  }
  function closeOverlay(id) {
    const o = document.getElementById(id);
    if (o) o.classList.remove('open');
    releaseTrap();
  }
  function openDrawer() {
    releaseTrap();
    const d = $('#causalDrawer');
    const b = $('#drawerBackdrop');
    if (b) b.classList.add('open');
    if (d) {
      d.classList.add('open');
      if (window.TempoUI && typeof window.TempoUI.initFocusTrap === 'function') {
        const trap = window.TempoUI.initFocusTrap(d, closeDrawer);
        trap.onOpen();
        state.activeTrapCleanup = trap;
      }
    }
  }
  function closeDrawer() {
    const d = $('#causalDrawer');
    const b = $('#drawerBackdrop');
    if (d) d.classList.remove('open');
    if (b) b.classList.remove('open');
    releaseTrap();
  }

  function wireEvents() {
    const playBtn = $('#playTimelineBtn');
    if (playBtn) playBtn.addEventListener('click', togglePlayback);

    const stepBackBtn = $('#stepBackBtn');
    if (stepBackBtn) {
      stepBackBtn.addEventListener('click', () => {
        if (state.replay) {
          state.replay.step(-1);
        } else {
          stopPlayback();
          state.currentFrame = Math.max(0, Math.floor(state.currentFrame) - 1);
          updateTelemetry();
          drawPitch();
        }
      });
    }

    const stepFwdBtn = $('#stepForwardBtn');
    if (stepFwdBtn) {
      stepFwdBtn.addEventListener('click', () => {
        if (state.replay) {
          state.replay.step(1);
        } else {
          stopPlayback();
          const maxF = Math.max(0, state.totalFrames - 1);
          state.currentFrame = Math.min(maxF, Math.floor(state.currentFrame) + 1);
          updateTelemetry();
          drawPitch();
        }
      });
    }

    const speedSelect = $('#replaySpeedSelect');
    if (speedSelect) {
      speedSelect.addEventListener('change', e => {
        const spd = parseFloat(e.target.value) || 1.0;
        state.playSpeed = spd;
        if (state.replay) state.replay.setSpeed(spd);
        toast(`Speed: ${spd}×`);
      });
    }

    const prevBtn = $('#previousMomentBtn');
    if (prevBtn) {
      prevBtn.addEventListener('click', () => {
        if (!state.data) return;
        const dominoF = state.data.domino_frame_idx ?? 0;
        state.currentFrame = state.currentFrame > dominoF ? dominoF : 0;
        if (state.replay) state.replay.seek(state.currentFrame);
        updateTelemetry();
        drawPitch();
      });
    }

    const nextBtn = $('#nextMomentBtn');
    if (nextBtn) {
      nextBtn.addEventListener('click', () => {
        if (!state.data) return;
        const dominoF = state.data.domino_frame_idx ?? 0;
        const threatF = state.data.threat_frame_idx ?? Math.max(0, state.totalFrames - 1);
        state.currentFrame = state.currentFrame < dominoF ? dominoF : threatF;
        if (state.replay) state.replay.seek(state.currentFrame);
        updateTelemetry();
        drawPitch();
      });
    }

    const scrubber = $('#pitchScrubber');
    if (scrubber) {
      scrubber.addEventListener('input', e => {
        if (!state.data) return;
        const nextFrame = parseInt(e.target.value, 10) || 0;
        stopPlayback();
        state.currentFrame = nextFrame;
        if (state.replay) state.replay.seek(nextFrame);
        updateTelemetry();
        drawPitch();
      });
    }

    const track = $('#timelineTrack');
    if (track) {
      track.addEventListener('click', e => {
        if (!state.data) return;
        const rect = track.getBoundingClientRect();
        const pct = Math.max(0, Math.min(1, (e.clientX - rect.left) / rect.width));
        state.currentFrame = Math.round(pct * Math.max(0, state.totalFrames - 1));
        if (state.replay) state.replay.seek(state.currentFrame);
        updateTelemetry();
        drawPitch();
      });
      track.addEventListener('keydown', e => {
        if (!state.data) return;
        const maxF = Math.max(0, state.totalFrames - 1);
        const step = e.shiftKey ? 25 : 1;
        let next = null;
        if (e.key === 'ArrowLeft') next = Math.max(0, Math.floor(state.currentFrame) - step);
        else if (e.key === 'ArrowRight') next = Math.min(maxF, Math.floor(state.currentFrame) + step);
        else if (e.key === 'Home') next = 0;
        else if (e.key === 'End') next = maxF;
        if (next !== null) {
          e.preventDefault();
          e.stopPropagation();
          stopPlayback();
          state.currentFrame = next;
          if (state.replay) state.replay.seek(state.currentFrame);
          updateTelemetry();
          drawPitch();
        }
      });
    }

    $$('.segment[data-mode]').forEach(btn => {
      btn.addEventListener('click', () => {
        $$('.segment[data-mode]').forEach(b => b.classList.remove('active'));
        btn.classList.add('active');
        const mode = btn.getAttribute('data-mode');
        state.mode = mode;
        state.customDefenderPos = null;
        if (mode === 'tactical') {
          stopPlayback();
          toast('Tactical Mode', 'Showing observed 25 FPS tracking data.');
        } else if (mode === 'compare') {
          stopPlayback();
          toast('Fixed-Context CF Mode', 'Showing unreactive anchor-hold positions from backend.');
        } else if (mode === 'sequence') {
          state.currentFrame = state.data ? (state.data.domino_frame_idx ?? 0) : 0;
          startPlayback();
          toast('Sequence Mode', 'Looping candidate domino to terminal shot window.');
        }
        updateTelemetry();
        drawPitch();
      });
    });

    $$('.layer-btn[data-layer]').forEach(btn => {
      btn.addEventListener('click', () => {
        const layer = btn.getAttribute('data-layer');
        state.layers[layer] = !state.layers[layer];
        btn.classList.toggle('active', state.layers[layer]);
        drawPitch();
      });
    });

    const slider = $('#anchorSlider');
    if (slider) {
      slider.addEventListener('input', e => {
        if (!state.data) return;
        const val = parseFloat(e.target.value);
        const ctx = getTeamContext(state.data, Math.floor(state.currentFrame));
        const curPt = getActiveCausalPos(ctx);
        const curY = isFiniteCoord(curPt) ? curPt[1] : 34.0;
        state.customDefenderPos = [val, curY];
        updateTelemetry();
        drawPitch();
      });
    }

    const fsBtn = $('#fullscreenPitchBtn');
    if (fsBtn) {
      fsBtn.addEventListener('click', () => {
        const panel = $('.pitch-panel');
        if (!panel) return;
        if (!document.fullscreenElement && panel.requestFullscreen) {
          panel.requestFullscreen().then(() => toast('Pitch expanded to fullscreen')).catch(() => toast('Fullscreen unavailable'));
        } else if (document.exitFullscreen) {
          document.exitFullscreen();
        }
      });
    }

    const watchSeqBtn = $('#watchSequenceBtn');
    if (watchSeqBtn) {
      watchSeqBtn.addEventListener('click', () => {
        const seqSegment = $('.segment[data-mode="sequence"]');
        if (seqSegment) seqSegment.click();
      });
    }

    const whyBtn = $('#whyItHappenedBtn');
    const chainBtn = $('#openChainBtn');
    const topCausalBtn = $('#openCausalTopBtn');
    const evidBtn = $('#openEvidenceBtn');
    [whyBtn, chainBtn, topCausalBtn, evidBtn].forEach(b => {
      if (b) b.addEventListener('click', openDrawer);
    });

    const drawerBackdrop = $('#drawerBackdrop');
    if (drawerBackdrop) drawerBackdrop.addEventListener('click', closeDrawer);
    $$('[data-close-drawer]').forEach(b => b.addEventListener('click', closeDrawer));

    const openSimBtn = $('#openSimulationBtn');
    if (openSimBtn) openSimBtn.addEventListener('click', () => openOverlay('simulationOverlay'));

    const exportMatrixBtn = $('#exportMatrixBtn');
    if (exportMatrixBtn) {
      exportMatrixBtn.addEventListener('click', () => {
        if (!state.data) return;
        const ep = state.data;
        const rows = ['frame_idx,time_sec,structural_score,actual_danger_space_m2,cf_danger_space_m2'];
        for (let i = 0; i < ep.total_frames; i++) {
          rows.push([
            i,
            ep.times_sec?.[i] ?? '',
            ep.structural_scores?.[i] ?? '',
            ep.actual_danger_scores?.[i] ?? '',
            ep.cf_danger_scores?.[i] ?? ''
          ].join(','));
        }
        const blob = new Blob([rows.join('\n')], { type: 'text/csv' });
        const url = URL.createObjectURL(blob);
        const a = document.createElement('a');
        a.href = url;
        a.download = `TEMPO_${ep.episode_id}_series.csv`;
        a.click();
        URL.revokeObjectURL(url);
        toast('CSV Exported', `Saved TEMPO_${ep.episode_id}_series.csv`);
      });
    }

    const openScenBtn = $('#openScenarioBtn');
    if (openScenBtn) openScenBtn.addEventListener('click', () => openOverlay('scenarioOverlay'));

    const applyScenBtn = $('#applyScenarioBtn');
    if (applyScenBtn) {
      applyScenBtn.addEventListener('click', () => {
        const depthSel = $('#scenarioDepth');
        if (depthSel && slider) {
          slider.value = depthSel.value;
          slider.dispatchEvent(new Event('input'));
        }
        closeOverlay('scenarioOverlay');
        toast('Geometric Preview Applied', `Line depth preview set to ${depthSel ? depthSel.value : ''}m`);
      });
    }

    const openSearchBtn = $('#openSearchBtn');
    if (openSearchBtn) {
      openSearchBtn.addEventListener('click', () => {
        openOverlay('searchOverlay');
        const input = $('#searchInput');
        if (input) input.focus();
      });
    }

    const searchInput = $('#searchInput');
    const searchResults = $('#searchResults');
    if (searchInput && searchResults) {
      searchInput.addEventListener('input', e => {
        const q = e.target.value.toLowerCase().trim();
        searchResults.textContent = '';
        const filtered = state.episodes.filter(ep => ep.label.toLowerCase().includes(q) || ep.id.toLowerCase().includes(q));
        if (filtered.length === 0) {
          const empty = document.createElement('div');
          empty.style.padding = '16px';
          empty.style.color = 'var(--muted)';
          empty.style.textAlign = 'center';
          empty.textContent = 'No matching episodes found.';
          searchResults.appendChild(empty);
        } else {
          filtered.forEach(ep => {
            const item = document.createElement('div');
            item.className = 'search-item';
            item.style.padding = '10px 12px';
            item.style.borderBottom = '1px solid var(--line)';
            item.style.cursor = 'pointer';
            const strong = document.createElement('strong');
            strong.textContent = ep.label;
            const sub = document.createElement('div');
            sub.style.fontSize = '11px';
            sub.style.color = 'var(--muted)';
            sub.textContent = ep.id;
            item.append(strong, sub);
            item.addEventListener('click', () => {
              loadEpisode(ep.id);
              closeOverlay('searchOverlay');
            });
            searchResults.appendChild(item);
          });
        }
      });
    }

    // Export Dossier: strictly matches backend API episode identity, provenance & computed metrics
    const exportBtn = $('#exportReportBtn');
    if (exportBtn) {
      exportBtn.addEventListener('click', () => {
        if (!state.data) return;
        const ep = state.data;
        const report = {
          project: 'TEMPO Causal Football Analytics',
          episode_id: ep.episode_id,
          meta: ep.meta,
          provenance: ep.provenance,
          candidate_detection: {
            detection_mode: ep.detection_mode,
            domino_frame_idx: ep.domino_frame_idx,
            threat_frame_idx: ep.threat_frame_idx,
            lead_time_sec: ep.lead_time_sec,
            attacking_team: ep.attacking_team,
            defending_team: ep.defending_team,
            causal_defender_jersey: ep.causal_defender_jersey,
            actual_gap_width_m: ep.actual_gap_width_m,
            gap_definition: ep.gap_definition
          },
          fixed_context_counterfactual: {
            counterfactual_mode: ep.counterfactual_mode,
            cf_gap_width_m: ep.cf_gap_width_m,
            shot_zone_ppcf_actual: ep.shot_zone_ppcf_actual,
            shot_zone_ppcf_cf: ep.shot_zone_ppcf_cf,
            shot_zone_delta_ppcf: ep.shot_zone_delta_ppcf,
            risk_reduction_pct: ep.risk_reduction_pct,
            danger_space_actual_m2: ep.danger_space_actual_m2,
            danger_space_cf_m2: ep.danger_space_cf_m2,
            danger_space_delta_m2: ep.danger_space_delta_m2
          },
          active_scenario: state.activeScenario ? {
            scenario_id: state.activeScenario.scenario_id,
            horizon_frames: state.activeScenario.horizon_frames ?? null,
            action_type: state.activeScenario.action_type,
            realism_label: state.activeScenario.realism_label,
            physically_feasible: state.activeScenario.physically_feasible,
            simulation_status: state.activeScenario.simulation_status,
            player_id: state.activeScenario.player_id,
            target_xy_normalized_m: state.activeScenario.target_xy_normalized_m,
            shot_zone_delta_ppcf: state.activeScenario.shot_zone_delta_ppcf,
            danger_space_delta_m2: state.activeScenario.danger_space_delta_m2
          } : null,
          exported_at: new Date().toISOString()
        };
        const blob = new Blob([JSON.stringify(report, null, 2)], { type: 'application/json' });
        const url = URL.createObjectURL(blob);
        const a = document.createElement('a');
        a.href = url;
        a.download = `TEMPO_${ep.episode_id}_Dossier.json`;
        a.click();
        URL.revokeObjectURL(url);
        toast('Dossier Exported', `Saved TEMPO_${ep.episode_id}_Dossier.json`);
      });
    }

    $$('.overlay [data-close]').forEach(b => b.addEventListener('click', () => closeOverlay(b.dataset.close)));
    $$('.overlay').forEach(o => o.addEventListener('click', e => {
      if (e.target === o) closeOverlay(o.id);
    }));

    const retryBtn = $('#matchesRetryBtn');
    if (retryBtn) {
      retryBtn.addEventListener('click', () => {
        if (!state.episodes.length) {
          initWorkstation();
          return;
        }
        const target = state.requestedEpisodeId || ($('#episodeSelect') && $('#episodeSelect').value);
        if (target) loadEpisode(target);
        else initWorkstation();
      });
    }

    document.addEventListener('keydown', e => {
      const editable = window.TempoUI && typeof window.TempoUI.isEditableElement === 'function'
        ? window.TempoUI.isEditableElement(document.activeElement)
        : ['INPUT', 'SELECT', 'TEXTAREA'].includes(document.activeElement.tagName);
      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === 'k') {
        e.preventDefault();
        openOverlay('searchOverlay');
      }
      if (e.key === 'Escape') {
        closeDrawer();
        $$('.overlay.open').forEach(o => closeOverlay(o.id));
        const side = $('#sidebar');
        if (side) side.classList.remove('open');
        const backdrop = $('#sidebarBackdrop');
        if (backdrop) backdrop.classList.remove('open');
      }
      if (e.key === ' ' && !editable) {
        e.preventDefault();
        togglePlayback();
      }
      if (e.key === 'ArrowLeft' && !editable) {
        e.preventDefault();
        if (state.replay) {
          state.replay.step(-1);
        } else {
          stopPlayback();
          state.currentFrame = Math.max(0, Math.floor(state.currentFrame) - 1);
          updateTelemetry();
          drawPitch();
        }
      }
      if (e.key === 'ArrowRight' && !editable) {
        e.preventDefault();
        if (state.replay) {
          state.replay.step(1);
        } else {
          stopPlayback();
          const maxF = Math.max(0, state.totalFrames - 1);
          state.currentFrame = Math.min(maxF, Math.floor(state.currentFrame) + 1);
          updateTelemetry();
          drawPitch();
        }
      }
      if (e.key === 'f' && !e.ctrlKey && !e.metaKey && !editable) {
        const fsBtnEl = $('#fullscreenPitchBtn');
        if (fsBtnEl) fsBtnEl.click();
      }
    });

    if (window.TempoUI && typeof window.TempoUI.initSidebarNavigation === 'function') {
      window.TempoUI.initSidebarNavigation();
    } else {
      const mobBtn = $('#mobileMenuBtn');
      const side = $('#sidebar');
      if (mobBtn && side) mobBtn.addEventListener('click', () => side.classList.toggle('open'));
    }

    window.addEventListener('resize', fitCanvas);
    document.addEventListener('fullscreenchange', () => setTimeout(fitCanvas, 80));
  }

  // Expose workstation client interface for inspection and programmatic testing
  window.TempoMatchCenter = {
    getState: () => state,
    loadEpisode,
    initPitchReplay,
    togglePlayback,
    startPlayback,
    stopPlayback
  };

  window.addEventListener('DOMContentLoaded', () => {
    wireEvents();
    setupCanvasDrag();
    initWorkstation();
  });
})();
