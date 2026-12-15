# Changelog

All notable changes to this project are documented in this file. The format
follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and versions
follow [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

The maintainer updates this file at release time from the descriptions of the
merged pull requests.

## [Unreleased]

## [1.1.0] - 2026-12-15

Correct evaluation of recorded runs, a more robust start and revised
documentation. Profiles for 1.0.0 load without changes.

If you evaluate recordings made with 1.0.0, run `compute_kpis` on them again.
Several values in `kpis.json` were wrong, see "Fixed".

### Added

- `CONTRIBUTING.md` and a pull-request template.
- Tests that load every example profile and check the links of the documentation.
- Key `takeover.unfinished` in `kpis.json`: takeovers after which the driver did
  not hand back before the recording ended.

### Changed

- The complete documentation is revised for new users: first run, glossary,
  reference of all profile fields, safety notes for the real wheel, known
  limitations, `events.csv` and a worked example for extensions.
- `takeover.mean_duration_s` and `takeover.max_duration_s` in `kpis.json` give the
  time until the driver hands back. They gave the length of the detector pulse,
  about 0.01 s.
- `events_schema_version` and `kpi_schema_version` are 2.
- `main.py` returns exit code 1 if the wheel, the seat relay, the audio output or
  the simulator cannot start.
- A backend value without an implementation stops the start with an error. It
  fell back to a mock without a message.
- `examples/profiles/default_mock_profile.json` serves the instrument cluster on
  this PC only (`127.0.0.1`).

### Fixed

- The emergency stop works if another button is pressed in the same control cycle.
- A torque command that is not a number gives zero force. It gave almost full force
  for one control cycle.
- `telemetry.csv` and `events.csv` use the same clock. In the first run directory
  after a program start, event times were offset by the rest of the start-up, about
  0.4 s in test runs. `compute_kpis` and `plot_fault_response` also correct this
  for existing recordings.
- `baseline_vehicle_speed_m_s` and `min_tlc_s` in `kpis.json` are computed in m/s.
- The KPIs find the takeover of the fault mode `DRIVER_OVERRIDE`.
- `setup.bat` can be run again. A second run left `pycarmaker` unusable; running the
  new version repairs it.
- Profiles that are saved as UTF-8 with a byte-order mark load.
- `plot_tabbed` does not write into the run directory, and `plot_fault_response` and
  `compare_fault_runs` do not fail on Windows when their output is redirected.
- `discover_hardware` names the correct place for device indices, and
  `relay_selftest` uses `COM3` by default.

## [1.0.0] - 2026-12-15

First public release. It contains the platform as described in the master's
thesis "Entwicklung einer Driver-in-the-Loop-Forschungsplattform zur
Untersuchung von Fahreruebernahmen" (development of a driver-in-the-loop
research platform for studying driver takeovers, HM Hochschule Muenchen, 2026).

### Added

- Steer-by-wire control loop at 100 Hz that couples a Fanatec or other SDL2
  wheel and pedals to the driving simulation IPG CarMaker. Mock backends replace
  wheel and simulator for work without hardware.
- State machine with seven states for automated driving, driver takeover, manual
  driving and return to automated driving (re-engage), with smooth transitions
  between automated and manual steering.
- PID steering controller for automated driving and a speed-dependent
  steering-feel model for manual driving.
- Takeover detection, a safety watchdog with nine fault categories, and an
  emergency-stop button.
- Injection of controlled steering faults for experiments.
- Takeover warning through the instrument cluster (warning triangle, German and
  English), sound and vibration of the seat.
- Instrument cluster in the browser, on the same PC or on a Raspberry Pi.
- Configuration through JSON run profiles. The control-loop frequency is set in
  `SystemConfig.LOOP_HZ`; cycle counts in profiles refer to 100 Hz and are scaled
  to the configured frequency.
- Telemetry and event logs for each run under `runs/`.
- KPI computation, plots and hardware diagnostics in `tools/`.
- Test suite that runs without hardware.
- Profiles and CarMaker TestRuns of a participant study in `studies/Kubacki/`:
  four scenarios, each with and without warning. See `studies/README.md`.

### Changed

The sessions of the participant study took place in July 2026 with an earlier,
unpublished version. This list matters only if you compare study data with new
runs. Compared with that version:

- The control-loop frequency is configurable. The default is still 100 Hz.
- The delay between fault and warning is a profile field,
  `fault_injection.steering.warn_delay_s`. It was a fixed value in the study
  software. All study profiles set it to 0.5 s.
- The two profiles of a scenario differ only in the warning fields. For this,
  other values were aligned in two files: `startup_grace_cycles` and
  `ramp_time_s` in `studies/Kubacki/warn/City_QuadOnRoad_GoLeft.json`, and
  `pulse_duration_s` of the seat vibration in
  `studies/Kubacki/no_warn/Expressway_TruckSwerve_Quad_GoLeft.json`.
- The warning image in the instrument cluster is available in two languages.
- Documentation, tools and folder layout are reorganized.

[Unreleased]: https://github.com/Steady123/dil-takeover-platform/compare/v1.1.0...HEAD
[1.1.0]: https://github.com/Steady123/dil-takeover-platform/compare/v1.0.0...v1.1.0
[1.0.0]: https://github.com/Steady123/dil-takeover-platform/releases/tag/v1.0.0
