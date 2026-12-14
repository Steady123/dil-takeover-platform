"""Audio cue assets for MP3 playback."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

_AUDIO_DIR = Path(__file__).resolve().parent

# Default bundled MP3 cues used when a signal config omits ``file_path``.
DEFAULT_INDICATOR_MP3 = _AUDIO_DIR / "indicator_tick.mp3"
DEFAULT_FAULT_WARNING_MP3 = _AUDIO_DIR / "fault_warning.mp3"


@dataclass(frozen=True)
class AudioCueAsset:
    """Resolved MP3 cue asset passed to the playback backend."""

    file_path: str


def build_file_asset(file_path: str | Path) -> AudioCueAsset:
    """Build an MP3 cue asset from a file path."""
    return AudioCueAsset(file_path=str(file_path))
