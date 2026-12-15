"""Tests for the runtime CLI entry point."""

from __future__ import annotations

import json
import tomllib
from pathlib import Path
from types import SimpleNamespace

import pytest

import main as main_module


def test_main_loads_profile_file(monkeypatch, tmp_path: Path) -> None:
    profile_path = tmp_path / "profile.json"
    profile_path.write_text(json.dumps({"wheel": "SDL2"}), encoding="utf-8")
    captured = {}

    def fake_build(profile, **kwargs):
        captured["profile"] = profile
        return SimpleNamespace()

    class FakeControlLoop:
        def __init__(self, components):
            self.components = components

        def run(self):
            captured["ran"] = True
            return True

    monkeypatch.setattr(main_module, "build_app", fake_build)
    monkeypatch.setattr(main_module, "ControlLoop", FakeControlLoop)

    exit_code = main_module.main(["--profile", str(profile_path)])

    assert exit_code == 0
    assert captured["profile"].wheel.value == "SDL2"
    assert captured["ran"] is True


def test_main_dump_default_profile_exits_without_build(monkeypatch, capsys) -> None:
    def fail_build(profile):
        raise AssertionError("build_app should not run")

    monkeypatch.setattr(main_module, "build_app", fail_build)

    exit_code = main_module.main(["--dump-default-profile"])

    assert exit_code == 0
    data = json.loads(capsys.readouterr().out)
    assert data["wheel"] == "MOCK"


def test_packaged_console_script_can_import_main_module() -> None:
    pyproject_path = Path(__file__).parents[2] / "pyproject.toml"

    config = tomllib.loads(pyproject_path.read_text(encoding="utf-8"))

    assert config["project"]["scripts"]["dil-takeover-platform"] == "main:main"
    assert "main" in config["tool"]["setuptools"]["py-modules"]


def test_no_wheel_centering_flag_disables_centering(monkeypatch) -> None:
    captured = {}

    def fake_build(profile, **kwargs):
        captured["profile"] = profile
        return SimpleNamespace()

    class FakeControlLoop:
        def __init__(self, components):
            self.components = components

        def run(self):
            return True

    monkeypatch.setattr(main_module, "build_app", fake_build)
    monkeypatch.setattr(main_module, "ControlLoop", FakeControlLoop)

    assert main_module.main(["--no-wheel-centering"]) == 0
    assert captured["profile"].startup_centering.enabled is False


def test_centering_stays_enabled_without_flag(monkeypatch) -> None:
    captured = {}

    def fake_build(profile, **kwargs):
        captured["profile"] = profile
        return SimpleNamespace()

    class FakeControlLoop:
        def __init__(self, components):
            self.components = components

        def run(self):
            return True

    monkeypatch.setattr(main_module, "build_app", fake_build)
    monkeypatch.setattr(main_module, "ControlLoop", FakeControlLoop)

    assert main_module.main([]) == 0
    assert captured["profile"].startup_centering.enabled is True


@pytest.mark.parametrize(("started", "expected"), [(True, 0), (False, 1)])
def test_main_exit_code_reports_start_failure(monkeypatch, started: bool, expected: int) -> None:
    """Scripts must be able to notice that hardware or simulator did not start."""
    monkeypatch.setattr(main_module, "build_app", lambda profile, **kwargs: SimpleNamespace())
    monkeypatch.setattr(
        main_module, "ControlLoop", lambda components: SimpleNamespace(run=lambda: started)
    )

    assert main_module.main([]) == expected
