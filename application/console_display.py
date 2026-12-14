"""Format and print live telemetry to the terminal."""

import logging
import os
import time

from core.context import ControlLoopContext
from core.enums import SystemState
from core.results import ControlCommand

logger = logging.getLogger(__name__)


class ConsoleDisplay:
    """Print a single-line live status line in the terminal."""

    _DISPLAY_INTERVAL_S = 0.010
    _COLUMNS_REFRESH_INTERVAL_S = 1.0

    def __init__(self) -> None:
        """Initialise."""
        self._terminal_size_warning_logged = False
        self._cached_columns: int | None = None
        self._next_columns_refresh_s = 0.0
        self._next_display_update_s = 0.0

    def update(self, context: ControlLoopContext, command: ControlCommand) -> None:
        """Print the current status line."""
        now_s = time.monotonic()
        if now_s < self._next_display_update_s:
            return
        self._next_display_update_s = now_s + self._DISPLAY_INTERVAL_S

        state = context.flags.system_state

        # State-specific extra info.
        extra = self._build_extra(state, context, command)

        line = (
            f"[{state.value:^17}] "
            f"dt:{context.dt:.3f}s | "
            f"Tgt:{context.sim.target_angle:6.1f}deg | "
            f"Whl:{context.wheel.angle:6.1f}deg | "
            f"Trq:{command.ffb.constant_force:6.0f} | "
            f"VehSpd:{context.sim.vehicle_speed:.1f}km/h | "
            f"Gear:{context.sim.selector_ctrl} | "
            f"Pedal.Gas:{context.pedals.accelerator:.2f} | "
            f"Auto.Gas:{context.sim.vehicle_gas:.2f} | "
            f"Pedal.Brk:{context.pedals.brake:.2f} | "
            f"Dist:{context.sim.distance_from_start_m:.1f}m | "
            f"{extra}"
        )

        # Truncate to terminal width so that '\r' overwrites the whole line.
        cols = self._terminal_columns()
        if cols is not None:
            line = line[:cols - 1]

        print(line, end='\r', flush=True)

    def shutdown(self) -> None:
        """No-op; present so ``ConsoleDisplay`` matches the display contract."""
        pass

    def _terminal_columns(self) -> int | None:
        """Return the cached terminal width, refreshed about once a second."""
        now_s = time.monotonic()
        if now_s < self._next_columns_refresh_s:
            return self._cached_columns
        try:
            self._cached_columns = os.get_terminal_size().columns
        except OSError as e:
            self._cached_columns = None
            if not self._terminal_size_warning_logged:
                logger.warning("Could not determine terminal width; using untruncated status lines: %s", e)
                self._terminal_size_warning_logged = True
        self._next_columns_refresh_s = now_s + self._COLUMNS_REFRESH_INTERVAL_S
        return self._cached_columns

    @staticmethod
    def _build_extra(
        state: SystemState,
        context: ControlLoopContext,
        command: ControlCommand,
    ) -> str:
        if state == SystemState.RE_ENGAGING:
            progress = context.flags.re_engage_progress
            pct = int(progress * 100)
            filled = int(progress * 10)
            bar = "█" * filled + "░" * (10 - filled)
            rejection = context.flags.re_engage_rejection.value
            if rejection != "NONE":
                return f"ReEng:[{bar}] {pct}% ABORT:{rejection}"
            return f"ReEng:[{bar}] {pct}%"

        if state == SystemState.FAULT:
            reason = context.flags.safety_reason.value
            return f"!! {reason} !! Trq=0"

        # Default: takeover level + accel override.
        level = context.flags.takeover_level.value
        override = (
            f"{command.sim_accel_override:.2f}"
            if command.sim_accel_override is not None
            else "---"
        )
        return f"Lvl:{level:^10} | Acl:{override}"
