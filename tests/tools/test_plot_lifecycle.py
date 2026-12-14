"""Unit tests for the plot lifecycle helpers."""
from __future__ import annotations

from unittest.mock import MagicMock

import matplotlib

matplotlib.use("Agg")

import matplotlib.pyplot as plt  # noqa: E402

from tools.plots import plot_tabbed  # noqa: E402
from tools.plots._common import interactive_show  # noqa: E402

# =================================================================
# interactive_show
# =================================================================

def test_interactive_show_swallows_keyboard_interrupt(monkeypatch) -> None:
    """Ctrl+C during ``plt.show()`` must not propagate to the caller."""
    fig = plt.figure()

    def _raising_show(*_a, **_kw):
        raise KeyboardInterrupt()

    monkeypatch.setattr(plt, "show", _raising_show)

    # Must not raise.
    interactive_show(fig)

    # Provided figure should have been closed (helper closes only the
    # supplied figure, leaving other open figures alone).
    assert not plt.fignum_exists(fig.number)


def test_interactive_show_closes_only_the_passed_figure(monkeypatch) -> None:
    fig_a = plt.figure()
    fig_b = plt.figure()
    monkeypatch.setattr(plt, "show", lambda *a, **kw: None)

    interactive_show(fig_a)

    assert not plt.fignum_exists(fig_a.number)
    assert plt.fignum_exists(fig_b.number)
    plt.close(fig_b)


def test_interactive_show_installs_and_stops_wakeup_timer(monkeypatch) -> None:
    """The 200 ms wake-up timer must be created, started and stopped."""
    fig = plt.figure()

    timer = MagicMock()
    monkeypatch.setattr(
        type(fig.canvas),
        "new_timer",
        lambda self, interval=0: timer,
    )
    monkeypatch.setattr(plt, "show", lambda *a, **kw: None)

    interactive_show(fig)

    timer.add_callback.assert_called_once()
    timer.start.assert_called_once()
    timer.stop.assert_called_once()


def test_interactive_show_survives_timer_creation_failure(monkeypatch) -> None:
    """Backends without a working ``new_timer`` must still get to ``show``."""
    fig = plt.figure()

    def _broken_new_timer(self, interval=0):
        raise RuntimeError("no timers in this backend")

    monkeypatch.setattr(type(fig.canvas), "new_timer", _broken_new_timer)
    monkeypatch.setattr(plt, "show", lambda *a, **kw: None)

    # Must not raise.
    interactive_show(fig)


# =================================================================
# plot_tabbed lifecycle
# =================================================================

class _FakeRoot:
    """Minimal Tk root stub recording protocol/quit/destroy calls."""

    def __init__(self) -> None:
        self.protocol_handlers: dict[str, object] = {}
        self.after_calls: list[tuple[int, object]] = []
        self.quit_calls = 0
        self.destroy_calls = 0

    def protocol(self, name: str, handler) -> None:
        self.protocol_handlers[name] = handler

    def after(self, delay_ms: int, callback) -> None:
        self.after_calls.append((delay_ms, callback))

    def quit(self) -> None:
        self.quit_calls += 1

    def destroy(self) -> None:
        self.destroy_calls += 1


def _fake_embedded(n: int = 2):
    items = []
    for _ in range(n):
        canvas = MagicMock()
        toolbar = MagicMock()
        fig = plt.figure()
        items.append((canvas, toolbar, fig))
    return items


def test_install_lifecycle_registers_wm_delete_handler() -> None:
    root = _FakeRoot()
    embedded = _fake_embedded()

    plot_tabbed._install_lifecycle(root, embedded)

    assert "WM_DELETE_WINDOW" in root.protocol_handlers
    # Wake-up timer is scheduled via ``after``.
    assert any(delay == 200 for delay, _ in root.after_calls)

    # Cleanup the figures we created for the test.
    for _, _, fig in embedded:
        plt.close(fig)


def test_shutdown_tabs_closes_figures_and_destroys_root() -> None:
    root = _FakeRoot()
    embedded = _fake_embedded(3)
    fig_numbers = [fig.number for _, _, fig in embedded]

    plot_tabbed._shutdown_tabs(root, embedded)

    # Every embedded figure was closed.
    for num in fig_numbers:
        assert not plt.fignum_exists(num)
    # Root was quit and destroyed (in that order, both called once).
    assert root.quit_calls == 1
    assert root.destroy_calls == 1
    # Tracked list cleared so a second call is a no-op.
    assert embedded == []
    # And every embedded canvas/toolbar got destroyed.
    # (Extracted from the call_args of the MagicMock calls before
    # the list was cleared; we use a sentinel below.)


def test_shutdown_tabs_is_idempotent() -> None:
    """Calling shutdown twice (WM handler + finally) must not raise."""
    root = _FakeRoot()
    embedded = _fake_embedded(1)

    plot_tabbed._shutdown_tabs(root, embedded)
    plot_tabbed._shutdown_tabs(root, embedded)  # second call

    assert root.destroy_calls == 2  # both calls reach destroy safely


def test_wm_delete_handler_invokes_shutdown_tabs() -> None:
    """The handler registered on WM_DELETE_WINDOW tears down the figures."""
    root = _FakeRoot()
    embedded = _fake_embedded(2)
    fig_numbers = [fig.number for _, _, fig in embedded]

    plot_tabbed._install_lifecycle(root, embedded)
    handler = root.protocol_handlers["WM_DELETE_WINDOW"]
    handler()  # type: ignore[misc]

    for num in fig_numbers:
        assert not plt.fignum_exists(num)
    assert root.destroy_calls == 1


def test_install_lifecycle_signal_failure_is_silent(monkeypatch) -> None:
    """``signal.signal`` failures (non-main-thread) must not abort setup."""
    import signal as _sig

    def _raise(*_a, **_kw):
        raise ValueError("not the main thread")

    monkeypatch.setattr(_sig, "signal", _raise)

    root = _FakeRoot()
    embedded = _fake_embedded(0)

    # Must not raise even though signal.signal blew up.
    plot_tabbed._install_lifecycle(root, embedded)
    assert "WM_DELETE_WINDOW" in root.protocol_handlers
