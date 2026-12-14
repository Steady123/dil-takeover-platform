"""Test CarMaker TestRun loading configuration."""
from __future__ import annotations

import pytest

from application.profile_validation import validate_profile
from config.run_profile import RunProfile
from config.run_profile.carmaker_adapter_config import CarMakerAdapterConfig
from config.run_profile.profile_io import dumps_profile, profile_from_mapping


class TestCarMakerAdapterConfig:
    """Test CarMakerAdapterConfig testrun fields."""

    def test_default_values(self):
        """Verify default values for testrun fields."""
        cfg = CarMakerAdapterConfig()
        assert cfg.testrun_name is None
        assert cfg.auto_start is True
        assert cfg.auto_start_delay_s == 5.0
        assert cfg.worker_sleep_s == 0.001
        assert cfg.warmup_reads == 3

    def test_custom_testrun_name(self):
        """Verify custom testrun_name can be set."""
        cfg = CarMakerAdapterConfig(testrun_name="Maneuvers/MyScenario")
        assert cfg.testrun_name == "Maneuvers/MyScenario"
        assert cfg.auto_start is True

    def test_auto_start_disabled(self):
        """Verify auto_start can be disabled."""
        cfg = CarMakerAdapterConfig(
            testrun_name="Maneuvers/Test",
            auto_start=False
        )
        assert cfg.testrun_name == "Maneuvers/Test"
        assert cfg.auto_start is False


class TestProfileIOWithTestRun:
    """Test profile JSON serialization/deserialization with testrun fields."""

    def test_profile_json_with_testrun(self):
        """Verify testrun fields are serialized to JSON."""
        import json

        profile = RunProfile()
        profile.carmaker_adapter.testrun_name = "Maneuvers/LaneChange"
        profile.carmaker_adapter.auto_start = True
        profile.carmaker_adapter.auto_start_delay_s = 2.5

        parsed = json.loads(dumps_profile(profile))
        cm = parsed["simulators"]["carmaker_adapter"]
        assert cm["testrun_name"] == "Maneuvers/LaneChange"
        assert cm["auto_start"] is True
        assert cm["auto_start_delay_s"] == 2.5

    def test_profile_json_without_testrun(self):
        """Verify default null testrun is serialized."""
        import json

        profile = RunProfile()
        parsed = json.loads(dumps_profile(profile))
        cm = parsed["simulators"]["carmaker_adapter"]
        assert cm["testrun_name"] is None
        assert cm["auto_start"] is True
        assert cm["auto_start_delay_s"] == 5.0

    def test_load_profile_with_testrun(self):
        """Verify testrun fields can be loaded from JSON."""
        data = {
            "simulators": {
                "carmaker_adapter": {
                    "testrun_name": "Maneuvers/Highway",
                    "auto_start": False,
                    "auto_start_delay_s": 1.5,
                }
            }
        }
        profile = profile_from_mapping(data)
        assert profile.carmaker_adapter.testrun_name == "Maneuvers/Highway"
        assert profile.carmaker_adapter.auto_start is False
        assert profile.carmaker_adapter.auto_start_delay_s == 1.5

    def test_load_profile_testrun_defaults(self):
        """Verify default values when testrun fields are omitted."""
        data = {
            "simulators": {
                "carmaker_adapter": {
                    "worker_sleep_s": 0.002
                }
            }
        }
        profile = profile_from_mapping(data)
        assert profile.carmaker_adapter.testrun_name is None
        assert profile.carmaker_adapter.auto_start is True
        assert profile.carmaker_adapter.auto_start_delay_s == 5.0
        assert profile.carmaker_adapter.worker_sleep_s == 0.002

    def test_load_example_profile_with_testrun(self):
        """Verify the example profile with testrun can be loaded."""
        import json
        from pathlib import Path

        example_path = Path(__file__).parent.parent.parent / "examples" / "profiles" / "carmaker_with_testrun_example.json"
        with open(example_path, encoding='utf-8') as f:
            data = json.load(f)
        profile = profile_from_mapping(data)
        assert profile.carmaker_adapter.testrun_name == "Maneuvers/LaneChange_100kmh"
        assert profile.carmaker_adapter.auto_start is True


def test_negative_auto_start_delay_is_rejected() -> None:
    """Verify auto-start delay cannot be negative."""
    profile = RunProfile()
    profile.carmaker_adapter.auto_start_delay_s = -1.0

    with pytest.raises(ValueError, match="auto_start_delay_s must be non-negative"):
        validate_profile(profile)
