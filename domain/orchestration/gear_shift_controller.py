"""Manual gear-shift button handling for CarMaker selector control."""

from config.hardware_config import HardwareConfig
from core.context import ControlLoopContext
from core.enums import AUTO_STATES, MANUAL_STATES, SystemState
from core.results import ControlCommand


class GearShiftController:
    """Translate Fanatec RIGHT buttons into VC.SelectorCtrl commands."""

    DRIVE = 1
    NEUTRAL = 0
    REVERSE = -1
    PARK = -9

    # Fixed gates (never overridden at construction): button indices come from
    # the hardware map and the shift timing/speed gates are protocol constants.
    UP_BUTTON = HardwareConfig.BUTTON_MAP["RIGHT_UP"]
    DOWN_BUTTON = HardwareConfig.BUTTON_MAP["RIGHT_DOWN"]
    PARK_HOLD_S = 1.0
    MAX_SHIFT_SPEED_KMH = 1.0

    def __init__(self) -> None:
        """Initialise gear-shift tracking state."""
        self._prev_up = False
        self._prev_down = False
        self._both_hold_s = 0.0
        self._park_latched = False
        # Seeded from first sim sample so we start from CarMaker's selector.
        self._selected: int | None = None
        self._override_active = False
        self._selector_hold_active = False

    def apply(
        self,
        state: SystemState,
        command: ControlCommand,
        context: ControlLoopContext,
    ) -> ControlCommand:
        """Apply manual-driving gear requests to *command*."""
        up_pressed = context.buttons.states.get(self.UP_BUTTON, False)
        down_pressed = context.buttons.states.get(self.DOWN_BUTTON, False)
        actual_selector = (
            int(context.sim.selector_ctrl)
            if context.sim.selector_ctrl is not None
            else self.NEUTRAL
        )

        if self._selected is None:
            self._selected = actual_selector

        if state in AUTO_STATES or state not in MANUAL_STATES:
            self._reset_button_tracking(up_pressed, down_pressed)
            self._selected = actual_selector
            self._override_active = False
            self._selector_hold_active = False
            return command

        # Re-send until CarMaker confirms; hold mode keeps DVA channel owned.
        if self._override_active and actual_selector == self._selected:
            self._override_active = False
        elif not self._override_active and not self._selector_hold_active:
            self._selected = actual_selector

        requested = None
        accepted = False
        blocked = False

        if state == SystemState.MANUAL_DRIVING:
            requested = self._requested_selector(up_pressed, down_pressed, context.dt)
            if requested is not None:
                accepted = self._transition_allowed(
                    actual_selector,
                    requested,
                    context.sim.vehicle_speed,
                )
                blocked = not accepted
                if accepted:
                    self._selected = requested
                    self._override_active = True
                    self._selector_hold_active = True

        if self._override_active or self._selector_hold_active:
            command.sim_selector_cmd = self._selected

        context.strategy_debug.update({
            "gear_shift_current": float(actual_selector),
            "gear_shift_requested": float(requested if requested is not None else self._selected),
            "gear_shift_accepted": float(accepted),
            "gear_shift_blocked": float(blocked),
            "gear_shift_both_hold_s": self._both_hold_s,
            "gear_shift_selector_hold_active": float(self._selector_hold_active),
        })

        self._prev_up = up_pressed
        self._prev_down = down_pressed
        return command

    def _requested_selector(
        self,
        up_pressed: bool,
        down_pressed: bool,
        dt: float,
    ) -> int | None:
        both_pressed = up_pressed and down_pressed
        if both_pressed:
            self._both_hold_s += dt
            if self._both_hold_s > self.PARK_HOLD_S and not self._park_latched:
                self._park_latched = True
                return self.PARK
            return None

        self._both_hold_s = 0.0
        self._park_latched = False

        if up_pressed and not self._prev_up:
            return self.DRIVE
        if down_pressed and not self._prev_down:
            return self.REVERSE
        return None

    def _reset_button_tracking(self, up_pressed: bool, down_pressed: bool) -> None:
        self._prev_up = up_pressed
        self._prev_down = down_pressed
        self._both_hold_s = 0.0
        self._park_latched = False

    def _transition_allowed(self, current: int, target: int, vehicle_speed_kmh: float) -> bool:
        if target == current:
            return True
        if current == self.PARK and target in {self.DRIVE, self.REVERSE}:
            return True
        if current in {self.DRIVE, self.NEUTRAL, self.REVERSE} and target in {
            self.DRIVE,
            self.REVERSE,
            self.PARK,
        }:
            return abs(vehicle_speed_kmh) < self.MAX_SHIFT_SPEED_KMH
        return True
