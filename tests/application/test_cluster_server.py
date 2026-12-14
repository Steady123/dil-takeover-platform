"""Integration test for application.cluster_server.

Covers the lifecycle and the publish/broadcast happy path. The server
binds on an ephemeral port and uses the ``websockets`` async client to
verify a payload makes it through.
"""
from __future__ import annotations

import asyncio
import json

import pytest
import websockets

from application.cluster_server import ClusterServer


def _make_server() -> ClusterServer:
    """Create a ClusterServer bound to an OS-assigned ephemeral port."""
    return ClusterServer(host='127.0.0.1', port=0)


def test_server_start_stop_idempotent():
    server = _make_server()
    server.start()
    server.start()  # idempotent
    server.stop()
    server.stop()  # idempotent


def test_server_can_restart_after_stop():
    server = _make_server()
    server.start()
    first_bound_port = server.bound_port
    server.stop()
    server.start()
    try:
        assert first_bound_port is not None
        assert server.bound_port is not None
    finally:
        server.stop()


def test_url_uses_bound_ephemeral_port_after_start():
    server = _make_server()
    server.start()
    try:
        assert server.bound_port is not None
        assert server.url == f'ws://127.0.0.1:{server.bound_port}'
    finally:
        server.stop()


def test_publish_before_start_does_not_raise():
    server = _make_server()
    # Calling publish before start should not crash; it just caches.
    server.publish('{"hello":1}')


def test_publish_clears_stale_broadcast_signal():
    server = _make_server()
    server._broadcast_done.set()

    server.publish('{"hello":1}')

    assert server._broadcast_done.is_set() is False


def test_client_receives_published_snapshot():
    server = _make_server()
    server.start()
    assert server.bound_port is not None, "Server did not bind to a port"
    try:
        async def run() -> dict:
            url = f'ws://127.0.0.1:{server.bound_port}'
            async with websockets.connect(url) as ws:
                # Publish AFTER connecting so the broadcast loop pushes
                # to this client (and not just the cached snapshot send).
                server.publish('{"speed_kmh":76,"gear":"D"}')
                msg = await asyncio.wait_for(ws.recv(), timeout=2.0)
                return json.loads(msg)

        payload = asyncio.run(run())
        assert payload['speed_kmh'] == 76
        assert payload['gear'] == 'D'
    finally:
        server.stop()


def test_late_subscriber_gets_cached_snapshot():
    server = _make_server()
    server.start()
    assert server.bound_port is not None, "Server did not bind to a port"
    try:
        server.publish('{"speed_kmh":42}')

        async def run() -> dict:
            url = f'ws://127.0.0.1:{server.bound_port}'
            async with websockets.connect(url) as ws:
                msg = await asyncio.wait_for(ws.recv(), timeout=2.0)
                return json.loads(msg)

        payload = asyncio.run(run())
        assert payload['speed_kmh'] == 42
    finally:
        server.stop()


def test_unchanged_snapshot_is_resent_as_heartbeat():
    server = _make_server()
    server.start()
    assert server.bound_port is not None, "Server did not bind to a port"
    try:
        server.publish('{"speed_kmh":7}')

        async def run() -> list[dict]:
            url = f'ws://127.0.0.1:{server.bound_port}'
            async with websockets.connect(url) as ws:
                # 1st: cached snapshot sent on connect.
                # 2nd: first broadcast-loop pass (last_sent was None).
                # 3rd: can only be the heartbeat re-send of the unchanged
                # snapshot.
                msgs = []
                for _ in range(3):
                    msgs.append(
                        json.loads(
                            await asyncio.wait_for(
                                ws.recv(),
                                timeout=ClusterServer._HEARTBEAT_PERIOD_S + 2.0,
                            )
                        )
                    )
                return msgs

        msgs = asyncio.run(run())
        assert all(m['speed_kmh'] == 7 for m in msgs)
    finally:
        server.stop()
