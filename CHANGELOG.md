# Changelog

All notable changes to this project are documented in this file. Versions
follow [Semantic Versioning](https://semver.org/).

## [1.0.0] - 2026-12-15

First public release. This is the state of the platform described in the
author's master's thesis "Entwicklung einer Driver-in-the-Loop-Forschungsplattform
zur Untersuchung von Fahrerübernahmen" (HM Hochschule München, 2026).

### Platform

- Steer-by-wire control loop at 100 Hz that couples a Fanatec or any
  SDL2-compatible wheel and pedals to IPG CarMaker (TCP/DVA via `pycarmaker`)
  or to fully mocked backends.
- Seven-state machine for automated driving, driver takeover, manual driving
  and re-engage, with blending between automated and manual steering.
- Automated steering through a PID angle controller with stability extensions;
  manual steering feel through a scheduled steering-feel model.
- Takeover detection, a safety watchdog with nine fault categories, an
  emergency-stop button, and a controlled steering-fault injector.
- Take-over warning through the instrument cluster (warning triangle, German
  and English), audio cues and seat-relay vibration.
- Browser instrument cluster over WebSocket, on the same PC or a Raspberry Pi.
- Configuration through JSON run profiles (`RunProfile`); RAM-buffered
  telemetry and event logs per run under `runs/`.
- KPI computation, plotters for every run aspect, and hardware diagnostics in
  `tools/`; hardware-free pytest suite.

### Participant study

- `studies/Kubacki/` holds the run profiles (warning and control condition)
  and CarMaker TestRuns of the four study scenarios.
- The study sessions in July 2026 ran on an earlier internal revision. Changes
  made after the sessions and contained in this release:
  - configurable control-loop frequency (`SystemConfig.LOOP_HZ`, default
    unchanged at 100 Hz); cycle-count profile fields are 100 Hz reference
    counts that are scaled at build time,
  - `fault_injection.steering.warn_delay_s` to delay the warning after the
    fault trigger; the delay was fixed in the study software and is now a
    profile field that all study profiles carry (`0.5` s),
  - in two study profiles, values that differed from the paired profile were
    aligned so that each warning and control profile differ only in the
    warning fields: `startup_grace_cycles` and `ramp_time_s` in
    `warn/City_QuadOnRoad_GoLeft.json`, and the seat-relay `pulse_duration_s`
    in `no_warn/Expressway_TruckSwerve_Quad_GoLeft.json`,
  - localized take-over warning image in the instrument cluster,
  - reorganized documentation, tools and repository layout.
