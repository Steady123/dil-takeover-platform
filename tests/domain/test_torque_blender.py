"""Tests fuer TorqueBlender: Torque-Interpolation bei Zustandswechseln.

Deterministisch: Nutzt explizites dt statt time.sleep().
"""
from dataclasses import fields

import pytest

from core.enums import SystemState
from core.results import ControlCommand, FFBCommand
from domain.orchestration.torque_blender import TorqueBlender

# =================================================================
# Helpers
# =================================================================

DT = 0.01  # 100Hz

def _make_cmd(
    torque: float = 0.0,
    damper: int = 0,
    spring: int = 0,
    steering: float | None = None,
) -> ControlCommand:
    ffb = FFBCommand(
        constant_force=torque,
        damper_coeff=damper,
        spring_coeff=spring,
    )
    return ControlCommand(ffb=ffb, sim_steering_cmd=steering)


# =================================================================
# Grundverhalten
# =================================================================

class TestTorqueBlenderBasic:

    def test_steady_state_passthrough(self):
        """Ohne Zustandswechsel wird Torque 1:1 durchgereicht."""
        blender = TorqueBlender(blend_time_s=0.2)
        for _ in range(30):
            result = blender.blend(SystemState.AUTOMATED_DRIVING, _make_cmd(torque=5000.0), dt=DT)
        assert result.ffb.constant_force == pytest.approx(5000, abs=1)

    def test_zero_blend_time_instant(self):
        """blend_time=0 -> sofortiger Uebergang."""
        blender = TorqueBlender(blend_time_s=0.0)
        blender.blend(SystemState.AUTOMATED_DRIVING, _make_cmd(torque=0.0), dt=DT)
        result = blender.blend(SystemState.MANUAL_DRIVING, _make_cmd(torque=8000.0), dt=DT)
        assert result.ffb.constant_force == pytest.approx(8000, abs=1)

    def test_fractional_torque_passthrough(self):
        """Torque blending keeps fractional values until hardware dispatch."""
        blender = TorqueBlender(blend_time_s=0.0)
        result = blender.blend(SystemState.AUTOMATED_DRIVING, _make_cmd(torque=1234.75), dt=DT)
        assert result.ffb.constant_force == pytest.approx(1234.75)


# =================================================================
# Transition
# =================================================================

class TestTorqueBlenderTransition:

    def test_transition_starts_from_previous_torque(self):
        """Erster Zyklus nach Transition startet nahe am vorherigen Torque."""
        blender = TorqueBlender(blend_time_s=0.5)
        for _ in range(50):
            blender.blend(SystemState.AUTOMATED_DRIVING, _make_cmd(torque=10000.0), dt=DT)
        result = blender.blend(SystemState.MANUAL_DRIVING, _make_cmd(torque=0.0), dt=DT)
        assert result.ffb.constant_force > 5000

    def test_transition_converges_to_target(self):
        """Nach ausreichend Zyklen konvergiert Torque zum Zielwert."""
        blender = TorqueBlender(blend_time_s=0.1)
        for _ in range(20):
            blender.blend(SystemState.AUTOMATED_DRIVING, _make_cmd(torque=10000.0), dt=DT)
        for _ in range(30):
            result = blender.blend(SystemState.MANUAL_DRIVING, _make_cmd(torque=0.0), dt=DT)
        assert result.ffb.constant_force == pytest.approx(0, abs=100)

    def test_torque_changes_monotonically_down(self):
        """Sprung hoch->niedrig: Torque faellt monoton."""
        blender = TorqueBlender(blend_time_s=0.2)
        for _ in range(30):
            blender.blend(SystemState.AUTOMATED_DRIVING, _make_cmd(torque=15000.0), dt=DT)
        values = []
        for _ in range(25):
            result = blender.blend(SystemState.MANUAL_DRIVING, _make_cmd(torque=0.0), dt=DT)
            values.append(result.ffb.constant_force)
        for i in range(1, len(values)):
            assert values[i] <= values[i - 1] + 50

    def test_torque_changes_monotonically_up(self):
        """Sprung niedrig->hoch: Torque steigt monoton."""
        blender = TorqueBlender(blend_time_s=0.2)
        for _ in range(30):
            blender.blend(SystemState.MANUAL_DRIVING, _make_cmd(torque=0.0), dt=DT)
        values = []
        for _ in range(25):
            result = blender.blend(SystemState.AUTOMATED_DRIVING, _make_cmd(torque=10000.0), dt=DT)
            values.append(result.ffb.constant_force)
        for i in range(1, len(values)):
            assert values[i] >= values[i - 1] - 50

    def test_exact_alpha_at_halfway(self):
        """Bei blend_time=0.2 und 10 Zyklen (0.1s) ist alpha exakt 0.5."""
        blender = TorqueBlender(blend_time_s=0.2)
        for _ in range(50):
            blender.blend(SystemState.AUTOMATED_DRIVING, _make_cmd(torque=10000.0), dt=DT)
        blender.blend(SystemState.MANUAL_DRIVING, _make_cmd(torque=0.0), dt=DT)
        for _ in range(10):
            result = blender.blend(SystemState.MANUAL_DRIVING, _make_cmd(torque=0.0), dt=DT)
        assert result.ffb.constant_force == pytest.approx(5000, abs=100)


# =================================================================
# Condition Effects durchgereicht
# =================================================================

class TestTorqueBlenderConditionEffects:

    def test_damper_passthrough(self):
        blender = TorqueBlender(blend_time_s=0.5)
        blender.blend(SystemState.AUTOMATED_DRIVING, _make_cmd(damper=0), dt=DT)
        result = blender.blend(SystemState.MANUAL_DRIVING, _make_cmd(damper=5000), dt=DT)
        assert result.ffb.damper_coeff == 5000

    def test_spring_passthrough(self):
        blender = TorqueBlender(blend_time_s=0.5)
        blender.blend(SystemState.AUTOMATED_DRIVING, _make_cmd(spring=0), dt=DT)
        result = blender.blend(SystemState.MANUAL_DRIVING, _make_cmd(spring=8000), dt=DT)
        assert result.ffb.spring_coeff == 8000

    def test_sim_steering_cmd_passthrough(self):
        blender = TorqueBlender(blend_time_s=0.5)
        blender.blend(SystemState.AUTOMATED_DRIVING, _make_cmd(steering=None), dt=DT)
        result = blender.blend(SystemState.MANUAL_DRIVING, _make_cmd(steering=45.0), dt=DT)
        assert result.sim_steering_cmd == 45.0


# =================================================================
# RE_ENGAGING
# =================================================================

class TestTorqueBlenderReEngage:

    def test_manual_to_re_engaging_blends(self):
        blender = TorqueBlender(blend_time_s=0.2)
        for _ in range(30):
            blender.blend(SystemState.MANUAL_DRIVING, _make_cmd(torque=0.0), dt=DT)
        result = blender.blend(SystemState.RE_ENGAGING, _make_cmd(torque=5000.0), dt=DT)
        assert result.ffb.constant_force < 3000

    def test_re_engaging_to_automated_blends(self):
        blender = TorqueBlender(blend_time_s=0.2)
        for _ in range(30):
            blender.blend(SystemState.RE_ENGAGING, _make_cmd(torque=5000.0), dt=DT)
        result = blender.blend(SystemState.AUTOMATED_DRIVING, _make_cmd(torque=8000.0), dt=DT)
        assert result.ffb.constant_force < 7000


# =================================================================
# Edge Cases
# =================================================================

class TestTorqueBlenderEdgeCases:

    def test_same_torque_no_visible_change(self):
        blender = TorqueBlender(blend_time_s=0.1)
        for _ in range(30):
            blender.blend(SystemState.AUTOMATED_DRIVING, _make_cmd(torque=3000.0), dt=DT)
        result = blender.blend(SystemState.MANUAL_DRIVING, _make_cmd(torque=3000.0), dt=DT)
        assert result.ffb.constant_force == pytest.approx(3000, abs=100)

    def test_rapid_state_changes(self):
        blender = TorqueBlender(blend_time_s=0.1)
        states = [
            SystemState.AUTOMATED_DRIVING, SystemState.DRIVER_OVERRIDE,
            SystemState.MANUAL_DRIVING, SystemState.RE_ENGAGING,
            SystemState.AUTOMATED_DRIVING,
        ]
        for state in states:
            result = blender.blend(state, _make_cmd(torque=5000.0), dt=DT)
            assert abs(result.ffb.constant_force) <= 30000

    def test_negative_torque_blending(self):
        blender = TorqueBlender(blend_time_s=0.1)
        for _ in range(20):
            blender.blend(SystemState.AUTOMATED_DRIVING, _make_cmd(torque=-10000.0), dt=DT)
        for _ in range(20):
            result = blender.blend(SystemState.MANUAL_DRIVING, _make_cmd(torque=0.0), dt=DT)
        assert result.ffb.constant_force == pytest.approx(0, abs=100)


# =================================================================
# Command fields
# =================================================================

def _command_with_distinct_values() -> ControlCommand:
    """Give every field a value of its own, including fields that are added later."""
    ffb = FFBCommand(**{f.name: 100 + i for i, f in enumerate(fields(FFBCommand))})
    others = {f.name: 1 + i for i, f in enumerate(fields(ControlCommand)) if f.name != "ffb"}
    return ControlCommand(ffb=ffb, **others)


class TestTorqueBlenderKeepsCommand:

    def test_every_other_field_survives_a_transition(self):
        """Only constant_force is blended; all other fields pass through."""
        blender = TorqueBlender(blend_time_s=0.5)
        command = _command_with_distinct_values()
        result = blender.blend(SystemState.AUTOMATED_DRIVING, command, dt=DT)

        assert result.ffb.constant_force == 0.0
        for f in fields(FFBCommand):
            if f.name != "constant_force":
                assert getattr(result.ffb, f.name) == getattr(command.ffb, f.name), f.name
        for f in fields(ControlCommand):
            if f.name != "ffb":
                assert getattr(result, f.name) == getattr(command, f.name), f.name

    def test_every_field_survives_without_a_blend(self):
        """Without an active blend the command keeps all its values."""
        blender = TorqueBlender(blend_time_s=0.0)
        command = _command_with_distinct_values()
        assert blender.blend(SystemState.AUTOMATED_DRIVING, command, dt=DT) == command

    def test_input_command_is_not_changed_or_shared(self):
        """Later stages write into the result, not into the command of the strategy."""
        blender = TorqueBlender(blend_time_s=0.5)
        command = _command_with_distinct_values()
        result = blender.blend(SystemState.AUTOMATED_DRIVING, command, dt=DT)
        result.ffb.sine_amplitude = -1
        result.sim_steering_cmd = -1.0
        assert command == _command_with_distinct_values()
