/*
 * Speed dial: analogue gauge with a smoothed needle and the digital km/h
 * readout, which updates at most every SPEED_DIGITAL_UPDATE_MS.
 */
(function (Cluster) {
  'use strict';

  const { clamp, degToRad, lerp, polar, resizeCanvas, snapIfClose } = Cluster.util;
  const {
    COLOR_NEEDLE_NEUTRAL,
    GAUGE_TICK_OUTER,
    GAUGE_TICK_MAJOR_INNER,
    GAUGE_TICK_MEDIUM_INNER,
    GAUGE_TICK_MINOR_INNER,
    drawNeedle,
  } = Cluster.gauge;
  const { DEFAULT_SNAPSHOT } = Cluster;

  // Use a full passenger-car scale so the gauge stays stable across normal highway speeds.
  const SPEED_GAUGE_MAX_KMH = 240;
  const SPEED_TICK_STEP_KMH = 5;
  const SPEED_LABEL_STEP_KMH = 20;
  const SPEED_DIGITAL_UPDATE_MS = 500;
  const SPEED_GAUGE_SMOOTHING = 0.16;
  const SPEED_GAUGE_SNAP_THRESHOLD_KMH = 0.02;
  // Gauge degrees use Cluster.util.degToRad: 0° points up, values sweep clockwise.
  const GAUGE_START_DEG = 225;
  const GAUGE_END_DEG = 495;
  const SPEED_LABEL_FONT_WEIGHT = 500;
  const SPEED_LABEL_SIZE_RATIO = 0.11;
  const SPEED_LABEL_MIN_PX = 12;
  const SPEED_ACTIVE_ARC_WIDTH = 0.02;
  const SPEED_NEEDLE_INNER = 0.3;
  const SPEED_NEEDLE_OUTER = 0.8;

  const canvas = document.getElementById('speed-gauge');
  const digitalReadout = document.getElementById('speed');
  const speedCtx = canvas.getContext('2d');

  let targetSpeedKmh = DEFAULT_SNAPSHOT.speed_kmh;
  let animatedSpeedKmh = DEFAULT_SNAPSHOT.speed_kmh;
  let displayedSpeedKmh = Math.round(DEFAULT_SNAPSHOT.speed_kmh);
  let lastDigitalSpeedUpdateMs = 0;

  function drawSpeedGauge(speedKmh) {
    const w = canvas.clientWidth;
    const h = canvas.clientHeight;
    const cx = w / 2;
    const cy = h / 2;
    const radius = Math.min(w, h) * 0.46;
    speedCtx.clearRect(0, 0, w, h);

    speedCtx.save();
    speedCtx.lineCap = 'round';
    for (let value = 0; value <= SPEED_GAUGE_MAX_KMH; value += SPEED_TICK_STEP_KMH) {
      const labeled = value % SPEED_LABEL_STEP_KMH === 0;
      const medium = value % 10 === 0;
      const t = value / SPEED_GAUGE_MAX_KMH;
      const deg = lerp(GAUGE_START_DEG, GAUGE_END_DEG, t);
      const outer = polar(cx, cy, radius * GAUGE_TICK_OUTER, deg);
      const inner = polar(cx, cy, radius * (labeled ? GAUGE_TICK_MAJOR_INNER : medium ? GAUGE_TICK_MEDIUM_INNER : GAUGE_TICK_MINOR_INNER), deg);
      speedCtx.strokeStyle = labeled ? 'rgba(246,246,240,0.86)' : medium ? 'rgba(246,246,240,0.48)' : 'rgba(246,246,240,0.28)';
      speedCtx.lineWidth = labeled ? 2.2 : medium ? 1.3 : 0.8;
      speedCtx.beginPath();
      speedCtx.moveTo(inner.x, inner.y);
      speedCtx.lineTo(outer.x, outer.y);
      speedCtx.stroke();
      if (labeled) {
        const label = polar(cx, cy, radius * 0.78, deg);
        speedCtx.fillStyle = 'rgba(246,246,240,0.9)';
        speedCtx.font = `${SPEED_LABEL_FONT_WEIGHT} ${Math.max(SPEED_LABEL_MIN_PX, radius * SPEED_LABEL_SIZE_RATIO)}px "Segoe UI", sans-serif`;
        speedCtx.textAlign = 'center';
        speedCtx.textBaseline = 'middle';
        speedCtx.fillText(String(value), label.x, label.y);
      }
    }
    const speedDeg = lerp(GAUGE_START_DEG, GAUGE_END_DEG, clamp(speedKmh, 0, SPEED_GAUGE_MAX_KMH) / SPEED_GAUGE_MAX_KMH);
    if (speedDeg > GAUGE_START_DEG) {
      speedCtx.strokeStyle = 'rgba(246,246,240,0.85)';
      speedCtx.lineWidth = radius * SPEED_ACTIVE_ARC_WIDTH;
      speedCtx.beginPath();
      speedCtx.arc(cx, cy, radius * 0.98, degToRad(GAUGE_START_DEG), degToRad(speedDeg));
      speedCtx.stroke();
    }
    drawNeedle(speedCtx, cx, cy, radius, speedDeg, COLOR_NEEDLE_NEUTRAL, SPEED_NEEDLE_INNER, SPEED_NEEDLE_OUTER);
    speedCtx.restore();
  }

  function animateSpeedGauge(nowMs) {
    animatedSpeedKmh += (targetSpeedKmh - animatedSpeedKmh) * SPEED_GAUGE_SMOOTHING;
    animatedSpeedKmh = snapIfClose(animatedSpeedKmh, targetSpeedKmh, SPEED_GAUGE_SNAP_THRESHOLD_KMH);
    drawSpeedGauge(animatedSpeedKmh);

    const nextDigitalSpeedKmh = Math.round(targetSpeedKmh);
    if (
      displayedSpeedKmh !== nextDigitalSpeedKmh
      && nowMs - lastDigitalSpeedUpdateMs >= SPEED_DIGITAL_UPDATE_MS
    ) {
      displayedSpeedKmh = nextDigitalSpeedKmh;
      lastDigitalSpeedUpdateMs = nowMs;
      digitalReadout.textContent = displayedSpeedKmh;
    }
    window.requestAnimationFrame(animateSpeedGauge);
  }

  Cluster.speedGauge = {
    // Take the new needle target from a merged snapshot (km/h).
    setTarget(snap) {
      targetSpeedKmh = clamp(Number(snap.speed_kmh ?? 0), 0, SPEED_GAUGE_MAX_KMH);
    },
    resize() { resizeCanvas(canvas, speedCtx); },
    redraw() { drawSpeedGauge(animatedSpeedKmh); },
    start() { window.requestAnimationFrame(animateSpeedGauge); },
  };
})(window.Cluster);
