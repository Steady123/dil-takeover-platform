#!/usr/bin/env python3
"""Raspberry Pi setup helper for the browser-based cluster display.

The helper serves ``cluster_ui/`` over HTTP and opens Chromium in kiosk mode.
It serves the files with ``Cache-Control: no-cache``: the page loads its
styles and scripts from ``css/`` and ``js/``, and without that header a
running Chromium keeps the old files in its memory cache after an update,
so a reload could combine new HTML with old scripts.
"""

from __future__ import annotations

import argparse
import functools
import http.server
import os
import shutil
import signal
import subprocess
import sys
import time
from collections.abc import Sequence
from pathlib import Path
from urllib.parse import urlencode

HTTP_LOG_PATH = Path("/tmp/cluster_http_server.log")
CHROMIUM_CANDIDATES = ("chromium-browser", "chromium")
HTTP_BIND_ADDRESS = "127.0.0.1"
_HTTP_LOG_TAIL_BYTES = 4096
_SERVE_ONLY_FLAG = "--serve-only"


class NoCacheRequestHandler(http.server.SimpleHTTPRequestHandler):
    """Static-file handler that makes the browser revalidate every file.

    ``no-cache`` still lets the browser keep a copy, but it must ask the
    server before using it. The handler answers that conditional request
    with ``304 Not Modified`` while the file is unchanged, so revalidation
    stays cheap, and an updated file is picked up on the next load.
    """

    def end_headers(self) -> None:
        """Add the cache header to every response."""
        self.send_header("Cache-Control", "no-cache")
        super().end_headers()


def serve_directory(directory: Path, http_port: int, bind: str = HTTP_BIND_ADDRESS) -> None:
    """Serve ``directory`` with :class:`NoCacheRequestHandler` until interrupted."""
    handler = functools.partial(NoCacheRequestHandler, directory=str(directory))
    with http.server.ThreadingHTTPServer((bind, http_port), handler) as server:
        print(f"Serving {directory} on http://{bind}:{http_port}/ (Cache-Control: no-cache)", flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass


class _Colours:
    """Terminal colour escape sequences."""

    def __init__(
        self,
        *,
        red: str = "",
        green: str = "",
        yellow: str = "",
        cyan: str = "",
        reset: str = "",
    ) -> None:
        self.red = red
        self.green = green
        self.yellow = yellow
        self.cyan = cyan
        self.reset = reset


class _Console:
    """Small terminal logger with optional colours."""

    def __init__(self) -> None:
        if sys.stdout.isatty():
            self._colours = _Colours(
                red="\033[0;31m",
                green="\033[0;32m",
                yellow="\033[1;33m",
                cyan="\033[0;36m",
                reset="\033[0m",
            )
        else:
            self._colours = _Colours()

    @property
    def colours(self) -> _Colours:
        """Return the configured colour palette."""
        return self._colours

    def info(self, message: str) -> None:
        """Print an informational message."""
        print(f"{self._colours.cyan}[INFO]{self._colours.reset}  {message}")

    def ok(self, message: str) -> None:
        """Print a success message."""
        print(f"{self._colours.green}[OK]{self._colours.reset}    {message}")

    def warn(self, message: str) -> None:
        """Print a warning message."""
        print(f"{self._colours.yellow}[WARN]{self._colours.reset}  {message}")

    def error(self, message: str) -> None:
        """Print an error message."""
        print(f"{self._colours.red}[ERROR]{self._colours.reset} {message}", file=sys.stderr)


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description=(
            "Start a local HTTP server for cluster_ui/ and optionally open Chromium "
            "in kiosk mode pointing at the Windows WebSocket server."
        ),
    )
    parser.add_argument(
        "--win-ip",
        default="192.168.1.10",
        help=(
            "Windows machine IP or hostname used for the WebSocket connection "
            "(default: 192.168.1.10)."
        ),
    )
    parser.add_argument(
        "--ws-port",
        type=int,
        default=8765,
        help="WebSocket port on the Windows machine (default: 8765).",
    )
    parser.add_argument(
        "--http-port",
        type=int,
        default=8080,
        help="Local HTTP server port on this Pi (default: 8080).",
    )
    parser.add_argument(
        "--layout",
        choices=["standard", "mirrored"],
        default="standard",
        help=(
            "Cluster layout to open: 'standard' (speed left, power/pedal right) or "
            "'mirrored' (power/pedal left, speed right). Default: standard."
        ),
    )
    parser.add_argument(
        "--no-open",
        dest="open_browser",
        action="store_false",
        help="Do not launch Chromium; print the URL instead.",
    )
    parser.add_argument(
        _SERVE_ONLY_FLAG,
        dest="serve_only",
        action="store_true",
        help=(
            "Only serve cluster_ui/ on --http-port in the foreground (no-cache headers) "
            "until Ctrl+C; no cleanup, no browser."
        ),
    )
    parser.set_defaults(open_browser=True)
    return parser


def _run_command(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(args, check=False, text=True, capture_output=True)


def _tail_http_log() -> str:
    if not HTTP_LOG_PATH.exists():
        return ""

    with HTTP_LOG_PATH.open("rb") as fh:
        fh.seek(0, 2)
        size = fh.tell()
        fh.seek(max(0, size - _HTTP_LOG_TAIL_BYTES))
        chunk = fh.read()
    lines = chunk.decode("utf-8", errors="replace").splitlines()
    if not lines:
        return ""
    return "\n".join(lines[-10:])


def _stop_previous_http_servers(http_port: int, script_dir: Path, console: _Console) -> None:
    lsof_path = shutil.which("lsof")
    if lsof_path is None:
        console.warn("lsof is not available; skipping previous-listener cleanup.")
        return

    result = _run_command(lsof_path, "-nP", f"-tiTCP:{http_port}", "-sTCP:LISTEN")
    if result.returncode != 0 or not result.stdout.strip():
        return

    console.warn(f"Port {http_port} is already in use; checking existing listener process ...")
    stopped_any = False
    for pid_text in result.stdout.splitlines():
        if not pid_text.strip():
            continue

        pid = int(pid_text)
        process_result = _run_command("ps", "-p", str(pid), "-o", "args=")
        command_line = process_result.stdout.strip()
        if _is_cluster_http_server(command_line, script_dir):
            os.kill(pid, signal.SIGTERM)
            stopped_any = True
            console.info(f"Stopped existing cluster_ui HTTP server (PID {pid}).")
            continue

        console.warn(
            f"Port {http_port} listener PID {pid} is not a cluster_ui http.server process; leaving it running.",
        )

    if stopped_any:
        time.sleep(1)


def _is_cluster_http_server(command_line: str, script_dir: Path) -> bool:
    """Return whether a process command line is a cluster_ui server started by this helper.

    Matches the current ``setup_pi.py --serve-only`` server and the plain
    ``python3 -m http.server --directory <cluster_ui>`` used by older versions.
    """
    if str(script_dir) not in command_line:
        return False
    return _SERVE_ONLY_FLAG in command_line or "http.server" in command_line


def _http_server_command(script_dir: Path, http_port: int) -> list[str]:
    """Return the command that serves ``script_dir`` with no-cache headers."""
    return [
        sys.executable,
        str(script_dir / Path(__file__).name),
        _SERVE_ONLY_FLAG,
        "--http-port",
        str(http_port),
    ]


def _start_http_server(script_dir: Path, http_port: int, console: _Console) -> int:
    console.info(f"Starting HTTP server on port {http_port} (serving: {script_dir}) ...")
    with HTTP_LOG_PATH.open("a", encoding="utf-8") as log_file:
        process = subprocess.Popen(  # noqa: S603
            _http_server_command(script_dir, http_port),
            stdout=log_file,
            stderr=subprocess.STDOUT,
            start_new_session=True,
        )

    console.ok(f"HTTP server started (PID {process.pid}, log: {HTTP_LOG_PATH})")
    time.sleep(1)
    if process.poll() is not None:
        log_tail = _tail_http_log()
        message = f"HTTP server failed to start; check {HTTP_LOG_PATH}"
        if log_tail:
            message = f"{message}\nRecent log output:\n{log_tail}"
        raise RuntimeError(message)
    return process.pid


def _build_cluster_url(win_ip: str, ws_port: int, http_port: int, layout: str = "standard") -> str:
    page = "index_mirrored.html" if layout == "mirrored" else "index.html"
    return f"http://127.0.0.1:{http_port}/{page}?{urlencode({'host': win_ip, 'port': ws_port})}"


def _find_chromium_executable() -> str:
    for candidate in CHROMIUM_CANDIDATES:
        executable = shutil.which(candidate)
        if executable is not None:
            return executable
    raise RuntimeError(
        "Chromium executable not found. Install chromium-browser or chromium, "
        "or rerun with --no-open.",
    )


def _is_unclutter_running() -> bool:
    pgrep_path = shutil.which("pgrep")
    if pgrep_path is None:
        return False

    return _run_command(pgrep_path, "-x", "unclutter").returncode == 0


def _launch_browser(cluster_url: str, console: _Console) -> None:
    console.info("Opening Chromium in kiosk mode ...")
    console.info(f"  URL: {cluster_url}")

    unclutter_path = shutil.which("unclutter")
    if unclutter_path is not None:
        if _is_unclutter_running():
            console.info("unclutter is already running; leaving the existing process in place.")
        else:
            subprocess.Popen(  # noqa: S603
                [unclutter_path, "-idle", "0"],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.STDOUT,
                start_new_session=True,
            )
    else:
        console.warn("unclutter is not installed; cursor will remain visible.")

    chromium_path = _find_chromium_executable()
    subprocess.Popen(  # noqa: S603
        [
            chromium_path,
            "--kiosk",
            "--noerrdialogs",
            "--disable-infobars",
            "--no-first-run",
            "--incognito",
            cluster_url,
        ],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.STDOUT,
        start_new_session=True,
    )
    console.ok("Chromium launched.")


def _print_summary(win_ip: str, ws_port: int, cluster_url: str, console: _Console) -> None:
    colours = console.colours
    print()
    print("============================================================")
    console.ok("Setup complete.")
    print()
    print(f"  Windows IP    : {colours.cyan}{win_ip}{colours.reset}")
    print(f"  WebSocket port: {colours.cyan}{ws_port}{colours.reset}")
    print(f"  Cluster URL   : {colours.cyan}{cluster_url}{colours.reset}")
    print()
    print("============================================================")


def main(argv: Sequence[str] | None = None) -> int:
    """Run the Raspberry Pi cluster-display setup flow."""
    args = _build_parser().parse_args(argv)
    console = _Console()
    script_dir = Path(__file__).resolve().parent

    if args.serve_only:
        try:
            serve_directory(script_dir, args.http_port)
        except OSError as error:
            console.error(f"Cannot serve on {HTTP_BIND_ADDRESS}:{args.http_port}: {error}")
            return 1
        return 0

    try:
        _stop_previous_http_servers(args.http_port, script_dir, console)
        _start_http_server(script_dir, args.http_port, console)
        cluster_url = _build_cluster_url(args.win_ip, args.ws_port, args.http_port, args.layout)

        if args.open_browser:
            _launch_browser(cluster_url, console)
        else:
            console.info("Browser launch skipped (--no-open).")
            console.info(f"Open manually: {cluster_url}")

        _print_summary(args.win_ip, args.ws_port, cluster_url, console)
        return 0
    except RuntimeError as error:
        console.error(str(error))
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
