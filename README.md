# dil-takeover-platform

A Python research platform for driving-simulator experiments on automated
driving and driver takeovers. It couples a steering wheel to a driving
simulation without a mechanical link ("steer-by-wire").

## Project overview

The platform connects a Fanatec wheel, or any other wheel that SDL2 can read,
to the driving simulation IPG CarMaker. While the car drives itself, a motor
torque turns the wheel along with the automation. When the driver steers against
it, brakes or presses the accelerator fully, the platform detects the takeover
and hands over steering and pedals.

- **Control loop:** one loop at 100 Hz (`SystemConfig.LOOP_HZ`) reads all inputs,
  decides who is driving, and writes steering, pedal and torque commands.
  Missed deadlines are counted, because neither Python nor Windows is a hard
  real-time system.
- **Backends:** real wheel or mock wheel, CarMaker or mock simulator. With both
  mocks, everything runs on a laptop without hardware.
- **Control:** a PID controller turns the wheel during automated driving, and a
  steering-feel model computes the wheel torque during manual driving.
- **Safety:** takeover detection, a watchdog with nine fault categories and an
  emergency-stop button run in every cycle.
- **Data:** every run is saved to its own directory under `runs/`. Tools compute
  key figures (KPIs) and plots from it.

Terms such as takeover, re-engage, DVA or TestRun are explained in the
[glossary](docs/handbook.md#glossary).

## Install

You need Python 3.11 (no other version, see `requires-python` in
`pyproject.toml`) and Git. Clone the repository first:

```bash
git clone https://github.com/Steady123/dil-takeover-platform.git
cd dil-takeover-platform
```

Then choose **one** of the two ways. Both create a virtual environment in
`.venv`.

**Windows, with or without CarMaker:**

```bat
.\setup.bat
.venv\Scripts\activate
```

`setup.bat` creates `.venv` with Python 3.11, installs the project with all
extras, downloads and patches
[`pycarmaker`](https://github.com/gmnvh/pycarmaker) (the CarMaker client, which
is not on PyPI), and runs an import check. `.\setup.bat clean` rebuilds `.venv`
from scratch.

**Any operating system, mock backends only:**

```bash
python3.11 -m venv .venv          # Windows: py -3.11 -m venv .venv
source .venv/bin/activate         # Windows: .venv\Scripts\activate
python -m pip install -e ".[dev,hardware,audio,plotting]"
```

This way does not install `pycarmaker`. Do not leave out the extras: `dev` alone
is not enough for the tests.

Activate `.venv` in every new terminal. All commands in this documentation
assume an active `.venv` and the repository root as the working directory.
Check the installation:

```bash
python --version                  # must print 3.11.x
python -m pytest
```

## First run without hardware

```bash
python main.py
```

**What you should see.** Without a profile, the platform uses the mock wheel and
the mock simulator. It prints a short header and then a status line that updates
in place:

```text
Wheel=MOCK | Sim=MOCK | Steering=SCHEDULED_STEERING_FEEL | Takeover=THRESHOLD | ...
System Online. Running at 100Hz.
[AUTOMATED_DRIVING] dt:0.010s | Tgt: -36.9deg | Whl: -35.7deg | Trq: ...
```

The mock simulator drives at 100 km/h. It waits 2 s and then replays one lane
change of 6 s: the target angle `Tgt` swings between -90 and +90 deg and the
wheel angle `Whl` follows. After that, both stay at zero.

**Stop with Ctrl+C** after about 10 s. The program does not end by itself.
Telemetry is kept in memory and written only

- on a clean stop (Ctrl+C or the automatic shutdown after a persistent fault), or
- when a run segment ends because the simulation stops or pauses.

If you close the terminal window or kill the process, the data that is not yet
written is lost.

**Where the data is.** The run directory appears under `runs/` in the working
directory, for example `runs/20260115_101530__MOCK_MOCK/`. The time in the name
is the time of writing, not the start time.

| File | Contents |
|---|---|
| `telemetry.csv` | One row per control cycle |
| `events.csv` | State changes, takeovers, faults. Only a header line in this first run, because nothing of that kind happens. |
| `run_profile.json` | Profile of the run. [Repeat the run](config/run_profile/README.md#how-profiles-work) with `--profile` and this file |
| `profile.json` | The same settings in a flat layout for the analysis tools |
| `run_metadata.json` | Time, backends, loop frequency, participant and condition label |
| `app.log` | Log messages from the moment of writing onward |

`telemetry.csv` and `events.csv` are write-protected so that recorded data is not
changed by accident. Cycles in the states `INIT` and `IDLE` are not recorded.

**Look at the data.** Replace `<run-dir>` with the name of your directory:

```bash
python -m tools.analysis.compute_kpis runs/<run-dir>/
python -m tools.plots.plot_run runs/<run-dir>/ all
```

The first command writes `kpis.json` into the run directory, the second writes
PNG files into its `plots/` folder. Plots about takeovers stay mostly empty for
this run. To record a takeover without hardware, continue with
[`examples/README.md`](examples/README.md#a-takeover-without-hardware).

## Change settings with a profile

A profile is a JSON file with the settings of a run. It only needs the fields
that differ from the defaults. Save this as `my_profile.json`:

```json
{
  "simulators": {
    "mock": {
      "maneuver": "SINE",
      "amplitude_deg": 30.0
    }
  }
}
```

```bash
python main.py --profile my_profile.json
```

JSON files in the repository root are ignored by Git, so personal profiles stay
local. `python main.py --dump-default-profile` prints all fields with their
defaults. Ready-made profiles are listed in
[`examples/README.md`](examples/README.md), all fields in
[`config/run_profile/README.md`](config/run_profile/README.md).

## Run with CarMaker or a real wheel

For CarMaker you need:

1. An installation made with `setup.bat`, because it provides `pycarmaker`.
2. CarMaker running **before** you start `main.py`. The platform connects to
   `localhost` on TCP port 16660 (`config/carmaker_config.py`) and stops with
   `Failed to build system` if nothing answers. Ask your lab supervisor how
   CarMaker is started with this port on the lab PC.
3. A scenario (TestRun). Start it in CarMaker yourself, or let the profile load
   and start it, see
   [`docs/carmaker_testrun_selection.md`](docs/carmaker_testrun_selection.md).
   Until the simulation runs, the platform waits in state `INIT` and records
   nothing.

For a real wheel, the motor moves the wheel on its own, starting with a short
left-right jolt at program start. Before the first run, read
[`infrastructure/hardware/README.md`](infrastructure/hardware/README.md) (setup)
and [`docs/safety.md`](docs/safety.md) (protective functions and limits), and
have the setup checked by your lab supervisor.

## Reading order

| Step | Read | You learn |
|---|---|---|
| 1 | This file | Install, first run, where things are |
| 2 | [`docs/handbook.md`](docs/handbook.md) | Concepts and glossary |
| 3 | [`docs/system_tour.md`](docs/system_tour.md) | What happens at startup and in one control cycle |
| 4 | [`docs/state_machine.md`](docs/state_machine.md), [`docs/safety.md`](docs/safety.md) | Who is driving when, and what stops the system |
| 5 | The document for your task, see the tables below | Details |

Keep [`docs/quick_reference.md`](docs/quick_reference.md) open while working: it
lists commands, profile fields and fixes for common problems. The complete
document list is [`docs/README.md`](docs/README.md).

## Repository layout

```text
main.py              Entry point (--profile, --dump-default-profile, --participant, --condition)
config/              Hardware and CarMaker constants, run profile (RunProfile)
core/                Shared data: ControlLoopContext, commands, enums
domain/
  algorithms/        PID controller, steering feel, takeover detection
  orchestration/     State machine, blending, pedal and button handling
  primitives/        Small reusable building blocks (debounce, smoothstep, ...)
infrastructure/
  hardware/          SDL2 wheel, force feedback, mock wheel, seat relay
  simulator/         CarMaker adapter and mock simulator
  safety/            Safety watchdog
  telemetry/         Run directories, telemetry and event logging
  audio/             Audio cues and bundled MP3 files
application/         Control loop, assembly of all components, displays
cluster_ui/          Instrument cluster as a web page, Raspberry Pi setup
tools/               Analysis, plots, hardware diagnostics, SURT secondary task
tests/               pytest suite, mirrors the folders above
docs/                Reference documentation
examples/            Run profiles to copy
studies/             Profiles and CarMaker TestRuns of participant studies
setup.bat            Windows setup including pycarmaker
```

`domain/` and `infrastructure/` do not import each other. Both use the shared
types in `core/` and `config/`, and `application/` connects them.

### Where does a change go?

| You want to ... | Put it in | Guide |
|---|---|---|
| add or tune a control algorithm | `domain/algorithms/<kind>/`, `config/run_profile/algorithm_configs.py` | [`docs/extending.md`](docs/extending.md), [`docs/algorithms.md`](docs/algorithms.md) |
| change state or takeover behavior | `domain/orchestration/` | [`docs/state_machine.md`](docs/state_machine.md) |
| support new hardware or a simulator | `infrastructure/hardware/`, `infrastructure/simulator/` | [`docs/extending.md`](docs/extending.md) |
| add a setting to the profile | `config/run_profile/` | [`config/run_profile/README.md`](config/run_profile/README.md) |
| prepare a participant study | `studies/<StudyName>/` | [`studies/README.md`](studies/README.md) |
| share an example profile | `examples/profiles/` | [`examples/README.md`](examples/README.md) |
| add an analysis or plot | `tools/analysis/`, `tools/plots/` | [`tools/README.md`](tools/README.md) |
| keep a one-off test script | `tools/dev_scripts/` | [`tools/dev_scripts/README.md`](tools/dev_scripts/README.md) |

## Contributing

Issues and pull requests are welcome. [`CONTRIBUTING.md`](CONTRIBUTING.md)
describes the workflow and the checks to run before a pull request.

## Releases

Releases are tagged `vMAJOR.MINOR.PATCH` and described in
[`CHANGELOG.md`](CHANGELOG.md). `v1.0.0` is the state documented in a master's
thesis at HM Hochschule München (2026). Later `v1.x` releases build on it and
leave the documented study configuration in `studies/` unchanged.

## License

Released under the [MIT License](LICENSE). Third-party components keep their own
licenses, for example the SURT task in
[`tools/surt_task/`](tools/surt_task/LICENSE) and
[`pycarmaker`](https://github.com/gmnvh/pycarmaker), which `setup.bat` downloads
and which is not part of this repository.
