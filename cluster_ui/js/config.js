/*
 * Cluster namespace, URL parameters and the idle snapshot.
 *
 * Every cluster script is a classic script (ES modules are blocked when the
 * page is opened from disk via file://) wrapped in an IIFE that registers its
 * API on the global `Cluster` object. index.html and index_mirrored.html load
 * the scripts in a fixed order; this file comes first.
 *
 * URL parameters:
 *   ?host=<ip-or-hostname>  WebSocket host (default: the page's own host)
 *   ?port=<port>            WebSocket port (default: 8765)
 *   ?lang=en|de             steering-warning language (default: browser locale)
 */
(function () {
  'use strict';

  const Cluster = {};
  window.Cluster = Cluster;

  const params = new URLSearchParams(window.location.search);
  const host = params.get('host') || window.location.hostname || 'localhost';
  const port = params.get('port') || '8765';
  const warningLanguage = (params.get('lang') || navigator.language || 'en')
    .toLowerCase()
    .startsWith('de') ? 'de' : 'en';

  Cluster.config = {
    wsUrl: `ws://${host}:${port}`,
    warningLanguage,
  };

  // Fallback values for fields missing from a payload, and the idle view
  // shown at start-up and after a dropped connection. Field names match
  // application/cluster_snapshot.py.
  Cluster.DEFAULT_SNAPSHOT = Object.freeze({
    speed_kmh: 0,
    speed_limit_kmh: null,
    gear: 'P',
    soc_pct: 62,
    range_km: 312,
    auto_state: 'INIT',
    lead_center_distance_m: 45,
    neighbour_lane_right: false,
    neighbour_lane_left: false,
    indicator: 'none',
    accelerator_pct: 0,
    brake_pct: 0,
    pedal_balance_pct: 0,
    ambient_temp_c: 12,
    clock_hhmm: '',
    steering_fault_active: false,
    steering_fault_driver_override: false,
    warning_triangle_active: false,
  });
})();
