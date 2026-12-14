"""Tests fuer SteeringBlender: Lenkwinkel-Interpolation bei Zustandswechseln."""
import pytest

from config.run_profile.orchestration_configs import BlendingConfig
from core.context import ControlLoopContext
from core.enums import SystemState
from core.results import ControlCommand
from domain.orchestration.steering_blender import SteeringBlender

# =================================================================
# Helpers
# =================================================================

def _make_ctx(wheel_angle: float = 0.0, target_angle: float = 0.0, dt: float = 0.01) -> ControlLoopContext:
    """Create a ControlLoopContext with the given values."""
    ctx = ControlLoopContext()
    ctx.wheel.angle = wheel_angle
    ctx.sim.target_angle = target_angle
    ctx.sim.effective_target_angle = target_angle
    ctx.dt = dt
    return ctx


def _make_cmd(sim_steering_cmd: float | None = None) -> ControlCommand:
    """Erzeugt ein ControlCommand mit gegebenem sim_steering_cmd."""
    return ControlCommand(sim_steering_cmd=sim_steering_cmd)


# =================================================================
# Grundverhalten: Kein Blending ohne Transition
# =================================================================

class TestSteeringBlenderBasic:

    def test_no_transition_no_blending(self):
        """Ohne Zustandswechsel bleibt sim_steering_cmd unveraendert."""
        blender = SteeringBlender(blend_time_s=0.5)
        ctx = _make_ctx()
        cmd = _make_cmd(sim_steering_cmd=45.0)

        result = blender.blend(SystemState.AUTOMATED_DRIVING, cmd, ctx)

        assert result.sim_steering_cmd == 45.0
        assert blender.is_blending is False

    def test_none_steering_cmd_passthrough(self):
        """sim_steering_cmd=None wird nicht geblendet."""
        blender = SteeringBlender(blend_time_s=0.5)
        ctx = _make_ctx()
        cmd = _make_cmd(sim_steering_cmd=None)

        result = blender.blend(SystemState.AUTOMATED_DRIVING, cmd, ctx)

        assert result.sim_steering_cmd is None

    def test_zero_blend_time_instant(self):
        """blend_time=0 -> sofortiger Uebergang, kein Blending."""
        blender = SteeringBlender(blend_time_s=0.0)
        ctx = _make_ctx(wheel_angle=30.0)

        # Transition: AUTOMATED -> MANUAL
        blender.blend(SystemState.AUTOMATED_DRIVING, _make_cmd(sim_steering_cmd=0.0), ctx)
        cmd = _make_cmd(sim_steering_cmd=30.0)
        result = blender.blend(SystemState.MANUAL_DRIVING, cmd, ctx)

        assert result.sim_steering_cmd == 30.0
        assert blender.is_blending is False


# =================================================================
# AUTOMATED -> MANUAL (Takeover)
# =================================================================

class TestSteeringBlenderAutoToManual:
    """Blending beim Uebergang AUTOMATED -> DRIVER_OVERRIDE -> MANUAL."""

    def test_transition_starts_blending(self):
        """Wechsel AUTOMATED->OVERRIDE startet Blending."""
        blender = SteeringBlender(blend_time_s=0.5)
        ctx = _make_ctx(wheel_angle=10.0, target_angle=50.0)

        # Erster Zyklus in AUTOMATED (kein Blending)
        blender.blend(SystemState.AUTOMATED_DRIVING, _make_cmd(sim_steering_cmd=50.0), ctx)

        # Transition zu OVERRIDE
        cmd = _make_cmd(sim_steering_cmd=10.0)
        result = blender.blend(SystemState.DRIVER_OVERRIDE, cmd, ctx)

        assert blender.is_blending is True
        assert blender.alpha < 1.0

    def test_auto_to_manual_starts_at_sim_target_angle(self):
        """AUTO->MANUAL transition: blend starts at sim.target_angle (CM's actual angle)."""
        blender = SteeringBlender(blend_time_s=0.5)
        # CM was reporting steering at 50 deg, driver grabbed wheel at 30 deg.
        # _make_ctx copies target_angle into both target_angle and
        # effective_target_angle, so this exercises the FULL_RANGE case.
        ctx = _make_ctx(wheel_angle=30.0, target_angle=50.0)

        # Erster Zyklus in AUTOMATED (kein Blending)
        blender.blend(SystemState.AUTOMATED_DRIVING, _make_cmd(sim_steering_cmd=50.0), ctx)

        # Transition -> MANUAL: blend must start at sim.target_angle=50, not wheel=30
        cmd = _make_cmd(sim_steering_cmd=30.0)
        result = blender.blend(SystemState.MANUAL_DRIVING, cmd, ctx)

        # Alpha is small (dt=0.01 / 0.5 = 0.02) -> near start value (50.0)
        assert result.sim_steering_cmd == pytest.approx(50.0, abs=2.0)

    def test_blending_reaches_target(self):
        """Nach blend_time_s ist der Zielwinkel vollstaendig erreicht."""
        blender = SteeringBlender(blend_time_s=0.1)  # 10 Zyklen bei dt=0.01
        ctx = _make_ctx(wheel_angle=30.0, dt=0.01)

        # AUTOMATED
        blender.blend(SystemState.AUTOMATED_DRIVING, _make_cmd(sim_steering_cmd=0.0), ctx)

        # Transition -> MANUAL (target = wheel.angle = 30)
        for _ in range(15):
            cmd = _make_cmd(sim_steering_cmd=30.0)
            result = blender.blend(SystemState.MANUAL_DRIVING, cmd, ctx)

        assert result.sim_steering_cmd == pytest.approx(30.0, abs=0.1)
        assert blender.is_blending is False



# =================================================================
# MANUAL -> RE_ENGAGING -> AUTOMATED
# =================================================================

class TestSteeringBlenderReEngage:
    """Blending beim Re-Engage: Fahrer-Winkel -> Sim-Winkel."""

    def test_manual_to_re_engaging_starts_blending(self):
        """MANUAL -> RE_ENGAGING startet Blending."""
        blender = SteeringBlender(blend_time_s=0.5)
        ctx = _make_ctx(wheel_angle=20.0)

        # In MANUAL
        blender.blend(SystemState.MANUAL_DRIVING, _make_cmd(sim_steering_cmd=20.0), ctx)

        # Transition -> RE_ENGAGING
        cmd = _make_cmd(sim_steering_cmd=5.0)  # Sim will 5 Grad
        result = blender.blend(SystemState.RE_ENGAGING, cmd, ctx)

        assert blender.is_blending is True

    def test_re_engage_blends_towards_sim_target(self):
        """Waehrend RE_ENGAGING blendet sim_steering_cmd von Fahrer-Winkel zum Sim-Ziel."""
        blender = SteeringBlender(blend_time_s=0.1)
        ctx = _make_ctx(wheel_angle=40.0, dt=0.01)

        # In MANUAL bei 40 Grad
        blender.blend(SystemState.MANUAL_DRIVING, _make_cmd(sim_steering_cmd=40.0), ctx)

        # Transition -> RE_ENGAGING, Sim will 10 Grad
        values = []
        for _ in range(15):
            cmd = _make_cmd(sim_steering_cmd=10.0)
            result = blender.blend(SystemState.RE_ENGAGING, cmd, ctx)
            values.append(result.sim_steering_cmd)

        # Start nahe 40 (wheel.angle), Ende bei 10
        assert values[0] == pytest.approx(40.0, abs=3.0)
        assert values[-1] == pytest.approx(10.0, abs=0.1)



# =================================================================
# Transition-Erkennung
# =================================================================

class TestSteeringTransitionDetection:
    """Prueft welche Zustandswechsel Blending ausloesen."""

    @pytest.mark.parametrize("old_state,new_state,expected_blend", [
        (SystemState.AUTOMATED_DRIVING, SystemState.DRIVER_OVERRIDE, True),
        (SystemState.AUTOMATED_DRIVING, SystemState.MANUAL_DRIVING, True),
        (SystemState.MANUAL_DRIVING, SystemState.RE_ENGAGING, True),
        (SystemState.DRIVER_OVERRIDE, SystemState.MANUAL_DRIVING, False),
        (SystemState.RE_ENGAGING, SystemState.AUTOMATED_DRIVING, False),
        (SystemState.INIT, SystemState.AUTOMATED_DRIVING, False),
        (SystemState.AUTOMATED_DRIVING, SystemState.FAULT, False),
    ])
    def test_transition_detection(self, old_state, new_state, expected_blend):
        result = SteeringBlender._is_steering_transition(old_state, new_state)
        assert result is expected_blend


# =================================================================
# Alpha / Progress
# =================================================================

class TestSteeringBlenderAlpha:

    def test_alpha_progresses_with_dt(self):
        """Alpha waechst proportional zu dt / blend_time."""
        blender = SteeringBlender(blend_time_s=0.5)
        ctx = _make_ctx(wheel_angle=0.0, dt=0.1)

        blender.blend(SystemState.AUTOMATED_DRIVING, _make_cmd(sim_steering_cmd=0.0), ctx)
        blender.blend(SystemState.MANUAL_DRIVING, _make_cmd(sim_steering_cmd=50.0), ctx)

        # Nach 1 Zyklus mit dt=0.1: alpha = 0.1/0.5 = 0.2
        assert blender.alpha == pytest.approx(0.2, abs=0.02)

    def test_alpha_clamped_at_one(self):
        """Alpha wird nie groesser als 1.0."""
        blender = SteeringBlender(blend_time_s=0.1)
        ctx = _make_ctx(wheel_angle=0.0, dt=0.5)

        blender.blend(SystemState.AUTOMATED_DRIVING, _make_cmd(sim_steering_cmd=0.0), ctx)
        blender.blend(SystemState.MANUAL_DRIVING, _make_cmd(sim_steering_cmd=50.0), ctx)

        assert blender.alpha == pytest.approx(1.0)


# =================================================================
# Separate Blend-Zeiten pro Richtung
# =================================================================

class TestSteeringBlenderSeparateTimes:
    """Verifiziert dass die beiden Blend-Zeiten unabhaengig voneinander wirken.

    auto_to_manual_blend_time_s und manual_to_re_engage_blend_time_s sind unabhaengig.
    """

    def test_auto_to_manual_uses_own_time(self):
        """AUTO->MANUAL haelt seine eigene Zeit ein."""
        # auto_to_manual = 0.2s (20 Zyklen bei dt=0.01)
        # manual_to_re_engage = 1.0s (wuerde 100 Zyklen brauchen)
        blender = SteeringBlender(
            auto_to_manual_blend_time_s=0.2,
            manual_to_re_engage_blend_time_s=1.0,
        )
        ctx = _make_ctx(wheel_angle=0.0, target_angle=0.0, dt=0.01)

        blender.blend(SystemState.AUTOMATED_DRIVING, _make_cmd(sim_steering_cmd=0.0), ctx)

        # Transition AUTO -> MANUAL: starts blending with 0.2s time
        blender.blend(SystemState.MANUAL_DRIVING, _make_cmd(sim_steering_cmd=0.0), ctx)
        assert blender.is_blending is True

        # Nach 20 Zyklen (0.2s) muss Blending abgeschlossen sein
        for _ in range(20):
            blender.blend(SystemState.MANUAL_DRIVING, _make_cmd(sim_steering_cmd=0.0), ctx)

        assert blender.is_blending is False

    def test_manual_to_re_engage_uses_own_time(self):
        """MANUAL->RE_ENGAGING haelt seine eigene Zeit ein."""
        # manual_to_re_engage = 0.2s (20 Zyklen bei dt=0.01)
        # auto_to_manual = 1.0s (wuerde 100 Zyklen brauchen)
        blender = SteeringBlender(
            auto_to_manual_blend_time_s=1.0,
            manual_to_re_engage_blend_time_s=0.2,
        )
        ctx = _make_ctx(wheel_angle=0.0, target_angle=0.0, dt=0.01)

        blender.blend(SystemState.MANUAL_DRIVING, _make_cmd(sim_steering_cmd=0.0), ctx)

        # Transition MANUAL -> RE_ENGAGING: starts blending with 0.2s time
        blender.blend(SystemState.RE_ENGAGING, _make_cmd(sim_steering_cmd=0.0), ctx)
        assert blender.is_blending is True

        # Nach 20 Zyklen (0.2s) muss Blending abgeschlossen sein
        for _ in range(20):
            blender.blend(SystemState.RE_ENGAGING, _make_cmd(sim_steering_cmd=0.0), ctx)

        assert blender.is_blending is False

    def test_blend_time_symmetry(self):
        """blend_time_s allein setzt beide Richtungen gleich."""
        blender = SteeringBlender(blend_time_s=0.3)
        assert blender._auto_to_manual_time == pytest.approx(0.3)
        assert blender._manual_to_re_engage_time == pytest.approx(0.3)


# =================================================================
# AUTO -> MANUAL adaptive slew cap
# =================================================================

class TestSteeringBlenderSlewCap:
    """Verifiziert dass auto_to_manual_max_slew_deg_s die Blend-Zeit streckt."""

    def test_slew_cap_extends_blend_time_for_large_gap(self):
        """Large angle gap stretches the blend time so per-cycle slew stays bounded."""
        # base time 0.1 s; cap 100 deg/s; gap = |200 - 20| = 180 deg
        # -> required time = 180 / 100 = 1.8 s; max(0.1, 1.8) = 1.8 s.
        blender = SteeringBlender(
            auto_to_manual_blend_time_s=0.1,
            auto_to_manual_max_slew_deg_s=100.0,
        )
        ctx = _make_ctx(wheel_angle=20.0, target_angle=200.0, dt=0.01)

        blender.blend(SystemState.AUTOMATED_DRIVING, _make_cmd(sim_steering_cmd=200.0), ctx)
        blender.blend(SystemState.MANUAL_DRIVING, _make_cmd(sim_steering_cmd=20.0), ctx)

        # Required time = |200 - 20| / 100 = 1.8 s; max(0.1, 1.8) = 1.8 s.
        assert blender._interp.blend_time_s == pytest.approx(1.8, abs=0.01)

    def test_slew_cap_does_not_shorten_small_gap(self):
        """Small angle gap keeps the configured (longer) blend time."""
        blender = SteeringBlender(
            auto_to_manual_blend_time_s=0.5,
            auto_to_manual_max_slew_deg_s=100.0,
        )
        # gap = 5 deg / 100 deg/s = 0.05 s; max(0.5, 0.05) = 0.5 s
        ctx = _make_ctx(wheel_angle=10.0, target_angle=15.0, dt=0.01)

        blender.blend(SystemState.AUTOMATED_DRIVING, _make_cmd(sim_steering_cmd=15.0), ctx)
        blender.blend(SystemState.MANUAL_DRIVING, _make_cmd(sim_steering_cmd=10.0), ctx)

        assert blender._interp.blend_time_s == pytest.approx(0.5, abs=0.001)

    def test_slew_cap_disabled_when_zero(self):
        """auto_to_manual_max_slew_deg_s=0 keeps the fixed-time behaviour."""
        blender = SteeringBlender(
            auto_to_manual_blend_time_s=0.2,
            auto_to_manual_max_slew_deg_s=0.0,
        )
        ctx = _make_ctx(wheel_angle=10.0, target_angle=500.0, dt=0.01)

        blender.blend(SystemState.AUTOMATED_DRIVING, _make_cmd(sim_steering_cmd=500.0), ctx)
        blender.blend(SystemState.MANUAL_DRIVING, _make_cmd(sim_steering_cmd=10.0), ctx)

        assert blender._interp.blend_time_s == pytest.approx(0.2, abs=0.001)

    def test_minor_movement_takeover_continuity(self):
        """MINOR_MOVEMENT scenario: CM at 200 deg, effective at 60, wheel at 20."""
        blender = SteeringBlender(
            auto_to_manual_blend_time_s=0.5,
            auto_to_manual_max_slew_deg_s=200.0,
        )
        ctx = ControlLoopContext()
        ctx.wheel.angle = 20.0
        ctx.sim.target_angle = 200.0           # CM is here
        ctx.sim.effective_target_angle = 60.0  # clamped
        ctx.dt = 0.01

        blender.blend(SystemState.AUTOMATED_DRIVING, _make_cmd(sim_steering_cmd=60.0), ctx)

        # First MANUAL cycle: must start at ~200 (continuity), NOT 60.
        cmd = _make_cmd(sim_steering_cmd=20.0)
        result = blender.blend(SystemState.MANUAL_DRIVING, cmd, ctx)

        assert result.sim_steering_cmd == pytest.approx(200.0, abs=5.0)
        # And definitely far from the buggy 60 value.
        assert abs(result.sim_steering_cmd - 60.0) > 100.0

# =================================================================
# Default slew cap: slow handover for restricted modes (NO_MOVEMENT /
# MINOR_MOVEMENT).  BlendingConfig() defaults must give >= 2 s for
# typical angle gaps so the CM angle converges to wheel.angle over
# 2-3 s as required.
# =================================================================

class TestDefaultSlewCapSlowHandover:
    """BlendingConfig() default auto_to_manual_max_slew_deg_s must produce a slow ramp."""

    def _make_blender_from_defaults(self) -> SteeringBlender:
        """Create a SteeringBlender with the production BlendingConfig defaults."""
        cfg = BlendingConfig()
        return SteeringBlender(
            auto_to_manual_blend_time_s=cfg.steering_auto_to_manual_blend_time_s,
            auto_to_manual_max_slew_deg_s=cfg.auto_to_manual_max_slew_deg_s,
        )

    def test_180deg_gap_blend_time_at_least_3s(self):
        """NO_MOVEMENT scenario: CM at 180 deg, wheel at 0 deg -> gap = 180 deg."""
        blender = self._make_blender_from_defaults()
        ctx = ControlLoopContext()
        ctx.wheel.angle = 0.0
        ctx.sim.target_angle = 180.0
        ctx.dt = 0.01

        blender.blend(SystemState.AUTOMATED_DRIVING, _make_cmd(sim_steering_cmd=None), ctx)
        blender.blend(SystemState.MANUAL_DRIVING, _make_cmd(sim_steering_cmd=0.0), ctx)

        assert blender._interp.blend_time_s >= 3.0, (
            f"Expected blend time >= 3.0 s for 180 deg gap; got {blender._interp.blend_time_s:.2f} s"
        )

    def test_180deg_blend_still_active_after_1_5s(self):
        """For a 180 deg gap the CM angle must still be blending after 1.5 s."""
        blender = self._make_blender_from_defaults()
        ctx = ControlLoopContext()
        ctx.wheel.angle = 0.0
        ctx.sim.target_angle = 180.0
        ctx.dt = 0.01  # 100 Hz

        blender.blend(SystemState.AUTOMATED_DRIVING, _make_cmd(sim_steering_cmd=None), ctx)
        blender.blend(SystemState.MANUAL_DRIVING, _make_cmd(sim_steering_cmd=0.0), ctx)

        # Run 150 cycles = 1.5 s -- must still be blending.
        for _ in range(150):
            blender.blend(SystemState.MANUAL_DRIVING, _make_cmd(sim_steering_cmd=0.0), ctx)

        assert blender.is_blending is True, (
            "Blend must still be active after 1.5 s for a 180 deg gap (total 3 s needed)"
        )
