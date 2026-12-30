import os
import sys
import logging
import math
import tempfile
import threading
import time
import unittest
from unittest import mock
from collections import deque

ROOT = os.path.dirname(os.path.dirname(__file__))
sys.path.insert(0, os.path.join(ROOT, "src"))

from config.sensors import SafetyConfig, SensorEntry, SensorsConfig
from control.commands import MotionCommand, WheelSpeedCommand
from control.motion_intent import request_motion_intent
from control.differential_drive import wheel_qpps_to_body_twist
from control.safety_gate import Clearances, SafetyState, blocking_reason
from robot_model import TRACK_WIDTH_METERS
from robot_motion import ENCODER_COUNTS_PER_METER, EncoderMove, MotionConfig, MotionRunner

logging.getLogger("robot-motion").disabled = True


class FakeMotor:
    def __init__(self):
        self.commands = []
        self.telemetry_reads = []
        # Encoder positions handed back one per read; once drained the last value
        # repeats, so a stalled move keeps reporting the same counts. (None, None)
        # simulates a recoverable read failure.
        self.positions = deque()
        self.last_position = (0, 0)
        self.position_calls = 0
        self.let_go_with = []

    def set_wheel_speeds(self, left_qpps, right_qpps):
        self.commands.append((left_qpps, right_qpps))
        return True

    def read_wheel_positions(self):
        self.position_calls += 1
        if self.positions:
            self.last_position = self.positions.popleft()
        return self.last_position

    def read_wheel_speeds(self):
        self.telemetry_reads.append("speeds")
        return 100, 100

    def get_battery_voltage(self):
        self.telemetry_reads.append("battery")
        return 11.5

    def get_currents(self):
        self.telemetry_reads.append("currents")
        return 1.0, 1.0

    def read_max_qpps(self):
        return 1000, 1000

    def stop(self):
        pass

    def cleanup(self):
        self.let_go_with.append("cleanup")

    def close(self):
        self.let_go_with.append("close")


def drive_wheels(runner, left_qpps, right_qpps):
    """Feed the runner the /cmd_vel twist that maps to these wheel speeds."""
    runner.on_twist_command(wheel_qpps_to_body_twist(left_qpps, right_qpps))


def encoder_move_should_stop(runner, motor, now, blocked_by=None):
    """One motor-loop tick's worth of encoder handling: read, then judge the move."""
    runner._accumulate_odometry(motor)
    return runner._encoder_move_should_stop(now, blocked_by)


class RobotMotionTest(unittest.TestCase):
    def _runner(self, motor, **config):
        runner = MotionRunner(
            MotionConfig(loop_interval=0.05, **config),
            motor_factory=lambda: motor,
            sleep=lambda _seconds: runner.request_stop(),
            clock=lambda: 0.0,
            telemetry_publisher=lambda *_args: True,
        )
        return runner

    def test_safety_blocks_forward_qpps(self):
        motor = FakeMotor()
        runner = self._runner(motor)
        runner.sensors_config = SensorsConfig(
            safety=SafetyConfig(enabled=True, cliff_trip_above_mm=200),
            sensors=(SensorEntry("cliff_left", "vl53l0x", 0, role="cliff"),),
        )
        runner._sensor_readings = [{"name": "cliff_left", "ok": True, "distance_mm": 300}]
        runner._sensors_live = True
        drive_wheels(runner, 250, 250)

        runner._run_motor_loop(motor)

        self.assertIn((0, 0), motor.commands)

    def test_barrier_clearance_from_the_nav_bridge_blocks_forward(self):
        motor = FakeMotor()
        runner = self._runner(motor)
        runner.sensors_config = SensorsConfig(safety=SafetyConfig(enabled=True))
        runner._sensors_live = True
        runner.on_barrier_clearances(Clearances(0.1, None))
        drive_wheels(runner, 250, 250)

        logging.getLogger("robot-motion").disabled = False  # the module quiets it; this test reads it
        self.addCleanup(setattr, logging.getLogger("robot-motion"), "disabled", True)
        with self.assertLogs("robot-motion", level="INFO") as logs:
            runner._run_motor_loop(motor)

        self.assertIn((0, 0), motor.commands)
        self.assertEqual(runner._last_safety.reason, "barrier_ahead")
        self.assertIn("INFO:robot-motion:safety block on: barrier_ahead", logs.output)
        drive_status = runner._drive_status_payload()
        self.assertEqual(drive_status["last_block"]["reason"], "barrier_ahead")
        self.assertEqual(drive_status["clearances_mm"], {"barrier_ahead": 100})

    def test_safety_disabled_allows_forward(self):
        motor = FakeMotor()
        runner = self._runner(motor)
        runner.sensors_config = SensorsConfig(safety=SafetyConfig(enabled=False))
        runner._sensor_readings = [{"name": "cliff_left", "ok": True, "distance_mm": 300}]
        runner._sensors_live = True
        drive_wheels(runner, 250, 250)

        runner._run_motor_loop(motor)

        self.assertIn((250, 250), motor.commands)

    def test_safety_stale_sensors_remove_forward_motion(self):
        motor = FakeMotor()
        runner = self._runner(motor)
        runner.sensors_config = SensorsConfig(
            safety=SafetyConfig(enabled=True),
            sensors=(SensorEntry("cliff_left", "vl53l0x", 0, role="cliff"),),
        )
        runner._sensors_live = False
        drive_wheels(runner, 250, 250)

        runner._run_motor_loop(motor)

        self.assertIn((0, 0), motor.commands)
        self.assertEqual(runner._last_safety.reason, "sensors_stale")

    def test_motor_commands_are_clamped_to_motion_qpps(self):
        motor = FakeMotor()
        # A huge slew limit lets one tick reach the target, isolating the qpps clamp.
        runner = MotionRunner(
            MotionConfig(qpps=1000, loop_interval=0.05, qpps_slew_limit=10_000_000.0),
            motor_factory=lambda: motor,
            sleep=lambda _seconds: runner.request_stop(),
            clock=lambda: 0.0,
            telemetry_publisher=lambda *_args: True,
        )
        drive_wheels(runner, 999999, -999999)

        runner._run_motor_loop(motor)

        self.assertIn((1000, -1000), motor.commands)

    def test_apply_slew_ramps_toward_target_over_ticks(self):
        # qpps_slew_limit 5000 over a 0.05s tick is 250 qpps per step, so a 600 qpps
        # target is reached over three ticks rather than snapping there at once.
        runner = self._runner(FakeMotor())
        self.assertEqual(runner._apply_slew(600, 600, 0.0).left_qpps, 250)
        self.assertEqual(runner._apply_slew(600, 600, 0.05).left_qpps, 500)
        self.assertEqual(runner._apply_slew(600, 600, 0.10).left_qpps, 600)

    def test_apply_slew_no_slew_snaps_immediately(self):
        # An explicit stop or safety block must halt now, not ramp down.
        runner = self._runner(FakeMotor())
        runner._apply_slew(600, 600, 0.0)
        snapped = runner._apply_slew(0, 0, 0.05, no_slew=True)
        self.assertEqual((snapped.left_qpps, snapped.right_qpps), (0, 0))

    def test_telemetry_reads_rotate_across_publish_ticks(self):
        motor = FakeMotor()
        published = []
        runner = MotionRunner(
            MotionConfig(loop_interval=0.05),
            motor_factory=lambda: motor,
            sleep=lambda _seconds: None,
            clock=lambda: 0.0,
            telemetry_publisher=lambda _socket, message: published.append(message) or True,
        )
        for _index in range(3):
            runner._publish_telemetry(
                {"left_command": 0.1, "right_command": 0.1},
                WheelSpeedCommand(100, 100),
                motor,
                (1000, 1000),
                safety_blocked=False,
                safety_reason=None,
            )

        self.assertEqual(motor.telemetry_reads, ["speeds", "battery", "currents"])
        self.assertEqual(published[0]["source"], "robot_motion")
        self.assertEqual(published[0]["wheels"]["left_actual_qpps"], 100)
        self.assertEqual(published[1]["wheels"]["left_actual_qpps"], 100)
        self.assertEqual(published[1]["motor_battery"]["pack_voltage"], 11.5)
        self.assertEqual(published[2]["wheels"]["left_current_amps"], 1.0)

    def test_motor_reconnect_publishes_fresh_battery_before_retained_voltage(self):
        motor = FakeMotor()
        published = []
        current_time = 0.0

        def clock():
            return current_time

        def sleep(_seconds):
            nonlocal current_time
            current_time += 0.1
            if current_time > 0.15:
                runner.request_stop()

        runner = MotionRunner(
            MotionConfig(loop_interval=0.05, telemetry_interval=0.1),
            motor_factory=lambda: motor,
            sleep=sleep,
            clock=clock,
            telemetry_publisher=lambda _socket, message: published.append(message) or True,
        )
        runner._last_pack_voltage = 10.4
        runner._telemetry_read_slot = 0
        drive_wheels(runner, 100, 100)

        runner._run_motor_loop(motor)

        self.assertEqual(motor.telemetry_reads[0], "battery")
        self.assertEqual(published[0]["motor_battery"]["pack_voltage"], 11.5)

    def _odometry_runner(self, motor):
        return MotionRunner(
            MotionConfig(loop_interval=0.05),
            motor_factory=lambda: motor,
            sleep=lambda _seconds: None,
            clock=lambda: 0.0,
            telemetry_publisher=lambda _socket, _message: True,
        )

    def test_odometry_first_read_sets_baseline_without_distance(self):
        motor = FakeMotor()
        motor.positions.extend([(1000, 1000)])
        runner = self._odometry_runner(motor)

        self.assertTrue(runner._accumulate_odometry(motor))
        payload = runner._odometry_payload()
        self.assertEqual(
            payload,
            {"left_distance_m": 0.0, "right_distance_m": 0.0, "x": 0.0, "y": 0.0, "theta": 0.0},
        )

    def test_odometry_accumulates_signed_per_wheel_distance(self):
        motor = FakeMotor()
        # Baseline, then a spin in place: left forward, right backward.
        motor.positions.extend([(0, 0), (500, -500)])
        runner = self._odometry_runner(motor)

        runner._accumulate_odometry(motor)
        runner._accumulate_odometry(motor)

        payload = runner._odometry_payload()
        self.assertAlmostEqual(payload["left_distance_m"], 500 / ENCODER_COUNTS_PER_METER, places=4)
        self.assertAlmostEqual(payload["right_distance_m"], -500 / ENCODER_COUNTS_PER_METER, places=4)

    def test_odometry_corrects_counter_wraparound(self):
        motor = FakeMotor()
        span = 1 << 32
        # Cross the 32-bit boundary forward: 150 counts of real travel.
        motor.positions.extend([(span - 100, span - 100), (50, 50)])
        runner = self._odometry_runner(motor)

        runner._accumulate_odometry(motor)
        runner._accumulate_odometry(motor)

        payload = runner._odometry_payload()
        self.assertAlmostEqual(payload["left_distance_m"], 150 / ENCODER_COUNTS_PER_METER, places=4)

    def test_odometry_unavailable_until_first_successful_read(self):
        motor = FakeMotor()
        motor.positions.extend([(None, None)])
        runner = self._odometry_runner(motor)

        self.assertFalse(runner._accumulate_odometry(motor))
        self.assertIsNone(runner._odometry_payload())

    def test_odometry_read_failure_rebaselines_without_folding_the_gap(self):
        motor = FakeMotor()
        # Good baseline at 0, drive to 500, then a read fails, then a good read
        # lands far away (1500) — the travel during the gap must be dropped,
        # not folded into one delta that the dashboard would draw as a jump.
        motor.positions.extend([(0, 0), (500, 500), (None, None), (1500, 1500)])
        runner = self._odometry_runner(motor)

        runner._accumulate_odometry(motor)  # baseline
        runner._accumulate_odometry(motor)  # +500
        self.assertFalse(runner._accumulate_odometry(motor))  # failure
        self.assertIsNone(runner._odometry_payload())  # freshness lost

        runner._accumulate_odometry(motor)  # re-baseline at 1500, no delta
        payload = runner._odometry_payload()
        self.assertAlmostEqual(payload["left_distance_m"], 500 / ENCODER_COUNTS_PER_METER, places=4)

    def test_odometry_rebaselines_after_reconnect_without_folding_the_gap(self):
        motor = FakeMotor()
        # Good baseline at 0, drive to 500. Then the RoboClaw reconnects and the
        # next read reports a low count (a reboot reset the counter). The drop
        # must not be diffed against the stale baseline as a huge reverse jump.
        motor.positions.extend([(0, 0), (500, 500), (10, 10)])
        runner = self._odometry_runner(motor)

        runner._accumulate_odometry(motor)  # baseline
        runner._accumulate_odometry(motor)  # +500

        runner._invalidate_odometry_baseline()  # what a reconnect does
        self.assertIsNone(runner._odometry_payload())

        runner._accumulate_odometry(motor)  # re-baseline at 10, no delta
        payload = runner._odometry_payload()
        self.assertAlmostEqual(payload["left_distance_m"], 500 / ENCODER_COUNTS_PER_METER, places=4)

    def test_odometry_straight_move_advances_x_only(self):
        motor = FakeMotor()
        # Baseline at 0, then both wheels forward the same amount: pure forward.
        motor.positions.extend([(0, 0), (500, 500)])
        runner = self._odometry_runner(motor)

        runner._accumulate_odometry(motor)
        runner._accumulate_odometry(motor)

        payload = runner._odometry_payload()
        self.assertAlmostEqual(payload["x"], 500 / ENCODER_COUNTS_PER_METER, places=4)
        self.assertAlmostEqual(payload["y"], 0.0, places=4)
        self.assertAlmostEqual(payload["theta"], 0.0, places=5)

    def test_odometry_in_place_turn_sets_theta_direction(self):
        motor = FakeMotor()
        # Left backward, right forward: the base rotates counterclockwise, so
        # theta is positive in REP-103 and the pose stays near the origin.
        motor.positions.extend([(0, 0), (-500, 500)])
        runner = self._odometry_runner(motor)

        runner._accumulate_odometry(motor)
        runner._accumulate_odometry(motor)

        payload = runner._odometry_payload()
        self.assertGreater(payload["theta"], 0.0)
        self.assertAlmostEqual(payload["x"], 0.0, places=4)
        self.assertAlmostEqual(payload["y"], 0.0, places=4)

    def test_odometry_baseline_invalidation_does_not_jump_pose(self):
        motor = FakeMotor()
        # Drive forward, then invalidate (a reconnect / read gap) and re-baseline.
        # The pose must continue from where it was, not snap back to the origin:
        # the robot did not teleport just because the encoder baseline was reset.
        motor.positions.extend([(0, 0), (500, 500), (1500, 1500)])
        runner = self._odometry_runner(motor)

        runner._accumulate_odometry(motor)  # baseline
        runner._accumulate_odometry(motor)  # +500
        x_before = runner._odometry_payload()["x"]

        runner._invalidate_odometry_baseline()
        runner._accumulate_odometry(motor)  # re-baseline at 1500, no delta

        self.assertAlmostEqual(runner._odometry_payload()["x"], x_before, places=6)

    def test_fresh_twist_drives_wheels(self):
        motor = FakeMotor()
        # A huge slew limit lets the first tick reach the target.
        runner = self._runner(motor, qpps_slew_limit=10_000_000.0)
        runner.sensors_config = SensorsConfig(safety=SafetyConfig(enabled=False))
        runner.on_twist_command(MotionCommand(linear_x=0.2, angular_z=0.0))

        runner._run_motor_loop(motor)

        expected = round(0.2 * ENCODER_COUNTS_PER_METER)
        self.assertIn((expected, expected), motor.commands)

    def test_positive_angular_z_turns_left(self):
        motor = FakeMotor()
        # A huge slew limit lets the first tick reach the target.
        runner = self._runner(motor, qpps_slew_limit=10_000_000.0)
        runner.sensors_config = SensorsConfig(safety=SafetyConfig(enabled=False))
        runner.on_twist_command(MotionCommand(linear_x=0.0, angular_z=1.0))

        runner._run_motor_loop(motor)

        half_track = round(TRACK_WIDTH_METERS / 2 * ENCODER_COUNTS_PER_METER)
        left, right = motor.commands[0]
        self.assertLess(left, 0)
        self.assertGreater(right, 0)
        self.assertEqual((left, right), (-half_track, half_track))

    def test_stale_twist_stops_motor(self):
        motor = FakeMotor()
        current_time = 0.0
        sleeps = 0

        def clock():
            return current_time

        def sleep(_seconds):
            nonlocal current_time, sleeps
            sleeps += 1
            current_time += 0.6
            if sleeps == 2:
                runner.request_stop()

        runner = MotionRunner(
            MotionConfig(loop_interval=0.05, qpps_slew_limit=10_000_000.0),
            motor_factory=lambda: motor,
            sleep=sleep,
            clock=clock,
            telemetry_publisher=lambda *_args: True,
        )
        runner.sensors_config = SensorsConfig(safety=SafetyConfig(enabled=False))
        runner.on_twist_command(MotionCommand(linear_x=0.2, angular_z=0.0))

        runner._run_motor_loop(motor)

        expected = round(0.2 * ENCODER_COUNTS_PER_METER)
        self.assertEqual(motor.commands[:2], [(expected, expected), (0, 0)])

    def test_twist_wheels_payload_is_normalized_by_qpps(self):
        runner = self._runner(FakeMotor())
        runner.on_twist_command(MotionCommand(linear_x=0.1, angular_z=0.0))

        drive = runner._twist_drive_command()

        expected = round(0.1 * ENCODER_COUNTS_PER_METER)
        self.assertEqual((drive.left_qpps, drive.right_qpps), (expected, expected))
        self.assertAlmostEqual(drive.wheels["left_command"], expected / runner.config.qpps)
        self.assertAlmostEqual(drive.wheels["right_command"], expected / runner.config.qpps)
        self.assertTrue(runner._gamepad_active_from_wheels(drive.wheels))

    def test_odometry_state_reports_pose_and_twist_from_encoder_deltas(self):
        motor = FakeMotor()
        current_time = 0.0
        runner = MotionRunner(
            MotionConfig(loop_interval=0.05),
            motor_factory=lambda: motor,
            sleep=lambda _seconds: None,
            clock=lambda: current_time,
            telemetry_publisher=lambda *_args: True,
        )
        counts = round(0.1 * ENCODER_COUNTS_PER_METER)
        motor.positions = deque([(0, 0), (counts, counts)])

        runner._accumulate_odometry(motor)
        current_time = 0.5
        runner._accumulate_odometry(motor)

        pose, twist = runner.odometry_state()
        self.assertAlmostEqual(pose.x, 0.1, places=3)
        self.assertAlmostEqual(twist.linear_x, 0.2, places=2)
        self.assertAlmostEqual(twist.angular_z, 0.0)

    def test_motor_command_failure_records_stop_reason(self):
        motor = FakeMotor()
        motor.set_wheel_speeds = lambda _left, _right: False
        runner = self._runner(motor)
        drive_wheels(runner, 250, 250)

        runner._run_motor_loop(motor)

        self.assertEqual(runner.drive_state, "stopped")
        self.assertEqual(runner.stop_reason, "RoboClaw speed command was not acknowledged")

    def test_motor_command_failure_publishes_stop_reason_while_reconnecting(self):
        motor = FakeMotor()
        motor.set_wheel_speeds = lambda left, right: left == 0 and right == 0
        published = []
        attempts = 0

        def motor_factory():
            nonlocal attempts
            attempts += 1
            if attempts == 2:
                runner.request_stop()
            return motor

        with tempfile.TemporaryDirectory() as tmpdir:
            runner = MotionRunner(
                MotionConfig(
                    loop_interval=0.05,
                    telemetry_subscribe_socket=os.path.join(tmpdir, "sub.sock"),
                            motion_intent_socket=os.path.join(tmpdir, "intent.sock"),
                ),
                motor_factory=motor_factory,
                sleep=lambda _seconds: None,
                clock=lambda: 0.0,
                telemetry_publisher=lambda _socket, message: published.append(message) or True,
            )
            drive_wheels(runner, 250, 250)
            runner._rail_on = True

            runner.run_forever()

        self.assertIn(
            "RoboClaw speed command was not acknowledged",
            [message["drive_status"]["stop_reason"] for message in published],
        )

    def test_connection_loss_mid_intent_fails_it_instead_of_replaying(self):
        # A reconnect resets the encoder baseline and yaw accumulation, so
        # replaying the intent could double the requested travel. The intent
        # must fail instead of restarting from scratch.
        motor = FakeMotor()
        motor.set_wheel_speeds = lambda left, right: left == 0 and right == 0
        completed = []
        current_time = 0.0

        def clock():
            return current_time

        def sleep(_seconds):
            nonlocal current_time
            current_time += 0.1
            if current_time > 2.0:
                runner.request_stop()

        with tempfile.TemporaryDirectory() as tmpdir:
            runner = MotionRunner(
                MotionConfig(
                    loop_interval=0.05,
                    retry_interval=0.1,
                    telemetry_subscribe_socket=os.path.join(tmpdir, "sub.sock"),
                            motion_intent_socket=os.path.join(tmpdir, "intent.sock"),
                ),
                motor_factory=lambda: motor,
                sleep=sleep,
                clock=clock,
                telemetry_publisher=lambda *_args: True,
            )
            runner.intent_executor.start("move", now=0.0, distance_meters=1.0)
            runner.pending_intent_complete = completed.append
            runner._rail_on = True

            runner.run_forever()

        self.assertEqual(completed, [{"ok": False, "error": "roboclaw_connection_lost"}])
        self.assertFalse(runner.intent_executor.is_active())
        self.assertIsNone(runner.encoder_move)

    def test_motion_intent_runs_without_gamepad_drive_command(self):
        motor = FakeMotor()
        completed = []
        current_time = 0.0

        def clock():
            return current_time

        def sleep(_seconds):
            nonlocal current_time
            current_time += 0.1
            if current_time > 1.0:
                runner.request_stop()

        runner = MotionRunner(
            MotionConfig(loop_interval=0.05),
            motor_factory=lambda: motor,
            sleep=sleep,
            clock=clock,
            telemetry_publisher=lambda *_args: True,
        )
        runner.intent_executor.start("move", now=0.0, distance_meters=0.1)
        runner.pending_intent_complete = completed.append
        motor.positions = deque([(0, 0), (50, 50), (100, 100), (200, 200)])

        runner._run_motor_loop(motor)

        self.assertTrue(any(left > 0 and right > 0 for left, right in motor.commands))
        self.assertEqual(len(completed), 1)
        self.assertTrue(completed[0]["ok"])
        self.assertEqual(completed[0]["result"], "completed")
        self.assertIn("traveled_m", completed[0])

    def test_motion_service_starts_parameterized_diagnostic_turn(self):
        motor = FakeMotor()
        completed = []
        runner = self._runner(motor)

        class FakeIntentBridge:
            def take_pending(self):
                return (
                    {
                        "tool": "diagnostic_turn",
                        "direction": "toward_left_wheel",
                        "duration_seconds": 0.5,
                    },
                    completed.append,
                )

        runner.intent_bridge = FakeIntentBridge()

        runner._service_intent_requests(now=1.0)
        command = runner._tick_intent(now=1.1, gamepad_active=False)

        self.assertEqual(command.linear_x, 0.0)
        self.assertLess(command.angular_z, 0.0)

    def _asked_by_voice(self, request, completed, lidar_plugged_in=True):
        """A runner with one voice request just taken, at time 0."""
        runner = self._runner(FakeMotor())
        runner._lidar_plugged_in = lidar_plugged_in

        class FakeIntentBridge:
            def take_pending(self):
                return request, completed.append

        runner.intent_bridge = FakeIntentBridge()
        runner._service_intent_requests(now=0.0)
        return runner

    def test_a_voice_move_holds_still_until_the_lidar_scans(self):
        completed = []
        runner = self._asked_by_voice({"tool": "move", "distance_meters": 0.5}, completed)

        self.assertIsNone(runner._tick_intent(now=0.5, gamepad_active=False))
        self.assertTrue(runner._motion_power_requested())  # which is what wakes the lidar
        self.assertEqual(completed, [])

        runner.on_scan_clearances(Clearances(None, None))  # stamped by the test clock, 0.0
        self.assertGreater(runner._tick_intent(now=0.6, gamepad_active=False).linear_x, 0.0)
        # once it has started, scans going quiet are the safety gate's business
        self.assertGreater(runner._tick_intent(now=5.0, gamepad_active=False).linear_x, 0.0)

    def test_a_voice_move_fails_when_the_lidar_never_scans(self):
        completed = []
        runner = self._asked_by_voice({"tool": "move", "distance_meters": 0.5}, completed)

        self.assertIsNone(runner._tick_intent(now=7.9, gamepad_active=False))
        self.assertEqual(completed, [])
        self.assertIsNone(runner._tick_intent(now=8.0, gamepad_active=False))

        self.assertEqual(completed, [{"ok": False, "error": "lidar_unavailable"}])
        self.assertFalse(runner.intent_executor.is_active())

    def test_a_voice_turn_does_not_wait_for_the_lidar(self):
        turn = {"tool": "diagnostic_turn", "direction": "toward_left_wheel", "duration_seconds": 0.5}
        runner = self._asked_by_voice(turn, [])

        self.assertLess(runner._tick_intent(now=0.1, gamepad_active=False).angular_z, 0.0)

    def test_a_drive_waits_for_the_lidar_only_when_it_goes_forward_or_back(self):
        curve = {"forward_meters_per_second": 0.2, "turn_degrees_per_second": 30, "seconds": 2.0}
        spin = {"forward_meters_per_second": 0, "turn_degrees_per_second": 90, "seconds": 2.0}

        runner = self._asked_by_voice({"tool": "drive", "steps": [spin, curve]}, [])
        self.assertIsNone(runner._tick_intent(now=0.5, gamepad_active=False))

        runner = self._asked_by_voice({"tool": "drive", "steps": [spin]}, [])
        self.assertGreater(runner._tick_intent(now=0.5, gamepad_active=False).angular_z, 0.0)

    def test_a_drive_turns_its_wheels_at_real_speeds(self):
        curve = {"forward_meters_per_second": 0.2, "turn_degrees_per_second": 45, "seconds": 2.0}
        runner = self._asked_by_voice({"tool": "drive", "steps": [curve]}, [], lidar_plugged_in=False)

        command = runner._tick_intent(now=0.5, gamepad_active=False)
        _wheels, left_qpps, right_qpps = runner._target_from_drive_or_intent(runner._intent_only_drive_command(), command)

        # 0.2 m/s is 342 counts a second, and a left turn runs the right wheel faster
        self.assertAlmostEqual((left_qpps + right_qpps) / 2, 0.2 * ENCODER_COUNTS_PER_METER, delta=1)
        self.assertAlmostEqual(right_qpps - left_qpps, math.radians(45) * TRACK_WIDTH_METERS * ENCODER_COUNTS_PER_METER, delta=1)

    def test_safety_ends_a_drive_and_says_what_was_in_the_way(self):
        motor = FakeMotor()
        completed = []
        runner = self._runner(motor)
        runner.sensors_config = SensorsConfig(safety=SafetyConfig(enabled=True))
        runner._sensors_live = True
        runner.on_barrier_clearances(Clearances(0.1, None))
        steps = [{"forward_meters_per_second": 0.2, "turn_degrees_per_second": 30, "seconds": 2.0}]

        class FakeIntentBridge:
            asked = [({"tool": "drive", "steps": steps}, completed.append)]

            def take_pending(self):
                return self.asked.pop() if self.asked else None

            def take_stop(self):
                return False

            def take_cancels(self):
                return []

        runner.intent_bridge = FakeIntentBridge()

        runner._run_motor_loop(motor)

        self.assertEqual(completed, [{"ok": False, "error": "safety_blocked", "blocked_by": "barrier_ahead"}])
        self.assertFalse(runner.intent_executor.is_active())
        self.assertEqual([command for command in motor.commands if command != (0, 0)], [])

    def test_a_voice_move_does_not_wait_for_a_lidar_that_is_unplugged(self):
        runner = self._asked_by_voice({"tool": "move", "distance_meters": 0.5}, [], lidar_plugged_in=False)

        self.assertGreater(runner._tick_intent(now=0.1, gamepad_active=False).linear_x, 0.0)

    def test_the_hub_says_whether_the_lidar_is_plugged_in(self):
        runner = MotionRunner(MotionConfig(), telemetry_publisher=lambda *_args: True)

        for lidar_stale, device_present, plugged_in in ((False, True, True), (False, False, False), (True, True, False)):
            snapshot = {"sources": {"lidar": {"stale": lidar_stale}}, "lidar": {"device_present": device_present}}
            with mock.patch("robot_motion.subscribe", return_value=[snapshot]):
                runner._telemetry_subscribe_loop()
            self.assertEqual(runner._lidar_plugged_in, plugged_in)

    def test_intent_start_and_finish_are_logged(self):
        logging.getLogger("robot-motion").disabled = False
        self.addCleanup(setattr, logging.getLogger("robot-motion"), "disabled", True)
        runner = self._runner(FakeMotor())

        class FakeIntentBridge:
            def take_pending(self):
                return ({"tool": "diagnostic_turn", "direction": "toward_left_wheel", "duration_seconds": 0.5}, lambda _payload: None)

        runner.intent_bridge = FakeIntentBridge()

        with self.assertLogs("robot-motion", level="INFO") as logs:
            runner._service_intent_requests(now=1.0)
            runner._tick_intent(now=1.6, gamepad_active=False)

        self.assertIn(
            "INFO:robot-motion:intent diagnostic_turn started: {'direction': 'toward_left_wheel', 'duration_seconds': 0.5}",
            logs.output,
        )
        self.assertTrue(any("intent diagnostic_turn completed after" in line and "'result': 'completed'" in line for line in logs.output))

    def test_motion_service_starts_parameterized_face_me(self):
        motor = FakeMotor()
        completed = []
        runner = self._runner(motor)

        class FakeIntentBridge:
            def take_pending(self):
                return ({"tool": "face_me", "relative_degrees": 90}, completed.append)

        runner.intent_bridge = FakeIntentBridge()
        runner._sensors_live = True
        runner._imu_yaw = 0.0

        runner._service_intent_requests(now=1.0)
        command = runner._tick_intent(now=1.1, gamepad_active=False)

        self.assertEqual(command.linear_x, 0.0)
        self.assertLess(command.angular_z, 0.0)

    def test_motion_intent_uses_configured_tuning_not_the_gamepad_command(self):
        # An active intent mixes with the motion service's own configured tuning
        # (defaults here), independent of whatever the gamepad sent. (Gamepad
        # tuning no longer rides on the drive command at all.)
        runner = self._runner(FakeMotor())

        _, left_qpps, right_qpps = runner._target_from_drive_or_intent(
            runner._intent_only_drive_command(),
            MotionCommand(linear_x=0.0, angular_z=0.3),
        )

        self.assertEqual(left_qpps, 181)
        self.assertEqual(right_qpps, -181)

    def test_motion_intent_uses_loaded_speed_scale(self):
        # main() forwards the loaded drive tuning into MotionConfig, so a tuned
        # speed_scale changes intent wheel speeds the same way it changes teleop.
        runner = MotionRunner(
            MotionConfig(loop_interval=0.05, speed_scale=0.5),
            motor_factory=lambda: FakeMotor(),
            sleep=lambda _seconds: None,
            clock=lambda: 0.0,
            telemetry_publisher=lambda *_args: True,
        )

        _, left_qpps, right_qpps = runner._target_from_drive_or_intent(
            runner._intent_only_drive_command(),
            MotionCommand(linear_x=0.0, angular_z=0.3),
        )

        self.assertEqual(left_qpps, 363)
        self.assertEqual(right_qpps, -363)

    def test_moving_twist_requests_motor_power(self):
        runner = self._runner(FakeMotor())
        self.assertFalse(runner._motion_power_requested())

        runner.on_twist_command(MotionCommand(linear_x=0.0, angular_z=0.0))
        self.assertFalse(runner._motion_power_requested())

        runner.on_twist_command(MotionCommand(linear_x=0.2, angular_z=0.0))
        self.assertTrue(runner._motion_power_requested())

    def test_a_stick_push_asks_for_the_rail_and_leaves_the_board_alone_until_it_is_on(self):
        calls = 0
        published = []

        def motor_factory():
            nonlocal calls
            calls += 1
            return FakeMotor()

        runner = MotionRunner(
            MotionConfig(loop_interval=0.05, retry_interval=0.05),
            motor_factory=motor_factory,
            sleep=lambda _seconds: runner.request_stop(),
            clock=lambda: 0.0,
            telemetry_publisher=lambda _socket, message: published.append(message) or True,
        )
        runner.on_twist_command(MotionCommand(linear_x=0.2, angular_z=0.0))

        self.assertIsNone(runner._wait_for_roboclaw())
        # a try at a board without power blocks for two seconds, and says nothing meanwhile
        self.assertEqual(calls, 0)
        self.assertTrue(published[0]["drive_status"]["motion_power_requested"])

    def test_wait_for_roboclaw_does_not_probe_without_power_reason(self):
        calls = 0

        def motor_factory():
            nonlocal calls
            calls += 1
            return FakeMotor()

        runner = MotionRunner(
            MotionConfig(loop_interval=0.05, retry_interval=0.05),
            motor_factory=motor_factory,
            sleep=lambda _seconds: runner.request_stop(),
            clock=lambda: 0.0,
            telemetry_publisher=lambda *_args: True,
        )

        self.assertIsNone(runner._wait_for_roboclaw())
        self.assertEqual(calls, 0)

    def test_wait_for_roboclaw_polls_at_loop_rate_when_nothing_asks(self):
        sleeps = []

        def sleep(seconds):
            sleeps.append(seconds)
            runner.request_stop()

        runner = MotionRunner(
            MotionConfig(loop_interval=0.05, retry_interval=1.0),
            motor_factory=FakeMotor,
            sleep=sleep,
            clock=lambda: 0.0,
            telemetry_publisher=lambda *_args: True,
        )

        self.assertIsNone(runner._wait_for_roboclaw())
        # a stick push shorter than a second must not be missed
        self.assertEqual(sleeps, [0.05])

    def test_wait_for_roboclaw_connects_when_the_rail_is_on(self):
        motor = FakeMotor()
        runner = MotionRunner(
            MotionConfig(loop_interval=0.05, retry_interval=0.05),
            motor_factory=lambda: motor,
            sleep=lambda _seconds: runner.request_stop(),
            clock=lambda: 0.0,
            telemetry_publisher=lambda *_args: True,
        )
        runner._rail_on = True

        self.assertIs(runner._wait_for_roboclaw(), motor)
        self.assertEqual(motor.commands, [(0, 0)])

    def test_wait_for_roboclaw_names_a_board_that_does_not_answer(self):
        current_time = 0.0
        seen = []

        def silent_board():
            nonlocal current_time
            current_time += 2.0  # a try at a silent board blocks this long
            raise RuntimeError("RoboClaw did not respond to ReadVersion.")

        def sleep(seconds):
            seen.append((current_time, runner.drive_state, seconds))
            if len(seen) == 3:
                runner.request_stop()

        runner = MotionRunner(
            MotionConfig(loop_interval=0.05, retry_interval=1.0),
            motor_factory=silent_board,
            sleep=sleep,
            clock=lambda: current_time,
            telemetry_publisher=lambda *_args: True,
        )
        runner._rail_on = True

        self.assertIsNone(runner._wait_for_roboclaw())
        # After one failed try the board may still be booting, so it is tried again at once.
        # After that the rail is on but the wall switch is off: say so, and back off.
        self.assertEqual(
            seen,
            [(2.0, "waiting_for_roboclaw", 0.05), (4.0, "roboclaw_silent", 1.0), (6.0, "roboclaw_silent", 1.0)],
        )

    def test_battery_recheck_counts_as_rail_on(self):
        # The battery service powers the rail to re-read a cut-off pack. If motion
        # let the board go then, no voltage would ever come back and a fresh
        # battery would never be noticed.
        snapshot = {"sources": {"motor_rail": {"stale": False}}, "motor_rail": {"state": "recovering"}}
        runner = MotionRunner(MotionConfig(), telemetry_publisher=lambda *_args: True)

        with mock.patch("robot_motion.subscribe", return_value=[snapshot]):
            runner._telemetry_subscribe_loop()

        self.assertTrue(runner._rail_on)

    def test_a_board_whose_rail_went_off_is_let_go_without_another_word(self):
        # Each command to a board without power blocks for two seconds.
        motor = FakeMotor()
        current_time = 0.0
        sleeps = 0

        def sleep(_seconds):
            nonlocal current_time, sleeps
            sleeps += 1
            current_time += 0.1
            if sleeps == 10:
                runner._rail_on = False
            if sleeps == 15:
                runner.request_stop()

        with tempfile.TemporaryDirectory() as tmpdir:
            runner = MotionRunner(
                MotionConfig(
                    loop_interval=0.05,
                    telemetry_subscribe_socket=os.path.join(tmpdir, "sub.sock"),
                    motion_intent_socket=os.path.join(tmpdir, "intent.sock"),
                ),
                motor_factory=lambda: motor,
                sleep=sleep,
                clock=lambda: current_time,
                telemetry_publisher=lambda *_args: True,
            )
            runner._rail_on = True

            runner.run_forever()

        self.assertEqual(motor.commands, [(0, 0)])  # only the check that the board answers, at the start
        self.assertEqual(motor.let_go_with, ["close"])

    def test_idle_motor_loop_stays_open_while_the_rail_is_on(self):
        motor = FakeMotor()
        published = []
        current_time = 0.0
        sleeps = 0

        def clock():
            return current_time

        def sleep(_seconds):
            nonlocal current_time, sleeps
            sleeps += 1
            current_time += 0.1
            if sleeps == 10:
                runner._rail_on = False
            if sleeps == 30:
                runner.request_stop()

        runner = MotionRunner(
            MotionConfig(loop_interval=0.05),
            motor_factory=lambda: motor,
            sleep=sleep,
            clock=clock,
            telemetry_publisher=lambda _socket, message: published.append(message) or True,
        )
        runner._rail_on = True

        self.assertIsNone(runner._run_motor_loop(motor))

        # idle for a second with the rail on: still connected, still reading the board
        self.assertEqual(sleeps, 10)
        self.assertIn("battery", motor.telemetry_reads)
        self.assertTrue(all(message["drive_status"]["roboclaw_ready"] for message in published))
        self.assertEqual(published[0]["motor_battery"]["pack_voltage"], 11.5)

    def test_idle_motor_loop_lets_go_of_a_board_that_stops_answering(self):
        motor = FakeMotor()
        motor.read_wheel_speeds = lambda: (None, None)
        motor.get_battery_voltage = lambda: None
        motor.get_currents = lambda: None
        current_time = 0.0

        def clock():
            return current_time

        def sleep(_seconds):
            nonlocal current_time
            current_time += 0.1
            if current_time > 10.0:
                runner.request_stop()

        runner = MotionRunner(
            MotionConfig(loop_interval=0.05),
            motor_factory=lambda: motor,
            sleep=sleep,
            clock=clock,
            telemetry_publisher=lambda *_args: True,
        )
        runner._rail_on = True

        self.assertEqual(runner._run_motor_loop(motor), "roboclaw_connection_lost")
        self.assertEqual(runner.stop_reason, "RoboClaw stopped answering while idle")
        self.assertLess(current_time, 10.0)

    def test_motion_intent_requests_power_before_waiting_for_roboclaw(self):
        motor = FakeMotor()
        published = []
        completed = []

        def sleep(_seconds):
            runner._rail_on = True  # robot-battery heard the request

        runner = MotionRunner(
            MotionConfig(loop_interval=0.05, retry_interval=0.05),
            motor_factory=lambda: motor,
            sleep=sleep,
            clock=lambda: 0.0,
            telemetry_publisher=lambda _socket, message: published.append(message) or True,
        )
        runner.intent_executor.start("move", now=0.0, distance_meters=0.5)
        runner.pending_intent_complete = completed.append

        self.assertIs(runner._wait_for_roboclaw(), motor)

        self.assertEqual(published[0]["source"], "robot_motion")
        self.assertTrue(published[0]["drive_status"]["motion_power_requested"])
        self.assertFalse(published[0]["drive_status"]["roboclaw_ready"])
        self.assertEqual(motor.commands[0], (0, 0))

    def test_wait_for_roboclaw_restarts_intent_timer_when_motor_becomes_ready(self):
        motor = FakeMotor()
        current_time = 0.0
        attempts = 0

        def clock():
            return current_time

        def sleep(_seconds):
            nonlocal current_time
            current_time += 1.0

        def motor_factory():
            nonlocal attempts
            attempts += 1
            if attempts == 1:
                raise OSError("not ready")
            return motor

        runner = MotionRunner(
            MotionConfig(loop_interval=0.05, retry_interval=1.0),
            motor_factory=motor_factory,
            sleep=sleep,
            clock=clock,
            telemetry_publisher=lambda *_args: True,
        )
        runner.intent_executor.start("express", now=0.0, kind="wiggle")
        runner.pending_intent_complete = lambda _result: None
        runner._rail_on = True

        self.assertIs(runner._wait_for_roboclaw(), motor)
        command = runner._tick_intent(now=1.1, gamepad_active=False)

        self.assertEqual(command.linear_x, 0.0)
        self.assertGreater(command.angular_z, 0.0)

    def test_wait_for_roboclaw_publishes_motion_source_while_waiting(self):
        motor = FakeMotor()
        published = []
        runner = MotionRunner(
            MotionConfig(loop_interval=0.05, retry_interval=0.05),
            motor_factory=lambda: motor,
            sleep=lambda _seconds: runner.request_stop(),
            clock=lambda: 0.0,
            telemetry_publisher=lambda _socket, message: published.append(message) or True,
        )
        drive_wheels(runner, 250, 250)
        runner._rail_on = True

        self.assertIs(runner._wait_for_roboclaw(), motor)

        self.assertEqual(published[0]["source"], "robot_motion")
        self.assertNotIn("drive_tuning", published[0])
        self.assertFalse(published[0]["drive_status"]["roboclaw_ready"])

    def test_stuck_intent_fails_after_wait_timeout(self):
        motor = FakeMotor()
        motor.set_wheel_speeds = lambda _left, _right: False
        completed = []
        current_time = 0.0

        def clock():
            return current_time

        def sleep(_seconds):
            nonlocal current_time
            current_time += 2.0
            if current_time > 12.0:
                runner.request_stop()

        runner = MotionRunner(
            MotionConfig(loop_interval=0.05, retry_interval=2.0, intent_wait_timeout=8.0),
            motor_factory=lambda: motor,
            sleep=sleep,
            clock=clock,
            telemetry_publisher=lambda *_args: True,
        )
        runner.intent_executor.start("express", now=0.0, kind="wiggle")
        runner.pending_intent_complete = completed.append

        self.assertIsNone(runner._wait_for_roboclaw())

        self.assertIn({"ok": False, "error": "roboclaw_unavailable"}, completed)
        self.assertIsNone(runner.pending_intent_complete)
        self.assertFalse(runner.intent_executor.is_active())
        self.assertFalse(runner._motion_power_requested())

    def test_motion_intent_publishes_telemetry_and_reports_completed(self):
        motor = FakeMotor()
        completed = []
        published = []
        current_time = 0.0

        def clock():
            return current_time

        def sleep(_seconds):
            nonlocal current_time
            current_time += 0.1
            if current_time > 0.8:
                runner.request_stop()

        runner = MotionRunner(
            MotionConfig(loop_interval=0.05, telemetry_interval=0.1),
            motor_factory=lambda: motor,
            sleep=sleep,
            clock=clock,
            telemetry_publisher=lambda _socket, message: published.append(message) or True,
        )
        runner.intent_executor.start("express", now=0.0, kind="wiggle")
        runner.pending_intent_complete = completed.append

        runner._run_motor_loop(motor)

        self.assertEqual(completed, [{"ok": True, "result": "completed"}])
        self.assertTrue(published)

    def test_face_me_reports_completion_after_motion_finishes(self):
        motor = FakeMotor()
        completed = []
        current_time = 0.0

        def clock():
            return current_time

        def sleep(_seconds):
            nonlocal current_time
            current_time += 0.1
            # Yaw advances with time so the turn closes its loop on real rotation.
            runner._imu_yaw = min(current_time * 40.0, 32.0)
            runner._imu_yaw_time = current_time
            if current_time > 2.0:
                runner.request_stop()

        runner = MotionRunner(
            MotionConfig(loop_interval=0.05),
            motor_factory=lambda: motor,
            sleep=sleep,
            clock=clock,
            telemetry_publisher=lambda *_args: True,
        )
        runner.intent_executor.start("face_me", now=0.0, relative_degrees=30)
        runner.pending_intent_complete = completed.append
        runner._sensors_live = True
        runner._imu_yaw = 0.0
        runner._imu_yaw_time = 0.0

        runner._run_motor_loop(motor)

        self.assertEqual(completed[0]["ok"], True)
        self.assertEqual(completed[0]["result"], "completed")
        self.assertIn("measured_degrees", completed[0])

    def _move_runner(self, motor, distance, completed):
        runner = self._runner(motor)
        runner.intent_executor.start("move", now=0.0, distance_meters=distance)
        runner.pending_intent_complete = completed.append
        return runner

    def test_encoder_move_snapshots_start_before_checking_travel(self):
        motor = FakeMotor()
        motor.positions = deque([(1000, 1000)])
        completed = []
        runner = self._move_runner(motor, 0.1, completed)

        stopped = encoder_move_should_stop(runner, motor, 0.0)

        self.assertFalse(stopped)
        self.assertEqual(completed, [])
        self.assertEqual(runner.encoder_move.left_start, 1000)
        self.assertEqual(runner.encoder_move.right_start, 1000)

    def test_encoder_move_completes_at_target_travel(self):
        motor = FakeMotor()
        target = 0.1 * ENCODER_COUNTS_PER_METER
        motor.positions = deque([(0, 0), (target, target)])
        completed = []
        runner = self._move_runner(motor, 0.1, completed)

        self.assertFalse(encoder_move_should_stop(runner, motor, 0.0))
        self.assertTrue(encoder_move_should_stop(runner, motor, 0.1))

        self.assertEqual(len(completed), 1)
        self.assertEqual(completed[0]["result"], "completed")
        self.assertAlmostEqual(completed[0]["traveled_m"], 0.1)
        self.assertIsNone(runner.encoder_move)
        self.assertFalse(runner.intent_executor.is_active())

    def test_encoder_move_completes_reverse_on_absolute_travel(self):
        motor = FakeMotor()
        target = 0.1 * ENCODER_COUNTS_PER_METER
        motor.positions = deque([(0, 0), (-target, -target)])
        completed = []
        runner = self._move_runner(motor, -0.1, completed)

        self.assertFalse(encoder_move_should_stop(runner, motor, 0.0))
        self.assertTrue(encoder_move_should_stop(runner, motor, 0.1))

        self.assertEqual(len(completed), 1)
        self.assertEqual(completed[0]["result"], "completed")
        self.assertAlmostEqual(completed[0]["traveled_m"], -0.1)

    def test_encoder_move_reverse_handles_unsigned_wraparound(self):
        motor = FakeMotor()
        target = 0.1 * ENCODER_COUNTS_PER_METER
        motor.positions = deque([
            (0, 0),
            ((1 << 32) - 10, (1 << 32) - 10),
            ((1 << 32) - target, (1 << 32) - target),
        ])
        completed = []
        runner = self._move_runner(motor, -0.1, completed)

        self.assertFalse(encoder_move_should_stop(runner, motor, 0.0))
        self.assertFalse(encoder_move_should_stop(runner, motor, 0.1))
        self.assertTrue(encoder_move_should_stop(runner, motor, 0.2))

        self.assertEqual(completed[0]["ok"], True)
        self.assertEqual(completed[0]["result"], "completed")
        self.assertAlmostEqual(completed[0]["traveled_m"], -0.1)

    def test_encoder_move_fails_when_start_read_fails(self):
        motor = FakeMotor()
        motor.positions = deque([(None, None)])
        completed = []
        runner = self._move_runner(motor, 0.1, completed)

        self.assertTrue(encoder_move_should_stop(runner, motor, 0.0))

        self.assertEqual(completed, [{"ok": False, "error": "encoder_read_failed"}])
        self.assertIsNone(runner.encoder_move)
        self.assertFalse(runner.intent_executor.is_active())

    def test_encoder_move_fails_when_mid_read_fails(self):
        motor = FakeMotor()
        motor.positions = deque([(0, 0), (None, None)])
        completed = []
        runner = self._move_runner(motor, 0.1, completed)

        self.assertFalse(encoder_move_should_stop(runner, motor, 0.0))
        self.assertTrue(encoder_move_should_stop(runner, motor, 0.1))

        self.assertEqual(completed, [{"ok": False, "error": "encoder_read_failed"}])

    def test_encoder_move_fails_forward_on_safety_block(self):
        motor = FakeMotor()
        completed = []
        runner = self._move_runner(motor, 0.1, completed)

        stopped = encoder_move_should_stop(runner, motor, 0.0, "cliff_left_cliff")

        self.assertTrue(stopped)
        self.assertEqual(
            completed,
            [
                {
                    "ok": False,
                    "error": "safety_blocked",
                    "traveled_m": 0.0,
                    "blocked_by": "cliff_left_cliff",
                }
            ],
        )

    def test_encoder_move_safety_block_includes_partial_travel(self):
        motor = FakeMotor()
        partial = 0.05 * ENCODER_COUNTS_PER_METER
        motor.positions = deque([(0, 0), (partial, partial)])
        completed = []
        runner = self._move_runner(motor, 0.1, completed)

        self.assertFalse(encoder_move_should_stop(runner, motor, 0.0))
        stopped = encoder_move_should_stop(runner, motor, 0.1, "front_right_obstacle")

        self.assertTrue(stopped)
        self.assertEqual(len(completed), 1)
        self.assertEqual(completed[0]["error"], "safety_blocked")
        self.assertEqual(completed[0]["blocked_by"], "front_right_obstacle")
        self.assertAlmostEqual(completed[0]["traveled_m"], 0.05)

    def test_encoder_move_reverse_survives_safety_block(self):
        motor = FakeMotor()
        motor.positions = deque([(0, 0)])
        completed = []
        runner = self._move_runner(motor, -0.1, completed)

        # a forward-only block does not apply to a reverse move
        blocked_by = blocking_reason(-100, -100, SafetyState(blocked=True, reason="cliff_left_cliff"))
        stopped = encoder_move_should_stop(runner, motor, 0.0, blocked_by)

        self.assertFalse(stopped)
        self.assertEqual(completed, [])
        self.assertIsNotNone(runner.encoder_move)

    def test_encoder_move_fails_on_no_progress(self):
        motor = FakeMotor()
        motor.positions = deque([(0, 0)])
        completed = []
        runner = self._move_runner(motor, 0.1, completed)

        self.assertFalse(encoder_move_should_stop(runner, motor, 0.0))
        self.assertFalse(encoder_move_should_stop(runner, motor, 0.5))
        self.assertTrue(encoder_move_should_stop(runner, motor, 1.0))

        self.assertEqual(completed, [{"ok": False, "error": "encoder_no_progress", "traveled_m": 0.0}])

    def test_encoder_move_progress_resets_no_progress_watchdog(self):
        motor = FakeMotor()
        motor.positions = deque([(0, 0), (10, 10), (20, 20)])
        completed = []
        runner = self._move_runner(motor, 0.1, completed)

        self.assertFalse(encoder_move_should_stop(runner, motor, 0.0))
        self.assertFalse(encoder_move_should_stop(runner, motor, 0.9))
        self.assertFalse(encoder_move_should_stop(runner, motor, 1.5))

        self.assertEqual(completed, [])

    def test_gamepad_preemption_clears_encoder_move(self):
        motor = FakeMotor()
        completed = []
        runner = self._move_runner(motor, 0.1, completed)
        runner.encoder_move = EncoderMove(
            target_counts=178.3, left_start=0, right_start=0, last_travel=0.0, last_progress_at=0.0
        )

        command = runner._tick_intent(now=0.1, gamepad_active=True)

        self.assertIsNone(command)
        self.assertIsNone(runner.encoder_move)
        self.assertEqual(completed, [{"ok": False, "error": "preempted_by_gamepad"}])

    def test_stop_clears_encoder_move(self):
        motor = FakeMotor()
        completed = []
        runner = self._move_runner(motor, 0.1, completed)
        runner.encoder_move = EncoderMove(
            target_counts=178.3, left_start=0, right_start=0, last_travel=0.0, last_progress_at=0.0
        )

        class StopBridge:
            def take_stop(self):
                return True

            def discard_pending(self):
                pass

        runner.intent_bridge = StopBridge()
        runner._service_stop_requests()

        self.assertIsNone(runner.encoder_move)
        self.assertFalse(runner.intent_executor.is_active())
        self.assertEqual(completed, [{"ok": False, "error": "stopped"}])

    def _clocked_runner(self, motor):
        current_time = [0.0]
        runner = MotionRunner(
            MotionConfig(loop_interval=0.05),
            motor_factory=lambda: motor,
            sleep=lambda _seconds: runner.request_stop(),
            clock=lambda: current_time[0],
            telemetry_publisher=lambda *_args: True,
        )
        return runner, current_time

    def test_nav_lock_follows_an_intent_and_holds_after_it_ends(self):
        runner, current_time = self._clocked_runner(FakeMotor())
        self.assertFalse(runner.nav_lock_active())

        runner.intent_executor.start("express", now=0.0, kind="wiggle")
        runner.pending_intent_complete = lambda _payload: None
        self.assertTrue(runner.nav_lock_active())

        runner.intent_executor.cancel()
        runner._fail_pending_intent("roboclaw_unavailable")
        self.assertTrue(runner.nav_lock_active())
        current_time[0] = 1.9
        self.assertTrue(runner.nav_lock_active())
        current_time[0] = 2.1
        self.assertFalse(runner.nav_lock_active())

    def test_nav_lock_holds_after_a_stop_with_nothing_running(self):
        runner, current_time = self._clocked_runner(FakeMotor())

        class StopBridge:
            def take_stop(self):
                return True

            def discard_pending(self):
                pass

        runner.intent_bridge = StopBridge()
        current_time[0] = 10.0
        self.assertTrue(runner._service_stop_requests())
        self.assertTrue(runner.nav_lock_active())
        current_time[0] = 12.1
        self.assertFalse(runner.nav_lock_active())

    def test_cancel_ends_the_running_move_then_says_so(self):
        completed = []
        runner = self._move_runner(FakeMotor(), 0.5, completed)
        cancelled = threading.Event()

        class CancelBridge:     # no discard_pending: a cancel must leave the waiting request alone
            def take_cancels(self):
                return [cancelled]

        runner.intent_bridge = CancelBridge()
        runner._service_cancel_requests()

        self.assertFalse(runner.intent_executor.is_active())
        self.assertEqual(completed, [{"ok": False, "error": "cancelled"}])
        self.assertTrue(cancelled.is_set())

    def test_cancel_is_heard_while_waiting_for_the_motor_board(self):
        # The board is off, so a move sits waiting for it; a cancel must still end it.
        folder = self.enterContext(tempfile.TemporaryDirectory())
        socket_path = os.path.join(folder, "motion.sock")

        def board_off():
            raise OSError("no board")

        runner = MotionRunner(
            MotionConfig(
                loop_interval=0.02,
                retry_interval=0.02,
                sensors_config_path=os.path.join(folder, "sensors.json"),
                telemetry_subscribe_socket=os.path.join(folder, "telemetry.sock"),
                motion_intent_socket=socket_path,
            ),
            motor_factory=board_off,
            telemetry_publisher=lambda *_args: True,
        )
        thread = threading.Thread(target=runner.run_forever, daemon=True)
        thread.start()
        self.addCleanup(thread.join, 2.0)
        self.addCleanup(runner.request_stop)

        replies = []
        move = threading.Thread(target=lambda: replies.append(request_motion_intent(socket_path, "move", timeout=5.0, distance_meters=0.5)))
        deadline = time.monotonic() + 2.0
        while not request_motion_intent(socket_path, "cancel", timeout=2.0)["ok"] and time.monotonic() < deadline:
            time.sleep(0.01)
        move.start()
        while not runner.intent_executor.is_active() and time.monotonic() < deadline:
            time.sleep(0.01)
        self.assertTrue(runner.intent_executor.is_active())

        self.assertEqual(request_motion_intent(socket_path, "cancel", timeout=2.0), {"ok": True, "result": "cancelled"})
        move.join(timeout=2.0)
        self.assertEqual(replies, [{"ok": False, "error": "cancelled"}])


if __name__ == "__main__":
    unittest.main()
