/* TEMPO V2 Factual Pitch Canvas Renderer (V2-001D-1).
 * Draws static regulation pitch into an offscreen buffer on resize/dimension change,
 * renders only observed factual positions with distinct shape+colour per team,
 * omits unobserved entities cleanly, and never adds trails, smoothing, or tactical overlays.
 */
(function (root, factory) {
  if (typeof module === 'object' && module.exports) {
    module.exports = factory();
  } else {
    root.TempoV2PitchRenderer = factory();
  }
}(typeof globalThis !== 'undefined' ? globalThis : this, function () {
  'use strict';

  var HOME_FILL = '#1B4D89'; // Deep navy circle
  var AWAY_FILL = '#B84A14'; // Burnt terracotta rounded square
  var TURF_BASE = '#2F6E49'; // Calm matte green
  var TURF_BORDER = '#275C3D';
  var STRIPE_LIGHT = 'rgba(255, 255, 255, 0.035)';
  var PITCH_LINE = 'rgba(255, 255, 255, 0.90)';

  function drawRoundedRect(ctx, x, y, w, h, r) {
    var rr = Math.min(r, w / 2, h / 2);
    ctx.beginPath();
    ctx.moveTo(x + rr, y);
    ctx.lineTo(x + w - rr, y);
    ctx.quadraticCurveTo(x + w, y, x + w, y + rr);
    ctx.lineTo(x + w, y + h - rr);
    ctx.quadraticCurveTo(x + w, y + h, x + w - rr, y + h);
    ctx.lineTo(x + rr, y + h);
    ctx.quadraticCurveTo(x, y + h, x, y + h - rr);
    ctx.lineTo(x, y + rr);
    ctx.quadraticCurveTo(x, y, x + rr, y);
    ctx.closePath();
  }

  function createPitchRenderer(canvas, geomApi) {
    var ctx = canvas.getContext('2d');
    var offscreen = document.createElement('canvas');
    var offCtx = offscreen.getContext('2d');
    var cssW = 960;
    var cssH = 620;
    var dpr = 1;
    var cachedKey = '';
    var lastTransform = null;

    function buildPitchCache(transform) {
      var markings = geomApi.getPitchMarkings(transform.L, transform.W_m);
      var key = [cssW, cssH, dpr, transform.L, transform.W_m, transform.flip180].join(':');
      if (key === cachedKey) return;
      cachedKey = key;

      offscreen.width = Math.round(cssW * dpr);
      offscreen.height = Math.round(cssH * dpr);
      offCtx.setTransform(dpr, 0, 0, dpr, 0, 0);

      // Surround apron & calm matte grass
      offCtx.fillStyle = TURF_BORDER;
      offCtx.fillRect(0, 0, cssW, cssH);

      var toX = transform.toX;
      var toY = transform.toY;
      var minX = Math.min(toX(0), toX(markings.length));
      var maxX = Math.max(toX(0), toX(markings.length));
      var minY = Math.min(toY(0), toY(markings.width));
      var maxY = Math.max(toY(0), toY(markings.width));
      var fw = maxX - minX;
      var fh = maxY - minY;

      offCtx.fillStyle = TURF_BASE;
      offCtx.fillRect(minX, minY, fw, fh);

      // Subtle alternating mowing stripes (10 strips)
      offCtx.fillStyle = STRIPE_LIGHT;
      var stripW = fw / 10;
      for (var s = 0; s < 10; s += 2) {
        offCtx.fillRect(minX + s * stripW, minY, stripW, fh);
      }

      offCtx.strokeStyle = PITCH_LINE;
      offCtx.fillStyle = PITCH_LINE;
      offCtx.lineWidth = Math.max(1.5, Math.min(2.2, cssW / 550));
      offCtx.lineCap = 'round';
      offCtx.lineJoin = 'round';

      // Outer touchlines
      offCtx.strokeRect(minX, minY, fw, fh);

      // Halfway line
      var midX = toX(markings.halfwayLine.x);
      offCtx.beginPath();
      offCtx.moveTo(midX, minY);
      offCtx.lineTo(midX, maxY);
      offCtx.stroke();

      // Center circle & spot
      var scaleX = fw / markings.length;
      var scaleY = fh / markings.width;
      var ccX = toX(markings.centerCircle.x);
      var ccY = toY(markings.centerCircle.y);
      offCtx.beginPath();
      offCtx.ellipse(ccX, ccY, markings.centerCircle.radius * scaleX, markings.centerCircle.radius * scaleY, 0, 0, Math.PI * 2);
      offCtx.stroke();

      offCtx.beginPath();
      offCtx.arc(toX(markings.centerSpot.x), toY(markings.centerSpot.y), Math.max(2.5, markings.centerSpot.radius * scaleX), 0, Math.PI * 2);
      offCtx.fill();

      function strokeBox(b) {
        var bx0 = toX(b.x1), bx1 = toX(b.x2);
        var by0 = toY(b.y1), by1 = toY(b.y2);
        offCtx.strokeRect(Math.min(bx0, bx1), Math.min(by0, by1), Math.abs(bx1 - bx0), Math.abs(by1 - by0));
      }

      strokeBox(markings.leftPenaltyBox);
      strokeBox(markings.rightPenaltyBox);
      strokeBox(markings.leftGoalArea);
      strokeBox(markings.rightGoalArea);

      // Goals outside goal lines
      offCtx.save();
      offCtx.strokeStyle = 'rgba(255, 255, 255, 0.78)';
      strokeBox(markings.leftGoal);
      strokeBox(markings.rightGoal);
      offCtx.restore();

      // Penalty spots
      [markings.leftPenaltySpot, markings.rightPenaltySpot].forEach(function (sp) {
        offCtx.beginPath();
        offCtx.arc(toX(sp.x), toY(sp.y), Math.max(2.5, 0.25 * scaleX), 0, Math.PI * 2);
        offCtx.fill();
      });

      // Penalty D-arcs: compute polyline in metric coordinates so flip180 handles orientation cleanly
      function drawMetricArc(cx, cy, r, a0, a1) {
        offCtx.beginPath();
        var steps = 28;
        for (var i = 0; i <= steps; i++) {
          var a = a0 + ((a1 - a0) * i) / steps;
          var px = toX(cx + r * Math.cos(a));
          var py = toY(cy + r * Math.sin(a));
          if (i === 0) offCtx.moveTo(px, py);
          else offCtx.lineTo(px, py);
        }
        offCtx.stroke();
      }
      drawMetricArc(markings.leftPenaltyArc.x, markings.leftPenaltyArc.y, markings.leftPenaltyArc.radius, markings.leftPenaltyArc.startAngle, markings.leftPenaltyArc.endAngle);
      drawMetricArc(markings.rightPenaltyArc.x, markings.rightPenaltyArc.y, markings.rightPenaltyArc.radius, markings.rightPenaltyArc.startAngle, markings.rightPenaltyArc.endAngle);

      // Corner arcs (1.0m radius clipped inside pitch corners)
      var cr = markings.cornerArcs[0].radius;
      drawMetricArc(0, 0, cr, 0, Math.PI / 2);
      drawMetricArc(markings.length, 0, cr, Math.PI / 2, Math.PI);
      drawMetricArc(markings.length, markings.width, cr, Math.PI, Math.PI * 1.5);
      drawMetricArc(0, markings.width, cr, Math.PI * 1.5, Math.PI * 2);
    }

    function measureAndResize(pitchL, pitchW, flip180) {
      var container = canvas.parentElement || canvas;
      // Never pin inline pixel width wider than parent when shrinking grid/viewport
      canvas.style.width = '100%';
      canvas.style.height = 'auto';
      var rawW = container.clientWidth || container.getBoundingClientRect().width || 960;
      var availW = Math.max(200, Math.floor(rawW));
      var L = pitchL || 105.0;
      var W = pitchW || 68.0;
      // Preserve true 105:68 regulation aspect inside padding while keeping 1280x720 desktop transport visible
      var aspect = L / W;
      var availH = Math.max(140, Math.round(availW / aspect));
      if (typeof window !== 'undefined' && window.innerWidth >= 1121 && window.innerHeight > 480) {
        var maxDesktopH = Math.max(240, Math.floor(window.innerHeight - 405));
        availH = Math.min(availH, maxDesktopH);
      }
      cssW = availW;
      cssH = availH;
      dpr = Math.min(window.devicePixelRatio || 1, 2);

      var targetW = Math.round(cssW * dpr);
      var targetH = Math.round(cssH * dpr);
      if (canvas.width !== targetW || canvas.height !== targetH) {
        canvas.width = targetW;
        canvas.height = targetH;
      }

      lastTransform = geomApi.createTransform({
        canvasW: cssW,
        canvasH: cssH,
        pitchL: L,
        pitchW: W,
        flip180: Boolean(flip180),
      });
      buildPitchCache(lastTransform);
      return lastTransform;
    }

    function render(frame, opts) {
      var cfg = opts || {};
      var dims = (frame && Array.isArray(frame.pitch_dimensions_m) && frame.pitch_dimensions_m.length === 2)
        ? frame.pitch_dimensions_m
        : (cfg.pitchDims || [105.0, 68.0]);
      var transform = measureAndResize(dims[0], dims[1], Boolean(cfg.flip180));

      ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
      ctx.clearRect(0, 0, cssW, cssH);
      ctx.drawImage(offscreen, 0, 0, cssW, cssH);

      if (!frame || !frame.players) {
        return { transform: transform, drawnPlayers: 0, ballDrawn: false };
      }

      if (cfg.direction && typeof window !== 'undefined' && window.TempoV2Direction) window.TempoV2Direction.draw(ctx, transform, cfg.direction);
      if (cfg.analysis && typeof window !== 'undefined' && window.TempoV2ScienceLayer) {
        window.TempoV2ScienceLayer.draw(ctx, transform, cfg.analysis, frame);
      }

      var radius = cssW < 420
        ? Math.max(7.5, Math.min(12, transform.scale * 1.45))
        : Math.max(10, Math.min(16, transform.scale * 1.45));
      var jerseyFont = cssW < 420
        ? '700 11px "Segoe UI", system-ui, -apple-system, sans-serif'
        : '700 14px "Segoe UI", system-ui, -apple-system, sans-serif';
      var selectedId = cfg.selectedPlayerId || null;
      var hoveredId = cfg.hoveredPlayerId || null;
      var rosterMap = cfg.rosterMap || {};
      var pids = Object.keys(frame.players);
      var drawnPlayers = 0;

      // Sort so selected player draws last on top without occlusion
      pids.sort(function (a, b) {
        if (a === selectedId) return 1;
        if (b === selectedId) return -1;
        return a.localeCompare(b);
      });

      for (var i = 0; i < pids.length; i++) {
        var pid = pids[i];
        var p = frame.players[pid];
        if (!p || p.observed !== true || !geomApi.isFinitePair(p.xy_m)) continue;

        var px = transform.toX(p.xy_m[0]);
        var py = transform.toY(p.xy_m[1]);
        var isHome = p.team_id === 'home';
        var isSel = pid === selectedId;
        var isHov = pid === hoveredId;

        ctx.save();
        if (isSel || isHov) {
          ctx.beginPath();
          ctx.arc(px, py, radius + 5, 0, Math.PI * 2);
          ctx.strokeStyle = isSel ? '#111413' : 'rgba(17, 20, 19, 0.75)';
          ctx.lineWidth = isSel ? 3 : 2;
          ctx.stroke();

          ctx.beginPath();
          ctx.arc(px, py, radius + 2.5, 0, Math.PI * 2);
          ctx.strokeStyle = '#FFFFFF';
          ctx.lineWidth = 2;
          ctx.stroke();
        }

        ctx.fillStyle = isHome ? HOME_FILL : AWAY_FILL;
        ctx.strokeStyle = '#FFFFFF';
        ctx.lineWidth = 2;

        if (isHome) {
          // Home team: Circle marker
          ctx.beginPath();
          ctx.arc(px, py, radius, 0, Math.PI * 2);
          ctx.fill();
          ctx.stroke();
        } else {
          // Away team: Rounded square marker (distinct shape + colour)
          var side = radius * 1.82;
          drawRoundedRect(ctx, px - side / 2, py - side / 2, side, side, 4.5);
          ctx.fill();
          ctx.stroke();
        }

        if (p.shirt_number !== null && p.shirt_number !== undefined && String(p.shirt_number).trim() !== '') {
          ctx.fillStyle = '#FFFFFF';
          ctx.font = jerseyFont;
          ctx.textAlign = 'center';
          ctx.textBaseline = 'middle';
          ctx.fillText(String(p.shirt_number), px, py + 0.5);
        }
        ctx.restore();
        drawnPlayers += 1;
      }

      // Draw callout label ONLY for selected/hovered player so labels never collide
      var focusId = selectedId || hoveredId;
      if (focusId && frame.players[focusId] && frame.players[focusId].observed === true && geomApi.isFinitePair(frame.players[focusId].xy_m)) {
        var fp = frame.players[focusId];
        var fpx = transform.toX(fp.xy_m[0]);
        var fpy = transform.toY(fp.xy_m[1]);
        var metaP = rosterMap[focusId];
        var teamWord = fp.team_id === 'home' ? (cfg.homeLabel || 'Home') : (cfg.awayLabel || 'Away');
        var numStr = fp.shirt_number ? (' #' + fp.shirt_number) : '';
        var lbl = numStr
          ? (teamWord + numStr)
          : (metaP && metaP.source_label ? (teamWord + ' (' + metaP.source_label + ')') : teamWord);

        ctx.save();
        ctx.font = '700 14px "Segoe UI", system-ui, -apple-system, sans-serif';
        var tw = ctx.measureText(lbl).width;
        var boxW = tw + 16;
        var boxH = 26;
        var bx = Math.max(8, Math.min(cssW - boxW - 8, fpx - boxW / 2));
        var preferAbove = fpy > boxH + radius + 12;
        var by = preferAbove ? (fpy - radius - boxH - 8) : (fpy + radius + 8);
        if (frame.ball && frame.ball.observed === true && geomApi.isFinitePair(frame.ball.xy_m)) {
          var testBx = transform.toX(frame.ball.xy_m[0]);
          var testBy = transform.toY(frame.ball.xy_m[1]);
          var overlapsBall = testBx >= bx - 10 && testBx <= bx + boxW + 10 && testBy >= by - 10 && testBy <= by + boxH + 10;
          if (overlapsBall) {
            var altBy = preferAbove ? (fpy + radius + 8) : (fpy - radius - boxH - 8);
            if (altBy >= 4 && altBy + boxH <= cssH - 4) by = altBy;
          }
        }
        ctx.fillStyle = '#1C1F1E';
        drawRoundedRect(ctx, bx, by, boxW, boxH, 4);
        ctx.fill();
        ctx.strokeStyle = '#FFFFFF';
        ctx.lineWidth = 1.5;
        ctx.stroke();
        ctx.fillStyle = '#FFFFFF';
        ctx.textAlign = 'left';
        ctx.textBaseline = 'middle';
        ctx.fillText(lbl, bx + 8, by + boxH / 2);
        ctx.restore();
      }

      // Ball: distinct solid white marker with crisp dark outline, ONLY when observed === true
      var ballDrawn = false;
      if (frame.ball && frame.ball.observed === true && geomApi.isFinitePair(frame.ball.xy_m)) {
        var bpx = transform.toX(frame.ball.xy_m[0]);
        var bpy = transform.toY(frame.ball.xy_m[1]);
        ctx.save();
        ctx.beginPath();
        ctx.arc(bpx, bpy, 6.5, 0, Math.PI * 2);
        ctx.fillStyle = '#FFFFFF';
        ctx.fill();
        ctx.strokeStyle = '#111413';
        ctx.lineWidth = 2.5;
        ctx.stroke();
        ctx.restore();
        ballDrawn = true;
      }

      return { transform: transform, drawnPlayers: drawnPlayers, ballDrawn: ballDrawn };
    }

    function getLastTransform() { return lastTransform; }

    return {
      render: render,
      getLastTransform: getLastTransform,
    };
  }

  return {
    createPitchRenderer: createPitchRenderer,
  };
}));
