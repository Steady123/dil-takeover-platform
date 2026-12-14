"""Tests for app_builder._build_display wiring for CLUSTER and BOTH modes."""

from __future__ import annotations

from unittest.mock import patch

import pytest

from application.app_builder import _build_display
from application.cluster_display import ClusterDisplay, CompositeDisplay, NullDisplay
from application.console_display import ConsoleDisplay
from config.run_profile import DisplayMode, RunProfile


def _profile(mode: DisplayMode) -> RunProfile:
    return RunProfile(display_mode=mode, cluster_host="127.0.0.1", cluster_port=0)


class TestBuildDisplayReturnType:
    """_build_display returns the correct sink type for each DisplayMode."""

    def test_none_mode_returns_null_display(self) -> None:
        display = _build_display(_profile(DisplayMode.NONE))
        assert isinstance(display, NullDisplay)

    def test_console_mode_returns_console_display(self) -> None:
        display = _build_display(_profile(DisplayMode.CONSOLE))
        assert isinstance(display, ConsoleDisplay)

    def test_cluster_mode_returns_cluster_display(self) -> None:
        display = _build_display(_profile(DisplayMode.CLUSTER))
        assert isinstance(display, ClusterDisplay)

    def test_both_mode_returns_composite_display(self) -> None:
        display = _build_display(_profile(DisplayMode.BOTH))
        assert isinstance(display, CompositeDisplay)


class TestClusterDisplayStartup:
    """ClusterServer starts eagerly inside _build_display."""

    def test_server_started_at_build_time(self) -> None:
        """The WebSocket server thread starts during display construction."""
        display = _build_display(_profile(DisplayMode.CLUSTER))
        assert isinstance(display, ClusterDisplay)
        assert display._server._started is True
        display.shutdown()

    def test_server_remains_started_after_first_update(self) -> None:
        """Calling update() keeps the eagerly started server running."""
        display = _build_display(_profile(DisplayMode.CLUSTER))
        assert isinstance(display, ClusterDisplay)

        from core.context import ControlLoopContext
        from core.results import ControlCommand
        ctx = ControlLoopContext()
        cmd = ControlCommand()
        display.update(ctx, cmd)

        assert display._server._started is True
        display.shutdown()

    def test_shutdown_without_update_stops_server(self) -> None:
        """shutdown() stops the eagerly started server before any update()."""
        display = _build_display(_profile(DisplayMode.CLUSTER))
        assert isinstance(display, ClusterDisplay)
        display.shutdown()
        assert display._server._started is False

    def test_composite_server_started_at_build_time(self) -> None:
        """BOTH mode also starts the cluster server during construction."""
        display = _build_display(_profile(DisplayMode.BOTH))
        assert isinstance(display, CompositeDisplay)
        cluster = next(
            d for d in display._displays if isinstance(d, ClusterDisplay)
        )
        assert cluster._server._started is True
        display.shutdown()
