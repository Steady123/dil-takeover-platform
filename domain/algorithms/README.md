# domain/algorithms

Interchangeable control and detection algorithms.  
Full parameter reference: [`docs/algorithms.md`](../../docs/algorithms.md)

## Structure

```
algorithms/
  base.py                     – Abstract base classes (BaseControlStrategy, BaseTakeoverDetector)
  steering_control/
    pid_angle_controller.py   – PID with 8 extensions (autonomous steering-angle tracking)
  steering_feel/
    scheduled_steering_feel_model.py – Enhanced model with Stribeck friction
  takeover_detection/
    threshold_takeover_model.py      – Threshold-based driver takeover detection
```

## Quick reference

| Class | Base class | State | Description |
|---|---|---|---|
| `PidAngleController` | `BaseControlStrategy` | `AUTOMATED_DRIVING`, `RE_ENGAGING` | PID with feedforward, anti-windup and D-fade |
| `ScheduledSteeringFeelModel` | `BaseControlStrategy` | `MANUAL_DRIVING`, `DRIVER_OVERRIDE` | Speed-scheduled centring + Stribeck friction |
| `ThresholdTakeoverModel` | `BaseTakeoverDetector` | `AUTOMATED_DRIVING`, `RE_ENGAGING` | Detects soft-accel and hard-takeover events |

## Adding a new algorithm

See [`docs/extending.md`](../../docs/extending.md) – Section A (control algorithm) or B (steering-feel model).
