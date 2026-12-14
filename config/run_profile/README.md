# config/run_profile

Run-time configuration for a steer-by-wire session.  
Full algorithm parameter reference: [`docs/algorithms.md`](../../docs/algorithms.md)  
Extension guide: [`docs/extending.md`](../../docs/extending.md)

## Who can change what?

> **Users only set fields on `RunProfile`.** All other `*Config` dataclasses are internal building blocks assembled by `application.app_builder.build()` and `SteeringOrchestrator` from the profile. They carry no defaults that could contradict `RunProfile`.

Consequences of this rule:

* The grouped profile JSON documented here is the **only** place an experimenter makes changes.
* `StateMachineConfig` is no longer part of this package: it is an internal bundle type defined alongside its sole consumer in [`domain/orchestration/state_machine.py`](../../domain/orchestration/state_machine.py) and is assembled exclusively by `SteeringOrchestrator` from `OrchestratorConfig` (target mode + post-init state) together with `ReEngageConfig` / `StateDwellConfig`.
* The button mapping (`button_action_map`) is a hardware constant and lives in [`config/hardware_config.py`](../hardware_config.py) → `HardwareConfig.ACTION_MAP`. `app_builder` passes it directly to `SteeringOrchestrator`; `OrchestratorConfig` intentionally does not contain this field.

## Hardware constants vs session profile

| Level | File | Contents | Changes |
|---|---|---|---|
| Hardware constants | `config/hardware_config.py` | Named setups, axes, buttons (incl. `ACTION_MAP`), torque limit | Rarely |
| Hardware constants | `config/carmaker_config.py` | TCP port, DVA quantities, low-pass filter | Rarely |
| Session profile | `config/run_profile/run_profile.py` | `RunProfile` – setup selector, algorithms + parameters | Per experiment |

## Modules

| File | Contents |
|---|---|
| `backends.py` | Enums: `WheelBackend`, `SimulatorBackend`, `SteeringModel`, `AutoControlStrategy`, `TakeoverStrategy`, `SteeringTargetMode`, `ManeuverType` |
| `algorithm_configs.py` | Parameter dataclasses for all algorithms |
| `hardware_setup_config.py` | `HardwareSetupConfig` – named hardware setup selector |
| `orchestration_configs.py` | `BlendingConfig`, `ReEngageConfig`, `ManualWriteConfig`, `StateDwellConfig`, `OrchestratorConfig`, `StartupCenteringConfig` |
| `safety_configs.py` | `WatchdogConfig` – thresholds for all 9 watchdog checks |
| `mock_sim_config.py` | `MockSimConfig` – maneuver parameters for hardware-free runs |
| `audio_cues_config.py` | `AudioCuesConfig` / `AudioCueSignalConfig` – optional runtime audio warning cues |
| `run_profile.py` | `RunProfile` – bundles all of the above configs |

> Note: `StateMachineConfig` is *internal* and lives in [`domain/orchestration/state_machine.py`](../../domain/orchestration/state_machine.py); it is intentionally not re-exported from `config.run_profile`.

## Profile JSON layout

`python main.py --dump-default-profile` prints a complete grouped template. The
abbreviated schematic below shows the layout with the most important selectors
first, followed by algorithm choices with their parameters:

```json
{
  "wheel": "MOCK",
  "simulator": "MOCK",
  "hardware": {
    "setup": "DRIVING_SIMULATOR_HM",
    "startup_centering": {}
  },
  "orchestrator": {},
  "algorithms": {
    "auto_control": {
      "strategy": "PID_CONTROLLER",
      "pid": {}
    },
    "takeover": {
      "strategy": "THRESHOLD",
      "threshold": {}
    },
    "steering_feel": {
      "model": "SCHEDULED_STEERING_FEEL",
      "scheduled": {}
    }
  },
  "transitions": {
    "blending": {},
    "re_engage": {},
    "dwell": {}
  },
  "manual_writes": {},
  "simulators": {
    "mock": {},
    "carmaker_adapter": {}
  },
  "fault_injection": {
    "steering": {}
  },
  "audio_cues": {},
  "safety": {
    "watchdog": {}
  },
  "telemetry": {
    "file": "default.csv"
  }
}
```

Omitted fields keep their defaults. Use the dumped profile as the editable
template when tuning a study session.

## Loop frequency and cycle-based values

Set the target frequency in `config/system_config.py` via
`SystemConfig.LOOP_HZ`. Cycle counts in profile JSON remain expressed at a
100 Hz reference rate; the application scales them at runtime using
`ceil(reference_cycles * LOOP_HZ / 100)`. For example, 20 reference cycles
become 40 at 200 Hz, while the profile JSON itself remains unchanged.

The watchdog's `max_loop_dt_s` and `runaway_angle_rate_deg` are also defined
per cycle at the 100 Hz reference rate, so their effective values scale
inversely with frequency. `DT_PLAUSIBLE_MIN_FACTOR` and
`DT_PLAUSIBLE_MAX_FACTOR` are already relative to the target period and need
no adjustment. Other fields expressed in seconds (for example blend times,
filter time constants, and `max_sample_age_s`) retain their wall-clock
duration.
Each new run's `run_metadata.json` and telemetry rows record the selected
`target_loop_hz`. The loop-health plot uses the rate for the target period,
one-second windows, and scaled watchdog cycle budgets; legacy runs without
either value use the 100 Hz reference rate.

## Profile fields

| JSON path | Type | Default | Description |
|---|---|---|---|
| `wheel` | `WheelBackend` | `MOCK` | `SDL2` (real hardware) or `MOCK` |
| `simulator` | `SimulatorBackend` | `MOCK` | `CARMAKER` or `MOCK` |
| `hardware.setup` | `HardwareSetupConfig` | `DRIVING_SIMULATOR_HM` | Named setup from `config/hardware_config.py`; selects SDL2 wheel/pedal routing |
| `hardware.startup_centering` | `StartupCenteringConfig` | `StartupCenteringConfig()` | Slow wheel centering before `StartSim`, outside the state machine and the watchdog. Fields: `enabled` (default `true`), `target_deg` (deg, `0.0`), `tolerance_deg` (deg, `5.0`; a wheel already inside is not moved), `max_rate_deg_s` (deg/s, `10.0`), `max_torque` (FFB units, `4000.0`, about 12 % of 32767), `max_tracking_error_deg` (deg, `15.0`) and `max_tracking_error_s` (s, `2.0`) for the held/blocked abort (also triggered by torque at 90 % of `max_torque` on a motionless wheel for `max_tracking_error_s`), `settle_velocity_deg_s` (deg/s, `5.0`), `settle_time_s` (s, `0.3`), `settle_timeout_s` (s, `5.0`, extra time after the ramp). `python main.py --no-wheel-centering` disables it for one run and is recorded in `profile.json`. With `simulator = CARMAKER` it only runs when `auto_start` is `true` and `testrun_name` is set; otherwise the simulation may already run and the centering is skipped. `target_deg` must be finite and keep `target_deg +- tolerance_deg` inside the wheel range. Impossible values raise `ValueError`; `max_torque` above 25 % of `MAX_SAFE_TORQUE_COMMAND` or `max_rate_deg_s` above 30 deg/s only warn. |
| `orchestrator` | `OrchestratorConfig` | `OrchestratorConfig()` | Steering-target mode (`FULL_RANGE` / `NO_MOVEMENT` / `MINOR_MOVEMENT`), `target_angle_limit_deg`, and `post_init_state` |
| `algorithms.auto_control.strategy` | `AutoControlStrategy` | `PID_CONTROLLER` | Steering-angle controller for AUTOMATED mode |
| `algorithms.auto_control.pid` | `PIDConfig` | `PIDConfig()` | PID parameters |
| `algorithms.takeover.strategy` | `TakeoverStrategy` | `THRESHOLD` | Takeover detection algorithm |
| `algorithms.takeover.threshold` | `ThresholdDetectorConfig` | `ThresholdDetectorConfig()` | Takeover thresholds |
| `algorithms.steering_feel.model` | `SteeringModel` | `SCHEDULED_STEERING_FEEL` | Steering-feel model for MANUAL mode |
| `algorithms.steering_feel.scheduled` | `ScheduledSteeringFeelConfig` | `ScheduledSteeringFeelConfig()` | `ScheduledSteeringFeelModel` parameters |
| `transitions.blending` | `BlendingConfig` | `BlendingConfig()` | Torque and steering blend times and the setpoint ramps. `auto_entry_setpoint_max_rate_deg_s` (deg/s, default `30.0`, `0.0` disables) and `auto_entry_setpoint_min_ramp_time_s` (s, default `1.0`) shape the setpoint on every `INIT`/`IDLE` -> `AUTOMATED_DRIVING` entry from the wheel angle to the target; see `docs/state_machine.md`. The re-engage setpoint S-curve (`re_engage_setpoint_ramp_time_s`, default 1.2 s) has a rate cap (`re_engage_setpoint_max_slew_deg_s`, default 60 deg/s, `0.0` = no cap) that applies to both ramps |
| `transitions.re_engage` | `ReEngageConfig` | `ReEngageConfig()` | Re-engage validation, grace period and release check (`release_check_cycles`, default 20 reference cycles, FULL_RANGE only, `0` = disabled): the steering write is released at the end of `RE_ENGAGING` and a wheel too far from the real simulator target aborts with `ANGLE_TOO_LARGE`. See [`docs/state_machine.md`](../../docs/state_machine.md#release-check-end-of-re_engaging). |
| `transitions.dwell` | `StateDwellConfig` | `StateDwellConfig()` | Minimum dwell times for `DRIVER_OVERRIDE` and `MANUAL_DRIVING` |
| `manual_writes` | `ManualWriteConfig` | `ManualWriteConfig()` | Which steering and pedal DVA channels are forwarded in MANUAL mode |
| `simulators.mock` | `MockSimConfig` | `MockSimConfig()` | Manoeuvre type, amplitude and speed |
| `simulators.carmaker_adapter` | `CarMakerAdapterConfig` | `CarMakerAdapterConfig()` | CarMaker worker timing, stale-data thresholds, and **TestRun selection**. `testrun_name` (optional, default: `None`) specifies the TestRun to load (e.g., `"Maneuvers/LaneChange_100kmh"`). When set, the system loads this TestRun during connection setup and, when `auto_start=True`, starts it after Python-side readiness. When `None`, expects a simulation to already be running in CarMaker. `auto_start_delay_s` (default: `5.0`) waits after wheel/relay/display readiness before sending `StartSim`. |
| `fault_injection.steering` | `SteeringFaultInjectionConfig` | `SteeringFaultInjectionConfig()` | Disabled-by-default controlled steering fault. `mode=ANGLE_OFFSET` preserves the original behaviour: when enabled, `Car.Distance` must exceed `trigger_distance_m`; the target offset ramps over `ramp_time_s` from 0 to `target_delta_deg`, is clamped by `max_abs_delta_deg` (default and hard safety cap: 90°), is relative to the current CarMaker steering target, and stops permanently after leaving `AUTOMATED_DRIVING` when `once_per_run=True`. `warn_delay_s` (default `0.0`, non-negative) delays the cluster warning triangle and optional fault-warning audio after the trigger; it does not delay the injected fault or takeover handling. The warning can still appear after a takeover during the delay. Seat-relay vibration retains its separate `alert_delay_s`. `mode=DRIVER_OVERRIDE` uses the same distance/enable/once-per-run semantics but does not mutate steering targets; it emits a synthetic hard takeover reason (`FAULT_INJECTION_DRIVER_OVERRIDE`) so the state machine enters `DRIVER_OVERRIDE`. Example JSON: `"fault_injection": {"steering": {"enabled": true, "mode": "DRIVER_OVERRIDE", "trigger_distance_m": 50.0}}`. |
| `audio_cues` | `AudioCuesConfig` | `AudioCuesConfig()` | Optional profile-driven runtime audio cue seam, disabled by default via `audio_cues.enabled=false`. Supports bundled/default or profile-specified MP3 files, per-cue volume, cooldown and max playback duration (for example `audio_cues.fault_warning.max_duration_s`), indicator cadence period, and fallback/init-failure behaviour. |
| `safety.watchdog` | `WatchdogConfig` | `WatchdogConfig()` | Safety watchdog parameters (default: `enabled=True`); 9 check categories A/B/C/D |
| `telemetry.file` | `str` | `"default.csv"` | Telemetry output path. The default value `"default.csv"` acts as a marker: `RunManager` then creates a fresh run directory `runs/<YYYYmmdd_HHMMSS>__<wheel>_<sim>/` and populates it with `run_metadata.json`, `profile.json`, `telemetry.csv`, `events.csv`, and `app.log`. Telemetry/events are buffered in RAM and flushed to disk when a run segment is finalised and at orderly shutdown. Run segmentation is driven by state-machine boundaries: a segment closes when the system moves from a recorded driving state (`AUTOMATED_DRIVING`, `MANUAL_DRIVING`, `DRIVER_OVERRIDE`, `RE_ENGAGING`) back into `INIT` or `IDLE`; subsequent active frames belong to a new segment, and its run directory is only created when the buffered telemetry for that segment is flushed during rotation/finalisation or shutdown. This is backend-independent (`MOCK` and `CARMAKER`). A crash before a flush point can still lose buffered data for the current segment. `compute_kpis.py`, `plot_run.py`, `plot_general_view.py`, `plot_steering_control.py` and `plot_steering_feel.py` read this directory directly; when called without arguments the plot scripts automatically pick the most recent `runs/*/telemetry.csv`. Run artefacts are set to read-only after shutdown. An explicit path (e.g. `"runs/study42.csv"`) is used as-is; the directory is created if necessary but no run folder is created — the plot scripts accept this path as an argument. |

> Note on `orchestrator.target_mode`: This is the set-point clamping mode for the PID control loop (`FULL_RANGE` / `NO_MOVEMENT` / `MINOR_MOVEMENT`). **The PID remains active in every mode** – only the set-point is reshaped; force feedback is not disabled. Details: [`docs/algorithms.md` → SteeringTargetMode](../../docs/algorithms.md#steeringtargetmode).

> Note on `orchestrator.post_init_state`: Allowed values are `SystemState.AUTOMATED_DRIVING` (default) and `SystemState.MANUAL_DRIVING`. Other values are rejected by `StateMachine.__init__` with `ValueError`.

## Target Mode – Recommended Companion Configuration

When `orchestrator.target_mode` is set to a restricted mode (`NO_MOVEMENT` / `MINOR_MOVEMENT`), the following fields become especially important because the angle-based re-engage safety check is bypassed:

| Field | Recommended value (restricted modes) | Reason |
|---|---|---|
| `transitions.re_engage.grace_cycles` | ≥ 20 (= 200 ms @ 100 Hz) | The PID needs time to converge to the clamped set-point before the TAKEOVER channel becomes active. |
| `transitions.re_engage.validation_cycles` | ≥ 10 (= 100 ms @ 100 Hz) | Minimum hold time for a stable handover. |
| `algorithms.takeover.threshold.startup_grace_cycles` | ≥ 50 (= 500 ms @ 100 Hz) | Prevents spurious HARD take-over triggers immediately after entering `AUTOMATED_DRIVING`. |
| `algorithms.takeover.threshold.max_angle_error_deg` / `max_vel_error_deg_s` | set conservatively | `DYN_RESISTANCE` is the primary safety channel when `ANGLE_TOO_LARGE` is bypassed. |
| `algorithms.takeover.threshold.torque_hard_threshold` | optional > 0 | Enables the `TORQUE_OVERRIDE` channel as an additional subject-protection layer. |
| `transitions.blending.steering_auto_to_manual_blend_time_s` | 0.3 – 0.8 s | Smooths the transition from the clamped set-point to the driver position. |

The valid `(SystemState × SteeringTargetMode)` combination matrix is documented in [`docs/state_machine.md`](../../docs/state_machine.md#valid-state--mode-combinations).

## Steering fault injection

`fault_injection.steering` intentionally creates hazardous simulator behaviour for
controlled studies only. Keep it disabled outside supervised experiments. The
fault trigger uses CarMaker `Car.Distance` in metres, adds a smooth time-based
offset to the current effective steering target, and emits the same faulty
target through the steering DVA path while the system is in `AUTOMATED_DRIVING`.
