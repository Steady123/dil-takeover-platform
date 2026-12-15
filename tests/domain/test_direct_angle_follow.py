"""Unit-Tests fuer PidAngleController (PID + 7 Verbesserungen)."""
import math

import pytest

from config.run_profile.algorithm_configs import PIDConfig
from core.context import ControlLoopContext
from domain.algorithms.steering_control.pid_angle_controller import PidAngleController

# =================================================================
# Helpers
# =================================================================

def _make_pid(**overrides) -> PidAngleController:
    """PID mit ALLEN Features deaktiviert (reiner PID Baseline)."""
    defaults = dict(
        Kp=1000.0, Ki=0.0, Kd=0.0, max_output_torque=30000.0,
        friction_ff_enabled=False,
        conditional_integration_enabled=False,
        rate_limit_enabled=False,
        zero_cross_reset_enabled=False,
        vel_ff_enabled=False,
        derivative_on_measurement=False,
        back_calc_enabled=False,
        d_fade_enabled=False,
    )
    defaults.update(overrides)
    return PidAngleController(cfg=PIDConfig(**defaults))


def _make_ctx(target=0.0, angle=0.0, target_vel=0.0, velocity=0.0, dt=0.01) -> ControlLoopContext:
    """Erzeugt einen Context mit gegebenen Werten."""
    ctx = ControlLoopContext()
    ctx.sim.target_angle = target
    ctx.sim.target_velocity = target_vel
    # effective_* mirror the raw values for direct PID unit tests
    ctx.sim.effective_target_angle = target
    ctx.sim.effective_target_velocity = target_vel
    ctx.wheel.angle = angle
    ctx.wheel.velocity = velocity
    ctx.dt = dt
    return ctx


def _run_cycles(pid, target, angle, n=1, dt=0.01, target_vel=0.0, velocity=0.0):
    """Fuehrt n Zyklen mit konstanten Werten aus und gibt den letzten Command zurueck."""
    cmd = None
    for _ in range(n):
        ctx = _make_ctx(target=target, angle=angle, target_vel=target_vel, velocity=velocity, dt=dt)
        cmd = pid.calculate(ctx)
    return cmd


# =================================================================
# Kern-PID Regression
# =================================================================

class TestCorePID:
    """Stellt sicher, dass der reine PID ohne Features korrekt arbeitet."""

    def test_zero_error_zero_output(self):
        """Kein Fehler -> kein Torque."""
        pid = _make_pid()
        cmd = _run_cycles(pid, target=0.0, angle=0.0)
        assert cmd.ffb.constant_force == pytest.approx(0)

    @pytest.mark.parametrize(
        ("target", "expected_sign"),
        [(10.0, 1), (-10.0, -1)],
    )
    def test_error_sign_drives_torque_sign(self, target, expected_sign):
        """Fehler-Vorzeichen bestimmt das Vorzeichen des Torque-Outputs."""
        pid = _make_pid(Kp=1000.0)
        cmd = _run_cycles(pid, target=target, angle=0.0)
        assert expected_sign * cmd.ffb.constant_force > 0

    def test_p_term_proportional(self):
        """P-Anteil skaliert linear mit dem Fehler."""
        pid = _make_pid(Kp=500.0)
        cmd_small = _run_cycles(pid, target=10.0, angle=0.0)

        pid2 = _make_pid(Kp=500.0)
        cmd_large = _run_cycles(pid2, target=20.0, angle=0.0)

        assert cmd_large.ffb.constant_force == pytest.approx(cmd_small.ffb.constant_force * 2, rel=0.01)

    def test_fractional_output_is_not_quantized(self):
        """PID leaves fractional torque untouched for centralized FFB quantization."""
        pid = _make_pid(Kp=0.1)
        cmd = _run_cycles(pid, target=15.0, angle=0.0)
        assert cmd.ffb.constant_force == pytest.approx(1.5)

    def test_i_term_accumulates(self):
        """I-Anteil baut über mehrere Zyklen auf."""
        pid = _make_pid(Kp=0.0, Ki=1000.0)

        cmd1 = _run_cycles(pid, target=10.0, angle=0.0, n=1)
        cmd10 = _run_cycles(pid, target=10.0, angle=0.0, n=9)

        assert abs(cmd10.ffb.constant_force) > abs(cmd1.ffb.constant_force)

    def test_d_term_on_error_velocity(self):
        """D-Anteil reagiert auf Geschwindigkeitsfehler (wenn DoM deaktiviert)."""
        pid = _make_pid(Kp=0.0, Kd=100.0)
        cmd = _run_cycles(pid, target=0.0, angle=0.0, target_vel=50.0, velocity=0.0)

        assert cmd.ffb.constant_force == pytest.approx(int(100.0 * 50.0), rel=0.01)

    def test_output_clamped_to_max(self):
        """Output darf max_output_torque nicht ueberschreiten."""
        pid = _make_pid(Kp=10000.0, max_output_torque=5000.0)
        cmd = _run_cycles(pid, target=100.0, angle=0.0)

        assert cmd.ffb.constant_force == pytest.approx(5000)

    def test_output_clamped_negative(self):
        """Negativer Output wird ebenfalls geclamped."""
        pid = _make_pid(Kp=10000.0, max_output_torque=5000.0)
        cmd = _run_cycles(pid, target=-100.0, angle=0.0)

        assert cmd.ffb.constant_force == pytest.approx(-5000)

    def test_sim_steering_cmd_is_none(self):
        """Autonomer Regler setzt sim_steering_cmd immer auf None."""
        pid = _make_pid()
        cmd = _run_cycles(pid, target=10.0, angle=0.0)
        assert cmd.sim_steering_cmd is None


# =================================================================
# 1. Friction Feedforward
# =================================================================

class TestFrictionFeedforward:
    """Prueft den statischen Reibungs-Offset."""

    @pytest.mark.parametrize(
        ("target", "expected"),
        [(5.0, 2500), (-5.0, -2500)],
    )
    def test_friction_adds_offset_for_signed_error(self, target, expected):
        """Friction-Offset folgt dem Fehler-Vorzeichen."""
        pid = _make_pid(
            Kp=0.0,
            friction_ff_enabled=True,
            friction_ff_offset=2500.0,
            friction_ff_deadzone_deg=0.5,
        )
        cmd = _run_cycles(pid, target=target, angle=0.0)
        assert cmd.ffb.constant_force == pytest.approx(expected, abs=5)

    def test_friction_deadzone_suppresses(self):
        """Fehler innerhalb Deadzone -> kein Friction-Offset."""
        pid = _make_pid(Kp=0.0, friction_ff_enabled=True, friction_ff_offset=2500.0, friction_ff_deadzone_deg=1.0)
        cmd = _run_cycles(pid, target=0.5, angle=0.0)
        assert cmd.ffb.constant_force == pytest.approx(0)

    def test_friction_disabled_no_offset(self):
        """Feature deaktiviert -> kein Offset, egal wie gross der Fehler."""
        pid = _make_pid(Kp=0.0, friction_ff_enabled=False, friction_ff_offset=2500.0)
        cmd = _run_cycles(pid, target=10.0, angle=0.0)
        assert cmd.ffb.constant_force == pytest.approx(0)


# =================================================================
# 2. Conditional Integration
# =================================================================

class TestConditionalIntegration:
    """Prueft dass I-Anteil nur bei kleinem Error aufbaut."""

    def test_large_error_no_integration(self):
        """Fehler > integration_zone -> I bleibt 0."""
        pid = _make_pid(
            Kp=0.0, Ki=1000.0,
            conditional_integration_enabled=True,
            integration_zone_deg=10.0,
        )
        _run_cycles(pid, target=50.0, angle=0.0, n=100)
        assert pid.integral_error == pytest.approx(0.0)

    def test_small_error_integrates(self):
        """Fehler < integration_zone -> I baut auf."""
        pid = _make_pid(
            Kp=0.0, Ki=1000.0,
            conditional_integration_enabled=True,
            integration_zone_deg=10.0,
        )
        _run_cycles(pid, target=5.0, angle=0.0, n=10)
        assert pid.integral_error > 0.0

    def test_disabled_always_integrates(self):
        """Feature deaktiviert -> I baut auch bei grossem Error auf."""
        pid = _make_pid(
            Kp=0.0, Ki=1000.0,
            conditional_integration_enabled=False,
        )
        _run_cycles(pid, target=50.0, angle=0.0, n=10)
        assert pid.integral_error > 0.0

    def test_error_at_boundary(self):
        """Fehler exakt an der Grenze -> wird NICHT integriert (< nicht <=)."""
        pid = _make_pid(
            Kp=0.0, Ki=1000.0,
            conditional_integration_enabled=True,
            integration_zone_deg=10.0,
        )
        _run_cycles(pid, target=10.0, angle=0.0, n=10)
        assert pid.integral_error == pytest.approx(0.0)

    def test_high_velocity_suppresses_integration(self):
        """Velocity > integration_max_velocity -> I bleibt 0."""
        pid = _make_pid(
            Kp=0.0, Ki=1000.0,
            conditional_integration_enabled=True,
            integration_zone_deg=10.0,
            integration_max_velocity_deg_s=50.0,
        )
        _run_cycles(pid, target=5.0, angle=0.0, velocity=80.0, n=10)
        assert pid.integral_error == pytest.approx(0.0)

    def test_low_velocity_allows_integration(self):
        """Velocity < integration_max_velocity -> I baut auf."""
        pid = _make_pid(
            Kp=0.0, Ki=1000.0,
            conditional_integration_enabled=True,
            integration_zone_deg=10.0,
            integration_max_velocity_deg_s=50.0,
        )
        _run_cycles(pid, target=5.0, angle=0.0, velocity=10.0, n=10)
        assert pid.integral_error > 0.0

    def test_velocity_at_boundary_suppresses(self):
        """Velocity exakt an der Grenze -> wird NICHT integriert (< nicht <=)."""
        pid = _make_pid(
            Kp=0.0, Ki=1000.0,
            conditional_integration_enabled=True,
            integration_zone_deg=10.0,
            integration_max_velocity_deg_s=50.0,
        )
        _run_cycles(pid, target=5.0, angle=0.0, velocity=50.0, n=10)
        assert pid.integral_error == pytest.approx(0.0)


# =================================================================
# 3. Torque Rate Limiter
# =================================================================

class TestTorqueRateLimiter:
    """Prueft die maximale Aenderungsrate des Torque-Signals."""

    def test_rate_limited_first_step(self):
        """Grosser Sprung wird auf max_delta begrenzt."""
        max_rate = 100000.0  # 100000 units/s -> 1000 units/cycle bei dt=0.01
        pid = _make_pid(Kp=10000.0, rate_limit_enabled=True, max_torque_rate_per_s=max_rate)

        cmd = _run_cycles(pid, target=50.0, angle=0.0, dt=0.01)

        # P-Term waere 500000, aber Rate Limit: 100000 * 0.01 = 1000
        assert cmd.ffb.constant_force == pytest.approx(1000, abs=1)

    def test_rate_limited_ramps_up(self):
        """Mehrere Zyklen -> Torque steigt stufenweise."""
        max_rate = 100000.0
        pid = _make_pid(Kp=10000.0, rate_limit_enabled=True, max_torque_rate_per_s=max_rate)

        cmd1 = _run_cycles(pid, target=50.0, angle=0.0, n=1, dt=0.01)
        cmd5 = _run_cycles(pid, target=50.0, angle=0.0, n=4, dt=0.01)

        assert cmd5.ffb.constant_force > cmd1.ffb.constant_force

    def test_disabled_no_limiting(self):
        """Feature deaktiviert -> voller Sprung erlaubt."""
        pid = _make_pid(Kp=1000.0, rate_limit_enabled=False)
        cmd = _run_cycles(pid, target=10.0, angle=0.0)

        assert cmd.ffb.constant_force == pytest.approx(10000)

    def test_rate_limit_negative_direction(self):
        """Rate Limit gilt auch in negativer Richtung."""
        max_rate = 100000.0
        pid = _make_pid(Kp=10000.0, rate_limit_enabled=True, max_torque_rate_per_s=max_rate)

        cmd = _run_cycles(pid, target=-50.0, angle=0.0, dt=0.01)

        assert cmd.ffb.constant_force == pytest.approx(-1000, abs=1)


# =================================================================
# 4. Integral Reset (Zero-Cross)
# =================================================================

class TestZeroCrossReset:
    """Prueft den I-Reset bei Vorzeichenwechsel des Fehlers."""

    def test_sign_change_resets_integral(self):
        """Error wechselt von positiv zu negativ -> I wird 0."""
        pid = _make_pid(Kp=0.0, Ki=1000.0, zero_cross_reset_enabled=True)

        # Positiver Fehler aufbauen
        _run_cycles(pid, target=10.0, angle=0.0, n=10)
        assert pid.integral_error > 0.0

        # Vorzeichenwechsel
        _run_cycles(pid, target=-1.0, angle=0.0, n=1)

        # Integral muss (fast) 0 sein - nur 1 neuer Zyklus mit kleinem negativem Fehler
        assert abs(pid.integral_error) < 0.02

    def test_no_sign_change_keeps_integral(self):
        """Fehler bleibt positiv -> I wird NICHT zurueckgesetzt."""
        pid = _make_pid(Kp=0.0, Ki=1000.0, zero_cross_reset_enabled=True)

        _run_cycles(pid, target=10.0, angle=0.0, n=10)
        integral_before = pid.integral_error

        _run_cycles(pid, target=5.0, angle=0.0, n=1)

        assert pid.integral_error > integral_before

    def test_disabled_no_reset(self):
        """Feature deaktiviert -> I wird bei Vorzeichenwechsel NICHT zurueckgesetzt."""
        pid = _make_pid(Kp=0.0, Ki=1000.0, zero_cross_reset_enabled=False)

        _run_cycles(pid, target=10.0, angle=0.0, n=10)
        integral_before = pid.integral_error

        _run_cycles(pid, target=-1.0, angle=0.0, n=1)

        # I sollte weiter aufgebaut sein (negativer Beitrag addiert)
        # Aber NICHT auf 0 zurueckgesetzt
        assert pid.integral_error != 0.0
        assert pid.integral_error < integral_before  # Negativer Zyklus reduziert

    def test_zero_error_no_reset(self):
        """Error exakt 0 loest keinen Reset aus (0 hat kein Vorzeichen)."""
        pid = _make_pid(Kp=0.0, Ki=1000.0, zero_cross_reset_enabled=True)

        _run_cycles(pid, target=10.0, angle=0.0, n=10)
        integral_before = pid.integral_error

        _run_cycles(pid, target=0.0, angle=0.0, n=1)

        # Error=0, prev_error>0 -> kein Vorzeichenwechsel (0 > 0 ist False)
        assert pid.integral_error >= integral_before * 0.99


# =================================================================
# 5. Velocity Feedforward
# =================================================================

class TestVelocityFeedforward:
    """Prueft die proaktive Soll-Geschwindigkeits-Kompensation."""

    def test_positive_target_vel_adds_torque(self):
        """Positive Soll-Geschwindigkeit -> zusaetzliches positives Torque."""
        pid = _make_pid(Kp=0.0, vel_ff_enabled=True, Kff=10.0)
        cmd = _run_cycles(pid, target=0.0, angle=0.0, target_vel=100.0)

        assert cmd.ffb.constant_force == pytest.approx(1000)

    def test_negative_target_vel_subtracts_torque(self):
        """Negative Soll-Geschwindigkeit -> negatives Torque."""
        pid = _make_pid(Kp=0.0, vel_ff_enabled=True, Kff=10.0)
        cmd = _run_cycles(pid, target=0.0, angle=0.0, target_vel=-100.0)

        assert cmd.ffb.constant_force == pytest.approx(-1000)

    def test_zero_target_vel_no_contribution(self):
        """Soll-Geschwindigkeit = 0 -> kein FF-Beitrag."""
        pid = _make_pid(Kp=0.0, vel_ff_enabled=True, Kff=10.0)
        cmd = _run_cycles(pid, target=0.0, angle=0.0, target_vel=0.0)

        assert cmd.ffb.constant_force == pytest.approx(0)

    def test_disabled_no_contribution(self):
        """Feature deaktiviert -> kein FF-Beitrag."""
        pid = _make_pid(Kp=0.0, vel_ff_enabled=False, Kff=10.0)
        cmd = _run_cycles(pid, target=0.0, angle=0.0, target_vel=100.0)

        assert cmd.ffb.constant_force == pytest.approx(0)


# =================================================================
# 6. Derivative-on-Measurement
# =================================================================

class TestDerivativeOnMeasurement:
    """Prueft dass D nur auf den Messwert wirkt, nicht auf den Error."""

    def test_dom_uses_wheel_velocity(self):
        """DoM aktiv: D = -Kd * wheel.velocity."""
        pid = _make_pid(Kp=0.0, Kd=100.0, derivative_on_measurement=True)
        cmd = _run_cycles(pid, target=0.0, angle=0.0, velocity=50.0)

        assert cmd.ffb.constant_force == pytest.approx(int(-100.0 * 50.0))

    def test_dom_ignores_target_velocity(self):
        """DoM aktiv: Target-Velocity hat keinen Einfluss auf D-Term."""
        pid = _make_pid(Kp=0.0, Kd=100.0, derivative_on_measurement=True)
        cmd = _run_cycles(pid, target=0.0, angle=0.0, target_vel=200.0, velocity=50.0)

        # D-Term haengt nur von wheel.velocity ab
        assert cmd.ffb.constant_force == pytest.approx(int(-100.0 * 50.0))

    def test_classic_d_uses_error_velocity(self):
        """DoM deaktiviert: D = Kd * (target_vel - wheel_vel)."""
        pid = _make_pid(Kp=0.0, Kd=100.0, derivative_on_measurement=False)
        cmd = _run_cycles(pid, target=0.0, angle=0.0, target_vel=200.0, velocity=50.0)

        assert cmd.ffb.constant_force == pytest.approx(int(100.0 * 150.0))

    def test_dom_no_kick_on_target_change(self):
        """DoM: Sprung im Sollwert erzeugt keinen D-Kick."""
        pid = _make_pid(Kp=0.0, Kd=100.0, derivative_on_measurement=True)

        # Zyklus 1: target_vel = 0
        _run_cycles(pid, target=0.0, angle=0.0, target_vel=0.0, velocity=0.0)

        # Cycle 2: target velocity jump should not kick the D-term.
        cmd = _run_cycles(pid, target=0.0, angle=0.0, target_vel=500.0, velocity=0.0)

        assert cmd.ffb.constant_force == pytest.approx(0)


# =================================================================
# 7. Back-Calculation Anti-Windup
# =================================================================

class TestBackCalcAntiWindup:
    """Prueft das saubere Saturation-Verhalten."""

    def test_no_saturation_no_correction(self):
        """Output unter Limit -> I-Anteil wird nicht korrigiert."""
        pid = _make_pid(Kp=100.0, Ki=100.0, max_output_torque=30000.0, back_calc_enabled=True, Kb=0.8)
        _run_cycles(pid, target=5.0, angle=0.0, n=10)

        # Kein Saturation -> integral waechst normal
        assert pid.integral_error > 0.0

    def test_saturation_limits_integral_vs_unconstrained(self):
        """Back-Calc begrenzt I-Wachstum gegenueber reinem I ohne Windup."""
        # PID MIT Back-Calc
        pid_bc = _make_pid(
            Kp=0.0, Ki=5000.0, max_output_torque=5000.0,
            back_calc_enabled=True, Kb=0.8,
        )
        _run_cycles(pid_bc, target=10.0, angle=0.0, n=50)
        integral_with_bc = pid_bc.integral_error

        # PID OHNE jegliches Windup (I waechst frei)
        pid_free = _make_pid(
            Kp=0.0, Ki=5000.0, max_output_torque=999999.0,
            back_calc_enabled=False,
        )
        _run_cycles(pid_free, target=10.0, angle=0.0, n=50)
        integral_free = pid_free.integral_error

        # Back-Calc muss den I-Anteil deutlich einschraenken
        assert integral_with_bc < integral_free

    def test_hard_clamp_without_back_calc(self):
        """Hard clamp: I-term is bounded by max_output_torque when back-calc is disabled."""
        pid = _make_pid(
            Kp=0.0, Ki=10000.0, max_output_torque=5000.0,
            back_calc_enabled=False,
        )
        _run_cycles(pid, target=100.0, angle=0.0, n=100)

        i_term = pid.cfg.Ki * pid.integral_error
        assert i_term == pytest.approx(5000.0, abs=1.0)

    def test_back_calc_recovers_after_saturation(self):
        """Nach Saturation-Ende erholt sich der I-Anteil schnell."""
        pid = _make_pid(
            Kp=1000.0, Ki=5000.0, max_output_torque=5000.0,
            back_calc_enabled=True, Kb=0.8,
        )
        # Saturation erzwingen
        _run_cycles(pid, target=100.0, angle=0.0, n=20)
        integral_saturated = pid.integral_error

        # Fehler verschwindet -> I muss sich abbauen
        _run_cycles(pid, target=0.0, angle=0.0, n=20)

        assert abs(pid.integral_error) < abs(integral_saturated)


# =================================================================
# Feature-Kombination (Smoke Tests)
# =================================================================

class TestFeatureCombination:
    """Prueft dass alle Features gleichzeitig aktiv funktionieren."""

    def test_all_features_active_no_crash(self):
        """Alle 7 Features aktiv: Kein Crash nach 100 Zyklen."""
        pid = PidAngleController(cfg=PIDConfig(
            Kp=1000.0, Ki=2200.0, Kd=55.0,
            friction_ff_enabled=True,
            conditional_integration_enabled=True,
            rate_limit_enabled=True,
            zero_cross_reset_enabled=True,
            vel_ff_enabled=True,
            derivative_on_measurement=True,
            back_calc_enabled=True,
        ))
        for i in range(100):
            ctx = _make_ctx(
                target=45.0 * math.sin(i * 0.1),
                angle=40.0 * math.sin(i * 0.1 - 0.2),
                target_vel=45.0 * 0.1 * math.cos(i * 0.1),
                velocity=40.0 * 0.1 * math.cos(i * 0.1 - 0.2),
            )
            cmd = pid.calculate(ctx)
            assert abs(cmd.ffb.constant_force) <= 30000

    def test_all_features_disabled_is_pure_pid(self):
        """Alle Features deaktiviert: Identisch zum reinen PID."""
        pid = _make_pid(Kp=1000.0, Ki=0.0, Kd=0.0)
        cmd = _run_cycles(pid, target=10.0, angle=0.0)

        assert cmd.ffb.constant_force == pytest.approx(10000)

    def test_output_always_within_bounds(self):
        """Bei extremen Inputs: Output bleibt im sicheren Bereich."""
        pid = PidAngleController(cfg=PIDConfig(max_output_torque=15000.0))

        extreme_cases = [
            (540.0, -540.0),    # Maximalfehler
            (-540.0, 540.0),    # Maximalfehler negativ
            (0.0, 0.0),         # Kein Fehler
            (0.1, 0.0),         # Minimaler Fehler
        ]

        for target, angle in extreme_cases:
            ctx = _make_ctx(target=target, angle=angle)
            cmd = pid.calculate(ctx)
            assert abs(cmd.ffb.constant_force) <= 15000, \
                f"target={target}, angle={angle}: output={cmd.ffb.constant_force}"

# =================================================================
# SteeringTargetMode: effective_target_angle / effective_target_velocity
# =================================================================

class TestSteeringTargetModeEffectiveValues:
    """Testet dass der PID ausschliesslich effective_target_angle/velocity verwendet und raw-Werte ignoriert."""

    def test_effective_angle_overrides_raw(self):
        """PID soll effective_target_angle nutzen, nicht target_angle."""
        pid = _make_pid(Kp=1000.0)
        ctx = _make_ctx(target=90.0, angle=0.0)
        # Simulate orchestrator clamping effective to 60 deg (MINOR_MOVEMENT)
        ctx.sim.effective_target_angle = 60.0
        cmd = pid.calculate(ctx)
        # Error should be 60 - 0 = 60 -> torque = 60 * 1000 = 60000 -> clamped to 30000
        assert cmd.ffb.constant_force == pytest.approx(30000)

    def test_no_movement_mode_zero_torque_at_rest(self):
        """NO_MOVEMENT: Rad bereits bei 0 -> kein Torque."""
        pid = _make_pid(Kp=1000.0)
        ctx = _make_ctx(target=90.0, angle=0.0)
        ctx.sim.effective_target_angle = 0.0   # NO_MOVEMENT clamped to 0
        ctx.sim.effective_target_velocity = 0.0
        cmd = pid.calculate(ctx)
        assert cmd.ffb.constant_force == pytest.approx(0)

    def test_no_movement_mode_nonzero_raw_vel_ignored(self):
        """NO_MOVEMENT: Grosse raw velocity -> kein vel-FF weil effective = 0."""
        pid = _make_pid(Kp=0.0, Kd=0.0, vel_ff_enabled=True, Kff=100.0)
        ctx = _make_ctx(target=0.0, angle=0.0, target_vel=500.0)
        ctx.sim.effective_target_velocity = 0.0  # NO_MOVEMENT zeroed
        cmd = pid.calculate(ctx)
        assert cmd.ffb.constant_force == pytest.approx(0)

    def test_minor_movement_clamped_angle_zero_velocity(self):
        """MINOR_MOVEMENT saturated (beyond limit): effective_target_velocity=0 -> no vel-FF."""
        pid = _make_pid(Kp=0.0, Kd=0.0, vel_ff_enabled=True, Kff=100.0)
        # raw sim turning at 200 deg/s but position beyond clamped limit
        ctx = _make_ctx(target=80.0, angle=60.0, target_vel=200.0)
        ctx.sim.effective_target_angle = 60.0   # clamped at limit (raw 80 > limit 60)
        ctx.sim.effective_target_velocity = 0.0  # zero when raw > limit
        cmd = pid.calculate(ctx)
        # No P-error (60-60=0), no vel FF (0), result = 0
        assert cmd.ffb.constant_force == pytest.approx(0)

    def test_minor_movement_within_limit_passes_velocity(self):
        """MINOR_MOVEMENT not saturated: effective_velocity = raw velocity."""
        pid = _make_pid(Kp=0.0, Kd=0.0, vel_ff_enabled=True, Kff=10.0)
        ctx = _make_ctx(target=30.0, angle=30.0, target_vel=100.0)
        ctx.sim.effective_target_angle = 30.0   # within limit, no clamp
        ctx.sim.effective_target_velocity = 100.0  # passes through
        cmd = pid.calculate(ctx)
        assert cmd.ffb.constant_force == pytest.approx(int(10.0 * 100.0))

    def test_classic_d_uses_effective_target_velocity(self):
        """DoM deaktiviert: D = Kd * (effective_target_vel - wheel_vel)."""
        pid = _make_pid(Kp=0.0, Kd=100.0, derivative_on_measurement=False)
        ctx = _make_ctx(target=0.0, angle=0.0, target_vel=500.0, velocity=50.0)
        # effective velocity set to 0 (e.g. MINOR_MOVEMENT saturated)
        ctx.sim.effective_target_velocity = 0.0
        cmd = pid.calculate(ctx)
        # D = 100 * (0 - 50) = -5000
        assert cmd.ffb.constant_force == pytest.approx(int(100.0 * -50.0))


def test_pid_publishes_its_telemetry_columns():
    """The keys become ``dbg_<key>`` columns in ``telemetry.csv``."""
    ctx = ControlLoopContext()
    PidAngleController(cfg=PIDConfig()).calculate(ctx)

    assert list(ctx.strategy_debug) == [
        "error_angle", "effective_target_angle", "effective_target_velocity", "p_term", "i_term",
        "d_term_raw", "d_term", "d_fade", "ff_vel_term", "ff_friction_term", "raw_output",
        "clamped_output", "integral_error", "is_saturated", "rate_limited", "zero_cross_fired",
        "cond_int_active",
    ]
