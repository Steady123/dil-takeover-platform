# tools/dev_scripts

Small scripts for manual checks at the bench. They are not tested, not run in CI,
and may lag behind the platform code. Some have fixed settings at the top of the
file (device index, port), so read a script before you start it. Run them from the
repository root.

| Script | Needs | Purpose |
|---|---|---|
| `cluster_demo.py` | Browser | Send synthetic data to `cluster_ui/index.html` on `ws://127.0.0.1:8765`. No simulator needed. |
| `audio_cue_lab.py` | Loudspeaker, `audio` extra | Play the audio cues, see below |
| `monitor_carmaker_sim_status.py` | CarMaker | Show changes of the CarMaker `SimStatus`. Options: `--host`, `--port`, `--duration`, `--rate`, `--raw` |
| `write_ffb_sdl2.py` | SDL2 wheel | Force-feedback spring test. Runs until Ctrl+C. |

`write_ffb_sdl2.py` applies force to the wheel. Read the safety notes in
[`infrastructure/hardware/README.md`](../../infrastructure/hardware/README.md) first.

## audio_cue_lab.py

Install the platform with the `audio` extra first, see the root
[`README.md`](../../README.md).

```bash
python tools/dev_scripts/audio_cue_lab.py --scenario mixed
python tools/dev_scripts/audio_cue_lab.py --scenario fault --fault-file C:/audio/warning.mp3 --duration-s 5
```

| Scenario | Sound |
|---|---|
| `indicator` | Repeated indicator ticks |
| `fault` | One warning when the fault starts |
| `mixed` (default) | Indicator ticks and one warning |

`--indicator-file` and `--fault-file` take MP3 files only. Without them the script
plays `indicator_tick.mp3` and `fault_warning.mp3` from `infrastructure/audio/`. The
default duration is 8 s.

## Other questions

| Question | Use |
|---|---|
| Which SDL2 devices are connected? | `python tools/hardware/discover_hardware.py`, see [`tools/README.md`](../README.md#discover_hardware) |
| Which range does each axis of device N have? | `python tools/hardware/discover_hardware.py --device N --duration 15` |
| How old are the CarMaker data and commands in a run? | `python tools/plots/plot_loop_health.py RUN`, columns `sim_age_ms`, `sim_cmd_queue_age_ms` and `sim_snapshot_age_at_cmd_ms` |
| Does the control loop keep its rate? | The same plot, columns `dt_raw` and `loop_miss_rate_pct` |

The tag `v1.0.0` keeps the scripts of finished investigations: SDL2 axis and
velocity filter checks (`scan_sdl2.py`, `check_sdl_range.py`,
`read_wheel_info_saving.py`, `plot_data.py`), pycarmaker latency benchmarks
(`pycarmaker_wrapper_test.py`, `pycarmaker_jitter_diagnostic.py`) and a test of
CarMaker direct variable access (`dva_*.py`).
Show one with `git show v1.0.0:tools/dev_scripts/<name>.py`.
