# Loading and starting a CarMaker TestRun

A TestRun is a CarMaker scenario: road, vehicle, driver and traffic. The
platform can load a TestRun into a running CarMaker and start it for you. You
select it with `testrun_name` in the run profile.

## Prerequisites

1. `setup.bat` has been run on this PC. It downloads and patches `pycarmaker`,
   the library that talks to CarMaker. It is not installed by `pip install`
   alone.
2. CarMaker is already running, and the project that contains the TestRun and
   its roads is open. The platform does not start CarMaker.
3. CarMaker accepts commands on TCP port 16660. The
   [pycarmaker README](https://github.com/gmnvh/pycarmaker) starts it with
   `CM.exe -cmdport 16660` for this.

The platform connects to `localhost:16660`. Host and port are `IP_ADDRESS` and
`PORT` in `config/carmaker_config.py`; they are not profile fields.

Confirm with the lab supervisor which CarMaker version and project to use and
how CarMaker is started with the command port on the lab PC.

## Configuration

Set the simulator to `CARMAKER` and name the TestRun:

```json
{
  "wheel": "SDL2",
  "simulator": "CARMAKER",
  "simulators": {
    "carmaker_adapter": {
      "testrun_name": "Maneuvers/LaneChange_100kmh",
      "auto_start": true,
      "auto_start_delay_s": 5.0
    }
  }
}
```

`Maneuvers/LaneChange_100kmh` is a placeholder and not part of this repository.
The same goes for
[`examples/profiles/carmaker_with_testrun_example.json`](../examples/profiles/carmaker_with_testrun_example.json).
Replace the name with a TestRun of your project. For a first test without the
wheel, use `"wheel": "MOCK"`.

| `testrun_name` | `auto_start` | What you do in CarMaker |
|---|---|---|
| set | `true` (default) | Nothing; the TestRun is loaded and started |
| set | `false` | Start the loaded TestRun |
| `null` (default) | has no effect | Load and start a TestRun, before or after starting the program |

All fields of `carmaker_adapter` are listed in the
[run profile reference](../config/run_profile/README.md).

## TestRun names and paths

- TestRuns are text files **without a file extension**. Do not add `.xml` or
  `.txt`. The first line starts with `#INFOFILE`.
- Use a name inside the TestRun folder of the open CarMaker project, such as
  `Folder/MyTestRun`, or an absolute path such as
  `C:/path/to/repo/studies/Kubacki/testrun/City_QuadOnRoad_GoLeft`. The study
  profiles use absolute paths.
- Use `/`, also in Windows paths.
- These characters are not allowed: `;` `[` `]` `{` `}` `$` `"` `\` and line
  breaks. Spaces are allowed.

An absolute path only locates the TestRun file. CarMaker still needs the roads,
vehicles and other files that the TestRun refers to.

Check which value the program will use:

```bash
python -c "from config.run_profile import load_profile; print(load_profile('my_profile.json').carmaker_adapter)"
```

## What happens at startup

```bash
python main.py --profile my_profile.json
```

1. The profile is loaded and validated.
2. The program connects to CarMaker and sends `LoadTestRun "<testrun_name>"`.
3. It subscribes to the CarMaker quantities it needs and waits up to about 5 s
   for a first status. If none arrives, it logs an error and continues.
4. It starts the wheel. **The wheel moves briefly left and right; keep your
   hands clear.** Then it connects the seat relay and the audio, if enabled.
5. If `auto_start` is `true`, it turns the wheel slowly to the centre, see
   [`infrastructure/hardware/README.md`](../infrastructure/hardware/README.md#movement-at-startup).
   Without `testrun_name` or with `auto_start: false` it skips this step, because the
   simulation may already be running.
6. If `auto_start` is `true`, it waits `auto_start_delay_s` and sends
   `StartSim`.
7. The control loop starts. Until the simulation runs, the system stays in
   `INIT` and applies no steering force. Then it changes to
   `AUTOMATED_DRIVING`, or to the state set in `orchestrator.post_init_state`.

When the simulation ends, the run is saved and the program keeps waiting. Start
the TestRun again in CarMaker to record another run; the automatic start happens
only once per program start. End the program with Ctrl+C.

## Error messages

| Message | Cause | What to do |
|---|---|---|
| `Failed to build system: No module named 'pycarmaker'` | `pycarmaker` is not installed | Run `setup.bat` and use its `.venv` |
| `Failed to build system: expected an indented block ... (CarMaker.py, ...)` | `pycarmaker` was patched twice, by the `setup.bat` of version 1.0.0 | Run the current `setup.bat` again |
| `Failed to build system: [WinError 10061] ...` (connection refused) | Nothing listens on port 16660 | Start CarMaker with the command port; compare the port with `config/carmaker_config.py` |
| `Failed to build system: testrun_name contains forbidden characters: ...` | Usually a `\` in the path | Use `/` |
| `Failed to build system: Failed to load TestRun '...': ...` | CarMaker reported an error | Check name and path; load the TestRun by hand in CarMaker to see the problem |
| `CarMaker stream did not provide a valid SimStatus after 50 attempts ...` | Connected, but no valid status was received, for example because the simulation is paused | Check the state of CarMaker |
| `Failed to start simulator: Failed to start simulation: ...` | CarMaker rejected `StartSim` | Start the TestRun by hand in CarMaker to see the problem |

`Failed to build system` ends the program before the test movement of the wheel.
`Failed to start simulator` comes after the wheel has been started and centred; the
program then shuts everything down.

## Troubleshooting

**No error, but the wrong or no TestRun is loaded.** The platform recognises a
failure only if the answer from CarMaker contains the word "error" or "failed".
Look at the CarMaker window to confirm which TestRun is loaded.

**The system stays in `INIT`.** The simulation is not running. With
`auto_start: false` or `testrun_name: null`, start it in CarMaker.

**The simulation starts and stops at once.** Run the TestRun in CarMaker without
the platform. If it also stops there, the TestRun or a file it needs is the
problem. For the study TestRuns see the list of required files in
[`studies/README.md`](../studies/README.md).

## Source code

| File | Contents |
|---|---|
| `infrastructure/simulator/carmaker/carmaker_connection.py` | Connect, load and start the TestRun |
| `application/control_loop.py` | Startup order (`ControlLoop.run`) |
| `config/run_profile/carmaker_adapter_config.py` | Profile fields |
| `config/carmaker_config.py` | Host, port and CarMaker quantities |
