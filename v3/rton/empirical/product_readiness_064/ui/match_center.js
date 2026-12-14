/* TEMPO 064 Match Center controller: match picker, replay, moments timeline, option overlay. */
(function () {
  'use strict';
  var O = window.TempoOptionOverlay;
  var Core = window.SkillCornerReplayCore;
  var TEAM = { home: '#32fe6b', away: '#7acbff' };
  var CHUNK_S = 20;

  var el = function (id) { return document.getElementById(id); };
  var ui = {
    select: el('matchSelect'), title: el('matchTitle'), dir: el('dirLegend'), wrap: el('pitchWrap'),
    canvas: el('pitch'), status: el('pitchStatus'), prev: el('prevBtn'), next: el('nextBtn'),
    play: el('playBtn'), playIcon: el('playIcon'), clock: el('clock'), timeline: el('timeline'),
    before: el('beforePanel'), mTitle: el('momentTitle'), mMeta: el('momentMeta'), counts: el('counts'),
    risk: el('risk'), riskValue: el('riskValue'), riskInfo: el('riskInfo'), riskTip: el('riskTip'),
    devTag: el('devTag'), legend: el('legend'), after: el('afterPanel'), afterBody: el('afterBody'),
    afterSummary: el('afterSummary'), live: el('liveSummary'), miniLegend: el('miniLegend'),
    chip: el('nearestChip')
  };
  var state = {
    matches: [], matchId: null, data: null, moment: null, last: null, period: 1, clock: 0,
    playing: false, chunks: null, after: {}, pitch: null, tr: null, dpr: 1, rafId: 0, loadToken: 0, vertical: false,
    metrics: { jumps: [] }, view: null, ticket: null
  };
  // Every match load, seek, jump and play takes a new ticket; late async replies for an older
  // ticket (another match, or a superseded seek) never touch the status line, overlay or panel.
  state.view = O.createViewGuard();
  function newTicket(matchId) { state.ticket = state.view.next(matchId); return state.ticket; }

  function api(url) {
    return fetch(url, { headers: { Accept: 'application/json' } }).then(function (r) {
      if (!r.ok) {
        var err = new Error(r.status === 503 ? 'Data for this match has not been prepared yet.'
          : r.status === 404 ? 'Not found.' : 'The server could not load this data (' + r.status + ').');
        err.status = r.status;
        throw err;
      }
      return r.json();
    });
  }

  function setStatus(text) { ui.status.textContent = text || ''; }

  // ------------------------------------------------------------- geometry ---
  function match() { return state.data ? state.data.match : null; }
  function pitchDims() { var m = match(); return m ? m.pitch : [105, 68]; }

  function resize() {
    var w = ui.wrap.clientWidth, h = ui.wrap.clientHeight;
    var dpr = Math.min(2, window.devicePixelRatio || 1);
    state.dpr = dpr;
    ui.canvas.width = Math.max(1, Math.round(w * dpr));
    ui.canvas.height = Math.max(1, Math.round(h * dpr));
    var dims = pitchDims();
    // Narrow screens: draw the pitch vertically (rotated a quarter turn, attack left-to-right = up).
    state.vertical = w < 600;
    var off = document.createElement('canvas');
    off.width = state.vertical ? ui.canvas.height : ui.canvas.width;
    off.height = state.vertical ? ui.canvas.width : ui.canvas.height;
    state.tr = Core.drawPitchField(off.getContext('2d'), off.width, off.height, dims[0], dims[1], {
      marginFrac: 0.035, bgColor: '#0B0D0B', turfA: '#101310', turfB: '#131713',
      lineColor: 'rgba(236, 234, 228, 0.42)'
    });
    state.pitch = off;
    draw();
  }

  function toPx(x, y) {
    var dims = pitchDims();
    var p = state.tr.toPx(x - dims[0] / 2, y - dims[1] / 2);
    return state.vertical ? [p[1], state.pitch.width - p[0]] : p;
  }

  function radius() { return Math.max(7 * state.dpr, Math.min(16 * state.dpr, state.tr.scale * 1.4)); }

  function blitPitch(ctx) {
    if (!state.pitch) return;
    if (!state.vertical) { ctx.drawImage(state.pitch, 0, 0); return; }
    ctx.save();
    ctx.translate(0, ui.canvas.height);
    ctx.rotate(-Math.PI / 2);
    ctx.drawImage(state.pitch, 0, 0);
    ctx.restore();
  }

  // --------------------------------------------------------------- frames ---
  // Keyed by match with a generation token: a late failure from a previous match cannot evict
  // the new match's chunks, and a late success cannot be stored under the new match.
  state.chunks = O.createChunkCache(function (id, period, chunk) {
    return api('/api/p4/matches/' + encodeURIComponent(id) + '/frames?period=' + period + '&chunk=' + chunk)
      .then(function (d) { d.xy = O.decodeI16(d.xy_b64); delete d.xy_b64; return d; });
  });

  function loadChunk(period, chunk) {
    if (!(chunk >= 0)) return Promise.reject(new Error('Replay position is before kick-off.'));
    return state.chunks.load(period, chunk);
  }

  function prefetch(period, clock) {
    var c = Math.floor(clock / CHUNK_S);
    loadChunk(period, c).catch(function () {});
    var dur = periodDuration(period);
    if ((c + 1) * CHUNK_S <= dur) loadChunk(period, c + 1).catch(function () {});
  }

  function frameAt(period, clock) {
    var d = state.chunks.get(period, Math.floor(clock / CHUNK_S));
    if (!d || !d.n) return null;
    var lo = 0, hi = d.n - 1;
    if (clock <= d.clock[0]) hi = 0;
    while (hi - lo > 1) { var mid = (lo + hi) >> 1; if (d.clock[mid] <= clock) lo = mid; else hi = mid; }
    var a = lo, b = Math.min(hi, d.n - 1);
    var span = d.clock[b] - d.clock[a];
    var f = span > 0 ? Math.max(0, Math.min(1, (clock - d.clock[a]) / span)) : 0;
    var out = [];
    for (var c = 0; c < d.cols; c++) {
      var ia = (a * d.cols + c) * 2, ib = (b * d.cols + c) * 2;
      var ax = d.xy[ia], ay = d.xy[ia + 1], bx = d.xy[ib], by = d.xy[ib + 1];
      if (ax === d.missing) continue;
      if (bx === d.missing) { out.push([c, ax, ay]); continue; }
      out.push([c, ax + (bx - ax) * f, ay + (by - ay) * f]);
    }
    return out;
  }

  // ---------------------------------------------------------------- drawing ---
  function draw() {
    if (!state.tr) return;
    var ctx = ui.canvas.getContext('2d');
    ctx.clearRect(0, 0, ui.canvas.width, ui.canvas.height);
    blitPitch(ctx);
    if (!state.data) return;
    var r = radius();
    if (state.moment != null) {
      var m = state.data.moments[state.moment];
      // Post-t* layers only while "After the pass" is open; closing it repaints the pre-pass view.
      var showAfter = O.showAfterLayers(ui.after.open, state.after[m.n]);
      if (showAfter) drawAfter(ctx, m, state.after[m.n], r);
      O.drawOverlay(ctx, O.buildOverlay(m, match(), toPx), r);
      if (showAfter) drawReceiverRing(ctx, m, state.after[m.n], r);
      state.metrics.afterDrawn = showAfter;
      return;
    }
    var snap = frameAt(state.period, state.clock);
    if (!snap) return;
    var players = match().players, ball = match().ball_col;
    for (var i = 0; i < snap.length; i++) {
      var e = snap[i], p = toPx(e[1] / 10, e[2] / 10);
      if (e[0] === ball) continue;
      ctx.beginPath();
      ctx.arc(p[0], p[1], r * 0.82, 0, Math.PI * 2);
      ctx.fillStyle = TEAM[(players[e[0]] || {}).team] || '#888';
      ctx.fill();
      ctx.lineWidth = 1.2 * state.dpr;
      ctx.strokeStyle = 'rgba(0,0,0,0.6)';
      ctx.stroke();
    }
    for (var j = 0; j < snap.length; j++) {
      if (snap[j][0] !== ball) continue;
      var b = toPx(snap[j][1] / 10, snap[j][2] / 10);
      O.drawPrimitive(ctx, { kind: 'ball', x: b[0], y: b[1] }, r);
    }
  }

  function snapPoint(m, col) {
    for (var i = 0; i < m.snap.length; i++) if (m.snap[i][0] === col) return toPx(m.snap[i][1] / 10, m.snap[i][2] / 10);
    return null;
  }

  function drawAfter(ctx, m, after, r) {
    // The choice: to the receiver (where they stood at t*); otherwise to where the ball ended up.
    var from = snapPoint(m, m.carrier);
    var to = after.receiver != null ? snapPoint(m, after.receiver) : null;
    if (!to && after.end_xy) to = toPx(after.end_xy[0], after.end_xy[1]);
    if (!from || !to) return;
    ctx.save();
    ctx.setLineDash([7 * state.dpr, 5 * state.dpr]);
    ctx.lineWidth = 2 * state.dpr;
    ctx.strokeStyle = 'rgba(255,255,255,0.85)';
    ctx.beginPath(); ctx.moveTo(from[0], from[1]); ctx.lineTo(to[0], to[1]); ctx.stroke();
    ctx.setLineDash([]);
    var ang = Math.atan2(to[1] - from[1], to[0] - from[0]), h = r * 0.9;
    ctx.beginPath();
    ctx.moveTo(to[0], to[1]);
    ctx.lineTo(to[0] - h * Math.cos(ang - 0.45), to[1] - h * Math.sin(ang - 0.45));
    ctx.lineTo(to[0] - h * Math.cos(ang + 0.45), to[1] - h * Math.sin(ang + 0.45));
    ctx.closePath();
    ctx.fillStyle = 'rgba(255,255,255,0.9)';
    ctx.fill();
    ctx.restore();
  }

  function drawReceiverRing(ctx, m, after, r) {
    if (after.receiver == null) return;
    var p = snapPoint(m, after.receiver);
    if (!p) return;
    ctx.save();
    ctx.setLineDash([4 * state.dpr, 3 * state.dpr]);
    ctx.lineWidth = 2 * state.dpr;
    ctx.strokeStyle = '#FFFFFF';
    ctx.beginPath(); ctx.arc(p[0], p[1], r + 6 * state.dpr, 0, Math.PI * 2); ctx.stroke();
    ctx.restore();
  }

  // --------------------------------------------------------------- timeline ---
  function periodDuration(p) {
    var ps = match() ? match().periods : [];
    for (var i = 0; i < ps.length; i++) if (ps[i].period === p) return ps[i].duration_s;
    return 0;
  }

  var SVGNS = 'http://www.w3.org/2000/svg';
  function buildTimeline() {
    ui.timeline.textContent = '';
    var m = match();
    if (!m) return;
    m.periods.forEach(function (p) {
      var track = document.createElement('div');
      track.className = 'track';
      track.style.flexGrow = String(Math.max(1, p.duration_s));
      track.dataset.period = p.period;
      var label = document.createElement('span');
      label.className = 'track-label';
      label.textContent = p.period === 1 ? '1ST HALF' : p.period === 2 ? '2ND HALF' : 'PERIOD ' + p.period;
      var svg = document.createElementNS(SVGNS, 'svg');
      svg.setAttribute('viewBox', '0 0 1000 32');
      svg.setAttribute('preserveAspectRatio', 'none');
      svg.setAttribute('aria-hidden', 'true');
      var d = '';
      state.data.moments.forEach(function (mo) {
        if (mo.period !== p.period) return;
        var x = (mo.clock_s / p.duration_s) * 1000;
        d += 'M' + x.toFixed(1) + ' 14h1.4v14h-1.4z';
      });
      var ticks = document.createElementNS(SVGNS, 'path');
      ticks.setAttribute('class', 'tick');
      ticks.setAttribute('d', d);
      var sel = document.createElementNS(SVGNS, 'rect');
      sel.setAttribute('class', 'tick-sel'); sel.setAttribute('y', '11'); sel.setAttribute('width', '3');
      sel.setAttribute('height', '20'); sel.setAttribute('visibility', 'hidden');
      var head = document.createElementNS(SVGNS, 'rect');
      head.setAttribute('class', 'head'); head.setAttribute('y', '0'); head.setAttribute('width', '2.2');
      head.setAttribute('height', '32'); head.setAttribute('visibility', 'hidden');
      svg.appendChild(ticks); svg.appendChild(sel); svg.appendChild(head);
      track.appendChild(svg); track.appendChild(label);
      track.addEventListener('click', function (ev) { onTrackClick(ev, track, p); });
      ui.timeline.appendChild(track);
    });
  }

  function onTrackClick(ev, track, p) {
    var rect = track.getBoundingClientRect();
    var frac = Math.max(0, Math.min(1, (ev.clientX - rect.left) / rect.width));
    var clock = frac * p.duration_s;
    // A tap seeks to the tapped time. A moment is picked only on a fine pointer when its tick is
    // isolated (neighbours >= 12 px away); dense strips and touch never select a distant moment.
    var coarse = !!(window.matchMedia && window.matchMedia('(pointer: coarse)').matches);
    var i = O.timelinePick(state.data.moments, p.period, clock, rect.width / p.duration_s, coarse);
    state.metrics.lastTimeline = { mode: i >= 0 ? 'moment' : 'seek', period: p.period, clock: clock };
    if (i >= 0) jumpTo(i); else seek(p.period, clock);
  }

  function renderChip() {
    var c = state.data && state.moment == null && !state.playing
      ? O.nearestChip(state.data.moments, state.period, state.clock) : null;
    ui.chip.hidden = !c;
    ui.chip.textContent = c ? c.text : '';
    ui.chip.dataset.index = c ? String(c.index) : '';
  }

  function updateTimeline() {
    var tracks = ui.timeline.querySelectorAll('.track');
    var m = state.moment != null ? state.data.moments[state.moment] : null;
    for (var i = 0; i < tracks.length; i++) {
      var p = Number(tracks[i].dataset.period), dur = periodDuration(p);
      var sel = tracks[i].querySelector('.tick-sel'), head = tracks[i].querySelector('.head');
      if (m && m.period === p) {
        sel.setAttribute('x', String((m.clock_s / dur) * 1000 - 1.5)); sel.setAttribute('visibility', 'visible');
      } else sel.setAttribute('visibility', 'hidden');
      if (state.period === p) {
        head.setAttribute('x', String((state.clock / dur) * 1000 - 1.1)); head.setAttribute('visibility', 'visible');
      } else head.setAttribute('visibility', 'hidden');
    }
    ui.clock.textContent = O.fmtClock(state.period, state.clock);
    var ps = match() ? match().periods : [];
    ui.timeline.setAttribute('aria-valuemax', String(Math.round(O.totalDuration(ps))));
    ui.timeline.setAttribute('aria-valuenow', String(Math.round(O.globalPos(ps, state.period, state.clock))));
    ui.timeline.setAttribute('aria-valuetext', (state.period === 1 ? '1st half ' : state.period === 2 ? '2nd half ' :
      'Period ' + state.period + ' ') + O.fmtClock(state.period, state.clock) +
      (m ? ', moment ' + (m.n + 1) : ''));
  }

  function onTimelineKey(ev) {
    if (!state.data || ev.altKey || ev.ctrlKey || ev.metaKey) return;
    var to = O.sliderKey(ev.key, match().periods, state.period, state.clock);
    if (!to) return;
    ev.preventDefault();
    ev.stopPropagation();
    seek(to.period, to.clock);
  }

  function updateDirection() {
    var m = match();
    if (!m) { ui.dir.textContent = ''; return; }
    var d = m.directions[String(state.period)] || {};
    var half = state.period === 1 ? '1st half' : state.period === 2 ? '2nd half' : 'Period ' + state.period;
    ui.dir.textContent = half;
    ['home', 'away'].filter(function (t) { return d[t]; }).forEach(function (t) {
      ui.dir.appendChild(document.createTextNode(' \u00b7 '));
      var dot = document.createElement('span');
      dot.className = 'team-dot';
      dot.style.background = TEAM[t];
      dot.setAttribute('aria-hidden', 'true');
      ui.dir.appendChild(dot);
      ui.dir.appendChild(document.createTextNode(O.teamName(m, t) + ' attack ' + O.arrowFor(d[t], state.vertical)));
    });
  }

  // ------------------------------------------------------------------ panel ---
  function legendItem(statusKey, title, blurb) {
    var li = document.createElement('li');
    var c = document.createElement('canvas');
    c.width = 32; c.height = 32;
    c.setAttribute('aria-hidden', 'true');
    O.drawLegendIcon(c, statusKey);
    var span = document.createElement('span');
    var b = document.createElement('b');
    b.textContent = title;
    span.appendChild(b);
    span.appendChild(document.createTextNode(' \u2014 ' + blurb));
    li.appendChild(c); li.appendChild(span);
    return li;
  }

  function buildLegend() {
    ui.legend.textContent = '';
    ui.miniLegend.textContent = '';
    O.ORDER.forEach(function (k) {
      var st = O.STATUS[k], s = document.createElement('span'), c = document.createElement('canvas');
      c.width = 28; c.height = 28; c.setAttribute('aria-hidden', 'true');
      O.drawLegendIcon(c, st.key);
      s.appendChild(c); s.appendChild(document.createTextNode(st.text));
      ui.miniLegend.appendChild(s);
    });
    O.ORDER.forEach(function (k) {
      var st = O.STATUS[k];
      ui.legend.appendChild(legendItem(st.key, st.text, st.blurb));
    });
    var note = document.createElement('li');
    note.className = 'legend-note';
    note.innerHTML = '<span></span><span>White ring: the player on the ball. Grey: opponents. ' +
      'Numbers are shirt numbers.</span>';
    ui.legend.appendChild(note);
  }

  function countChip(statusKey, n, word) {
    var s = document.createElement('span');
    s.className = 'count count-' + statusKey;
    var c = document.createElement('canvas');
    c.width = 32; c.height = 32;
    c.setAttribute('aria-hidden', 'true');
    O.drawLegendIcon(c, statusKey);
    var b = document.createElement('b');
    b.textContent = String(n);
    s.appendChild(c); s.appendChild(b); s.appendChild(document.createTextNode(' ' + word));
    return s;
  }

  function renderPanel() {
    var mo = state.moment != null ? state.data.moments[state.moment] : null;
    var shown = mo || state.last;
    ui.before.classList.toggle('idle', !mo);
    if (!shown) {
      var none = state.data && !state.data.moments.length;
      ui.mTitle.textContent = none ? 'No analysed moments in this match' : 'Choose a moment';
      ui.mMeta.textContent = none ? 'The replay still plays; there is nothing to overlay.'
        : 'Press \u2192 or click a tick on the timeline. The replay stops 0.2 s before a pass.';
      ui.counts.textContent = '';
      ui.risk.hidden = true;
      return;
    }
    var total = state.data.moments.length;
    ui.mTitle.textContent = (mo ? 'Moment ' : 'Last moment ') + (shown.n + 1) + ' of ' + total +
      ' \u00b7 ' + O.fmtClock(shown.period, shown.clock_s);
    ui.mMeta.textContent = mo ? O.momentMeta(match(), shown, state.vertical)
      : state.playing ? 'Replay is playing. Pause at a moment to see the options.'
        : 'Paused between moments. Use Prev / Next or the nearest-moment button to see the options.';
    var c = O.countOptions(shown.labels);
    ui.counts.textContent = '';
    ui.counts.setAttribute('aria-label', O.countsText(c));
    ui.counts.appendChild(countChip('safe', c.safe, 'safe'));
    ui.counts.appendChild(countChip('risky', c.risky, 'risky'));
    ui.counts.appendChild(countChip('closed', c.closed, 'closed'));
    if (c.unassessed) ui.counts.appendChild(countChip('unassessed', c.unassessed, 'not assessed'));
    var model = state.data.risk_model;
    ui.risk.hidden = false;
    var v = O.pct(shown.risk);
    ui.riskValue.textContent = v == null ? '\u2013' : v;
    ui.riskValue.className = 'risk-value mono ' + O.riskLevel(shown.risk, model && model.base_rate);
    ui.risk.setAttribute('aria-label', O.riskText(shown.risk));
    ui.devTag.hidden = !(model && model.kind === 'development');
    ui.riskTip.textContent = O.riskExplanation(model);
  }

  function announce() {
    var mo = state.moment != null ? state.data.moments[state.moment] : null;
    ui.live.textContent = mo ? O.momentSummary(mo, state.data.moments.length, match()) : '';
  }

  function renderAfter() {
    var mo = state.moment != null ? state.data.moments[state.moment] : null;
    ui.afterBody.textContent = '';
    var p = function (text, cls) {
      var e = document.createElement('p'); e.textContent = text; if (cls) e.className = cls; ui.afterBody.appendChild(e);
    };
    if (!mo) { p('Open a moment first.', 'meta'); return; }
    var a = state.after[mo.n];
    if (!a) { p('Loading what happened\u2026', 'meta'); return; }
    var t = O.afterText(a, match());
    p(t.choice); p(t.result);
    p(t.turnover, a.turnover_3s === 1 ? 'turnover-yes' : a.turnover_3s === 0 ? 'turnover-no' : '');
    p(a.receiver != null ? 'Dashed arrow and ring: the teammate the ball was played to.'
      : 'Dashed arrow: where the ball ended up.', 'meta');
  }

  function loadAfter() {
    var mo = state.data && state.moment != null ? state.data.moments[state.moment] : null;
    // Always repaint: opening adds the post-pass layers, closing must remove them.
    renderAfter(); draw();
    if (!mo || !ui.after.open || state.after[mo.n]) return;
    var id = state.matchId, n = mo.n, token = state.loadToken;
    api('/api/p4/matches/' + encodeURIComponent(id) + '/moments/' + n + '/after').then(function (a) {
      if (token !== state.loadToken || state.matchId !== id) return;
      state.after[n] = a;
      if (state.moment != null && state.data.moments[state.moment].n === n) { renderAfter(); draw(); }
    }).catch(function (e) {
      if (token !== state.loadToken) return;
      ui.afterBody.textContent = e.message;
    });
  }

  // ------------------------------------------------------------- navigation ---
  function jumpTo(i) {
    if (!state.data || i < 0 || i >= state.data.moments.length) return;
    var t0 = performance.now();
    stop();
    newTicket();
    var mo = state.data.moments[i];
    state.moment = i; state.last = mo; state.period = mo.period; state.clock = mo.clock_s;
    ui.after.open = false;
    renderPanel(); renderAfter(); updateTimeline(); updateDirection(); draw();
    announce(); renderChip();
    setStatus('');
    var ms = performance.now() - t0;
    state.metrics.jumps.push(ms);
    state.metrics.lastJumpMs = ms;
    try { history.replaceState(null, '', '?match=' + encodeURIComponent(state.matchId) + '&moment=' + mo.n); } catch (e) {}
    prefetch(mo.period, mo.clock_s);
  }

  function step(dir) {
    if (!state.data || !state.data.moments.length) return;
    jumpTo(O.stepMoment(state.data.moments, state.moment, dir, state.period, state.clock));
  }

  function seek(period, clock) {
    stop();
    clock = Math.max(0, Math.min(periodDuration(period) || clock, clock));
    state.moment = null; state.period = period; state.clock = clock;
    ui.after.open = false;
    renderPanel(); renderAfter(); updateTimeline(); updateDirection(); announce(); renderChip();
    setStatus('Loading replay\u2026');
    var ticket = newTicket();
    O.whenCurrent(state.view, ticket, loadChunk(period, Math.floor(clock / CHUNK_S)),
      function () { setStatus(''); draw(); }, function (e) { setStatus(e.message); });
    draw();
  }

  function stop() {
    state.playing = false;
    if (state.rafId) cancelAnimationFrame(state.rafId);
    state.rafId = 0;
    ui.playIcon.textContent = '\u25b6';
    ui.play.setAttribute('aria-label', 'Play');
  }

  function play() {
    if (!state.data) return;
    state.playing = true;
    state.moment = null;
    var ticket = newTicket();
    ui.after.open = false;
    ui.playIcon.textContent = '\u275a\u275a';
    ui.play.setAttribute('aria-label', 'Pause');
    renderPanel(); renderAfter(); announce(); renderChip();
    var last = performance.now();
    var tick = function (now) {
      if (!state.playing) return;
      // rAF timestamps can precede the performance.now() taken in play(): never step backwards.
      var dt = Math.max(0, Math.min(0.1, (now - last) / 1000));
      last = now;
      if (state.chunks.get(state.period, Math.floor(state.clock / CHUNK_S))) {
        setStatus('');
        state.clock += dt;
        var dur = periodDuration(state.period);
        if (state.clock > dur) {
          var ps = match().periods, idx = ps.findIndex(function (p) { return p.period === state.period; });
          if (idx >= 0 && idx < ps.length - 1) { state.period = ps[idx + 1].period; state.clock = 0; updateDirection(); }
          else { state.clock = dur; stop(); }
        }
        prefetch(state.period, state.clock);
      } else {
        setStatus('Loading replay\u2026');
        O.whenCurrent(state.view, ticket, loadChunk(state.period, Math.floor(state.clock / CHUNK_S)), null,
          function (e) { setStatus(e.message); stop(); renderChip(); });
      }
      updateTimeline(); draw();
      if (state.playing) state.rafId = requestAnimationFrame(tick);
      else renderChip();
    };
    state.rafId = requestAnimationFrame(tick);
  }

  function toggle() { if (state.playing) stop(); else play(); }

  // ------------------------------------------------------------- match load ---
  function loadMatch(id, momentN) {
    var token = ++state.loadToken;
    stop();
    var ticket = newTicket(id);
    state.matchId = id; state.data = null; state.moment = null; state.last = null;
    state.chunks.reset(id); state.after = {}; ui.chip.hidden = true; state.period = 1; state.clock = 0;
    ui.after.open = false;
    ui.timeline.textContent = '';
    setStatus('Loading match\u2026');
    ui.prev.disabled = ui.next.disabled = ui.play.disabled = true;
    return api('/api/p4/matches/' + encodeURIComponent(id) + '/moments').then(function (d) {
      if (token !== state.loadToken || !state.view.current(ticket)) return;
      state.data = d;
      var info = state.matches.find(function (m) { return m.id === id; }) || {};
      ui.title.textContent = d.match.label + (d.match.role === 'development' ? ' \u00b7 development match' : '');
      ui.title.title = ui.title.textContent;   // full name when the narrow layout truncates it
      resize();
      buildTimeline();
      ui.play.disabled = false;
      ui.prev.disabled = ui.next.disabled = !d.moments.length;
      setStatus('');
      if (d.moments.length) {
        var i = 0;
        if (momentN != null) {
          var found = d.moments.findIndex(function (m) { return m.n === momentN; });
          if (found >= 0) i = found;
        }
        jumpTo(i);
      } else {
        renderPanel(); renderAfter(); updateTimeline(); updateDirection();
        seek(1, 0);
        setStatus('No analysed moments in this match.');
      }
      return info;
    }).catch(function (e) {
      if (token !== state.loadToken || state.matchId !== id) return;
      setStatus(e.message);
      ui.mTitle.textContent = 'This match could not be loaded';
      ui.mMeta.textContent = e.message;
    });
  }

  function init() {
    buildLegend();
    var params = new URLSearchParams(location.search);
    var wanted = params.get('match');
    var momentN = params.has('moment') ? Number(params.get('moment')) : null;
    window.addEventListener('resize', function () {
      if (!state.data) return;
      resize(); updateDirection(); renderPanel();
    });
    ui.prev.addEventListener('click', function () { step(-1); });
    ui.next.addEventListener('click', function () { step(1); });
    ui.play.addEventListener('click', toggle);
    ui.after.addEventListener('toggle', loadAfter);
    // Space / Enter on the disclosure toggles it (native) and must not reach the play/pause shortcut.
    ui.afterSummary.addEventListener('keydown', function (ev) {
      if (ev.key === ' ' || ev.key === 'Enter') ev.stopPropagation();
    });
    ui.timeline.addEventListener('keydown', onTimelineKey);
    ui.chip.addEventListener('click', function () {
      var i = Number(ui.chip.dataset.index);
      if (ui.chip.dataset.index !== '' && i >= 0) jumpTo(i);
    });
    var showTip = function (on) { ui.riskTip.hidden = !on; ui.riskInfo.setAttribute('aria-expanded', String(on)); };
    ui.riskInfo.addEventListener('click', function () { showTip(ui.riskTip.hidden); });
    ui.riskInfo.addEventListener('mouseenter', function () { showTip(true); });
    ui.riskInfo.addEventListener('mouseleave', function () { showTip(false); });
    ui.riskInfo.addEventListener('blur', function () { showTip(false); });
    document.addEventListener('keydown', function (ev) {
      var a = O.keyAction(ev);
      if (!a) return;
      ev.preventDefault();
      if (a === 'next') step(1); else if (a === 'prev') step(-1); else toggle();
    });
    ui.select.addEventListener('change', function () { loadMatch(ui.select.value, null); });
    resize();
    return api('/api/p4/matches').then(function (d) {
      state.matches = d.matches;
      ui.select.textContent = '';
      d.matches.forEach(function (m) {
        var o = document.createElement('option');
        o.value = m.id;
        o.textContent = m.label + (m.role === 'development' ? ' (development match)' : '') +
          (m.available ? ' \u00b7 ' + m.n_moments + ' moments' : ' \u00b7 not prepared');
        o.disabled = !m.available;
        ui.select.appendChild(o);
      });
      ui.select.disabled = false;
      var first = d.matches.find(function (m) { return m.id === wanted && m.available; }) ||
        d.matches.find(function (m) { return m.available && m.role === 'evaluation'; }) ||
        d.matches.find(function (m) { return m.available; });
      if (!first) { setStatus('No match data is prepared.'); return; }
      ui.select.value = first.id;
      return loadMatch(first.id, first.id === wanted ? momentN : null);
    }).catch(function (e) { setStatus(e.message); });
  }

  window.TempoMatchCenter = { state: state, jumpTo: jumpTo, step: step, seek: seek, play: play, stop: stop,
    loadMatch: loadMatch, ready: null };
  window.TempoMatchCenter.ready = init();
}());
