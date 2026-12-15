"""Guards for the documentation: plain ASCII text and links that lead somewhere."""

from __future__ import annotations

import re
from pathlib import Path

import pytest

_ROOT = Path(__file__).resolve().parents[2]
_FOLDERS = ("cluster_ui", "config", "docs", "domain", "examples", "infrastructure", "studies", "tools")
_MARKDOWN = sorted([*_ROOT.glob("*.md"), *(p for name in _FOLDERS for p in (_ROOT / name).rglob("*.md"))])
_ASCII_ONLY = sorted(p for name in ("docs", "examples") for p in (_ROOT / name).rglob("*") if p.suffix in {".md", ".json"})
_LINK = re.compile(r"\]\(([^)\s]+)\)")


def _relative(path: Path) -> str:
    return path.relative_to(_ROOT).as_posix()


@pytest.mark.parametrize("path", _ASCII_ONLY, ids=_relative)
def test_docs_and_examples_are_ascii(path: Path) -> None:
    """Rule from section 8 of the style guide."""
    lines = path.read_text(encoding="utf-8").splitlines()

    assert [number for number, line in enumerate(lines, start=1) if not line.isascii()] == []


@pytest.mark.parametrize("path", _MARKDOWN, ids=_relative)
def test_relative_links_point_to_existing_files(path: Path) -> None:
    """Every relative link must lead to a file or folder of the repository."""
    text = re.sub(r"```.*?```", "", path.read_text(encoding="utf-8"), flags=re.DOTALL)
    targets = [link.split("#")[0] for link in _LINK.findall(text) if "://" not in link]

    assert [target for target in targets if target and not (path.parent / target).exists()] == []
