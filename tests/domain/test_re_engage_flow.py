"""Re-engage happy-path, rejection, abort, and retry tests."""
from tests.domain._re_engage_shared import (
    ButtonAction,
    ReEngageRejection,
    SystemState,
    _run_cycle,
    manual_router,  # noqa: F401
)


class TestReEngageHappyPath:
    """Erfolgreicher Uebergang MANUAL -> RE_ENGAGING -> AUTOMATED."""

    def test_re_engage_button_starts_validation(self, manual_router):
        """Button-Druck bei kleinem Winkelfehler -> RE_ENGAGING."""
        router, context = manual_router

        _run_cycle(router, context,
                   action=ButtonAction.TOGGLE_AUTOPILOT,
                   wheel_angle=5.0, target_angle=0.0)

        assert context.flags.system_state == SystemState.RE_ENGAGING
        assert context.flags.re_engage_rejection == ReEngageRejection.NONE

    def test_re_engage_completes_after_n_cycles(self, manual_router):
        """Nach 5 Validierungszyklen -> AUTOMATED_DRIVING."""
        router, context = manual_router

        # Starte Re-Engage
        _run_cycle(router, context,
                   action=ButtonAction.TOGGLE_AUTOPILOT,
                   wheel_angle=0.0, target_angle=0.0)
        assert context.flags.system_state == SystemState.RE_ENGAGING

        # 5 Validierungszyklen (Button losgelassen)
        for i in range(5):
            _run_cycle(router, context,
                       wheel_angle=0.0, target_angle=0.0)

        assert context.flags.system_state == SystemState.AUTOMATED_DRIVING
        assert context.flags.re_engage_progress == 1.0

    def test_re_engage_progress_increments(self, manual_router):
        """Progress muss pro Zyklus steigen."""
        router, context = manual_router

        _run_cycle(router, context,
                   action=ButtonAction.TOGGLE_AUTOPILOT,
                   wheel_angle=0.0, target_angle=0.0)

        progress_values = []
        for _ in range(5):
            _run_cycle(router, context,
                       wheel_angle=0.0, target_angle=0.0)
            progress_values.append(context.flags.re_engage_progress)

        # Progress muss monoton steigen
        assert progress_values == sorted(progress_values)
        assert progress_values[-1] == 1.0


# =================================================================
# Eintritts-Ablehnung (Button gedrueckt aber Vorbedingung verletzt)
# =================================================================

class TestReEngageRejection:
    """Faelle in denen der Re-Engage-Versuch sofort abgelehnt wird."""

    def test_rejected_when_wheel_not_centered(self, manual_router):
        """Wheel outside the center window: rejected, remains MANUAL."""
        router, context = manual_router

        _run_cycle(router, context,
                   action=ButtonAction.TOGGLE_AUTOPILOT,
                   wheel_angle=60.0, target_angle=0.0)

        assert context.flags.system_state == SystemState.MANUAL_DRIVING
        assert context.flags.re_engage_rejection == ReEngageRejection.SDL2_WHEEL_NOT_CENTERED

    def test_rejected_when_sim_not_active(self, manual_router):
        """Simulator nicht aktiv: Abgelehnt, bleibt MANUAL."""
        router, context = manual_router

        # sim_status >= INIT_DONE damit LogikEbene1 nicht zu IDLE wechselt,
        # aber sim_active=False damit die Re-Engage-Pruefung fehlschlaegt.
        _run_cycle(router, context,
                   action=ButtonAction.TOGGLE_AUTOPILOT,
                   sim_active=False, sim_status=1)

        assert context.flags.system_state == SystemState.MANUAL_DRIVING
        assert context.flags.re_engage_rejection == ReEngageRejection.SIM_NOT_READY

    def test_accepted_at_angle_limit(self, manual_router):
        """Winkelfehler exakt bei 45 Grad: Noch akzeptiert."""
        router, context = manual_router

        _run_cycle(router, context,
                   action=ButtonAction.TOGGLE_AUTOPILOT,
                   wheel_angle=45.0, target_angle=0.0)

        assert context.flags.system_state == SystemState.RE_ENGAGING

    def test_rejected_just_over_limit(self, manual_router):
        """Winkelfehler knapp ueber 45 Grad: Abgelehnt."""
        router, context = manual_router

        _run_cycle(router, context,
                   action=ButtonAction.TOGGLE_AUTOPILOT,
                   wheel_angle=45.1, target_angle=0.0)

        assert context.flags.system_state == SystemState.MANUAL_DRIVING
        assert context.flags.re_engage_rejection == ReEngageRejection.SDL2_WHEEL_NOT_CENTERED


# =================================================================
# Abbruch waehrend Validierung
# =================================================================

class TestReEngageAbort:
    """Re-Engage wird waehrend der Validierungsphase abgebrochen."""

    def test_abort_on_takeover(self, manual_router):
        """Hard Takeover waehrend RE_ENGAGING -> zurueck zu MANUAL."""
        router, context = manual_router

        _run_cycle(router, context,
                   action=ButtonAction.TOGGLE_AUTOPILOT,
                   wheel_angle=0.0, target_angle=0.0)
        assert context.flags.system_state == SystemState.RE_ENGAGING

        # Bremse waehrend Validierung
        _run_cycle(router, context, brake=0.50)

        assert context.flags.system_state == SystemState.MANUAL_DRIVING
        assert context.flags.re_engage_rejection == ReEngageRejection.TAKEOVER

    def test_abort_on_sim_lost(self, manual_router):
        """Simulator faellt aus waehrend RE_ENGAGING -> IDLE."""
        router, context = manual_router

        _run_cycle(router, context,
                   action=ButtonAction.TOGGLE_AUTOPILOT,
                   wheel_angle=0.0, target_angle=0.0)
        assert context.flags.system_state == SystemState.RE_ENGAGING

        # Simulator-Verlust (SimStatus < INIT_DONE -> LogikEbene1 greift -> IDLE)
        _run_cycle(router, context, sim_active=False, sim_status=-2)

        assert context.flags.system_state == SystemState.IDLE

    def test_abort_on_angle_drift(self, manual_router):
        """Lenkwinkel driftet auseinander waehrend RE_ENGAGING -> MANUAL."""
        router, context = manual_router

        _run_cycle(router, context,
                   action=ButtonAction.TOGGLE_AUTOPILOT,
                   wheel_angle=0.0, target_angle=0.0)
        assert context.flags.system_state == SystemState.RE_ENGAGING

        # 2 gute Zyklen
        _run_cycle(router, context, wheel_angle=0.0, target_angle=0.0)
        _run_cycle(router, context, wheel_angle=0.0, target_angle=0.0)

        # Winkel driftet ploetzlich auseinander
        _run_cycle(router, context, wheel_angle=0.0, target_angle=50.0)

        assert context.flags.system_state == SystemState.MANUAL_DRIVING
        assert context.flags.re_engage_rejection == ReEngageRejection.ANGLE_TOO_LARGE

    def test_abort_resets_progress(self, manual_router):
        """Nach Abbruch muss progress auf 0.0 zurueckgesetzt werden."""
        router, context = manual_router

        _run_cycle(router, context,
                   action=ButtonAction.TOGGLE_AUTOPILOT,
                   wheel_angle=0.0, target_angle=0.0)

        # 2 Zyklen -> Progress > 0
        _run_cycle(router, context, wheel_angle=0.0, target_angle=0.0)
        _run_cycle(router, context, wheel_angle=0.0, target_angle=0.0)
        assert context.flags.re_engage_progress > 0.0

        # Abbruch durch Takeover
        _run_cycle(router, context, brake=0.50)
        assert context.flags.re_engage_progress == 0.0


# =================================================================
# Mehrfacher Re-Engage
# =================================================================

class TestReEngageRetry:
    """Re-Engage nach Abbruch erneut versuchen."""

    def test_retry_after_rejection(self, manual_router):
        """Erst abgelehnt (Winkel), dann erfolgreich."""
        router, context = manual_router

        # Versuch 1: Abgelehnt (Winkel zu gross)
        _run_cycle(router, context,
                   action=ButtonAction.TOGGLE_AUTOPILOT,
                   wheel_angle=60.0, target_angle=0.0)
        assert context.flags.system_state == SystemState.MANUAL_DRIVING

        # Button loslassen (damit Flanke erneut erkannt wird)
        _run_cycle(router, context,
                   wheel_angle=5.0, target_angle=0.0)

        # Versuch 2: Winkel korrigiert -> Erfolg
        _run_cycle(router, context,
                   action=ButtonAction.TOGGLE_AUTOPILOT,
                   wheel_angle=5.0, target_angle=0.0)
        assert context.flags.system_state == SystemState.RE_ENGAGING

        # 5 Validierungszyklen
        for _ in range(5):
            _run_cycle(router, context, wheel_angle=5.0, target_angle=0.0)

        assert context.flags.system_state == SystemState.AUTOMATED_DRIVING

    def test_retry_after_abort(self, manual_router):
        """Erst abgebrochen (Takeover), dann erfolgreich."""
        router, context = manual_router

        # Versuch 1: Gestartet -> Abgebrochen
        _run_cycle(router, context,
                   action=ButtonAction.TOGGLE_AUTOPILOT,
                   wheel_angle=0.0, target_angle=0.0)
        _run_cycle(router, context, brake=0.50)
        assert context.flags.system_state == SystemState.MANUAL_DRIVING

        # Bremse loslassen (sonst bleibt Takeover aktiv)
        _run_cycle(router, context, brake=0.0)

        # Versuch 2: Erfolgreich
        _run_cycle(router, context,
                   action=ButtonAction.TOGGLE_AUTOPILOT,
                   wheel_angle=0.0, target_angle=0.0)
        assert context.flags.system_state == SystemState.RE_ENGAGING

        for _ in range(5):
            _run_cycle(router, context, wheel_angle=0.0, target_angle=0.0)

        assert context.flags.system_state == SystemState.AUTOMATED_DRIVING


# =================================================================
# StateMachine Unit-Tests (ohne Router)
# =================================================================
