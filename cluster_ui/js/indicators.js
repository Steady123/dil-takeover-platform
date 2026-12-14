/*
 * Turn-indicator arrows in the scene header, blinking at 1 Hz while the
 * payload reports 'left', 'right' or 'hazard'.
 */
(function (Cluster) {
  'use strict';

  const BLINK_INTERVAL_MS = 500;

  const indLeft = document.getElementById('ind-left');
  const indRight = document.getElementById('ind-right');

  let currentIndicator = 'none';
  let indBlink = false;

  function setIndicator(value) {
    currentIndicator = (value || 'none').toLowerCase();
    if (currentIndicator === 'none') {
      indLeft.classList.remove('on');
      indRight.classList.remove('on');
    }
  }

  function blink() {
    indBlink = !indBlink;
    const leftOn = indBlink && (currentIndicator === 'left' || currentIndicator === 'hazard');
    const rightOn = indBlink && (currentIndicator === 'right' || currentIndicator === 'hazard');
    indLeft.classList.toggle('on', leftOn);
    indRight.classList.toggle('on', rightOn);
  }

  Cluster.indicators = {
    set: setIndicator,
    start() { setInterval(blink, BLINK_INTERVAL_MS); },
  };
})(window.Cluster);
