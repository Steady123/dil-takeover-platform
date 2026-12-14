"""Static checks for the cluster UI WebSocket reconnect logic.

The Windows firewall drops connection attempts while ``main.py`` is not
listening, so a browser attempt made during a restart can stay in the
CONNECTING state for minutes. The page must recover on its own without a
manual reload.
"""

from __future__ import annotations

import pytest

from tests.cluster_ui._cluster_ui_shared import LAYOUT_FILES, extract_function_body, read_layout


def _connection_block(html: str) -> str:
    start = html.index("let socket = null;")
    end = html.index("resizeAll();", start)
    return html[start:end]


def test_connection_logic_is_identical_in_both_layouts() -> None:
    """Both layouts must share the same reconnect logic so a fix cannot drift."""
    blocks = [_connection_block(read_layout(filename)) for filename in LAYOUT_FILES]
    assert blocks[0] == blocks[1]


@pytest.mark.parametrize("filename", LAYOUT_FILES)
def test_connect_attempt_is_abandoned_after_timeout(filename: str) -> None:
    """A connection attempt that never opens is replaced by a fresh one."""
    connect_body = extract_function_body(read_layout(filename), "connect")

    assert "CONNECT_TIMEOUT_MS" in connect_body
    assert "WebSocket.CONNECTING" in connect_body
    assert "dropConnection(" in connect_body


@pytest.mark.parametrize("filename", LAYOUT_FILES)
def test_dropped_socket_is_replaced_without_waiting_for_close_event(filename: str) -> None:
    """Dropping a socket detaches it at once and schedules the next attempt."""
    html = read_layout(filename)
    drop_body = extract_function_body(html, "dropConnection")
    abandon_body = extract_function_body(html, "abandonSocket")

    assert "abandonSocket(" in drop_body
    assert "scheduleReconnect(" in drop_body
    assert "socket = null;" in abandon_body


@pytest.mark.parametrize("filename", LAYOUT_FILES)
def test_watchdog_covers_sockets_that_are_not_open(filename: str) -> None:
    """The watchdog must not skip CLOSING sockets or a missing socket."""
    watchdog_body = extract_function_body(read_layout(filename), "checkConnection")

    assert "readyState !== WebSocket.OPEN) return" not in watchdog_body
    assert "dropConnection(" in watchdog_body
    assert "scheduleReconnect(" in watchdog_body


@pytest.mark.parametrize("filename", LAYOUT_FILES)
def test_page_reloads_itself_only_when_its_own_host_answers(filename: str) -> None:
    """The last-resort reload must not strand the kiosk on a browser error page."""
    html = read_layout(filename)
    reload_body = extract_function_body(html, "reloadIfPageReachable")
    watchdog_body = extract_function_body(html, "checkConnection")

    assert "fetch(window.location.href" in reload_body
    assert reload_body.index("fetch(") < reload_body.index("window.location.reload()")
    assert "RELOAD_AFTER_SILENCE_MS" in watchdog_body
    assert "reloadIfPageReachable(" in watchdog_body
