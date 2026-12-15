"""Static hardware mapping for the Fanatec wheel and pedals."""

from dataclasses import dataclass

from core.enums import ButtonAction

DRIVING_SIMULATOR_HM = "DRIVING_SIMULATOR_HM"
CSL_DD_SETUP = "CSL_DD_SETUP"


@dataclass(frozen=True)
class PedalSetup:
    """SDL2 device topology and pedal axis mapping."""

    wheel_device_index: int
    pedals_device_index: int
    accelerator_axis: int
    brake_axis: int
    pedal_axis_inverted: bool


_PEDAL_SETUPS: dict[str, PedalSetup] = {
    DRIVING_SIMULATOR_HM: PedalSetup(
        wheel_device_index=2,
        pedals_device_index=0,
        accelerator_axis=0,
        brake_axis=1,
        pedal_axis_inverted=False,
    ),
    CSL_DD_SETUP: PedalSetup(
        wheel_device_index=1,
        pedals_device_index=-1,
        accelerator_axis=1,
        brake_axis=4,
        pedal_axis_inverted=True,
    ),
}


def _resolve_pedal_setup(name: str) -> PedalSetup:
    try:
        return _PEDAL_SETUPS[name]
    except KeyError as exc:
        available = ", ".join(sorted(_PEDAL_SETUPS))
        raise ValueError(f"Unknown hardware setup {name!r}. Available setups: {available}") from exc


class HardwareConfig:
    """Axes, buttons, safety limits and filter constants for the wheel."""

    # Setup selector: "DRIVING_SIMULATOR_HM" (wheel dev 2, separate pedals dev 0)
    #                 "CSL_DD_SETUP" (single device 1, pedals through wheel base)
    HARDWARE_SETUP = DRIVING_SIMULATOR_HM

    # Pedals device: -1 = shared with wheel, N >= 0 = separate USB device index.
    _PEDAL_SETUP = _resolve_pedal_setup(HARDWARE_SETUP)
    WHEEL_DEVICE_INDEX = _PEDAL_SETUP.wheel_device_index
    PEDALS_DEVICE_INDEX = _PEDAL_SETUP.pedals_device_index

    STEERING_AXIS = 0                   # -32768 (left) to +32768 (right)
    MAX_WHEEL_ROTATION_DEG = 1080.0
    INVERT_FFB_AXIS = 1                 # -1 to reverse motor direction

    ACCELERATOR_AXIS = _PEDAL_SETUP.accelerator_axis
    BRAKE_AXIS = _PEDAL_SETUP.brake_axis
    CLUTCH_AXIS = -1                    # -1 = not present
    HANDBRAKE_AXIS = -1
    SHIFTER_1_AXIS = -1
    SHIFTER_2_AXIS = -1
    PEDAL_AXIS_INVERTED = _PEDAL_SETUP.pedal_axis_inverted
    PEDAL_DEADZONE = 0.02               # 2% deadzone (filter noise)

    NUM_BUTTONS = 27
    HAS_HAT_SWITCH = True

    BUTTON_MAP = {
        "SHIFT_DOWN":       5,
        "SHIFT_UP":         4,
        "LEFT_1":           7,
        "LEFT_2":           11,
        "LEFT_3":           9,
        "LEFT_4":           8,
        "JOYSTICK_PUSH":    24,
        "SET_SPEED":        21,
        "RIGHT_UP":         10,
        "RIGHT_DOWN":       6,
        "MINUS":            0,
        "PLUS":             3,
        "WARN":             2,
        "EYE":              1,
        "RELOAD":           26,
    }

    # Toggle semantics: SET_SPEED engages AND disengages the autopilot.
    ACTION_MAP: dict[int, ButtonAction] = {
        BUTTON_MAP["SET_SPEED"]:    ButtonAction.TOGGLE_AUTOPILOT,  # Button 21
        BUTTON_MAP["WARN"]:         ButtonAction.EMERGENCY_STOP,    # Button 2
    }

    MAX_SAFE_TORQUE_COMMAND = 32000     # ~98% of the SDL2 full scale (32767)

    DIRTY_DERIVATIVE_TAU = 0.015         # 15 ms time constant

    @classmethod
    def resolve_pedal_setup(cls, name: str) -> PedalSetup:
        """Resolve pedal setup by name."""
        return _resolve_pedal_setup(name)

    @classmethod
    def configure_setup(cls, name: str) -> None:
        """Apply a named hardware setup to the mutable runtime constants."""
        setup = cls.resolve_pedal_setup(name)
        cls.HARDWARE_SETUP = name
        cls._PEDAL_SETUP = setup
        cls.WHEEL_DEVICE_INDEX = setup.wheel_device_index
        cls.PEDALS_DEVICE_INDEX = setup.pedals_device_index
        cls.ACCELERATOR_AXIS = setup.accelerator_axis
        cls.BRAKE_AXIS = setup.brake_axis
        cls.PEDAL_AXIS_INVERTED = setup.pedal_axis_inverted
