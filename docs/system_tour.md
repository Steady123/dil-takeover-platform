# System tour

This guide follows the program from the start to the end of one control cycle.
Open the named files next to it. Terms are explained in the
[glossary](handbook.md#glossary).

## Startup

1. **`main.py`** loads the profile given with `--profile`. Without one, it uses the
   defaults in `config/run_profile/run_profile.py` (mock wheel, mock simulator).
2. **`build()`** in `application/app_builder.py` creates all components:
   1. It makes a copy of the profile with all cycle counts scaled to
      `SystemConfig.LOOP_HZ`, checks the profile with `validate_profile()`, and
      applies the hardware setup from `hardware.setup`.
   2. It creates the wheel and the simulator. The CarMaker adapter connects here,
      loads the configured TestRun, and starts its worker thread.
   3. It creates takeover detector, PID controller and steering-feel model and
      passes them to the `SteeringOrchestrator`.
   4. It creates the seat relay and audio cues if the profile enables them, and
      then the shared `ControlLoopContext`, telemetry logger, watchdog and display.
3. **`ControlLoop.run()`** in `application/control_loop.py` gets everything ready:
   1. Wake up the wheel sensors. A real wheel moves briefly to the left and right.
   2. Connect the seat relay and the audio output, if enabled.
   3. Update the display once.
   4. Turn a real wheel slowly to the centre, see [`safety.md`](safety.md#startup-centering).
      Skipped with `--no-wheel-centering`, or if CarMaker is started outside the platform.
   5. Start the simulation. This only has an effect if the profile names a CarMaker
      TestRun and `auto_start` is on; the platform then waits
      `auto_start_delay_s` seconds first.

If `build()` fails, the program prints `Failed to build system` and ends. If a
step in `run()` fails or the centering is aborted with the emergency stop or Ctrl+C,
the reason is logged and everything is shut down. In both cases
the exit code is 1.

## One control cycle

`ControlLoop.run()` repeats the following steps at 100 Hz until you press Ctrl+C.
Steps 1 to 9 are `ControlLoop.step()`.

| Step | What happens | Where |
|---|---|---|
| 1 | Clear the flags of the last cycle and measure the cycle time `dt` in s | `_reset_cycle()` |
| 2 | Read the simulator, then the wheel, pedals and buttons into the context | `_read_inputs()` |
| 3 | Decide who is driving and compute the command | `SteeringOrchestrator.step()` |
| 4 | Update the seat relay and the audio cues | `_update_seat_relay()`, `_update_audio_cues()` |
| 5 | If the system fell back from a driving state to `IDLE`, write the finished run segment to disk | `_maybe_rotate_run()` |
| 6 | Let the watchdog check the system | `SafetyWatchdog.monitor()` |
| 7 | If a safety fault is set, set the constant motor force to zero | `_apply_safety_override()` |
| 8 | Send the command to the wheel and the simulator | `_actuate()` |
| 9 | Record telemetry and events, except in `INIT` and `IDLE` | `_record_cycle()` |
| 10 | Stop if the watchdog requested a shutdown, otherwise update the display and wait for the next deadline | `run()` |

Two details matter when you read recorded data:

- The watchdog runs **after** the state machine. A fault sets the force to zero in
  the same cycle, but the state changes to `FAULT` one cycle later.
- The CarMaker adapter reads CarMaker in its own thread. The control loop only
  takes the newest available sample, so it never waits for the network.

## Inside the orchestrator (step 3)

`SteeringOrchestrator.step()` in `domain/orchestration/steering_orchestrator.py`
works in this order:

1. Compute the effective target angle from the simulator target and the target mode.
2. Check for a takeover, then read the button requests.
3. Update the state machine. It is the only place where the system state changes.
4. Shape the target for the new state, for example the ramp at the start and during re-engage.
5. Run the algorithm of the new state: the PID controller in `AUTOMATED_DRIVING` and
   `RE_ENGAGING`, the steering-feel model in `DRIVER_OVERRIDE` and
   `MANUAL_DRIVING`, and none in `INIT`, `IDLE` and `FAULT`.
6. Finish the command in a fixed order: pedals, gear, torque blending, steering
   blending, vibration cue.

The order is important: a swapped step does not crash, but shifts events by one
cycle. Read [`orchestration_flow.md`](orchestration_flow.md) before you change it.

The optional steering-fault injection hooks in at two points, depending on its mode:

| Mode | Where | Effect |
|---|---|---|
| `DRIVER_OVERRIDE` | Before the state machine | Reports a takeover, so the state changes in the same cycle |
| `ANGLE_OFFSET` | After step 4, once no ramp is running | The target stops following the simulator. It moves smoothly from its value at the trigger to that value plus `target_delta_deg`, and wheel and simulator follow it. |
| `ALERT_ONLY` | After step 4 | Triggers only the warnings; the steering stays correct |

## Shutdown

On Ctrl+C or a requested shutdown, `ControlLoop.shutdown()` switches off the seat
relay, audio and wheel, writes the remaining data to `runs/`, disconnects the
simulator, and closes the display.

## Where to go next

- States and transitions: [`state_machine.md`](state_machine.md)
- Checks and limits: [`safety.md`](safety.md)
- Who writes which context field: [`context_ownership.md`](context_ownership.md)
- Add your own component: [`extending.md`](extending.md)
