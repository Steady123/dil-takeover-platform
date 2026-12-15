"""Static checks for cluster UI warning behavior."""

from __future__ import annotations

import re

from tests.cluster_ui._cluster_ui_shared import LAYOUT_FILES, extract_function_body, read_layout


def test_warning_overlay_uses_backend_warning_latch() -> None:
    """Cluster UI should read backend warning state without local latch logic."""
    html = read_layout("index.html")
    warning_body = extract_function_body(html, "updateWarningView")

    assert re.search(r"warning_triangle_active", warning_body)
    assert "steering_fault_active" not in warning_body
    assert "warning_triangle_max_duration_s" not in warning_body


def test_warning_message_supports_english_and_german_in_both_layouts() -> None:
    """Both cluster layouts should select the warning language from the URL or browser."""
    for filename in LAYOUT_FILES:
        html = read_layout(filename)

        assert "Take over steering!" in html
        assert "Lenkung übernehmen!" in html
        assert "params.get('lang') || navigator.language" in html
        assert "warningLanguage === 'de' ? 'Lenkung übernehmen!' : 'Take over steering!'" in html
