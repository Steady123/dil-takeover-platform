/*
 * Clock in the scene header: shows the payload's clock_hhmm and falls back to
 * the browser's local time while the payload carries none.
 */
(function (Cluster) {
  'use strict';

  const FALLBACK_REFRESH_MS = 10000;

  const clockEl = document.getElementById('clock');

  function update(snap) {
    if (snap.clock_hhmm) clockEl.textContent = snap.clock_hhmm;
  }

  function showLocalTimeIfNoPayloadClock() {
    const lastSnap = Cluster.getLastSnapshot();
    if (!lastSnap || !lastSnap.clock_hhmm) {
      const d = new Date();
      const hh = String(d.getHours()).padStart(2, '0');
      const mm = String(d.getMinutes()).padStart(2, '0');
      clockEl.textContent = `${hh}:${mm}`;
    }
  }

  Cluster.clock = {
    update,
    start() { setInterval(showLocalTimeIfNoPayloadClock, FALLBACK_REFRESH_MS); },
  };
})(window.Cluster);
