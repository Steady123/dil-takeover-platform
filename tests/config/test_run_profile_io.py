"""Tests for JSON run-profile loading and dumping."""

from __future__ import annotations

import json
from dataclasses import fields
from pathlib import Path

import pytest

from config.run_profile import (
    PROFILE_SCHEMA_VERSION,
    HardwareSetupConfig,
    RunProfile,
    SimulatorBackend,
    StartupCenteringConfig,
    SteeringFaultInjectionConfig,
    SteeringFaultInjectionMode,
    SteeringTargetMode,
    TakeoverVibrationConfig,
    WheelBackend,
    dumps_profile,
    load_profile,
    profile_from_mapping,
)
from config.run_profile.profile_io import profile_to_dict
from core.enums import SystemState


def test_profile_from_mapping_overlays_nested_values() -> None:
    data = {
        "wheel": "SDL2",
        "simulator": "MOCK",
        "hardware": {"setup": "CSL_DD_SETUP"},
        "orchestrator": {
            "target_mode": "MINOR_MOVEMENT",
            "target_angle_limit_deg": 8.5,
            "post_init_state": "MANUAL_DRIVING",
        },
        "algorithms": {
            "auto_control": {
                "strategy": "PID_CONTROLLER",
                "pid": {"Kp": 321.0, "conditional_integration_enabled": False},
            }
        },
        "simulators": {
            "mock": {"maneuver": "SINE", "amplitude_deg": 12},
        },
    }

    profile = profile_from_mapping(data)

    assert profile.wheel is WheelBackend.SDL2
    assert profile.simulator is SimulatorBackend.MOCK
    assert profile.hardware == HardwareSetupConfig.CSL_DD_SETUP
    assert profile.pid.Kp == 321.0
    assert profile.pid.conditional_integration_enabled is False
    assert profile.mock_sim.maneuver.value == "SINE"
    assert profile.mock_sim.amplitude_deg == 12.0
    assert profile.orchestrator.target_mode is SteeringTargetMode.MINOR_MOVEMENT
    assert profile.orchestrator.target_angle_limit_deg == 8.5
    assert profile.orchestrator.post_init_state is SystemState.MANUAL_DRIVING


def test_profile_from_mapping_loads_steering_fault_injection() -> None:
    profile = profile_from_mapping(
        {
            "fault_injection": {
                "steering": {
                    "enabled": True,
                    "mode": "DRIVER_OVERRIDE",
                    "trigger_distance_m": 120.0,
                    "target_delta_deg": 45.0,
                    "ramp_time_s": 1.5,
                    "max_abs_delta_deg": 90.0,
                }
            }
        }
    )

    assert profile.fault_injection.steering.enabled is True
    assert profile.fault_injection.steering.mode is SteeringFaultInjectionMode.DRIVER_OVERRIDE
    assert profile.fault_injection.steering.trigger_distance_m == pytest.approx(120.0)
    assert profile.fault_injection.steering.target_delta_deg == pytest.approx(45.0)
    assert profile.fault_injection.steering.ramp_time_s == pytest.approx(1.5)


def test_profile_from_mapping_loads_warning_triangle_params() -> None:
    profile = profile_from_mapping(
        {
            "fault_injection": {
                "steering": {
                    "warning_triangle_enabled": True,
                    "warn_delay_s": 0.5,
                    "warning_triangle_max_duration_s": 3.0,
                }
            }
        }
    )

    assert profile.fault_injection.steering.warning_triangle_enabled is True
    assert profile.fault_injection.steering.warn_delay_s == pytest.approx(0.5)
    assert profile.fault_injection.steering.warning_triangle_max_duration_s == pytest.approx(3.0)


def test_profile_roundtrip_preserves_warning_triangle_params() -> None:
    profile = profile_from_mapping(
        {
            "fault_injection": {
                "steering": {
                    "warning_triangle_enabled": True,
                    "warn_delay_s": 0.5,
                    "warning_triangle_max_duration_s": 1.0,
                }
            }
        }
    )
    text = dumps_profile(profile)
    data = json.loads(text)
    steering = data["fault_injection"]["steering"]
    assert steering["warning_triangle_enabled"] is True
    assert steering["warn_delay_s"] == pytest.approx(0.5)
    assert steering["warning_triangle_max_duration_s"] == pytest.approx(1.0)


def test_profile_from_mapping_loads_takeover_vibration() -> None:
    profile = profile_from_mapping(
        {
            "transitions": {
                "takeover_vibration": {
                    "enabled": False,
                    "duration_ms": 500,
                    "frequency_hz": 15.0,
                    "amplitude": 6000,
                }
            }
        }
    )

    assert profile.takeover_vibration.enabled is False
    assert profile.takeover_vibration.duration_ms == 500
    assert profile.takeover_vibration.frequency_hz == pytest.approx(15.0)
    assert profile.takeover_vibration.amplitude == 6000


def test_profile_from_mapping_loads_re_engage_safeguards() -> None:
    profile = profile_from_mapping(
        {
            "transitions": {
                "blending": {"re_engage_setpoint_max_slew_deg_s": 30.0},
                "re_engage": {"release_check_cycles": 0},
            }
        }
    )

    assert profile.blending.re_engage_setpoint_max_slew_deg_s == pytest.approx(30.0)
    assert profile.re_engage.release_check_cycles == 0


def test_profiles_without_re_engage_safeguards_get_enabled_defaults() -> None:
    """Older profiles (e.g. the study profiles) lack the fields and get the safe defaults."""
    profile = profile_from_mapping({"transitions": {"re_engage": {"grace_cycles": 100}}})

    assert profile.blending.re_engage_setpoint_max_slew_deg_s == pytest.approx(60.0)
    assert profile.re_engage.release_check_cycles == 20


def test_load_profile_from_json_file(tmp_path: Path) -> None:
    path = tmp_path / "profile.json"
    path.write_text(json.dumps({"telemetry": {"file": "runs/manual.csv"}}), encoding="utf-8")

    profile = load_profile(path)

    assert profile.telemetry_file == "runs/manual.csv"


def test_profile_loader_rejects_unknown_field() -> None:
    with pytest.raises(ValueError, match="unknown field 'unknown'"):
        profile_from_mapping({"unknown": 1})


def test_profile_loader_rejects_bad_enum_value() -> None:
    with pytest.raises(ValueError, match="unknown WheelBackend 'USB'"):
        profile_from_mapping({"wheel": "USB"})


def test_dumps_profile_round_trips_default_profile() -> None:
    data = json.loads(dumps_profile(RunProfile()))

    assert data["wheel"] == "MOCK"
    assert data["simulator"] == "MOCK"
    assert data["hardware"]["setup"] == "DRIVING_SIMULATOR_HM"
    assert data["simulators"]["mock"]["maneuver"] == "LANE_CHANGE"
    assert data["orchestrator"]["post_init_state"] == "AUTOMATED_DRIVING"
    assert data["transitions"]["takeover_vibration"]["duration_ms"] == 700
    assert data["fault_injection"]["steering"]["enabled"] is False
    assert data["fault_injection"]["steering"]["warn_delay_s"] == 0.0
    assert data["audio_cues"]["enabled"] is False


def test_dumps_profile_uses_readable_top_level_order() -> None:
    data = json.loads(dumps_profile(RunProfile()))

    assert list(data)[:4] == ["schema_version", "wheel", "simulator", "hardware"]


def test_grouped_layout_covers_all_run_profile_fields() -> None:
    represented_fields = {
        "wheel",
        "simulator",
        "hardware",
        "startup_centering",
        "steering_model",
        "takeover_strategy",
        "auto_control_strategy",
        "pid",
        "takeover",
        "scheduled_steering_feel",
        "blending",
        "re_engage",
        "dwell",
        "takeover_vibration",
        "manual_writes",
        "orchestrator",
        "carmaker_adapter",
        "mock_sim",
        "fault_injection",
        "audio_cues",
        "watchdog",
        "telemetry_file",
        "display_mode",
        "cluster_host",
        "cluster_port",
    }

    run_profile_fields = {field.name for field in fields(RunProfile)}
    missing_from_layout = run_profile_fields - represented_fields
    stale_layout_fields = represented_fields - run_profile_fields

    assert not missing_from_layout, f"missing layout coverage: {sorted(missing_from_layout)}"
    assert not stale_layout_fields, f"stale layout fields: {sorted(stale_layout_fields)}"


def test_steering_fault_config_is_reexported() -> None:
    assert SteeringFaultInjectionConfig().max_abs_delta_deg == 90.0
    assert SteeringFaultInjectionMode.DRIVER_OVERRIDE.value == "DRIVER_OVERRIDE"


def test_takeover_vibration_config_is_reexported() -> None:
    assert TakeoverVibrationConfig().frequency_hz == pytest.approx(12.0)


# =================================================================
# Schema versioning & stored-profile drift detection
# =================================================================

_REPO_ROOT = Path(__file__).resolve().parents[2]


@pytest.mark.parametrize("path", sorted((_REPO_ROOT / "studies" / "Kubacki").rglob("*.json")))
def test_kubacki_study_profiles_configure_warning_delay(path: Path) -> None:
    profile = load_profile(path)
    assert profile.fault_injection.steering.warn_delay_s == pytest.approx(0.5)


def test_dumps_profile_includes_schema_version() -> None:
    data = json.loads(dumps_profile(RunProfile()))
    assert data["schema_version"] == PROFILE_SCHEMA_VERSION


def test_loader_accepts_profiles_without_schema_version() -> None:
    profile = profile_from_mapping({"wheel": "SDL2"})
    assert profile.wheel is WheelBackend.SDL2


def test_loader_rejects_newer_schema_version() -> None:
    with pytest.raises(ValueError, match="newer than the supported version"):
        profile_from_mapping({"schema_version": PROFILE_SCHEMA_VERSION + 1})


def test_loader_rejects_non_int_schema_version() -> None:
    with pytest.raises(ValueError, match="schema_version: expected int"):
        profile_from_mapping({"schema_version": "1"})


def test_profile_round_trips_to_identical_profile() -> None:
    """Dump -> parse must reproduce the exact default profile (drift guard)."""
    profile = RunProfile()
    round_tripped = profile_from_mapping(json.loads(dumps_profile(profile)))
    assert round_tripped == profile


def test_repository_default_profile_loads_without_drift() -> None:
    """examples/profiles/default_mock_profile.json must stay loadable."""
    profile = load_profile(_REPO_ROOT / "examples" / "profiles" / "default_mock_profile.json")
    assert json.loads(dumps_profile(profile))["schema_version"] == PROFILE_SCHEMA_VERSION


def test_repository_hm_profile_loads_without_drift() -> None:
    """examples/profiles/driving_simulator_hm_carmaker_profile.json must stay loadable."""
    profile = load_profile(
        _REPO_ROOT / "examples" / "profiles" / "driving_simulator_hm_carmaker_profile.json"
    )
    assert profile.wheel is WheelBackend.SDL2


def test_fault_relay_quick_test_profile_uses_real_relay_and_audio() -> None:
    """Fault relay quick-test profile must keep real relay and opt into audio."""
    profile = load_profile(
        _REPO_ROOT / "examples" / "fault_injection" / "steering_fault_relay_quick_test.json"
    )

    assert profile.fault_injection.steering.seat_relay_vibration.enabled is True
    assert profile.audio_cues.enabled is True


def test_profile_from_mapping_loads_audio_cues() -> None:
    profile = profile_from_mapping(
        {
            "audio_cues": {
                "enabled": True,
                "indicator_period_s": 0.4,
                "indicator": {
                    "file_path": "C:/tmp/indicator.mp3",
                    "volume": 0.7,
                },
                "fault_warning": {
                    "file_path": "C:/tmp/fault.mp3",
                    "cooldown_s": 1.5,
                },
            }
        }
    )

    assert profile.audio_cues.enabled is True
    assert profile.audio_cues.indicator_period_s == pytest.approx(0.4)
    assert profile.audio_cues.indicator.file_path == "C:/tmp/indicator.mp3"
    assert profile.audio_cues.indicator.volume == pytest.approx(0.7)
    assert profile.audio_cues.fault_warning.file_path == "C:/tmp/fault.mp3"
    assert profile.audio_cues.fault_warning.cooldown_s == pytest.approx(1.5)


def test_startup_centering_round_trip() -> None:
    profile = profile_from_mapping(
        {"hardware": {"startup_centering": {"enabled": False, "max_rate_deg_s": 5.0}}}
    )

    assert isinstance(profile.startup_centering, StartupCenteringConfig)
    assert profile.startup_centering.enabled is False
    assert profile.startup_centering.max_rate_deg_s == 5.0
    assert profile_to_dict(RunProfile())["hardware"]["startup_centering"]["tolerance_deg"] == 5.0


def test_startup_centering_defaults_match_design() -> None:
    cfg = StartupCenteringConfig()

    assert (cfg.enabled, cfg.target_deg, cfg.tolerance_deg, cfg.max_rate_deg_s) == (True, 0.0, 5.0, 10.0)
    assert (cfg.max_torque, cfg.max_tracking_error_deg, cfg.max_tracking_error_s) == (4000.0, 15.0, 2.0)
    assert (cfg.settle_velocity_deg_s, cfg.settle_time_s, cfg.settle_timeout_s) == (5.0, 0.3, 5.0)


@pytest.mark.parametrize("encoding", ["utf-8", "utf-8-sig", "utf-16"])
def test_load_profile_accepts_windows_text_encodings(tmp_path, encoding):
    """PowerShell and Windows editors save JSON with a BOM or as UTF-16."""
    path = tmp_path / "profile.json"
    path.write_text(json.dumps({"telemetry": {"file": "runs/manual.csv"}}), encoding=encoding)

    assert load_profile(path).telemetry_file == "runs/manual.csv"
