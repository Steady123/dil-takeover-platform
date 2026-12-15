"""Tests for the user-facing hints of the hardware tools."""

from __future__ import annotations

from config.hardware_config import PedalSetup
from config.run_profile.fault_injection_config import SeatRelayVibrationConfig
from tools.hardware import discover_hardware, relay_selftest


def test_discovery_hint_uses_pedal_setup_fields(capsys) -> None:
    """The printed values must go to _PEDAL_SETUPS, not to overwritten class constants."""
    discover_hardware._print_config_suggestion(
        num_axes=3,
        axis_min=[-32000, 0, 0],
        axis_max=[32000, 32000, 32000],
        num_buttons=27,
        num_hats=1,
    )
    out = capsys.readouterr().out

    assert "_PEDAL_SETUPS" in out
    for field in PedalSetup.__dataclass_fields__:
        assert f"{field}=" in out
    assert "ACCELERATOR_AXIS" not in out


def test_relay_selftest_default_port_matches_profile_default() -> None:
    args = relay_selftest._build_arg_parser().parse_args([])

    assert args.port == SeatRelayVibrationConfig().port
