"""Shared helpers for the static cluster UI checks."""

from __future__ import annotations

from pathlib import Path

CLUSTER_UI_DIR = Path(__file__).resolve().parents[2] / "cluster_ui"
LAYOUT_FILES = ("index.html", "index_mirrored.html")


def read_layout(filename: str) -> str:
    """Return the source of one cluster layout file."""
    return (CLUSTER_UI_DIR / filename).read_text(encoding="utf-8")


def extract_function_body(source: str, function_name: str) -> str:
    """Return the body of ``function <function_name>(...) { ... }`` without the braces."""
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
