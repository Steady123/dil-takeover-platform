"""Scripted mock runs and their stored reference, used by ``test_golden_runs.py``.

Record the reference again after an intended change of the control behavior::

    python -m tests.application._golden_shared --record
"""
from __future__ import annotations

import argparse
import json
import time
from collections.abc import Callable
from itertools import groupby
from pathlib import Path

import pytest

from application.app_builder import build
from application.control_loop import ControlLoop
from application.control_loop_runtime import ControlLoopRuntime
from config.hardware_config import HardwareConfig
from config.run_profile import (
    DisplayMode,
    ManeuverType,
    RunProfile,
    SimulatorBackend,
    WheelBackend,
    load_profile,
)
from config.system_config import SystemConfig
from core.context import ControlLoopContext
from core.enums import CarMakerSimStatus
from core.results import ControlCommand

REFERENCE_FILE = Path(__file__).with_name("golden_reference.json")
RECORD_COMMAND = "python -m tests.application._golden_shared --record"

CYCLES = 3000
_CLOCK_START_S = 1000.0
_FAULT_TRIGGER_M = 20.0
_SAMPLE_STRIDE = 30  # cycles between two stored rows; rows around events are added
_REPO_ROOT = Path(__file__).resolve().parents[2]

# Compared columns with their absolute tolerance. A tolerance is larger than one
# rounding step of the column, so that another platform cannot flip the last digit.
# Left out on purpose: dbg_* (rounding may change) and the torque estimate
# (diagnostic outside the automated states). Text and None must match exactly.
COLUMN_TOLERANCES: dict[str, float] = {
    "state": 0.0,
    "sim_target_angle": 0.03,
    "sim_effective_target_angle": 0.03,
    "sim_effective_target_velocity": 0.03,
    "real_wheel_angle": 0.03,
    "real_wheel_velocity": 0.03,
    "ffb_constant_force": 1.0,
    "ffb_spring_coeff": 1.0,
    "ffb_damper_coeff": 1.0,
    "ffb_friction_coeff": 1.0,
    "ffb_sine_amplitude": 1.0,
    "sim_steering_cmd": 0.03,  # from the returned command, not a telemetry column
    "sim_accel_cmd": 0.003,
    "sim_brake_cmd": 0.003,
    "sim_selector_cmd": 0.0,
    "sim_accel_override": 0.003,
    "takeover_flag": 0.0,
    "takeover_suppressed_by_grace": 0.0,
    "takeover_level": 0.0,
    "takeover_reason": 0.0,
    "re_engage_progress": 0.003,
    "re_engage_rejection": 0.0,
    "safety_fault": 0.0,
    "safety_reason": 0.0,
    "blend_is_blending": 0.0,
    "blend_alpha": 0.003,
    "blend_start_angle": 0.03,
}


def _re_engage_without_grace() -> RunProfile:
    """Takeover detection stays active while the re-engage setpoint is shaped.

    Only this scenario notices when the detector sees the live target instead
    of the shaped one: the difference of up to 40 deg is a takeover for it.
    """
    profile = RunProfile()
    profile.mock_sim.maneuver = ManeuverType.SINE
    profile.mock_sim.amplitude_deg = 40.0
    profile.re_engage.grace_cycles = 0
    profile.re_engage.validation_cycles = 120
    return profile


SCENARIOS: dict[str, Callable[[], RunProfile]] = {
    "default": RunProfile,
    "alert_only": lambda: load_profile(_REPO_ROOT / "studies/Kubacki/warn/City_QuadOnRoad_GoLeft.json"),
    "angle_offset": lambda: load_profile(
        _REPO_ROOT / "studies/Kubacki/warn/Expressway_TruckSwerve_Quad_GoLeft.json"
    ),
    "driver_override": lambda: load_profile(
        _REPO_ROOT / "examples/fault_injection/steering_fault_relay_quick_test.json"
    ),
    "re_engage_without_grace": _re_engage_without_grace,
}


class _NoArtefacts:
    """Keep the whole run in one buffer and write no run directory."""

    run_dir = None

    def rotate(self, *_loggers) -> None:
        return None


class ScriptedSession:
    """Mock session with a simulated clock and a fixed script of driver inputs."""

    def __init__(self, profile: RunProfile, monkeypatch: pytest.MonkeyPatch, *, write_run_dir: bool = False):
        """Build the session. The clock has to be patched before ``build()`` reads it."""
        self.cycle = 0
        monkeypatch.setattr(time, "perf_counter", lambda: _CLOCK_START_S + self.cycle / SystemConfig.LOOP_HZ)

        self.components = build(_without_devices(profile))
        self._read_wheel = self.components.wheel.update_context
        self._read_simulator = self.components.simulator.update_context
        monkeypatch.setattr(self.components.wheel, "update_context", self._scripted_wheel)
        monkeypatch.setattr(self.components.simulator, "update_context", self._scripted_simulator)

        runtime = ControlLoopRuntime.for_profile(profile, display=self.components.display)
        if not write_run_dir:
            runtime.artefacts = _NoArtefacts()
        self.event_logger = runtime.event_logger
        self.loop = ControlLoop(self.components, runtime=runtime)

    def step(self) -> ControlCommand:
        """Run one control cycle and advance the clock by one period."""
        command = self.loop.step()
        self.cycle += 1
        return command

    def _scripted_wheel(self, context: ControlLoopContext) -> None:
        self._read_wheel(context)
        context.buttons.states = {
            HardwareConfig.BUTTON_MAP["SET_SPEED"]: any(
                start <= self.cycle < start + 10 for start in (800, 1400, 2000)
            ),
            HardwareConfig.BUTTON_MAP["WARN"]: 2800 <= self.cycle < 2810,  # emergency stop
        }
        if 400 <= self.cycle < 500:
            context.pedals.brake = 0.5
        if 1100 <= self.cycle < 1200:
            context.pedals.accelerator = 0.3
        if 1600 <= self.cycle < 1700:
            context.pedals.accelerator = 1.0

    def _scripted_simulator(self, context: ControlLoopContext) -> None:
        self._read_simulator(context)
        if 2400 <= self.cycle < 2450:
            context.sim.status = CarMakerSimStatus.IDLE.value
            context.sim.is_active = False


def _without_devices(profile: RunProfile) -> RunProfile:
    profile.wheel = WheelBackend.MOCK
    profile.simulator = SimulatorBackend.MOCK
    profile.display_mode = DisplayMode.NONE
    profile.audio_cues.enabled = False
    steering_fault = profile.fault_injection.steering
    steering_fault.seat_relay_vibration.enabled = False
    steering_fault.trigger_distance_m = _FAULT_TRIGGER_M
    return profile


def run_scenario(name: str, monkeypatch: pytest.MonkeyPatch) -> dict[str, list]:
    """Run one scenario and return its states, its events and the telemetry rows of all frames."""
    session = ScriptedSession(SCENARIOS[name](), monkeypatch)
    rows = session.components.logger.data_buffer
    states = []
    for _ in range(CYCLES):
        logged_frames = len(rows)
        command = session.step()
        states.append(session.components.context.flags.system_state.value)
        if len(rows) > logged_frames:
            rows[-1]["sim_steering_cmd"] = command.sim_steering_cmd
    return {
        "states": [[state, len(list(cycles))] for state, cycles in groupby(states)],
        "events": [[e["frame"], e["kind"], e["details"]] for e in session.event_logger.events],
        "rows": rows,
    }


def row_differences(reference: dict[str, list], rows: list[dict]) -> list[str]:
    """Compare the sampled reference rows with the rows of a new run."""
    if reference["columns"] != ["frame", *COLUMN_TOLERANCES]:
        return ["the columns of the reference file and COLUMN_TOLERANCES differ"]
    differences = []
    for frame, *expected_values in reference["rows"]:
        if frame >= len(rows):
            differences.append(f"frame {frame}: missing, the run has {len(rows)} frames")
            continue
        for column, expected in zip(COLUMN_TOLERANCES, expected_values, strict=True):
            actual = rows[frame].get(column, "<no such column>")
            if not _matches(expected, actual, COLUMN_TOLERANCES[column]):
                differences.append(f"frame {frame}, {column}: reference {expected!r}, now {actual!r}")
    return differences


def _matches(expected: object, actual: object, tolerance: float) -> bool:
    if isinstance(expected, int | float) and isinstance(actual, int | float):
        return abs(actual - expected) <= tolerance
    return actual == expected


def _sampled(run: dict[str, list]) -> dict[str, list]:
    """Reduce a run to the part that is stored in the reference file."""
    frames = set(range(0, len(run["rows"]), _SAMPLE_STRIDE))
    for event_frame, _kind, _details in run["events"]:
        frames.update((event_frame - 1, event_frame, event_frame + 1, event_frame + 10))
    return {
        "states": run["states"],
        "events": run["events"],
        "columns": ["frame", *COLUMN_TOLERANCES],
        "rows": [
            [frame, *(_rounded(run["rows"][frame][column]) for column in COLUMN_TOLERANCES)]
            for frame in sorted(frames)
            if 0 <= frame < len(run["rows"])
        ],
    }


def _rounded(value: object) -> object:
    return round(value, 3) if isinstance(value, float) else value


def _to_json(reference: dict[str, dict[str, list]]) -> str:
    """Serialize with one event or row per line, so that a diff stays readable."""
    scenarios = []
    for name, parts in reference.items():
        blocks = []
        for part, entries in parts.items():
            lines = ",\n".join(f"   {json.dumps(entry, separators=(',', ':'))}" for entry in entries)
            blocks.append(f"  {json.dumps(part)}: [\n{lines}\n  ]")
        scenarios.append(f" {json.dumps(name)}: {{\n" + ",\n".join(blocks) + "\n }")
    return "{\n" + ",\n".join(scenarios) + "\n}\n"


def record_reference(path: Path = REFERENCE_FILE) -> None:
    """Run all scenarios and store the result as the new reference."""
    reference = {}
    for name in SCENARIOS:
        with pytest.MonkeyPatch.context() as monkeypatch:
            reference[name] = _sampled(run_scenario(name, monkeypatch))
    path.write_text(_to_json(reference), encoding="utf-8", newline="\n")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Record the reference of the golden runs.")
    parser.add_argument(
        "--record", action="store_true", required=True, help=f"overwrite {REFERENCE_FILE.name}"
    )
    parser.parse_args()
    record_reference()
    print(f"Recorded {REFERENCE_FILE}")
