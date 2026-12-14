"""Seat relay vibration controller — delayed pulse triggered by fault injection."""

from __future__ import annotations

import logging

from config.run_profile.fault_injection_config import SeatRelayVibrationConfig
from core.enums import SystemState
from infrastructure.hardware.seat_relay import SeatRelay, SeatRelayError

logger = logging.getLogger(__name__)


class SeatRelayController:
    """Orchestrate a delayed ON-for-X-seconds-then-OFF relay pulse.

    The controller is called every control-loop cycle with:
      - ``fault_active``: whether the steering fault injector is currently active
      - ``dt``: cycle period in seconds
      - ``system_state``: current driving state machine state

    Timing (one-shot latched pulse):
      1. On rising edge of ``fault_active``: start counting ``alert_delay_s``.
      2. After the delay elapses: turn configured channels ON.
      3. After ``pulse_duration_s``: turn channels OFF and stay OFF until
         the next run segment.

    Once triggered, the pulse runs to completion regardless of the fault
    flag — it is NOT cancelled by DRIVER_OVERRIDE or MANUAL_DRIVING. It is
    aborted early only when the system state goes to INIT/IDLE (re-arms for
    the next run), FAULT (stays off for the rest of the run), or on
    program shutdown.
    """

    # Pulse state machine phases.
    _IDLE = 0
    _WAITING = 1
    _ON = 2
    _DONE = 3

    def __init__(self, config: SeatRelayVibrationConfig) -> None:
        """Create the controller from profile configuration."""
        self._config = config
        self._relay: SeatRelay | None = None
        self._phase = self._IDLE
        self._timer_s: float = 0.0
        self._prev_fault_active: bool = False

    @property
    def is_pulsing(self) -> bool:
        """Return whether the relay channels are currently energised."""
        return self._phase == self._ON

    def connect(self) -> None:
        """Open the relay board serial port (all relays OFF).

        Raises:
            SeatRelayError: Propagated from :class:`SeatRelay` on failure.
        """
        self._relay = SeatRelay(self._config)
        self._relay.connect()

    def update(self, fault_active: bool, dt: float, system_state: SystemState) -> None:
        """Advance the pulse state machine by one cycle.

        Args:
            fault_active: Whether the steering fault injector is currently active.
            dt: Cycle period in seconds.
            system_state: Current driving state machine state.

        Raises:
            SeatRelayError: On relay communication failure (fatal).
        """
        if not self._config.enabled:
            return

        # Detect rising edge of fault activation.
        rising_edge = fault_active and not self._prev_fault_active
        self._prev_fault_active = fault_active

        # INIT/IDLE marks the run-segment boundary: abort any in-flight
        # pulse and re-arm for the next run.
        if system_state in (SystemState.INIT, SystemState.IDLE):
            if self._phase == self._ON:
                self._deactivate()
            self._phase = self._IDLE
            self._timer_s = 0.0
            return

        # FAULT aborts the pulse for the rest of the run (no re-trigger).
        if system_state == SystemState.FAULT:
            if self._phase == self._ON:
                self._deactivate()
            self._phase = self._DONE
            self._timer_s = 0.0
            return

        # Note: a falling edge of ``fault_active`` is deliberately ignored —
        # once triggered, the pulse runs to completion through
        # DRIVER_OVERRIDE / MANUAL_DRIVING.

        if rising_edge and self._phase == self._IDLE:
            self._phase = self._WAITING
            self._timer_s = 0.0

        # Advance the WAITING → ON → DONE pulse timing.
        if self._phase == self._WAITING:
            self._timer_s += dt
            if self._timer_s >= self._config.alert_delay_s:
                self._activate()
                self._phase = self._ON
                self._timer_s = 0.0

        elif self._phase == self._ON:
            self._timer_s += dt
            if self._timer_s >= self._config.pulse_duration_s:
                self._deactivate()
                self._phase = self._DONE

    def reset(self) -> None:
        """Reset the state machine (e.g. on run-segment boundary)."""
        if self._phase == self._ON and self._relay is not None:
            try:
                self._relay.all_off()
            except SeatRelayError as e:
                logger.warning("SeatRelayController: best-effort OFF during reset failed: %s", e)
        self._phase = self._IDLE
        self._timer_s = 0.0
        self._prev_fault_active = False

    def shutdown(self) -> None:
        """Turn relays OFF and close the serial port."""
        if self._relay is not None:
            self._relay.shutdown()
            self._relay = None
        self._phase = self._IDLE
        self._timer_s = 0.0
        self._prev_fault_active = False

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    def _activate(self) -> None:
        """Turn the configured relay channels ON."""
        if self._relay is None:
            raise SeatRelayError("SeatRelayController: relay not connected")
        self._relay.channels_on()

    def _deactivate(self) -> None:
        """Turn all relay channels OFF."""
        if self._relay is None:
            raise SeatRelayError("SeatRelayController: relay not connected")
        self._relay.all_off()
