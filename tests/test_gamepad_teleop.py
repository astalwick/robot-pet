import os
import sys
import unittest
import logging
from types import SimpleNamespace
from unittest.mock import patch

ROOT = os.path.dirname(os.path.dirname(__file__))
sys.path.insert(0, os.path.join(ROOT, "src"))

from config.drive_tuning import DriveTuning
from control.differential_drive import body_twist_to_wheel_qpps
from gamepad_teleop import GamepadTeleopRunner, TeleopConfig
from telemetry.paths import DEFAULT_EYES_SOCKET, DEFAULT_HEAD_SOCKET

logging.getLogger("gamepad-teleop").disabled = True


class FakeController:
    def __init__(self, state, connects=True):
        self.state = state
        self.connects = connects
        self.on_disconnect = None
        self.cleaned_up = False
        self.reader_is_alive = True
        self.disconnect_reason = None
        self.powered_off = 0

    def connect(self):
        return self.connects

    def start(self, on_disconnect=None):
        self.on_disconnect = on_disconnect

    def reader_alive(self):
        return self.reader_is_alive

    def power_off(self):
        self.powered_off += 1

    def cleanup(self):
        self.cleaned_up = True


def controller_state(**overrides):
    state = SimpleNamespace(
        left_stick_x=0.0,
        left_stick_y=0.0,
        right_stick_x=0.0,
        right_stick_y=0.0,
        left_trigger=0.0,
        right_trigger=0.0,
        dpad_x=0,
        dpad_y=0,
        a=False,
        b=False,
        x=False,
        y=False,
        lb=False,
        rb=False,
        back=False,
        start=False,
        guide=False,
        left_stick_click=False,
        right_stick_click=False,
        moving=False,
    )
    for name, value in overrides.items():
        setattr(state, name, value)
    return state


def fast_config(**overrides):
    return TeleopConfig(qpps=1000, drive_tuning=DriveTuning(qpps_slew_limit=1000000.0), **overrides)


class FakeHead:
    """robot-head, as the runner's publisher reaches it. It notes what it was told to steer."""

    def __init__(self):
        self.steered = []
        self.taking = True

    def publish(self, socket_path, message):
        if socket_path == DEFAULT_HEAD_SOCKET and self.taking:
            self.steered.append(message["steer"])
        return self.taking


class FakeMotion:
    """Captures published twists, exposing them as the (left, right) qpps they map to."""

    def __init__(self):
        self.twists = []

    def publish(self, twist):
        self.twists.append(twist)

    @property
    def commands(self):
        commands = []
        for twist in self.twists:
            wheels = body_twist_to_wheel_qpps(twist.linear_x, twist.angular_z)
            commands.append((wheels.left_qpps, wheels.right_qpps))
        return commands


class GamepadTeleopRunnerTest(unittest.TestCase):
    def test_raw_target_sent_without_slew(self):
        # Slew now lives in robot-motion; the gamepad sends the raw mixer target.
        state = controller_state(left_stick_y=-1.0, left_stick_x=0.0, rb=True, lb=False)
        controller = FakeController(state)
        motion = FakeMotion()
        sleeps = 0

        def sleep(_seconds):
            nonlocal sleeps
            sleeps += 1
            if sleeps == 1:
                state.lb = True
            elif sleeps == 3:
                runner.request_stop()

        runner = GamepadTeleopRunner(
            TeleopConfig(qpps=1000, drive_tuning=DriveTuning(speed_scale=0.25, turbo_scale=0.75)),
            twist_publisher=motion.publish,
            sleep=sleep,
        )

        runner._run_connected(controller)

        # Full forward: 250 qpps normal, then 750 qpps once turbo (LB) engages — no ramp.
        self.assertEqual(motion.commands[:3], [(250, 250), (750, 750), (750, 750)])

    def test_deadman_release_sends_zero_speed(self):
        state = controller_state(left_stick_y=-1.0, left_stick_x=0.0, rb=True, lb=False)
        controller = FakeController(state)
        motion = FakeMotion()
        sleeps = 0

        def sleep(_seconds):
            nonlocal sleeps
            sleeps += 1
            if sleeps == 1:
                state.rb = False
            else:
                runner.request_stop()

        runner = GamepadTeleopRunner(fast_config(), twist_publisher=motion.publish, sleep=sleep)

        runner._run_connected(controller)

        self.assertIn((250, 250), motion.commands)
        self.assertIn((0, 0), motion.commands)

    def test_two_stick_setting_steers_with_the_right_stick(self):
        state = controller_state(left_stick_x=1.0, right_stick_x=-1.0, rb=True)
        motion = FakeMotion()
        runner = GamepadTeleopRunner(
            TeleopConfig(qpps=1000, drive_tuning=DriveTuning(two_sticks=True)),
            twist_publisher=motion.publish,
            sleep=lambda _seconds: runner.request_stop(),
        )

        runner._run_connected(FakeController(state))

        self.assertEqual(motion.commands[0], (-250, 250))

    def test_head_stops_when_the_controller_is_lost(self):
        controller = FakeController(controller_state(right_stick_x=1.0))
        head = FakeHead()

        def sleep(_seconds):
            controller.on_disconnect()
            runner.request_stop()

        runner = GamepadTeleopRunner(
            fast_config(),
            twist_publisher=FakeMotion().publish,
            controller_factory=lambda: controller,
            sleep=sleep,
            telemetry_publisher=head.publish,
        )

        runner.run_forever()

        self.assertEqual(head.steered, [(1, 0, 0), (0, 0, 0)])

    def test_head_stops_even_when_ros_has_already_shut_down(self):
        head = FakeHead()

        def publish(_twist):
            if runner.stop_requested:
                raise RuntimeError("publisher's context is invalid")

        runner = GamepadTeleopRunner(
            fast_config(),
            twist_publisher=publish,
            controller_factory=lambda: FakeController(controller_state(right_stick_x=1.0)),
            sleep=lambda _seconds: runner.request_stop(),
            telemetry_publisher=head.publish,
        )

        with self.assertRaises(RuntimeError):
            runner.run_forever()

        self.assertEqual(head.steered, [(1, 0, 0), (0, 0, 0)])

    def test_a_held_stick_is_sent_to_the_head_every_time_and_letting_go_once(self):
        controller = FakeController(controller_state(right_stick_x=1.0))
        head = FakeHead()
        sleeps = 0

        def sleep(_seconds):
            nonlocal sleeps
            sleeps += 1
            if sleeps == 2:
                controller.state = controller_state(right_stick_x=0.0)
                head.taking = False     # robot-head misses the stick being let go, so it is sent again
            if sleeps == 3:
                head.taking = True
            if sleeps == 6:
                runner.request_stop()

        runner = GamepadTeleopRunner(
            fast_config(), twist_publisher=FakeMotion().publish, sleep=sleep, telemetry_publisher=head.publish
        )

        runner._run_connected(controller)

        self.assertEqual(head.steered, [(1, 0, 0), (1, 0, 0), (0, 0, 0)])

    def test_idle_controller_goes_quiet_after_one_zero(self):
        # twist_mux hands /cmd_vel to whoever spoke last, so a paired but idle
        # controller must not keep publishing zeros over Nav2.
        state = controller_state(left_stick_y=0.0, left_stick_x=0.0, rb=False, lb=False)
        controller = FakeController(state)
        motion = FakeMotion()
        sleeps = 0

        def sleep(_seconds):
            nonlocal sleeps
            sleeps += 1
            if sleeps == 5:
                runner.request_stop()

        runner = GamepadTeleopRunner(fast_config(), twist_publisher=motion.publish, sleep=sleep)

        runner._run_connected(controller)

        # one zero from the loop, one from the stop on the way out
        self.assertEqual(motion.commands, [(0, 0), (0, 0)])

    def test_holding_a_face_button_sends_a_reaction_to_the_eyes(self):
        sent = []
        now = 0.0

        def sleep(seconds):
            nonlocal now
            now += seconds
            if now > 1:
                runner.request_stop()

        def publish(socket_path, message):
            if socket_path == DEFAULT_EYES_SOCKET:
                sent.append(message)
            return True

        runner = GamepadTeleopRunner(
            fast_config(),
            twist_publisher=FakeMotion().publish,
            sleep=sleep,
            clock=lambda: now,
            telemetry_publisher=publish,
        )
        runner._run_connected(FakeController(controller_state(x=True)))
        self.assertEqual(sent, [{"cmd": "dizzy"}])

    def test_disconnect_sends_zero_speed(self):
        state = controller_state(left_stick_y=-1.0, left_stick_x=0.0, rb=True, lb=False)
        controller = FakeController(state)
        motion = FakeMotion()

        def sleep(_seconds):
            controller.on_disconnect()

        runner = GamepadTeleopRunner(fast_config(), twist_publisher=motion.publish, sleep=sleep)

        runner._run_connected(controller)

        self.assertEqual(motion.commands[-1], (0, 0))

    def test_dead_controller_reader_sends_zero_speed(self):
        state = controller_state(left_stick_y=0.0, left_stick_x=1.0, rb=True, lb=False)
        controller = FakeController(state)
        motion = FakeMotion()
        sleeps = 0

        def sleep(_seconds):
            nonlocal sleeps
            sleeps += 1
            controller.reader_is_alive = False
            controller.disconnect_reason = "controller input reader crashed: fake"
            if sleeps > 2:
                runner.request_stop()

        runner = GamepadTeleopRunner(fast_config(), twist_publisher=motion.publish, sleep=sleep)

        runner._run_connected(controller)

        self.assertIn((250, -250), motion.commands)
        # One zero twist, then silence: robot-motion's deadman takes over.
        self.assertEqual(motion.commands[-1], (0, 0))
        self.assertEqual(motion.commands.count((0, 0)), 1)
        self.assertEqual(runner.drive_state, "controller_lost")

    def test_steady_motion_heartbeats_drive_commands(self):
        state = controller_state(left_stick_y=-1.0, left_stick_x=0.0, rb=True, lb=False)
        controller = FakeController(state)
        motion = FakeMotion()
        sleeps = 0

        def sleep(_seconds):
            nonlocal sleeps
            sleeps += 1
            if sleeps == 2:
                runner.request_stop()

        runner = GamepadTeleopRunner(fast_config(), twist_publisher=motion.publish, sleep=sleep)

        runner._run_connected(controller)

        self.assertGreaterEqual(motion.commands.count((250, 250)), 2)
        self.assertEqual(motion.commands[-1], (0, 0))

    def test_run_forever_waits_for_controller(self):
        state = controller_state(left_stick_y=0.0, left_stick_x=0.0, rb=False, lb=False)
        missing_controller = FakeController(state, connects=False)
        controller = FakeController(state)
        motion = FakeMotion()
        controllers = iter([missing_controller, controller])

        def sleep(_seconds):
            if motion.commands:
                runner.request_stop()

        runner = GamepadTeleopRunner(
            fast_config(),
            twist_publisher=motion.publish,
            controller_factory=lambda: next(controllers),
            sleep=sleep,
        )

        runner.run_forever()

        self.assertFalse(missing_controller.cleaned_up)
        self.assertIn((0, 0), motion.commands)

    def test_turn_publishes_positive_angular_z_for_left_turn(self):
        # Left stick left spins left wheel back / right wheel forward: a left
        # (counterclockwise) turn, which REP-103 reports as positive angular_z.
        state = controller_state(left_stick_y=0.0, left_stick_x=-1.0, rb=True, lb=False)
        motion = FakeMotion()
        runner = GamepadTeleopRunner(
            fast_config(), twist_publisher=motion.publish, sleep=lambda _seconds: runner.request_stop()
        )

        runner._run_connected(FakeController(state))

        self.assertEqual(motion.commands[0], (-250, 250))
        self.assertAlmostEqual(motion.twists[0].linear_x, 0.0)
        self.assertGreater(motion.twists[0].angular_z, 0.0)

    def test_run_connected_heartbeats_connected_gamepad(self):
        state = controller_state()
        controller = FakeController(state)
        motion = FakeMotion()
        published = []
        runner = GamepadTeleopRunner(
            fast_config(),
            twist_publisher=motion.publish,
            sleep=lambda _seconds: runner.request_stop(),
            telemetry_publisher=lambda _socket_path, message: published.append(message) or True,
        )

        runner._run_connected(controller)

        self.assertTrue(any(message.get("source") == "gamepad" and message["connected"] for message in published))
        # the full status too: it carries the sticks and buttons the dashboard's Pilot Inputs card shows
        self.assertTrue(
            any(message.get("source") == "gamepad_teleop" and message["controller"]["connected"] for message in published)
        )

    def in_use_over_time(self, state, changes, controller=None):
        """Run a connected controller on a fake clock. changes maps a time to what the controller does then.
        Returns (time, in_use) for each gamepad message sent."""
        current_time = 0.0
        sent = []

        def sleep(seconds):
            nonlocal current_time
            current_time = round(current_time + seconds, 2)
            for name, value in changes.get(current_time, {}).items():
                setattr(state, name, value)
            if current_time >= 5.0:
                runner.request_stop()

        def publish(_socket_path, message):
            if message.get("source") == "gamepad":
                sent.append((current_time, message["in_use"]))
            return True

        runner = GamepadTeleopRunner(
            fast_config(),
            twist_publisher=lambda _twist: None,
            sleep=sleep,
            clock=lambda: current_time,
            telemetry_publisher=publish,
        )
        runner._run_connected(controller or FakeController(state))
        return sent

    def test_a_connected_controller_nobody_touches_is_not_in_use(self):
        sent = self.in_use_over_time(controller_state(), {})

        self.assertGreater(len(sent), 5)
        self.assertFalse(any(in_use for _sent_at, in_use in sent))

    def test_a_controller_left_alone_is_turned_off(self):
        state = controller_state()
        controller = FakeController(state)

        with patch("gamepad_teleop.CONTROLLER_IDLE_OFF_SECONDS", 3.0):
            self.in_use_over_time(state, {}, controller)

        self.assertEqual(controller.powered_off, 1)  # at 3 s, and not again before 6 s

    def test_using_the_controller_puts_off_turning_it_off(self):
        state = controller_state()
        controller = FakeController(state)

        with patch("gamepad_teleop.CONTROLLER_IDLE_OFF_SECONDS", 3.0):
            self.in_use_over_time(state, {2.5: {"moving": True}, 2.6: {"moving": False}}, controller)

        self.assertEqual(controller.powered_off, 0)

    def test_holding_the_deadman_is_use_said_at_once_and_for_two_seconds_after(self):
        sent = self.in_use_over_time(controller_state(), {0.7: {"rb": True}, 0.8: {"rb": False}})

        self.assertEqual(sent[:3], [(0.0, False), (0.5, False), (0.7, True)])  # not held back for the next heartbeat
        self.assertIn((2.5, True), sent)
        self.assertIn((2.75, False), sent)  # the deadman was last seen held at 0.75

    def test_moving_the_controller_is_use(self):
        sent = self.in_use_over_time(controller_state(), {1.0: {"moving": True}})

        self.assertIn((1.0, True), sent)
        self.assertTrue(sent[-1][1])

    def test_sleep_with_status_updates_publishes_during_retry_sleep(self):
        published = []
        current_time = 0.0

        def clock():
            return current_time

        def sleep(seconds):
            nonlocal current_time
            current_time += seconds

        runner = GamepadTeleopRunner(
            fast_config(),
            twist_publisher=lambda _twist: None,
            sleep=sleep,
            clock=clock,
            telemetry_publisher=lambda _socket_path, message: published.append(message) or True,
        )

        runner._sleep_with_status_updates(1.0)

        self.assertEqual(len(published), 2)
        self.assertEqual(published[0]["source"], "gamepad")
        self.assertFalse(published[0]["connected"])
        self.assertFalse(published[0]["in_use"])
        self.assertEqual(published[1]["drive_status"]["state"], "stopped")

    def test_status_update_carries_controller_and_drive_tuning_to_hub(self):
        # These no longer ride on the DriveCommand, so this publish is the only
        # route for controller state and drive tuning to reach the dashboard.
        state = controller_state()
        controller = FakeController(state)
        published = []
        runner = GamepadTeleopRunner(
            fast_config(),
            twist_publisher=lambda _twist: None,
            telemetry_publisher=lambda _socket_path, message: published.append(message) or True,
        )

        runner._publish_status_update(controller)

        message = published[0]
        self.assertEqual(message["source"], "gamepad_teleop")
        self.assertTrue(message["controller"]["connected"])
        self.assertIn("speed_scale", message["drive_tuning"])


if __name__ == "__main__":
    unittest.main()
