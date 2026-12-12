/**
 * d3-soccer pitch geometry adapter
 * 
 * Adapted from probberechts/d3-soccer (v0.2.0)
 * Original Author: Pieter Robberechts (https://github.com/probberechts/d3-soccer)
 * License: MIT License
 * 
 * Copyright (c) 2020 Pieter Robberechts
 * 
 * Permission is hereby granted, free of charge, to any person obtaining a copy
 * of this software and associated documentation files (the "Software"), to deal
 * in the Software without restriction, including without limitation the rights
 * to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
 * copies of the Software, and to permit persons to whom the Software is
 * furnished to do so, subject to the following conditions:
 * 
 * The above copyright notice and this permission notice shall be included in all
 * copies or substantial portions of the Software.
 * 
 * THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
 * IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
 * FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
 * AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
 * LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
 * OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
 * SOFTWARE.
 * 
 * Vendored and tailored for TEMPO Machine Football Analytical Workstation.
 * Provides exact FIFA regulation football pitch geometry (105m x 68m standard)
 * with mathematically accurate touchlines, penalty boxes, 6-yard boxes, penalty
 * spots, center circle, corner arcs, penalty arcs (D-box), and goal frames.
 */

(function (root, factory) {
  if (typeof define === 'function' && define.amd) {
    define([], factory);
  } else if (typeof module === 'object' && module.exports) {
    module.exports = factory();
  } else {
    root.D3SoccerPitch = factory();
  }
})(typeof self !== 'undefined' ? self : this, function () {
  'use strict';

  // FIFA Regulation Constants (in meters)
  var DEFAULT_LENGTH = 105.0;
  var DEFAULT_WIDTH = 68.0;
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

  /**
   * Computes the exact metric geometry coordinates for a regulation pitch.
   * Coordinate system: x in [0, length] (left-to-right attack),
   * y in [0, width] (touchline to touchline).
   */
  function getRegulationPitchGeometry(length, width) {
    var L = typeof length === 'number' && length > 0 ? length : DEFAULT_LENGTH;
    var W = typeof width === 'number' && width > 0 ? width : DEFAULT_WIDTH;

    var halfL = L / 2.0;
    var halfW = W / 2.0;

    // Penalty box Y bounds (vertically centered)
    var penY1 = (W - PENALTY_BOX_WIDTH) / 2.0;
    var penY2 = penY1 + PENALTY_BOX_WIDTH;

    // Goal area Y bounds (vertically centered)
    var goalAreaY1 = (W - GOAL_AREA_WIDTH) / 2.0;
    var goalAreaY2 = goalAreaY1 + GOAL_AREA_WIDTH;

    // Goal post Y bounds
    var goalPostY1 = (W - GOAL_POST_WIDTH) / 2.0;
    var goalPostY2 = goalPostY1 + GOAL_POST_WIDTH;

    // Penalty arc intersection angle
    // Distance from penalty spot to penalty box edge = 16.5 - 11.0 = 5.5m
    // cos(theta) = 5.5 / 9.15
    var arcCosVal = (PENALTY_BOX_LENGTH - PENALTY_SPOT_DIST) / PENALTY_ARC_RADIUS;
    var penArcHalfAngle = Math.acos(Math.max(-1, Math.min(1, arcCosVal)));

    return {
      length: L,
      width: W,
      center: { x: halfL, y: halfW },
      centerCircle: { x: halfL, y: halfW, radius: CENTER_CIRCLE_RADIUS },
      centerSpot: { x: halfL, y: halfW, radius: 0.3 },
      halfwayLine: { x: halfL, y1: 0, y2: W },
      leftPenaltyBox: {
        x1: 0,
        x2: PENALTY_BOX_LENGTH,
        y1: penY1,
        y2: penY2,
        width: PENALTY_BOX_LENGTH,
        height: PENALTY_BOX_WIDTH
      },
      rightPenaltyBox: {
        x1: L - PENALTY_BOX_LENGTH,
        x2: L,
        y1: penY1,
        y2: penY2,
        width: PENALTY_BOX_LENGTH,
        height: PENALTY_BOX_WIDTH
      },
      leftGoalArea: {
        x1: 0,
        x2: GOAL_AREA_LENGTH,
        y1: goalAreaY1,
        y2: goalAreaY2,
        width: GOAL_AREA_LENGTH,
        height: GOAL_AREA_WIDTH
      },
      rightGoalArea: {
        x1: L - GOAL_AREA_LENGTH,
        x2: L,
        y1: goalAreaY1,
        y2: goalAreaY2,
        width: GOAL_AREA_LENGTH,
        height: GOAL_AREA_WIDTH
      },
      leftPenaltySpot: { x: PENALTY_SPOT_DIST, y: halfW },
      rightPenaltySpot: { x: L - PENALTY_SPOT_DIST, y: halfW },
      leftPenaltyArc: {
        x: PENALTY_SPOT_DIST,
        y: halfW,
        radius: PENALTY_ARC_RADIUS,
        // In mathematical meters (y positive upwards), arc faces right (towards x=halfL):
        // angle from -penArcHalfAngle to +penArcHalfAngle
        startAngle: -penArcHalfAngle,
        endAngle: penArcHalfAngle
      },
      rightPenaltyArc: {
        x: L - PENALTY_SPOT_DIST,
        y: halfW,
        radius: PENALTY_ARC_RADIUS,
        // Arc faces left (towards x=halfL):
        // angle from Math.PI - penArcHalfAngle to Math.PI + penArcHalfAngle
        startAngle: Math.PI - penArcHalfAngle,
        endAngle: Math.PI + penArcHalfAngle
      },
      cornerArcs: [
        { x: 0, y: 0, radius: CORNER_ARC_RADIUS, startAngle: 0, endAngle: Math.PI / 2 },
        { x: L, y: 0, radius: CORNER_ARC_RADIUS, startAngle: Math.PI / 2, endAngle: Math.PI },
        { x: L, y: W, radius: CORNER_ARC_RADIUS, startAngle: Math.PI, endAngle: 3 * Math.PI / 2 },
        { x: 0, y: W, radius: CORNER_ARC_RADIUS, startAngle: 3 * Math.PI / 2, endAngle: 2 * Math.PI }
      ],
      leftGoal: {
        x1: -GOAL_POST_DEPTH,
        x2: 0,
        y1: goalPostY1,
        y2: goalPostY2,
        depth: GOAL_POST_DEPTH,
        width: GOAL_POST_WIDTH
      },
      rightGoal: {
        x1: L,
        x2: L + GOAL_POST_DEPTH,
        y1: goalPostY1,
        y2: goalPostY2,
        depth: GOAL_POST_DEPTH,
        width: GOAL_POST_WIDTH
      }
    };
  }

  /**
   * Renders turf mowing bands across the pitch area.
   */
  function drawTurfStripes(ctx, bounds, options) {
    var opts = options || {};
    var numStripes = opts.numStripes || 10;
    var padX = bounds.padX;
    var padY = bounds.padY;
    var fw = bounds.fw;
    var fh = bounds.fh;
    var stripeW = fw / numStripes;

    ctx.save();
    for (var i = 0; i < numStripes; i++) {
      ctx.fillStyle = i % 2 === 0
        ? (opts.stripeColor1 || 'rgba(46, 160, 67, 0.025)')
        : (opts.stripeColor2 || 'rgba(46, 160, 67, 0.055)');
      ctx.fillRect(padX + i * stripeW, padY, stripeW + 0.5, fh);
    }
    ctx.restore();
  }

  /**
   * Draws regulation pitch markings onto a 2D canvas context.
   * @param {CanvasRenderingContext2D} ctx - Target 2D rendering context
   * @param {Object} bounds - Pitch bounding info { padX, padY, fw, fh, toX, toY, L, W_m }
   * @param {Object} options - Visual styling configuration
   */
  function drawPitchMarkings(ctx, bounds, options) {
    var opts = options || {};
    var geom = getRegulationPitchGeometry(bounds.L, bounds.W_m);
    var toX = bounds.toX;
    var toY = bounds.toY;

    var strokeColor = opts.lineColor || 'rgba(230, 237, 243, 0.35)';
    var lineWidth = opts.lineWidth || 1.4;

    ctx.save();
    ctx.strokeStyle = strokeColor;
    ctx.lineWidth = lineWidth;
    ctx.lineCap = 'round';
    ctx.lineJoin = 'round';

    // 1. Outer Touchline Boundary
    var px0 = toX(0);
    var px1 = toX(geom.length);
    var py0 = toY(0);
    var py1 = toY(geom.width);
    var minX = Math.min(px0, px1);
    var maxX = Math.max(px0, px1);
    var minY = Math.min(py0, py1);
    var maxY = Math.max(py0, py1);

    ctx.strokeRect(minX, minY, maxX - minX, maxY - minY);

    // 2. Halfway Line
    var midX = toX(geom.halfwayLine.x);
    ctx.beginPath();
    ctx.moveTo(midX, minY);
    ctx.lineTo(midX, maxY);
    ctx.stroke();

    // 3. Center Circle & Center Spot
    var ccX = toX(geom.centerCircle.x);
    var ccY = toY(geom.centerCircle.y);
    var scaleX = (maxX - minX) / geom.length;
    var scaleY = (maxY - minY) / geom.width;
    var ccRadiusX = geom.centerCircle.radius * scaleX;
    var ccRadiusY = geom.centerCircle.radius * scaleY;

    ctx.beginPath();
    // Use ellipse in case of minor non-square pixels, or arc if isotropic
    if (Math.abs(scaleX - scaleY) < 1e-4) {
      ctx.arc(ccX, ccY, ccRadiusX, 0, Math.PI * 2);
    } else {
      ctx.ellipse(ccX, ccY, ccRadiusX, ccRadiusY, 0, 0, Math.PI * 2);
    }
    ctx.stroke();

    // Center Spot
    ctx.fillStyle = strokeColor;
    ctx.beginPath();
    ctx.arc(ccX, ccY, Math.max(2, 2.5 * (scaleX / 6.5)), 0, Math.PI * 2);
    ctx.fill();

    // 4. Penalty Boxes
    // Left Box
    var lBoxX1 = toX(geom.leftPenaltyBox.x1);
    var lBoxX2 = toX(geom.leftPenaltyBox.x2);
    var lBoxY1 = toY(geom.leftPenaltyBox.y1);
    var lBoxY2 = toY(geom.leftPenaltyBox.y2);
    ctx.strokeRect(
      Math.min(lBoxX1, lBoxX2),
      Math.min(lBoxY1, lBoxY2),
      Math.abs(lBoxX2 - lBoxX1),
      Math.abs(lBoxY2 - lBoxY1)
    );

    // Right Box
    var rBoxX1 = toX(geom.rightPenaltyBox.x1);
    var rBoxX2 = toX(geom.rightPenaltyBox.x2);
    var rBoxY1 = toY(geom.rightPenaltyBox.y1);
    var rBoxY2 = toY(geom.rightPenaltyBox.y2);
    ctx.strokeRect(
      Math.min(rBoxX1, rBoxX2),
      Math.min(rBoxY1, rBoxY2),
      Math.abs(rBoxX2 - rBoxX1),
      Math.abs(rBoxY2 - rBoxY1)
    );

    // 5. Goal Areas (6-Yard Boxes)
    var lGaX1 = toX(geom.leftGoalArea.x1);
    var lGaX2 = toX(geom.leftGoalArea.x2);
    var lGaY1 = toY(geom.leftGoalArea.y1);
    var lGaY2 = toY(geom.leftGoalArea.y2);
    ctx.strokeRect(
      Math.min(lGaX1, lGaX2),
      Math.min(lGaY1, lGaY2),
      Math.abs(lGaX2 - lGaX1),
      Math.abs(lGaY2 - lGaY1)
    );

    var rGaX1 = toX(geom.rightGoalArea.x1);
    var rGaX2 = toX(geom.rightGoalArea.x2);
    var rGaY1 = toY(geom.rightGoalArea.y1);
    var rGaY2 = toY(geom.rightGoalArea.y2);
    ctx.strokeRect(
      Math.min(rGaX1, rGaX2),
      Math.min(rGaY1, rGaY2),
      Math.abs(rGaX2 - rGaX1),
      Math.abs(rGaY2 - rGaY1)
    );

    // 6. Penalty Spots
    var lSpotX = toX(geom.leftPenaltySpot.x);
    var lSpotY = toY(geom.leftPenaltySpot.y);
    var rSpotX = toX(geom.rightPenaltySpot.x);
    var rSpotY = toY(geom.rightPenaltySpot.y);

    ctx.beginPath();
    ctx.arc(lSpotX, lSpotY, Math.max(2, 2.2 * (scaleX / 6.5)), 0, Math.PI * 2);
    ctx.arc(rSpotX, rSpotY, Math.max(2, 2.2 * (scaleX / 6.5)), 0, Math.PI * 2);
    ctx.fill();

    // 7. Penalty Arcs (D-Box)
    // Left Penalty Arc (faces right towards midfield)
    // Note: Canvas coordinates y increases downwards, so canvas angle theta is mirrored from Cartesian y.
    var arcRx = geom.leftPenaltyArc.radius * scaleX;
    var arcRy = geom.leftPenaltyArc.radius * scaleY;
    var halfAngle = Math.abs(geom.leftPenaltyArc.endAngle);

    ctx.beginPath();
    if (Math.abs(scaleX - scaleY) < 1e-4) {
      // Left arc: in canvas coordinates, from -halfAngle to +halfAngle centered at lSpotX, lSpotY
      ctx.arc(lSpotX, lSpotY, arcRx, -halfAngle, halfAngle, false);
    } else {
      ctx.ellipse(lSpotX, lSpotY, arcRx, arcRy, 0, -halfAngle, halfAngle, false);
    }
    ctx.stroke();

    // Right Penalty Arc (faces left towards midfield)
    ctx.beginPath();
    if (Math.abs(scaleX - scaleY) < 1e-4) {
      // Right arc: from Math.PI - halfAngle to Math.PI + halfAngle
      ctx.arc(rSpotX, rSpotY, arcRx, Math.PI - halfAngle, Math.PI + halfAngle, false);
    } else {
      ctx.ellipse(rSpotX, rSpotY, arcRx, arcRy, 0, Math.PI - halfAngle, Math.PI + halfAngle, false);
    }
    ctx.stroke();

    // 8. Corner Arcs (1m radius at all 4 corners)
    var cArcRx = CORNER_ARC_RADIUS * scaleX;
    var cArcRy = CORNER_ARC_RADIUS * scaleY;

    // Top-Left (x=0, y=geom.width in meters => y=minY in canvas)
    ctx.beginPath();
    ctx.arc(minX, minY, cArcRx, 0, Math.PI / 2, false);
    ctx.stroke();

    // Bottom-Left (x=0, y=0 in meters => y=maxY in canvas)
    ctx.beginPath();
    ctx.arc(minX, maxY, cArcRx, 3 * Math.PI / 2, Math.PI * 2, false);
    ctx.stroke();

    // Top-Right (x=geom.length, y=geom.width => x=maxX, y=minY in canvas)
    ctx.beginPath();
    ctx.arc(maxX, minY, cArcRx, Math.PI / 2, Math.PI, false);
    ctx.stroke();

    // Bottom-Right (x=geom.length, y=0 => x=maxX, y=maxY in canvas)
    ctx.beginPath();
    ctx.arc(maxX, maxY, cArcRx, Math.PI, 3 * Math.PI / 2, false);
    ctx.stroke();

    // 9. Goals (Exterior posts & net frame)
    var lGoalX = toX(geom.leftGoal.x1);
    var lGoalY1 = toY(geom.leftGoal.y1);
    var lGoalY2 = toY(geom.leftGoal.y2);
    var lGoalTop = Math.min(lGoalY1, lGoalY2);
    var lGoalH = Math.abs(lGoalY2 - lGoalY1);
    var lGoalW = Math.abs(minX - lGoalX);

    var rGoalX = toX(geom.rightGoal.x2);
    var rGoalY1 = toY(geom.rightGoal.y1);
    var rGoalY2 = toY(geom.rightGoal.y2);
    var rGoalTop = Math.min(rGoalY1, rGoalY2);
    var rGoalH = Math.abs(rGoalY2 - rGoalY1);
    var rGoalW = Math.abs(rGoalX - maxX);

    ctx.save();
    ctx.strokeStyle = opts.goalColor || 'rgba(230, 237, 243, 0.45)';
    ctx.lineWidth = 1.2;

    // Left Goal frame & subtle mesh pattern
    ctx.strokeRect(minX - lGoalW, lGoalTop, lGoalW, lGoalH);
    ctx.beginPath();
    ctx.moveTo(minX - lGoalW, lGoalTop + lGoalH / 2);
    ctx.lineTo(minX, lGoalTop + lGoalH / 2);
    ctx.moveTo(minX - lGoalW / 2, lGoalTop);
    ctx.lineTo(minX - lGoalW / 2, lGoalTop + lGoalH);
    ctx.stroke();

    // Right Goal frame & subtle mesh pattern
    ctx.strokeRect(maxX, rGoalTop, rGoalW, rGoalH);
    ctx.beginPath();
    ctx.moveTo(maxX, rGoalTop + rGoalH / 2);
    ctx.lineTo(maxX + rGoalW, rGoalTop + rGoalH / 2);
    ctx.moveTo(maxX + rGoalW / 2, rGoalTop);
    ctx.lineTo(maxX + rGoalW / 2, rGoalTop + rGoalH);
    ctx.stroke();

    ctx.restore();
    ctx.restore();
  }

  return {
    VERSION: '0.2.0',
    LICENSE: 'MIT',
    DEFAULT_LENGTH: DEFAULT_LENGTH,
    DEFAULT_WIDTH: DEFAULT_WIDTH,
    getRegulationPitchGeometry: getRegulationPitchGeometry,
    drawTurfStripes: drawTurfStripes,
    drawPitchMarkings: drawPitchMarkings
  };
});
