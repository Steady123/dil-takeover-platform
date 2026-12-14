"""Audio-cue runtime configuration."""

from __future__ import annotations

from dataclasses import dataclass, field

# Shared cooldown for indicator-style cues. Keeps repeated indicator ticks from
# overlapping while still tracking the indicator cadence.
INDICATOR_COOLDOWN_S = 0.51


@dataclass
class AudioCueSignalConfig:
    """Configuration for a single MP3-backed cue signal.

    ``file_path`` is optional: when empty the controller falls back to the
    bundled default MP3 shipped alongside the audio package.
    """

    enabled: bool = True
    volume: float = 1.0
    cooldown_s: float = 0.0
    max_duration_s: float = 0.0
    file_path: str = ""


@dataclass
class AudioCuesConfig:
    """Top-level audio-cue integration options (MP3 playback only)."""

    enabled: bool = False
    continue_on_init_failure: bool = True
    sample_rate_hz: int = 48_000
    master_volume: float = 1.0
    indicator_period_s: float = 0.5
    indicator: AudioCueSignalConfig = field(
        default_factory=lambda: AudioCueSignalConfig(
            volume=0.8,
            cooldown_s=INDICATOR_COOLDOWN_S,
        )
    )
    fault_warning: AudioCueSignalConfig = field(
        default_factory=lambda: AudioCueSignalConfig(
            volume=1.0,
            cooldown_s=0.5,
        )
    )
