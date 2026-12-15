"""Debounce, hysteresis, and stale-latch takeover tests."""
from tests.domain._takeover_shared import (
    ControlLoopContext,
    SystemState,
    TakeoverLevel,
    _make_detector,
)


class TestAccelOverrideOutput:
    """Prueft sim_accel_override nach Hard Takeover."""

    def test_hard_takeover_clears_override(self, settled_router):
        """Hard Takeover: sim_accel_override = None."""
        router, context = settled_router

        # 3 brake cycles to latch HARD and enter DRIVER_OVERRIDE
        command = None
        for _ in range(3):
            context.reset_flags()
            context.pedals.brake = 0.50
            context.sim.status = 1
            context.sim.is_active = True
            command = router.step(context)

        assert command.sim_accel_override is None

# =================================================================
# Debounce Tests
# =================================================================

class TestDebounceHard:
    """Prueft das Debounce-Verhalten des HARD-Kanals."""

    def test_hard_triggered_at_enter_cycles(self, automated_context):
        """Genau hard_enter_cycles Zyklen -> Einrasten."""
        detector = _make_detector(hard_enter_cycles=3)
        automated_context.pedals.brake = 0.50

        for i in range(3):
            automated_context.flags.reset()
            detector.evaluate(automated_context)

        assert automated_context.flags.takeover_detected is True
        assert automated_context.flags.takeover_level == TakeoverLevel.HARD
        assert automated_context.flags.takeover_reason == "BRAKE_PEDAL"

    def test_hard_released_at_exit_cycles(self, automated_context):
        """Genau hard_exit_cycles nicht-HARD-Zyklen -> Freigabe."""
        detector = _make_detector(hard_enter_cycles=1, hard_exit_cycles=3)

        # Einrasten
        automated_context.pedals.brake = 0.50
        detector.evaluate(automated_context)
        assert detector._hard_debounce.latched is True

        # Exakt exit_cycles Zyklen ohne Signal
        for _ in range(3):
            automated_context.flags.reset()
            automated_context.pedals.brake = 0.0
            detector.evaluate(automated_context)

        assert automated_context.flags.takeover_detected is False
        assert automated_context.flags.takeover_level == TakeoverLevel.NONE
        assert detector._hard_debounce.latched is False

    def test_instant_detection_with_default_enter_cycles(self, automated_context):
        """``hard_enter_cycles=1``: einrasten in einem Zyklus."""
        detector = _make_detector(hard_enter_cycles=1)
        automated_context.pedals.brake = 0.20
        detector.evaluate(automated_context)

        assert automated_context.flags.takeover_detected is True

    def test_instant_release_with_default_exit_cycles(self, automated_context):
        """``hard_exit_cycles=1``: freigabe in einem Zyklus."""
        detector = _make_detector(hard_enter_cycles=1, hard_exit_cycles=1)

        # Einrasten
        automated_context.pedals.brake = 0.20
        detector.evaluate(automated_context)
        assert automated_context.flags.takeover_detected is True

        # Sofortige Freigabe
        automated_context.flags.reset()
        automated_context.pedals.brake = 0.0
        detector.evaluate(automated_context)
        assert automated_context.flags.takeover_detected is False

    def test_debounce_latches_after_three_cycles(self, automated_context):
        """``hard_enter_cycles=3`` latches after 3 sustained cycles."""
        detector = _make_detector(hard_enter_cycles=3, hard_exit_cycles=10)

        for _ in range(3):
            automated_context.flags.reset()
            automated_context.pedals.brake = 0.20
            detector.evaluate(automated_context)

        assert automated_context.flags.takeover_detected is True
        assert automated_context.flags.takeover_reason == "BRAKE_PEDAL"

    def test_debounce_holds_across_short_release(self, automated_context):
        """``hard_exit_cycles=10`` keeps the latch across a short release."""
        detector = _make_detector(hard_enter_cycles=3, hard_exit_cycles=10)

        # Latch HARD over 3 cycles.
        for _ in range(3):
            automated_context.flags.reset()
            automated_context.pedals.brake = 0.20
            detector.evaluate(automated_context)
        assert automated_context.flags.takeover_detected is True

        # 5 cycles without HARD -- latch must still be active (need 10).
        for _ in range(5):
            automated_context.flags.reset()
            automated_context.pedals.brake = 0.0
            detector.evaluate(automated_context)
        assert automated_context.flags.takeover_detected is True

        # 5 more cycles complete the 10-cycle release window.
        for _ in range(5):
            automated_context.flags.reset()
            automated_context.pedals.brake = 0.0
            detector.evaluate(automated_context)
        assert automated_context.flags.takeover_detected is False


class TestDebounceSoft:
    """Prueft das Debounce-Verhalten des SOFT_ACCEL-Kanals."""

    def test_soft_triggered_at_enter_cycles(self, automated_context):
        """Genau soft_enter_cycles Zyklen -> SOFT_ACCEL eingerastet."""
        detector = _make_detector(soft_enter_cycles=3)
        automated_context.pedals.accelerator = 0.50

        for _ in range(3):
            automated_context.flags.reset()
            detector.evaluate(automated_context)

        assert automated_context.flags.takeover_level == TakeoverLevel.SOFT_ACCEL
        assert automated_context.flags.takeover_detected is False

    def test_soft_suppressed_when_hard_latched(self, automated_context):
        """SOFT_ACCEL-Latch wird geloescht wenn HARD einrastet."""
        detector = _make_detector(soft_enter_cycles=1, hard_enter_cycles=1)

        # Erst SOFT einrasten
        automated_context.pedals.accelerator = 0.50
        detector.evaluate(automated_context)
        assert detector._soft_debounce.latched is True

        # Dann HARD einrasten (Bremse)
        automated_context.flags.reset()
        automated_context.pedals.accelerator = 0.50
        automated_context.pedals.brake = 0.50
        detector.evaluate(automated_context)

        assert detector._hard_debounce.latched is True
        assert detector._soft_debounce.latched is False
        assert automated_context.flags.takeover_level == TakeoverLevel.HARD

    def test_intensity_updated_while_soft_latched(self, automated_context):
        """Intensitaet wird jedes Zyklus aktualisiert waehrend SOFT eingerastet."""
        detector = _make_detector(soft_enter_cycles=1,
                                   soft_accel_threshold=0.10,
                                   hard_accel_threshold=0.90)

        automated_context.pedals.accelerator = 0.20
        detector.evaluate(automated_context)
        intensity_low = automated_context.flags.soft_accel_intensity

        automated_context.flags.reset()
        automated_context.pedals.accelerator = 0.70
        detector.evaluate(automated_context)
        intensity_high = automated_context.flags.soft_accel_intensity

        assert intensity_high > intensity_low


# =================================================================
# Unit-Tests: ABS_ANGLE Hysteresis
# =================================================================

class TestAbsAngleHysteresis:
    """Prueft die ABS_ANGLE-Hysterese (abs_angle_release_deg)."""

    def test_hysteresis_holds_until_release_threshold(self, automated_context):
        """Hysterese: Latch bleibt bis |angle_error| < abs_angle_release_deg."""
        detector = _make_detector(
            max_angle_error_abs_deg=20.0,
            abs_angle_release_deg=5.0,
        )
        # Triggert ABS_ANGLE
        automated_context.sim.target_angle = 0.0
        automated_context.wheel.angle = 25.0
        detector.evaluate(automated_context)
        assert automated_context.flags.takeover_reason == "ABS_ANGLE"

        # Faellt unter Trigger-Schwelle, aber ueber Release-Schwelle:
        # Latch bleibt aktiv.
        automated_context.flags.reset()
        automated_context.wheel.angle = 10.0
        detector.evaluate(automated_context)
        assert automated_context.flags.takeover_reason == "ABS_ANGLE"
        assert automated_context.flags.takeover_detected is True

        # Faellt unter Release-Schwelle: ABS_ANGLE wird freigegeben
        # (kein anderer Kanal aktiv -> NONE).
        automated_context.flags.reset()
        automated_context.wheel.angle = 2.0
        detector.evaluate(automated_context)
        assert automated_context.flags.takeover_detected is False
        assert automated_context.flags.takeover_reason == "NONE"

    def test_zero_release_threshold_disables_hysteresis(self, automated_context):
        """``abs_angle_release_deg=0.0``: released as soon as the error is below the trigger."""
        detector = _make_detector(max_angle_error_abs_deg=20.0, abs_angle_release_deg=0.0)
        automated_context.wheel.angle = 25.0
        detector.evaluate(automated_context)
        assert automated_context.flags.takeover_reason == "ABS_ANGLE"

        automated_context.flags.reset()
        automated_context.wheel.angle = 19.0
        detector.evaluate(automated_context)
        assert automated_context.flags.takeover_detected is False

    def test_hysteresis_release_clamped_to_trigger_threshold(self, automated_context):
        """abs_angle_release_deg > max_angle_error_abs_deg wird auf Trigger geclamped."""
        # Release > Trigger waere undefiniert; der Detektor klemmt es.
        detector = _make_detector(
            max_angle_error_abs_deg=10.0,
            abs_angle_release_deg=50.0,
        )
        automated_context.sim.target_angle = 0.0
        automated_context.wheel.angle = 15.0
        detector.evaluate(automated_context)
        assert automated_context.flags.takeover_reason == "ABS_ANGLE"

        # Faellt unter Trigger (10) auf 9: Release-Schwelle effektiv 10,
        # 9 < 10 -> sofortige Freigabe.
        automated_context.flags.reset()
        automated_context.wheel.angle = 9.0
        detector.evaluate(automated_context)
        assert automated_context.flags.takeover_detected is False

    def test_reset_state_clears_hysteresis(self, automated_context):
        """reset_state() loescht den Sticky ABS_ANGLE Status."""
        detector = _make_detector(
            max_angle_error_abs_deg=10.0,
            abs_angle_release_deg=5.0,
        )
        automated_context.sim.target_angle = 0.0
        automated_context.wheel.angle = 20.0
        detector.evaluate(automated_context)
        assert detector._abs_angle_active is True

        detector.reset_state()
        assert detector._abs_angle_active is False


def test_detector_publishes_its_telemetry_columns(automated_context):
    """The keys are column names in ``telemetry.csv``."""
    _make_detector().evaluate(automated_context)

    assert list(automated_context.takeover_debug) == [
        "to_hard_enter", "to_hard_exit", "to_soft_enter", "to_soft_exit",
        "to_hard_latched", "to_soft_latched", "to_raw_is_hard", "to_raw_is_soft", "to_torque_est",
    ]


# =================================================================
# Regression: stale latch from RE_ENGAGING must not fire after grace
# =================================================================

class TestStaleLatchAfterReEngage:
    """Debounce latches from RE_ENGAGING must be cleared on automated grace entry."""

    def test_stale_hard_latch_cleared_on_automated_grace_entry(self):
        """HARD latch from RE_ENGAGING must not survive into AUTOMATED_DRIVING."""
        detector = _make_detector(
            startup_grace_cycles=5,
            hard_exit_cycles=100,   # artificially large — latch would never decay
        )

        # Arm the HARD latch while in RE_ENGAGING.
        re_engage_ctx = ControlLoopContext()
        re_engage_ctx.flags.system_state = SystemState.RE_ENGAGING
        re_engage_ctx.sim.status = 1
        re_engage_ctx.sim.is_active = True
        re_engage_ctx.pedals.brake = 0.50
        detector.evaluate(re_engage_ctx)
        assert detector._hard_debounce.latched is True, "precondition: latch armed in RE_ENGAGING"

        # Transition to AUTOMATED_DRIVING (grace cycle 0).
        # No brake input; the stale latch would survive if not cleared.
        auto_ctx = ControlLoopContext()
        auto_ctx.flags.system_state = SystemState.AUTOMATED_DRIVING
        auto_ctx.sim.status = 1
        auto_ctx.sim.is_active = True
        auto_ctx.pedals.brake = 0.0
        for _ in range(5):
            auto_ctx.flags.reset()
            detector.evaluate(auto_ctx)
            assert auto_ctx.flags.takeover_reason == "GRACE_PERIOD"

        # First post-grace cycle: stale latch must have been cleared.
        auto_ctx.flags.reset()
        detector.evaluate(auto_ctx)
        assert auto_ctx.flags.takeover_detected is False, \
            "stale RE_ENGAGING latch must not fire false HARD after AUTOMATED grace"
        assert auto_ctx.flags.takeover_level == TakeoverLevel.NONE

    def test_stale_soft_latch_cleared_on_automated_grace_entry(self):
        """SOFT_ACCEL latch from RE_ENGAGING must also be cleared on first grace cycle."""
        detector = _make_detector(
            startup_grace_cycles=3,
            soft_exit_cycles=100,   # artificially large
        )

        re_engage_ctx = ControlLoopContext()
        re_engage_ctx.flags.system_state = SystemState.RE_ENGAGING
        re_engage_ctx.sim.status = 1
        re_engage_ctx.sim.is_active = True
        re_engage_ctx.pedals.accelerator = 0.50
        detector.evaluate(re_engage_ctx)
        assert detector._soft_debounce.latched is True

        auto_ctx = ControlLoopContext()
        auto_ctx.flags.system_state = SystemState.AUTOMATED_DRIVING
        auto_ctx.sim.status = 1
        auto_ctx.sim.is_active = True
        for _ in range(3):
            auto_ctx.flags.reset()
            detector.evaluate(auto_ctx)

        # First post-grace cycle.
        auto_ctx.flags.reset()
        detector.evaluate(auto_ctx)
        assert auto_ctx.flags.takeover_detected is False
        assert auto_ctx.flags.takeover_level == TakeoverLevel.NONE
