"""Tabbed Plot Launcher: open every plotter in one MATLAB-style tabbed window.

This is the Python/matplotlib equivalent of MATLAB's tabbed figure window.
A single :mod:`tkinter` notebook hosts every plotter as its own tab so
operators can flip between Overview / Steering Control / Steering Feel /
Takeover / Loop Health / KPI Dashboard / Driver Dynamics / FFB Analysis /
Fault Response / Re-Engage Deep without juggling several windows.

The launcher *does not duplicate plotting code*: every plotter module
exposes a ``main(argv)`` entry point that builds its own
:class:`matplotlib.figure.Figure`. The launcher reuses those entry
points and embeds the resulting figures in :class:`FigureCanvasTkAgg`
canvases, so each tab keeps the plotter's own panel layout, shared
X-axes, state-coloured backgrounds and toolbars (zoom, pan, save).

Usage:
    python tools/plots/plot_tabbed.py                          # auto-pick newest run
    python tools/plots/plot_tabbed.py runs/<run-dir>/
    python tools/plots/plot_tabbed.py runs/<run-dir>/telemetry.csv

There is no ``--out`` mode -- the launcher is interactive by definition.
Use the per-plotter scripts (or their ``--out``) for headless batch
rendering. Tests run with the ``Agg`` backend and use
:func:`build_tabs` directly to verify figure construction without
opening a window.

Implementation notes:

* ``plot_takeover_detected`` produces one figure per detected episode;
  the launcher creates one sub-tab per episode (``Takeover ep1``,
  ``ep2``, ...). Runs without takeovers get a placeholder tab.
* Plotters exit early when no active frames are present; their tabs
  are then replaced with a friendly placeholder label so the operator
  still sees that the launcher tried.
* ``plt.show`` is patched to a no-op for the duration of each
  plotter call; the figures are still created via ``plt.subplots``,
  so we can pick them up via ``plt.get_fignums()``.
* The Tk root registers a ``WM_DELETE_WINDOW`` handler and a
  periodic 200 ms wake-up timer. The handler closes every embedded
  figure / canvas / toolbar before tearing down the root so the
  process exits cleanly when the operator clicks the window's "X".
  The wake-up timer forces Tk to yield to the Python interpreter
  every 200 ms which is what makes Ctrl+C deliverable on Windows
  (without it, the Tcl event loop blocks ``SIGINT`` indefinitely).
"""
from __future__ import annotations

import argparse
import importlib
import sys
import tempfile
from collections.abc import Callable
from contextlib import contextmanager
from pathlib import Path

import matplotlib.pyplot as plt

sys.path.append(str(Path(__file__).resolve().parents[2]))

from tools._run_paths import (  # noqa: E402
    TelemetryNotFoundError,
    resolve_telemetry_csv,
)

# Ordered list of (tab label, plotter module name) pairs. The order
# matches the layout requested in the task description and starts with
# the broadest "Overview" view so the launcher opens on a familiar tab.
_PLOTTERS: list[tuple[str, str]] = [
    ("Overview",          "tools.plots.plot_general_view"),
    ("Steering Control",  "tools.plots.plot_steering_control"),
    ("Steering Feel",     "tools.plots.plot_steering_feel"),
    ("Takeover",          "tools.plots.plot_takeover_detected"),
    ("Loop Health",       "tools.plots.plot_loop_health"),
    ("KPI Dashboard",     "tools.plots.plot_kpi_dashboard"),
    ("Driver Dynamics",   "tools.plots.plot_driver_dynamics"),
    ("Scenario (Auto)",   "tools.plots.plot_scenario_auto"),
    ("Scenario (Manual)", "tools.plots.plot_scenario_manual"),
    ("FFB Analysis",      "tools.plots.plot_ffb_analysis"),
    ("Fault Response",    "tools.plots.plot_fault_response"),
    ("Re-Engage Deep",    "tools.plots.plot_re_engage_deep"),
]
_ALWAYS_SAVING_PLOTTER = "tools.plots.plot_fault_response"


# =================================================================
# CLI entry point
# =================================================================

def main(argv: list[str] | None = None) -> int:
    args = _parse_args(list(argv) if argv is not None else sys.argv[1:])

    try:
        filepath = resolve_telemetry_csv(args.path)
    except TelemetryNotFoundError as exc:
        print(str(exc), file=sys.stderr)
        return 1

    # Force the Tk backend for the interactive launcher. We do this in
    # ``main`` (not at module import) so the test suite can exercise
    # :func:`build_tabs` against the ``Agg`` backend without spinning
    # up a display server.
    # Import Tk lazily so the module-level test imports work in
    # environments without a display server.
    try:
        import tkinter as tk
        from tkinter import ttk

        from matplotlib.backends.backend_tkagg import (
            FigureCanvasTkAgg,
            NavigationToolbar2Tk,
        )

        plt.switch_backend("TkAgg")
    except ImportError as exc:  # pragma: no cover - tk is stdlib
        print(f"plot_tabbed: tkinter is required: {exc}", file=sys.stderr)
        return 1
    except Exception as exc:  # pragma: no cover - headless / no display
        print(f"plot_tabbed: cannot initialise Tk backend: {exc}", file=sys.stderr)
        return 1

    tabs = build_tabs(filepath)
    if not tabs:
        print("plot_tabbed: every plotter reported no data; nothing to show.",
              file=sys.stderr)
        return 0

    root = tk.Tk()
    root.title(f"Driving Simulator - Tabbed Plots [{Path(filepath).parent.name}]")
    root.geometry("1500x950")

    notebook = ttk.Notebook(root)
    notebook.pack(fill=tk.BOTH, expand=True)

    # Track every embedded canvas / toolbar / figure so the shutdown
    # helper can tear them down deterministically. Without this, closing
    # the window via "X" leaves orphaned matplotlib figure managers
    # alive and the process can hang waiting for them.
    embedded: list[tuple[object, object, plt.Figure]] = []
    for label, fig, message in tabs:
        frame = ttk.Frame(notebook)
        if fig is None:
            ttk.Label(
                frame, text=message or "(no figure produced)",
                font=("Helvetica", 12), foreground="#666",
            ).pack(expand=True)
        else:
            canvas = FigureCanvasTkAgg(fig, master=frame)
            canvas.draw()
            toolbar = NavigationToolbar2Tk(canvas, frame, pack_toolbar=False)
            toolbar.update()
            toolbar.pack(side=tk.TOP, fill=tk.X)
            canvas.get_tk_widget().pack(side=tk.TOP, fill=tk.BOTH, expand=True)
            embedded.append((canvas, toolbar, fig))
        notebook.add(frame, text=label)

    _install_lifecycle(root, embedded)

    try:
        root.mainloop()
    except KeyboardInterrupt:
        # Operator-initiated abort: fall through to teardown so the
        # process exits 0 instead of dumping a traceback.
        pass
    finally:
        _shutdown_tabs(root, embedded)
    return 0


def _parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description=(
            "Open every plot_*.py figure as a tab in a single Tk window. "
            "With no PATH argument the most recently modified "
            "runs/*/telemetry.csv is used."
        ),
    )
    parser.add_argument(
        "path", nargs="?", default=None,
        help="Run directory (containing telemetry.csv) or CSV file path.",
    )
    return parser.parse_args(argv)


# =================================================================
# Figure collection (used by tests and by main())
# =================================================================

# A tab tuple: (label, figure or None, optional placeholder message).
TabEntry = tuple[str, "plt.Figure | None", str]


def build_tabs(filepath: str | Path) -> list[TabEntry]:
    """Run every plotter against ``filepath`` and collect their figures.

    Each plotter is invoked through its ``main`` entry point so that
    the launcher inherits the same INIT/IDLE filtering, CSV-resolution
    and graceful-degradation behaviour. ``plt.show`` is patched to a
    no-op for the duration of each call so the plotters do not block.

    Args:
        filepath: Telemetry CSV (or run directory) -- forwarded to
            every plotter's CLI as a single positional argument.

    Returns:
        A list of ``(tab_label, figure, message)`` tuples in the order
        defined by :data:`_PLOTTERS`. ``figure`` is ``None`` for
        plotters that returned without producing one (e.g. empty CSV);
        ``message`` then carries a short explanation suitable for a
        placeholder label.
    """
    target = str(filepath)
    tabs: list[TabEntry] = []
    for label, module_name in _PLOTTERS:
        with tempfile.TemporaryDirectory() as scratch:
            # This plotter always saves a file, by default into the run directory.
            # Viewing must not change the recording.
            extra = (
                ["--out", str(Path(scratch) / "fault_response.png")]
                if module_name == _ALWAYS_SAVING_PLOTTER else []
            )
            figs = _collect_figures_for(module_name, [target, *extra])
        if not figs:
            tabs.append((label, None, "no figure produced (empty/idle run?)"))
            continue
        if len(figs) == 1:
            tabs.append((label, figs[0], ""))
        else:
            for idx, fig in enumerate(figs, start=1):
                tabs.append((f"{label} ep{idx}", fig, ""))
    return tabs


def _collect_figures_for(module_name: str, argv: list[str]) -> list[plt.Figure]:
    """Invoke ``module_name.main(argv)`` and return any new figures."""
    module = importlib.import_module(module_name)
    main_fn: Callable[[list[str]], int] = module.main

    before = set(plt.get_fignums())
    with _silenced_show():
        try:
            main_fn(argv)
        except SystemExit as exc:  # pragma: no cover - defensive
            print(
                f"plot_tabbed: {module_name} raised SystemExit({exc.code}); "
                "skipping its tab.",
                file=sys.stderr,
            )
        except Exception as exc:  # pragma: no cover - defensive
            print(
                f"plot_tabbed: {module_name} raised {type(exc).__name__}: "
                f"{exc}; skipping its tab.",
                file=sys.stderr,
            )
    after = set(plt.get_fignums())
    new_nums = sorted(after - before)
    return [plt.figure(num) for num in new_nums]


@contextmanager
def _silenced_show():
    """Patch ``plt.show`` and ``plt.close`` so plotters keep their figures.

    The plotters call ``plt.show`` at the end of their interactive path
    (which would block the Tk main loop) and ``plot_takeover_detected``
    additionally calls ``plt.close`` after each episode. Patching both
    to no-ops while the launcher invokes them keeps the resulting
    figures alive on ``plt`` so we can hand them to
    :class:`FigureCanvasTkAgg`.
    """
    real_show = plt.show
    real_close = plt.close
    plt.show = lambda *a, **kw: None  # type: ignore[assignment]
    plt.close = lambda *a, **kw: None  # type: ignore[assignment]
    try:
        yield
    finally:
        plt.show = real_show  # type: ignore[assignment]
        plt.close = real_close  # type: ignore[assignment]


# =================================================================
# Lifecycle: window-close + Ctrl+C handling
# =================================================================
#
# The reported symptoms ("Ctrl+C does nothing", "have to kill python")
# come from two well-known matplotlib + Tk gotchas:
#
# 1. ``root.mainloop()`` is implemented in C and the Tcl event loop
#    blocks ``SIGINT`` until it yields back to the Python interpreter.
#    On Windows a ``KeyboardInterrupt`` is therefore *delivered* but
#    the handler never runs. The well-established workaround is to
#    install a periodic Tk callback that keeps re-arming itself, which
#    forces Tk to return to Python every ~200 ms.
# 2. Closing a window that hosts ``FigureCanvasTkAgg`` widgets does
#    not by itself release the matplotlib figure manager. The figure
#    backend keeps a reference to the (now destroyed) Tk widget and
#    the process can hang during interpreter shutdown. Calling
#    ``plt.close(fig)`` for every embedded figure breaks that cycle.

def _install_lifecycle(
    root, embedded: list[tuple[object, object, plt.Figure]],
) -> None:
    """Wire WM_DELETE_WINDOW, SIGINT and a 200 ms wake-up timer."""
    # 1. Window-close ("X") -> orderly shutdown.
    root.protocol(
        "WM_DELETE_WINDOW",
        lambda: _shutdown_tabs(root, embedded),
    )

    # 2. SIGINT (Ctrl+C in the launching terminal) -> orderly shutdown.
    #    Schedule via ``root.after`` so the Tk callbacks run on the
    #    main thread.
    import signal

    def _on_sigint(_signum, _frame):
        try:
            root.after(0, lambda: _shutdown_tabs(root, embedded))
        except Exception:  # noqa: BLE001 -- root may already be torn down
            pass

    try:
        signal.signal(signal.SIGINT, _on_sigint)
    except (ValueError, OSError):
        # ``signal.signal`` only works in the main thread; ignore
        # silently otherwise (the WM handler still works).
        pass

    # 3. Periodic wake-up timer so the Python interpreter regains
    #    control every 200 ms. This is what restores Ctrl+C
    #    responsiveness on Windows.
    def _poll() -> None:
        try:
            root.after(200, _poll)
        except Exception:  # noqa: BLE001 -- root has been destroyed
            pass

    root.after(200, _poll)


def _shutdown_tabs(
    root, embedded: list[tuple[object, object, plt.Figure]],
) -> None:
    """Close every embedded figure and tear the Tk root down cleanly.

    Idempotent: calling it twice (e.g. once from the WM handler and
    once from the ``finally`` block in :func:`main`) is safe.
    """
    # Close embedded matplotlib figures first so their backend managers
    # release their hold on the Tk widgets.
    for canvas, toolbar, fig in embedded:
        for cleanup in (
            lambda: canvas.get_tk_widget().destroy(),
            lambda: toolbar.destroy(),
            lambda: plt.close(fig),
        ):
            try:
                cleanup()
            except Exception:  # noqa: BLE001 -- best-effort teardown
                pass
    embedded.clear()

    # Belt-and-braces: drop any remaining figures pyplot still tracks.
    try:
        plt.close("all")
    except Exception:  # noqa: BLE001
        pass

    # ``quit()`` exits the mainloop, ``destroy()`` tears the widget
    # tree down. Order matters -- destroying first triggers spurious
    # callbacks against an already-dead root.
    for cleanup in (root.quit, root.destroy):
        try:
            cleanup()
        except Exception:  # noqa: BLE001
            pass


if __name__ == "__main__":  # pragma: no cover - CLI entry point
    raise SystemExit(main())
