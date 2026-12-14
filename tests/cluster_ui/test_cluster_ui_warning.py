"""Static checks for cluster UI warning behavior."""

from __future__ import annotations

import re

import pytest

from tests.cluster_ui._cluster_ui_shared import (
    LAYOUT_FILES,
    extract_function_body,
    layout_script_sources,
    read_cluster_file,
    read_layout,
)


def test_warning_overlay_uses_backend_warning_latch() -> None:
    """Cluster UI should read backend warning state without local latch logic."""
    warning_body = extract_function_body(read_cluster_file("js/warning.js"), "updateWarningView")

    assert re.search(r"warning_triangle_active", warning_body)
    assert "steering_fault_active" not in warning_body
    assert "warning_triangle_max_duration_s" not in warning_body


def test_warning_message_supports_english_and_german() -> None:
    """The warning language comes from the URL or the browser locale."""
    config_source = read_cluster_file("js/config.js")
    warning_source = read_cluster_file("js/warning.js")

    assert "params.get('lang') || navigator.language" in config_source
    assert "Take over steering!" in warning_source
    assert "Lenkung übernehmen!" in warning_source
    assert "warningLanguage === 'de' ? 'Lenkung übernehmen!' : 'Take over steering!'" in warning_source


@pytest.mark.parametrize("filename", LAYOUT_FILES)
def test_both_layouts_render_the_localised_warning(filename: str) -> None:
    """Each layout has the warning overlay markup and loads the scripts that localise it."""
    html = read_layout(filename)
    scripts = layout_script_sources(filename)

    assert 'id="warning-view"' in html
    assert "Take over steering!" in html
    assert "js/config.js" in scripts
    assert "js/warning.js" in scripts
