# tools/dev_scripts

**Status: manual bring-up diagnostics — not tests, not maintained APIs.**

These scripts were written during hardware/simulator bring-up and are kept as
reference diagnostics for debugging connectivity issues at the bench. They
are:

* run **manually** on a developer machine with the relevant hardware or a
  live CarMaker instance attached,
* **not** executed by CI or the pytest suite,
* **not** part of any supported API surface — they may import private
  helpers, hardcode local paths/ports, and lag behind production code, and
* maintained on a best-effort basis only; fix them when you need them.

| Script | Purpose |
|---|---|
| `scan_sdl2.py`, `check_sdl_range.py`, `read_wheel_info_saving.py`, `write_ffb_sdl2.py` | SDL2 wheel discovery, axis-range and FFB experiments |
| `audio_cue_lab.py` | Manual bench test for runtime audio cues (MP3 only; indicator/fault/mixed scenarios) |
| `pycarmaker_read_test.py`, `pycarmaker_wrapper_test.py`, `pycarmaker_jitter_diagnostic.py` | pycarmaker connectivity, wrapper behaviour and timing-jitter checks against a running CarMaker |
| `dva_read_write_test.py`, `dva_analyze_results.py` | CarMaker DVA read/write latency experiments and offline analysis |
| `monitor_carmaker_sim_status.py` | Live monitor of CarMaker's `SimStatus` quantity (start/pause/stop transitions) |
| `cluster_demo.py` | Feeds the cluster UI (`cluster_ui/index.html`) with synthetic snapshots on `ws://127.0.0.1:8765`, no simulator needed |
| `plot_data.py` | Scratch plotting helper for ad-hoc captures |

For the seat-relay board use the hardware-verified
[`tools/hardware/relay_selftest.py`](../hardware/relay_selftest.py).

For supported analysis tooling use `tools/plots/` and `tools/analysis/`
instead (see [`tools/README.md`](../README.md)).

## `audio_cue_lab.py` quick usage

Run from repo root:

```bash
python3 -m pip install -e ".[audio]"
python3 tools/dev_scripts/audio_cue_lab.py --scenario mixed
python3 tools/dev_scripts/audio_cue_lab.py --scenario indicator --indicator-file C:/tmp/cue.mp3
python3 tools/dev_scripts/audio_cue_lab.py --scenario fault --fault-file C:/tmp/warning.mp3
```

Cues are MP3 only. When `--indicator-file` / `--fault-file` are omitted the
bundled default MP3s in `infrastructure/audio/` (`indicator_tick.mp3` and
`fault_warning.mp3`) are used.

Expected behaviour:

* `indicator`: periodic tick cadence while indicator is active.
* `fault`: single warning burst on fault activation edge.
* `mixed`: indicator cadence followed by a one-shot fault burst.
