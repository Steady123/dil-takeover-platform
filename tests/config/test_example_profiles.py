"""Every JSON file in ``examples/`` must load and pass profile validation."""

from __future__ import annotations

from pathlib import Path

import pytest

from application.profile_validation import validate_profile
from config.run_profile import load_profile

_EXAMPLES_DIR = Path(__file__).resolve().parents[2] / "examples"
_EXAMPLE_PROFILES = sorted(_EXAMPLES_DIR.rglob("*.json"))


def test_example_profiles_are_found() -> None:
    """Guard against an empty parametrisation after a directory move."""
    assert _EXAMPLE_PROFILES


@pytest.mark.parametrize(
    "path",
    _EXAMPLE_PROFILES,
    ids=lambda path: path.relative_to(_EXAMPLES_DIR).as_posix(),
)
def test_example_profile_loads_and_validates(path: Path) -> None:
    """The loader rejects unknown fields; the validator rejects invalid values."""
    validate_profile(load_profile(path))
