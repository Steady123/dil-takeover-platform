/*
 * Start-up: wires the modules together in a fixed order. Loaded last.
 */
(function (Cluster) {
  'use strict';

  function resizeAll() {
    Cluster.speedGauge.resize();
    Cluster.pedalGauge.resize();
    Cluster.scene.resize();
    Cluster.render(Cluster.getLastSnapshot() || Cluster.DEFAULT_SNAPSHOT);
    Cluster.speedGauge.redraw();
    Cluster.pedalGauge.redraw();
  }

  Cluster.warning.applyLanguage();
  Cluster.scene.loadSprites();
  window.addEventListener('resize', resizeAll);
  Cluster.indicators.start();
  Cluster.connection.startWatchdog();

  resizeAll();
  Cluster.speedGauge.start();
  Cluster.pedalGauge.start();
  Cluster.scene.start();
  Cluster.connection.connect();
  Cluster.clock.start();
})(window.Cluster);
