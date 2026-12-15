"""Live-display sink that streams snapshots to the cluster WebSocket.

Rate-limits internally so the control loop can run at full speed while
the WebSocket publishes at a lower cadence (default: ~5 updates per
second).
"""

from __future__ import annotations

import time

from application.cluster_server import ClusterServer
from application.cluster_snapshot import ClusterSnapshot, ClusterSnapshotBuilder
from core.context import ControlLoopContext
from core.results import ControlCommand


class ClusterDisplay:
    """Build snapshots and forward them to a :class:`ClusterServer`."""

    def __init__(
        self,
        server: ClusterServer,
        update_period_s: float = 0.20,
        builder: ClusterSnapshotBuilder | None = None,
    ) -> None:
        """Initialise with server, rate-limit period, and snapshot builder."""
        self._server = server
        self._builder = builder or ClusterSnapshotBuilder()
        self._update_period_s = update_period_s
        self._last_publish_s: float = 0.0
        # Cache an idle snapshot before the server listens: a browser that
        # connects during startup (wheel, CarMaker) gets a frame at once and
        # heartbeats from then on, instead of a silent link that its stale
        # watchdog would keep dropping.
        self._server.publish(ClusterSnapshot().to_json())
        self._server.start()

    def update(self, context: ControlLoopContext, command: ControlCommand) -> None:
        """Publish a snapshot if the rate-limit has elapsed."""
        del command  # not displayed in the cluster UI
        now_s = time.monotonic()
        if now_s - self._last_publish_s < self._update_period_s:
            return
        self._last_publish_s = now_s

        snapshot = self._builder.build(context)
        self._server.publish(snapshot.to_json())

    def shutdown(self) -> None:
        """Stop the WebSocket server if running."""
        # Broadcast a fresh default snapshot so connected browsers return
        # to the cluster's idle defaults instead of freezing on the last
        # frame's data.
        self._server.publish(ClusterSnapshot().to_json())
        if self._server.client_count > 0:
            self._server.wait_for_broadcast(timeout=1.0)
        self._server.stop()


class CompositeDisplay:
    """Fan-out wrapper that forwards updates to several display sinks."""

    def __init__(self, *displays: object) -> None:
        """Store wrapped displays."""
        self._displays = displays

    def update(self, context: ControlLoopContext, command: ControlCommand) -> None:
        """Forward to all wrapped displays."""
        for display in self._displays:
            display.update(context, command)

    def shutdown(self) -> None:
        """Shut down all wrapped displays that support it."""
        for display in self._displays:
            shutdown = getattr(display, "shutdown", None)
            if callable(shutdown):
                shutdown()


class NullDisplay:
    """No-op display used when ``DisplayMode.NONE`` is selected."""

    def update(self, context: ControlLoopContext, command: ControlCommand) -> None:
        """No-op."""
        del context, command

    def shutdown(self) -> None:
        """No-op."""
        pass
