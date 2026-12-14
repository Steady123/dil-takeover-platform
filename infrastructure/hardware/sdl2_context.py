"""SDL2 lifecycle management for one joystick and optional haptic device."""
import warnings

warnings.filterwarnings("ignore", message="Using SDL2 binaries")
import sdl2


class SDL2Context:
    """Manage SDL2 init/open/close for one device context."""

    # Class-level reference counter so several contexts can share one
    # SDL2 init/quit lifecycle (wheel + separate pedals device).
    _init_count: int = 0

    def __init__(self, device_index: int, require_haptic: bool = True):
        """Open the SDL2 joystick (and optional haptic) at the given index."""
        self._device_index = device_index
        self._require_haptic = require_haptic
        self.joystick = None
        self.haptic = None

        # --- SDL2 subsystem init (refcounted) ---
        if SDL2Context._init_count == 0:
            if sdl2.SDL_Init(sdl2.SDL_INIT_JOYSTICK | sdl2.SDL_INIT_HAPTIC) != 0:
                raise RuntimeError(f"SDL2 Init failed: {sdl2.SDL_GetError()}")
        SDL2Context._init_count += 1

        try:
            # --- Open joystick ---
            self.joystick = sdl2.SDL_JoystickOpen(device_index)
            if not self.joystick:
                raise RuntimeError(
                    f"Failed to open SDL2 joystick {device_index}: {sdl2.SDL_GetError()}"
                )

            # --- Open haptic (force feedback) - optional ---
            if require_haptic:
                self.haptic = sdl2.SDL_HapticOpenFromJoystick(self.joystick)
                if not self.haptic:
                    raise RuntimeError("Failed to open SDL2 haptic device.")
        except Exception:
            # Roll back partial init so a failure here doesn't leak SDL state.
            if self.joystick:
                sdl2.SDL_JoystickClose(self.joystick)
                self.joystick = None
            SDL2Context._init_count -= 1
            if SDL2Context._init_count == 0:
                sdl2.SDL_Quit()
            raise

    @property
    def device_index(self) -> int:
        """Index of the SDL2 device this context was opened on."""
        return self._device_index

    @property
    def require_haptic(self) -> bool:
        """Whether this context was opened with haptic/FFB support."""
        return self._require_haptic

    def shutdown(self) -> None:
        """Release every SDL2 resource in the correct order."""
        if self.haptic:
            sdl2.SDL_HapticStopAll(self.haptic)
            sdl2.SDL_HapticClose(self.haptic)
            self.haptic = None

        if self.joystick:
            sdl2.SDL_JoystickClose(self.joystick)
            self.joystick = None

        if SDL2Context._init_count > 0:
            SDL2Context._init_count -= 1
            if SDL2Context._init_count == 0:
                sdl2.SDL_Quit()