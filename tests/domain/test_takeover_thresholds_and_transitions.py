"""Threshold, priority, grace, and transition takeover tests."""
from tests.domain._takeover_shared import *  # noqa: F403
from tests.domain._takeover_shared import _make_detector, _trigger_hard_takeover


class TestTakeoverThresholds:
    """Prueft alle Schwellwert-Kriterien des ThresholdTakeoverModel."""

    def test_no_input_no_takeover(self, automated_context):
        """Ohne Fahrer-Input: NONE, kein Takeover."""
        detector = _make_detector()
        detector.evaluate(automated_context)

        assert automated_context.flags.takeover_detected is False
        assert automated_context.flags.takeover_level == TakeoverLevel.NONE
        assert automated_context.flags.takeover_reason == "NONE"
        assert automated_context.flags.soft_accel_intensity == 0.0

    def test_gas_below_soft_threshold(self, automated_context):
        """Gas unter 5%: Kein Takeover."""
        detector = _make_detector()
        automated_context.pedals.accelerator = 0.03
        detector.evaluate(automated_context)

        assert automated_context.flags.takeover_level == TakeoverLevel.NONE
        assert automated_context.flags.takeover_detected is False

    def test_soft_accel_partial_gas(self, automated_context):
        """Gas 50%: Soft-Accel, kein Zustandswechsel."""
        detector = _make_detector()
        automated_context.pedals.accelerator = 0.50
        detector.evaluate(automated_context)

        assert automated_context.flags.takeover_detected is False
        assert automated_context.flags.takeover_level == TakeoverLevel.SOFT_ACCEL
        assert automated_context.flags.takeover_reason == "SOFT_ACCEL"
        assert automated_context.flags.soft_accel_intensity == pytest.approx(0.5, abs=0.05)

    def test_hard_takeover_full_throttle(self, automated_context):
        """Gas 100%: Hard Takeover, FULL_THROTTLE."""
        detector = _make_detector()
        automated_context.pedals.accelerator = 1.0
        detector.evaluate(automated_context)

        assert automated_context.flags.takeover_detected is True
        assert automated_context.flags.takeover_level == TakeoverLevel.HARD
        assert automated_context.flags.takeover_reason == "FULL_THROTTLE"

    def test_hard_takeover_at_threshold(self, automated_context):
        """Gas exakt bei 95%: Hard Takeover."""
        detector = _make_detector()
        automated_context.pedals.accelerator = 0.95
        detector.evaluate(automated_context)

        assert automated_context.flags.takeover_detected is True
        assert automated_context.flags.takeover_reason == "FULL_THROTTLE"

    def test_hard_takeover_brake(self, automated_context):
        """Bremse 20%: Hard Takeover, BRAKE_PEDAL."""
        detector = _make_detector()
        automated_context.pedals.brake = 0.20
        detector.evaluate(automated_context)

        assert automated_context.flags.takeover_detected is True
        assert automated_context.flags.takeover_reason == "BRAKE_PEDAL"

    def test_hard_takeover_steering_abs_angle(self, automated_context):
        """Grosser Lenkfehler: Hard Takeover, ABS_ANGLE."""
        detector = _make_detector()
        automated_context.sim.target_angle = 0.0
        automated_context.wheel.angle = 120.0
        detector.evaluate(automated_context)

        assert automated_context.flags.takeover_detected is True
        assert automated_context.flags.takeover_reason == "ABS_ANGLE"

    def test_hard_takeover_dynamic_resistance(self, automated_context):
        """Lenkrad-Widerstand: Winkel- UND Geschwindigkeitsfehler ueber Schwelle."""
        detector = _make_detector(
            max_angle_error_deg=50.0,
            max_angle_error_abs_deg=100.0,
            max_vel_error_deg_s=100.0,
        )
        automated_context.sim.target_angle = 0.0
        automated_context.wheel.angle = 80.0       # error=80 > 50 ✓
        automated_context.sim.target_velocity = 0.0
        automated_context.wheel.velocity = 200.0    # error=200 > 100 ✓
        detector.evaluate(automated_context)

        assert automated_context.flags.takeover_detected is True
        assert automated_context.flags.takeover_reason == "DYN_RESISTANCE"


# =================================================================
# Unit-Tests: Soft-Accel Intensity Mapping
# =================================================================

class TestSoftAccelIntensity:
    """Prueft das lineare Mapping der Soft-Accel Intensitaet."""

    def test_intensity_scales_linearly(self):
        """Intensitaet muss linear von 0.0 bis 1.0 skalieren."""
        detector = _make_detector(
            soft_accel_threshold=0.10,
            hard_accel_threshold=0.90,
        )

        test_cases = [
            (0.11, 0.0125),   # Knapp ueber Soft-Schwelle
            (0.50, 0.5),      # Mitte
            (0.89, 0.9875),   # Knapp unter Hard-Schwelle
        ]

        for gas_value, expected_intensity in test_cases:
            ctx = ControlLoopContext()
            ctx.flags.system_state = SystemState.AUTOMATED_DRIVING
            ctx.sim.status = 1
            ctx.sim.is_active = True
            ctx.pedals.accelerator = gas_value
            detector.evaluate(ctx)

            assert ctx.flags.soft_accel_intensity == pytest.approx(
                expected_intensity, abs=0.02
            ), f"Gas={gas_value}: erwartet {expected_intensity}, bekam {ctx.flags.soft_accel_intensity}"

    def test_intensity_zero_below_threshold(self, automated_context):
        """Unter Soft-Schwelle muss Intensitaet exakt 0.0 sein."""
        detector = _make_detector()
        automated_context.pedals.accelerator = 0.03
        detector.evaluate(automated_context)

        assert automated_context.flags.soft_accel_intensity == 0.0

    def test_intensity_clamped_at_max(self, automated_context):
        """Intensitaet darf 1.0 nie ueberschreiten."""
        detector = _make_detector()
        automated_context.pedals.accelerator = 0.94  # Knapp unter hard_threshold
        detector.evaluate(automated_context)

        assert automated_context.flags.soft_accel_intensity <= 1.0
        assert automated_context.flags.soft_accel_intensity > 0.9


# =================================================================
# Unit-Tests: Prioritaeten & Edge Cases
# =================================================================

class TestTakeoverPriorities:
    """Prueft Prioritaetsregeln bei gleichzeitigen Inputs."""

    def test_brake_priority_over_soft_accel(self, automated_context):
        """Gas 50% + Bremse 20%: Hard Takeover (Bremse hat Vorrang)."""
        detector = _make_detector()
        automated_context.pedals.accelerator = 0.50
        automated_context.pedals.brake = 0.20
        detector.evaluate(automated_context)

        assert automated_context.flags.takeover_level == TakeoverLevel.HARD
        assert automated_context.flags.takeover_reason == "BRAKE_PEDAL"

    def test_steering_priority_over_pedals(self, automated_context):
        """Lenkfehler + Gas 50%: Lenkung hat Vorrang (ABS_ANGLE)."""
        detector = _make_detector()
        automated_context.wheel.angle = 120.0
        automated_context.sim.target_angle = 0.0
        automated_context.pedals.accelerator = 0.50
        detector.evaluate(automated_context)

        assert automated_context.flags.takeover_reason == "ABS_ANGLE"

    def test_full_throttle_priority_over_soft(self, automated_context):
        """Gas 100%: FULL_THROTTLE, nicht SOFT_ACCEL."""
        detector = _make_detector()
        automated_context.pedals.accelerator = 1.0
        detector.evaluate(automated_context)

        assert automated_context.flags.takeover_reason == "FULL_THROTTLE"
        assert automated_context.flags.takeover_level == TakeoverLevel.HARD

    def test_brake_below_threshold_no_takeover(self, automated_context):
        """Bremse 5% (unter Schwelle 10%): Kein Takeover."""
        detector = _make_detector()
        automated_context.pedals.brake = 0.05
        detector.evaluate(automated_context)

        assert automated_context.flags.takeover_detected is False
        assert automated_context.flags.takeover_level == TakeoverLevel.NONE

    def test_gas_and_brake_both_full(self, automated_context):
        """Gas 100% + Bremse 100%: Bremse gewinnt (hoehere Prioritaet)."""
        detector = _make_detector()
        automated_context.pedals.accelerator = 1.0
        automated_context.pedals.brake = 1.0
        detector.evaluate(automated_context)

        assert automated_context.flags.takeover_reason == "BRAKE_PEDAL"


# =================================================================
# Unit-Tests: Grace Period
# =================================================================

class TestGracePeriod:
    """Prueft das Grace-Period-Verhalten."""

    def test_grace_period_blocks_detection(self):
        """Waehrend der Grace Period darf kein Takeover erkannt werden."""
        detector = ThresholdTakeoverModel(
            startup_grace_cycles=5,
            hard_enter_cycles=1,
            hard_exit_cycles=1,
            soft_enter_cycles=1,
            soft_exit_cycles=1,
        )
        ctx = ControlLoopContext()
        ctx.flags.system_state = SystemState.AUTOMATED_DRIVING
        ctx.sim.status = 1
        ctx.sim.is_active = True
        ctx.pedals.accelerator = 1.0

        for _ in range(5):
            detector.evaluate(ctx)
            assert ctx.flags.takeover_detected is False
            assert ctx.flags.takeover_reason == "GRACE_PERIOD"

        detector.evaluate(ctx)
        assert ctx.flags.takeover_detected is True
        assert ctx.flags.takeover_reason == "FULL_THROTTLE"

    def test_grace_period_resets_on_state_change(self, automated_context):
        """Grace Period muss nach Verlassen von AUTOMATED zurueckgesetzt werden."""
        detector = ThresholdTakeoverModel(startup_grace_cycles=3)

        # 3 Zyklen in AUTOMATED (Grace Period durchlaufen)
        for _ in range(3):
            detector.evaluate(automated_context)

        # Wechsel zu MANUAL -> Grace Period Reset
        automated_context.flags.system_state = SystemState.MANUAL_DRIVING
        detector.evaluate(automated_context)

        # Zurueck zu AUTOMATED -> Grace Period muss neu starten
        automated_context.flags.system_state = SystemState.AUTOMATED_DRIVING
        automated_context.pedals.accelerator = 1.0
        detector.evaluate(automated_context)

        assert automated_context.flags.takeover_detected is False
        assert automated_context.flags.takeover_reason == "GRACE_PERIOD"

    def test_not_automated_resets_flags(self):
        """Ausserhalb AUTOMATED_DRIVING: Alle Flags zuruecksetzen."""
        detector = _make_detector()
        ctx = ControlLoopContext()
        ctx.flags.system_state = SystemState.MANUAL_DRIVING
        ctx.sim.status = 1
        ctx.pedals.accelerator = 1.0

        detector.evaluate(ctx)

        assert ctx.flags.takeover_detected is False
        assert ctx.flags.takeover_level == TakeoverLevel.NONE


# =================================================================
# Unit-Tests: DRIVER_OVERRIDE Sustained Input
# =================================================================

class TestDriverOverrideSustained:
    """Prueft das Verhalten im DRIVER_OVERRIDE Zustand."""

    def test_brake_held_not_detected_in_override(self, automated_context):
        """Im DRIVER_OVERRIDE: Detector ist inaktiv, takeover_detected=False."""
        detector = _make_detector()
        automated_context.flags.system_state = SystemState.DRIVER_OVERRIDE
        automated_context.pedals.brake = 0.50
        detector.evaluate(automated_context)

        assert automated_context.flags.takeover_detected is False
        assert automated_context.flags.takeover_level == TakeoverLevel.NONE

    def test_full_throttle_not_detected_in_override(self, automated_context):
        """Im DRIVER_OVERRIDE: Auch Vollgas wird nicht ausgewertet."""
        detector = _make_detector()
        automated_context.flags.system_state = SystemState.DRIVER_OVERRIDE
        automated_context.pedals.accelerator = 1.0
        detector.evaluate(automated_context)

        assert automated_context.flags.takeover_detected is False

    def test_soft_gas_not_detected_in_override(self, automated_context):
        """Im DRIVER_OVERRIDE: Auch Soft-Gas wird nicht ausgewertet."""
        detector = _make_detector()
        automated_context.flags.system_state = SystemState.DRIVER_OVERRIDE
        automated_context.pedals.accelerator = 0.50
        detector.evaluate(automated_context)

        assert automated_context.flags.takeover_detected is False

    def test_override_transitions_to_manual_next_cycle(self, settled_router):
        """DRIVER_OVERRIDE -> naechster Takt -> MANUAL_DRIVING (unabhaengig von Pedalen)."""
        router, context = settled_router

        # 3 Brake cycles to latch HARD and enter DRIVER_OVERRIDE (hard_enter_cycles=3)
        _trigger_hard_takeover(router, context)

        # Held brake still advances after the one-cycle override state.
        context.reset_flags()
        context.pedals.brake = 0.50
        context.sim.status = 1
        context.sim.is_active = True
        router.step(context)
        assert context.flags.system_state == SystemState.MANUAL_DRIVING

    def test_override_transitions_to_manual_on_release(self, settled_router):
        """DRIVER_OVERRIDE -> Bremse losgelassen -> MANUAL_DRIVING."""
        router, context = settled_router

        # 3 Brake cycles to latch HARD and enter DRIVER_OVERRIDE
        _trigger_hard_takeover(router, context)

        # Bremse losgelassen -> MANUAL_DRIVING
        context.reset_flags()
        context.pedals.brake = 0.0
        context.sim.status = 1
        context.sim.is_active = True
        router.step(context)
        assert context.flags.system_state == SystemState.MANUAL_DRIVING


# =================================================================
# Integration: State Transitions (Router + StateMachine)
# =================================================================

class TestStateTransitions:
    """End-to-End Zustandsuebergaenge mit vollem Router-Stack."""

    def test_hard_takeover_causes_override(self, settled_router):
        """Hard Takeover -> DRIVER_OVERRIDE."""
        router, context = settled_router

        _trigger_hard_takeover(router, context)

        assert context.flags.system_state == SystemState.DRIVER_OVERRIDE

    def test_soft_accel_stays_automated(self, settled_router):
        """Soft-Accel -> bleibt AUTOMATED_DRIVING."""
        router, context = settled_router

        for _ in range(5):
            context.reset_flags()
            context.pedals.accelerator = 0.50
            context.sim.status = 1
            context.sim.is_active = True
            router.step(context)

        assert context.flags.system_state == SystemState.AUTOMATED_DRIVING

    def test_hard_release_to_manual(self, settled_router):
        """Hard Takeover -> Loslassen -> MANUAL_DRIVING."""
        router, context = settled_router

        _trigger_hard_takeover(router, context)

        # Loslassen: DRIVER_OVERRIDE -> MANUAL_DRIVING in 1 Zyklus
        context.reset_flags()
        context.pedals.brake = 0.0
        context.sim.status = 1
        context.sim.is_active = True
        router.step(context)

        assert context.flags.system_state == SystemState.MANUAL_DRIVING

    def test_soft_release_stays_automated(self, settled_router):
        """Soft-Accel -> Loslassen -> bleibt AUTOMATED_DRIVING."""
        router, context = settled_router

        # Soft-Accel Phase
        for _ in range(3):
            context.reset_flags()
            context.pedals.accelerator = 0.50
            context.sim.status = 1
            context.sim.is_active = True
            router.step(context)

        assert context.flags.system_state == SystemState.AUTOMATED_DRIVING

        # Loslassen
        for _ in range(3):
            context.reset_flags()
            context.pedals.accelerator = 0.0
            context.sim.status = 1
            context.sim.is_active = True
            router.step(context)

        assert context.flags.system_state == SystemState.AUTOMATED_DRIVING

    def test_soft_to_hard_escalation(self, settled_router):
        """Gas von 50% auf 100%: Soft -> Hard Takeover."""
        router, context = settled_router

        # Soft-Accel (3 Zyklen um soft_enter_cycles=3 zu erfullen)
        for _ in range(3):
            context.reset_flags()
            context.pedals.accelerator = 0.50
            context.sim.status = 1
            context.sim.is_active = True
            router.step(context)
        assert context.flags.system_state == SystemState.AUTOMATED_DRIVING

        # Eskalation zu Vollgas (3 Zyklen um hard_enter_cycles=3 zu erfullen)
        for _ in range(3):
            context.reset_flags()
            context.pedals.accelerator = 1.0
            context.sim.status = 1
            context.sim.is_active = True
            router.step(context)
        assert context.flags.system_state == SystemState.DRIVER_OVERRIDE

    def test_manual_driving_stays_after_hard_release(self, settled_router):
        """MANUAL_DRIVING darf NICHT automatisch zu AUTOMATED zurueckkehren."""
        router, context = settled_router

        # Hard -> Override -> Manual
        _trigger_hard_takeover(router, context)

        context.reset_flags()
        context.pedals.brake = 0.0
        context.sim.status = 1
        context.sim.is_active = True
        router.step(context)

        assert context.flags.system_state == SystemState.MANUAL_DRIVING

        # 20 weitere Zyklen ohne Input: muss MANUAL bleiben
        for _ in range(20):
            context.reset_flags()
            context.sim.status = 1
            context.sim.is_active = True
            router.step(context)

        assert context.flags.system_state == SystemState.MANUAL_DRIVING


# =================================================================
# Integration: sim_accel_override Ausgabe
# =================================================================
