import os
import sys
import unittest
from types import SimpleNamespace

ROOT = os.path.dirname(os.path.dirname(__file__))
sys.path.insert(0, os.path.join(ROOT, "src"))

from control.commands import MotionCommand
from control.differential_drive import (
    DifferentialDriveMixer,
    body_twist_to_wheel_qpps,
    wheel_qpps_to_body_twist,
)
from control.teleop import GamepadTeleopPolicy
from drivers.controller import ControllerState
from robot_model import ENCODER_COUNTS_PER_METER, TRACK_WIDTH_METERS


class GamepadTeleopPolicyTest(unittest.TestCase):
    def test_deadman_released_returns_zero_motion(self):
        policy = GamepadTeleopPolicy(left_stick_deadzone=0.15)
        state = SimpleNamespace(left_stick_y=-1.0, left_stick_x=0.5, rb=False)

        self.assertEqual(policy.motion_from_state(state), MotionCommand(0.0, 0.0))

    def test_deadman_held_uses_speed_test_sign_conventions(self):
        policy = GamepadTeleopPolicy(left_stick_deadzone=0.15)
        state = SimpleNamespace(left_stick_y=-0.75, left_stick_x=1.0, rb=True)

        self.assertEqual(policy.motion_from_state(state), MotionCommand(0.75, 1.0))

    def test_steering_builds_gently_from_the_deadzone(self):
        policy = GamepadTeleopPolicy(left_stick_deadzone=0.2)
        for stick, turn in ((0.2, 0.0), (0.6, 0.25), (-0.6, -0.25), (-1.0, -1.0)):
            state = SimpleNamespace(left_stick_y=-1.0, left_stick_x=stick, rb=True)
            self.assertAlmostEqual(policy.motion_from_state(state).angular_z, turn)

    def test_two_sticks_turn_with_the_right_stick_only(self):
        policy = GamepadTeleopPolicy(right_stick_deadzone=0.15, two_sticks=True)
        for stick, turn in ((0.1, 0.0), (0.5, 0.5), (-1.0, -1.0)):
            state = SimpleNamespace(left_stick_y=-1.0, left_stick_x=0.8, right_stick_x=stick, rb=True)
            self.assertEqual(policy.motion_from_state(state), MotionCommand(1.0, turn))

    def test_head_uses_the_right_stick_or_the_dpad_and_never_needs_rb(self):
        state = ControllerState(right_stick_x=0.9, right_stick_y=-0.9, dpad_x=-1, dpad_y=1, right_trigger=1.0)
        self.assertEqual(GamepadTeleopPolicy().head_from_state(state), (1, -1, 1))
        self.assertEqual(GamepadTeleopPolicy(two_sticks=True).head_from_state(state), (-1, -1, -1))

    def test_head_ignores_a_stick_that_is_barely_pushed(self):
        state = ControllerState(right_stick_x=0.4, right_stick_y=-0.4, left_trigger=0.4)
        self.assertEqual(GamepadTeleopPolicy().head_from_state(state), (0, 0, 0))

    def test_create_centers_the_head(self):
        state = ControllerState(back=True)
        self.assertEqual(GamepadTeleopPolicy().head_from_state(state), ("center", "center", "center"))

    def test_deadzone_zeroes_small_stick_noise(self):
        policy = GamepadTeleopPolicy(left_stick_deadzone=0.20)
        state = SimpleNamespace(left_stick_y=-0.15, left_stick_x=0.09, rb=True)

        self.assertEqual(policy.motion_from_state(state), MotionCommand(0.0, 0.0))

    def test_turn_scale_reduces_turn_command(self):
        policy = GamepadTeleopPolicy(
            left_stick_deadzone=0.15,
            turn_scale=0.5,
        )
        state = SimpleNamespace(left_stick_y=0.0, left_stick_x=1.0, rb=True)

        self.assertEqual(policy.motion_from_state(state), MotionCommand(0.0, 0.5))


class DifferentialDriveMixerTest(unittest.TestCase):
    def test_arcade_mix_matches_speed_test(self):
        mixer = DifferentialDriveMixer(qpps=1000)

        self.assertEqual(mixer.mix(MotionCommand(0.5, 0.25)).left, 0.75)
        self.assertEqual(mixer.mix(MotionCommand(0.5, 0.25)).right, 0.25)

    def test_mix_clamps_normalized_wheel_commands(self):
        mixer = DifferentialDriveMixer(qpps=1000)

        wheels = mixer.mix(MotionCommand(0.75, 0.75))

        self.assertEqual(wheels.left, 1.0)
        self.assertEqual(wheels.right, 0.0)

    def test_mix_preserves_turn_ratio_when_saturated(self):
        mixer = DifferentialDriveMixer(qpps=1000)

        wheels = mixer.mix(MotionCommand(1.0, 0.5))

        self.assertEqual(wheels.left, 1.0)
        self.assertAlmostEqual(wheels.right, 1.0 / 3.0)

    def test_wheel_speeds_use_normal_and_turbo_caps(self):
        mixer = DifferentialDriveMixer(qpps=2000, speed_scale=0.25, turbo_scale=0.75)

        normal = mixer.to_wheel_speeds(MotionCommand(1.0, 0.0), turbo=False)
        turbo = mixer.to_wheel_speeds(MotionCommand(1.0, 0.0), turbo=True)

        self.assertEqual(normal.left_qpps, 500)
        self.assertEqual(normal.right_qpps, 500)
        self.assertEqual(turbo.left_qpps, 1500)
        self.assertEqual(turbo.right_qpps, 1500)

    def test_positive_left_and_right_qpps_mean_forward(self):
        mixer = DifferentialDriveMixer(qpps=2425, speed_scale=0.25)

        speeds = mixer.to_wheel_speeds(MotionCommand(1.0, 0.0))

        self.assertGreater(speeds.left_qpps, 0)
        self.assertGreater(speeds.right_qpps, 0)

    def test_qpps_output_never_exceeds_configured_cap(self):
        mixer = DifferentialDriveMixer(qpps=2425, speed_scale=0.25)

        speeds = mixer.to_wheel_speeds(MotionCommand(2.0, 2.0))
        cap = int(2425 * 0.25)

        self.assertLessEqual(abs(speeds.left_qpps), cap)
        self.assertLessEqual(abs(speeds.right_qpps), cap)


class BodyTwistKinematicsTest(unittest.TestCase):
    # Rounding each wheel to whole QPPS costs at most half a count, i.e.
    # 0.5 / ENCODER_COUNTS_PER_METER m/s per wheel. Linear_x averages the two
    # wheels, so its error is bounded by that; angular_z divides the wheel
    # difference (error up to one full count) by the track width. Double each
    # bound for comfortable margin.
    LINEAR_DELTA = 1.0 / ENCODER_COUNTS_PER_METER
    ANGULAR_DELTA = 2.0 / (ENCODER_COUNTS_PER_METER * TRACK_WIDTH_METERS)

    def test_round_trip_recovers_body_twist(self):
        for v, w in [(0.5, 0.0), (0.0, 1.0), (0.3, -0.8), (0.25, 0.4)]:
            speeds = body_twist_to_wheel_qpps(v, w)
            recovered = wheel_qpps_to_body_twist(speeds.left_qpps, speeds.right_qpps)
            self.assertAlmostEqual(recovered.linear_x, v, delta=self.LINEAR_DELTA)
            self.assertAlmostEqual(recovered.angular_z, w, delta=self.ANGULAR_DELTA)

    def test_pure_rotation_is_equal_and_opposite(self):
        speeds = body_twist_to_wheel_qpps(0.0, 1.0)

        self.assertEqual(speeds.left_qpps, -speeds.right_qpps)
        self.assertGreater(speeds.right_qpps, 0)

    def test_pure_translation_drives_both_wheels_forward(self):
        speeds = body_twist_to_wheel_qpps(0.5, 0.0)

        self.assertEqual(speeds.left_qpps, speeds.right_qpps)
        self.assertGreater(speeds.left_qpps, 0)


if __name__ == "__main__":
    unittest.main()
