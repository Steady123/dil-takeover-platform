"""SDL2-based generic steering-wheel adapter (Fanatec, Logitech, Thrustmaster, ...)."""
import time

from config import HardwareConfig
from core.context import ControlLoopContext
from core.results import ControlCommand
from infrastructure.hardware.base_wheel import BaseWheel
from infrastructure.hardware.ffb_manager import FFBManager
from infrastructure.hardware.input.axis_reader import AxisReader
from infrastructure.hardware.input.button_reader import ButtonReader
from infrastructure.hardware.input.steering_processor import SteeringProcessor
from infrastructure.hardware.sdl2_wrapper import SDL2Wrapper


class SDL2Wheel(BaseWheel):
    """SDL2 steering-wheel adapter for wheel, pedal and button I/O."""

    def __init__(self):
        """Initialise :class:`SDL2Wrapper`, :class:`FFBManager` and every input reader."""
        # --- Low-level SDL2 (wheel + FFB) ---
        self.wrapper = SDL2Wrapper(device_index=HardwareConfig.WHEEL_DEVICE_INDEX)

        # --- Optional dedicated pedals device (input-only, no FFB) ---
        self._pedals_wrapper: SDL2Wrapper | None = None
        pedals_idx = HardwareConfig.PEDALS_DEVICE_INDEX
        if pedals_idx >= 0 and pedals_idx != HardwareConfig.WHEEL_DEVICE_INDEX:
            self._pedals_wrapper = SDL2Wrapper(
                device_index=pedals_idx,
                require_haptic=False,
            )

        # --- FFB effect manager ---
        self._ffb = FFBManager(self.wrapper)

        # --- Steering (normalisation + timing + derivatives) ---
        self._steering = SteeringProcessor(
            axis_reader=AxisReader(
                axis_index=HardwareConfig.STEERING_AXIS,
                symmetric=True,
            ),
            max_rotation_deg=HardwareConfig.MAX_WHEEL_ROTATION_DEG,
            derivative_tau=HardwareConfig.DIRTY_DERIVATIVE_TAU,
        )

        # --- Pedal readers ---
        self._accel_reader = AxisReader(
            axis_index=HardwareConfig.ACCELERATOR_AXIS,
            inverted=HardwareConfig.PEDAL_AXIS_INVERTED,
            deadzone=HardwareConfig.PEDAL_DEADZONE,
        )
        self._brake_reader = AxisReader(
            axis_index=HardwareConfig.BRAKE_AXIS,
            inverted=HardwareConfig.PEDAL_AXIS_INVERTED,
            deadzone=HardwareConfig.PEDAL_DEADZONE,
        )
        self._clutch_reader = None
        if HardwareConfig.CLUTCH_AXIS >= 0:
            self._clutch_reader = AxisReader(
                axis_index=HardwareConfig.CLUTCH_AXIS,
                inverted=HardwareConfig.PEDAL_AXIS_INVERTED,
                deadzone=HardwareConfig.PEDAL_DEADZONE,
            )

        # --- Button reader ---
        self._button_reader = ButtonReader(
            num_buttons=HardwareConfig.NUM_BUTTONS,
            has_hat=HardwareConfig.HAS_HAT_SWITCH,
        )

        # --- Steering "first real value" flag ------------------------
        # SDL2 can report 0 for an axis until the driver fires its first
        # event, which reads as "centred". Confirmed once any raw steering
        # value other than 0 has been read since the device was opened.
        self._steering_confirmed: bool = False

        # --- Pedal "first real value" gate ---------------------------
        # SDL2 returns 0 for any axis until the driver has fired its
        # first axis event. With PEDAL_AXIS_INVERTED=True that 0
        # normalises to ~0.5 ("half pressed") during INIT. We therefore
        # ignore the pedal axis and report 0.0 until we see at least
        # one raw value != 0 (= the driver has reported a real reading).
        self._pedal_axis_ready: dict[int, bool] = {
            self._accel_reader.axis_index: False,
            self._brake_reader.axis_index: False,
        }
        if self._clutch_reader is not None:
            self._pedal_axis_ready[self._clutch_reader.axis_index] = False

    @property
    def _pedals_source(self) -> SDL2Wrapper:
        """SDL2Wrapper that owns the pedal axes (wheel device or dedicated pedals device)."""
        return self._pedals_wrapper if self._pedals_wrapper is not None else self.wrapper

    def wake_up_sensors(self) -> None:
        """Sends a tiny, rapid FFB burst left and right to physically jog the wheel."""
        burst_strength = 6000 * HardwareConfig.INVERT_FFB_AXIS

        print("Calibrating wheel sensors...")

        self.wrapper.set_constant_force(int(burst_strength))
        time.sleep(0.1)

        self.wrapper.set_constant_force(int(-burst_strength))
        time.sleep(0.1)

        self.wrapper.set_constant_force(0)
        time.sleep(0.1)

        # Pump the OS event queue to grab that fresh, accurate reading.
        self.wrapper.poll()
        self._read_steering_raw()

    @property
    def steering_reading_confirmed(self) -> bool:
        """Return whether SDL2 has reported a raw steering value other than 0."""
        return self._steering_confirmed

    def _read_steering_raw(self) -> int:
        """Read the raw steering axis and remember the first non-zero value."""
        raw = self.wrapper.read_axis(HardwareConfig.STEERING_AXIS)
        if raw != 0:
            self._steering_confirmed = True
        return raw

    def update_context(self, context: ControlLoopContext) -> None:
        """Poll SDL2 and write steering angle, pedals and buttons into the context."""
        # 1. Pump OS events once per loop (per device).
        self.wrapper.poll()
        if self._pedals_wrapper is not None:
            self._pedals_wrapper.poll()

        # 2. Steering (angle + timing + derivatives).
        raw_steering = self._read_steering_raw()
        self._steering.process(raw_steering, context)

        # 3. Pedals (unipolar: 0.0 to 1.0).
        self._read_pedals(context)

        # 4. Buttons and hat (always from the wheel device).
        self._read_buttons(context)

    def _read_pedal(self, src: SDL2Wrapper, reader: AxisReader) -> float:
        """Read one pedal axis after SDL2 reports a real value."""
        raw = src.read_axis(reader.axis_index)
        if not self._pedal_axis_ready[reader.axis_index]:
            if raw == 0:
                return 0.0
            self._pedal_axis_ready[reader.axis_index] = True
        return reader.read_normalized(raw)

    def _read_pedals(self, context: ControlLoopContext) -> None:
        """Read and normalise every pedal axis into the context."""
        src = self._pedals_source

        context.pedals.accelerator = self._read_pedal(src, self._accel_reader)
        context.pedals.brake = self._read_pedal(src, self._brake_reader)
        if self._clutch_reader is not None:
            context.pedals.clutch = self._read_pedal(src, self._clutch_reader)

    def _read_buttons(self, context: ControlLoopContext) -> None:
        """Read every button and the hat switch into the context."""
        pressed = self.wrapper.read_all_buttons(self._button_reader.num_buttons)

        hat_xy = (0, 0)
        if self._button_reader.has_hat:
            hat_xy = self.wrapper.read_hat()

        self._button_reader.update(context.buttons, pressed, hat_xy)

    def apply_command(self, command: ControlCommand) -> None:
        """Apply every FFB effect from the :class:`ControlCommand` to the hardware."""
        self._ffb.apply(command.ffb)

    def shutdown(self) -> None:
        """Stop every effect and release SDL2 resources (wheel + optional pedals)."""
        self._ffb.stop_all()
        self.wrapper.cleanup()
        if self._pedals_wrapper is not None:
            self._pedals_wrapper.cleanup()
            self._pedals_wrapper = None

    def ffb_snapshot(self) -> dict[str, int]:
        """Forward the :class:`FFBManager` per-cycle counters."""
        return self._ffb.snapshot()
