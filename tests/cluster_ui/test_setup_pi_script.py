"""Tests for the Raspberry Pi cluster setup helper."""

from __future__ import annotations

import functools
import http.client
import http.server
import importlib.util
import sys
import threading
from pathlib import Path


def _load_setup_pi_module():
    repo_root = Path(__file__).resolve().parents[2]
    module_path = repo_root / "cluster_ui" / "setup_pi.py"
    spec = importlib.util.spec_from_file_location("cluster_ui_setup_pi", module_path)
    assert spec is not None
    assert spec.loader is not None

    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_build_cluster_url_uses_expected_query_parameters():
    setup_pi = _load_setup_pi_module()

    url = setup_pi._build_cluster_url("192.168.1.10", 9000, 8081)

    assert url == "http://127.0.0.1:8081/index.html?host=192.168.1.10&port=9000"


def test_build_cluster_url_supports_mirrored_layout():
    setup_pi = _load_setup_pi_module()

    url = setup_pi._build_cluster_url("192.168.1.10", 9000, 8081, layout="mirrored")

    assert url == "http://127.0.0.1:8081/index_mirrored.html?host=192.168.1.10&port=9000"


def test_parser_keeps_browser_open_by_default():
    setup_pi = _load_setup_pi_module()

    args = setup_pi._build_parser().parse_args(["--win-ip", "192.168.1.10"])

    assert args.win_ip == "192.168.1.10"
    assert args.ws_port == 8765
    assert args.http_port == 8080
    assert args.layout == "standard"
    assert args.open_browser is True


def test_parser_supports_no_open_flag():
    setup_pi = _load_setup_pi_module()

    args = setup_pi._build_parser().parse_args(["--win-ip", "192.168.1.10", "--no-open"])

    assert args.open_browser is False


def test_parser_supports_serve_only_flag():
    setup_pi = _load_setup_pi_module()

    assert setup_pi._build_parser().parse_args([]).serve_only is False
    assert setup_pi._build_parser().parse_args(["--serve-only"]).serve_only is True


def test_background_server_is_this_script_in_serve_only_mode(tmp_path):
    setup_pi = _load_setup_pi_module()

    command = setup_pi._http_server_command(tmp_path, 8081)

    assert command == [sys.executable, str(tmp_path / "setup_pi.py"), "--serve-only", "--http-port", "8081"]


def test_previous_servers_are_recognised_in_old_and_new_form(tmp_path):
    setup_pi = _load_setup_pi_module()
    script_dir = tmp_path / "cluster_ui"
    new_style = " ".join(setup_pi._http_server_command(script_dir, 8080))
    old_style = f"python3 -m http.server 8080 --bind 127.0.0.1 --directory {script_dir}"

    assert setup_pi._is_cluster_http_server(new_style, script_dir)
    assert setup_pi._is_cluster_http_server(old_style, script_dir)
    assert not setup_pi._is_cluster_http_server(old_style, tmp_path / "other")
    assert not setup_pi._is_cluster_http_server(f"nginx -p {script_dir}", script_dir)


def test_serve_only_runs_the_server_without_setup_steps(monkeypatch):
    setup_pi = _load_setup_pi_module()
    served = []
    monkeypatch.setattr(setup_pi, "serve_directory", lambda directory, port: served.append((directory, port)))
    monkeypatch.setattr(setup_pi, "_start_http_server", _fail_if_called)
    monkeypatch.setattr(setup_pi, "_launch_browser", _fail_if_called)

    assert setup_pi.main(["--serve-only", "--http-port", "8099"]) == 0
    assert served == [(Path(setup_pi.__file__).resolve().parent, 8099)]


def test_served_files_must_be_revalidated(tmp_path):
    """A running Chromium must pick up updated js/ and css/ files on the next load."""
    setup_pi = _load_setup_pi_module()
    (tmp_path / "js").mkdir()
    (tmp_path / "js" / "app.js").write_text("window.version = 1;", encoding="utf-8")
    handler = functools.partial(setup_pi.NoCacheRequestHandler, directory=str(tmp_path))
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        connection = http.client.HTTPConnection("127.0.0.1", server.server_address[1], timeout=5)
        connection.request("GET", "/js/app.js")
        response = connection.getresponse()
        body = response.read()
        last_modified = response.getheader("Last-Modified")

        assert response.status == 200
        assert response.getheader("Cache-Control") == "no-cache"
        assert body == b"window.version = 1;"

        connection.request("GET", "/js/app.js", headers={"If-Modified-Since": last_modified})
        revalidation = connection.getresponse()
        revalidation.read()

        assert revalidation.status == 304
        assert revalidation.getheader("Cache-Control") == "no-cache"
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


def _fail_if_called(*args, **kwargs):
    raise AssertionError("serve-only mode must not run the setup steps")
