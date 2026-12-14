# Algorithm Reference

This document describes all swappable algorithms, their parameters and their behaviour.  
Source code: `domain/algorithms/`  
Configuration: `config/run_profile/algorithm_configs.py`

---

## Overview

All algorithms follow one of two abstract contracts from `domain/algorithms/base.py`:

| Base class | Method | Use |
|---|---|---|
| `BaseControlStrategy` | `calculate(context) → ControlCommand` | Steering-angle closed-loop control (Auto) and steering feel (Manual) |
| `BaseTakeoverDetector` | `evaluate(context) → None` | Detects driver intervention, writes to `context.flags` |

Both classes provide `reset_state()` – called by the `SteeringOrchestrator` whenever a strategy becomes active again after a pause (e.g. PID after re-engage, steering feel after a takeover). This prevents torque jumps caused by stale integrators.

### Mapping to system states

| State | Active strategy |
|---|---|
| `AUTOMATED_DRIVING` | `auto_control_strategy` (e.g. `PidAngleController`) |
| `RE_ENGAGING` | `auto_control_strategy` (PID tracks the setpoint angle) |
| `MANUAL_DRIVING` | `steering_feel_strategy` |
| `DRIVER_OVERRIDE` | `steering_feel_strategy` |
| `INIT`, `IDLE`, `FAULT` | none (torque = 0) |

---

## 1. PidAngleController

**File:** `domain/algorithms/steering_control/pid_angle_controller.py`  
**Configuration:** `PIDConfig` in `config/run_profile/algorithm_configs.py`  
**Activated by:** `AutoControlStrategy.PID_CONTROLLER`

### Core formula

```
error = target_angle - wheel.angle

u_raw = Kp·e + Ki·∫e·dt + Kd·de/dt + Kff·target_velocity + Kfriction
u     = rate_limiter(clamp(u_raw, ±max_output_torque))
```

All 8 extensions can be enabled individually via flags.

### Core parameters

| Parameter | Type | Default | Description |
|---|---|---|---|
| `Kp` | float | 1147.5 | Proportional gain |
| `Ki` | float | 1800.0 | Integral gain |
| `Kd` | float | 99.75 | Derivative gain |
| `max_output_torque` | float | 32000.0 | Output clamp [SDL2 units] |

### Extension 1 – Friction Feedforward

| Parameter | Default | Description |
|---|---|---|
| `friction_ff_enabled` | `False` | Enable / disable |
| `friction_ff_offset` | 200.0 | Constant offset torque |
| `friction_ff_deadzone_deg` | 1.0 | Dead zone: no FF when `|error| < deadzone` |
| `friction_ff_smooth_deg` | 0.5 | Width of the `tanh` transition between dead zone and full offset |

**When:** Helps with systems that have high static friction (stick-slip). Adds an offset torque in the direction of the error as soon as the error leaves the dead zone. The transition is smoothed by `friction_ff_offset · tanh((|error| − deadzone) / friction_ff_smooth_deg)` to avoid the discontinuous "kick" that the previous step-function variant produced when the error grazed the dead-zone edge. Usually disabled on modern servos with low friction.

### Extension 2 – Conditional Integration

| Parameter | Default | Description |
|---|---|---|
| `conditional_integration_enabled` | `True` | Enable / disable |
| `integration_zone_deg` | 2.0 | Only integrate when `|error| <` value |
| `integration_max_velocity_deg_s` | 50.0 | Only integrate when `|velocity| <` value |

**When:** Prevents integrator windup at large errors (e.g. the first settling phase after a re-engage). The integrator is only active when the system is close to the setpoint and moving slowly.

### Extension 3 – Torque Rate Limiter

| Parameter | Default | Description |
|---|---|---|
| `rate_limit_enabled` | `False` | Enable / disable |
| `max_torque_rate_per_s` | 250000.0 | Maximum rate of change per second |

**When:** Limits the torque gradient during abrupt transitions. Often unnecessary when the `TorqueBlender` is active, since the blender already smooths transitions.

### Extension 4 – Integral Reset (Zero-Cross)

| Parameter | Default | Description |
|---|---|---|
| `zero_cross_reset_enabled` | `True` | Enable / disable |

**When:** Resets the integrator to 0 whenever the error changes sign. Prevents overshoot after setpoint jumps (e.g. lane changes). Enabled almost always.

### Extension 5 – Velocity Feedforward

| Parameter | Default | Description |
|---|---|---|
| `vel_ff_enabled` | `True` | Enable / disable |
| `Kff` | 30.0 | Gain on `target_velocity` (deg/s) |

**When:** Compensates for the lag introduced by PI control behavior when the setpoint is moving. Improves the phase response during sinusoidal steering maneuvers (lane changes). Enabled almost always.

### Extension 6 – Derivative-on-Measurement

| Parameter | Default | Description |
|---|---|---|
| `derivative_on_measurement` | `False` | `True` = derive D-term from `wheel.velocity` instead of `d(error)/dt` |

**What:** Computes the D-term from the measured wheel velocity instead of from the change in error:  
- `False` (default): `D = Kd · (target_velocity - wheel.velocity)` – reacts to setpoint jumps  
- `True` (DoM): `D = -Kd · wheel.velocity` – reacts only to wheel motion, no derivative kicks

**When:** Recommended (`True`) when the setpoint angle contains step changes (step mode in the mock). Often makes no difference for continuous maneuvers. Note: DoM requires re-tuned Kp/Kd values (multipliers shown in the comments of `PIDConfig`).

### Extension 7 – Back-Calculation Anti-Windup

| Parameter | Default | Description |
|---|---|---|
| `back_calc_enabled` | `True` | Enable / disable |
| `Kb` | 0.5 | Feedback gain (0.0–1.0) |

**What:** Corrects the integrator when the output saturates: `Δintegral += Kb · (u_clamped - u_raw) / Ki · dt`. Prevents windup without hard-clipping the integrator. Better than simple integral clipping (no jump when leaving saturation). Enabled almost always.

### Extension 8 – D-Term Low-Velocity Fade

| Parameter | Default | Description |
|---|---|---|
| `d_fade_enabled` | `True` | Enable / disable |
| `d_fade_velocity_deg_s` | 10.0 | Velocity at which D reaches ~76% of its strength |
| `d_fade_error_deg` | 1.5 | Error angle at which D remains active via the error channel |

**What:** Scales the D-term with `tanh(|velocity|/fade_velocity)`. At very low wheel velocities (encoder quantisation noise), the D-term is faded out. Suppresses micro-vibrations at standstill.

**When:** Recommended for encoders with low resolution or for very small errors. Disable if the D-term feels sluggish during slow motion.

### SteeringTargetMode

`OrchestratorConfig.target_mode` (i.e. `profile.orchestrator.target_mode`) selects how the simulator's raw `target_angle` is reshaped into the `effective_target_*` set-point that PID, take-over detector and state machine consume. **The PID stays fully active in every mode** – none of the modes disables force feedback or turns the wheel into a free-wheel.

| Mode | `effective_target_angle` | Closed-loop behaviour | Driver experience | Typical experiment |
|---|---|---|---|---|
| `FULL_RANGE` | `target_angle` (raw, unchanged) | PID tracks the simulator angle in full range. | Wheel follows the car's steering 1:1. | Baseline / realistic autopilot. |
| `NO_MOVEMENT` | `0.0` (constant) | PID actively holds 0°; full restoring torque against any deviation. | Wheel feels firmly "centred"; pushing it away from 0° produces a strong counter-force. **Not** a free-wheel. | Straight-driving baseline; vigilance studies where the wheel must not move. |
| `MINOR_MOVEMENT` | Smooth tanh limiter | PID tracks a smoothly saturated setpoint. `effective_target_velocity` is multiplied by the derivative of the angle limiter, so D/Kff terms fade near saturation. | Wheel can move within the limit window; large raw targets approach the configured limit smoothly instead of hitting a hard step. | Limited-authority co-driving (e.g. ±60°). |

For `MINOR_MOVEMENT`, the angle mapping is
`target_angle_limit_deg * tanh(target_angle / target_angle_limit_deg)`.
The velocity mapping is
`target_velocity * (1 - tanh(target_angle / target_angle_limit_deg)^2)`.

> **Note – NO_MOVEMENT ≠ Free-Wheel.** The PID generates the same closed-loop torque as in `FULL_RANGE`, only the set-point differs. Subjects perceive a stiff, centred wheel, not an unpowered one.

> **Re-engage caveat (restricted modes):** `NO_MOVEMENT` and `MINOR_MOVEMENT` bypass the angle-based re-engage entry/abort checks (`ANGLE_TOO_LARGE`). After the grace period, the take-over channels (`DYN_RESISTANCE`, `BRAKE_PEDAL`, `FULL_THROTTLE`, optional `TORQUE_OVERRIDE`) are the only safety gates. See `docs/state_machine.md`.

> **Blending caveat (restricted modes):** The `SteeringBlender` starts the AUTO→MANUAL interpolation at `sim.effective_target_angle`, i.e. the angle the PID was actually regulating to (0° in `NO_MOVEMENT`, the smoothly limited value in `MINOR_MOVEMENT`). This avoids a subjective steering jolt when raw and effective angle differ widely.

---

## 2. ScheduledSteeringFeelModel

**File:** `domain/algorithms/steering_feel/scheduled_steering_feel_model.py`  
**Configuration:** `ScheduledSteeringFeelConfig`  
**Activated by:** `SteeringModel.SCHEDULED_STEERING_FEEL`

Computes `constant_force` from four components, all running in software on the CPU.

### Computation formula

```
speed_factor = linear_ramp(vehicle_speed, standstill_speed_kmh..full_force_speed_kmh)
kp = lerp(spring_stiffness_low, spring_stiffness_high, speed_factor)
kd = lerp(damper_low, damper_high, speed_factor)

angle_soft = angle_softsat_deg · tanh(wheel_angle / angle_softsat_deg)
centering   = -kp · angle_soft
damping     = -kd · wheel_velocity
friction    = -(coulomb + (static-coulomb) · exp(-(|v|/vs)²)) · tanh(v / smooth)
lateral     = -lateral_ff_gain · vehicle_ay · speed_factor · blend(angle)

total = clamp(centering + damping + friction + lateral, ±total_max_force)
output = slew_limiter(total, final_slew_rate, dt)
```

### Parameters

| Parameter | Default | Description |
|---|---|---|
| `spring_stiffness_low` | 264.0 | Centring stiffness at standstill |
| `spring_stiffness_high` | 448.0 | Centring stiffness at full speed |
| `angle_softsat_deg` | 8.0 | Soft saturation: prevents hard end-stop force |
| `damper_low` | 15.0 | Damping coefficient at standstill |
| `damper_high` | 25.0 | Damping coefficient at full speed |
| `friction_static` | 1250.0 | Static friction (Stribeck model) |
| `friction_coulomb` | 730.0 | Coulomb friction (Stribeck plateau) |
| `friction_vs_deg_s` | 18.0 | Stribeck velocity (transition region) |
| `friction_smooth_deg_s` | 10.0 | Zero-region smoothness of the friction function |
| `standstill_speed_kmh` | 5.0 | Below this: `standstill_factor` is active |
| `full_force_speed_kmh` | 140.0 | Above this: full force |
| `standstill_factor` | 0.2 | Force scaling at standstill (0.0–1.0) |
| `min_wheel_velocity_deg_s` | 20.0 | Standstill gate: below this wheel velocity → torque = 0 |
| `lateral_ff_enabled` | `True` | Lateral-force feedback on/off |
| `lateral_ff_gain` | 1350.0 | Gain for `vehicle_ay` |
| `lateral_ff_max_force` | 8000.0 | Clamp for the lateral-force component |
| `total_max_force` | 30000.0 | Total output clamp |
| `final_slew_rate` | 120000.0 | Maximum rate of change per second |

---

## 3. ThresholdTakeoverModel

**File:** `domain/algorithms/takeover_detection/threshold_takeover_model.py`  
**Configuration:** `ThresholdDetectorConfig`  
**Activated by:** `TakeoverStrategy.THRESHOLD`

Detects driver interventions from the steering-angle error and the pedal values. Writes the result into `context.flags` (no return value).

### Takeover levels

| Level | Trigger | Effect |
|---|---|---|
| `NONE` | No intervention | Normal operation, no state transition |
| `SOFT_ACCEL` | `soft_accel_threshold < pedal < hard_accel_threshold` | No state transition; `sim_accel_override` set proportional to the pedal |
| `HARD` | Full throttle, brake or steering resistance | State transition → `DRIVER_OVERRIDE` |

### Priority of the HARD triggers (first matching condition wins)

1. `|angle_error| > max_angle_error_abs_deg` → `ABS_ANGLE`
2. `|angle_error| > max_angle_error_deg` **and** `|vel_error| > max_vel_error_deg_s` → `DYN_RESISTANCE`
3. `brake > brake_takeover_threshold` → `BRAKE_PEDAL`
4. `accelerator ≥ hard_accel_threshold` → `FULL_THROTTLE`
5. `|torque_estimate| > torque_hard_threshold` (when `torque_hard_threshold > 0`) → `TORQUE_OVERRIDE`

### Parameters

| Parameter | Default | Description |
|---|---|---|
| `max_angle_error_deg` | 5.0 | Combined threshold (with velocity condition) for `DYN_RESISTANCE` |
| `max_angle_error_abs_deg` | 10.0 | Absolute angle threshold (standalone) for `ABS_ANGLE` |
| `abs_angle_release_deg` | 8.0 | Hysteresis on the `ABS_ANGLE` channel: once latched, the channel only releases when `|angle_error|` drops below this value. `0.0` disables the hysteresis (legacy single-threshold behaviour). |
| `max_vel_error_deg_s` | 50.0 | Velocity condition for `DYN_RESISTANCE` |
| `soft_accel_threshold` | 0.05 | Lower bound for soft accel (5% throttle) |
| `hard_accel_threshold` | 0.95 | Lower bound for hard takeover (95% throttle) |
| `brake_takeover_threshold` | 0.10 | Brake-pedal step for hard takeover |
| `startup_grace_cycles` | 100 | Cycles after entering AUTOMATED with no takeover detection |
| `hard_enter_cycles` | 10 (100 ms) | Consecutive HARD cycles required before the latch engages |
| `hard_exit_cycles` | 20 (200 ms) | Consecutive non-HARD cycles required before the latch releases |
| `soft_enter_cycles` | 5 (50 ms) | Same for the SOFT_ACCEL channel enter |
| `soft_exit_cycles` | 10 (100 ms) | Same for the SOFT_ACCEL channel exit |
| `torque_hard_threshold` | 20000.0 | `TORQUE_OVERRIDE` HARD channel: fires when `\|torque_estimate\| > threshold`; `0.0` disables the channel |

Cycle-count values above are 100 Hz reference counts. The application scales
them at runtime to preserve their wall-clock durations at the selected loop
frequency; the values saved in profile JSON are not rewritten.

> **Note on `ThresholdTakeoverModel` vs `ThresholdDetectorConfig` defaults:** The `ThresholdTakeoverModel` dataclass has lower constructor defaults (`max_angle_error_abs_deg=10.0`, `max_vel_error_deg_s=150.0`, `torque_hard_threshold=0.0`). When the model is built through a `RunProfile`, the **`ThresholdDetectorConfig`** values in the table above are used. The lower class-level defaults exist for direct unit-test instantiation without a `RunProfile`.

### Grace period

The detector ignores the first `startup_grace_cycles` cycles after entering `AUTOMATED_DRIVING`. Prevents false triggers right after re-engage while the PID is still building up torque.

### Interaction with the safety watchdog (C1, C2, B3)

The watchdog is a **backup** safety net; the takeover detector must always react first so that driver intervention is reported as `DRIVER_OVERRIDE` rather than escalated to `FAULT`. Three specific interactions matter:

**C1 – Torque Direction Mismatch (suppressed during intervention):** C1 fires when torque and wheel velocity are in opposite directions for `mismatch_max_cycles` consecutive cycles. While the driver is actively fighting the PID this is the *expected* closed-loop behaviour, so C1 is skipped when `takeover_detected = True` or `takeover_level = SOFT_ACCEL`. `validate_profile()` warns about a C1 race only when `max_vel_error_deg_s > mismatch_velocity_threshold` **and** `torque_hard_threshold == 0.0`. With the defaults (`max_vel_error_deg_s = 50 deg/s`, `mismatch_velocity_threshold = 50 deg/s`, `torque_hard_threshold = 20000.0`) that warning condition is not met.

**C2 – Runaway Angle (suppressed during intervention):** C2 fires when the observed wheel-angle drift rate against the torque direction exceeds its threshold for `runaway_max_cycles` equivalent cycles. Elapsed time between angle changes is accounted for, so identical readings from a slower source do not reset the budget on every faster control-loop poll; a gap longer than twice the last observed change interval resets it. Like C1, C2 is skipped during driver intervention. The invariant is: `ABS_ANGLE` latches before C2 fires. With 100 Hz reference defaults (`max_angle_error_abs_deg = 10 deg`, `runaway_angle_rate_deg = 1.5 deg/cycle`, `runaway_max_cycles = 20`, `hard_enter_cycles = 10`): ABS_ANGLE latches in at most `ceil(10/1.5) + 10 = 17` cycles, within the C2 budget of 20 cycles. Runtime cycle counts and per-cycle angle thresholds scale with the selected rate.

**B3 – Torque vs. Stall (static-grip race):** B3 fires after `stall_max_cycles = 50` cycles (500 ms) when high torque is applied but the wheel does not move — it is **not** suppressed during intervention because a held wheel under high torque is a genuine pinch risk. With `torque_hard_threshold > 0` the `TORQUE_OVERRIDE` channel catches this scenario first (within `hard_enter_cycles = 10` cycles, 100 ms) and routes it to `DRIVER_OVERRIDE` rather than FAULT. With the default `torque_hard_threshold = 20000.0` the channel is armed. Setting it to `0.0` disables the channel and leaves B3 as the only protection, with its 500 ms latency escalating straight to FAULT.
