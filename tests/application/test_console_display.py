from __future__ import annotations

import builtins
from types import SimpleNamespace

import application.console_display as console_display_module
from application.console_display import ConsoleDisplay
from core.context import ControlLoopContext
from core.results import ControlCommand


def test_terminal_width_cache_refreshes_by_elapsed_time(monkeypatch) -> None:
    times = iter((10.0, 10.5, 11.0))
    calls = 0

    def get_terminal_size() -> SimpleNamespace:
        nonlocal calls
        calls += 1
        return SimpleNamespace(columns=80 + calls)

    monkeypatch.setattr(console_display_module.time, "monotonic", lambda: next(times))
    monkeypatch.setattr(console_display_module.os, "get_terminal_size", get_terminal_size)
    display = ConsoleDisplay()

    assert display._terminal_columns() == 81
    assert display._terminal_columns() == 81
    assert display._terminal_columns() == 82
    assert calls == 2


def test_console_output_is_capped_at_100_hz(monkeypatch) -> None:
    now_s = 10.0
    printed = 0

    def fake_print(*_args, **_kwargs) -> None:
        nonlocal printed
        printed += 1

    monkeypatch.setattr(console_display_module.time, "monotonic", lambda: now_s)
    monkeypatch.setattr(console_display_module.os, "get_terminal_size", lambda: SimpleNamespace(columns=80))
    monkeypatch.setattr(builtins, "print", fake_print)
    display = ConsoleDisplay()
    context = ControlLoopContext()
    command = ControlCommand()

    display.update(context, command)
    now_s = 10.005
    display.update(context, command)
    now_s = 10.010
    display.update(context, command)

    assert printed == 2
