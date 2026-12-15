# Examples

Run profiles to copy. A profile is a JSON file with the settings of a run.
Fields that are missing keep their default value. All fields are described in
[`config/run_profile/README.md`](../config/run_profile/README.md).

## How to use an example

Copy the closest example to the repository root, edit the copy, and run it:

```bash
cp examples/profiles/default_mock_profile.json my_profile.json
python main.py --profile my_profile.json
```

In the Windows command prompt (`cmd`), use `copy` and backslashes instead of
`cp`. JSON files in the repository root are ignored by Git. Leave the files in
`examples/` unchanged.

## Catalogue

| File | Wheel | Simulator | Needs | Use it for |
|---|---|---|---|---|
| [`profiles/default_mock_profile.json`](profiles/default_mock_profile.json) | `MOCK` | `MOCK` | Nothing | Run without hardware, with the instrument cluster switched on |
| [`profiles/csl_dd_carmaker_profile.json`](profiles/csl_dd_carmaker_profile.json) | `SDL2` | `CARMAKER` | CarMaker, Fanatec CSL DD with pedals connected to the wheel base | Setup `CSL_DD_SETUP` |
| [`profiles/driving_simulator_hm_carmaker_profile.json`](profiles/driving_simulator_hm_carmaker_profile.json) | `SDL2` | `CARMAKER` | CarMaker, wheel on SDL2 device 2, separate pedals on device 0 | Setup `DRIVING_SIMULATOR_HM` |
| [`profiles/carmaker_with_testrun_example.json`](profiles/carmaker_with_testrun_example.json) | `SDL2` | `CARMAKER` | As above, plus the TestRun named in the profile | Load and start a CarMaker scenario automatically |
| [`fault_injection/steering_fault_relay_quick_test.json`](fault_injection/steering_fault_relay_quick_test.json) | `MOCK` | `CARMAKER` | CarMaker and a USB relay board on `COM3` | Test of the seat vibration and the audio warning with an injected takeover |

`DRIVING_SIMULATOR_HM` is the driving-simulator rig of Hochschule Muenchen.

Notes:

- **Not the built-in defaults:** `default_mock_profile.json` has its own tuning,
  for example other PID and steering-feel values. `python main.py` without a
  profile uses the built-in defaults.
- **CarMaker:** CarMaker must be running before `main.py` starts. Except for
  `carmaker_with_testrun_example.json`, you start the simulation in CarMaker
  yourself. See the requirements in the
  [root README](../README.md#run-with-carmaker-or-a-real-wheel).
- **TestRun:** `Maneuvers/LaneChange_100kmh` in `carmaker_with_testrun_example.json`
  is a placeholder and not part of this repository. Replace it with a TestRun of
  your CarMaker project. Details:
  [`docs/carmaker_testrun_selection.md`](../docs/carmaker_testrun_selection.md).
- **Instrument cluster:** the files in `profiles/` use `"display": {"mode": "BOTH"}`,
  so console and cluster run together. Open `cluster_ui/index.html` in a browser
  to see it. `csl_dd_carmaker_profile.json` and `carmaker_with_testrun_example.json`
  set `cluster_host` to `0.0.0.0`: every device in the network can then read the
  data without a login. Use `127.0.0.1` if the browser runs on the same PC. See
  [`cluster_ui/README.md`](../cluster_ui/README.md).
- **Warning at startup:** `csl_dd_carmaker_profile.json` and
  `carmaker_with_testrun_example.json` print a warning that the watchdog can react
  before the takeover detection. A driver who steers against the automation can then
  end up in `FAULT` instead of `DRIVER_OVERRIDE`. Read
  [`docs/safety.md`](../docs/safety.md) before you use these values on hardware.
- **Relay test:** the program stops at startup if the relay board does not answer.
  Set `port` to your board, or set `enabled` to `false` in the
  `seat_relay_vibration` block. The warning triangle is off in this profile.

## A takeover without hardware

This profile injects a driver takeover after 150 m, in the middle of the mock
lane change. Save it as `my_takeover.json` in the repository root:

```json
{
  "fault_injection": {
    "steering": {
      "enabled": true,
      "mode": "DRIVER_OVERRIDE",
      "trigger_distance_m": 150.0
    }
  }
}
```

```bash
python main.py --profile my_takeover.json --participant P01 --condition demo
```

The status line changes from `AUTOMATED_DRIVING` to `DRIVER_OVERRIDE` and, one
cycle later, to `MANUAL_DRIVING`. Stop with Ctrl+C after about 10 s.
`events.csv` then contains the state changes and the takeover, and
`run_metadata.json` contains the two labels. The fault modes are compared in
[`docs/system_tour.md`](../docs/system_tour.md#inside-the-orchestrator-step-3).

## Add an example

Put the file into `examples/profiles/` or `examples/fault_injection/` and add a
row to the catalogue. `tests/config/test_example_profiles.py` loads and validates
every JSON file in `examples/` automatically.
