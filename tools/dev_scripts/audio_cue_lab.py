from __future__ import annotations

import argparse
import time

from config.run_profile.audio_cues_config import AudioCuesConfig, AudioCueSignalConfig
from infrastructure.audio.audio_cue_controller import AudioCueController

_FAULT_START_S = 2.0
_FAULT_DURATION_S = 0.3
_INDICATOR_MIXED_WINDOW_RATIO = 0.6


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Manual audio cue lab for bench testing (MP3 only).")
    parser.add_argument(
        "--scenario",
        choices=("indicator", "fault", "mixed"),
        default="mixed",
        help="Scenario to run.",
    )
    parser.add_argument(
        "--indicator-file",
        default="",
        help="Optional MP3 path for the indicator cue (defaults to bundled MP3).",
    )
    parser.add_argument(
        "--fault-file",
        default="",
        help="Optional MP3 path for the fault warning cue (defaults to bundled MP3).",
    )
    parser.add_argument("--duration-s", type=float, default=8.0, help="Scenario duration in seconds.")
    return parser.parse_args()


def _build_config(args: argparse.Namespace) -> AudioCuesConfig:
    indicator_cfg = AudioCueSignalConfig(
        enabled=True,
        volume=1.0,
        cooldown_s=0.51,
        file_path=args.indicator_file,
    )
    fault_cfg = AudioCueSignalConfig(
        enabled=True,
        volume=1.0,
        cooldown_s=0.5,
        file_path=args.fault_file,
    )
    return AudioCuesConfig(
        enabled=True,
        continue_on_init_failure=False,
        sample_rate_hz=48_000,
        master_volume=1.0,
        indicator_period_s=0.5,
        indicator=indicator_cfg,
        fault_warning=fault_cfg,
    )


def _run_scenario(controller: AudioCueController, scenario: str, duration_s: float) -> None:
    dt = 0.01
    t = 0.0
    print(f"Running scenario={scenario} for {duration_s:.1f}s (Ctrl+C to stop)")
    while t < duration_s:
        indicator_left = 0
        indicator_right = 0
        fault_active = False

        if scenario == "indicator":
            indicator_left = 1
        elif scenario == "fault":
            fault_active = 1.0 <= t <= 1.0 + _FAULT_DURATION_S
        elif scenario == "mixed":
            indicator_left = 1 if t < duration_s * _INDICATOR_MIXED_WINDOW_RATIO else 0
            fault_active = _FAULT_START_S <= t <= _FAULT_START_S + _FAULT_DURATION_S

        controller.update(
            indicator_left=indicator_left,
            indicator_right=indicator_right,
            fault_active=fault_active,
            dt=dt,
        )
        time.sleep(dt)
        t += dt


def main() -> None:
    args = _parse_args()
    config = _build_config(args)
    controller = AudioCueController(config)
    controller.connect()
    try:
        try:
            _run_scenario(controller, args.scenario, args.duration_s)
        except KeyboardInterrupt:
            print("Interrupted; shutting down.")
    finally:
        controller.shutdown()


if __name__ == "__main__":
    main()
