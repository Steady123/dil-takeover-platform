"""Static checks that both cluster layouts are built from one shared source.

``index.html`` and ``index_mirrored.html`` are thin entry points: they share
every stylesheet and script and differ only by the ``<title>`` and the layout
class on ``<body>``. The page must also keep working when opened from disk
(file://), where ES modules are blocked, so only classic scripts are allowed.
"""

from __future__ import annotations

import re

import pytest

from tests.cluster_ui._cluster_ui_shared import (
    CLUSTER_UI_DIR,
    LAYOUT_FILES,
    layout_script_sources,
    layout_scripts,
    layout_stylesheets,
    read_cluster_file,
    read_layout,
)

_LAYOUT_BODY_CLASS = {"index.html": "layout-standard", "index_mirrored.html": "layout-mirrored"}


def _without_layout_switch(html: str) -> str:
    html = re.sub(r"<title>[^<]*</title>", "<title></title>", html)
    return re.sub(r'<body class="layout-[a-z]+">', "<body>", html)


def test_both_layouts_load_the_same_shared_scripts() -> None:
    """A fix in any script reaches both layouts, so the logic cannot drift."""
    standard, mirrored = (layout_script_sources(filename) for filename in LAYOUT_FILES)

    assert standard
    assert standard == mirrored


def test_both_layouts_load_the_same_stylesheets() -> None:
    """Both layouts share all styles; the mirrored one only adds a body class."""
    standard, mirrored = (layout_stylesheets(filename) for filename in LAYOUT_FILES)

    assert standard
    assert standard == mirrored


def test_layouts_differ_only_by_title_and_body_class() -> None:
    """The markup is shared as well, apart from the minimal layout switch."""
    standard, mirrored = (_without_layout_switch(read_layout(filename)) for filename in LAYOUT_FILES)

    assert standard == mirrored


@pytest.mark.parametrize("filename", LAYOUT_FILES)
def test_layout_sets_its_body_class(filename: str) -> None:
    """Each entry point selects its arrangement with exactly one body class."""
    assert f'<body class="{_LAYOUT_BODY_CLASS[filename]}">' in read_layout(filename)


def test_mirrored_layout_swaps_the_dials() -> None:
    """The mirrored body class moves the pedal dial left and the speed dial right."""
    html = read_layout("index.html")
    layout_css = read_cluster_file("css/layout.css")

    assert 'class="dial-panel speed-panel"' in html
    assert 'class="dial-panel pedal-panel"' in html
    assert html.index("speed-panel") < html.index("scene-panel") < html.index("pedal-panel")
    assert re.search(r"\.layout-mirrored \.pedal-panel \{ order: -1; \}", layout_css)
    assert re.search(r"\.layout-mirrored \.speed-panel \{ order: 1; \}", layout_css)


def test_layout_stylesheet_is_loaded_last() -> None:
    """The narrow-screen media query in layout.css overrides the panel stylesheets."""
    assert layout_stylesheets("index.html")[-1] == "css/layout.css"


def test_referenced_assets_exist_and_none_are_orphaned() -> None:
    """Every css/js file is referenced by the entry points and every reference resolves."""
    referenced = set(layout_stylesheets("index.html")) | set(layout_script_sources("index.html"))
    on_disk = {
        path.relative_to(CLUSTER_UI_DIR).as_posix()
        for folder in ("css", "js")
        for path in (CLUSTER_UI_DIR / folder).iterdir()
    }

    assert referenced == on_disk


def test_scripts_are_classic_scripts_in_dependency_order() -> None:
    """ES modules are blocked on file://, so all scripts share the global Cluster namespace."""
    scripts = layout_scripts("index.html")
    sources = layout_script_sources("index.html")

    assert all(script.get("type") in (None, "text/javascript") for script in scripts)
    assert sources[0] == "js/config.js"
    assert sources[-1] == "js/main.js"
    for source in sources:
        code = read_cluster_file(source)
        assert not re.search(r"^\s*(import|export)\b", code, re.MULTILINE), source
        assert "window.Cluster" in code, source
