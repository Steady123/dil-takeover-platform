# Safety Reference

This document assembles the full safety contract of the steer-by-wire system in one place.
The same information is distributed across `docs/algorithms.md` (takeover detector),
`docs/state_machine.md` (FAULT state), `config/run_profile/safety_configs.py` (watchdog
thresholds) and `application/profile_validation.py` (`validate_profile`). Reading this document
once replaces having to cross-reference all four.

## Controlled steering fault injection

The optional `fault_injection.steering` profile group deliberately injects an
incorrect steering target for controlled simulator studies. It is disabled by
default, uses `Car.Distance` as the trigger signal, clamps the relative steering
offset to at most 90°, and stops permanently after automated driving is left.
Enable it only in supervised experiments with participant and hardware safety
procedures in place.

### Warning triangle overlay

When `warning_triangle_enabled` is `true`, the cluster UI replaces the centre
scene canvas with a large warning triangle as soon as the steering fault
activates. The triangle remains visible for at most
`warning_triangle_max_duration_s` (default 5 s) and dismisses earlier if a
driver override caused by the fault is detected. Afterwards the normal scene
canvas is restored automatically.

| Parameter | Type | Default | Description |
|---|---|---|---|
| `warning_triangle_enabled` | bool | `false` | Show the warning triangle on fault activation |
| `warning_triangle_max_duration_s` | float | `5.0` | Maximum duration in seconds the triangle is displayed |

### Audio cues (indicator + fault warning)

The optional `audio_cues` profile group provides MP3 playback cues that are
driven by runtime signal edges/cadence and executed asynchronously (off the
control thread) via `pygame.mixer`.

Audio is profile-driven and disabled by default. Set
`audio_cues.enabled=true` in the selected profile to activate it.

Runtime trigger behavior:

- **Indicator cue (`audio_cues.indicator`)**
  - Triggered immediately on indicator **OFF → ON** transition
    (`sim_indicator_left` or `sim_indicator_right`).
  - While the indicator remains on, playback is attempted every
    `audio_cues.indicator_period_s` (default `0.5` s).
  - Attempts are additionally gated by `audio_cues.indicator.cooldown_s`
    (default `0.51` s); with both defaults, successful retriggers occur about
    every `1.0` s because the first cadence attempt is still in cooldown.
- **Fault-warning cue (`audio_cues.fault_warning`)**
  - Triggered once on steering fault **inactive → active** rising edge.
  - Retriggering requires fault to go inactive first, and is gated by
    `audio_cues.fault_warning.cooldown_s` (default `0.5` s).

Asset and playback behavior:

- Cues use per-signal `file_path` when provided.
- If `file_path` is empty, bundled defaults are used:
  - indicator: `infrastructure/audio/indicator_tick.mp3`
  - fault warning: `infrastructure/audio/fault_warning.mp3`
- Effective playback volume is
  `clamp(audio_cues.master_volume * signal.volume, 0.0, 1.0)`.
- `signal.max_duration_s` limits per-play duration when set (`> 0`).

Failure behavior:

- If backend init or preload fails and `audio_cues.continue_on_init_failure=true`
  (default), audio cues are disabled and startup continues.
- If `continue_on_init_failure=false`, init/preload failures abort startup.

| Parameter | Type | Default | Description |
|---|---|---|---|
| `audio_cues.enabled` | bool | `false` | Enable runtime audio cue integration |
| `audio_cues.continue_on_init_failure` | bool | `true` | Continue startup and disable audio if backend init/preload fails |
| `audio_cues.sample_rate_hz` | int | `48000` | Playback sample rate passed to backend creation |
| `audio_cues.master_volume` | float | `1.0` | Global multiplier applied to per-cue volume |
| `audio_cues.indicator_period_s` | float | `0.5` | Indicator retrigger cadence while indicators stay active |
| `audio_cues.indicator.*` | `AudioCueSignalConfig` | bundled indicator MP3 | Indicator cue: `enabled`, `volume`, `cooldown_s`, `max_duration_s`, `file_path` |
| `audio_cues.fault_warning.*` | `AudioCueSignalConfig` | bundled fault-warning MP3 | Fault-warning cue: `enabled`, `volume`, `cooldown_s`, `max_duration_s`, `file_path` |

Profile-schema reference:
[`config/run_profile/README.md`](../config/run_profile/README.md).

---

## Safety architecture overview

Three independent safety layers are active in every configured control cycle:

```
1. ThresholdTakeoverModel   – detects driver intervention → DRIVER_OVERRIDE
                              (within hard_enter_cycles, default 30 ms)
2. SafetyWatchdog           – detects system faults      → FAULT
                              (within category-specific counter limits)
3. EMERGENCY_STOP button    – immediate FAULT in any state (no counter)
```

Layer 1 fires first for driver-intervention events; layer 2 is the fallback for system
faults that layer 1 does not detect. The two must be tuned so that layer 1 always latches
before layer 2 escalates — see the [Invariant](#invariant-takeover-before-watchdog) section.

Cycle counts in `RunProfile` are stored at the 100 Hz reference rate and are scaled
at runtime with the configured `SystemConfig.LOOP_HZ`. The per-cycle thresholds
`max_loop_dt_s` and `runaway_angle_rate_deg` are scaled inversely. Absolute
wall-clock limits such as `max_sample_age_s` are not scaled.

---

## Startup centering (outside the control loop)

`application/startup_centering.py` drives the wheel once, before `StartSim`
and before the state machine and the watchdog run. It is the only actuator
path outside the control loop, so it carries its own guards
(`domain/orchestration/wheel_centering.py`, parameters in
`hardware.startup_centering`):

- **Torque clamp:** `max_torque` (default 4000 FFB units, about 12 % of 32767);
  `FFBManager` still applies `MAX_SAFE_TORQUE_COMMAND` on top.
- **Rate limit:** the setpoint follows a smoothstep with peak velocity
  `max_rate_deg_s` (default 10 deg/s).
- **Held or blocked wheel:** setpoint-to-wheel error above
  `max_tracking_error_deg`, or torque at 90 % of `max_torque` or more while the
  wheel stands still (below `settle_velocity_deg_s`), each for
  `max_tracking_error_s`, aborts (`ABORTED_BLOCKED`); startup continues. A hand
  that holds the wheel is therefore pushed at the clamp for at most
  `max_tracking_error_s` (default 2 s).
- **Timeout:** no settle within `settle_timeout_s` after the ramp aborts
  (`ABORTED_TIMEOUT`); startup continues.
- **Emergency-stop button:** aborts at once (`ABORTED_EMERGENCY_STOP`) and ends
  the startup without starting the simulation, like `FAULT`.
- **Ctrl+C or a hardware error:** aborts at once and ends the startup.
- **Unread sensor:** if the SDL2 steering axis has not reported a value other
  than 0, the routine does not move the wheel (`SKIPPED_UNCONFIRMED_SENSOR`).
- **Simulation started outside the platform:** with CarMaker and
  `auto_start = false` or no `testrun_name`, the simulation may already run,
  so the routine is skipped and the control loop starts without delay.

Every exit path sends zero torque as the last command. Ctrl+C at the end of a
run never centres the wheel. After a blocked or timed-out centering, the
auto-entry ramp (`transitions.blending.auto_entry_setpoint_max_rate_deg_s`)
still moves the setpoint smoothly from the wheel angle to the target on entry
into `AUTOMATED_DRIVING`.

---

## Watchdog categories

The `SafetyWatchdog` runs once per cycle, **after** Think (after `router.step()`), so
that takeover flags are visible when C1 and C2 checks are evaluated.
Checks are evaluated in the order shown; a fault in any check returns immediately,
skipping all subsequent checks.

| Order | Category | Fault | Active states | Trigger | Config parameter(s) |
|---|---|---|---|---|---|
| 1 | D – Sensor integrity | `SENSOR_INVALID` | Always | Non-finite (NaN/Inf) on torque, wheel angle or wheel velocity — **immediate** | – |
| 2 | A – System health | `LOOP_OVERRUN` | Always | Raw measured cycle time `dt_raw > max_loop_dt_s` for `loop_overrun_max_cycles` consecutive cycles | `max_loop_dt_s`, `loop_overrun_max_cycles` |
| 3 | A – System health | `STALE_SIMULATOR` | AUTO, RE_ENGAGING | `update_seq` unchanged for `stale_sim_max_cycles` cycles; or `sample_age_s > max_sample_age_s` when `max_sample_age_s > 0` | `stale_sim_max_cycles`, `max_sample_age_s` |
| 4 | B – Torque safety | `TORQUE_EXCEEDED` | Always | `\|torque\| > MAX_SAFE_TORQUE_COMMAND` — **immediate** | `HardwareConfig.MAX_SAFE_TORQUE_COMMAND` |
| 5 | B – Torque safety | `TORQUE_AT_ENDSTOP` | Always | Wheel near end stop and torque pushes into it for `endstop_max_cycles` cycles | `endstop_buffer_deg`, `endstop_max_cycles` |
| 6 | B – Torque safety | `TORQUE_VS_STALL` | AUTO, RE_ENGAGING | `\|torque\| > stall_torque_threshold` and `\|velocity\| < stall_velocity_threshold` for `stall_max_cycles` cycles. **Not** suppressed during driver intervention (pinch risk exists regardless). | `stall_torque_threshold`, `stall_velocity_threshold`, `stall_max_cycles` |
| 7 | C – Plausibility | `TORQUE_DIRECTION_MISMATCH` | AUTO, RE_ENGAGING | Torque and velocity in opposite directions for `mismatch_max_cycles` cycles. **Suppressed** when `takeover_detected` or `SOFT_ACCEL` active (PID opposing driver is correct closed-loop behaviour). | `mismatch_torque_threshold`, `mismatch_velocity_threshold`, `mismatch_max_cycles` |
| 8 | C – Plausibility | `RUNAWAY_ANGLE` | AUTO, RE_ENGAGING | Observed wheel-angle drift rate against torque exceeds the configured threshold for `runaway_max_cycles` equivalent cycles. Identical readings between angle changes do not immediately reset the budget; a gap longer than twice the last observed change interval does. **Suppressed** during driver intervention. | `runaway_angle_rate_deg`, `runaway_max_cycles` |
| 9 | C – Plausibility | `STUCK_IN_FAULT` | FAULT only | FAULT persists for `stuck_fault_max_cycles` cycles → `safety_request_shutdown = True` | `stuck_fault_max_cycles`, `auto_shutdown_enabled` |

**Reference `WatchdogConfig` values** (100 Hz reference, 1 cycle = 10 ms):

| Parameter | Default | Effective latency |
|---|---|---|
| `max_loop_dt_s` | 0.020 | 20 ms at reference rate; scales with period |
| `loop_overrun_max_cycles` | 5 | 50 ms at reference rate |
| `stale_sim_max_cycles` | 50 | 500 ms at reference rate |
| `max_sample_age_s` | 0.0 | disabled |
| `endstop_buffer_deg` | 30.0 deg | – |
| `endstop_max_cycles` | 20 | 200 ms at reference rate |
| `stall_torque_threshold` | 25000.0 | – |
| `stall_velocity_threshold` | 5.0 deg/s | – |
| `stall_max_cycles` | 50 | 500 ms at reference rate |
| `mismatch_torque_threshold` | 25000.0 | – |
| `mismatch_velocity_threshold` | 50.0 deg/s | – |
| `mismatch_max_cycles` | 50 | 500 ms at reference rate |
| `runaway_angle_rate_deg` | 1.5 deg/cycle at reference rate | – |
| `runaway_max_cycles` | 20 | 200 ms at reference rate |
| `stuck_fault_max_cycles` | 500 | 5 s at reference rate |

---

## Invariant: takeover before watchdog

For a real driver-intervention event the takeover detector **must** latch
`takeover_detected = True` before the watchdog escalates to FAULT. Two warnings in
`validate_profile()` cover three safety concepts at profile build time (emitted as `UserWarning`):

### C1 (Torque Direction Mismatch) — takeover channel must latch first

`validate_profile()` warns about a C1 race when both conditions hold:

- `ThresholdDetectorConfig.max_vel_error_deg_s > WatchdogConfig.mismatch_velocity_threshold`
- `ThresholdDetectorConfig.torque_hard_threshold == 0.0` (TORQUE_OVERRIDE disabled)

That combination can let C1 reach `mismatch_max_cycles` before any takeover channel
latches. With current defaults (`max_vel_error_deg_s = 50 deg/s`,
`mismatch_velocity_threshold = 50 deg/s`, `torque_hard_threshold = 20000.0`) the
warning condition is not met.

### C2 (Runaway Angle) — ABS_ANGLE must fire first

**Invariant formula:**
```
runaway_max_cycles > ceil(max_angle_error_abs_deg / runaway_angle_rate_deg) + hard_enter_cycles
```

With the 100 Hz reference defaults:
```
20 > ceil(10 / 1.5) + 10
20 > 7 + 10
20 > 17  ✓
```

ABS_ANGLE latches in at most 17 cycles; C2 fires only after 20. This leaves a
3-cycle (30 ms at the reference rate) safety margin. `validate_profile()` warns when
`runaway_max_cycles ≤ ceil(max_angle_error_abs_deg / runaway_angle_rate_deg) + hard_enter_cycles`.

### B3 (Torque vs. Stall) — TORQUE_OVERRIDE should fire first

B3 fires after `stall_max_cycles = 50` cycles (500 ms at the reference rate). With
`torque_hard_threshold = 20000.0` (default) the `TORQUE_OVERRIDE` channel latches
within `hard_enter_cycles = 10` cycles (100 ms at the reference rate) and routes to `DRIVER_OVERRIDE`.

If `torque_hard_threshold = 0.0` (channel disabled) and `max_vel_error_deg_s` is
also above `mismatch_velocity_threshold`, `validate_profile()` emits a combined
warning covering both the C1 race and the B3 gap.

---

## TORQUE_OVERRIDE channel

`ThresholdDetectorConfig.torque_hard_threshold` enables a conflict-torque estimate
as a fifth HARD takeover channel. The estimator
(`domain/algorithms/takeover_detection/torque_estimator.py`) computes a proxy
for the force the driver is applying based on the angle error, velocity error and
wheel acceleration:

```
torque_estimate ≈ angle_gain × angle_error + vel_gain × vel_error + accel_gain × accel
```

The estimate passes through a low-pass filter (`tau = 0.05 s`) and two deadbands
(`estimator_deadband_deg`, `estimator_deadband_vel_deg_s`) that suppress normal
PID residuals from firing the channel spuriously.

**Typical use cases:**

- **Static grip:** driver holds the wheel at the set-point angle (small angle error,
  zero velocity — DYN_RESISTANCE and ABS_ANGLE do not fire). The estimator sees the
  restoring torque and triggers TORQUE_OVERRIDE within ~30 ms.
- **Restricted modes (NO_MOVEMENT / MINOR_MOVEMENT):** the angle-based abort check is
  disabled during RE_ENGAGING; TORQUE_OVERRIDE and DYN_RESISTANCE become the primary
  subject-protection channels.

**Tuning notes:**

- Start with `torque_hard_threshold = 20000.0` (default, ~61% of the SDL2 maximum
  of 32767). Observe `to_torque_est` in the telemetry during normal automated runs
  to verify the channel does not fire spuriously from PID tracking residuals.
- Tighten the `estimator_deadband_deg` / `estimator_deadband_vel_deg_s` first before
  lowering `torque_hard_threshold`.
- Use `tools/plots/plot_takeover_detected.py` to inspect TORQUE_OVERRIDE episodes.

---

## `validate_profile()` checks

`application/profile_validation.validate_profile()` is called once at session start and
emits `UserWarning` for the following conditions. None of the checks raise — they are
informational only.

### Always-on checks (every mode)

| Check | Warning condition | Risk |
|---|---|---|
| C1 invariant | `max_vel_error_deg_s > mismatch_velocity_threshold` | Driver intervention reported as FAULT (C1) instead of DRIVER_OVERRIDE |
| B3 / TORQUE_OVERRIDE | `torque_hard_threshold == 0.0` | Static-grip scenario only caught by B3 after 500 ms, escalating to FAULT |
| B3 self-consistency | `stall_torque_threshold > MAX_SAFE_TORQUE_COMMAND` | B3 can never fire before B1 preempts it |
| C1 self-consistency | `mismatch_torque_threshold > MAX_SAFE_TORQUE_COMMAND` | C1 can never fire before B1 preempts it |
| B2 self-consistency | `endstop_buffer_deg ≥ MAX_WHEEL_ROTATION_DEG / 2` | B2 fires at every angle including centre |
| C2 self-consistency | `runaway_angle_rate_deg ≤ 0` | C2 fires every cycle |

### Restricted-mode checks (NO_MOVEMENT / MINOR_MOVEMENT only)

The cycle-count minima below are 100 Hz reference values and are scaled by the
application at runtime.

| Check | Recommended minimum | Risk |
|---|---|---|
| `re_engage.grace_cycles` | ≥ 20 (200 ms) | Take-over channels active before PID converges → spurious abort |
| `re_engage.validation_cycles` | ≥ 10 (100 ms) | Handover window too short for stable transfer |
| `takeover.startup_grace_cycles` | ≥ 50 (500 ms) | Spurious HARD takeover immediately after entering AUTOMATED_DRIVING |
| `dwell.min_override_dwell_cycles` | ≥ 20 (200 ms) | Mode flutter between DRIVER_OVERRIDE and MANUAL_DRIVING |
| `dwell.min_manual_dwell_cycles` | ≥ 20 (200 ms) | Rapid TOGGLE_AUTOPILOT press triggers immediate re-engage attempt |

The dwell defaults remain ``0`` for backwards-compatible unrestricted
profiles; the warnings above are restricted-mode recommendations only.

---

## Tuning checklist

Use this checklist when configuring a new `RunProfile` for a study that involves
takeover / re-engage maneuvers or that uses restricted `SteeringTargetMode`.

**Step 1 — Set takeover thresholds**

- [ ] `max_angle_error_abs_deg`: tighten relative to `runaway_angle_rate_deg × runaway_max_cycles` — verify the C2 invariant formula holds.
- [ ] `max_vel_error_deg_s`: keep below `mismatch_velocity_threshold` or document why the DYN_RESISTANCE channel is intentionally loose.
- [ ] `torque_hard_threshold > 0`: enable TORQUE_OVERRIDE for static-grip protection; verify `to_torque_est` in telemetry does not fire spuriously.
- [ ] `hard_enter_cycles` / `hard_exit_cycles`: adjust debounce for the desired reaction speed vs. noise tolerance. Default 3/10 (30 ms / 100 ms) is suitable for most studies.

**Step 2 — Set watchdog thresholds**

- [ ] `stall_torque_threshold ≤ MAX_SAFE_TORQUE_COMMAND`: verify B3 can fire before B1.
- [ ] `mismatch_torque_threshold ≤ MAX_SAFE_TORQUE_COMMAND`: verify C1 can fire before B1.
- [ ] `endstop_buffer_deg < MAX_WHEEL_ROTATION_DEG / 2`: verify B2 does not trigger at centre.
- [ ] `runaway_angle_rate_deg > 0`: verify C2 does not fire every cycle.

**Step 3 — Run profile validation**

- [ ] Build the session once: `from application.app_builder import build; build(profile)` — fix all `UserWarning` messages before running a study.

**Step 4 — Restricted mode (NO_MOVEMENT / MINOR_MOVEMENT only)**

- [ ] Set `re_engage.grace_cycles ≥ 20`, `re_engage.validation_cycles ≥ 10`.
- [ ] Set `takeover.startup_grace_cycles ≥ 50`.
- [ ] Set `dwell.min_override_dwell_cycles ≥ 20`, `dwell.min_manual_dwell_cycles ≥ 20`.
- [ ] Consider `blending.steering_auto_to_manual_blend_time_s ≥ 0.3 s`.

**Step 5 — Post-run verification**

- [ ] Open `tools/plots/plot_loop_health.py` to check for `LOOP_OVERRUN` or `STALE_SIMULATOR` events.
- [ ] Open `tools/plots/plot_takeover_detected.py` to inspect all takeover episodes for spurious TORQUE_OVERRIDE or ABS_ANGLE fires.
- [ ] Check `events.csv` for `safety_fault` rows (kind = `safety_fault`).

---

## Cross-references

| Topic | Document |
|---|---|
| Takeover detector parameters | [`docs/algorithms.md` → ThresholdTakeoverModel](algorithms.md#4-thresholdtakeovermodel) |
| State machine and FAULT state | [`docs/state_machine.md`](state_machine.md) |
| Valid State × Mode combinations | [`docs/state_machine.md` → Valid State × Mode Combinations](state_machine.md#valid-state--mode-combinations) |
| Re-engage flow detail | [`docs/state_machine.md` → Re-engage flow](state_machine.md#re-engage-flow) |
| `WatchdogConfig` fields | `config/run_profile/safety_configs.py` |
| `ThresholdDetectorConfig` fields | `config/run_profile/algorithm_configs.py` |
| Profile validation source | `application/profile_validation.validate_profile` |
