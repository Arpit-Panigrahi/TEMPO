/**
 * TEMPO — Shared SkillCorner-Derived Pitch Replay Core
 * Single shared renderer, coordinate transform, Voronoi space-control,
 * and canonical TEMPO episode adapter used by Match Center (/matches),
 * focused /replay, and compatible workstation views.
 *
 * Adapted from SkillCorner/opendata Tracking Viewer (MIT License, rev 4340d2745728).
 */
(function (root, factory) {
  if (typeof define === 'function' && define.amd) {
    define([], factory);
  } else if (typeof module === 'object' && module.exports) {
    module.exports = factory();
  } else {
    root.SkillCornerReplayCore = factory();
  }
}(typeof globalThis !== 'undefined' ? globalThis : this, function () {
  'use strict';

  var PALETTE = {
    bg: '#161616',
    panel: '#0f0f0f',
    turfA: '#141414',
    turfB: '#191919',
    pitchLine: 'rgba(236, 234, 228, 0.9)',
    teamA: '#32fe6b',      // Home (SkillCorner green)
    teamB: '#7acbff',      // Away (SkillCorner sky blue)
    ref: '#cdcbc4',
    unassigned: '#56564f',
    ballFill: '#ecebe4',
    ballStroke: '#111111',
    labelFill: 'rgba(236, 234, 228, 0.92)',
    causalRisk: '#FF3B30',
    causalHeld: '#C9F0B1',
    causalHaloRisk: 'rgba(248, 81, 73, 0.45)',
    causalHaloHeld: 'rgba(201, 240, 181, 0.45)'
  };

  function isFiniteCoord(pt) {
    return Array.isArray(pt) && pt.length >= 2 && Number.isFinite(pt[0]) && Number.isFinite(pt[1]);
  }

  function isValidPointFlag(pt, flag) {
    return flag === true && isFiniteCoord(pt);
  }

  function lerp(a, b, t) {
    return a + (b - a) * t;
  }

  function parseTimestamp(str) {
    if (!str) return null;
    var parts = String(str).split(':');
    if (parts.length < 2) return null;
    var h = parseInt(parts[0], 10) || 0;
    var m = parseInt(parts[1], 10) || 0;
    var sec = parseFloat(parts[2] || '0');
    if (isNaN(sec)) sec = 0;
    return h * 3600 + m * 60 + sec;
  }

  function fmtClock(sec) {
    if (sec == null || !Number.isFinite(sec)) return '--:--';
    var clamped = Math.max(0, sec);
    var m = Math.floor(clamped / 60);
    var s = clamped - m * 60;
    return String(m).padStart(2, '0') + ':' + s.toFixed(1).padStart(4, '0');
  }

  function fmtClockShort(sec) {
    if (sec == null || !Number.isFinite(sec)) return '--:--';
    var clamped = Math.max(0, sec);
    var m = Math.floor(clamped / 60);
    var s = Math.floor(clamped - m * 60);
    return String(m).padStart(2, '0') + ':' + String(s).padStart(2, '0');
  }

  /**
   * Centered SkillCorner transform: x in [-L/2, L/2], y in [-W/2, W/2], origin="lower".
   */
  function getCenteredTransform(widthPx, heightPx, pitchLength, pitchWidth, marginFrac) {
    var W = Math.max(1, Number(widthPx) || 720);
    var H = Math.max(1, Number(heightPx) || 466);
    var L = Number(pitchLength) > 0 ? Number(pitchLength) : 105.0;
    var Wd = Number(pitchWidth) > 0 ? Number(pitchWidth) : 68.0;
    var mf = typeof marginFrac === 'number' && marginFrac >= 0 ? marginFrac : 0.06;
    var margin = mf * Math.min(W, H);
    var scale = Math.min((W - margin * 2) / L, (H - margin * 2) / Wd);
    var ox = W / 2;
    var oy = H / 2;
    return {
      ox: ox,
      oy: oy,
      scale: scale,
      L: L,
      Wd: Wd,
      W: W,
      H: H,
      toPx: function (x, y) { return [ox + x * scale, oy - y * scale]; },
      fromPx: function (px, py) { return [(px - ox) / scale, (oy - py) / scale]; }
    };
  }

  /**
   * Normalized [0..L] x [0..W] bounds aligned pixel-for-pixel with getCenteredTransform.
   */
  function getNormalizedBounds(widthPx, heightPx, pitchLength, pitchWidth, marginFrac) {
    var tr = getCenteredTransform(widthPx, heightPx, pitchLength, pitchWidth, marginFrac);
    var fw = tr.L * tr.scale;
    var fh = tr.Wd * tr.scale;
    var padX = tr.ox - fw / 2;
    var padY = tr.oy - fh / 2;
    return {
      L: tr.L,
      W_m: tr.Wd,
      W: tr.W,
      H: tr.H,
      padX: padX,
      padY: padY,
      fw: fw,
      fh: fh,
      scale: tr.scale,
      tr: tr,
      toX: function (x) { return padX + (x / tr.L) * fw; },
      toY: function (y) { return padY + ((tr.Wd - y) / tr.Wd) * fh; },
      fromX: function (px) { return Math.max(0, Math.min(tr.L, ((px - padX) / fw) * tr.L)); },
      fromY: function (py) { return Math.max(0, Math.min(tr.Wd, tr.Wd - ((py - padY) / fh) * tr.Wd)); }
    };
  }

  /**
   * Renders the SkillCorner turf stripes and FIFA regulation pitch markings onto a 2D context.
   */
  function drawPitchField(c, widthPx, heightPx, pitchLength, pitchWidth, options) {
    var opts = options || {};
    var tr = getCenteredTransform(widthPx, heightPx, pitchLength, pitchWidth, opts.marginFrac);
    var L = tr.L;
    var Wd = tr.Wd;
    var toPx = tr.toPx;

    c.save();
    if (opts.fillBackground !== false) {
      c.fillStyle = opts.bgColor || PALETTE.bg;
      c.fillRect(0, 0, tr.W, tr.H);
    }

    // 12 vertical mowing stripes matching SkillCorner Tracking Viewer
    var stripes = 12;
    for (var i = 0; i < stripes; i++) {
      c.fillStyle = (i % 2 === 0) ? (opts.turfA || PALETTE.turfA) : (opts.turfB || PALETTE.turfB);
      var x0 = -L / 2 + i * (L / stripes);
      var p0 = toPx(x0, Wd / 2);
      var p1 = toPx(x0 + L / stripes, -Wd / 2);
      c.fillRect(p0[0], p0[1], p1[0] - p0[0] + 0.5, p1[1] - p0[1]);
    }

    c.strokeStyle = opts.lineColor || PALETTE.pitchLine;
    c.lineWidth = Math.max(1.2, tr.scale * 0.03);
    c.lineCap = 'round';

    function rectM(x, y, w, h) {
      var a = toPx(x - w / 2, y + h / 2);
      var b = toPx(x + w / 2, y - h / 2);
      c.strokeRect(a[0], a[1], b[0] - a[0], b[1] - a[1]);
    }
    function lineM(x1, y1, x2, y2) {
      var a = toPx(x1, y1);
      var b = toPx(x2, y2);
      c.beginPath();
      c.moveTo(a[0], a[1]);
      c.lineTo(b[0], b[1]);
      c.stroke();
    }
    function circleM(x, y, r, a0, a1) {
      var center = toPx(x, y);
      c.beginPath();
      c.ellipse(center[0], center[1], r * tr.scale, r * tr.scale, 0, a0 || 0, a1 || Math.PI * 2);
      c.stroke();
    }

    // Outer boundary & halfway line
    rectM(0, 0, L, Wd);
    lineM(0, Wd / 2, 0, -Wd / 2);

    // Center circle & spot
    circleM(0, 0, 9.15);
    c.fillStyle = opts.lineColor || PALETTE.pitchLine;
    var cs = toPx(0, 0);
    c.beginPath();
    c.arc(cs[0], cs[1], Math.max(1.8, tr.scale * 0.05), 0, Math.PI * 2);
    c.fill();

    [-1, 1].forEach(function (side) {
      var gx = side * L / 2;
      var dir = -side;
      // Penalty area (40.32m x 16.5m) & Goal area (18.32m x 5.5m)
      rectM(gx + dir * 16.5 / 2, 0, 16.5, 40.32);
      rectM(gx + dir * 5.5 / 2, 0, 5.5, 18.32);
      // Penalty spot (11m)
      var sp = toPx(gx + dir * 11, 0);
      c.beginPath();
      c.arc(sp[0], sp[1], Math.max(1.8, tr.scale * 0.05), 0, Math.PI * 2);
      c.fill();
      // Goal frame behind line (2.4m x 7.32m)
      var ga = toPx(gx, 3.66);
      var gb = toPx(gx + dir * 2.4, -3.66);
      c.strokeRect(
        Math.min(ga[0], gb[0]),
        Math.min(ga[1], gb[1]),
        Math.abs(gb[0] - ga[0]) || 2,
        Math.abs(gb[1] - ga[1])
      );
      // Penalty D-arc (radius 9.15m)
      var ang = side > 0 ? [Math.PI * 0.72, Math.PI * 1.28] : [-Math.PI * 0.28, Math.PI * 0.28];
      circleM(gx + dir * 11, 0, 9.15, ang[0], ang[1]);
      // Corner arcs (1.0m radius)
      [1, -1].forEach(function (cs2) {
        var ca = toPx(gx, cs2 * Wd / 2);
        var mid = toPx(0, 0);
        var a1 = (mid[0] >= ca[0]) ? 0 : Math.PI;
        var a2 = (mid[1] >= ca[1]) ? Math.PI / 2 : -Math.PI / 2;
        var d = a2 - a1;
        while (d > Math.PI) d -= Math.PI * 2;
        while (d < -Math.PI) d += Math.PI * 2;
        c.beginPath();
        c.arc(ca[0], ca[1], Math.max(2.5, tr.scale * 1), a1, a1 + d, d < 0);
        c.stroke();
      });
    });

    c.restore();
    return tr;
  }

  function buildPitchCache(widthPx, heightPx, pitchLength, pitchWidth, options) {
    if (typeof document === 'undefined') return null;
    var oc = document.createElement('canvas');
    oc.width = Math.max(1, Math.round(widthPx));
    oc.height = Math.max(1, Math.round(heightPx));
    var c = oc.getContext('2d');
    if (c) drawPitchField(c, oc.width, oc.height, pitchLength, pitchWidth, options);
    return oc;
  }

  // ---------- Voronoi Space-Control (Half-Plane Clipping) ----------
  function pitchRectPoly(L, Wd) {
    return [
      { x: -L / 2, y: -Wd / 2 },
      { x: L / 2, y: -Wd / 2 },
      { x: L / 2, y: Wd / 2 },
      { x: -L / 2, y: Wd / 2 }
    ];
  }

  function clipHalfPlane(poly, mx, my, nx, ny) {
    var out = [];
    var n = poly.length;
    if (!n) return out;
    for (var i = 0; i < n; i++) {
      var cur = poly[i];
      var prev = poly[(i + n - 1) % n];
      var curD = (cur.x - mx) * nx + (cur.y - my) * ny;
      var prevD = (prev.x - mx) * nx + (prev.y - my) * ny;
      var curIn = curD <= 1e-9;
      var prevIn = prevD <= 1e-9;
      if (curIn !== prevIn) {
        var t = prevD / (prevD - curD);
        out.push({ x: prev.x + (cur.x - prev.x) * t, y: prev.y + (cur.y - prev.y) * t });
      }
      if (curIn) out.push(cur);
    }
    return out;
  }

  function computeVoronoiCells(points, pitchLength, pitchWidth) {
    var L = Number(pitchLength) > 0 ? Number(pitchLength) : 105.0;
    var Wd = Number(pitchWidth) > 0 ? Number(pitchWidth) : 68.0;
    var cells = [];
    for (var i = 0; i < points.length; i++) {
      var pi = points[i];
      var poly = pitchRectPoly(L, Wd);
      for (var j = 0; j < points.length && poly.length; j++) {
        if (j === i) continue;
        var pj = points[j];
        var nx = pj.x - pi.x;
        var ny = pj.y - pi.y;
        if (nx === 0 && ny === 0) continue;
        var mx = (pi.x + pj.x) / 2;
        var my = (pi.y + pj.y) / 2;
        poly = clipHalfPlane(poly, mx, my, nx, ny);
      }
      cells.push({ id: pi.id, team: pi.team, poly: poly });
    }
    return cells;
  }

  function polygonArea(poly) {
    var area = 0;
    var n = poly.length;
    for (var i = 0; i < n; i++) {
      var a = poly[i];
      var b = poly[(i + 1) % n];
      area += a.x * b.y - b.x * a.y;
    }
    return Math.abs(area) / 2;
  }

  function drawVoronoiCells(ctx, cells, toPxFn, colorForCellFn) {
    if (!ctx || !Array.isArray(cells)) return { aArea: 0, bArea: 0 };
    var aArea = 0;
    var bArea = 0;
    ctx.save();
    for (var i = 0; i < cells.length; i++) {
      var c = cells[i];
      if (!c.poly || c.poly.length < 3) continue;
      var col = colorForCellFn(c);
      ctx.beginPath();
      for (var k = 0; k < c.poly.length; k++) {
        var px = toPxFn(c.poly[k].x, c.poly[k].y);
        if (k === 0) ctx.moveTo(px[0], px[1]);
        else ctx.lineTo(px[0], px[1]);
      }
      ctx.closePath();
      ctx.fillStyle = col;
      ctx.globalAlpha = 0.22;
      ctx.fill();
      ctx.strokeStyle = col;
      ctx.globalAlpha = 0.85;
      ctx.lineWidth = 1.2;
      ctx.stroke();
      if (c.team === 'A') aArea += polygonArea(c.poly);
      else if (c.team === 'B') bArea += polygonArea(c.poly);
    }
    ctx.restore();
    return { aArea: aArea, bArea: bArea };
  }

  // ---------- Entity & Trail Drawing ----------
  function drawBallTrail(ctx, ballPts, toPxFn, lineWidth) {
    if (!ctx || !Array.isArray(ballPts)) return;
    ctx.save();
    for (var bi = 0; bi < ballPts.length - 1; bi++) {
      if (!ballPts[bi] || !ballPts[bi + 1]) continue;
      var ba = toPxFn(ballPts[bi].x, ballPts[bi].y);
      var bb = toPxFn(ballPts[bi + 1].x, ballPts[bi + 1].y);
      ctx.strokeStyle = PALETTE.ballFill;
      ctx.globalAlpha = 0.34 * (1 - bi / ballPts.length);
      ctx.lineWidth = lineWidth || 1.2;
      ctx.beginPath();
      ctx.moveTo(ba[0], ba[1]);
      ctx.lineTo(bb[0], bb[1]);
      ctx.stroke();
    }
    ctx.restore();
  }

  function drawPlayerDisc(ctx, px, py, opts) {
    var o = opts || {};
    var r = o.radius || 7;
    var fill = o.fillColor || PALETTE.teamA;
    var detected = o.detected !== false;
    var selected = Boolean(o.selected);
    var isCausal = Boolean(o.isCausal);
    var isWide = Boolean(o.isWide);

    ctx.save();
    ctx.globalAlpha = o.alpha != null ? o.alpha : (detected ? 1 : 0.55);

    if (isCausal) {
      ctx.beginPath();
      ctx.arc(px, py, r + 5, 0, Math.PI * 2);
      ctx.strokeStyle = isWide ? PALETTE.causalHaloRisk : PALETTE.causalHaloHeld;
      ctx.lineWidth = 2.5;
      ctx.stroke();
    }

    ctx.beginPath();
    ctx.arc(px, py, r, 0, Math.PI * 2);
    ctx.fillStyle = fill;
    ctx.fill();
    ctx.lineWidth = isCausal ? 2.2 : 1.5;
    ctx.strokeStyle = isCausal
      ? (isWide ? PALETTE.causalRisk : PALETTE.causalHeld)
      : (detected ? 'rgba(236, 234, 228, 0.85)' : 'rgba(236, 234, 228, 0.35)');
    if (!detected) ctx.setLineDash([2, 2]);
    ctx.stroke();
    ctx.setLineDash([]);

    if (selected) {
      ctx.globalAlpha = 1;
      ctx.beginPath();
      ctx.arc(px, py, r + 6, 0, Math.PI * 2);
      ctx.strokeStyle = PALETTE.ballFill;
      ctx.lineWidth = 2;
      ctx.stroke();
    }

    if (o.label != null && o.label !== '') {
      ctx.globalAlpha = o.alpha != null ? Math.max(0.75, o.alpha) : 1;
      ctx.font = '600 ' + Math.max(9.5, r * 1.15) + "px 'Cascadia Mono', 'IBM Plex Mono', ui-monospace, monospace";
      ctx.fillStyle = PALETTE.labelFill;
      ctx.textAlign = 'center';
      ctx.textBaseline = 'alphabetic';
      ctx.fillText(String(o.label), px, py - r - 5);
    }

    if (o.tag) {
      ctx.globalAlpha = 1;
      ctx.font = '700 8.5px ui-monospace, monospace';
      ctx.fillStyle = isWide ? '#FF7B72' : PALETTE.causalHeld;
      ctx.textAlign = 'center';
      ctx.textBaseline = 'top';
      ctx.fillText(o.tag, px, py + r + 4);
    }

    ctx.restore();
  }

  function drawBall(ctx, bx, by, radius, detected) {
    var r = Math.max(3, radius || 3.5);
    ctx.save();
    ctx.globalAlpha = detected === false ? 0.5 : 1;
    ctx.beginPath();
    ctx.arc(bx, by, r, 0, Math.PI * 2);
    ctx.fillStyle = PALETTE.ballFill;
    ctx.fill();
    ctx.lineWidth = 1.3;
    ctx.strokeStyle = PALETTE.ballStroke;
    ctx.stroke();
    ctx.restore();
  }

  // ---------- Canonical TEMPO Episode Adapter ----------
  function computeFpsFromFrames(frames, fallbackFps) {
    var fallback = Number(fallbackFps) > 0 ? Number(fallbackFps) : 25;
    if (!Array.isArray(frames) || frames.length < 2) return fallback;
    var deltas = [];
    var lastT = null;
    for (var i = 0; i < frames.length; i++) {
      var t = frames[i] && typeof frames[i].t === 'number' && Number.isFinite(frames[i].t) ? frames[i].t : null;
      if (t != null) {
        if (lastT != null) {
          var d = t - lastT;
          if (d > 0 && d < 1) deltas.push(d);
        }
        lastT = t;
      } else {
        lastT = null;
      }
    }
    if (!deltas.length) return fallback;
    deltas.sort(function (a, b) { return a - b; });
    var median = deltas[Math.floor(deltas.length / 2)];
    return median > 0 ? Math.round((1 / median) * 100) / 100 : fallback;
  }

  function adaptEpisodeToSkillCorner(ep, options) {
    var opts = options || {};
    var length = (ep.pitch_dims && ep.pitch_dims.length) || 105.0;
    var width = (ep.pitch_dims && ep.pitch_dims.width) || 68.0;
    var homeIds = ep.home_player_ids || [];
    var awayIds = ep.away_player_ids || [];
    var homeJerseys = ep.home_jerseys || [];
    var awayJerseys = ep.away_jerseys || [];

    var players = [];
    homeIds.forEach(function (id, i) {
      if (id) players.push({ id: id, team_id: 'home', number: homeJerseys[i], short_name: id });
    });
    awayIds.forEach(function (id, i) {
      if (id) players.push({ id: id, team_id: 'away', number: awayJerseys[i], short_name: id });
    });

    var times = ep.times_sec || [];
    var sourceIds = ep.source_frame_ids || [];
    var periods = ep.periods || [];
    var frames = times.map(function (time, i) {
      var framePlayers = [];
      ['home', 'away'].forEach(function (team) {
        var coordsRow = (ep[team + '_coords'] && ep[team + '_coords'][i]) || [];
        var validRow = (ep[team + '_xy_valid'] && ep[team + '_xy_valid'][i]) || [];
        var idRow = ep[team + '_player_ids'] || [];
        for (var j = 0; j < coordsRow.length; j++) {
          var pt = coordsRow[j];
          var isValid = opts.trustFiniteWithoutMask ? isFiniteCoord(pt) : isValidPointFlag(pt, validRow[j]);
          if (isValid && idRow[j]) {
            framePlayers.push({
              id: idRow[j],
              x: pt[0] - length / 2,
              y: pt[1] - width / 2,
              detected: true
            });
          }
        }
      });
      var ballPt = ep.ball_coords && ep.ball_coords[i];
      var ballValid = opts.trustFiniteWithoutMask
        ? isFiniteCoord(ballPt)
        : isValidPointFlag(ballPt, ep.ball_xy_valid && ep.ball_xy_valid[i]);
      return {
        frame: sourceIds[i] !== undefined ? sourceIds[i] : i,
        t: time,
        tStr: Number.isFinite(time) ? time.toFixed(2) + ' s' : '--:--',
        period: periods[i] !== undefined ? periods[i] : (ep.period || 1),
        players: framePlayers,
        ball: ballValid ? { x: ballPt[0] - length / 2, y: ballPt[1] - width / 2, detected: true } : null,
        possPlayer: null,
        possGroup: null
      };
    });

    return {
      frames: frames,
      match: {
        id: ep.match_id || null,
        home_team: { id: 'home', name: 'Home' },
        away_team: { id: 'away', name: 'Away' },
        pitch_length: length,
        pitch_width: width,
        players: players
      }
    };
  }

  return {
    PALETTE: PALETTE,
    isFiniteCoord: isFiniteCoord,
    isValidPointFlag: isValidPointFlag,
    lerp: lerp,
    parseTimestamp: parseTimestamp,
    fmtClock: fmtClock,
    fmtClockShort: fmtClockShort,
    getCenteredTransform: getCenteredTransform,
    getNormalizedBounds: getNormalizedBounds,
    drawPitchField: drawPitchField,
    buildPitchCache: buildPitchCache,
    pitchRectPoly: pitchRectPoly,
    clipHalfPlane: clipHalfPlane,
    computeVoronoiCells: computeVoronoiCells,
    polygonArea: polygonArea,
    drawVoronoiCells: drawVoronoiCells,
    drawBallTrail: drawBallTrail,
    drawPlayerDisc: drawPlayerDisc,
    drawBall: drawBall,
    computeFpsFromFrames: computeFpsFromFrames,
    adaptEpisodeToSkillCorner: adaptEpisodeToSkillCorner
  };
}));
