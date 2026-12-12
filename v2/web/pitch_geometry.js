/* TEMPO V2 Regulation Metric Pitch Geometry & Display Transform (V2-001D-1).
 * Pure mathematical geometry in metres; never mutates canonical FrameState values.
 */
(function (root, factory) {
  if (typeof module === 'object' && module.exports) {
    module.exports = factory();
  } else {
    root.TempoV2PitchGeometry = factory();
  }
}(typeof globalThis !== 'undefined' ? globalThis : this, function () {
  'use strict';

  var PENALTY_BOX_LENGTH = 16.5;
  var PENALTY_BOX_WIDTH = 40.32;
  var GOAL_AREA_LENGTH = 5.5;
  var GOAL_AREA_WIDTH = 18.32;
  var CENTER_CIRCLE_RADIUS = 9.15;
  var PENALTY_SPOT_DIST = 11.0;
  var PENALTY_ARC_RADIUS = 9.15;
  var CORNER_ARC_RADIUS = 1.0;
  var GOAL_POST_WIDTH = 7.32;
  var GOAL_POST_DEPTH = 2.0;

  function isFinitePair(xy) {
    return Array.isArray(xy) && xy.length >= 2 && Number.isFinite(xy[0]) && Number.isFinite(xy[1]);
  }

  function getPitchMarkings(lengthM, widthM) {
    var L = (typeof lengthM === 'number' && Number.isFinite(lengthM) && lengthM > 0) ? lengthM : 105.0;
    var W = (typeof widthM === 'number' && Number.isFinite(widthM) && widthM > 0) ? widthM : 68.0;
    var halfL = L / 2.0;
    var halfW = W / 2.0;
    var penY1 = (W - PENALTY_BOX_WIDTH) / 2.0;
    var penY2 = penY1 + PENALTY_BOX_WIDTH;
    var goalAreaY1 = (W - GOAL_AREA_WIDTH) / 2.0;
    var goalAreaY2 = goalAreaY1 + GOAL_AREA_WIDTH;
    var goalPostY1 = (W - GOAL_POST_WIDTH) / 2.0;
    var goalPostY2 = goalPostY1 + GOAL_POST_WIDTH;
    var cosArc = Math.max(-1, Math.min(1, (PENALTY_BOX_LENGTH - PENALTY_SPOT_DIST) / PENALTY_ARC_RADIUS));
    var halfAngle = Math.acos(cosArc);

    return {
      length: L,
      width: W,
      halfwayLine: { x: halfL, y1: 0, y2: W },
      centerCircle: { x: halfL, y: halfW, radius: CENTER_CIRCLE_RADIUS },
      centerSpot: { x: halfL, y: halfW, radius: 0.28 },
      leftPenaltyBox: { x1: 0, x2: PENALTY_BOX_LENGTH, y1: penY1, y2: penY2 },
      rightPenaltyBox: { x1: L - PENALTY_BOX_LENGTH, x2: L, y1: penY1, y2: penY2 },
      leftGoalArea: { x1: 0, x2: GOAL_AREA_LENGTH, y1: goalAreaY1, y2: goalAreaY2 },
      rightGoalArea: { x1: L - GOAL_AREA_LENGTH, x2: L, y1: goalAreaY1, y2: goalAreaY2 },
      leftPenaltySpot: { x: PENALTY_SPOT_DIST, y: halfW },
      rightPenaltySpot: { x: L - PENALTY_SPOT_DIST, y: halfW },
      leftPenaltyArc: { x: PENALTY_SPOT_DIST, y: halfW, radius: PENALTY_ARC_RADIUS, startAngle: -halfAngle, endAngle: halfAngle },
      rightPenaltyArc: { x: L - PENALTY_SPOT_DIST, y: halfW, radius: PENALTY_ARC_RADIUS, startAngle: Math.PI - halfAngle, endAngle: Math.PI + halfAngle },
      cornerArcs: [
        { x: 0, y: 0, radius: CORNER_ARC_RADIUS },
        { x: L, y: 0, radius: CORNER_ARC_RADIUS },
        { x: L, y: W, radius: CORNER_ARC_RADIUS },
        { x: 0, y: W, radius: CORNER_ARC_RADIUS },
      ],
      leftGoal: { x1: -GOAL_POST_DEPTH, x2: 0, y1: goalPostY1, y2: goalPostY2, depth: GOAL_POST_DEPTH, width: GOAL_POST_WIDTH },
      rightGoal: { x1: L, x2: L + GOAL_POST_DEPTH, y1: goalPostY1, y2: goalPostY2, depth: GOAL_POST_DEPTH, width: GOAL_POST_WIDTH },
    };
  }

  /**
   * Computes isotropic pixel transform preserving exact pitch aspect ratio.
   * When flip180 is true, applies a pure visual 180-degree rotation (L - x, W - y).
   */
  function createTransform(opts) {
    var cfg = opts || {};
    var canvasW = Math.max(100, Number(cfg.canvasW) || 960);
    var canvasH = Math.max(100, Number(cfg.canvasH) || 640);
    var L = (typeof cfg.pitchL === 'number' && cfg.pitchL > 0) ? cfg.pitchL : 105.0;
    var W = (typeof cfg.pitchW === 'number' && cfg.pitchW > 0) ? cfg.pitchW : 68.0;
    var padRatioX = typeof cfg.padRatioX === 'number' ? cfg.padRatioX : 0.045;
    var padRatioY = typeof cfg.padRatioY === 'number' ? cfg.padRatioY : 0.06;
    var flip180 = Boolean(cfg.flip180);

    var availW = Math.max(1, canvasW * (1 - 2 * padRatioX));
    var availH = Math.max(1, canvasH * (1 - 2 * padRatioY));
    var scale = Math.min(availW / L, availH / W);
    var fw = L * scale;
    var fh = W * scale;
    var padX = (canvasW - fw) / 2;
    var padY = (canvasH - fh) / 2;

    return {
      L: L,
      W_m: W,
      W: canvasW,
      H: canvasH,
      padX: padX,
      padY: padY,
      fw: fw,
      fh: fh,
      scale: scale,
      flip180: flip180,
      toX: function (xm) {
        var normX = flip180 ? (L - xm) / L : (xm / L);
        return padX + normX * fw;
      },
      toY: function (ym) {
        // Canonical metric Y=0 is bottom touchline; canvas Y=0 is top.
        var normY = flip180 ? (ym / W) : ((W - ym) / W);
        return padY + normY * fh;
      },
      fromX: function (px) {
        var u = (px - padX) / fw;
        return flip180 ? (1 - u) * L : u * L;
      },
      fromY: function (py) {
        var v = (py - padY) / fh;
        return flip180 ? v * W : (1 - v) * W;
      },
    };
  }

  /**
   * Finds the closest observed player inside a minimum hit target diameter (>=44 CSS px).
   */
  function findPlayerAtPoint(playersObj, canvasX, canvasY, transform, minHitDiameterPx) {
    if (!playersObj || !transform) return null;
    var minRadius = Math.max(22, (Number(minHitDiameterPx) || 44) / 2);
    var maxDistSq = minRadius * minRadius;
    var bestId = null;
    var bestDistSq = Infinity;
    var keys = Object.keys(playersObj);
    for (var i = 0; i < keys.length; i++) {
      var pid = keys[i];
      var p = playersObj[pid];
      if (!p || p.observed !== true || !isFinitePair(p.xy_m)) continue;
      var px = transform.toX(p.xy_m[0]);
      var py = transform.toY(p.xy_m[1]);
      var dx = px - canvasX;
      var dy = py - canvasY;
      var d2 = dx * dx + dy * dy;
      if (d2 <= maxDistSq && d2 < bestDistSq) {
        bestDistSq = d2;
        bestId = pid;
      }
    }
    return bestId;
  }

  return {
    isFinitePair: isFinitePair,
    getPitchMarkings: getPitchMarkings,
    createTransform: createTransform,
    findPlayerAtPoint: findPlayerAtPoint,
  };
}));
