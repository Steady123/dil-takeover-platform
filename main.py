"""Command-line entry point for the steer-by-wire system."""
from __future__ import annotations

import argparse
import logging
import sys
from pathlib import Path

from application.app_builder import build as build_app
from application.control_loop import ControlLoop
from config import RunProfile
from config.run_profile import dumps_profile, load_profile

logger = logging.getLogger(__name__)


def main(argv: list[str] | None = None) -> int:
    """Build and run the steer-by-wire application."""
    parser = _build_parser()
    args = parser.parse_args(argv)

    if args.dump_default_profile:
        print(dumps_profile(RunProfile()), end="")
        return 0

    try:
        profile = load_profile(args.profile) if args.profile else RunProfile()
        profile_name = args.profile.name if args.profile else "DEFAULT"
    except (OSError, ValueError) as e:
        logger.error("Failed to load run profile: %s", e)
        print(f"Failed to load run profile: {e}", file=sys.stderr)
        return 2

    if args.no_wheel_centering:
        # Before build() so the saved profile.json records the effective value.
        profile.startup_centering.enabled = False

    try:
        components = build_app(
            profile,
            participant_id=args.participant or "",
            condition=args.condition or "",
            profile_name=profile_name,
        )
    except Exception as e:
        logger.exception("Failed to build system")
        print(f"Failed to build system: {e}", file=sys.stderr)
        return 1

    return 0 if ControlLoop(components).run() else 1


def _build_parser() -> argparse.ArgumentParser:
    """Create the command-line parser."""
    parser = argparse.ArgumentParser(description="Run the steer-by-wire application.")
    parser.add_argument(
        "--profile",
        type=Path,
        help="Path to a JSON RunProfile overlay. Omitted fields use defaults.",
    )
    parser.add_argument(
        "--dump-default-profile",
        action="store_true",
        help="Print a complete default RunProfile JSON template and exit.",
    )
    parser.add_argument(
        "--no-wheel-centering",
        action="store_true",
        help="Skip the slow startup centering of the steering wheel.",
    )
    parser.add_argument(
        "--participant",
        type=str,
        default="",
        help="Participant ID stored in run_metadata.json for study tracking.",
    )
    parser.add_argument(
        "--condition",
        type=str,
        default="",
        help="Experimental condition label (e.g. 'with_warning', 'no_warning').",
    )
    return parser


if __name__ == "__main__":
    raise SystemExit(main())
