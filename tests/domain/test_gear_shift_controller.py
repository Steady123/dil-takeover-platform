"""Tests for manual gear-shift button handling."""

from core.context import ControlLoopContext
from core.enums import SystemState
from core.results import ControlCommand
from domain.orchestration.gear_shift_controller import GearShiftController

RIGHT_UP = 10
RIGHT_DOWN = 6


def _apply(
    controller: GearShiftController,
    ctx: ControlLoopContext,
    *,
    buttons: dict[int, bool] | None = None,
    state: SystemState = SystemState.MANUAL_DRIVING,
) -> ControlCommand:
    """Run one gear-shift controller cycle."""
    ctx.buttons.states = buttons or {}
    cmd = ControlCommand()
    return controller.apply(state, cmd, ctx)


class TestGearShiftController:
    """Validate selector requests and safety gates."""

    def test_no_buttons_leaves_selector_command_empty(self) -> None:
        ctx = ControlLoopContext()
        controller = GearShiftController()

        cmd = _apply(controller, ctx)

        assert cmd.sim_selector_cmd is None

    def test_right_up_requests_drive(self) -> None:
        ctx = ControlLoopContext()
        controller = GearShiftController()

        cmd = _apply(controller, ctx, buttons={RIGHT_UP: True})

        assert cmd.sim_selector_cmd == GearShiftController.DRIVE

    def test_right_down_requests_reverse(self) -> None:
        ctx = ControlLoopContext()
        controller = GearShiftController()

        cmd = _apply(controller, ctx, buttons={RIGHT_DOWN: True})

        assert cmd.sim_selector_cmd == GearShiftController.REVERSE

    def test_buttons_must_be_held_longer_than_one_second_for_park(self) -> None:
        ctx = ControlLoopContext()
        ctx.dt = 0.5
        controller = GearShiftController()

        first = _apply(controller, ctx, buttons={RIGHT_UP: True, RIGHT_DOWN: True})
        second = _apply(controller, ctx, buttons={RIGHT_UP: True, RIGHT_DOWN: True})
        third = _apply(controller, ctx, buttons={RIGHT_UP: True, RIGHT_DOWN: True})

        assert first.sim_selector_cmd is None
        assert second.sim_selector_cmd is None
        assert third.sim_selector_cmd == GearShiftController.PARK

    def test_park_hold_latches_until_buttons_are_released(self) -> None:
        ctx = ControlLoopContext()
        ctx.dt = 1.1
        controller = GearShiftController()

        first = _apply(controller, ctx, buttons={RIGHT_UP: True, RIGHT_DOWN: True})
        second = _apply(controller, ctx, buttons={RIGHT_UP: True, RIGHT_DOWN: True})

        assert first.sim_selector_cmd == GearShiftController.PARK
        assert second.sim_selector_cmd == GearShiftController.PARK

    def test_park_can_go_directly_to_drive_and_reverse(self) -> None:
        drive_ctx = ControlLoopContext()
        drive_ctx.sim.selector_ctrl = GearShiftController.PARK
        drive_ctx.sim.vehicle_speed = 50.0
        drive_controller = GearShiftController()

        reverse_ctx = ControlLoopContext()
        reverse_ctx.sim.selector_ctrl = GearShiftController.PARK
        reverse_ctx.sim.vehicle_speed = 50.0
        reverse_controller = GearShiftController()

        drive = _apply(drive_controller, drive_ctx, buttons={RIGHT_UP: True})
        reverse = _apply(reverse_controller, reverse_ctx, buttons={RIGHT_DOWN: True})

        assert drive.sim_selector_cmd == GearShiftController.DRIVE
        assert reverse.sim_selector_cmd == GearShiftController.REVERSE

    def test_drive_to_reverse_is_blocked_at_speed(self) -> None:
        ctx = ControlLoopContext()
        ctx.sim.selector_ctrl = GearShiftController.DRIVE
        ctx.sim.vehicle_speed = 1.0
        controller = GearShiftController()

        cmd = _apply(controller, ctx, buttons={RIGHT_DOWN: True})

        assert cmd.sim_selector_cmd is None

    def test_drive_to_reverse_is_allowed_below_one_kmh(self) -> None:
        ctx = ControlLoopContext()
        ctx.sim.selector_ctrl = GearShiftController.DRIVE
        ctx.sim.vehicle_speed = 0.99
        controller = GearShiftController()

        cmd = _apply(controller, ctx, buttons={RIGHT_DOWN: True})

        assert cmd.sim_selector_cmd == GearShiftController.REVERSE

    def test_reverse_to_drive_is_blocked_at_negative_speed(self) -> None:
        ctx = ControlLoopContext()
        ctx.sim.selector_ctrl = GearShiftController.REVERSE
        ctx.sim.vehicle_speed = -1.0
        controller = GearShiftController()

        cmd = _apply(controller, ctx, buttons={RIGHT_UP: True})

        assert cmd.sim_selector_cmd is None

    def test_drive_to_park_is_blocked_at_speed(self) -> None:
        ctx = ControlLoopContext()
        ctx.dt = 1.1
        ctx.sim.selector_ctrl = GearShiftController.DRIVE
        ctx.sim.vehicle_speed = 5.0
        controller = GearShiftController()

        cmd = _apply(controller, ctx, buttons={RIGHT_UP: True, RIGHT_DOWN: True})

        assert cmd.sim_selector_cmd is None

    def test_drive_to_park_is_allowed_below_one_kmh(self) -> None:
        ctx = ControlLoopContext()
        ctx.dt = 1.1
        ctx.sim.selector_ctrl = GearShiftController.DRIVE
        ctx.sim.vehicle_speed = 0.5
        controller = GearShiftController()

        cmd = _apply(controller, ctx, buttons={RIGHT_UP: True, RIGHT_DOWN: True})

        assert cmd.sim_selector_cmd == GearShiftController.PARK

    def test_high_speed_shift_gate_uses_live_selector_sample(self) -> None:
        ctx = ControlLoopContext()
        ctx.dt = 1.1
        ctx.sim.selector_ctrl = GearShiftController.DRIVE
        controller = GearShiftController()

        park_cmd = _apply(controller, ctx, buttons={RIGHT_UP: True, RIGHT_DOWN: True})
        _apply(controller, ctx)
        ctx.sim.vehicle_speed = 5.0
        reverse_cmd = _apply(controller, ctx, buttons={RIGHT_DOWN: True})

        assert park_cmd.sim_selector_cmd == GearShiftController.PARK
        assert reverse_cmd.sim_selector_cmd == GearShiftController.PARK
        assert ctx.strategy_debug["gear_shift_blocked"] == 1.0

    def test_gear_changes_only_apply_on_manual_driving_edges(self) -> None:
        ctx = ControlLoopContext()
        controller = GearShiftController()

        auto_cmd = _apply(
            controller,
            ctx,
            buttons={RIGHT_UP: True},
            state=SystemState.AUTOMATED_DRIVING,
        )
        held_manual_cmd = _apply(controller, ctx, buttons={RIGHT_UP: True})
        _apply(controller, ctx)
        manual_press_cmd = _apply(controller, ctx, buttons={RIGHT_UP: True})

        assert auto_cmd.sim_selector_cmd is None
        assert held_manual_cmd.sim_selector_cmd is None
        assert manual_press_cmd.sim_selector_cmd == GearShiftController.DRIVE

    def test_selector_channel_stays_owned_after_ack_in_manual_driving(self) -> None:
        ctx = ControlLoopContext()
        controller = GearShiftController()

        first = _apply(controller, ctx, buttons={RIGHT_UP: True})
        ctx.sim.selector_ctrl = GearShiftController.DRIVE
        held = _apply(controller, ctx)

        assert first.sim_selector_cmd == GearShiftController.DRIVE
        assert held.sim_selector_cmd == GearShiftController.DRIVE

    def test_selector_channel_releases_on_re_engage_transition(self) -> None:
        ctx = ControlLoopContext()
        controller = GearShiftController()

        _apply(controller, ctx, buttons={RIGHT_UP: True})
        ctx.sim.selector_ctrl = GearShiftController.DRIVE
        _apply(controller, ctx)  # hold active in manual

        released = _apply(controller, ctx, state=SystemState.RE_ENGAGING)

        assert released.sim_selector_cmd is None
