# Algorithm Reference

Formulas and parameters of the interchangeable algorithms.

- Code: `domain/algorithms/`
- Defaults: `config/run_profile/algorithm_configs.py`. If you change one there, update the
  table here.
- Adding an algorithm: [`extending.md`](extending.md)

## Overview

| Algorithm | Config dataclass | JSON path | Active in |
|---|---|---|---|
| `PidAngleController` | `PIDConfig` | `algorithms.auto_control.pid` | `AUTOMATED_DRIVING`, `RE_ENGAGING` |
| `ScheduledSteeringFeelModel` | `ScheduledSteeringFeelConfig` | `algorithms.steering_feel.scheduled` | `MANUAL_DRIVING`, `DRIVER_OVERRIDE` |
| `ThresholdTakeoverModel` | `ThresholdDetectorConfig` | `algorithms.takeover.threshold` | `AUTOMATED_DRIVING`, `RE_ENGAGING` |

In `INIT`, `IDLE` and `FAULT` no strategy runs and the requested torque is 0.

The abstract base classes are in `domain/algorithms/base.py`:

| Base class | Method | Result |
|---|---|---|
| `BaseControlStrategy` | `calculate(context)` | returns a `ControlCommand` with the torque |
| `BaseTakeoverDetector` | `evaluate(context)` | writes the takeover fields in `context.flags` |

Both have `reset_state()`. The orchestrator resets a control strategy each time the
system enters its group of states from outside, also after `INIT` and `IDLE`, so that old
integrator values do not cause a torque jump. The takeover detector resets itself outside
the automated states.

Units: angles in deg, angular speed in deg/s, vehicle speed in km/h, lateral acceleration
in m/s^2. Torques are SDL2 force units (integer range of the force-feedback interface,
at most 32767), not Nm. Cycle counts refer to 100 Hz and are scaled at runtime.

---

## 1. PidAngleController

Turns the wheel to the effective target angle.

```
e      = effective_target_angle - wheel.angle
e_vel  = effective_target_velocity - wheel.velocity

raw    = Kp*e + Ki*integral(e) + Kd*e_vel*d_fade + Kff*effective_target_velocity + friction_ff
torque = rate_limit(clamp(raw, +/-max_output_torque))
```

The effective target is the simulator target after target mode, start or re-engage ramp
and fault injection.

| Parameter | Default | Meaning |
|---|---|---|
| `Kp` | 1147.5 | Proportional gain |
| `Ki` | 1800.0 | Integral gain |
| `Kd` | 65.0 | Derivative gain |
| `max_output_torque` | 32000.0 | Output limit |

### Extensions

Eight extensions can be switched on and off individually.

| Extension | Parameters (default) | What it does |
|---|---|---|
| Velocity feedforward | `vel_ff_enabled` (True), `Kff` (30.0) | Adds torque in proportion to the target velocity, so the wheel lags less behind a moving target |
| Conditional integration | `conditional_integration_enabled` (True), `integration_zone_deg` (2.0), `integration_max_velocity_deg_s` (50.0) | Integrates only close to the target and at low wheel velocity. Prevents a large integrator value while the wheel is still far away |
| Zero-cross reset | `zero_cross_reset_enabled` (True) | Clears the integrator when the error changes its sign. Reduces overshoot |
| Back-calculation anti-windup | `back_calc_enabled` (True), `Kb` (0.5) | While the output is limited, changes the integrator by `Kb * (limited - raw) / Ki * dt`. If switched off, the integral term is clamped instead |
| D-term fade | `d_fade_enabled` (True), `d_fade_velocity_deg_s` (10.0), `d_fade_error_deg` (1.5) | Reduces the D term when the wheel is slow **and** close to the target. Suppresses vibration from quantisation noise |
| Friction feedforward | `friction_ff_enabled` (False), `friction_ff_offset` (200.0), `friction_ff_deadzone_deg` (1.0), `friction_ff_smooth_deg` (0.5) | Adds an offset towards the target outside the dead zone, to overcome static friction |
| Torque rate limiter | `rate_limit_enabled` (False), `max_torque_rate_per_s` (250000.0) | Limits how fast the torque changes |
| Derivative on measurement | `derivative_on_measurement` (False) | Uses `-Kd * wheel.velocity` instead of `Kd * e_vel`, so the target velocity does not act on the D term |

Two formulas in full:

```
v_w    = tanh(abs(wheel.velocity) / d_fade_velocity_deg_s)
e_w    = tanh(abs(e) / d_fade_error_deg)
d_fade = v_w + (1 - v_w) * e_w

friction_ff = sign(e) * friction_ff_offset * tanh((abs(e) - friction_ff_deadzone_deg) / friction_ff_smooth_deg)
              (0 inside the dead zone)
```

### SteeringTargetMode

`orchestrator.target_mode` defines how the simulator target becomes the effective target.

| Mode | `effective_target_angle` | Behaviour of the wheel |
|---|---|---|
| `FULL_RANGE` (default) | `target_angle` | Follows the steering angle of the simulated vehicle |
| `NO_MOVEMENT` | 0 | Is held at the centre |
| `MINOR_MOVEMENT` | `limit * tanh(target_angle / limit)` | Follows small angles almost fully; the target never exceeds the limit |

`limit` is `orchestrator.target_angle_limit_deg` (default 20.0 deg). In `MINOR_MOVEMENT` the
target velocity is scaled accordingly:
`target_velocity * (1 - tanh(target_angle / limit)^2)`.

**The PID is active in all modes.** `NO_MOVEMENT` is not a free wheel: the PID works
against any deviation from the centre.

`NO_MOVEMENT` and `MINOR_MOVEMENT` are the *restricted modes*. In these modes the wheel and
the simulated vehicle can have very different steering angles. This affects the
[re-engage checks](state_machine.md#re-engage-flow) and the
[steering command](state_machine.md#blending-and-torque-transitions) after a takeover.

---

## 2. ScheduledSteeringFeelModel

Simulates how a steering wheel feels while the driver steers. The complete force is
computed in software and sent as `constant_force`.

### While driving

For `vehicle_speed >= standstill_speed_kmh`:

```
# ramp rises linearly from 0 at standstill_speed_kmh to 1 at full_force_speed_kmh
sf = standstill_factor + (1 - standstill_factor) * ramp
kp = spring_stiffness_low + (spring_stiffness_high - spring_stiffness_low) * sf
kd = damper_low + (damper_high - damper_low) * sf

centring = -kp * softsat(angle)
damping  = -kd * velocity
boost    = -velocity_damping_gain * velocity
           (only if abs(velocity) > velocity_damping_threshold_deg_s)
friction = -(coulomb + (static - coulomb) * exp(-(velocity / friction_vs_deg_s)^2))
           * tanh(velocity / friction_smooth_deg_s)
lateral  = -lateral_ff_gain * vehicle_ay * sf * min(1, abs(angle) / angle_softsat_deg)
           (limited to +/-lateral_ff_max_force)

total    = clamp(centring + damping + boost + friction + lateral, +/-total_max_force)
torque   = slew_limit(total, final_slew_rate)
```

`angle` and `velocity` belong to the wheel. `softsat(x)` is
`angle_softsat_deg * tanh(x / angle_softsat_deg)`. `coulomb` and `static` are
`friction_coulomb` and `friction_static`.

### At standstill

For `vehicle_speed < standstill_speed_kmh` the model does not pull the wheel to the centre.
A weak spring holds it where the driver left it:

```
centring = -spring_stiffness_low * standstill_factor * softsat(angle - hold_angle)
damping  = -damper_low * velocity
friction = as above

total    = clamp(centring + damping + friction, +/-total_max_force)
torque   = slew_limit(total, final_slew_rate)
```

`hold_angle` follows the wheel while it turns at `min_wheel_velocity_deg_s` or faster, and
stays fixed below that.

### Parameters

| Parameter | Default | Meaning |
|---|---|---|
| `spring_stiffness_low` | 250.0 | Centring stiffness, value for `sf` = 0 and for the standstill spring |
| `spring_stiffness_high` | 900.0 | Centring stiffness for `sf` = 1 |
| `angle_softsat_deg` | 16.0 | Angle at which the centring force starts to level off |
| `damper_low` | 32.0 | Damping, value for `sf` = 0 and at standstill |
| `damper_high` | 62.0 | Damping for `sf` = 1 |
| `velocity_damping_gain` | 2.0 | Extra damping for fast wheel movements |
| `velocity_damping_threshold_deg_s` | 30.0 | Wheel speed above which it acts |
| `friction_static` | 750.0 | Friction near zero velocity (Stribeck model) |
| `friction_coulomb` | 420.0 | Friction at higher velocity |
| `friction_vs_deg_s` | 18.0 | Width of the transition between the two |
| `friction_smooth_deg_s` | 10.0 | Smooths the sign change at zero velocity |
| `standstill_speed_kmh` | 5.0 | Below this vehicle speed the standstill formula applies |
| `full_force_speed_kmh` | 40.0 | From this vehicle speed on, `sf` is 1 |
| `standstill_factor` | 0.15 | Value of `sf` at `standstill_speed_kmh`; also scales the standstill spring |
| `min_wheel_velocity_deg_s` | 20.0 | Wheel speed from which `hold_angle` follows the wheel |
| `lateral_ff_enabled` | True | Switches the lateral component |
| `lateral_ff_gain` | 1050.0 | Force per m/s^2 of lateral acceleration |
| `lateral_ff_max_force` | 8000.0 | Limit of the lateral component |
| `total_max_force` | 30000.0 | Limit of the sum |
| `final_slew_rate` | 88000.0 | Largest force change per second |
| `dt_min` | 0.0001 | Lower limit in s for the time step in the slew limiter |
| `dt_max` | 0.05 | Upper limit in s for the same time step |

---

## 3. ThresholdTakeoverModel

Detects driver interventions from the steering error, the pedals and the motion of the
wheel.

| Level | Meaning | Effect |
|---|---|---|
| `NONE` | no intervention | none |
| `SOFT_ACCEL` | light throttle | no state change; the driver's throttle is passed on as `sim_accel_override` |
| `HARD` | takeover | `AUTOMATED_DRIVING` -> `DRIVER_OVERRIDE` |

The `SOFT_ACCEL` share rises linearly from 0 at `soft_accel_threshold` to 1 at
`hard_accel_threshold`.

### Channels

The first matching condition wins. The errors are absolute differences between the wheel
and the **effective** target.

| Order | Condition | `takeover_reason` |
|---|---|---|
| 1 | angle error > `max_angle_error_abs_deg` | `ABS_ANGLE` |
| 2 | angle error > `max_angle_error_deg` **and** velocity error > `max_vel_error_deg_s` | `DYN_RESISTANCE` |
| 3 | brake > `brake_takeover_threshold` | `BRAKE_PEDAL` |
| 4 | throttle >= `hard_accel_threshold` | `FULL_THROTTLE` |
| 5 | proxy value > `torque_hard_threshold` | `TORQUE_OVERRIDE` (see [`safety.md`](safety.md#torque_override-channel)) |
| 6 | throttle > `soft_accel_threshold` | `SOFT_ACCEL` |

Channels 1 to 5 are HARD. All of them are active in all target modes.

### Debounce, hysteresis and grace

- **Debounce:** a HARD condition must hold for `hard_enter_cycles` consecutive cycles. The
  channel may change during that time; the last one is reported.
- **Hysteresis:** once crossed, `ABS_ANGLE` stays active until the error falls below
  `abs_angle_release_deg`.
- **Startup grace:** for the first `startup_grace_cycles` cycles of `AUTOMATED_DRIVING`,
  also after every re-engage, nothing is detected and `takeover_reason` is `GRACE_PERIOD`.
  This prevents false takeovers while the PID still builds up torque. It also means that
  the driver cannot take over by steering or braking, see
  [`safety.md`](safety.md#known-limitations).

### Parameters of the detector

| Parameter | Default | Meaning |
|---|---|---|
| `max_angle_error_abs_deg` | 10.0 deg | `ABS_ANGLE` threshold |
| `abs_angle_release_deg` | 8.0 deg | `ABS_ANGLE` release; 0.0 disables the hysteresis |
| `max_angle_error_deg` | 5.0 deg | `DYN_RESISTANCE`, angle part |
| `max_vel_error_deg_s` | 50.0 deg/s | `DYN_RESISTANCE`, velocity part |
| `brake_takeover_threshold` | 0.10 | Brake pedal, 0 to 1 |
| `hard_accel_threshold` | 0.95 | Throttle for `FULL_THROTTLE`, 0 to 1 |
| `soft_accel_threshold` | 0.05 | Throttle for `SOFT_ACCEL`, 0 to 1 |
| `startup_grace_cycles` | 100 | 1 s without detection |
| `hard_enter_cycles` | 10 | 100 ms until HARD latches |
| `hard_exit_cycles` | 20 | 200 ms until HARD releases. Has no effect after a takeover, because the detector is reset when the automated states are left |
| `soft_enter_cycles` | 5 | 50 ms until `SOFT_ACCEL` latches |
| `soft_exit_cycles` | 10 | 100 ms until `SOFT_ACCEL` releases |
| `torque_hard_threshold` | 20000.0 | `TORQUE_OVERRIDE` threshold in proxy units; 0.0 disables the channel |
| `estimator_angle_gain` | 100.0 | Proxy weight of the angle error |
| `estimator_vel_gain` | 40.0 | Proxy weight of the velocity error |
| `estimator_accel_gain` | 5.0 | Proxy weight of the wheel acceleration |
| `estimator_accel_noise_floor_deg_s2` | 0.0 deg/s^2 | Subtracted from the size of the acceleration; smaller values count as 0 |
| `estimator_tau` | 0.05 s | Time constant of the low-pass filter |
| `estimator_deadband_deg` | 2.0 deg | Angle error below this counts as 0 |
| `estimator_deadband_vel_deg_s` | 20.0 deg/s | Velocity error below this counts as 0 |

The `ThresholdTakeoverModel` class has other defaults in its constructor. They only apply
when you create it directly, for example in a unit test. A session always uses
`ThresholdDetectorConfig`.
