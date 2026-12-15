# infrastructure/hardware

Adapters for the steering wheel, the pedals and the seat-vibration relay, plus
the instructions for using them on the real rig. Without hardware you only need
[Choosing a wheel backend](#choosing-a-wheel-backend).

Terms such as takeover, re-engage and FFB (force feedback) are explained in the
[glossary](../../docs/handbook.md#glossary).

> **Safety in short.** A real wheel moves by itself: while the app
> starts, and continuously during automated driving, which by default begins as
> soon as the simulator is ready. The emergency-stop button on the wheel is a
> software function and does not replace switching off the wheel base. Read
> [Operating the real wheel safely](#operating-the-real-wheel-safely) before the
> first start.

## Choosing a wheel backend

The run profile (the JSON file passed with `--profile`) selects the backend:

| Profile value | Class | Behaviour |
|---|---|---|
| `"wheel": "MOCK"` (default) | `MockWheel` | Simulates the motion of a wheel under the commanded forces. Pedals stay at 0 and no button is pressed, so there is no driver input. |
| `"wheel": "SDL2"` | `SDL2Wheel` | Real wheel and pedals through the SDL2 library. |

Only the two Fanatec setups listed below are configured. Any other wheel needs
SDL2 force-feedback support, its own setup entry and its own button map.

## Bringing up the real wheel

1. **Install the prerequisites.** Run `setup.bat`, or install the `hardware`
   extra with `pip install -e ".[hardware]"` (PySDL2, SDL2 DLLs, pyserial).
   The PC also needs the Fanatec driver.

2. **Find the device indices.** The discovery tool only reads the devices:

   ```bash
   python tools/hardware/discover_hardware.py
   python tools/hardware/discover_hardware.py --device 2 --duration 15
   ```

   The first command lists all devices; the wheel must show `FFB: YES`. The
   second one shows the live axes and buttons of one device. Repeat this after
   replugging USB devices, because the indices can change.

3. **Choose the hardware setup in the profile:**

   ```json
   {"wheel": "SDL2", "hardware": {"setup": "DRIVING_SIMULATOR_HM"}}
   ```

   | `hardware.setup` | Wheel device | Pedal device | Accelerator axis | Brake axis | Pedal axes inverted |
   |---|---|---|---|---|---|
   | `DRIVING_SIMULATOR_HM` (default) | 2 | 0 (separate ClubSport pedals) | 0 | 1 | no |
   | `CSL_DD_SETUP` | 1 | -1 (pedals read through the wheel base) | 1 | 4 | yes |

   `DRIVING_SIMULATOR_HM` is the driving-simulator rig of Hochschule Muenchen,
   `CSL_DD_SETUP` a Fanatec CSL DD wheel base.

4. **If your indices or axes differ,** change the matching entry of
   `_PEDAL_SETUPS` in `config/hardware_config.py`. Do not edit
   `HARDWARE_SETUP`, the device indices or the pedal constants in the
   `HardwareConfig` class: at startup the app overwrites them with the setup
   named in the profile. A new rig needs a new entry in `_PEDAL_SETUPS` and a
   new member of `HardwareSetupConfig` in
   `config/run_profile/hardware_setup_config.py`.

5. **Compare the driver settings** with
   [the reference table](#fanatec-driver-settings).

6. **Test without CarMaker first.** Save this profile as `bench.json`:

   ```json
   {
     "wheel": "SDL2",
     "simulator": "MOCK",
     "hardware": {"setup": "DRIVING_SIMULATOR_HM"},
     "orchestrator": {"post_init_state": "MANUAL_DRIVING"}
   }
   ```

   Take your hands off the wheel and run `python main.py --profile bench.json`.
   The app starts in manual driving, so you feel a simulated centring force and
   the automation does not steer. Press every pedal once, then test the
   emergency stop. If you leave out `post_init_state`, the wheel instead steers a
   lane change of up to 90 deg by itself, starting about 2 s after the start.

7. **Continue with CarMaker** and the example profile for your rig, see
   [`examples/README.md`](../../examples/README.md).

## Operating the real wheel safely

### Movement at startup

Before the control loop runs, `wake_up_sensors()` pushes the wheel in one
direction and then in the other, 0.1 s each, with a constant force of 6000
counts (about 18 % of full scale). **Keep your hands off the wheel while the app
starts.**

Then the app turns the wheel slowly to the centre if it is more than 5 deg away: with at
most 10 deg/s and a force of at most 4000 counts (about 12 % of full scale). A wheel at
90 deg needs about 14 s. The console shows the progress.

- **To stop it,** press the emergency-stop button or Ctrl+C. The force goes to zero at
  once and the app ends without starting the simulation.
- If you hold the wheel against the movement for about 2 s, the app gives up and continues
  the start.
- With CarMaker, the app only centres the wheel if it starts the simulation itself
  (`auto_start` is `true` and `testrun_name` is set). It also skips the movement if the
  steering axis has not reported a real value yet.
- Turn it off with `hardware.startup_centering.enabled: false` in the profile, or for one
  run with `python main.py --no-wheel-centering`.

The app does not centre the wheel when it ends. Protection and limits:
[`docs/safety.md`](../../docs/safety.md#startup-centering).

With the default `orchestrator.post_init_state` (`AUTOMATED_DRIVING`), the wheel
then follows the steering angle of the simulator as soon as the simulator is
ready. No button press is needed. It approaches this angle on a ramp, see
[`docs/state_machine.md`](../../docs/state_machine.md#start-of-automated-driving).

### Buttons

| Name in `BUTTON_MAP` | SDL2 index | Function |
|---|---|---|
| `WARN` | 2 | **Software emergency stop**: the system state becomes `FAULT`. |
| `SET_SPEED` | 21 | In `AUTOMATED_DRIVING`: hand control to the driver. In `MANUAL_DRIVING`: request a re-engage, which is accepted only under the conditions in [`docs/state_machine.md`](../../docs/state_machine.md). |
| `RIGHT_UP` | 10 | Select gear D (only in `MANUAL_DRIVING`). |
| `RIGHT_DOWN` | 6 | Select gear R (only in `MANUAL_DRIVING`). Hold `RIGHT_UP` and `RIGHT_DOWN` together for more than 1 s to select P. |

The other names in `BUTTON_MAP` (`config/hardware_config.py`) have no function.
Both hardware setups share this map. Check it with the live monitor of
`discover_hardware.py`, because another steering wheel may number its buttons
differently.

### What the software emergency stop does

Pressing `WARN` has these effects:

- The state changes to `FAULT` in the control cycle that reads the button.
- The constant force (the motor torque command) ramps linearly to zero over
  `transitions.blending.torque_blend_time_s`, by default 0.3 s. It is not cut
  instantly. Spring, damper, friction and vibration commands are zero at once.
- The app no longer overrides steering, accelerator and brake in the simulator.
  It does not stop the CarMaker simulation.
- The app cannot leave `FAULT`; restart it to continue. By default the watchdog
  closes it after 500 cycles in `FAULT` (5 s at 100 Hz).

The button works only during the centring at startup and while the control loop runs and
reads the wheel. It has no
effect if the app hangs or has crashed, or if the USB connection is lost. It does
not disconnect the motor from power and **does not replace switching off the
wheel base**. Know where that switch is before you start the app.

If the safety watchdog itself detects a fault, it sets the constant force to zero
in the same cycle, without the ramp. See [`docs/safety.md`](../../docs/safety.md).

### Force limits

The code expresses forces in SDL2 counts with a full scale of 32767. The
repository contains no calibration from counts to N m.

| Effect | Limit in the code |
|---|---|
| Constant force | +/- `HardwareConfig.MAX_SAFE_TORQUE_COMMAND` = 32000 counts, about 98 % of full scale |
| Spring, damper, friction, sine | 32767 counts, the full scale |

These limits hardly reduce the force. How strong the wheel really is depends on
the wheel base and its driver settings. Ask the lab supervisor which settings to
use for first tests.

`HardwareConfig.INVERT_FFB_AXIS` (1 or -1) sets the direction of the constant
force. If the wheel runs away from its target, stop and check this constant.

### Stopping the app

Press Ctrl+C in the terminal. The app then sets all wheel effects to zero,
releases the devices and saves the run data. Killing the process skips these
steps.

### Before a participant sits in the seat

Check yourself:

- [ ] The profile contains the intended `wheel`, `hardware.setup` and
      `orchestrator.post_init_state`.
- [ ] `discover_hardware.py` shows the expected device indices.
- [ ] The driver settings match the reference table; `SEN` equals
      `MAX_WHEEL_ROTATION_DEG`.
- [ ] With the wheel held straight, the live monitor shows a steering axis value
      close to 0.
- [ ] A test run with exactly this profile worked. In the console status line,
      `Pedal.Gas` and `Pedal.Brk` are near 0 when released and near 1 when fully
      pressed (needs `display.mode` `CONSOLE` or `BOTH` and a wide terminal).
- [ ] `WARN` was pressed in a test run, without a participant, and led to `FAULT`.
- [ ] `fault_injection.steering.enabled` is `false`, unless the steering fault is
      part of the experiment.
- [ ] If the seat relay is used: `relay_selftest.py` passed and the correct motors
      vibrated.

Confirm with the lab supervisor; this repository does not define it:

- [ ] Who switches off the wheel base in an emergency, and can this person reach
      the switch at all times?
- [ ] Which force settings are approved for participants?
- [ ] When must participants keep their hands off the wheel, especially while the
      app starts?
- [ ] Which rules apply to seating, briefing, consent and aborting a session?

## Fanatec driver settings

Every force command passes through the wheel-base settings of the Fanatec
driver. They influence how the wheel feels and how the controller behaves, so
keep them constant within an experiment. Reference values of the
`DRIVING_SIMULATOR_HM` rig:

| Setting | Value | Setting | Value |
|---|---|---|---|
| `SEN` Sensitivity | 1080 deg | `INT` FFB Interpolation Filter | 20 |
| `FFB` Force Feedback Strength | 100 % | `FEI` Force Effect Intensity | 90 |
| `FFS` Force Feedback Scale | Linear | `FOR` Force Effect Strength | 90 % |
| `NDP` Natural Damper | 43 % | `SPR` Spring Effect Strength | 100 % |
| `NFR` Natural Friction | 9 % | `DPR` Damper Effect Strength | 100 % |
| `NIN` Natural Inertia | 23 % | | |

The Fanatec app also displays a maximum torque of 3.6 N m; this is a display
value, not a setting. Screenshot with German labels:
[`docs/images/fanatec_wheel_settings.png`](../../docs/images/fanatec_wheel_settings.png).
When you change a value on purpose, update this table and the screenshot.

Two things must agree with the code:

- **`SEN` must equal `HardwareConfig.MAX_WHEEL_ROTATION_DEG` (1080 deg).** The
  code uses this constant to convert the raw axis value to an angle: full left is
  +540 deg, full right is -540 deg. With a different `SEN`, all angles are wrong.
- **The centre must be calibrated in the Fanatec app.** The code applies no
  offset: the raw axis value 0 is 0 deg.

## Seat-vibration relay

A USB-RELAY04 board on a serial port switches vibration motors in the seat when
an injected steering fault starts. It is configured in the profile under
`fault_injection.steering.seat_relay_vibration`:

| Field | Default | Meaning |
|---|---|---|
| `enabled` | `false` | Use the relay |
| `port` | `"COM3"` | Serial port |
| `channels` | `[1, 2]` | Relay channels to switch, 1 to 4 |
| `alert_delay_s` | `0.0` | Delay after the start of the steering fault, in s |
| `pulse_duration_s` | `3.0` | Duration of the vibration, in s |

There is one pulse per run. It continues during a driver takeover and stops
early in `INIT`, `IDLE` and `FAULT`. If the relay is enabled but its port cannot
be opened, the app shuts down at startup. Find the port and test the board first:

```bash
python tools/hardware/discover_hardware.py --system-only
python tools/hardware/relay_selftest.py --port COM3 --channels 1 2
```

The self-test switches the selected relay channels on, so the motors vibrate.

## Troubleshooting

| Symptom | Likely cause | What to do |
|---|---|---|
| `Failed to build system: No module named 'sdl2'` | The `hardware` extra is missing, or another Python environment is active | Install the extra; use the project's virtual environment |
| `Failed to open SDL2 joystick <n>` | No device has this index | Run `discover_hardware.py`, then correct the setup |
| `Failed to open SDL2 haptic device.` | The device at this index has no force feedback, for example the pedals | Use the index that shows `FFB: YES` |
| Changed constants in `HardwareConfig` have no effect | The setup named in the profile overwrites them | Change `_PEDAL_SETUPS` |
| A pedal stays at 0 | The adapter reports 0 until the axis delivers its first non-zero raw value | Press the pedal once, then check the device index and the axis |
| A released pedal reads near 1 | Wrong `pedal_axis_inverted` | Correct it in `_PEDAL_SETUPS` |
| All angles are too large or too small | `SEN` differs from `MAX_WHEEL_ROTATION_DEG` | Make them equal |
| `[FFB] ... effect not supported` | The device does not offer this effect | The app continues without it |
| `Seat relay init failed` | Wrong port, or another program uses it | Check `port`, close the other program |

## Modules

| File or directory | Class | Purpose |
|---|---|---|
| `base_wheel.py` | `BaseWheel` | Interface of all wheel backends |
| `sdl2_wheel.py` | `SDL2Wheel` | Real wheel, pedals and buttons |
| `sdl2_context.py` | `SDL2Context` | Opens and closes SDL2 devices |
| `sdl2_wrapper/` | `SDL2Wrapper` | Low-level SDL2 input and force effects |
| `ffb_manager.py` | `FFBManager` | Sends an `FFBCommand` as constant, spring, damper, friction and sine effects |
| `input/` | `AxisReader`, `ButtonReader`, `SteeringProcessor` | Axis scaling, button state, steering angle and its derivatives |
| `mock/` | `MockWheel`, `MockPedals`, `MockButtons` | Software wheel with configurable pedal and button inputs |
| `seat_relay.py` | `SeatRelay` | Serial driver of the relay board |
| `seat_relay_controller.py` | `SeatRelayController` | Delay and duration of the vibration pulse |

`BaseWheel` is the contract between the control loop and a wheel:

| Method | Called | Task |
|---|---|---|
| `wake_up_sensors()` | Once, before the loop | Move a real wheel briefly to obtain a current axis reading |
| `update_context(context)` | Every cycle | Write `context.wheel` (angle in deg, velocity in deg/s), `context.pedals` (0 to 1) and `context.buttons` |
| `apply_command(command)` | Every cycle | Send the force command |
| `shutdown()` | Once, at the end | Stop all forces and release the device |
| `ffb_snapshot()` | Every logged cycle | Optional: return force-feedback counters for the telemetry |
| `steering_reading_confirmed` | Once, before the centring | Optional property: `False` while the angle may still be a placeholder |

To add a backend, follow the section on new wheel backends in
[`docs/extending.md`](../../docs/extending.md).
