/*
 * Steering-fault warning overlay. The backend decides when the triangle is
 * shown (warning_triangle_active latch in application/cluster_snapshot.py);
 * the page only mirrors that flag and picks the message language.
 */
(function (Cluster) {
  'use strict';

  const { warningLanguage } = Cluster.config;

  const warningView = document.getElementById('warning-view');
  const warningMessage = warningView.querySelector('.warning-message');
  const scenePanel = document.querySelector('.scene-panel');

  function applyLanguage() {
    document.documentElement.lang = warningLanguage;
    warningMessage.textContent = warningLanguage === 'de' ? 'Lenkung übernehmen!' : 'Take over steering!';
  }

  function updateWarningView(snap) {
    const warningActive = !!(snap && snap.warning_triangle_active);
    warningView.classList.toggle('active', warningActive);
    scenePanel.classList.toggle('warning-dim', warningActive);
  }

  Cluster.warning = { applyLanguage, update: updateWarningView };
})(window.Cluster);
