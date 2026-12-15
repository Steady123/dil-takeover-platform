"""TorqueEstimator Unit Tests.

Deterministisch: Context-Felder werden direkt gesetzt, kein Hardware-Zugriff.
"""
import math

import pytest

from core.context import ControlLoopContext
from core.enums import SystemState
from domain.algorithms.takeover_detection.threshold_takeover_model import ThresholdTakeoverModel
from domain.algorithms.takeover_detection.torque_estimator import TorqueEstimator

# =================================================================
# Helper
# =================================================================

def _make_estimator(**kwargs) -> TorqueEstimator:
    """Erzeugt einen TorqueEstimator mit angepassten Parametern."""
    return TorqueEstimator(**kwargs)


def _make_ctx(
    angle: float = 0.0,
    velocity: float = 0.0,
    acceleration: float = 0.0,
    target_angle: float = 0.0,
    target_velocity: float = 0.0,
    dt: float = 0.01,
) -> ControlLoopContext:
    """Erzeugt einen ControlLoopContext mit vorgegebenen Werten."""
    ctx = ControlLoopContext()
    ctx.dt = dt
    ctx.wheel.angle = angle
    ctx.wheel.velocity = velocity
    ctx.wheel.acceleration = acceleration
    ctx.sim.effective_target_angle = target_angle
    ctx.sim.effective_target_velocity = target_velocity
    return ctx


# =================================================================
# Grundfunktionen
# =================================================================

class TestTorqueEstimatorBasics:
    """Prueft Grundfunktionalitaet des Schaetzers."""

    def test_zero_at_perfect_tracking(self):
        """Kein Fehler, keine Beschleunigung -> Schaetzung bleibt 0."""
        est = _make_estimator()
        ctx = _make_ctx()  # alle Felder = 0
        result = est.estimate(ctx)
        assert result == 0.0
        assert ctx.wheel.torque_estimate == 0.0

    def test_returns_float(self):
        """estimate() gibt immer einen Float zurueck."""
        est = _make_estimator()
        ctx = _make_ctx()
        result = est.estimate(ctx)
        assert isinstance(result, float)

    def test_updates_context_torque_estimate(self):
        """estimate() schreibt den Wert in context.wheel.torque_estimate."""
        est = _make_estimator()
        ctx = _make_ctx(angle=10.0, target_angle=0.0)
        est.estimate(ctx)
        assert ctx.wheel.torque_estimate != 0.0

    def test_reset_clears_filter_state(self):
        """reset_state() setzt den internen Filter auf 0 zurueck."""
        est = _make_estimator(tau=0.5)  # langer Filter -> langsame Konvergenz
        ctx = _make_ctx(angle=50.0, target_angle=0.0)

        # Filter aufwaermen
        for _ in range(10):
            est.estimate(ctx)

        assert abs(ctx.wheel.torque_estimate) > 0.0

        est.reset_state()
        # Nach Reset: naechster Zyklus startet von 0
        ctx2 = _make_ctx()
        result = est.estimate(ctx2)
        assert result == pytest.approx(0.0, abs=1e-9)


# =================================================================
# Deadband
# =================================================================

class TestDeadband:
    """Prueft Totzonenlogik fuer Winkel- und Geschwindigkeitsfehler."""

    def test_angle_error_below_deadband_is_suppressed(self):
        """Winkelfehler unter deadband_deg -> Schaetzung = 0."""
        est = _make_estimator(deadband_deg=5.0)
        ctx = _make_ctx(angle=4.9, target_angle=0.0)
        result = est.estimate(ctx)
        assert result == pytest.approx(0.0)

    def test_angle_error_at_deadband_is_not_suppressed(self):
        """Winkelfehler exakt gleich deadband_deg -> nicht unterdrueckt, da nur < gilt."""
        est = _make_estimator(deadband_deg=5.0)
        ctx = _make_ctx(angle=5.0, target_angle=0.0)
        # |5.0| < 5.0 is False, so the boundary value is NOT suppressed
        result = est.estimate(ctx)
        assert result != pytest.approx(0.0)

    def test_angle_error_above_deadband_contributes(self):
        """Winkelfehler ueber deadband_deg -> positive Schaetzung."""
        est = _make_estimator(deadband_deg=2.0, conflict_angle_gain=10.0,
                               conflict_vel_gain=0.0, accel_gain=0.0, tau=0.0)
        ctx = _make_ctx(angle=5.0, target_angle=0.0, dt=0.01)
        # tau=0 -> alpha=1 -> kein Filter, direkter Durchgriff
        result = est.estimate(ctx)
        assert result == pytest.approx(5.0 * 10.0, rel=0.01)

    def test_vel_error_below_deadband_suppressed(self):
        """Geschwindigkeitsfehler unter deadband_vel_deg_s -> 0."""
        est = _make_estimator(deadband_vel_deg_s=30.0, conflict_vel_gain=5.0,
                               conflict_angle_gain=0.0, accel_gain=0.0, tau=0.0)
        ctx = _make_ctx(velocity=29.0, target_velocity=0.0, dt=0.01)
        result = est.estimate(ctx)
        assert result == pytest.approx(0.0)

    def test_vel_error_above_deadband_contributes(self):
        """Geschwindigkeitsfehler ueber Totzone -> Beitrag zum Schaetzer."""
        est = _make_estimator(deadband_vel_deg_s=20.0, conflict_vel_gain=1.0,
                               conflict_angle_gain=0.0, accel_gain=0.0, tau=0.0)
        ctx = _make_ctx(velocity=50.0, target_velocity=0.0, dt=0.01)
        result = est.estimate(ctx)
        assert result == pytest.approx(50.0, rel=0.01)


# =================================================================
# Signal-Richtung
# =================================================================

class TestSignDirection:
    """Prueft Vorzeichen-Konvention des Schaetzers."""

    def test_positive_angle_conflict_gives_positive_estimate(self):
        """Fahrer dreht Rad weg vom Ziel in positive Richtung -> positiv."""
        est = _make_estimator(conflict_angle_gain=10.0, conflict_vel_gain=0.0,
                               accel_gain=0.0, tau=0.0, deadband_deg=0.0)
        ctx = _make_ctx(angle=20.0, target_angle=0.0, dt=0.01)
        result = est.estimate(ctx)
        assert result > 0.0

    def test_negative_angle_conflict_gives_negative_estimate(self):
        """Fahrer dreht Rad weg vom Ziel in negative Richtung -> negativ."""
        est = _make_estimator(conflict_angle_gain=10.0, conflict_vel_gain=0.0,
                               accel_gain=0.0, tau=0.0, deadband_deg=0.0)
        ctx = _make_ctx(angle=-20.0, target_angle=0.0, dt=0.01)
        result = est.estimate(ctx)
        assert result < 0.0

    def test_acceleration_sign_preserved(self):
        """Beschleunigung in positive Richtung (ueber Noise-Floor) -> positiver Beitrag."""
        est = _make_estimator(conflict_angle_gain=0.0, conflict_vel_gain=0.0,
                               accel_gain=1.0, accel_noise_floor_deg_s2=0.0,
                               tau=0.0, deadband_deg=0.0, deadband_vel_deg_s=0.0)
        ctx = _make_ctx(acceleration=100.0, dt=0.01)
        result = est.estimate(ctx)
        assert result > 0.0

    def test_acceleration_noise_floor_suppresses_small_accel(self):
        """Beschleunigung unter noise_floor -> kein Beitrag."""
        est = _make_estimator(conflict_angle_gain=0.0, conflict_vel_gain=0.0,
                               accel_gain=1.0, accel_noise_floor_deg_s2=100.0,
                               tau=0.0, deadband_deg=0.0, deadband_vel_deg_s=0.0)
        ctx = _make_ctx(acceleration=80.0, dt=0.01)
        result = est.estimate(ctx)
        assert result == pytest.approx(0.0)


# =================================================================
# Low-Pass-Filter
# =================================================================

class TestLowPassFilter:
    """Prueft Filtereigenschaften des Schaetzers."""

    def test_filter_starts_at_zero(self):
        """Erstes Ergebnis aus dem Null-Zustand liegt unter dem Raw-Wert."""
        est = _make_estimator(tau=0.1, conflict_angle_gain=10.0,
                               conflict_vel_gain=0.0, accel_gain=0.0,
                               deadband_deg=0.0)
        # raw = 10 * 20 = 200, aber Filter laesst nur alpha * raw durch
        ctx = _make_ctx(angle=20.0, target_angle=0.0, dt=0.01)
        result = est.estimate(ctx)
        alpha = 0.01 / (0.1 + 0.01)
        assert result == pytest.approx(alpha * 200.0, rel=0.01)

    def test_filter_converges_to_steady_state(self):
        """Nach vielen Zyklen konvergiert der Filter zum Raw-Wert."""
        est = _make_estimator(tau=0.05, conflict_angle_gain=10.0,
                               conflict_vel_gain=0.0, accel_gain=0.0,
                               deadband_deg=0.0)
        ctx = _make_ctx(angle=10.0, target_angle=0.0, dt=0.01)
        expected_raw = 10.0 * 10.0  # 100

        for _ in range(100):
            est.estimate(ctx)

        assert ctx.wheel.torque_estimate == pytest.approx(expected_raw, rel=0.01)

    def test_tau_zero_gives_direct_passthrough(self):
        """tau=0 (oder sehr klein) -> nahezu direkter Durchgriff."""
        est = _make_estimator(tau=0.0, conflict_angle_gain=5.0,
                               conflict_vel_gain=0.0, accel_gain=0.0,
                               deadband_deg=0.0)
        ctx = _make_ctx(angle=8.0, target_angle=0.0, dt=0.01)
        result = est.estimate(ctx)
        # alpha = 0.01 / (0.0 + 0.01) = 1.0
        assert result == pytest.approx(5.0 * 8.0, rel=0.001)

    def test_longer_tau_slows_response(self):
        """Groessere tau -> langsamere Reaktion auf Sprung."""
        est_fast = _make_estimator(tau=0.01, conflict_angle_gain=10.0,
                                    conflict_vel_gain=0.0, accel_gain=0.0,
                                    deadband_deg=0.0)
        est_slow = _make_estimator(tau=0.5, conflict_angle_gain=10.0,
                                    conflict_vel_gain=0.0, accel_gain=0.0,
                                    deadband_deg=0.0)
        ctx = _make_ctx(angle=20.0, target_angle=0.0, dt=0.01)
        # Erster Zyklus nach Sprung
        fast_result = est_fast.estimate(ctx)
        slow_result = est_slow.estimate(ctx)
        assert fast_result > slow_result


# =================================================================
# Integration mit TorqueEstimator-Kanal im ThresholdTakeoverModel
# =================================================================

class TestTorqueEstimatorInDetector:
    """Prueft den Torque-Kanal im ThresholdTakeoverModel."""

    def test_torque_channel_disabled_by_default(self):
        """torque_hard_threshold=0.0 (Standard): Kanal ist deaktiviert."""
        from core.enums import SystemState
        from domain.algorithms.takeover_detection.threshold_takeover_model import ThresholdTakeoverModel

        det = ThresholdTakeoverModel(
            startup_grace_cycles=0,
            # Raise angle-based thresholds so only the torque channel is exercised
            max_angle_error_abs_deg=100.0,
            max_angle_error_deg=100.0,
            # Estimator: angle_gain=50 with 8 deg error -> 400 units
            estimator_angle_gain=50.0,
            estimator_vel_gain=0.0,
            estimator_accel_gain=0.0,
            estimator_tau=0.0,
            estimator_deadband_deg=0.0,
            hard_enter_cycles=1,
            hard_exit_cycles=1,
            soft_enter_cycles=1,
            soft_exit_cycles=1,
        )

        ctx = ControlLoopContext()
        ctx.flags.system_state = SystemState.AUTOMATED_DRIVING
        ctx.wheel.angle = 8.0
        ctx.sim.effective_target_angle = 0.0
        ctx.dt = 0.01

        det.evaluate(ctx)

        # Trotz hoher geschaetzter Torque: Kanal per Default deaktiviert -> kein HARD
        assert ctx.flags.takeover_detected is False

    def test_torque_channel_triggers_hard_when_enabled(self):
        """torque_hard_threshold > 0 und |estimate| > threshold -> HARD."""
        from core.enums import SystemState, TakeoverLevel
        from domain.algorithms.takeover_detection.threshold_takeover_model import ThresholdTakeoverModel

        det = ThresholdTakeoverModel(
            startup_grace_cycles=0,
            torque_hard_threshold=300.0,
            # Raise abs-angle limit so ABS_ANGLE does not fire first
            max_angle_error_abs_deg=100.0,
            max_angle_error_deg=100.0,
            # Estimator: angle_gain=50 with 8 deg error -> 400 units > 300 threshold
            estimator_angle_gain=50.0,
            estimator_vel_gain=0.0,
            estimator_accel_gain=0.0,
            estimator_tau=0.0,
            estimator_deadband_deg=0.0,
            hard_enter_cycles=1,
            hard_exit_cycles=1,
            soft_enter_cycles=1,
            soft_exit_cycles=1,
        )

        ctx = ControlLoopContext()
        ctx.flags.system_state = SystemState.AUTOMATED_DRIVING
        ctx.wheel.angle = 8.0
        ctx.sim.effective_target_angle = 0.0
        ctx.dt = 0.01

        det.evaluate(ctx)

        assert ctx.flags.takeover_detected is True
        assert ctx.flags.takeover_reason == "TORQUE_OVERRIDE"
        assert ctx.flags.takeover_level == TakeoverLevel.HARD

    def test_torque_channel_below_threshold_no_trigger(self):
        """|estimate| unter threshold -> kein HARD durch Torque-Kanal."""
        from core.enums import SystemState
        from domain.algorithms.takeover_detection.threshold_takeover_model import ThresholdTakeoverModel

        det = ThresholdTakeoverModel(
            startup_grace_cycles=0,
            torque_hard_threshold=1000.0,
            estimator_angle_gain=10.0,
            estimator_vel_gain=0.0,
            estimator_accel_gain=0.0,
            estimator_tau=0.0,
            estimator_deadband_deg=0.0,
            hard_enter_cycles=1,
            hard_exit_cycles=1,
            soft_enter_cycles=1,
            soft_exit_cycles=1,
        )

        ctx = ControlLoopContext()
        ctx.flags.system_state = SystemState.AUTOMATED_DRIVING
        ctx.wheel.angle = 5.0   # 5 * 10 = 50, weit unter 1000
        ctx.sim.effective_target_angle = 0.0
        ctx.dt = 0.01

        det.evaluate(ctx)
        assert ctx.flags.takeover_detected is False


# =================================================================
# Estimate while the takeover detector is inactive
# =================================================================

class TestEstimateOutsideAutomatedDriving:
    """The context holds 0.0 in every cycle in which the estimator does not run."""

    @staticmethod
    def _active_context(detector: ThresholdTakeoverModel) -> ControlLoopContext:
        """Return a context with a non-zero estimate from one RE_ENGAGING cycle."""
        ctx = _make_ctx(angle=8.0)
        ctx.flags.system_state = SystemState.RE_ENGAGING
        detector.evaluate(ctx)
        assert ctx.wheel.torque_estimate != 0.0
        return ctx

    @pytest.mark.parametrize("state", [
        SystemState.IDLE,
        SystemState.MANUAL_DRIVING,
        SystemState.DRIVER_OVERRIDE,
        SystemState.FAULT,
    ])
    def test_zero_outside_automated_states(self, state):
        detector = ThresholdTakeoverModel()
        ctx = self._active_context(detector)

        ctx.flags.system_state = state
        detector.evaluate(ctx)

        assert ctx.wheel.torque_estimate == 0.0

    def test_zero_during_grace_period(self):
        detector = ThresholdTakeoverModel(startup_grace_cycles=2)
        ctx = self._active_context(detector)

        ctx.flags.system_state = SystemState.AUTOMATED_DRIVING
        for _ in range(2):
            detector.evaluate(ctx)
            assert ctx.wheel.torque_estimate == 0.0

        detector.evaluate(ctx)
        assert ctx.wheel.torque_estimate != 0.0

    @pytest.mark.parametrize("state", [SystemState.AUTOMATED_DRIVING, SystemState.RE_ENGAGING])
    def test_active_cycles_match_the_estimator(self, state):
        """Clearing the context value must not disturb the low-pass filter."""
        detector = ThresholdTakeoverModel(startup_grace_cycles=0)
        reference = _make_estimator(
            accel_noise_floor_deg_s2=detector.estimator_accel_noise_floor_deg_s2,
        )
        ctx = _make_ctx(angle=8.0)
        ctx.flags.system_state = state

        for _ in range(5):
            detector.evaluate(ctx)
            assert ctx.wheel.torque_estimate == reference.estimate(_make_ctx(angle=8.0)) != 0.0
