"""Unit tests for application.cluster_display."""
from __future__ import annotations

import time

from application.cluster_display import (
    ClusterDisplay,
    CompositeDisplay,
    NullDisplay,
)
from application.cluster_snapshot import ClusterSnapshot
from core.context import ControlLoopContext
from core.results import ControlCommand


class _StubServer:
    def __init__(self):
        self.published: list[str] = []
        self.calls: list[str] = []
        self.started = False
        self.stopped = False
        self.client_count = 0

    def start(self) -> None:
        self.calls.append("start")
        self.started = True

    def publish(self, payload: str) -> None:
        self.calls.append("publish")
        self.published.append(payload)

    def wait_for_broadcast(self, timeout: float = 1.0) -> bool:
        del timeout
        return True

    def stop(self) -> None:
        self.stopped = True


def _ctx() -> ControlLoopContext:
    return ControlLoopContext()


def test_cluster_display_publishes_idle_snapshot_before_server_start():
    """Clients that connect during startup get data and heartbeats at once."""
    server = _StubServer()
    ClusterDisplay(server=server)
    assert server.calls == ["publish", "start"]
    assert server.published == [ClusterSnapshot().to_json()]


def test_cluster_display_publishes_first_call():
    server = _StubServer()
    disp = ClusterDisplay(server=server, update_period_s=0.05)
    assert server.started is True
    disp.update(_ctx(), ControlCommand())
    assert len(server.published) == 2  # idle snapshot from construction + first update


def test_cluster_display_rate_limits():
    server = _StubServer()
    disp = ClusterDisplay(server=server, update_period_s=10.0)
    disp.update(_ctx(), ControlCommand())
    disp.update(_ctx(), ControlCommand())
    disp.update(_ctx(), ControlCommand())
    assert len(server.published) == 2  # idle snapshot from construction + first update


def test_cluster_display_publishes_after_period_elapsed():
    server = _StubServer()
    disp = ClusterDisplay(server=server, update_period_s=0.0)
    disp.update(_ctx(), ControlCommand())
    time.sleep(0.001)
    disp.update(_ctx(), ControlCommand())
    assert len(server.published) == 3  # idle snapshot from construction + two updates


def test_cluster_display_starts_server_during_construction():
    server = _StubServer()
    disp = ClusterDisplay(server=server)
    assert server.started is True
    disp.shutdown()
    assert server.stopped is True


def test_composite_display_fans_out_and_shuts_down():
    a = _RecordingDisplay()
    b = _RecordingDisplay()
    composite = CompositeDisplay(a, b)
    composite.update(_ctx(), ControlCommand())
    assert a.calls == 1
    assert b.calls == 1
    composite.shutdown()
    assert a.shutdown_calls == 1
    assert b.shutdown_calls == 1


def test_null_display_is_noop():
    disp = NullDisplay()
    disp.update(_ctx(), ControlCommand())  # must not raise
    disp.shutdown()


class _RecordingDisplay:
    def __init__(self):
        self.calls = 0
        self.shutdown_calls = 0

    def update(self, ctx, cmd):
        self.calls += 1

    def shutdown(self):
        self.shutdown_calls += 1
