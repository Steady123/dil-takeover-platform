/*
 * Pedal dial: signed POWER/REGEN gauge driven by the smoothed accelerator and
 * brake demand in percent.
 */
(function (Cluster) {
  'use strict';

  const { clamp, degToRad, lerp, polar, resizeCanvas, snapIfClose } = Cluster.util;
  const {
    COLOR_NEEDLE_NEUTRAL,
    GAUGE_TICK_OUTER,
    GAUGE_TICK_MAJOR_INNER,
    GAUGE_TICK_ZERO_INNER,
    GAUGE_TICK_MINOR_INNER,
    drawNeedle,
  } = Cluster.gauge;
  const { DEFAULT_SNAPSHOT } = Cluster;

  // Gauge degrees use Cluster.util.degToRad: 0° points up, values sweep clockwise.
  const PEDAL_BRAKE_START_DEG = 270;
  const PEDAL_BRAKE_END_DEG = 210;
  const PEDAL_ACCEL_START_DEG = 270;
  const PEDAL_ACCEL_END_DEG = 450;
  const PEDAL_TICK_STEP_PCT = 5;
  const PEDAL_MAJOR_TICK_STEP_PCT = 20;
  const PEDAL_GAUGE_SMOOTHING = 0.03;
  const PEDAL_GAUGE_SNAP_THRESHOLD_PCT = 0.05;
  const COLOR_ACCELERATOR = '#63cf99';
  const COLOR_BRAKE = '#5ec8e6';
  const PEDAL_ACTIVE_ARC_WIDTH = 0.02;
  const PEDAL_NEEDLE_INNER = 0.3;
  const PEDAL_NEEDLE_OUTER = 0.8;

  const canvas = document.getElementById('pedal-gauge');
  const pedalCtx = canvas.getContext('2d');

  let targetAcceleratorPct = DEFAULT_SNAPSHOT.accelerator_pct;
  let targetBrakePct = DEFAULT_SNAPSHOT.brake_pct;
  let animatedAcceleratorPct = DEFAULT_SNAPSHOT.accelerator_pct;
  let animatedBrakePct = DEFAULT_SNAPSHOT.brake_pct;

  function animatePedalGauge() {
    animatedAcceleratorPct += (targetAcceleratorPct - animatedAcceleratorPct) * PEDAL_GAUGE_SMOOTHING;
    animatedBrakePct += (targetBrakePct - animatedBrakePct) * PEDAL_GAUGE_SMOOTHING;
    animatedAcceleratorPct = snapIfClose(animatedAcceleratorPct, targetAcceleratorPct, PEDAL_GAUGE_SNAP_THRESHOLD_PCT);
    animatedBrakePct = snapIfClose(animatedBrakePct, targetBrakePct, PEDAL_GAUGE_SNAP_THRESHOLD_PCT);
    drawPedalGauge(animatedAcceleratorPct, animatedBrakePct);
    window.requestAnimationFrame(animatePedalGauge);
  }

  function drawPedalGauge(acceleratorPct, brakePct) {
    const w = canvas.clientWidth;
    const h = canvas.clientHeight;
    const cx = w / 2;
    const cy = h / 2;
    const radius = Math.min(w, h) * 0.46;
    // Compute a signed net pedal value so the needle can smoothly cross the
    // POWER/REGEN boundary instead of snapping when the active pedal changes.
    // Positive = net power (accelerator wins), negative = net regen (brake wins).
    const accelClamped = clamp(acceleratorPct, 0, 100);
    const brakeClamped = clamp(brakePct, 0, 100);
    const netPct = accelClamped - brakeClamped;
    const brakeActive = netPct < 0;
    const activePct = Math.abs(netPct);
    const activeDeg = netPct >= 0
      ? lerp(PEDAL_ACCEL_START_DEG, PEDAL_ACCEL_END_DEG, netPct / 100)
      : lerp(PEDAL_BRAKE_START_DEG, PEDAL_BRAKE_END_DEG, -netPct / 100);
    pedalCtx.clearRect(0, 0, w, h);
    pedalCtx.save();
    pedalCtx.lineCap = 'round';

    const drawPedalTicks = (startDeg, endDeg, majorColor, minorColor) => {
      for (let pct = 0; pct <= 100; pct += PEDAL_TICK_STEP_PCT) {
        const major = pct % PEDAL_MAJOR_TICK_STEP_PCT === 0;
        const deg = lerp(startDeg, endDeg, pct / 100);
        const outer = polar(cx, cy, radius * GAUGE_TICK_OUTER, deg);
        const innerFrac = pct === 0
          ? GAUGE_TICK_ZERO_INNER
          : (major ? GAUGE_TICK_MAJOR_INNER : GAUGE_TICK_MINOR_INNER);
        const inner = polar(cx, cy, radius * innerFrac, deg);
        pedalCtx.strokeStyle = pct === 0
          ? 'rgba(246,246,240,0.72)'
          : major ? majorColor : minorColor;
        pedalCtx.lineWidth = major ? 2 : 0.8;
        pedalCtx.beginPath();
        pedalCtx.moveTo(inner.x, inner.y);
        pedalCtx.lineTo(outer.x, outer.y);
        pedalCtx.stroke();
      }
    };
    drawPedalTicks(PEDAL_BRAKE_START_DEG, PEDAL_BRAKE_END_DEG, 'rgba(94,200,230,0.5)', 'rgba(94,200,230,0.28)');
    drawPedalTicks(PEDAL_ACCEL_START_DEG, PEDAL_ACCEL_END_DEG, 'rgba(99,207,153,0.5)', 'rgba(99,207,153,0.28)');

    pedalCtx.strokeStyle = brakeActive ? 'rgba(94,200,230,0.85)' : 'rgba(99,207,153,0.85)';
    pedalCtx.lineWidth = radius * PEDAL_ACTIVE_ARC_WIDTH;
    pedalCtx.beginPath();
    const startDeg = brakeActive ? PEDAL_BRAKE_START_DEG : PEDAL_ACCEL_START_DEG;
    pedalCtx.arc(cx, cy, radius * 0.98, degToRad(startDeg), degToRad(activeDeg), brakeActive);
    pedalCtx.stroke();

    const needleColor = brakeActive ? COLOR_BRAKE : activePct > 0 ? COLOR_ACCELERATOR : COLOR_NEEDLE_NEUTRAL;
    drawNeedle(pedalCtx, cx, cy, radius, activeDeg, needleColor, PEDAL_NEEDLE_INNER, PEDAL_NEEDLE_OUTER);

    pedalCtx.font = `600 ${Math.max(8, Math.round(radius * 0.075))}px "Inter", "Segoe UI", sans-serif`;
    pedalCtx.textAlign = 'center';
    pedalCtx.textBaseline = 'middle';
    const labelRadius = radius * 0.78;
    const PEDAL_LABEL_OFFSET_DEG = 22;
    const powerLabelDeg = PEDAL_ACCEL_START_DEG + PEDAL_LABEL_OFFSET_DEG;
    const regenLabelDeg = PEDAL_BRAKE_START_DEG - PEDAL_LABEL_OFFSET_DEG;
    const powerPos = polar(cx, cy, labelRadius, powerLabelDeg);
    const regenPos = polar(cx, cy, labelRadius, regenLabelDeg);
    pedalCtx.fillStyle = 'rgba(99,207,153,0.85)';
    pedalCtx.fillText('POWER', powerPos.x, powerPos.y);
    pedalCtx.fillStyle = 'rgba(94,200,230,0.85)';
    pedalCtx.fillText('REGEN', regenPos.x, regenPos.y);

    pedalCtx.restore();
  }

  Cluster.pedalGauge = {
    // Take the new needle targets from a merged snapshot (percent). Payloads
    // without separate pedal fields fall back to the signed pedal balance.
    setTarget(snap) {
      const pedalBalancePct = snap.pedal_balance_pct ?? 0;
      const fallbackAccelPct = Math.max(0, pedalBalancePct);
      const fallbackBrakePct = Math.max(0, -pedalBalancePct);
      targetAcceleratorPct = clamp(snap.accelerator_pct ?? fallbackAccelPct, 0, 100);
      targetBrakePct = clamp(snap.brake_pct ?? fallbackBrakePct, 0, 100);
    },
    resize() { resizeCanvas(canvas, pedalCtx); },
    redraw() { drawPedalGauge(animatedAcceleratorPct, animatedBrakePct); },
    start() { window.requestAnimationFrame(animatePedalGauge); },
  };
})(window.Cluster);
