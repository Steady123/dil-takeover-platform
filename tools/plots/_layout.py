"""Shared matplotlib figure-layout helpers for the ``tools/plots`` plotters."""
from __future__ import annotations

from tools.plots._state_colors import STATE_COLORS

# =================================================================
# Standard figure layout (title + state-color ribbon + spacing)
# =================================================================
#
# Single source of truth for the per-figure header geometry shared by
# every ``tools/plots/plot_*.py`` plotter. Centralising these values keeps
# the bold figure title, the state-color legend ribbon and the gaps
# between subplots visually identical across plots, regardless of how
# many panels each figure stacks.
STANDARD_LAYOUT: dict = {
    "title_y":          0.985,
    "title_fontsize":   13,
    "title_fontweight": "bold",
    "legend_y":         0.965,
    "legend_fontsize":  8,
    "top":              0.93,
    "bottom":           0.05,
    "left":             0.06,
    "right":            0.96,
    "hspace":           0.30,
    "wspace":           0.30,
}


def apply_standard_figure_layout(
    fig,
    *,
    title: str,
    legend_handles: list | None = None,
    top: float | None = None,
    bottom: float | None = None,
    right: float | None = None,
    hspace: float | None = None,
    wspace: float | None = None,
) -> None:
    """Apply the shared header + spacing guideline to ``fig``.

    ``top`` / ``bottom`` overrides exist for figures whose top-row panel
    titles would collide with the legend ribbon (lower ``top``) or whose
    below-axes legends would otherwise be clipped (raise ``bottom``).
    """
    fig.suptitle(
        title,
        y=STANDARD_LAYOUT["title_y"],
        fontsize=STANDARD_LAYOUT["title_fontsize"],
        fontweight=STANDARD_LAYOUT["title_fontweight"],
    )
    if legend_handles:
        handles = list(legend_handles)
        fig.legend(
            handles=handles,
            loc="upper center",
            bbox_to_anchor=(0.5, STANDARD_LAYOUT["legend_y"]),
            ncol=len(handles),
            fontsize=STANDARD_LAYOUT["legend_fontsize"],
            frameon=False,
        )
    fig.subplots_adjust(
        top=STANDARD_LAYOUT["top"] if top is None else top,
        bottom=STANDARD_LAYOUT["bottom"] if bottom is None else bottom,
        left=STANDARD_LAYOUT["left"],
        right=STANDARD_LAYOUT["right"] if right is None else right,
        hspace=STANDARD_LAYOUT["hspace"] if hspace is None else hspace,
        wspace=STANDARD_LAYOUT["wspace"] if wspace is None else wspace,
    )


def safe_legend(ax, **kwargs):
    """Draw ``ax.legend(**kwargs)`` only when labeled artists exist.

    Plotters call ``ax.legend(...)`` after conditionally plotting series;
    on sparse/empty telemetry that emits matplotlib's "No artists with
    labels found" warning. This wrapper silently skips the legend instead.
    Returns the legend, or ``None`` when nothing labeled is present.
    """
    handles, _ = ax.get_legend_handles_labels()
    if not handles:
        return None
    return ax.legend(**kwargs)


def apply_state_background(
    ax,
    state_blocks: list[tuple[str, float, float]],
    *,
    alpha: float = 0.12,
    colors: dict[str, str] | None = None,
) -> None:
    """Paint ``state_blocks`` as ``axvspan`` behind the data."""
    palette = colors if colors is not None else STATE_COLORS
    for state_name, t_start, t_end in state_blocks:
        color = palette.get(state_name, '#ffffff')
        ax.axvspan(t_start, t_end, color=color, alpha=alpha, lw=0)
    ax.margins(x=0)
