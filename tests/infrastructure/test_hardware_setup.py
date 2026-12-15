"""Tests for named hardware setup selection and SDL2 pedal routing."""

import pytest

from config.hardware_config import HardwareConfig
from core.context import ControlLoopContext
from infrastructure.hardware import sdl2_wheel
from infrastructure.hardware.mock.mock_wheel import MockWheel

pytestmark = pytest.mark.hardware_adapter


def test_default_setup_is_DRIVING_SIMULATOR_HM():
    assert HardwareConfig.HARDWARE_SETUP == "DRIVING_SIMULATOR_HM"
    assert HardwareConfig.WHEEL_DEVICE_INDEX == 2
    assert HardwareConfig.PEDALS_DEVICE_INDEX == 0
    assert HardwareConfig.ACCELERATOR_AXIS == 0
    assert HardwareConfig.BRAKE_AXIS == 1
    assert HardwareConfig.PEDAL_AXIS_INVERTED is False


def test_CSL_DD_SETUP_setup_values():
    setup = HardwareConfig.resolve_pedal_setup("CSL_DD_SETUP")

    assert setup.wheel_device_index == 1
    assert setup.pedals_device_index == -1
    assert setup.accelerator_axis == 1
    assert setup.brake_axis == 4
    assert setup.pedal_axis_inverted is True


def test_unknown_setup_raises_helpful_error():
    with pytest.raises(ValueError, match="Unknown hardware setup"):
        HardwareConfig.resolve_pedal_setup("UNKNOWN")


class _FakeFFBManager:
    def __init__(self, wrapper):
        self.wrapper = wrapper

    def apply(self, ffb):
        pass

    def stop_all(self):
        pass

    def snapshot(self):
        return {}


class _FakeSDL2Wrapper:
    calls = []
    axis_values = {}

    def __init__(self, device_index: int, require_haptic: bool = True):
        self.device_index = device_index
        self.require_haptic = require_haptic
        _FakeSDL2Wrapper.calls.append((device_index, require_haptic, self))

    def poll(self):
        pass

    def set_constant_force(self, value: int) -> None:
        pass

    def read_axis(self, axis_index: int) -> int:
        return _FakeSDL2Wrapper.axis_values.get((self.device_index, axis_index), 0)

    def read_all_buttons(self, num_buttons: int) -> dict[int, bool]:
        return {}

    def read_hat(self) -> tuple[int, int]:
        return (0, 0)

    def cleanup(self):
        pass


@pytest.fixture(autouse=True)
def fake_sdl2(monkeypatch):
    _FakeSDL2Wrapper.calls = []
    _FakeSDL2Wrapper.axis_values = {}
    monkeypatch.setattr(sdl2_wheel, "SDL2Wrapper", _FakeSDL2Wrapper)
    monkeypatch.setattr(sdl2_wheel, "FFBManager", _FakeFFBManager)


def _configure_hardware(monkeypatch, *, pedals_device_index: int, accelerator_axis: int = 0) -> None:
    monkeypatch.setattr(sdl2_wheel.HardwareConfig, "WHEEL_DEVICE_INDEX", 2)
    monkeypatch.setattr(sdl2_wheel.HardwareConfig, "PEDALS_DEVICE_INDEX", pedals_device_index)
    monkeypatch.setattr(sdl2_wheel.HardwareConfig, "ACCELERATOR_AXIS", accelerator_axis)
    monkeypatch.setattr(sdl2_wheel.HardwareConfig, "BRAKE_AXIS", 1)
    monkeypatch.setattr(sdl2_wheel.HardwareConfig, "CLUTCH_AXIS", -1)
    monkeypatch.setattr(sdl2_wheel.HardwareConfig, "PEDAL_AXIS_INVERTED", False)


def test_separate_pedals_open_second_input_only_device(monkeypatch):
    _configure_hardware(monkeypatch, pedals_device_index=0)

    wheel = sdl2_wheel.SDL2Wheel()

    assert [(device, haptic) for device, haptic, _wrapper in _FakeSDL2Wrapper.calls] == [
        (2, True),
        (0, False),
    ]
    assert wheel._pedals_source is _FakeSDL2Wrapper.calls[1][2]


def test_single_device_setup_reuses_wheel_for_pedals(monkeypatch):
    _configure_hardware(monkeypatch, pedals_device_index=-1)

    wheel = sdl2_wheel.SDL2Wheel()

    assert [(device, haptic) for device, haptic, _wrapper in _FakeSDL2Wrapper.calls] == [(2, True)]
    assert wheel._pedals_source is wheel.wrapper


def test_pedal_startup_gate_waits_for_first_non_zero_axis(monkeypatch):
    _configure_hardware(monkeypatch, pedals_device_index=0, accelerator_axis=0)
    wheel = sdl2_wheel.SDL2Wheel()
    pedals_wrapper = wheel._pedals_source

    assert wheel._read_pedal(pedals_wrapper, wheel._accel_reader) == 0.0

    _FakeSDL2Wrapper.axis_values[(pedals_wrapper.device_index, 0)] = 32767

    assert wheel._read_pedal(pedals_wrapper, wheel._accel_reader) == pytest.approx(1.0)


def _steering_key() -> tuple[int, int]:
    return (HardwareConfig.WHEEL_DEVICE_INDEX, HardwareConfig.STEERING_AXIS)


def test_steering_reading_unconfirmed_while_axis_reads_zero(monkeypatch):
    _configure_hardware(monkeypatch, pedals_device_index=0)
    wheel = sdl2_wheel.SDL2Wheel()

    wheel.update_context(ControlLoopContext())

    assert wheel.steering_reading_confirmed is False


def test_steering_reading_confirmed_after_non_zero_value(monkeypatch):
    _configure_hardware(monkeypatch, pedals_device_index=0)
    wheel = sdl2_wheel.SDL2Wheel()

    _FakeSDL2Wrapper.axis_values[_steering_key()] = 1200
    wheel.update_context(ControlLoopContext())
    assert wheel.steering_reading_confirmed is True

    _FakeSDL2Wrapper.axis_values[_steering_key()] = 0
    wheel.update_context(ControlLoopContext())
    assert wheel.steering_reading_confirmed is True


def test_wake_up_read_confirms_steering(monkeypatch):
    _configure_hardware(monkeypatch, pedals_device_index=0)
    monkeypatch.setattr(sdl2_wheel.time, "sleep", lambda _s: None)
    wheel = sdl2_wheel.SDL2Wheel()
    _FakeSDL2Wrapper.axis_values[_steering_key()] = -800

    wheel.wake_up_sensors()

    assert wheel.steering_reading_confirmed is True


def test_mock_wheel_reading_is_always_confirmed():
    assert MockWheel().steering_reading_confirmed is True
