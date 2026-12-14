"""Sine force-feedback cue for driver-override transitions."""

from config.run_profile.orchestration_configs import TakeoverVibrationConfig
from core.enums import MANUAL_STATES, SystemState
from core.results import ControlCommand


class TakeoverVibrationCue:
    """Overlay a short sine vibration when automated driving enters driver override."""

    def __init__(self, config: TakeoverVibrationConfig) -> None:
        """Set up the cue state from configuration."""
        self._enabled = config.enabled
        self._duration_ms = max(0, config.duration_ms)
        self._frequency_hz_100 = max(0, int(round(config.frequency_hz * 100.0)))
        self._amplitude = max(0, min(32767, config.amplitude))
        self._remaining_s: float = 0.0
        self._last_state = SystemState.INIT
        self._force_zero_cycle: bool = False

    def apply(self, current_state: SystemState, command: ControlCommand, dt: float) -> ControlCommand:
        """Overlay the vibration on *command* when the cue is active."""
        if current_state not in MANUAL_STATES:
            self._remaining_s = 0.0
            self._force_zero_cycle = False

        if self._should_start(current_state):
            if self._is_active:
                # Force a zero-sine cycle so FFBManager dedup doesn't suppress restart.
                self._force_zero_cycle = True
            self._remaining_s = self._duration_ms / 1000.0

        if self._force_zero_cycle:
            self._force_zero_cycle = False
        elif self._is_active:
            command.ffb.sine_amplitude = self._amplitude
            command.ffb.sine_frequency = self._frequency_hz_100
            command.ffb.sine_duration_ms = self._duration_ms
            self._remaining_s = max(0.0, self._remaining_s - max(0.0, dt))

        self._last_state = current_state
        return command

    @property
    def _is_active(self) -> bool:
        return (
            self._enabled
            and self._remaining_s > 0.0
            and self._duration_ms > 0
            and self._frequency_hz_100 > 0
            and self._amplitude > 0
        )

    def _should_start(self, current_state: SystemState) -> bool:
        return (
            self._enabled
            and self._last_state == SystemState.AUTOMATED_DRIVING
            and current_state == SystemState.DRIVER_OVERRIDE
        )
