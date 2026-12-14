"""Static checks for cluster UI warning behavior."""

from __future__ import annotations

import re
from pathlib import Path


def _extract_function_body(source: str, function_name: str) -> str:
    start = source.index(f"function {function_name}(")
    brace_start = source.index("{", start)
    depth = 0
    for index in range(brace_start, len(source)):
        char = source[index]
        if char == "{":
            depth += 1
        elif char == "}":
            depth -= 1
            if depth == 0:
                return source[brace_start + 1:index]
    raise AssertionError(f"{function_name} body was not closed")


def test_warning_overlay_uses_backend_warning_latch() -> None:
    """Cluster UI should read backend warning state without local latch logic."""
    repo_root = Path(__file__).resolve().parents[2]
    html = (repo_root / "cluster_ui" / "index.html").read_text(encoding="utf-8")
    warning_body = _extract_function_body(html, "updateWarningView")

    assert re.search(r"warning_triangle_active", warning_body)
    assert "steering_fault_active" not in warning_body
    assert "warning_triangle_max_duration_s" not in warning_body


def test_warning_message_supports_english_and_german_in_both_layouts() -> None:
    """Both cluster layouts should select the warning language from the URL or browser."""
    repo_root = Path(__file__).resolve().parents[2]
    for filename in ("index.html", "index_mirrored.html"):
        html = (repo_root / "cluster_ui" / filename).read_text(encoding="utf-8")

        assert "Take over steering!" in html
        assert "Lenkung übernehmen!" in html
        assert "params.get('lang') || navigator.language" in html
        assert "warningLanguage === 'de' ? 'Lenkung übernehmen!' : 'Take over steering!'" in html
