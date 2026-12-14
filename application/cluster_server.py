"""Background WebSocket broadcast server for the instrument cluster.

Runs on its own thread with its own asyncio event loop so serialising
and broadcasting JSON snapshots never blocks the control loop.
Only the most recent snapshot is kept; older ones are dropped.
"""

from __future__ import annotations

import asyncio
import logging
import threading

import websockets
from websockets.asyncio.server import ServerConnection

logger = logging.getLogger(__name__)


class ClusterServer:
    """WebSocket server that broadcasts the latest snapshot to all clients.

    * :meth:`start` -- spins up a background thread with an asyncio loop.
    * :meth:`publish` -- thread-safe; replaces the cached snapshot string.
    * :meth:`stop` -- graceful shutdown and thread join.
    """

    # 200 ms gives the UI a smooth ~5 Hz refresh while keeping CPU use trivial.
    _BROADCAST_PERIOD_S: float = 0.2
    # A client that cannot accept a frame within this window is considered
    # stalled and is dropped, so one slow/frozen browser (e.g. on a
    # Raspberry Pi) can never block updates to the other clients.
    _SEND_TIMEOUT_S: float = 1.0
    # Re-send the unchanged snapshot at this interval so clients can use it
    # as an application-level heartbeat to detect dead connections.
    _HEARTBEAT_PERIOD_S: float = 2.0

    def __init__(self, host: str = "127.0.0.1", port: int = 8765) -> None:
        """Construct a stopped server bound to ``host`` / ``port``.

        Pass ``"0.0.0.0"`` for ``host`` to expose on LAN (no auth --
        trusted-network only). Pass ``port=0`` for an OS-assigned
        ephemeral port (retrieve via :attr:`bound_port` after start).
        """
        self._host = host
        self._port = port

        self._latest_snapshot_json: str | None = None
        self._snapshot_lock = threading.Lock()
        self._wakeup_event: asyncio.Event | None = None

        self._loop: asyncio.AbstractEventLoop | None = None
        self._thread: threading.Thread | None = None
        self._stop_event = threading.Event()
        self._ready_event = threading.Event()
        self._started = False
        self._start_ok = False

        self._ws_server: object | None = None
        # Mutated only on the asyncio thread.
        self._clients: set[ServerConnection] = set()
        # Strong refs to in-flight client-close tasks (asyncio thread only).
        self._close_tasks: set[asyncio.Task] = set()

        # Set by _broadcast_forever after each completed broadcast pass so
        # callers can synchronously wait for the next frame to be dispatched.
        self._broadcast_done = threading.Event()

    # ------------------------------------------------------------------
    # Public API (called from the control-loop thread)
    # ------------------------------------------------------------------

    def start(self) -> None:
        """Start the background thread (idempotent)."""
        if self._started:
            return
        self._stop_event.clear()
        self._ready_event.clear()
        self._start_ok = False
        self._started = True
        self._thread = threading.Thread(
            target=self._run_loop_forever,
            name="ClusterServer",
            daemon=True,
        )
        self._thread.start()
        self._ready_event.wait(timeout=5.0)
        if self._start_ok:
            logger.info(
                "Cluster WebSocket server listening on ws://%s:%d",
                self._host,
                self._port,
            )
        else:
            logger.error(
                "Cluster WebSocket server failed to start on ws://%s:%d",
                self._host,
                self._port,
            )

    def publish(self, snapshot_json: str) -> None:
        """Cache the latest snapshot string for broadcast (thread-safe)."""
        self._broadcast_done.clear()
        with self._snapshot_lock:
            self._latest_snapshot_json = snapshot_json

        loop = self._loop
        evt = self._wakeup_event
        if loop is not None and evt is not None:
            loop.call_soon_threadsafe(evt.set)

    def wait_for_broadcast(self, timeout: float = 1.0) -> bool:
        """Block until the current snapshot has been dispatched to all clients.

        Returns ``True`` if the broadcast completed within *timeout* seconds,
        ``False`` if the timeout expired (e.g. no clients connected).
        """
        return self._broadcast_done.wait(timeout=timeout)

    def stop(self) -> None:
        """Signal shutdown and join the background thread."""
        if not self._started:
            return
        self._stop_event.set()
        loop = self._loop
        evt = self._wakeup_event
        ws_server = self._ws_server
        if loop is not None:
            try:
                if evt is not None:
                    loop.call_soon_threadsafe(evt.set)
                if ws_server is not None:
                    loop.call_soon_threadsafe(ws_server.close)
            except RuntimeError:
                pass  # Event loop already closed; background thread exited on its own
        if self._thread is not None:
            self._thread.join(timeout=5.0)
        self._started = False

    @property
    def url(self) -> str:
        """Public ``ws://`` URL."""
        return f"ws://{self._host}:{self._port}"

    @property
    def bound_port(self) -> int | None:
        """Return the actual TCP port (useful when constructed with ``port=0``)."""
        ws_server = self._ws_server
        if ws_server is None:
            return None
        try:
            sockets = ws_server.sockets  # type: ignore[union-attr]
            if sockets:
                return sockets[0].getsockname()[1]
        except Exception:
            pass
        return None

    @property
    def client_count(self) -> int:
        """Best-effort count of connected clients (eventually consistent)."""
        return len(self._clients)

    # ------------------------------------------------------------------
    # Background-thread internals
    # ------------------------------------------------------------------

    def _run_loop_forever(self) -> None:
        loop = asyncio.new_event_loop()
        self._loop = loop
        try:
            loop.run_until_complete(self._serve())
        except Exception:
            logger.exception("Cluster server crashed")
        finally:
            try:
                loop.close()
            finally:
                self._loop = None

    async def _serve(self) -> None:
        self._wakeup_event = asyncio.Event()
        try:
            async with websockets.serve(
                self._handle_client, self._host, self._port
            ) as ws_server:
                self._ws_server = ws_server
                bound_port = self.bound_port
                if bound_port is not None:
                    self._port = bound_port
                self._start_ok = True
                self._ready_event.set()
                await self._broadcast_forever()
        finally:
            self._ws_server = None
            self._wakeup_event = None
            self._ready_event.set()  # unblock waiters even on failure

    async def _handle_client(self, connection: ServerConnection) -> None:
        self._clients.add(connection)
        try:
            with self._snapshot_lock:
                snap = self._latest_snapshot_json
            if snap is not None:
                try:
                    await connection.send(snap)
                except websockets.ConnectionClosed:
                    return
            # Drain incoming messages to keep the WebSocket protocol healthy.
            try:
                async for _ in connection:
                    pass
            except websockets.ConnectionClosed:
                pass
        finally:
            self._clients.discard(connection)

    async def _broadcast_forever(self) -> None:
        last_sent: str | None = None
        last_sent_monotonic = 0.0
        assert self._wakeup_event is not None  # set by _serve
        loop = asyncio.get_running_loop()
        while not self._stop_event.is_set():
            try:
                await asyncio.wait_for(
                    self._wakeup_event.wait(),
                    timeout=self._BROADCAST_PERIOD_S,
                )
            except TimeoutError:
                pass
            self._wakeup_event.clear()

            with self._snapshot_lock:
                snap = self._latest_snapshot_json

            if snap is None or not self._clients:
                continue
            now = loop.time()
            heartbeat_due = (now - last_sent_monotonic) >= self._HEARTBEAT_PERIOD_S
            if snap == last_sent and not heartbeat_due:
                continue

            # Copy client set so a disconnect mid-iteration doesn't break the loop.
            stale: list[ServerConnection] = []
            for client in list(self._clients):
                try:
                    # Bound each send so a stalled client (full TCP buffer,
                    # frozen browser tab) cannot wedge the broadcast loop.
                    await asyncio.wait_for(
                        client.send(snap), timeout=self._SEND_TIMEOUT_S
                    )
                except TimeoutError:
                    logger.warning("Dropping stalled cluster client")
                    stale.append(client)
                except websockets.ConnectionClosed:
                    stale.append(client)
                except Exception:
                    logger.exception("Failed to send to client")
                    stale.append(client)
            for client in stale:
                self._clients.discard(client)
                # Close in the background; close() handshakes and can block.
                task = loop.create_task(self._close_client(client))
                self._close_tasks.add(task)
                task.add_done_callback(self._close_tasks.discard)
            last_sent = snap
            last_sent_monotonic = now
            self._broadcast_done.set()

        if self._close_tasks:
            await asyncio.gather(*self._close_tasks, return_exceptions=True)

    @staticmethod
    async def _close_client(client: ServerConnection) -> None:
        try:
            await asyncio.wait_for(client.close(), timeout=2.0)
        except Exception:
            logger.debug("Error while closing stale cluster client", exc_info=True)
