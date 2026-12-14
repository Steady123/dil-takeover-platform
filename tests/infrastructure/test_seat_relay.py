"""Tests for seat relay vibration: config, driver bitmask, controller timing."""

from __future__ import annotations

import builtins
from unittest.mock import MagicMock, patch

import pytest

from config.run_profile.fault_injection_config import SeatRelayVibrationConfig
from core.enums import SystemState
from infrastructure.hardware.seat_relay import (
    ALL_OFF_BYTE,
    SeatRelay,
    SeatRelayError,
    build_command_mask,
)
from infrastructure.hardware.seat_relay_controller import SeatRelayController

# ─── Config defaults ──────────────────────────────────────────────────────

class TestSeatRelayVibrationConfig:
    """Config dataclass sanity checks."""

    def test_defaults(self):
        cfg = SeatRelayVibrationConfig()
        assert cfg.enabled is False
        assert cfg.port == "COM3"
        assert cfg.baudrate == 9600
        assert cfg.timeout_s == 2.0
        assert cfg.channels == [1, 2]
        assert cfg.pulse_duration_s == 3.0
        assert cfg.alert_delay_s == 0.0

    def test_custom_channels(self):
        cfg = SeatRelayVibrationConfig(channels=[1, 2])
        assert cfg.channels == [1, 2]


# ─── Bitmask calculation ──────────────────────────────────────────────────

class TestSeatRelayBitmask:
    """Verify _build_on_mask produces correct active-low bitmask."""

    def _make_relay(self, channels: list[int]) -> SeatRelay:
        cfg = SeatRelayVibrationConfig(channels=channels)
        relay = SeatRelay(cfg)
        return relay

    def test_channel_1_only(self):
        relay = self._make_relay([1])
        # K1 ON = bit0 low → 0b1111_1110 = 0xFE
        assert relay._build_on_mask() == 0xFE

    def test_channel_2_only(self):
        relay = self._make_relay([2])
        # K2 ON = bit1 low → 0b1111_1101 = 0xFD
        assert relay._build_on_mask() == 0xFD

    def test_channels_1_and_2(self):
        relay = self._make_relay([1, 2])
        # Both ON → 0b1111_1100 = 0xFC
        assert relay._build_on_mask() == 0xFC

    def test_all_four_channels(self):
        relay = self._make_relay([1, 2, 3, 4])
        # All ON → 0b1111_0000 = 0xF0
        assert relay._build_on_mask() == 0xF0

    def test_channel_3_only(self):
        relay = self._make_relay([3])
        # K3 ON = bit2 low → 0b1111_1011 = 0xFB
        assert relay._build_on_mask() == 0xFB

    def test_build_command_mask_matches_selftest_protocol(self):
        # Shared helper used by both the driver and tools/hardware/relay_selftest.py.
        assert build_command_mask([]) == ALL_OFF_BYTE
        assert build_command_mask([1]) == 0xFE
        assert build_command_mask([2]) == 0xFD
        assert build_command_mask([1, 2]) == 0xFC
        assert build_command_mask([1, 2, 3, 4]) == 0xF0

    def test_build_command_mask_rejects_out_of_range_channel(self):
        with pytest.raises(SeatRelayError, match="out of range"):
            build_command_mask([5])

    def test_set_channels_writes_active_low_mask(self):
        relay = self._make_relay([1, 2])
        relay._ser = MagicMock()
        relay.set_channels([1, 2])
        relay._ser.write.assert_called_once_with(bytes([0xFC]))

    def test_channels_on_writes_configured_mask(self):
        relay = self._make_relay([1, 2])
        relay._ser = MagicMock()
        relay.channels_on()
        relay._ser.write.assert_called_once_with(bytes([0xFC]))

    def test_connect_raises_actionable_error_when_pyserial_missing(self):
        relay = self._make_relay([1])
        real_import = builtins.__import__

        def _import(name, *args, **kwargs):
            if name == "serial":
                raise ModuleNotFoundError("No module named 'serial'")
            return real_import(name, *args, **kwargs)

        with (
            patch("builtins.__import__", side_effect=_import),
            pytest.raises(SeatRelayError, match="pyserial is not installed"),
        ):
            relay.connect()


# ─── Controller state machine ────────────────────────────────────────────

class TestSeatRelayController:
    """Test the one-shot latched delayed-pulse state machine."""

    def _make_controller(
        self,
        *,
        enabled: bool = True,
        alert_delay_s: float = 0.5,
        pulse_duration_s: float = 1.0,
        channels: list[int] | None = None,
    ) -> SeatRelayController:
        cfg = SeatRelayVibrationConfig(
            enabled=enabled,
            alert_delay_s=alert_delay_s,
            pulse_duration_s=pulse_duration_s,
            channels=channels or [1],
        )
        ctrl = SeatRelayController(cfg)
        # Inject a mock relay to avoid real serial access.
        ctrl._relay = MagicMock()
        return ctrl

    @staticmethod
    def _step(
        ctrl: SeatRelayController,
        *,
        fault_active: bool,
        dt: float,
        state: SystemState = SystemState.AUTOMATED_DRIVING,
    ) -> None:
        ctrl.update(fault_active=fault_active, dt=dt, system_state=state)

    def test_disabled_does_nothing(self):
        ctrl = self._make_controller(enabled=False)
        self._step(ctrl, fault_active=True, dt=0.01)
        assert not ctrl.is_pulsing

    def test_no_trigger_without_fault(self):
        ctrl = self._make_controller()
        for _ in range(100):
            self._step(ctrl, fault_active=False, dt=0.01)
        assert not ctrl.is_pulsing

    def test_delay_then_pulse_then_off(self):
        ctrl = self._make_controller(alert_delay_s=0.05, pulse_duration_s=0.1)

        # Rising edge: start delay.
        self._step(ctrl, fault_active=True, dt=0.02)
        assert not ctrl.is_pulsing

        # Second call: timer = 0.04, still < 0.05.
        self._step(ctrl, fault_active=True, dt=0.02)
        assert not ctrl.is_pulsing

        # Third call: timer = 0.06 >= 0.05 → relay ON.
        self._step(ctrl, fault_active=True, dt=0.02)
        assert ctrl.is_pulsing
        ctrl._relay.channels_on.assert_called_once()

        # Accumulate pulse: 4 more calls = 0.08 total pulse timer, still < 0.1.
        for _ in range(4):
            self._step(ctrl, fault_active=True, dt=0.02)
        assert ctrl.is_pulsing

        # Cross pulse duration: timer = 0.10 → relay OFF.
        self._step(ctrl, fault_active=True, dt=0.02)
        assert not ctrl.is_pulsing
        ctrl._relay.all_off.assert_called_once()

    def test_pulse_completes_when_fault_clears_during_delay(self):
        # DRIVER_OVERRIDE/MANUAL_DRIVING drop fault_active; the pulse must
        # still fire after the alert delay.
        ctrl = self._make_controller(alert_delay_s=0.05, pulse_duration_s=0.1)

        self._step(ctrl, fault_active=True, dt=0.02)
        assert not ctrl.is_pulsing

        # Fault clears (e.g. takeover → DRIVER_OVERRIDE) during the delay.
        self._step(ctrl, fault_active=False, dt=0.02, state=SystemState.DRIVER_OVERRIDE)
        assert not ctrl.is_pulsing

        # Delay elapses → relay ON even though the fault flag is down.
        self._step(ctrl, fault_active=False, dt=0.02, state=SystemState.MANUAL_DRIVING)
        assert ctrl.is_pulsing
        ctrl._relay.channels_on.assert_called_once()

    def test_pulse_completes_when_fault_clears_while_on(self):
        ctrl = self._make_controller(alert_delay_s=0.0, pulse_duration_s=0.1)

        self._step(ctrl, fault_active=True, dt=0.01)
        assert ctrl.is_pulsing

        # Fault clears while pulsing: pulse keeps running for its duration.
        for _ in range(8):
            self._step(ctrl, fault_active=False, dt=0.01, state=SystemState.DRIVER_OVERRIDE)
        assert ctrl.is_pulsing
        ctrl._relay.all_off.assert_not_called()

        # Pulse duration reached → OFF.
        for _ in range(3):
            self._step(ctrl, fault_active=False, dt=0.01, state=SystemState.MANUAL_DRIVING)
        assert not ctrl.is_pulsing
        ctrl._relay.all_off.assert_called_once()

    def test_no_retrigger_during_same_fault_window(self):
        ctrl = self._make_controller(alert_delay_s=0.0, pulse_duration_s=0.05)

        # First trigger.
        self._step(ctrl, fault_active=True, dt=0.01)
        assert ctrl.is_pulsing

        # Finish pulse.
        for _ in range(5):
            self._step(ctrl, fault_active=True, dt=0.01)
        assert not ctrl.is_pulsing

        # Still faulting: should NOT retrigger.
        ctrl._relay.reset_mock()
        for _ in range(50):
            self._step(ctrl, fault_active=True, dt=0.01)
        ctrl._relay.channels_on.assert_not_called()

    def test_no_retrigger_within_same_run_after_pulse_done(self):
        ctrl = self._make_controller(alert_delay_s=0.0, pulse_duration_s=0.05)

        # First trigger + finish.
        self._step(ctrl, fault_active=True, dt=0.01)
        for _ in range(5):
            self._step(ctrl, fault_active=True, dt=0.01)
        assert not ctrl.is_pulsing

        # Fault clears and re-activates within the same run: no retrigger.
        self._step(ctrl, fault_active=False, dt=0.01)
        ctrl._relay.reset_mock()
        self._step(ctrl, fault_active=True, dt=0.01)
        assert not ctrl.is_pulsing
        ctrl._relay.channels_on.assert_not_called()

    @pytest.mark.parametrize("boundary_state", [SystemState.INIT, SystemState.IDLE])
    def test_init_idle_aborts_pulse_and_rearms(self, boundary_state):
        ctrl = self._make_controller(alert_delay_s=0.0, pulse_duration_s=1.0)

        self._step(ctrl, fault_active=True, dt=0.01)
        assert ctrl.is_pulsing

        # Run-segment boundary: relays OFF, controller re-armed.
        self._step(ctrl, fault_active=False, dt=0.01, state=boundary_state)
        assert not ctrl.is_pulsing
        ctrl._relay.all_off.assert_called_once()

        # New rising edge in the next run triggers a fresh pulse.
        ctrl._relay.reset_mock()
        self._step(ctrl, fault_active=True, dt=0.01)
        assert ctrl.is_pulsing
        ctrl._relay.channels_on.assert_called_once()

    @pytest.mark.parametrize("boundary_state", [SystemState.INIT, SystemState.IDLE])
    def test_init_idle_during_delay_aborts_and_rearms(self, boundary_state):
        ctrl = self._make_controller(alert_delay_s=1.0, pulse_duration_s=1.0)

        # Rising edge: WAITING phase, relay not yet ON.
        self._step(ctrl, fault_active=True, dt=0.01)
        assert not ctrl.is_pulsing

        # Run-segment boundary during the alert delay: abort + re-arm.
        self._step(ctrl, fault_active=False, dt=0.01, state=boundary_state)
        assert not ctrl.is_pulsing
        ctrl._relay.channels_on.assert_not_called()

        # New rising edge in the next run starts a fresh delay/pulse.
        ctrl._relay.reset_mock()
        self._step(ctrl, fault_active=True, dt=0.01)
        for _ in range(110):
            self._step(ctrl, fault_active=True, dt=0.01)
        assert ctrl.is_pulsing
        ctrl._relay.channels_on.assert_called_once()

    def test_fault_state_aborts_pulse_without_rearm(self):
        ctrl = self._make_controller(alert_delay_s=0.0, pulse_duration_s=1.0)

        self._step(ctrl, fault_active=True, dt=0.01)
        assert ctrl.is_pulsing

        # System FAULT: relays OFF, stays off for the rest of the run.
        self._step(ctrl, fault_active=True, dt=0.01, state=SystemState.FAULT)
        assert not ctrl.is_pulsing
        ctrl._relay.all_off.assert_called_once()

        # Rising edge in the same run: no retrigger.
        ctrl._relay.reset_mock()
        self._step(ctrl, fault_active=False, dt=0.01)
        self._step(ctrl, fault_active=True, dt=0.01)
        assert not ctrl.is_pulsing
        ctrl._relay.channels_on.assert_not_called()

    def test_retrigger_after_run_boundary(self):
        ctrl = self._make_controller(alert_delay_s=0.0, pulse_duration_s=0.05)

        # First trigger + finish.
        self._step(ctrl, fault_active=True, dt=0.01)
        for _ in range(5):
            self._step(ctrl, fault_active=True, dt=0.01)
        assert not ctrl.is_pulsing

        # Run-segment boundary (IDLE) re-arms the controller.
        self._step(ctrl, fault_active=False, dt=0.01, state=SystemState.IDLE)

        # Fault activates again in the new run → retrigger.
        ctrl._relay.reset_mock()
        self._step(ctrl, fault_active=True, dt=0.01)
        assert ctrl.is_pulsing
        ctrl._relay.channels_on.assert_called_once()

    def test_reset_turns_off_relay_if_pulsing(self):
        ctrl = self._make_controller(alert_delay_s=0.0, pulse_duration_s=1.0)
        self._step(ctrl, fault_active=True, dt=0.01)
        assert ctrl.is_pulsing

        ctrl.reset()
        ctrl._relay.all_off.assert_called_once()
        assert not ctrl.is_pulsing

    def test_connect_creates_serial(self):
        cfg = SeatRelayVibrationConfig(enabled=True)
        ctrl = SeatRelayController(cfg)
        with (
            patch.dict("sys.modules", {"serial": MagicMock()}),
            patch("infrastructure.hardware.seat_relay.time.sleep", return_value=None),
        ):
            import sys

            mock_serial = sys.modules["serial"]
            mock_port = MagicMock()
            mock_serial.Serial.return_value = mock_port
            ctrl.connect()
        mock_serial.Serial.assert_called_once()
        # No handshake bytes; only the all-off command is written.
        mock_port.write.assert_called_once_with(bytes([0xFF]))


# ─── Validation ───────────────────────────────────────────────────────────

class TestSeatRelayValidation:
    """Profile validation catches bad relay config."""

    def test_channel_out_of_range(self):
        from application.profile_validation import _validate_seat_relay_vibration

        cfg = MagicMock()
        cfg.seat_relay_vibration = SeatRelayVibrationConfig(enabled=True, channels=[5])
        with pytest.raises(ValueError, match="not in range"):
            _validate_seat_relay_vibration(cfg)

    def test_empty_channels(self):
        from application.profile_validation import _validate_seat_relay_vibration

        cfg = MagicMock()
        cfg.seat_relay_vibration = SeatRelayVibrationConfig(enabled=True, channels=[])
        with pytest.raises(ValueError, match="at least one channel"):
            _validate_seat_relay_vibration(cfg)

    def test_negative_pulse_duration(self):
        from application.profile_validation import _validate_seat_relay_vibration

        cfg = MagicMock()
        cfg.seat_relay_vibration = SeatRelayVibrationConfig(
            enabled=True, pulse_duration_s=-1.0
        )
        with pytest.raises(ValueError, match="pulse_duration_s must be positive"):
            _validate_seat_relay_vibration(cfg)

    def test_valid_config_passes(self):
        from application.profile_validation import _validate_seat_relay_vibration

        cfg = MagicMock()
        cfg.seat_relay_vibration = SeatRelayVibrationConfig(
            enabled=True, channels=[1, 2], pulse_duration_s=0.5
        )
        _validate_seat_relay_vibration(cfg)  # Should not raise.
