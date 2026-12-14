/*
 * Tick geometry, needle defaults and the needle drawing shared by the speed
 * and pedal gauges. Radius fractions are relative to the gauge radius.
 */
(function (Cluster) {
  'use strict';

  const { polar } = Cluster.util;

  const COLOR_NEEDLE_NEUTRAL = '#f2f2ed';
  const NEEDLE_LINE_WIDTH = 0.018;
  const NEEDLE_INNER_DEFAULT = 0.22;
  const NEEDLE_OUTER_DEFAULT = 0.78;
  const GAUGE_TICK_OUTER = 0.94;
  const GAUGE_TICK_MAJOR_INNER = 0.88;
  const GAUGE_TICK_ZERO_INNER = 0.82;
  const GAUGE_TICK_MEDIUM_INNER = 0.9;
  const GAUGE_TICK_MINOR_INNER = 0.915;

  function drawNeedle(
    ctx,
    cx,
    cy,
    radius,
    deg,
    color,
    innerScale = NEEDLE_INNER_DEFAULT,
    outerScale = NEEDLE_OUTER_DEFAULT,
  ) {
    const tip = polar(cx, cy, radius * outerScale, deg);
    const tail = polar(cx, cy, radius * innerScale, deg);
    ctx.save();
    ctx.strokeStyle = color;
    ctx.lineWidth = radius * NEEDLE_LINE_WIDTH;
    ctx.lineCap = 'round';
    ctx.shadowColor = color;
    ctx.shadowBlur = 10;
    ctx.beginPath();
    ctx.moveTo(tail.x, tail.y);
    ctx.lineTo(tip.x, tip.y);
    ctx.stroke();
    ctx.restore();
  }

  Cluster.gauge = {
    COLOR_NEEDLE_NEUTRAL,
    GAUGE_TICK_OUTER,
    GAUGE_TICK_MAJOR_INNER,
    GAUGE_TICK_ZERO_INNER,
    GAUGE_TICK_MEDIUM_INNER,
    GAUGE_TICK_MINOR_INNER,
    drawNeedle,
  };
})(window.Cluster);
