"""SDL2 haptic effects: drive every force-feedback effect on a haptic device."""
import sdl2

from infrastructure.hardware.sdl2_context import SDL2Context


class SDL2Effects:
    """Manage every SDL2 haptic effect for a single device."""

    def __init__(self, context: SDL2Context):
        """Initialise every effect slot and reserve it on the hardware."""
        self._context = context

        # --- Effect Slots ---
        self._constant_id: int = -1
        self._damper_id: int = -1
        self._spring_id: int = -1
        self._friction_id: int = -1
        self._sine_id: int = -1

        # --- Effect structs (in RAM, refreshed each cycle) ---
        self._constant_effect = sdl2.SDL_HapticEffect()
        self._damper_effect = sdl2.SDL_HapticEffect()
        self._spring_effect = sdl2.SDL_HapticEffect()
        self._friction_effect = sdl2.SDL_HapticEffect()
        self._sine_effect = sdl2.SDL_HapticEffect()

        # --- Initialise every effect ---
        self._init_constant_force()
        self._init_damper()
        self._init_spring()
        self._init_friction()
        self._init_sine()

    # =================================================================
    # Effect Initialization (once at startup)
    # =================================================================

    def _init_constant_force(self) -> None:
        """Create the constant-force effect (controller output, always active)."""
        ef = self._constant_effect
        ef.type = sdl2.SDL_HAPTIC_CONSTANT
        ef.constant.direction.type = sdl2.SDL_HAPTIC_CARTESIAN
        ef.constant.direction.dir[0] = 1
        ef.constant.length = sdl2.SDL_HAPTIC_INFINITY
        ef.constant.level = 0

        self._constant_id = sdl2.SDL_HapticNewEffect(self._context.haptic, ef)
        if self._constant_id < 0:
            self._context.shutdown()
            raise RuntimeError(f"Failed to create Constant Force effect: {sdl2.SDL_GetError()}")

        sdl2.SDL_HapticRunEffect(self._context.haptic, self._constant_id, 1)

    def _init_damper(self) -> None:
        """Create the damper effect (velocity-dependent resistance)."""
        ef = self._damper_effect
        ef.type = sdl2.SDL_HAPTIC_DAMPER
        ef.condition.direction.type = sdl2.SDL_HAPTIC_CARTESIAN
        ef.condition.direction.dir[0] = 1
        ef.condition.length = sdl2.SDL_HAPTIC_INFINITY
        ef.condition.right_coeff[0] = 0
        ef.condition.left_coeff[0] = 0
        ef.condition.right_sat[0] = 32767
        ef.condition.left_sat[0] = 32767

        self._damper_id = sdl2.SDL_HapticNewEffect(self._context.haptic, ef)
        if self._damper_id < 0:
            print(f"[FFB] Damper effect not supported: {sdl2.SDL_GetError()}")

    def _init_spring(self) -> None:
        """Create the spring effect (position-dependent restoring force)."""
        ef = self._spring_effect
        ef.type = sdl2.SDL_HAPTIC_SPRING
        ef.condition.direction.type = sdl2.SDL_HAPTIC_CARTESIAN
        ef.condition.direction.dir[0] = 1
        ef.condition.length = sdl2.SDL_HAPTIC_INFINITY
        ef.condition.right_coeff[0] = 0
        ef.condition.left_coeff[0] = 0
        ef.condition.right_sat[0] = 32767
        ef.condition.left_sat[0] = 32767
        ef.condition.center[0] = 0
        ef.condition.deadband[0] = 0

        self._spring_id = sdl2.SDL_HapticNewEffect(self._context.haptic, ef)
        if self._spring_id < 0:
            print(f"[FFB] Spring effect not supported: {sdl2.SDL_GetError()}")

    def _init_friction(self) -> None:
        """Create the friction effect (direction-independent resistance)."""
        ef = self._friction_effect
        ef.type = sdl2.SDL_HAPTIC_FRICTION
        ef.condition.direction.type = sdl2.SDL_HAPTIC_CARTESIAN
        ef.condition.direction.dir[0] = 1
        ef.condition.length = sdl2.SDL_HAPTIC_INFINITY
        ef.condition.right_coeff[0] = 0
        ef.condition.left_coeff[0] = 0
        ef.condition.right_sat[0] = 32767
        ef.condition.left_sat[0] = 32767

        self._friction_id = sdl2.SDL_HapticNewEffect(self._context.haptic, ef)
        if self._friction_id < 0:
            print(f"[FFB] Friction effect not supported: {sdl2.SDL_GetError()}")

    def _init_sine(self) -> None:
        """Create the sine effect (periodic vibration / warning signal)."""
        ef = self._sine_effect
        ef.type = sdl2.SDL_HAPTIC_SINE
        ef.periodic.direction.type = sdl2.SDL_HAPTIC_CARTESIAN
        ef.periodic.direction.dir[0] = 1
        ef.periodic.length = 0
        ef.periodic.period = 100
        ef.periodic.magnitude = 0
        ef.periodic.offset = 0
        ef.periodic.phase = 0
        ef.periodic.attack_length = 0
        ef.periodic.fade_length = 0

        self._sine_id = sdl2.SDL_HapticNewEffect(self._context.haptic, ef)
        if self._sine_id < 0:
            print(f"[FFB] Sine effect not supported: {sdl2.SDL_GetError()}")

    # =================================================================
    # Constant Force
    # =================================================================

    def set_constant_force(self, level: int) -> None:
        """Update the constant-force effect (controller output)."""
        self._constant_effect.constant.level = level
        sdl2.SDL_HapticUpdateEffect(
            self._context.haptic, self._constant_id, self._constant_effect,
        )

    # =================================================================
    # Condition Effects
    # =================================================================

    def set_damper(self, coeff: int) -> None:
        """Update the damper effect (velocity-dependent resistance)."""
        if self._damper_id < 0:
            return

        clamped = max(0, min(32767, coeff))
        ef = self._damper_effect
        ef.condition.right_coeff[0] = clamped
        ef.condition.left_coeff[0] = clamped

        sdl2.SDL_HapticUpdateEffect(
            self._context.haptic, self._damper_id, ef,
        )

        if clamped > 0:
            sdl2.SDL_HapticRunEffect(self._context.haptic, self._damper_id, 1)
        else:
            sdl2.SDL_HapticStopEffect(self._context.haptic, self._damper_id)

    def set_spring(self, coeff: int, center: int = 0, deadband: int = 0) -> None:
        """Update the spring effect (position-dependent restoring force)."""
        if self._spring_id < 0:
            return

        clamped_coeff = max(0, min(32767, coeff))
        clamped_center = max(-32768, min(32767, center))
        clamped_dead = max(0, min(32767, deadband))

        ef = self._spring_effect
        ef.condition.right_coeff[0] = clamped_coeff
        ef.condition.left_coeff[0] = clamped_coeff
        ef.condition.center[0] = clamped_center
        ef.condition.deadband[0] = clamped_dead

        sdl2.SDL_HapticUpdateEffect(
            self._context.haptic, self._spring_id, ef,
        )

        if clamped_coeff > 0:
            sdl2.SDL_HapticRunEffect(self._context.haptic, self._spring_id, 1)
        else:
            sdl2.SDL_HapticStopEffect(self._context.haptic, self._spring_id)

    def set_friction(self, coeff: int) -> None:
        """Update the friction effect (constant motion resistance)."""
        if self._friction_id < 0:
            return

        clamped = max(0, min(32767, coeff))
        ef = self._friction_effect
        ef.condition.right_coeff[0] = clamped
        ef.condition.left_coeff[0] = clamped

        sdl2.SDL_HapticUpdateEffect(
            self._context.haptic, self._friction_id, ef,
        )

        if clamped > 0:
            sdl2.SDL_HapticRunEffect(self._context.haptic, self._friction_id, 1)
        else:
            sdl2.SDL_HapticStopEffect(self._context.haptic, self._friction_id)

    # =================================================================
    # Periodic Effects
    # =================================================================

    def set_sine(self, amplitude: int, frequency_hz_100: int, duration_ms: int = 0) -> None:
        """Update the sine effect (periodic vibration)."""
        if self._sine_id < 0:
            return

        clamped_amp = max(0, min(32767, amplitude))

        ef = self._sine_effect
        ef.periodic.magnitude = clamped_amp

        if frequency_hz_100 > 0:
            ef.periodic.period = max(1, 100000 // frequency_hz_100)
        else:
            ef.periodic.period = 100

        ef.periodic.length = sdl2.SDL_HAPTIC_INFINITY if duration_ms == 0 else duration_ms

        sdl2.SDL_HapticUpdateEffect(
            self._context.haptic, self._sine_id, ef,
        )

        if clamped_amp > 0:
            sdl2.SDL_HapticRunEffect(self._context.haptic, self._sine_id, 1)
        else:
            sdl2.SDL_HapticStopEffect(self._context.haptic, self._sine_id)

    # =================================================================
    # Stop All
    # =================================================================

    def stop_all_effects(self) -> None:
        """Stop every running effect and reset their parameters to 0."""
        self.set_constant_force(0)
        self.set_damper(0)
        self.set_spring(0)
        self.set_friction(0)
        self.set_sine(0, 0)