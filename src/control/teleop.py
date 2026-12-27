"""Gamepad teleop policy that is independent of motor hardware and ROS2."""

import math
from dataclasses import dataclass
from typing import Protocol

from control.commands import MotionCommand


class ControllerStateLike(Protocol):
    left_stick_x: float
    left_stick_y: float
    right_stick_x: float
    right_stick_y: float
    left_trigger: float
    right_trigger: float
    dpad_x: int
    dpad_y: int
    rb: bool
    back: bool


@dataclass(frozen=True)
class GamepadTeleopPolicy:
    """Convert normalized controller state into a Twist-like motion command, and head directions."""

    left_stick_deadzone: float = 0.15
    right_stick_deadzone: float = 0.15
    turn_scale: float = 1.0
    two_sticks: bool = False

    def motion_from_state(self, state: ControllerStateLike) -> MotionCommand:
        if not state.rb:
            return MotionCommand(0.0, 0.0)

        forward = -self._apply_deadzone(state.left_stick_y, self.left_stick_deadzone)
        if self.two_sticks:
            turn = self._apply_deadzone(state.right_stick_x, self.right_stick_deadzone)
        else:
            turn = self._soften_turn(state.left_stick_x)
        return MotionCommand(linear_x=forward, angular_z=turn * self.turn_scale)

    def head_from_state(self, state: ControllerStateLike) -> tuple[int | str, int | str, int | str]:
        """Which way to move the head's pan, roll and tilt: 1 is right, left and up, 0 is stay put."""
        if state.back:  # Create on the PS5 controller
            return "center", "center", "center"
        # Rounding means a stick or trigger counts once it is past halfway.
        roll = round(state.left_trigger) - round(state.right_trigger)
        if self.two_sticks:
            return state.dpad_x, roll, -state.dpad_y
        return round(state.right_stick_x), roll, -round(state.right_stick_y)

    def _soften_turn(self, value: float) -> float:
        """Build steering gently from zero, so a slightly crooked push still drives straight."""
        if abs(value) <= self.left_stick_deadzone:
            return 0.0
        past_deadzone = (abs(value) - self.left_stick_deadzone) / (1.0 - self.left_stick_deadzone)
        return math.copysign(past_deadzone**2, value)

    def _apply_deadzone(self, value: float, deadzone: float) -> float:
        if abs(value) < deadzone:
            return 0.0
        return value
