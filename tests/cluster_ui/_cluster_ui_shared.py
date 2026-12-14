"""Shared helpers for the static cluster UI checks."""

from __future__ import annotations

from html.parser import HTMLParser
from pathlib import Path

CLUSTER_UI_DIR = Path(__file__).resolve().parents[2] / "cluster_ui"
LAYOUT_FILES = ("index.html", "index_mirrored.html")


def read_cluster_file(relative_path: str) -> str:
    """Return the source of one file below ``cluster_ui/``, e.g. ``js/connection.js``."""
    return (CLUSTER_UI_DIR / relative_path).read_text(encoding="utf-8")


def read_layout(filename: str) -> str:
    """Return the source of one cluster layout entry point."""
    return read_cluster_file(filename)


class _AssetCollector(HTMLParser):
    """Collect stylesheet and script references in document order."""

    def __init__(self) -> None:
        super().__init__()
        self.stylesheets: list[str] = []
        self.scripts: list[dict[str, str | None]] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        attributes = dict(attrs)
        if tag == "link" and attributes.get("rel") == "stylesheet":
            self.stylesheets.append(attributes.get("href") or "")
        elif tag == "script":
            self.scripts.append(attributes)


def layout_stylesheets(filename: str) -> list[str]:
    """Return the stylesheet hrefs of a layout entry point in load order."""
    collector = _AssetCollector()
    collector.feed(read_layout(filename))
    return collector.stylesheets


def layout_scripts(filename: str) -> list[dict[str, str | None]]:
    """Return the attributes of every ``<script>`` tag of a layout entry point in load order."""
    collector = _AssetCollector()
    collector.feed(read_layout(filename))
    return collector.scripts


def layout_script_sources(filename: str) -> list[str]:
    """Return the ``src`` of every ``<script>`` tag of a layout entry point in load order."""
    return [script.get("src") or "" for script in layout_scripts(filename)]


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
