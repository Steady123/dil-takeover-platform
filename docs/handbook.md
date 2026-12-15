# Handbook

This handbook explains the ideas behind the platform on a few pages. Read it
after the first run described in the [root README](../README.md). Numbers,
formulas and complete tables are in the linked reference documents.

## The big picture

In a normal car, the steering wheel is mechanically connected to the front
wheels. In a steer-by-wire system it is not: software reads the wheel angle,
sends it to the vehicle, and creates the feeling in the driver's hands with a
motor. This is what the platform does, with a simulated vehicle.

```mermaid
flowchart LR
    W[Wheel and pedals] -->|angle, pedal positions| P[Control loop, 100 Hz]
    P -->|motor torque| W
    S[CarMaker or mock simulator] -->|target angle, speed, status| P
    P -->|steering, pedals| S
    P --> D[Display: console or cluster]
    P --> R[Data in runs/]
```

Two situations matter:

- **The car drives itself.** CarMaker's driver model steers the vehicle and reports
  its steering angle. The platform uses this angle as the target and turns the
  real wheel to it, so the driver feels and sees what the automation does.
- **The driver drives.** The platform sends the angle of the real wheel and the
  pedal positions to CarMaker. The motor creates a steering feel.

The interesting part for experiments is the change between the two: a takeover
by the driver and, later, the return to the automation (re-engage).

The mock simulator replaces CarMaker with a fixed sequence of target angles. It
ignores steering and pedals, so a takeover changes the state of the platform, but
not the movement of the mock vehicle.

## States

The system is always in exactly one of seven states:

| State | Who steers | Meaning |
|---|---|---|
| `INIT` | Platform inactive | Started, waiting for the simulation |
| `AUTOMATED_DRIVING` | Automation | The wheel follows the target angle |
| `DRIVER_OVERRIDE` | Driver | A takeover was detected; by default the state lasts one cycle and leads to `MANUAL_DRIVING` |
| `MANUAL_DRIVING` | Driver | The takeover is complete, the driver keeps driving |
| `RE_ENGAGING` | Automation, on trial | The driver asked for the automation; the system checks whether it can take over again |
| `IDLE` | Platform inactive | The simulation was stopped or paused |
| `FAULT` | Platform inactive | A safety check failed or the emergency stop was pressed; the motor torque goes to zero |

A normal sequence is `INIT`, `AUTOMATED_DRIVING`, `DRIVER_OVERRIDE`,
`MANUAL_DRIVING`, `RE_ENGAGING`, `AUTOMATED_DRIVING`. The system does not leave
`FAULT` by itself: after 5 s (default) the program shuts down and you start it
again. All transitions and conditions: [`state_machine.md`](state_machine.md).

## Algorithms

Three exchangeable algorithms do the actual work:

| Task | Class | Idea |
|---|---|---|
| Turn the wheel to the target angle | `PidAngleController` | PID controller with eight optional extensions |
| Create the steering feel | `ScheduledSteeringFeelModel` | Centering, damping and friction that depend on speed |
| Detect a takeover | `ThresholdTakeoverModel` | Compares angle error, estimated driver torque and pedals with thresholds |

A light press on the accelerator during automated driving is not a takeover. It
only overrides the throttle of the automation ("soft accel"). Parameters and
formulas: [`algorithms.md`](algorithms.md).

## Safety

The motor can turn the wheel quickly and without warning. Three mechanisms run in
every cycle:

| Mechanism | Detects | Result |
|---|---|---|
| Takeover detection | The driver wants to drive | `DRIVER_OVERRIDE` |
| Watchdog | Technical faults in nine categories, for example no new simulator data or too much torque | `FAULT` |
| Emergency-stop button on the wheel | The driver presses it | `FAULT` |

The takeover detection must react before the watchdog. Otherwise a driver who
steers against the automation would look like a technical fault and cause an
unwanted `FAULT`. Keep this in mind when you change thresholds. Details, limits
and fault injection: [`safety.md`](safety.md).

## Configuration

There are two levels:

- **Run profile (JSON):** everything that changes between experiments, such as
  backends, algorithm parameters, warnings and watchdog limits. Pass it with
  `--profile`. All fields: [`../config/run_profile/README.md`](../config/run_profile/README.md).
- **Constants in `config/`:** properties of the lab setup, such as device numbers,
  button mapping and the CarMaker port.

Fields whose name ends in `_cycles` count control cycles at 100 Hz: `20` means
0.2 s. The platform converts them if the loop frequency is changed.

## Recorded data

The platform keeps telemetry and events in memory and writes them at the end of a
run segment, because writing during the run could disturb the timing. A segment
ends when you stop the program or when the simulation stops or pauses. After a
pause, the data continues in a **new** run directory.

To repeat a run, start the platform with the profile that was saved with it:

```bash
python main.py --profile runs/<run>/run_profile.json
```

Participant and condition are not part of the profile, so pass them again. The same
behavior needs the same software version and the same constants in `config/`. The file
`profile.json` next to it has a flat structure for the analysis tools; `--profile` does
not accept it.

Files and commands: [`quick_reference.md`](quick_reference.md). Columns:
[`telemetry_columns.md`](telemetry_columns.md). Key figures: [`kpis.md`](kpis.md).

## Code structure

| Layer | Task | Imports from the project |
|---|---|---|
| `core/`, `config/` | Shared data types and settings | Only each other |
| `domain/` | Decisions: states, algorithms, blending | `core/`, `config/` |
| `infrastructure/` | Outside world: wheel, simulator, files, audio, watchdog | `core/`, `config/` |
| `application/` | Builds all components and runs the loop | All of the above |

This split lets the tests run without hardware: mocks in `infrastructure/`
implement the same interfaces as the real wheel and CarMaker.

All components exchange data through one object, the `ControlLoopContext`
(`core/context.py`). Everybody may read it, but every field has a defined writer,
see [`context_ownership.md`](context_ownership.md). What happens in one
cycle is described in [`system_tour.md`](system_tour.md), and how to add your own
component in [`extending.md`](extending.md).

## Glossary

Angles are in deg and angular speeds in deg/s. The vehicle speed is in km/h in the
context, in telemetry and in the profile.

| Term | Meaning |
|---|---|
| Cluster | Short for instrument cluster: the web page in `cluster_ui/` with speed, pedals and warnings. Shown if `display.mode` is `CLUSTER` or `BOTH`. |
| DVA | Direct Variable Access, CarMaker's way to read and overwrite values of a running simulation. The platform uses it to send steering, pedals and gear. |
| Endstop | End of the wheel's rotation range. The default range is 1080 deg, so the endstops are at +/-540 deg. |
| Fault injection | A steering fault or fake takeover that an experiment triggers on purpose at a set distance. |
| FFB | Force feedback, the force of the wheel motor. FFB values are raw device units with a limit of 32000, not Nm. |
| `INIT_DONE` | CarMaker status 0: the simulation is initialized. From this status on (also `RUNNING`, 1), the platform leaves `INIT`. |
| IPGDriver | CarMaker's driver model. It steers the vehicle in `AUTOMATED_DRIVING`. |
| Mock | Software replacement for the wheel or the simulator. |
| Profile overlay | A profile file that contains only the changed fields. All others keep their defaults. |
| Re-engage | Return from manual to automated driving after a press of the autopilot button. The wheel must be close to the center and to the target angle (default: within 45 deg each). |
| Reference cycle | One cycle at 100 Hz, 10 ms. Unit of all profile fields ending in `_cycles`. |
| Run segment | The recorded part between entering a driving state and the next stop or pause. Each segment has its own run directory. |
| Steering feel | Motor torque during manual driving that imitates a real steering system. |
| Takeover | The driver takes control from the automation, for example by steering against it or braking. |
| `target_angle_raw`, `target_angle`, `effective_target_angle` | The steering target in three stages: as received from CarMaker; smoothed with a 20 ms low-pass filter; and after target mode, re-engage ramp and injected fault. The wheel follows the last one. The mock simulator does not fill the raw value, it stays 0. |
| Target mode | `orchestrator.target_mode`: the wheel follows the target fully (`FULL_RANGE`), stays at 0 deg (`NO_MOVEMENT`), or moves within a limit (`MINOR_MOVEMENT`). |
| TestRun | A CarMaker scenario file with road, vehicle, traffic and maneuver. |
| Watchdog | `SafetyWatchdog`, the check for technical faults that runs in every cycle. |
