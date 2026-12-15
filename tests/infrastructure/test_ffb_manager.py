"""Unit tests for the FFBManager.

Uses a MockWrapper instead of SDL2 - no hardware access required.
Checks dirty-flag optimisation, safety clamping and effect dispatching.
"""

import pytest

from config import HardwareConfig
from core.results import FFBCommand
from infrastructure.hardware.ffb_manager import FFBManager

pytestmark = pytest.mark.hardware_adapter

# =================================================================
# Mock SDL2Wrapper (records all calls)
# =================================================================

class RecordingWrapper:
    """Lightweight mock for SDL2Wrapper.

    Stores all method calls as (name, args) tuples.
    """

    def __init__(self):
        """Initialise an empty call list."""
        self.calls: list[tuple[str, tuple]] = []

    def set_constant_force(self, level: int) -> None:
        self.calls.append(("set_constant_force", (level,)))

    def set_damper(self, coeff: int) -> None:
        self.calls.append(("set_damper", (coeff,)))

    def set_spring(self, coeff: int, center: int = 0, deadband: int = 0) -> None:
        self.calls.append(("set_spring", (coeff, center, deadband)))

    def set_friction(self, coeff: int) -> None:
        self.calls.append(("set_friction", (coeff,)))

    def set_sine(self, amplitude: int, frequency_hz_100: int, duration_ms: int = 0) -> None:
        self.calls.append(("set_sine", (amplitude, frequency_hz_100, duration_ms)))

    def stop_all_effects(self) -> None:
        self.calls.append(("stop_all_effects", ()))

    def last_call(self, method_name: str) -> tuple | None:
        """Return the last call of a particular method."""
        for name, args in reversed(self.calls):
            if name == method_name:
                return args
        return None

    def call_count(self, method_name: str) -> int:
        """Count the calls of a particular method."""
        return sum(1 for name, _ in self.calls if name == method_name)


@pytest.fixture
def recorder():
    """Fresh RecordingWrapper for every test."""
    return RecordingWrapper()


@pytest.fixture
def manager(recorder: RecordingWrapper):
    """FFBManager with a RecordingWrapper."""
    return FFBManager(recorder)


# =================================================================
# Constant Force Dispatching
# =================================================================

class TestConstantForceDispatch:
    """Check constant-force forwarding with invert and clamp."""

    def test_constant_force_forwarded(self, manager: FFBManager, recorder: RecordingWrapper):
        """A non-zero value must be forwarded to set_constant_force."""
        manager.apply(FFBCommand(constant_force=5000))

        assert recorder.call_count("set_constant_force") == 1
        args = recorder.last_call("set_constant_force")
        assert args is not None
        assert args[0] == 5000  # INVERT_FFB_AXIS = 1

    def test_constant_force_quantized_to_int(self, manager: FFBManager, recorder: RecordingWrapper):
        """Float torque commands are quantized only at the hardware boundary."""
        manager.apply(FFBCommand(constant_force=1234.9))

        args = recorder.last_call("set_constant_force")
        assert args is not None
        assert args[0] == 1234
        assert isinstance(args[0], int)

    def test_constant_force_safety_clamp(self, manager: FFBManager, recorder: RecordingWrapper):
        """Values above MAX_SAFE_TORQUE_COMMAND must be clamped."""
        manager.apply(FFBCommand(constant_force=32767))

        args = recorder.last_call("set_constant_force")
        assert args is not None
        assert abs(args[0]) <= HardwareConfig.MAX_SAFE_TORQUE_COMMAND

    def test_constant_force_negative_clamp(self, manager: FFBManager, recorder: RecordingWrapper):
        """Negative values must be clamped as well."""
        manager.apply(FFBCommand(constant_force=-32767))

        args = recorder.last_call("set_constant_force")
        assert args is not None
        assert args[0] >= -HardwareConfig.MAX_SAFE_TORQUE_COMMAND

    def test_zero_constant_force_on_first_call(self, manager: FFBManager, recorder: RecordingWrapper):
        """First call with 0: initial state is also 0 -> no dispatch."""
        manager.apply(FFBCommand(constant_force=0))

        assert recorder.call_count("set_constant_force") == 0


# =================================================================
# Dirty-Flag-Optimierung
# =================================================================

class TestDirtyFlagOptimization:
    """Check that only changed effects are dispatched."""

    def test_unchanged_skips_all(self, manager: FFBManager, recorder: RecordingWrapper):
        """Two identical applies may dispatch only once."""
        ffb = FFBCommand(constant_force=1000, damper_coeff=500)

        manager.apply(ffb)
        count_after_first = len(recorder.calls)

        manager.apply(FFBCommand(constant_force=1000, damper_coeff=500))
        count_after_second = len(recorder.calls)

        assert count_after_second == count_after_first

    def test_only_changed_effect_dispatched(self, manager: FFBManager, recorder: RecordingWrapper):
        """Only the changed effect may be dispatched."""
        manager.apply(FFBCommand(constant_force=1000, damper_coeff=500))
        recorder.calls.clear()

        # Change only the damper
        manager.apply(FFBCommand(constant_force=1000, damper_coeff=800))

        assert recorder.call_count("set_damper") == 1
        assert recorder.call_count("set_constant_force") == 0

    def test_constant_force_dirty_flag_uses_quantized_value(
        self,
        manager: FFBManager,
        recorder: RecordingWrapper,
    ):
        """Float changes with the same hardware int must not dispatch again."""
        manager.apply(FFBCommand(constant_force=1000.1))
        recorder.calls.clear()

        manager.apply(FFBCommand(constant_force=1000.9))

        assert recorder.call_count("set_constant_force") == 0

    def test_multiple_changes_dispatch_all(self, manager: FFBManager, recorder: RecordingWrapper):
        """Multiple simultaneous changes must all be dispatched."""
        manager.apply(FFBCommand(
            constant_force=2000,
            spring_coeff=3000,
            friction_coeff=500,
        ))

        assert recorder.call_count("set_constant_force") == 1
        assert recorder.call_count("set_spring") == 1
        assert recorder.call_count("set_friction") == 1
        assert recorder.call_count("set_damper") == 0
        assert recorder.call_count("set_sine") == 0

    def test_spring_center_change_triggers_dispatch(self, manager: FFBManager, recorder: RecordingWrapper):
        """A change to spring_center alone must re-dispatch the spring."""
        manager.apply(FFBCommand(spring_coeff=5000, spring_center=0))
        recorder.calls.clear()

        manager.apply(FFBCommand(spring_coeff=5000, spring_center=1000))

        assert recorder.call_count("set_spring") == 1

    def test_sine_frequency_change_triggers_dispatch(self, manager: FFBManager, recorder: RecordingWrapper):
        """A change to sine_frequency must re-dispatch the sine."""
        manager.apply(FFBCommand(sine_amplitude=2000, sine_frequency=500))
        recorder.calls.clear()

        manager.apply(FFBCommand(sine_amplitude=2000, sine_frequency=800))

        assert recorder.call_count("set_sine") == 1


# =================================================================
# Condition Effects Dispatching
# =================================================================

class TestConditionEffects:
    """Check correct forwarding of damper, spring and friction effects."""

    def test_damper_forwarded(self, manager: FFBManager, recorder: RecordingWrapper):
        manager.apply(FFBCommand(damper_coeff=3000))

        assert recorder.call_count("set_damper") == 1
        assert recorder.last_call("set_damper") == (3000,)

    def test_spring_forwarded_with_center(self, manager: FFBManager, recorder: RecordingWrapper):
        manager.apply(FFBCommand(spring_coeff=5000, spring_center=2000))

        assert recorder.call_count("set_spring") == 1
        args = recorder.last_call("set_spring")
        assert args[0] == 5000  # coeff
        assert args[1] == 2000  # center

    def test_friction_forwarded(self, manager: FFBManager, recorder: RecordingWrapper):
        manager.apply(FFBCommand(friction_coeff=1200))

        assert recorder.call_count("set_friction") == 1
        assert recorder.last_call("set_friction") == (1200,)


# =================================================================
# Periodic Effects Dispatching
# =================================================================

class TestPeriodicEffects:
    """Check correct forwarding of sine effects."""

    def test_sine_forwarded(self, manager: FFBManager, recorder: RecordingWrapper):
        manager.apply(FFBCommand(sine_amplitude=4000, sine_frequency=500, sine_duration_ms=1000))

        assert recorder.call_count("set_sine") == 1
        args = recorder.last_call("set_sine")
        assert args == (4000, 500, 1000)

    def test_sine_zero_amplitude_still_dispatched_on_change(self, manager: FFBManager, recorder: RecordingWrapper):
        """From amplitude=5000 to 0: must dispatch (stop the effect)."""
        manager.apply(FFBCommand(sine_amplitude=5000, sine_frequency=500))
        recorder.calls.clear()

        manager.apply(FFBCommand(sine_amplitude=0, sine_frequency=500))

        assert recorder.call_count("set_sine") == 1


# =================================================================
# Stop All
# =================================================================

class TestStopAll:
    """Check the emergency stop."""

    def test_stop_all_calls_wrapper(self, manager: FFBManager, recorder: RecordingWrapper):
        manager.apply(FFBCommand(constant_force=5000, damper_coeff=3000))
        recorder.calls.clear()

        manager.stop_all()

        assert recorder.call_count("stop_all_effects") == 1

    def test_stop_all_resets_dirty_state(self, manager: FFBManager, recorder: RecordingWrapper):
        """After stop_all the next apply must re-dispatch everything."""
        manager.apply(FFBCommand(constant_force=5000, damper_coeff=3000))
        manager.stop_all()
        recorder.calls.clear()

        # Same values as before stop_all -> must still be dispatched
        manager.apply(FFBCommand(constant_force=5000, damper_coeff=3000))

        assert recorder.call_count("set_constant_force") == 1
        assert recorder.call_count("set_damper") == 1

    def test_stop_all_resets_snapshot_counters(self, manager: FFBManager):
        """``snapshot()`` must report fresh counters after a stop/reset cycle."""
        manager.apply(FFBCommand(constant_force=5000, damper_coeff=3000))
        # Sanity: counters reflect the previous apply().
        assert manager.snapshot()["updates"] > 0
        assert manager.snapshot()["last_constant_force"] == 5000

        manager.stop_all()

        snap = manager.snapshot()
        assert snap["updates"] == 0
        assert snap["last_constant_force"] == 0


# =================================================================
# Telemetry snapshot
# =================================================================

class TestSnapshot:
    """Verifies the per-cycle counters exposed via :meth:`FFBManager.snapshot`."""

    def test_snapshot_initial_state(self, manager: FFBManager):
        """Before any apply() the counters must be zero."""
        snap = manager.snapshot()
        assert snap == {"updates": 0, "last_constant_force": 0}

    def test_updates_count_matches_dispatched_effects(self, manager: FFBManager):
        """A fresh apply with three changed effects yields updates == 3."""
        manager.apply(FFBCommand(
            constant_force=2000,
            spring_coeff=3000,
            friction_coeff=500,
        ))
        assert manager.snapshot()["updates"] == 3

    def test_updates_resets_on_idle_cycle(self, manager: FFBManager):
        """An identical second apply (dirty-flag elides everything) -> 0 updates."""
        ffb = FFBCommand(constant_force=2000, damper_coeff=500)
        manager.apply(ffb)
        manager.apply(FFBCommand(constant_force=2000, damper_coeff=500))
        assert manager.snapshot()["updates"] == 0

    def test_snapshot_tracks_last_constant_force(self, manager: FFBManager):
        """``last_constant_force`` reflects the most recent dispatched value."""
        manager.apply(FFBCommand(constant_force=4000))
        assert manager.snapshot()["last_constant_force"] == 4000

    def test_snapshot_last_constant_force_reflects_clamp(self, manager: FFBManager):
        """Clamped requests must be visible as the post-clamp value."""
        manager.apply(FFBCommand(constant_force=99999))
        snap = manager.snapshot()
        # Pre-clamp request != post-clamp dispatched value.
        assert snap["last_constant_force"] == HardwareConfig.MAX_SAFE_TORQUE_COMMAND
        assert snap["last_constant_force"] != 99999


@pytest.mark.parametrize("value", [float("nan"), float("inf"), float("-inf")])
def test_non_finite_constant_force_switches_force_off(value: float) -> None:
    """A broken torque command must never reach the motor as full force."""
    recorder = RecordingWrapper()
    manager = FFBManager(recorder)
    manager.apply(FFBCommand(constant_force=1000.0))
    recorder.calls.clear()

    manager.apply(FFBCommand(constant_force=value))

    assert recorder.calls == [("set_constant_force", (0,))]
