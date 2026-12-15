"""Audio cue playback engine.

The control loop runs at a fixed high rate and must never block on audio I/O.
Cue playback is therefore delegated to a small playback engine that decodes the
MP3 once on preload and plays it asynchronously (off the control thread) on
play. This module owns that engine.

PygameMixerBackend is non-blocking, polyphonic and plays MP3 files directly via
SDL_mixer (bundled with pygame).
"""

from __future__ import annotations

import logging

logger = logging.getLogger(__name__)


class AudioPlaybackError(RuntimeError):
    """Raised when audio initialisation or playback fails."""


class PygameMixerBackend:
    """Non-blocking MP3 playback engine backed by pygame.mixer."""

    def __init__(self, *, sample_rate_hz: int) -> None:
        """Initialise pygame mixer for low-latency mono cue playback."""
        try:
            import pygame
        except ModuleNotFoundError as exc:
            raise AudioPlaybackError(
                "pygame is not installed; install the optional audio extra"
            ) from exc

        self._pygame = pygame
        self._sounds: dict[str, object] = {}

        try:
            pygame.mixer.init(
                frequency=sample_rate_hz,
                size=-16,
                channels=1,
                buffer=512,
            )
        except Exception as exc:  # noqa: BLE001
            raise AudioPlaybackError(f"pygame mixer init failed: {exc}") from exc

    def preload(self, key: str, file_path: str) -> None:
        """Decode one MP3 file and store it under ``key``."""
        self._sounds[key] = self._pygame.mixer.Sound(file_path)

    def play(self, key: str, volume: float, *, max_duration_s: float = 0.0) -> None:
        """Play one cue asynchronously; skip a cue that was not preloaded."""
        sound = self._sounds.get(key)
        if sound is None:
            return
        sound.set_volume(volume)
        maxtime_ms = int(max(0.0, max_duration_s) * 1000)
        sound.play(maxtime=maxtime_ms)

    def shutdown(self) -> None:
        """Release pygame mixer resources."""
        try:
            self._pygame.mixer.quit()
        except Exception:  # noqa: BLE001
            logger.debug("pygame mixer quit failed", exc_info=True)
