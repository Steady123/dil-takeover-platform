"""Tests fuer LoopTimer und Weitergabe von measured_dt in den ControlLoop."""
import time

import pytest

from application.app_builder import SessionComponents
from application.control_loop import ControlLoop
from config.run_profile import ManeuverType, RunProfile
from config.run_profile.algorithm_configs import (
    PIDConfig,
    ScheduledSteeringFeelConfig,
    ThresholdDetectorConfig,
)
from config.system_config import SystemConfig
from core.context import ControlLoopContext
from domain.algorithms.steering_control.pid_angle_controller import PidAngleController
from domain.algorithms.steering_feel.scheduled_steering_feel_model import ScheduledSteeringFeelModel
from domain.algorithms.takeover_detection.threshold_takeover_model import ThresholdTakeoverModel
from domain.orchestration.steering_orchestrator import SteeringOrchestrator
from infrastructure.hardware.mock import MockWheel
from infrastructure.safety.watchdog import SafetyWatchdog
from infrastructure.simulator.carmaker.mock import MockCarMakerParametric
from infrastructure.telemetry.data_logger import DataLogger
from infrastructure.timing import LoopTimer

# =================================================================
# LoopTimer Unit-Tests
# =================================================================

class TestLoopTimerMeasuredDt:
    """Prueft dass measured_dt die echte Zykluszeit misst."""

    def test_busy_wait_tail_adapts_to_target_period(self):
        assert LoopTimer(target_hz=100).busy_wait_tail_s == pytest.approx(0.002)
        assert LoopTimer(target_hz=200).busy_wait_tail_s == pytest.approx(0.002)
        assert LoopTimer(target_hz=500).busy_wait_tail_s == pytest.approx(0.001)
        assert LoopTimer(target_hz=1000).busy_wait_tail_s == pytest.approx(0.0005)
        assert LoopTimer(target_hz=1000).busy_wait_tail_s < LoopTimer(
            target_hz=1000
        ).target_dt

    def test_default_frequency_uses_system_config(self, monkeypatch):
        monkeypatch.setattr(SystemConfig, "LOOP_HZ", 200)
        assert LoopTimer().target_dt == pytest.approx(0.005)

    def test_invalid_frequency_or_busy_wait_tail_is_rejected(self):
        with pytest.raises(ValueError, match="target_hz must be positive"):
            LoopTimer(target_hz=0)
        with pytest.raises(ValueError, match="busy_wait_tail_s must be non-negative"):
            LoopTimer(busy_wait_tail_s=-0.001)

    def test_first_tick_returns_target_dt(self):
        """Erster Zyklus: measured_dt = target_dt (kein Vorgaenger)."""
        timer = LoopTimer(target_hz=100)
        timer.tick_start()
        assert timer.measured_dt == pytest.approx(0.01, abs=0.001)

    def test_measured_dt_tracks_real_time(self):
        """measured_dt muss der echten Wartezeit entsprechen."""
        timer = LoopTimer(target_hz=100)

        timer.tick_start()
        time.sleep(0.015)  # 15ms statt 10ms
        timer.tick_end()

        timer.tick_start()
        dt = timer.measured_dt

        # dt muss ~15ms sein (Deadline war ueberschritten, kein Sleep)
        assert dt > 0.010
        assert dt < 0.025

    def test_measured_dt_stable_over_cycles(self):
        """Ueber 20 Zyklen muss dt stabil um target_dt schwanken."""
        timer = LoopTimer(target_hz=200)  # 5ms Zyklen (schnell fuer Tests)
        dts = []

        for _ in range(22):
            timer.tick_start()
            dts.append(timer.measured_dt)
            # Simuliere minimale Arbeit
            _ = sum(range(100))
            timer.tick_end()

        # Erste 2 Zyklen ignorieren (Warmup)
        stable_dts = dts[2:]

        avg_dt = sum(stable_dts) / len(stable_dts)
        assert avg_dt == pytest.approx(0.005, abs=0.002)

        # Kein einzelner Zyklus darf absurd abweichen (>3x target)
        for dt in stable_dts:
            assert dt < 0.015, f"dt={dt:.4f}s ist >3x target"

    def test_deadline_miss_counted(self):
        """Zu langsame Zyklen muessen als Deadline-Miss gezaehlt werden."""
        timer = LoopTimer(target_hz=1000)  # 1ms - absichtlich eng

        for _ in range(10):
            timer.tick_start()
            time.sleep(0.005)  # 5ms >> 1ms target
            timer.tick_end()

        assert timer.deadline_misses > 0
        assert timer.total_ticks == 10

    def test_miss_rate_calculation(self):
        """miss_rate_pct muss korrekt berechnet werden."""
        timer = LoopTimer(target_hz=100)
        assert timer.miss_rate_pct == 0.0  # Keine Ticks -> 0%

    def test_no_cascading_misses_after_single_overrun(self, monkeypatch):
        """Ein einzelner Overrun darf keine Kaskade von Folge-Misses ausloesen."""
        import infrastructure.timing as _timing_mod

        # Fake clock: a mutable box so the closures can advance it.
        clock = [0.0]

        def fake_perf_counter() -> float:
            return clock[0]

        def fake_sleep(seconds: float) -> None:
            clock[0] += seconds

        monkeypatch.setattr(_timing_mod.time, "perf_counter", fake_perf_counter)
        monkeypatch.setattr(_timing_mod.time, "sleep", fake_sleep)

        # 100 Hz (10 ms target). busy_wait_tail_s=0 so _precise_sleep only
        # calls time.sleep() and the fake clock advances predictably.
        timer = LoopTimer(target_hz=100, busy_wait_tail_s=0.0)

        # --- Cycle 1: deliberate overrun ---
        # tick_start at t=0 → _next_deadline = 0.01
        timer.tick_start()
        clock[0] = 0.025  # simulate 25 ms of work (>> 10 ms target)
        timer.tick_end()  # 0.025 > 0.01 → miss; _next_deadline realigned to 0.035

        # Ensure the intentional overrun was actually counted as a miss
        # before verifying that no further cycles miss after realignment.
        assert timer.deadline_misses == 1, (
            "Expected exactly one miss after the deliberate overrun, "
            f"got {timer.deadline_misses}"
        )

        # --- Cycles 2-6: zero-work cycles → should NOT miss after realignment ---
        misses_before = timer.deadline_misses
        for _ in range(5):
            timer.tick_start()
            # No work: clock stays where fake_sleep left it after the previous tick.
            timer.tick_end()

        misses_after = timer.deadline_misses
        # The 5 normal cycles must not produce additional misses.
        assert misses_after == misses_before, (
            f"Cascading misses detected: {misses_after - misses_before} extra "
            f"miss(es) after a single overrun"
        )

    def test_late_sleep_wakeup_counts_miss_and_realigns(self, monkeypatch):
        import infrastructure.timing as _timing_mod

        clock = [0.0]
        sleep_calls = 0

        def fake_perf_counter() -> float:
            return clock[0]

        def fake_sleep(seconds: float) -> None:
            nonlocal sleep_calls
            sleep_calls += 1
            clock[0] += seconds + (0.0002 if sleep_calls == 1 else 0.0)

        monkeypatch.setattr(_timing_mod.time, "perf_counter", fake_perf_counter)
        monkeypatch.setattr(_timing_mod.time, "sleep", fake_sleep)
        timer = LoopTimer(target_hz=1000, busy_wait_tail_s=0.0)

        timer.tick_start()
        timer.tick_end()

        assert timer.deadline_misses == 1
        assert timer._next_deadline == pytest.approx(0.0022)

        timer.tick_start()
        timer.tick_end()

        assert timer.deadline_misses == 1


# =================================================================
# Derivative Accuracy: dt-Fehler -> Velocity-Fehler
# =================================================================

# =================================================================
# Integration: ControlLoop.step() setzt context.dt korrekt
# =================================================================

class TestControlLoopDtIntegration:
    """Prueft den vollstaendigen Pfad: LoopTimer -> context.dt -> MockWheel/Router/Watchdog."""

    @staticmethod
    def _make_components() -> SessionComponents:
        """Baut minimale SessionComponents fuer den Integrationstest."""
        wheel = MockWheel(sine_test_mode=True)
        simulator = MockCarMakerParametric(
            maneuver=ManeuverType.SINE,
            amplitude_deg=45.0,
            vehicle_speed_kmh=80.0,
        )
        orchestrator = SteeringOrchestrator(
            takeover_strategy=ThresholdTakeoverModel(cfg=ThresholdDetectorConfig(
                startup_grace_cycles=0,
                max_vel_error_deg_s=150.0,  # the mock wheel lags behind; no takeover wanted
                hard_enter_cycles=1,
                hard_exit_cycles=1,
                soft_enter_cycles=1,
                soft_exit_cycles=1,
            )),
            auto_control_strategy=PidAngleController(cfg=PIDConfig()),
            steering_feel_strategy=ScheduledSteeringFeelModel(cfg=ScheduledSteeringFeelConfig()),
        )
        profile = RunProfile()
        return SessionComponents(
            wheel=wheel,
            simulator=simulator,
            orchestrator=orchestrator,
            context=ControlLoopContext(),
            logger=DataLogger(),
            profile=profile,
            watchdog=SafetyWatchdog(),
        )

    def test_context_dt_set_by_loop(self):
        """Nach step() muss context.dt dem LoopTimer.measured_dt entsprechen."""
        components = self._make_components()
        loop = ControlLoop(components)

        # Ersten Zyklus ausfuehren
        loop._timer.tick_start()
        loop.step()

        # context.dt muss dem Timer-Wert entsprechen
        assert components.context.dt == loop._timer.measured_dt

    def test_context_dt_positive_after_steps(self):
        """context.dt muss nach mehreren Zyklen positiv und realistisch sein."""
        components = self._make_components()
        loop = ControlLoop(components)

        for _ in range(10):
            loop._timer.tick_start()
            loop.step()
            loop._timer.tick_end()

        dt = components.context.dt
        assert dt > 0.0
        assert dt < 0.1  # Kein absurder Wert (max 100ms)

    def test_context_dt_not_overwritten_by_mock_wheel(self):
        """MockWheel darf context.dt NICHT mehr ueberschreiben."""
        components = self._make_components()
        loop = ControlLoop(components)

        # Timer setzt context.dt auf measured_dt
        loop._timer.tick_start()
        expected_dt = loop._timer.measured_dt
        components.context.dt = expected_dt

        # MockWheel.update_context() darf dt nicht aendern
        components.wheel.update_context(components.context)

        assert components.context.dt == expected_dt