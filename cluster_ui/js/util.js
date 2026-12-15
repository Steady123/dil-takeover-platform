/*
 * Math and canvas helpers shared by the gauges and the driving scene.
 */
(function (Cluster) {
  'use strict';

  // Gauge degrees: 0° points up after the -90° offset, increasing values
  // sweep clockwise, and values above 360° continue around the dial.
  function degToRad(deg) { return (deg - 90) * Math.PI / 180; }
  function lerp(a, b, t) { return a + (b - a) * t; }
  function clamp(value, min, max) { return Math.max(min, Math.min(max, value)); }
  function snapIfClose(current, target, threshold) {
    return Math.abs(target - current) < threshold ? target : current;
  }

  function polar(cx, cy, radius, deg) {
    const rad = degToRad(deg);
    return { x: cx + Math.cos(rad) * radius, y: cy + Math.sin(rad) * radius };
  }

  // Match the canvas backing store to its CSS size and the device pixel ratio,
  // so drawing code can work in CSS pixels.
  function resizeCanvas(canvas, ctx) {
    const rect = canvas.getBoundingClientRect();
    if (rect.width <= 0 || rect.height <= 0) return;
    const dpr = window.devicePixelRatio || 1;
    canvas.width = Math.max(1, Math.round(rect.width * dpr));
    canvas.height = Math.max(1, Math.round(rect.height * dpr));
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    ctx.imageSmoothingEnabled = true;
    ctx.imageSmoothingQuality = 'high';
  }

  Cluster.util = { degToRad, lerp, clamp, snapIfClose, polar, resizeCanvas };
})(window.Cluster);
