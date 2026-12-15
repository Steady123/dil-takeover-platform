/*
 * Payload rendering: merges one WebSocket snapshot over DEFAULT_SNAPSHOT,
 * writes the plain text and badge fields and hands the rest to the gauges,
 * the scene, the header widgets and the warning overlay.
 * Field names follow application/cluster_snapshot.py.
 */
(function (Cluster) {
  'use strict';

  const { clamp } = Cluster.util;
  const { DEFAULT_SNAPSHOT } = Cluster;

  const limitSign = document.getElementById('limit');
  const socEl = document.getElementById('soc');
  const rangeEl = document.getElementById('range');
  const gearEl = document.getElementById('gear');
  const tempEl = document.getElementById('temp');
  const autoStatus = document.getElementById('auto-status');
  const autopilotBadge = document.getElementById('autopilot-badge');

  // Last merged snapshot; null until the first render.
  let lastSnap = null;

  function render(snap) {
    lastSnap = { ...DEFAULT_SNAPSHOT, ...(snap || {}) };
    Cluster.speedGauge.setTarget(lastSnap);
    const limitRaw = lastSnap.speed_limit_kmh;
    const limit = limitRaw == null ? null : Math.round(limitRaw);
    Cluster.pedalGauge.setTarget(lastSnap);

    if (limit == null || !Number.isFinite(limit) || limit <= 0) {
      limitSign.classList.add('hidden');
      limitSign.textContent = '';
    } else {
      limitSign.classList.remove('hidden');
      limitSign.textContent = limit;
    }
    socEl.textContent = clamp(Math.round(lastSnap.soc_pct ?? 0), 0, 100);
    rangeEl.textContent = Math.max(0, Math.round(lastSnap.range_km ?? 0));

    const gear = (lastSnap.gear || 'P').toUpperCase();
    for (const node of gearEl.querySelectorAll('span')) {
      node.classList.toggle('active', node.dataset.gear === gear);
    }
    Cluster.clock.update(lastSnap);
    if (typeof lastSnap.ambient_temp_c === 'number') tempEl.textContent = `${lastSnap.ambient_temp_c}°`;

    Cluster.indicators.set(lastSnap.indicator);

    const state = lastSnap.auto_state || 'INIT';
    const autoActive = state === 'AUTOMATED_DRIVING';
    autoStatus.classList.toggle('active', autoActive);
    autoStatus.textContent = autoActive ? 'Autopilot' : state.replace(/_/g, ' ').toLowerCase();
    autopilotBadge.classList.toggle('active', autoActive);

    Cluster.scene.updateLeadTargets(lastSnap);
    Cluster.warning.update(lastSnap);
  }

  Cluster.render = render;
  Cluster.getLastSnapshot = () => lastSnap;
})(window.Cluster);
