/**
 * TEMPO 064 \u2014 option overlay logic (pure functions + canvas drawing).
 *
 * Maps cached P3b RTON labels to plain-language statuses with a colour AND a shape,
 * builds the draw list for a moment, formats counts / risk / outcome text, and decides
 * keyboard navigation. No network access; usable from Node for tests.
 */
(function (root, factory) {
  if (typeof module === 'object' && module.exports) {
    module.exports = factory();
  } else {
    root.TempoOptionOverlay = factory();
  }
}(typeof globalThis !== 'undefined' ? globalThis : this, function () {
  'use strict';

  // RTON label -> product status. Colour is never the only cue: each status has its own shape.
  var STATUS = {
    robust: { key: 'safe', text: 'Safe', color: '#5BD69A', ink: '#04140B', shape: 'circle',
      blurb: 'Pass works in every way the defenders were modelled to react.' },
    fragile: { key: 'risky', text: 'Risky', color: '#F2C14E', ink: '#1D1400', shape: 'triangle',
      blurb: 'Pass works only if the defenders react in some ways.' },
    closed: { key: 'closed', text: 'Closed', color: '#FF6B5E', ink: '#240300', shape: 'square',
      blurb: 'No modelled defender reaction leaves this pass on.' }
  };
  var UNASSESSED = { key: 'unassessed', text: 'Not assessed', color: '#8A9387', ink: '#000000', shape: 'ring',
    blurb: 'Too close to the ball carrier to rate as a pass.' };
  var OPPONENT = '#5E665B';
  var CARRIER = '#FFFFFF';
  var ORDER = ['robust', 'fragile', 'closed'];

  function statusFor(label) {
    return Object.prototype.hasOwnProperty.call(STATUS, label) ? STATUS[label] : UNASSESSED;
  }

  function countOptions(labels) {
    var c = { safe: 0, risky: 0, closed: 0, unassessed: 0 };
    Object.keys(labels || {}).forEach(function (k) { c[statusFor(labels[k]).key] += 1; });
    return c;
  }

  function countsText(counts) {
    var parts = [counts.safe + ' safe', counts.risky + ' risky', counts.closed + ' closed'];
    if (counts.unassessed) parts.push(counts.unassessed + ' not assessed');
    return parts.join(' \u00b7 ');
  }

  function pct(p) {
    if (p == null || !isFinite(p)) return null;
    var v = p * 100;
    if (v < 1) return '<1%';
    if (v > 99) return '>99%';
    return Math.round(v) + '%';
  }

  // The registered label (P3b turnover_3s) counts a loss up to 3 s after this moment, timed from
  // provider events whose clock is approximate (a few losses are stamped just before it).
  var RISK_LABEL = 'Chance of losing the ball around this pass';
  var RISK_SUB = 'up to ~3 s after this moment \u00b7 approximate timing';

  function riskText(risk) {
    var v = pct(risk);
    return RISK_LABEL + ' (' + RISK_SUB + '): ' + (v == null ? 'unavailable' : v);
  }

  /**
   * Badge level relative to `baseRate`, the turnover rate of the scoring model's TRAINING
   * matches only (never the scored match). Without a base rate the badge stays neutral.
   */
  function riskLevel(risk, baseRate) {
    if (risk == null || !isFinite(risk)) return 'none';
    if (baseRate == null || !isFinite(baseRate) || baseRate <= 0) return 'typical';
    if (risk >= baseRate * 1.5) return 'high';
    if (risk <= baseRate * 0.6) return 'low';
    return 'typical';
  }

  function riskExplanation(model) {
    if (!model) return 'No risk model is available for this match.';
    var first = 'Estimated chance that this team loses the ball by about 3 s after this moment. ' +
      'It uses the ball carrier\u2019s position and speed, nearby opponents, pitch control and the ' +
      'safe / risky / closed counts, all 0.2 s before the pass. Loss times come from event data with ' +
      'an approximate clock, so a few losses are recorded slightly before this moment.';
    var base = pct(model.base_rate);
    var typical = base == null ? '' : ' Typical rate in the matches the model was fitted on: ' + base + '.';
    if (model.kind === 'development') {
      return first + typical + ' Development match: this match was used to tune the option settings; the ' +
        'risk model itself was fitted on the other nine matches.';
    }
    return first + typical + ' The model was fitted on the other ' + model.trained_on.length +
      ' matches and never saw this one.';
  }

  /** Default-pane sentence: the pass time is itself found after the fact. */
  function momentMeta(match, moment, vertical) {
    return directionText(match, moment.team, moment.direction, vertical) +
      '. Pass detected ~0.2 s later (found from ball movement after the fact).';
  }

  /** Plain-text summary of a paused moment for screen readers (aria-live). */
  function momentSummary(moment, total, match) {
    if (!moment) return '';
    var c = countOptions(moment.labels);
    var players = (match && match.players) || [];
    var opts = Object.keys(moment.labels || {}).map(Number).sort(function (a, b) {
      var sa = Number((players[a] || {}).shirt), sb = Number((players[b] || {}).shirt);
      return (isFinite(sa) ? sa : 1e9) - (isFinite(sb) ? sb : 1e9) || a - b;
    }).map(function (col) {
      var shirt = (players[col] || {}).shirt;
      return (shirt ? '#' + shirt : 'player') + ' ' + statusFor(moment.labels[String(col)]).text.toLowerCase();
    });
    var v = pct(moment.risk);
    return 'Moment ' + (moment.n + 1) + ' of ' + total + ': ' + c.safe + ' safe, ' + c.risky + ' risky, ' +
      c.closed + ' closed' + (c.unassessed ? ', ' + c.unassessed + ' not assessed' : '') +
      '; estimated risk ' + (v == null ? 'unavailable' : v) + '; options: ' + (opts.length ? opts.join(', ') : 'none') + '.';
  }

  /** Post-t* drawing (pass arrow, receiver ring) only while the after panel is open and loaded. */
  function showAfterLayers(afterOpen, after) {
    return !!(afterOpen && after);
  }

  function teamName(match, team) {
    return (match && match.teams && match.teams[team]) || (team === 'home' ? 'Home' : 'Away');
  }

  /** Arrow for an attacking direction; on a vertical (rotated) pitch left-to-right points up. */
  function arrowFor(direction, vertical) {
    if (direction === 'left_to_right') return vertical ? '\u2191' : '\u2192';
    if (direction === 'right_to_left') return vertical ? '\u2193' : '\u2190';
    return '';
  }

  function directionText(match, team, direction, vertical) {
    return teamName(match, team) + ' on the ball, attacking ' + arrowFor(direction, vertical);
  }

  function fmtClock(period, clockS) {
    var base = period === 2 ? 45 * 60 : period > 2 ? (90 + (period - 3) * 15) * 60 : 0;
    var s = Math.max(0, Math.floor(base + (clockS || 0)));
    var m = Math.floor(s / 60);
    return String(m).padStart(2, '0') + ':' + String(s % 60).padStart(2, '0');
  }

  /**
   * Draw list for a paused moment. `snap` is [[col, x_dm, y_dm], ...] (decimetres,
   * lower-left origin); `toPx(x_m, y_m)` maps metres to canvas pixels.
   */
  function buildOverlay(moment, match, toPx) {
    var players = match.players || [];
    var ball = match.ball_col;
    var carrierTeam = moment.team;
    var out = [];
    (moment.snap || []).forEach(function (e) {
      var col = e[0];
      var p = toPx(e[1] / 10, e[2] / 10);
      if (col === ball) {
        out.push({ kind: 'ball', col: col, x: p[0], y: p[1] });
        return;
      }
      var info = players[col] || {};
      if (col === moment.carrier) {
        out.push({ kind: 'carrier', col: col, x: p[0], y: p[1], shape: 'circle', color: CARRIER,
          ink: '#000000', label: info.shirt || '' });
      } else if (info.team === carrierTeam) {
        var label = Object.prototype.hasOwnProperty.call(moment.labels, String(col)) ? moment.labels[String(col)] : null;
        var st = statusFor(label);
        out.push({ kind: 'teammate', col: col, x: p[0], y: p[1], status: st.key, shape: st.shape,
          color: st.color, ink: st.ink, label: info.shirt || '' });
      } else {
        out.push({ kind: 'opponent', col: col, x: p[0], y: p[1], shape: 'circle', color: OPPONENT,
          ink: '#FFFFFF', label: '' });
      }
    });
    // Opponents first, then teammates, then carrier and ball on top.
    var rank = { opponent: 0, teammate: 1, carrier: 2, ball: 3 };
    return out.sort(function (a, b) { return rank[a.kind] - rank[b.kind]; });
  }

  function afterText(after, match) {
    if (!after) return { choice: '', result: '', turnover: '' };
    var who = after.receiver_shirt ? '#' + after.receiver_shirt : 'a teammate';
    var rated = after.receiver_label_at_tstar !== undefined && after.receiver_label_at_tstar !== null
      ? ' (rated ' + statusFor(after.receiver_label_at_tstar).text.toLowerCase() + ' before the pass)'
      : (after.receiver != null ? ' (not rated before the pass)' : '');
    var choice = after.receiver != null ? 'Passed to ' + who + rated + '.'
      : 'The data does not record which teammate the pass was meant for.';
    var result = after.outcome === 'complete' ? 'The pass was completed.'
      : after.outcome === 'incomplete' ? 'The pass did not reach a teammate.' : 'Pass outcome unknown.';
    var turnover;
    if (after.turnover_3s === 1) {
      var t = after.loss_after_tstar_s;
      if (t != null && t < 0) {
        // Registered label unchanged; the event clock puts this loss before the paused moment.
        turnover = 'Ball lost around the pass (clock shows ' + Math.abs(t).toFixed(1) +
          ' s before this moment; event timing is approximate).';
      } else {
        turnover = 'Turnover: the ball was lost within 3 s' + (t != null ? ' (after ' + t.toFixed(1) + ' s).' : '.');
      }
    } else if (after.turnover_3s === 0) {
      turnover = 'No turnover within 3 s.';
    } else {
      turnover = 'Turnover within 3 s could not be determined.';
    }
    return { choice: choice, result: result, turnover: turnover };
  }

  // ------------------------------------------------------------ navigation ---
  function keyAction(ev) {
    if (!ev || ev.altKey || ev.ctrlKey || ev.metaKey) return null;
    var t = ev.target || {};
    var tag = t.tagName ? t.tagName.toUpperCase() : '';
    if (tag === 'INPUT' || tag === 'SELECT' || tag === 'TEXTAREA') return null;
    var role = t.getAttribute ? t.getAttribute('role') : null;
    if (role === 'slider') return null;               // the timeline slider handles its own keys
    switch (ev.key) {
      case 'ArrowRight': case 'n': case 'N': case ']': return 'next';
      case 'ArrowLeft': case 'p': case 'P': case '[': return 'prev';
      case ' ': case 'k': case 'K':
        // Space activates a focused button or disclosure (<summary>); it must not start playback.
        return (tag === 'BUTTON' || tag === 'SUMMARY') && ev.key === ' ' ? null : 'toggle';
      default: return null;
    }
  }

  // ------------------------------------------------------- timeline slider ---
  function periodList(periods) {
    return (periods || []).slice().sort(function (a, b) { return a.period - b.period; });
  }

  /** Seconds from kick-off of the first listed period, summing earlier periods' durations. */
  function globalPos(periods, period, clockS) {
    var g = 0, ps = periodList(periods);
    for (var i = 0; i < ps.length; i++) {
      if (ps[i].period === period) return g + Math.max(0, Math.min(ps[i].duration_s, clockS));
      g += ps[i].duration_s;
    }
    return g;
  }

  function totalDuration(periods) {
    return periodList(periods).reduce(function (a, p) { return a + p.duration_s; }, 0);
  }

  function fromGlobal(periods, g) {
    var ps = periodList(periods);
    if (!ps.length) return { period: 1, clock: 0 };
    var left = Math.max(0, g);
    for (var i = 0; i < ps.length; i++) {
      if (left < ps[i].duration_s || i === ps.length - 1) {
        return { period: ps[i].period, clock: Math.min(left, ps[i].duration_s) };
      }
      left -= ps[i].duration_s;
    }
    return { period: ps[ps.length - 1].period, clock: ps[ps.length - 1].duration_s };
  }

  /** New replay position for a key on the timeline slider, or null for keys it ignores. */
  function sliderKey(key, periods, period, clockS) {
    var total = totalDuration(periods), g = globalPos(periods, period, clockS), step = { ArrowRight: 5,
      ArrowUp: 5, ArrowLeft: -5, ArrowDown: -5, PageUp: 60, PageDown: -60 }[key];
    if (key === 'Home') return fromGlobal(periods, 0);
    if (key === 'End') return fromGlobal(periods, total);
    if (step == null) return null;
    return fromGlobal(periods, Math.max(0, Math.min(total, g + step)));
  }

  function position(period, clockS) { return period * 1e6 + clockS; }

  /** Index of the next/previous moment relative to the current moment or replay position. */
  function stepMoment(moments, current, dir, period, clockS) {
    if (!moments.length) return -1;
    if (current != null && current >= 0) {
      var j = current + (dir > 0 ? 1 : -1);
      return Math.max(0, Math.min(moments.length - 1, j));
    }
    var here = position(period || 1, clockS || 0);
    if (dir > 0) {
      for (var i = 0; i < moments.length; i++) {
        if (position(moments[i].period, moments[i].clock_s) > here + 1e-6) return i;
      }
      return moments.length - 1;
    }
    for (var k = moments.length - 1; k >= 0; k--) {
      if (position(moments[k].period, moments[k].clock_s) < here - 1e-6) return k;
    }
    return 0;
  }

  /** Nearest moment within `tolS` seconds of a clicked timeline position, else -1. */
  function nearestMoment(moments, period, clockS, tolS) {
    var best = -1, bestD = Infinity;
    for (var i = 0; i < moments.length; i++) {
      if (moments[i].period !== period) continue;
      var d = Math.abs(moments[i].clock_s - clockS);
      if (d < bestD) { bestD = d; best = i; }
    }
    return bestD <= tolS ? best : -1;
  }

  // ------------------------------------------------------------ chunk cache ---
  /**
   * Replay chunk cache keyed by match. `fetcher(matchId, period, chunk)` returns a promise.
   * A request started for an older generation (a previous match) never writes into, or
   * deletes from, the current entries: failures only drop their own entry.
   */
  function createChunkCache(fetcher) {
    var entries = {}, generation = 0, matchId = null;
    function key(m, p, c) { return m + '|' + p + '|' + c; }
    return {
      reset: function (m) { matchId = m; generation += 1; entries = {}; return generation; },
      generation: function () { return generation; },
      get: function (p, c) { var e = entries[key(matchId, p, c)]; return e ? e.data : null; },
      has: function (p, c) { return Object.prototype.hasOwnProperty.call(entries, key(matchId, p, c)); },
      load: function (p, c) {
        var k = key(matchId, p, c), gen = generation, m = matchId;
        if (entries[k]) return entries[k].promise;
        var entry = { data: null, promise: null };
        var table = entries;
        entry.promise = Promise.resolve().then(function () { return fetcher(m, p, c); }).then(function (d) {
          if (gen === generation && table[k] === entry) entry.data = d;
          return d;
        }, function (err) {
          if (table[k] === entry) delete table[k];   // only this request's own entry
          throw err;
        });
        entries[k] = entry;
        return entry.promise;
      }
    };
  }

  // ------------------------------------------------------------ view guard ---
  /**
   * Async UI updates (status line, overlay, moment panel) must only land on the view that asked
   * for them. A ticket records the match and a generation; every new match load, seek, jump or
   * play takes a new ticket, so a late reply for an older one is dropped.
   */
  function createViewGuard() {
    var gen = 0, matchId = null;
    return {
      next: function (m) { if (m !== undefined) matchId = m; gen += 1; return { gen: gen, match: matchId }; },
      current: function (t) { return !!t && t.gen === gen && t.match === matchId; }
    };
  }

  /** Run onOk / onErr for `promise` only if `ticket` is still current. Returns a settled promise. */
  function whenCurrent(guard, ticket, promise, onOk, onErr) {
    return promise.then(function (v) {
      if (guard.current(ticket) && onOk) onOk(v);
    }, function (e) {
      if (guard.current(ticket) && onErr) onErr(e);
    });
  }

  // --------------------------------------------------------- timeline picks ---
  var MIN_TICK_GAP_PX = 12;   // precise tick selection only when ticks are this far apart
  var TICK_HIT_PX = 6;

  /**
   * Moment index picked by a click at `clockS` on period `period`'s track, or -1 to seek.
   * Touch (coarse pointer) always seeks; elsewhere a tick is picked only if it is within
   * TICK_HIT_PX of the click and its neighbours are at least MIN_TICK_GAP_PX away.
   */
  function timelinePick(moments, period, clockS, pxPerS, coarse) {
    if (coarse || !(pxPerS > 0)) return -1;
    var i = nearestMoment(moments, period, clockS, TICK_HIT_PX / pxPerS);
    if (i < 0) return -1;
    var t = moments[i].clock_s;
    for (var j = 0; j < moments.length; j++) {
      if (j === i || moments[j].period !== period) continue;
      if (Math.abs(moments[j].clock_s - t) * pxPerS < MIN_TICK_GAP_PX) return -1;
    }
    return i;
  }

  /** The closest moment to a replay position in the same period, with its signed offset. */
  function nearestChip(moments, period, clockS) {
    var i = nearestMoment(moments, period, clockS, Infinity);
    if (i < 0) return null;
    var dt = moments[i].clock_s - clockS;
    var a = Math.abs(dt);
    var when = a < 0.05 ? 'here' : (a < 10 ? a.toFixed(1) : String(Math.round(a))) + ' s ' + (dt > 0 ? 'later' : 'earlier');
    return { index: i, n: moments[i].n, dt: dt,
      text: 'Nearest moment: ' + (moments[i].n + 1) + ' \u00b7 ' + fmtClock(period, moments[i].clock_s) + ' (' + when + ')' };
  }

  /** Base64 little-endian int16 (frame chunk payload) to an Int16Array. */
  function decodeI16(b64) {
    var bin = atob(b64), n = bin.length >> 1, out = new Int16Array(n);
    for (var i = 0; i < n; i++) {
      var v = bin.charCodeAt(2 * i) | (bin.charCodeAt(2 * i + 1) << 8);
      out[i] = v > 32767 ? v - 65536 : v;
    }
    return out;
  }

  // --------------------------------------------------------------- drawing ---
  function shapePath(ctx, shape, x, y, r) {
    ctx.beginPath();
    if (shape === 'triangle') {
      var h = r * 1.25;
      ctx.moveTo(x, y - h);
      ctx.lineTo(x + h * 0.95, y + h * 0.62);
      ctx.lineTo(x - h * 0.95, y + h * 0.62);
      ctx.closePath();
    } else if (shape === 'square') {
      var s = r * 0.92;
      ctx.rect(x - s, y - s, s * 2, s * 2);
    } else {
      ctx.arc(x, y, r, 0, Math.PI * 2);
    }
  }

  function drawPrimitive(ctx, p, r) {
    ctx.save();
    if (p.kind === 'ball') {
      ctx.beginPath();
      ctx.arc(p.x, p.y, Math.max(3, r * 0.42), 0, Math.PI * 2);
      ctx.fillStyle = '#FFFFFF';
      ctx.fill();
      ctx.lineWidth = 1.4;
      ctx.strokeStyle = '#000000';
      ctx.stroke();
      ctx.restore();
      return;
    }
    if (p.kind === 'opponent') {
      shapePath(ctx, 'circle', p.x, p.y, r * 0.78);
      ctx.fillStyle = p.color;
      ctx.globalAlpha = 0.9;
      ctx.fill();
      ctx.globalAlpha = 1;
      ctx.lineWidth = 1.2;
      ctx.strokeStyle = 'rgba(236,234,228,0.55)';
      ctx.stroke();
      ctx.restore();
      return;
    }
    if (p.kind === 'carrier') {
      ctx.beginPath();
      ctx.arc(p.x, p.y, r + 4, 0, Math.PI * 2);
      ctx.lineWidth = 2;
      ctx.strokeStyle = 'rgba(255,255,255,0.85)';
      ctx.stroke();
    }
    if (p.shape === 'ring') {
      shapePath(ctx, 'circle', p.x, p.y, r * 0.85);
      ctx.setLineDash([3, 2.5]);
      ctx.lineWidth = 2;
      ctx.strokeStyle = p.color;
      ctx.stroke();
      ctx.setLineDash([]);
    } else {
      shapePath(ctx, p.shape, p.x, p.y, r);
      ctx.fillStyle = p.color;
      ctx.fill();
      ctx.lineWidth = 1.5;
      ctx.strokeStyle = 'rgba(0,0,0,0.75)';
      ctx.stroke();
      if (p.shape === 'square' && !p.label) {  // cross only where no number is drawn
        var s = r * 0.42;
        ctx.beginPath();
        ctx.moveTo(p.x - s, p.y - s); ctx.lineTo(p.x + s, p.y + s);
        ctx.moveTo(p.x + s, p.y - s); ctx.lineTo(p.x - s, p.y + s);
        ctx.lineWidth = 1.6;
        ctx.strokeStyle = 'rgba(36,3,0,0.55)';
        ctx.stroke();
      }
    }
    if (p.label) {
      ctx.font = '700 ' + Math.max(9, Math.round(r * 1.02)) + "px 'Segoe UI', system-ui, sans-serif";
      ctx.textAlign = 'center';
      ctx.textBaseline = 'middle';
      ctx.fillStyle = p.shape === 'ring' ? '#E6EBE4' : p.ink;
      ctx.fillText(String(p.label), p.x, p.y + (p.shape === 'triangle' ? r * 0.18 : 0.5));
    }
    ctx.restore();
  }

  function drawOverlay(ctx, prims, r) {
    for (var i = 0; i < prims.length; i++) drawPrimitive(ctx, prims[i], r);
  }

  function drawLegendIcon(canvas, statusKey) {
    var st = statusKey === 'safe' ? STATUS.robust : statusKey === 'risky' ? STATUS.fragile
      : statusKey === 'closed' ? STATUS.closed : UNASSESSED;
    var ctx = canvas.getContext('2d');
    var w = canvas.width, h = canvas.height;
    ctx.clearRect(0, 0, w, h);
    drawPrimitive(ctx, { kind: 'teammate', x: w / 2, y: h / 2, shape: st.shape, color: st.color, ink: st.ink,
      label: '' }, Math.min(w, h) * 0.36);
  }

  return {
    STATUS: STATUS, UNASSESSED: UNASSESSED, ORDER: ORDER,
    statusFor: statusFor, countOptions: countOptions, countsText: countsText,
    pct: pct, riskText: riskText, riskLevel: riskLevel, riskExplanation: riskExplanation,
    RISK_LABEL: RISK_LABEL, RISK_SUB: RISK_SUB, momentMeta: momentMeta, momentSummary: momentSummary,
    showAfterLayers: showAfterLayers, globalPos: globalPos, fromGlobal: fromGlobal, totalDuration: totalDuration,
    sliderKey: sliderKey, createChunkCache: createChunkCache, createViewGuard: createViewGuard,
    whenCurrent: whenCurrent, timelinePick: timelinePick, nearestChip: nearestChip,
    MIN_TICK_GAP_PX: MIN_TICK_GAP_PX,
    teamName: teamName, arrowFor: arrowFor, directionText: directionText, fmtClock: fmtClock,
    buildOverlay: buildOverlay, afterText: afterText,
    keyAction: keyAction, stepMoment: stepMoment, nearestMoment: nearestMoment, decodeI16: decodeI16,
    shapePath: shapePath, drawPrimitive: drawPrimitive, drawOverlay: drawOverlay, drawLegendIcon: drawLegendIcon
  };
}));
