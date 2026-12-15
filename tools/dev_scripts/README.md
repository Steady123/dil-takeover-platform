# tools/dev_scripts

Scripts for manual checks of hardware and simulator connections at the bench.
They need the real device or a running CarMaker, except where noted.

- They are not tested, not run in CI, and may lag behind the platform code.
- Many of them have fixed settings at the top of the file (device index, port,
  output file). Read the file before you start it. Some print German text.
- `write_ffb_sdl2.py` applies force to the wheel. Read the safety notes in
  [`infrastructure/hardware/README.md`](../../infrastructure/hardware/README.md)
  first.

For normal work use the tools in [`tools/README.md`](../README.md), for example
`discover_hardware.py` to find devices and `relay_selftest.py` for the seat
vibration relay.

| Script | Needs | Purpose |
|---|---|---|
| `scan_sdl2.py` | SDL2 device | List the connected SDL2 devices and watch their input |
| `check_sdl_range.py` | SDL2 device | Show the axis range of the wheel |
| `read_wheel_info_saving.py` | SDL2 device | Record angle and filtered speeds to `sdl2_wheel_telemetry.csv` |
| `plot_data.py` | That CSV | Plot `sdl2_wheel_telemetry.csv`. Does not read `telemetry.csv` of a run. |
| `write_ffb_sdl2.py` | SDL2 wheel | Force-feedback spring test. Runs until Ctrl+C. |
| `audio_cue_lab.py` | Loudspeaker | Play the audio cues, see below |
| `cluster_demo.py` | Browser | Send synthetic data to `cluster_ui/index.html` on `ws://127.0.0.1:8765`. No simulator needed. |
| `monitor_carmaker_sim_status.py` | CarMaker | Show changes of the CarMaker `SimStatus`. Options: `--host`, `--port`, `--duration`, `--rate`, `--raw` |
| `pycarmaker_read_test.py` | CarMaker | Connection test with latency samples |
| `pycarmaker_wrapper_test.py` | CarMaker | Latency measurements of the pycarmaker connection |
| `pycarmaker_jitter_diagnostic.py` | CarMaker | Timing jitter of the connection |
| `dva_read_write_test.py` | CarMaker | Read and write quantities through CarMaker direct variable access (DVA), results as CSV |
| `dva_analyze_results.py` | Those CSVs | Plot `dva_test_separate.csv` and `dva_test_shared.csv` |

## audio_cue_lab.py

Run it from the repository root. The platform must be installed with the `audio`
extra (see the root [`README.md`](../../README.md)).

```bash
python tools/dev_scripts/audio_cue_lab.py --scenario mixed
python tools/dev_scripts/audio_cue_lab.py --scenario indicator --indicator-file C:/audio/tick.mp3
python tools/dev_scripts/audio_cue_lab.py --scenario fault --fault-file C:/audio/warning.mp3 --duration-s 5
```

| Scenario | Sound |
|---|---|
| `indicator` | Repeated indicator ticks |
| `fault` | One warning when the fault starts |
| `mixed` (default) | Indicator ticks and one warning |

Only MP3 files are supported. Without `--indicator-file` and `--fault-file` the
script plays `indicator_tick.mp3` and `fault_warning.mp3` from
`infrastructure/audio/`. The default duration is 8 s.
