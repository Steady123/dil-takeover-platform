"""Static checks for the cluster UI WebSocket reconnect logic.

The Windows firewall drops connection attempts while ``main.py`` is not
listening, so a browser attempt made during a restart can stay in the
CONNECTING state for minutes. The page must recover on its own without a
manual reload.

Both layouts load the same ``js/connection.js``; the layout tests check that
each entry point loads it.
"""

from __future__ import annotations

from tests.cluster_ui._cluster_ui_shared import extract_function_body, read_cluster_file

CONNECTION_SCRIPT = "js/connection.js"


def test_connect_attempt_is_abandoned_after_timeout() -> None:
    """A connection attempt that never opens is replaced by a fresh one."""
    connect_body = extract_function_body(read_cluster_file(CONNECTION_SCRIPT), "connect")

    assert "CONNECT_TIMEOUT_MS" in connect_body
    assert "WebSocket.CONNECTING" in connect_body
    assert "dropConnection(" in connect_body


def test_dropped_socket_is_replaced_without_waiting_for_close_event() -> None:
    """Dropping a socket detaches it at once and schedules the next attempt."""
    source = read_cluster_file(CONNECTION_SCRIPT)
    drop_body = extract_function_body(source, "dropConnection")
    abandon_body = extract_function_body(source, "abandonSocket")

    assert "abandonSocket(" in drop_body
    assert "scheduleReconnect(" in drop_body
    assert "socket = null;" in abandon_body


def test_watchdog_covers_sockets_that_are_not_open() -> None:
    """The watchdog must not skip CLOSING sockets or a missing socket."""
    watchdog_body = extract_function_body(read_cluster_file(CONNECTION_SCRIPT), "checkConnection")

    assert "readyState !== WebSocket.OPEN) return" not in watchdog_body
    assert "dropConnection(" in watchdog_body
    assert "scheduleReconnect(" in watchdog_body


def test_page_reloads_itself_only_when_its_own_host_answers() -> None:
    """The last-resort reload must not strand the kiosk on a browser error page."""
    source = read_cluster_file(CONNECTION_SCRIPT)
    reload_body = extract_function_body(source, "reloadIfPageReachable")
    watchdog_body = extract_function_body(source, "checkConnection")

    assert "fetch(window.location.href" in reload_body
    assert reload_body.index("fetch(") < reload_body.index("window.location.reload()")
    assert "RELOAD_AFTER_SILENCE_MS" in watchdog_body
    assert "reloadIfPageReachable(" in watchdog_body


def test_watchdog_and_first_connection_are_started() -> None:
    """Start-up must run the watchdog and open the first connection."""
    main_source = read_cluster_file("js/main.js")

    assert "setInterval(checkConnection, CONNECTION_CHECK_INTERVAL_MS)" in read_cluster_file(CONNECTION_SCRIPT)
    assert "Cluster.connection.startWatchdog()" in main_source
    assert "Cluster.connection.connect()" in main_source
