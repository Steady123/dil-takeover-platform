"""Runtime audio-cue trigger controller."""

from __future__ import annotations

import logging
from pathlib import Path

from config.run_profile.audio_cues_config import AudioCuesConfig, AudioCueSignalConfig
from infrastructure.audio.backends import AudioPlaybackError, PygameMixerBackend

logger = logging.getLogger(__name__)

# Bundled MP3 files used when a cue config has no ``file_path``.
_AUDIO_DIR = Path(__file__).resolve().parent
DEFAULT_INDICATOR_MP3 = str(_AUDIO_DIR / "indicator_tick.mp3")
DEFAULT_FAULT_WARNING_MP3 = str(_AUDIO_DIR / "fault_warning.mp3")


class AudioCueController:
    """Drive indicator and fault-warning audio cues from control-loop state."""

    def __init__(self, config: AudioCuesConfig) -> None:
        """Store configuration and initialise runtime trigger state."""
        self._config = config
        self._enabled = bool(config.enabled)
        self._backend: PygameMixerBackend | None = None
        self._time_s = 0.0
        self._prev_indicator_on = False
        self._prev_fault_active = False
        self._next_allowed_s = {
            "indicator": 0.0,
            "fault_warning": 0.0,
        }
        self._indicator_time_to_next_s = 0.0

    @property
    def is_enabled(self) -> bool:
        """Return whether audio cue playback is currently active."""
        return self._enabled and self._backend is not None

    def connect(self) -> None:
        """Initialise backend and preload the MP3 file of every enabled cue."""
        if not self._enabled:
            return
        try:
            backend = PygameMixerBackend(sample_rate_hz=self._config.sample_rate_hz)
        except AudioPlaybackError as exc:
            if self._config.continue_on_init_failure:
                logger.warning("Audio cues disabled after backend init failure: %s", exc)
                self._enabled = False
                return
            raise
        self._backend = backend
        try:
            if self._config.indicator.enabled:
                backend.preload("indicator", self._config.indicator.file_path or DEFAULT_INDICATOR_MP3)
            if self._config.fault_warning.enabled:
                backend.preload(
                    "fault_warning", self._config.fault_warning.file_path or DEFAULT_FAULT_WARNING_MP3
                )
        except Exception as exc:  # noqa: BLE001
            backend.shutdown()
            self._backend = None
            if self._config.continue_on_init_failure:
                logger.warning("Audio cues disabled after preload/init failure: %s", exc)
                self._enabled = False
                return
            raise AudioPlaybackError(f"Audio cue preload failed: {exc}") from exc

    def update(
        self,
        *,
        indicator_left: int | None,
        indicator_right: int | None,
        fault_active: bool,
        dt: float,
    ) -> None:
        """Process one loop tick and emit cue triggers on matching edges/cadence."""
        if not self.is_enabled:
            return

        self._time_s += max(0.0, dt)
        self._update_indicator(indicator_left, indicator_right, dt=max(0.0, dt))
        self._update_fault(fault_active)

    def shutdown(self) -> None:
        """Release backend resources."""
        if self._backend is not None:
            self._backend.shutdown()
            self._backend = None

    def _update_indicator(self, indicator_left: int | None, indicator_right: int | None, *, dt: float) -> None:
        cfg = self._config.indicator
        if not cfg.enabled:
            self._prev_indicator_on = False
            self._indicator_time_to_next_s = 0.0
            return

        indicator_on = bool(indicator_left) or bool(indicator_right)
        if indicator_on and not self._prev_indicator_on:
            self._play("indicator", cfg)
            self._indicator_time_to_next_s = self._config.indicator_period_s
        elif indicator_on:
            self._indicator_time_to_next_s -= dt
            if self._indicator_time_to_next_s <= 0.0:
                self._play("indicator", cfg)
                self._indicator_time_to_next_s += self._config.indicator_period_s
        else:
            self._indicator_time_to_next_s = 0.0

        self._prev_indicator_on = indicator_on

    def _update_fault(self, fault_active: bool) -> None:
        if self._config.fault_warning.enabled and fault_active and not self._prev_fault_active:
            self._play("fault_warning", self._config.fault_warning)
        self._prev_fault_active = fault_active

    def _play(self, key: str, signal_cfg: AudioCueSignalConfig) -> None:
        if self._backend is None:
            return
        if self._time_s < self._next_allowed_s.get(key, 0.0):
            return
        volume = max(0.0, min(1.0, self._config.master_volume * signal_cfg.volume))
        self._backend.play(key, volume, max_duration_s=signal_cfg.max_duration_s)
        self._next_allowed_s[key] = self._time_s + max(0.0, signal_cfg.cooldown_s)
