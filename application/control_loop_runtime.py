"""Runtime sidecar bundle owned by :class:`application.control_loop.ControlLoop`."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol

from application.console_display import ConsoleDisplay
from application.run_artefacts import RunArtefactWriter
from config import SystemConfig
from config.run_profile import RunProfile
from core.context import ControlLoopContext
from core.results import ControlCommand
from infrastructure.telemetry.event_logger import EventLogger
from infrastructure.timing import LoopTimer


class DisplaySink(Protocol):
    """Live display sink consumed by the control loop."""

    def update(self, context: ControlLoopContext, command: ControlCommand) -> None:
        """Render one cycle."""
        ...

    def shutdown(self) -> None:
        """Release any resources owned by the display sink."""
        ...


@dataclass
class ControlLoopRuntime:
    """Sidecar collaborators constructed around a control-loop session."""

    display: DisplaySink
    timer: LoopTimer
    event_logger: EventLogger
    artefacts: RunArtefactWriter

    @classmethod
    def for_profile(
        cls,
        profile: RunProfile,
        *,
        display: DisplaySink | None = None,
        participant_id: str = "",
        condition: str = "",
    ) -> ControlLoopRuntime:
        """Create default runtime collaborators for a profile."""
        return cls(
            display=display or ConsoleDisplay(),
            timer=LoopTimer(target_hz=SystemConfig.LOOP_HZ),
            event_logger=EventLogger(
                warning_triangle_enabled=profile.fault_injection.steering.warning_triangle_enabled,
            ),
            artefacts=RunArtefactWriter(
                profile,
                participant_id=participant_id,
                condition=condition,
            ),
        )
