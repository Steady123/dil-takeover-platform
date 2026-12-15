"""Tests for :class:`infrastructure.telemetry.run_manager.RunManager`."""
from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path

import pytest

from config.run_profile import RunProfile, load_profile
from config.run_profile.backends import SimulatorBackend, WheelBackend
from config.system_config import SystemConfig
from infrastructure.telemetry.run_manager import RunManager
from infrastructure.telemetry.run_schema import (
    EVENTS_SCHEMA_VERSION,
    RUN_METADATA_FILE,
    RUN_METADATA_FLUSH_POLICY,
    RUN_METADATA_SCHEMA_VERSION,
    RUN_PROFILE_FILE,
    TELEMETRY_SCHEMA_VERSION,
)

_REPO_ROOT = Path(__file__).resolve().parents[2]
_STORED_PROFILES = sorted(
    [*(_REPO_ROOT / "examples").rglob("*.json"), *(_REPO_ROOT / "studies").glob("*/*warn/*.json")]
)


@pytest.fixture
def manager(tmp_path: Path) -> RunManager:
    """Return a RunManager rooted in the per-test tmp directory."""
    return RunManager(runs_root=tmp_path / "runs")


def test_create_run_dir_uses_timestamp_and_backends(manager: RunManager) -> None:
    """Run directory name encodes timestamp and selected backends."""
    profile = RunProfile(wheel=WheelBackend.SDL2, simulator=SimulatorBackend.MOCK)
    fixed = datetime(2026, 4, 23, 9, 4, 38)

    run_dir = manager.create_run_dir(profile, now=fixed)

    assert run_dir.is_dir()
    assert run_dir.name == "20260423_090438__SDL2_MOCK"


def test_create_run_dir_collision_appends_numeric_suffix(manager: RunManager) -> None:
    """Two runs in the same second produce distinct directories."""
    profile = RunProfile()
    fixed = datetime(2026, 4, 23, 9, 4, 38)

    first = manager.create_run_dir(profile, now=fixed)
    second = manager.create_run_dir(profile, now=fixed)

    assert first != second
    assert second.name.endswith("_02")


def test_profile_snapshot_is_written_and_round_trips(manager: RunManager) -> None:
    """``profile.json`` exists and contains the profile's enum values."""
    profile = RunProfile(wheel=WheelBackend.MOCK, simulator=SimulatorBackend.MOCK)
    run_dir = manager.create_run_dir(profile, now=datetime(2026, 4, 23, 9, 4, 38))

    snapshot_path = run_dir / "profile.json"
    assert snapshot_path.is_file()

    data = json.loads(snapshot_path.read_text(encoding="utf-8"))
    assert data["wheel"] == "MOCK"
    assert data["simulator"] == "MOCK"
    # Nested dataclasses are expanded, not stringified.
    assert isinstance(data["watchdog"], dict)
    assert data["watchdog"]["enabled"] is True


def test_stored_profiles_are_found() -> None:
    """Guard against an empty parametrisation after a directory move."""
    assert _STORED_PROFILES


@pytest.mark.parametrize(
    "source",
    [None, *_STORED_PROFILES],
    ids=lambda path: path.relative_to(_REPO_ROOT).as_posix() if path else "defaults",
)
def test_run_profile_can_be_loaded_again(manager: RunManager, source: Path | None) -> None:
    """``run_profile.json`` gives back exactly the profile of the run."""
    profile = load_profile(source) if source else RunProfile()

    run_dir = manager.create_run_dir(profile)

    assert load_profile(run_dir / RUN_PROFILE_FILE) == profile


def test_failed_run_profile_does_not_block_the_run_directory(
    manager: RunManager, caplog: pytest.LogCaptureFixture
) -> None:
    """Telemetry is saved afterwards, so a failed ``run_profile.json`` is only logged."""
    profile = RunProfile()
    profile.carmaker_adapter.testrun_name = Path("Maneuvers")  # type: ignore[assignment]  # not JSON

    path = manager.resolve_telemetry_path(profile)

    assert path.parent.is_dir()
    assert "Could not save run_profile.json" in caplog.text


def test_run_metadata_records_schema_versions_and_flush_policy(manager: RunManager) -> None:
    """``run_metadata.json`` documents schema versions and RAM-only flushing."""
    profile = RunProfile(wheel=WheelBackend.MOCK, simulator=SimulatorBackend.MOCK)
    run_dir = manager.create_run_dir(profile, now=datetime(2026, 4, 23, 9, 4, 38))

    metadata_path = run_dir / RUN_METADATA_FILE
    assert metadata_path.is_file()

    data = json.loads(metadata_path.read_text(encoding="utf-8"))
    assert data["run_metadata_schema_version"] == RUN_METADATA_SCHEMA_VERSION
    assert data["telemetry_schema_version"] == TELEMETRY_SCHEMA_VERSION
    assert data["events_schema_version"] == EVENTS_SCHEMA_VERSION
    assert data["created_at"] == "2026-04-23T09:04:38"
    assert data["wheel"] == "MOCK"
    assert data["simulator"] == "MOCK"
    assert data["target_loop_hz"] == SystemConfig.LOOP_HZ
    assert data["flush_policy"] == RUN_METADATA_FLUSH_POLICY
    assert data["files"] == {
        "profile": "profile.json",
        "run_profile": "run_profile.json",
        "telemetry": "telemetry.csv",
        "events": "events.csv",
    }


def test_resolve_telemetry_path_default_creates_run_dir(manager: RunManager) -> None:
    """Default telemetry filename is replaced by ``<run_dir>/telemetry.csv``."""
    profile = RunProfile()
    fixed = datetime(2026, 4, 23, 9, 4, 38)

    path = manager.resolve_telemetry_path(profile, now=fixed)

    assert path.name == "telemetry.csv"
    assert path.parent.is_dir()
    assert (path.parent / RUN_METADATA_FILE).is_file()
    assert (path.parent / "profile.json").is_file()
    assert (path.parent / RUN_PROFILE_FILE).is_file()


def test_resolve_telemetry_path_explicit_is_honoured(
    manager: RunManager, tmp_path: Path
) -> None:
    """Explicit telemetry filename bypasses the run-directory machinery."""
    explicit = tmp_path / "custom" / "my_run.csv"
    profile = RunProfile()
    profile.telemetry_file = str(explicit)

    path = manager.resolve_telemetry_path(profile)

    assert path == explicit
    assert path.parent.is_dir()
    assert not (path.parent / RUN_METADATA_FILE).exists()
    assert not (path.parent / RUN_PROFILE_FILE).exists()
    # No run directory was allocated next to the explicit path.
    assert not any(p.name.startswith("20") for p in (tmp_path / "runs").glob("*")
                   if (tmp_path / "runs").exists())
