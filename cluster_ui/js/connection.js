/*
 * WebSocket connection to the ClusterServer with automatic recovery.
 * See "Connection recovery" in cluster_ui/README.md for the timing contract.
 */
(function (Cluster) {
  'use strict';

  const { wsUrl } = Cluster.config;
  const { DEFAULT_SNAPSHOT } = Cluster;

  // Delay before the next attempt after a connection was dropped.
  const RECONNECT_DELAY_MS = 1000;
  // While main.py is not listening, the Windows firewall drops connection
  // attempts without any answer, so a browser attempt made during a restart
  // can stay CONNECTING for minutes. A LAN handshake takes milliseconds, so
  // an attempt that is not open after this long is replaced by a fresh one.
  const CONNECT_TIMEOUT_MS = 3000;
  // The server re-sends the snapshot at least every 2 s as a heartbeat;
  // if nothing arrives for this long the connection is considered dead
  // and is replaced (silent TCP drops never fire 'close').
  const STALE_CONNECTION_TIMEOUT_MS = 6000;
  const CONNECTION_CHECK_INTERVAL_MS = 2000;
  // Last resort: after this long without any data the page reloads itself,
  // but only if its own host (the HTTP server on the Pi) still answers.
  const RELOAD_AFTER_SILENCE_MS = 30000;
  const RELOAD_PROBE_TIMEOUT_MS = 3000;

  let socket = null;
  let reconnectTimer = null;
  let connectTimer = null;
  // Last 'open' or message on the current socket (stale-connection check).
  let lastMessageMs = performance.now();
  // Last message with data on any socket (last-resort page reload).
  let lastDataMs = performance.now();
  let lastReloadProbeMs = performance.now();

  function scheduleReconnect() {
    if (reconnectTimer) return;
    reconnectTimer = window.setTimeout(() => {
      reconnectTimer = null;
      connect();
    }, RECONNECT_DELAY_MS);
  }

  // Detach the current socket so its late events are ignored, then close it
  // without waiting for its 'close' event: on a dead link the browser can
  // take minutes to give up a connection attempt or a closing handshake.
  function abandonSocket() {
    const ws = socket;
    socket = null;
    if (connectTimer) {
      window.clearTimeout(connectTimer);
      connectTimer = null;
    }
    if (ws) ws.close();
  }

  function dropConnection(reason) {
    console.warn(`cluster websocket ${reason}, reconnecting`);
    abandonSocket();
    Cluster.render(DEFAULT_SNAPSHOT); // reset UI to idle so the browser doesn't freeze on stale data
    scheduleReconnect();
  }

  function connect() {
    abandonSocket();
    const ws = new WebSocket(wsUrl);
    ws.addEventListener('open', () => {
      if (ws !== socket) return; // abandoned attempt
      window.clearTimeout(connectTimer);
      connectTimer = null;
      lastMessageMs = performance.now();
    });
    ws.addEventListener('message', (msg) => {
      if (ws !== socket) return; // abandoned connection
      lastMessageMs = performance.now();
      lastDataMs = lastMessageMs;
      try { Cluster.render(JSON.parse(msg.data)); } catch (e) { console.error('bad payload', e); }
    });
    ws.addEventListener('close', () => {
      if (ws === socket) dropConnection('closed');
    });
    ws.addEventListener('error', () => {
      if (ws === socket) dropConnection('error');
    });
    socket = ws;
    connectTimer = window.setTimeout(() => {
      connectTimer = null;
      if (ws === socket && ws.readyState === WebSocket.CONNECTING) {
        dropConnection('connect timeout');
      }
    }, CONNECT_TIMEOUT_MS);
  }

  async function reloadIfPageReachable() {
    const controller = new AbortController();
    const probeTimer = window.setTimeout(() => controller.abort(), RELOAD_PROBE_TIMEOUT_MS);
    try {
      const response = await fetch(window.location.href, { cache: 'no-store', signal: controller.signal });
      if (response.ok) {
        console.warn('no cluster data for a long time, reloading page');
        window.location.reload();
      }
    } catch (e) {
      // The page's own host does not answer: a reload would end on an error page.
    } finally {
      window.clearTimeout(probeTimer);
    }
  }

  // Watchdog: makes sure there is always a connection or a pending attempt,
  // replaces silent connections (a dropped TCP link never fires 'close')
  // and, as a last resort, reloads the page after a long silence.
  function checkConnection() {
    const now = performance.now();
    if (!socket) {
      scheduleReconnect();
    } else if (socket.readyState !== WebSocket.CONNECTING
               && now - lastMessageMs > STALE_CONNECTION_TIMEOUT_MS) {
      dropConnection('stale');
    }
    if (now - lastDataMs > RELOAD_AFTER_SILENCE_MS
        && now - lastReloadProbeMs > RELOAD_AFTER_SILENCE_MS) {
      lastReloadProbeMs = now;
      reloadIfPageReachable();
    }
  }

  Cluster.connection = {
    connect,
    startWatchdog() { setInterval(checkConnection, CONNECTION_CHECK_INTERVAL_MS); },
  };
})(window.Cluster);
