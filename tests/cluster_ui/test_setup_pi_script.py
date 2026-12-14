"""Tests for the Raspberry Pi cluster setup helper."""

from __future__ import annotations

import importlib.util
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
