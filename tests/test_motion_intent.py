import asyncio
import json
import math
import os
import socket
import sys
import tempfile
import threading
import time
import unittest
from types import SimpleNamespace

ROOT = os.path.dirname(os.path.dirname(__file__))
sys.path.insert(0, os.path.join(ROOT, "src"))

from control.commands import MotionCommand
from control.motion_intent import (
    DRIVE_MAX_DEGREES_PER_SECOND,
    DRIVE_MAX_METERS_PER_SECOND,
    DRIVE_MAX_SECONDS,
    DIAGNOSTIC_TURN_ANGULAR_Z,
    DIAGNOSTIC_TURN_MAX_DURATION,
    DIAGNOSTIC_TURN_MIN_DURATION,
    FACE_ME_ALREADY_FACING_DEGREES,
    FACE_ME_ANGULAR_Z,
    FACE_ME_MAX_RELATIVE_DEGREES,
    MOVE_LINEAR_X,
    MOVE_MAX_DISTANCE_METERS,
    TURN_APPROACH_DEGREES,
    TURN_APPROACH_ANGULAR_Z,
    TURN_ANGULAR_Z,
    TURN_CORRECTION_TOLERANCE_DEGREES,
    TURN_MAX_DEGREES,
    TURN_MIN_DEGREES,
    TURN_NO_PROGRESS_TIMEOUT_SECONDS,
    WIGGLE_ANGULAR_Z,
    WIGGLE_HALF_DURATION,
    MotionIntentBridge,
    MotionIntentExecutor,
    request_motion_intent,
)
from voice.assistant import VoiceState, stream_openai_words


class MotionIntentExecutorTest(unittest.TestCase):
    def test_unknown_tool_rejected(self):
        executor = MotionIntentExecutor()
        self.assertEqual(executor.start("spin", now=0.0), "unknown_tool")
        self.assertFalse(executor.is_active())

    def test_second_request_while_busy_rejected(self):
        executor = MotionIntentExecutor()
        self.assertIsNone(executor.start("express", now=0.0, kind="wiggle"))
        self.assertEqual(executor.start("express", now=0.05, kind="wiggle"), "busy")

    def test_cancel_clears_active_intent(self):
        executor = MotionIntentExecutor()
        executor.start("express", now=0.0, kind="wiggle")
        self.assertTrue(executor.is_active())

        executor.cancel()

        self.assertFalse(executor.is_active())

    def test_reset_active_start_restarts_elapsed_time(self):
        executor = MotionIntentExecutor()
        executor.start("express", now=0.0, kind="wiggle")

        executor.reset_active_start(now=2.0)
        tick = executor.tick(now=2.1, gamepad_active=False)

        self.assertEqual(tick.command, MotionCommand(0.0, WIGGLE_ANGULAR_Z))
        self.assertFalse(tick.finished)

    def test_express_rejects_invalid_kind(self):
        executor = MotionIntentExecutor()
        self.assertEqual(executor.start("express", now=0.0, kind="nod"), "invalid_kind")
        self.assertEqual(executor.start("express", now=0.0), "invalid_kind")

    def test_express_wiggle_emits_left_then_right_then_completes(self):
        executor = MotionIntentExecutor()
        executor.start("express", now=0.0, kind="wiggle")

        first = executor.tick(now=0.1, gamepad_active=False)
        self.assertEqual(first.command, MotionCommand(0.0, WIGGLE_ANGULAR_Z))
        self.assertFalse(first.finished)

        second = executor.tick(now=WIGGLE_HALF_DURATION + 0.05, gamepad_active=False)
        self.assertEqual(second.command, MotionCommand(0.0, -WIGGLE_ANGULAR_Z))
        self.assertFalse(second.finished)

        done = executor.tick(now=2 * WIGGLE_HALF_DURATION + 0.05, gamepad_active=False)
        self.assertTrue(done.finished)
        self.assertEqual(done.result, "completed")
        self.assertFalse(executor.is_active())

    def test_a_drive_does_its_steps_one_after_another_then_completes(self):
        executor = MotionIntentExecutor()
        curve = {"forward_meters_per_second": 0.2, "turn_degrees_per_second": 90, "seconds": 2.0}
        spin = {"forward_meters_per_second": 0, "turn_degrees_per_second": -90, "seconds": 1.0}
        self.assertIsNone(executor.start("drive", now=0.0, steps=[curve, spin]))
        self.assertTrue(executor.goes_straight())

        self.assertEqual(executor.tick(now=1.9, gamepad_active=False).command, MotionCommand(0.2, math.pi / 2))
        self.assertEqual(executor.tick(now=2.1, gamepad_active=False).command, MotionCommand(0.0, -math.pi / 2))
        last = executor.tick(now=3.0, gamepad_active=False)
        self.assertEqual((last.command, last.finished, last.result), (None, True, "completed"))

    def test_a_drive_is_held_to_its_top_speeds(self):
        executor = MotionIntentExecutor()
        executor.start("drive", now=0.0, steps=[{"forward_meters_per_second": -5, "turn_degrees_per_second": 999, "seconds": 1}])
        self.assertFalse(MotionIntentExecutor().goes_straight())

        command = executor.tick(now=0.5, gamepad_active=False).command

        self.assertEqual(command.linear_x, -DRIVE_MAX_METERS_PER_SECOND)
        self.assertAlmostEqual(command.angular_z, math.radians(DRIVE_MAX_DEGREES_PER_SECOND))

    def test_a_drive_that_cannot_be_driven_is_refused(self):
        step = {"forward_meters_per_second": 0.2, "turn_degrees_per_second": 0, "seconds": 1.0}
        too_long = [step] * (int(DRIVE_MAX_SECONDS) + 1)
        for steps in (None, [], "fast", [{"seconds": 1}], [{**step, "seconds": 0}], [{**step, "seconds": "long"}],
                      [{**step, "turn_degrees_per_second": float("nan")}], too_long):
            executor = MotionIntentExecutor()
            self.assertEqual(executor.start("drive", now=0.0, steps=steps), "invalid_steps", steps)
            self.assertFalse(executor.is_active())

    def test_move_drives_forward_for_positive_distance(self):
        # robot-motion stops the move on encoder travel, so the executor keeps
        # commanding forward across ticks and never finishes from elapsed time.
        executor = MotionIntentExecutor()
        self.assertIsNone(executor.start("move", now=0.0, distance_meters=1.0))

        first = executor.tick(now=0.1, gamepad_active=False)
        self.assertEqual(first.command, MotionCommand(MOVE_LINEAR_X, 0.0))
        self.assertFalse(first.finished)

        later = executor.tick(now=999.0, gamepad_active=False)
        self.assertEqual(later.command, MotionCommand(MOVE_LINEAR_X, 0.0))
        self.assertFalse(later.finished)
        self.assertEqual(executor.active_move_distance_meters(), 1.0)

    def test_move_drives_backward_for_negative_distance(self):
        executor = MotionIntentExecutor()
        self.assertIsNone(executor.start("move", now=0.0, distance_meters=-1.0))

        running = executor.tick(now=0.1, gamepad_active=False)
        self.assertEqual(running.command, MotionCommand(-MOVE_LINEAR_X, 0.0))
        self.assertFalse(running.finished)
        self.assertEqual(executor.active_move_distance_meters(), -1.0)

    def test_move_clamps_out_of_range_distance(self):
        # An over-long forward distance clamps down to the max, staying forward.
        executor = MotionIntentExecutor()
        self.assertIsNone(executor.start("move", now=0.0, distance_meters=99.0))
        self.assertEqual(executor.active_move_distance_meters(), MOVE_MAX_DISTANCE_METERS)

        # An over-long reverse distance clamps to the negated max.
        executor = MotionIntentExecutor()
        self.assertIsNone(executor.start("move", now=0.0, distance_meters=-99.0))
        self.assertEqual(executor.active_move_distance_meters(), -MOVE_MAX_DISTANCE_METERS)

    def test_move_rejects_invalid_distance(self):
        executor = MotionIntentExecutor()
        self.assertEqual(executor.start("move", now=0.0), "invalid_distance")
        self.assertEqual(executor.start("move", now=0.0, distance_meters=True), "invalid_distance")
        self.assertEqual(executor.start("move", now=0.0, distance_meters="far"), "invalid_distance")
        self.assertEqual(executor.start("move", now=0.0, distance_meters=0), "invalid_distance")
        self.assertEqual(executor.start("move", now=0.0, distance_meters=float("nan")), "invalid_distance")
        self.assertEqual(executor.start("move", now=0.0, distance_meters=float("inf")), "invalid_distance")

    def test_gamepad_active_preempts_mid_intent(self):
        executor = MotionIntentExecutor()
        executor.start("move", now=0.0, distance_meters=1.0)

        tick = executor.tick(now=0.1, gamepad_active=True)
        self.assertTrue(tick.finished)
        self.assertEqual(tick.result, "preempted_by_gamepad")
        self.assertIsNone(tick.command)
        self.assertFalse(executor.is_active())

    def test_diagnostic_turn_toward_left_wheel_runs_for_requested_duration(self):
        executor = MotionIntentExecutor()
        self.assertIsNone(
            executor.start(
                "diagnostic_turn",
                now=0.0,
                direction="toward_left_wheel",
                duration_seconds=0.5,
            )
        )

        running = executor.tick(now=0.4, gamepad_active=False)
        self.assertEqual(running.command, MotionCommand(0.0, -DIAGNOSTIC_TURN_ANGULAR_Z))

        done = executor.tick(now=0.5, gamepad_active=False)
        self.assertTrue(done.finished)
        self.assertEqual(done.result, "completed")

    def test_diagnostic_turn_toward_right_wheel_uses_opposite_direction(self):
        executor = MotionIntentExecutor()
        executor.start(
            "diagnostic_turn",
            now=0.0,
            direction="toward_right_wheel",
            duration_seconds=0.5,
        )

        running = executor.tick(now=0.1, gamepad_active=False)

        self.assertEqual(running.command, MotionCommand(0.0, DIAGNOSTIC_TURN_ANGULAR_Z))

    def test_diagnostic_turn_rejects_invalid_parameters(self):
        executor = MotionIntentExecutor()

        self.assertEqual(
            executor.start("diagnostic_turn", now=0.0, direction="left", duration_seconds=0.5),
            "invalid_direction",
        )
        self.assertEqual(
            executor.start(
                "diagnostic_turn",
                now=0.0,
                direction="toward_left_wheel",
                duration_seconds=DIAGNOSTIC_TURN_MIN_DURATION - 0.01,
            ),
            "invalid_duration",
        )
        self.assertEqual(
            executor.start(
                "diagnostic_turn",
                now=0.0,
                direction="toward_left_wheel",
                duration_seconds=DIAGNOSTIC_TURN_MAX_DURATION + 0.01,
            ),
            "invalid_duration",
        )
    def test_face_me_positive_turns_toward_left_wheel(self):
        executor = MotionIntentExecutor()
        self.assertIsNone(executor.start("face_me", now=0.0, relative_degrees=90))

        # First tick baselines yaw and starts turning toward the left wheel.
        running = executor.tick(now=0.5, gamepad_active=False, yaw_degrees=0.0)
        self.assertEqual(running.command, MotionCommand(0.0, -FACE_ME_ANGULAR_Z))
        self.assertFalse(running.finished)

        # Still short of 90 degrees of measured rotation.
        running = executor.tick(now=1.0, gamepad_active=False, yaw_degrees=45.0)
        self.assertFalse(running.finished)

        # The target crossing snaps the wheels to zero, then a fresh yaw confirms.
        stopping = executor.tick(now=1.5, gamepad_active=False, yaw_degrees=90.0)
        self.assertFalse(stopping.finished)
        self.assertEqual(stopping.command, MotionCommand(0.0, 0.0))
        self.assertTrue(stopping.snap_stop)

        done = executor.tick(now=2.0, gamepad_active=False, yaw_degrees=90.0)
        self.assertTrue(done.finished)
        self.assertEqual(done.result, "completed")

    def test_face_me_negative_turns_toward_right_wheel(self):
        executor = MotionIntentExecutor()
        executor.start("face_me", now=0.0, relative_degrees=-90)

        running = executor.tick(now=0.5, gamepad_active=False, yaw_degrees=0.0)
        self.assertEqual(running.command, MotionCommand(0.0, FACE_ME_ANGULAR_Z))

        # Rotating the other way also counts toward the target magnitude.
        stopping = executor.tick(now=1.0, gamepad_active=False, yaw_degrees=-90.0)
        self.assertFalse(stopping.finished)
        self.assertTrue(stopping.snap_stop)

        done = executor.tick(now=1.5, gamepad_active=False, yaw_degrees=-90.0)
        self.assertTrue(done.finished)
        self.assertEqual(done.result, "completed")
        self.assertAlmostEqual(done.details["measured_degrees"], -90.0)

    def test_face_me_within_already_facing_range_completes_without_moving(self):
        executor = MotionIntentExecutor()
        executor.start("face_me", now=0.0, relative_degrees=FACE_ME_ALREADY_FACING_DEGREES)

        # No yaw needed: already facing close enough to complete immediately.
        tick = executor.tick(now=0.0, gamepad_active=False)
        self.assertTrue(tick.finished)
        self.assertEqual(tick.result, "completed")
        self.assertIsNone(tick.command)

    def test_face_me_without_yaw_fails(self):
        executor = MotionIntentExecutor()
        executor.start("face_me", now=0.0, relative_degrees=90)

        tick = executor.tick(now=0.5, gamepad_active=False, yaw_degrees=None)
        self.assertTrue(tick.finished)
        self.assertEqual(tick.result, "imu_unavailable")
        self.assertIsNone(tick.command)
        self.assertFalse(executor.is_active())

    def test_face_me_yaw_wraps_across_seam(self):
        executor = MotionIntentExecutor()
        executor.start("face_me", now=0.0, relative_degrees=90)

        executor.tick(now=0.5, gamepad_active=False, yaw_degrees=170.0)
        # Yaw wraps past +180 to -160; that is +30 degrees, not -330.
        running = executor.tick(now=1.0, gamepad_active=False, yaw_degrees=-160.0)
        self.assertFalse(running.finished)
        stopping = executor.tick(now=1.5, gamepad_active=False, yaw_degrees=-100.0)
        self.assertFalse(stopping.finished)
        self.assertTrue(stopping.snap_stop)

        done = executor.tick(now=2.0, gamepad_active=False, yaw_degrees=-100.0)
        self.assertTrue(done.finished)
        self.assertEqual(done.result, "completed")

    def test_turn_positive_degrees_turns_left_then_completes(self):
        executor = MotionIntentExecutor()
        self.assertIsNone(executor.start("turn", now=0.0, degrees=90))

        # Baseline, then still turning short of the target.
        running = executor.tick(now=1.0, gamepad_active=False, yaw_degrees=0.0)
        self.assertEqual(running.command, MotionCommand(0.0, -TURN_ANGULAR_Z))
        self.assertFalse(running.finished)
        self.assertFalse(executor.tick(now=2.0, gamepad_active=False, yaw_degrees=80.0).finished)

        # A small overshoot still inside the correction tolerance snaps to a stop
        # and then completes without correcting.
        within_tolerance = 90.0 + TURN_CORRECTION_TOLERANCE_DEGREES - 0.1
        stopping = executor.tick(now=3.0, gamepad_active=False, yaw_degrees=within_tolerance)
        self.assertFalse(stopping.finished)
        self.assertEqual(stopping.command, MotionCommand(0.0, 0.0))
        self.assertTrue(stopping.snap_stop)

        done = executor.tick(now=3.5, gamepad_active=False, yaw_degrees=within_tolerance)
        self.assertTrue(done.finished)
        self.assertEqual(done.result, "completed")
        self.assertAlmostEqual(done.details["measured_degrees"], within_tolerance)

    def test_turn_negative_degrees_reports_negative_measured_rotation(self):
        executor = MotionIntentExecutor()
        executor.start("turn", now=0.0, degrees=-45)

        executor.tick(now=0.0, gamepad_active=False, yaw_degrees=0.0)
        stopping = executor.tick(now=0.5, gamepad_active=False, yaw_degrees=-45.0)
        self.assertTrue(stopping.snap_stop)
        done = executor.tick(now=1.0, gamepad_active=False, yaw_degrees=-45.0)
        self.assertTrue(done.finished)
        self.assertEqual(done.result, "completed")
        self.assertAlmostEqual(done.details["measured_degrees"], -45.0)

    def test_turn_uses_half_speed_inside_final_approach_range(self):
        executor = MotionIntentExecutor()
        executor.start("turn", now=0.0, degrees=90)

        executor.tick(now=0.0, gamepad_active=False, yaw_degrees=0.0)
        full_speed = executor.tick(
            now=0.5,
            gamepad_active=False,
            yaw_degrees=90.0 - TURN_APPROACH_DEGREES - 0.1,
        )
        slow_speed = executor.tick(
            now=1.0,
            gamepad_active=False,
            yaw_degrees=90.0 - TURN_APPROACH_DEGREES + 0.1,
        )

        self.assertEqual(full_speed.command, MotionCommand(0.0, -TURN_ANGULAR_Z))
        self.assertEqual(slow_speed.command, MotionCommand(0.0, -TURN_APPROACH_ANGULAR_Z))

    def test_turn_approach_uses_measured_rate_for_timed_stop(self):
        executor = MotionIntentExecutor()
        target = 90.0
        approach_entry = target - TURN_APPROACH_DEGREES
        mid_approach = target - TURN_APPROACH_DEGREES / 2 - 1.0
        near_target = target - TURN_CORRECTION_TOLERANCE_DEGREES + 0.5
        executor.start("turn", now=0.0, degrees=target)

        executor.tick(now=0.0, gamepad_active=False, yaw_degrees=0.0, yaw_sample_time=10.0)
        executor.tick(
            now=0.5,
            gamepad_active=False,
            yaw_degrees=approach_entry,
            yaw_sample_time=10.5,
        )
        executor.tick(now=1.0, gamepad_active=False, yaw_degrees=mid_approach, yaw_sample_time=11.0)
        approaching = executor.tick(now=1.5, gamepad_active=False, yaw_degrees=near_target, yaw_sample_time=11.5)
        self.assertEqual(approaching.command, MotionCommand(0.0, -TURN_APPROACH_ANGULAR_Z))

        stopping = executor.tick(now=1.7, gamepad_active=False, yaw_degrees=near_target, yaw_sample_time=11.5)
        self.assertFalse(stopping.finished)
        self.assertEqual(stopping.command, MotionCommand(0.0, 0.0))
        self.assertTrue(stopping.snap_stop)

    def test_turn_waits_for_fresh_yaw_before_correction_decision(self):
        executor = MotionIntentExecutor()
        executor.start("turn", now=0.0, degrees=90)

        # Lands within the correction tolerance, so no correction is needed.
        on_target = 90.0 + TURN_CORRECTION_TOLERANCE_DEGREES / 2
        executor.tick(now=0.0, gamepad_active=False, yaw_degrees=0.0, yaw_sample_time=10.0)
        stopping = executor.tick(now=0.5, gamepad_active=False, yaw_degrees=on_target, yaw_sample_time=10.5)
        self.assertTrue(stopping.snap_stop)

        waiting = executor.tick(now=0.55, gamepad_active=False, yaw_degrees=on_target, yaw_sample_time=10.5)
        self.assertFalse(waiting.finished)
        self.assertEqual(waiting.command, MotionCommand(0.0, 0.0))

        done = executor.tick(now=0.6, gamepad_active=False, yaw_degrees=on_target, yaw_sample_time=10.6)
        self.assertTrue(done.finished)

    def test_turn_corrects_overshoot_after_stop_confirmation(self):
        executor = MotionIntentExecutor()
        executor.start("turn", now=0.0, degrees=90)

        # Overshoot past the tolerance, correct back, then settle within tolerance.
        overshoot = 90.0 + 2 * TURN_CORRECTION_TOLERANCE_DEGREES
        further = 90.0 + 3 * TURN_CORRECTION_TOLERANCE_DEGREES
        on_target = 90.0 + TURN_CORRECTION_TOLERANCE_DEGREES / 2
        executor.tick(now=0.0, gamepad_active=False, yaw_degrees=0.0, yaw_sample_time=10.0)
        stopping = executor.tick(now=0.5, gamepad_active=False, yaw_degrees=overshoot, yaw_sample_time=10.5)
        self.assertTrue(stopping.snap_stop)

        correcting = executor.tick(now=0.6, gamepad_active=False, yaw_degrees=further, yaw_sample_time=10.6)
        self.assertEqual(correcting.command, MotionCommand(0.0, TURN_APPROACH_ANGULAR_Z))

        stopping = executor.tick(now=0.7, gamepad_active=False, yaw_degrees=on_target, yaw_sample_time=10.7)
        self.assertTrue(stopping.snap_stop)
        done = executor.tick(now=0.8, gamepad_active=False, yaw_degrees=on_target, yaw_sample_time=10.8)
        self.assertTrue(done.finished)

    def test_turn_corrects_undershoot_after_stop_confirmation(self):
        executor = MotionIntentExecutor()
        executor.start("turn", now=0.0, degrees=90)

        # Stop on target, drift back under the tolerance, correct forward, settle.
        undershoot = 90.0 - 2 * TURN_CORRECTION_TOLERANCE_DEGREES
        on_target = 90.0 - TURN_CORRECTION_TOLERANCE_DEGREES / 2
        executor.tick(now=0.0, gamepad_active=False, yaw_degrees=0.0, yaw_sample_time=10.0)
        stopping = executor.tick(now=0.5, gamepad_active=False, yaw_degrees=90.0, yaw_sample_time=10.5)
        self.assertTrue(stopping.snap_stop)

        correcting = executor.tick(now=0.6, gamepad_active=False, yaw_degrees=undershoot, yaw_sample_time=10.6)
        self.assertEqual(correcting.command, MotionCommand(0.0, -TURN_APPROACH_ANGULAR_Z))

        stopping = executor.tick(now=0.7, gamepad_active=False, yaw_degrees=on_target, yaw_sample_time=10.7)
        self.assertTrue(stopping.snap_stop)
        done = executor.tick(now=0.8, gamepad_active=False, yaw_degrees=on_target, yaw_sample_time=10.8)
        self.assertTrue(done.finished)

    def test_turn_correction_uses_measured_rate_for_timed_pulse(self):
        executor = MotionIntentExecutor()
        executor.start("turn", now=0.0, degrees=90)

        overshoot = 90.0 + 2 * TURN_CORRECTION_TOLERANCE_DEGREES
        further = 90.0 + 3 * TURN_CORRECTION_TOLERANCE_DEGREES
        executor.tick(now=0.0, gamepad_active=False, yaw_degrees=0.0, yaw_sample_time=10.0)
        stopping = executor.tick(now=0.5, gamepad_active=False, yaw_degrees=overshoot, yaw_sample_time=10.5)
        self.assertTrue(stopping.snap_stop)

        correcting = executor.tick(now=0.6, gamepad_active=False, yaw_degrees=further, yaw_sample_time=10.6)
        self.assertEqual(correcting.command, MotionCommand(0.0, TURN_APPROACH_ANGULAR_Z))
        stopping = executor.tick(now=0.91, gamepad_active=False, yaw_degrees=further, yaw_sample_time=10.6)
        self.assertFalse(stopping.finished)
        self.assertEqual(stopping.command, MotionCommand(0.0, 0.0))
        self.assertTrue(stopping.snap_stop)

    def test_turn_does_not_reverse_after_correction_crosses_target(self):
        executor = MotionIntentExecutor()
        executor.start("turn", now=0.0, degrees=90)

        overshoot = 90.0 + 2 * TURN_CORRECTION_TOLERANCE_DEGREES
        further = 90.0 + 3 * TURN_CORRECTION_TOLERANCE_DEGREES
        crossed = 90.0 - 2 * TURN_CORRECTION_TOLERANCE_DEGREES
        executor.tick(now=0.0, gamepad_active=False, yaw_degrees=0.0, yaw_sample_time=10.0)
        executor.tick(now=0.5, gamepad_active=False, yaw_degrees=overshoot, yaw_sample_time=10.5)
        executor.tick(now=0.6, gamepad_active=False, yaw_degrees=further, yaw_sample_time=10.6)
        stopping = executor.tick(now=0.91, gamepad_active=False, yaw_degrees=further, yaw_sample_time=10.6)
        self.assertTrue(stopping.snap_stop)

        done = executor.tick(now=1.0, gamepad_active=False, yaw_degrees=crossed, yaw_sample_time=11.0)
        self.assertTrue(done.finished)
        self.assertEqual(done.result, "completed")
        self.assertIsNone(done.command)

    def test_turn_negative_degrees_turns_right(self):
        executor = MotionIntentExecutor()
        executor.start("turn", now=0.0, degrees=-45)

        running = executor.tick(now=0.1, gamepad_active=False, yaw_degrees=0.0)
        self.assertEqual(running.command, MotionCommand(0.0, TURN_ANGULAR_Z))

    def test_turn_without_yaw_fails(self):
        executor = MotionIntentExecutor()
        executor.start("turn", now=0.0, degrees=90)

        tick = executor.tick(now=0.1, gamepad_active=False, yaw_degrees=None)
        self.assertTrue(tick.finished)
        self.assertEqual(tick.result, "imu_unavailable")
        self.assertFalse(executor.is_active())

    def test_turn_stalls_when_yaw_stops_advancing(self):
        # Live but frozen yaw must not turn forever: the no-progress watchdog
        # aborts once rotation stops advancing past the timeout.
        executor = MotionIntentExecutor()
        executor.start("turn", now=0.0, degrees=90)

        # Last forward progress is recorded here; the watchdog counts from it.
        progress_at = 0.1
        executor.tick(now=0.0, gamepad_active=False, yaw_degrees=0.0)
        self.assertFalse(executor.tick(now=progress_at, gamepad_active=False, yaw_degrees=10.0).finished)
        # Yaw held flat; still within the timeout window.
        within_window = progress_at + TURN_NO_PROGRESS_TIMEOUT_SECONDS / 2
        self.assertFalse(executor.tick(now=within_window, gamepad_active=False, yaw_degrees=10.0).finished)
        past_timeout = progress_at + TURN_NO_PROGRESS_TIMEOUT_SECONDS + 0.1
        stalled = executor.tick(now=past_timeout, gamepad_active=False, yaw_degrees=10.0)
        self.assertTrue(stalled.finished)
        self.assertEqual(stalled.result, "turn_stalled")
        self.assertFalse(executor.is_active())

    def test_turn_checking_phase_stalls_when_yaw_samples_freeze(self):
        # After the target is crossed, the executor waits for a fresh yaw sample
        # before deciding on a correction. If yaw samples freeze (the telemetry
        # hub keeps replaying an old snapshot), that wait must give up rather
        # than hold the executor busy — every later intent would get "busy".
        executor = MotionIntentExecutor()
        executor.start("turn", now=0.0, degrees=90)

        executor.tick(now=0.0, gamepad_active=False, yaw_degrees=0.0, yaw_sample_time=10.0)
        stopping = executor.tick(now=0.5, gamepad_active=False, yaw_degrees=91.0, yaw_sample_time=10.5)
        self.assertTrue(stopping.snap_stop)

        waiting = executor.tick(now=0.6, gamepad_active=False, yaw_degrees=91.0, yaw_sample_time=10.5)
        self.assertFalse(waiting.finished)

        stalled = executor.tick(
            now=0.5 + TURN_NO_PROGRESS_TIMEOUT_SECONDS + 0.1,
            gamepad_active=False,
            yaw_degrees=91.0,
            yaw_sample_time=10.5,
        )
        self.assertTrue(stalled.finished)
        self.assertEqual(stalled.result, "turn_stalled")
        self.assertFalse(executor.is_active())

    def test_turn_completes_on_magnitude_regardless_of_yaw_sign(self):
        # Deliberate tradeoff: completion compares the magnitude turned, not the
        # sign, so a left-commanded turn still completes when the IMU reports the
        # rotation as negative. The wheel command direction is trusted from the
        # verified hardware signs, not from the IMU yaw sign convention.
        executor = MotionIntentExecutor()
        executor.start("turn", now=0.0, degrees=90)

        running = executor.tick(now=0.0, gamepad_active=False, yaw_degrees=0.0)
        self.assertEqual(running.command, MotionCommand(0.0, -TURN_ANGULAR_Z))
        stopping = executor.tick(now=0.5, gamepad_active=False, yaw_degrees=-90.0)
        self.assertFalse(stopping.finished)
        self.assertTrue(stopping.snap_stop)

        done = executor.tick(now=1.0, gamepad_active=False, yaw_degrees=-90.0)
        self.assertTrue(done.finished)
        self.assertEqual(done.result, "completed")
        self.assertAlmostEqual(done.details["measured_degrees"], 90.0)

    def test_turn_rejects_non_numeric_degrees(self):
        executor = MotionIntentExecutor()
        self.assertEqual(executor.start("turn", now=0.0, degrees=True), "invalid_degrees")
        self.assertEqual(executor.start("turn", now=0.0, degrees=None), "invalid_degrees")
        self.assertEqual(executor.start("turn", now=0.0, degrees=float("nan")), "invalid_degrees")
        self.assertEqual(executor.start("turn", now=0.0, degrees=float("inf")), "invalid_degrees")

    def test_turn_clamps_out_of_range_degrees(self):
        # Zero degrees clamps up to the minimum so a turn still happens.
        executor = MotionIntentExecutor()
        self.assertIsNone(executor.start("turn", now=0.0, degrees=0))
        executor.tick(now=0.1, gamepad_active=False, yaw_degrees=0.0)
        self.assertFalse(
            executor.tick(now=0.2, gamepad_active=False, yaw_degrees=TURN_MIN_DEGREES).finished
        )
        self.assertTrue(
            executor.tick(now=0.3, gamepad_active=False, yaw_degrees=TURN_MIN_DEGREES).finished
        )

        # An over-large magnitude clamps down to a single full turn (360 degrees).
        # Yaw wraps at +/-180, so a full turn is fed as wrapping increments.
        executor = MotionIntentExecutor()
        self.assertIsNone(executor.start("turn", now=0.0, degrees=TURN_MAX_DEGREES + 1))
        executor.tick(now=0.1, gamepad_active=False, yaw_degrees=0.0)
        executor.tick(now=0.2, gamepad_active=False, yaw_degrees=120.0)  # turned 120
        self.assertFalse(
            executor.tick(now=0.3, gamepad_active=False, yaw_degrees=-120.0).finished  # turned 240
        )
        self.assertFalse(
            executor.tick(now=0.4, gamepad_active=False, yaw_degrees=0.0).finished  # turned 360
        )
        self.assertTrue(
            executor.tick(now=0.5, gamepad_active=False, yaw_degrees=0.0).finished
        )

    def test_face_me_gamepad_activity_preempts(self):
        executor = MotionIntentExecutor()
        executor.start("face_me", now=0.0, relative_degrees=90)

        tick = executor.tick(now=0.2, gamepad_active=True)
        self.assertTrue(tick.finished)
        self.assertEqual(tick.result, "preempted_by_gamepad")
        self.assertFalse(executor.is_active())

    def test_face_me_rejects_invalid_relative_degrees(self):
        executor = MotionIntentExecutor()
        self.assertEqual(executor.start("face_me", now=0.0), "invalid_relative_degrees")
        self.assertEqual(
            executor.start("face_me", now=0.0, relative_degrees="90"),
            "invalid_relative_degrees",
        )
        self.assertEqual(
            executor.start("face_me", now=0.0, relative_degrees=True),
            "invalid_relative_degrees",
        )
        self.assertEqual(
            executor.start("face_me", now=0.0, relative_degrees=FACE_ME_MAX_RELATIVE_DEGREES + 1),
            "invalid_relative_degrees",
        )

    def test_face_me_accepts_range_endpoints(self):
        for value in (-FACE_ME_MAX_RELATIVE_DEGREES, 0, FACE_ME_MAX_RELATIVE_DEGREES):
            executor = MotionIntentExecutor()
            self.assertIsNone(executor.start("face_me", now=0.0, relative_degrees=value))


class MotionIntentBridgeTest(unittest.TestCase):
    def setUp(self):
        self.tmpdir = tempfile.TemporaryDirectory()
        self.socket_path = os.path.join(self.tmpdir.name, "motion.sock")
        self.bridge = MotionIntentBridge(self.socket_path)
        self.bridge.start()

    def tearDown(self):
        self.bridge.stop()
        self.tmpdir.cleanup()

    def _send_request_threaded(self, tool, **parameters):
        result_holder: list[dict] = []

        def worker():
            result_holder.append(request_motion_intent(self.socket_path, tool, timeout=2.0, **parameters))

        thread = threading.Thread(target=worker)
        thread.start()
        return thread, result_holder

    def test_request_arrives_at_main_loop_and_completion_reaches_client(self):
        thread, holder = self._send_request_threaded("express", kind="wiggle")

        deadline = time.monotonic() + 2.0
        pending = None
        while pending is None and time.monotonic() < deadline:
            pending = self.bridge.take_pending()
            if pending is None:
                time.sleep(0.01)
        self.assertIsNotNone(pending)

        request, complete = pending
        self.assertEqual(request, {"tool": "express", "kind": "wiggle"})
        complete({"ok": True, "result": "completed"})

        thread.join(timeout=2.0)
        self.assertFalse(thread.is_alive())
        self.assertEqual(holder[0], {"ok": True, "result": "completed"})

    def test_unknown_tool_rejected_at_socket(self):
        result = request_motion_intent(self.socket_path, "spin", timeout=2.0)
        self.assertEqual(result, {"ok": False, "error": "unknown_tool"})

    def _take_pending(self):
        deadline = time.monotonic() + 2.0
        pending = None
        while pending is None and time.monotonic() < deadline:
            pending = self.bridge.take_pending()
            if pending is None:
                time.sleep(0.01)
        self.assertIsNotNone(pending)
        return pending

    def test_move_distance_arrives_at_main_loop(self):
        thread, holder = self._send_request_threaded("move", distance_meters=0.5)

        request, complete = self._take_pending()
        self.assertEqual(request, {"tool": "move", "distance_meters": 0.5})
        complete({"ok": True, "result": "completed"})

        thread.join(timeout=2.0)
        self.assertEqual(holder[0], {"ok": True, "result": "completed"})

    def test_move_over_range_distance_is_accepted_and_clamped(self):
        # The socket accepts an over-long distance; the executor clamps the magnitude
        # while keeping the requested direction.
        thread, holder = self._send_request_threaded("move", distance_meters=99.0)

        request, complete = self._take_pending()
        self.assertEqual(request["distance_meters"], 99.0)
        executor = MotionIntentExecutor()
        self.assertIsNone(
            executor.start("move", now=0.0, distance_meters=request["distance_meters"])
        )
        self.assertEqual(executor.active_move_distance_meters(), MOVE_MAX_DISTANCE_METERS)
        complete({"ok": True, "result": "completed"})

        thread.join(timeout=2.0)
        self.assertEqual(holder[0], {"ok": True, "result": "completed"})

    def test_move_rejects_duration_seconds_at_socket(self):
        # The legacy timed-move field is gone: a move carrying duration_seconds is
        # rejected, even alongside a valid distance.
        self.assertEqual(
            request_motion_intent(self.socket_path, "move", timeout=2.0, duration_seconds=1.0),
            {"ok": False, "error": "unexpected_duration"},
        )
        self.assertEqual(
            request_motion_intent(
                self.socket_path, "move", timeout=2.0, distance_meters=0.5, duration_seconds=1.0
            ),
            {"ok": False, "error": "unexpected_duration"},
        )

    def test_move_rejects_invalid_distance_at_socket(self):
        for parameters in (
            {},
            {"distance_meters": "far"},
            {"distance_meters": True},
            {"distance_meters": 0},
            {"distance_meters": float("nan")},
            {"distance_meters": float("inf")},
        ):
            self.assertEqual(
                request_motion_intent(self.socket_path, "move", timeout=2.0, **parameters),
                {"ok": False, "error": "invalid_distance"},
            )

    def test_diagnostic_turn_parameters_arrive_at_main_loop(self):
        thread, holder = self._send_request_threaded(
            "diagnostic_turn",
            direction="toward_left_wheel",
            duration_seconds=0.5,
        )

        deadline = time.monotonic() + 2.0
        pending = None
        while pending is None and time.monotonic() < deadline:
            pending = self.bridge.take_pending()
            if pending is None:
                time.sleep(0.01)
        self.assertIsNotNone(pending)

        request, complete = pending
        self.assertEqual(
            request,
            {
                "tool": "diagnostic_turn",
                "direction": "toward_left_wheel",
                "duration_seconds": 0.5,
            },
        )
        complete({"ok": True, "result": "completed"})
        thread.join(timeout=2.0)
        self.assertEqual(holder[0], {"ok": True, "result": "completed"})

    def test_diagnostic_turn_rejects_invalid_parameters_at_socket(self):
        self.assertEqual(
            request_motion_intent(
                self.socket_path,
                "diagnostic_turn",
                timeout=2.0,
                direction="left",
                duration_seconds=0.5,
            ),
            {"ok": False, "error": "invalid_direction"},
        )
        self.assertEqual(
            request_motion_intent(
                self.socket_path,
                "diagnostic_turn",
                timeout=2.0,
                direction="toward_left_wheel",
                duration_seconds=DIAGNOSTIC_TURN_MAX_DURATION + 0.1,
            ),
            {"ok": False, "error": "invalid_duration"},
        )

    def test_turn_parameters_arrive_at_main_loop(self):
        thread, holder = self._send_request_threaded("turn", degrees=-120)

        deadline = time.monotonic() + 2.0
        pending = None
        while pending is None and time.monotonic() < deadline:
            pending = self.bridge.take_pending()
            if pending is None:
                time.sleep(0.01)
        self.assertIsNotNone(pending)

        request, complete = pending
        self.assertEqual(request, {"tool": "turn", "degrees": -120})
        complete({"ok": True, "result": "completed"})
        thread.join(timeout=2.0)
        self.assertEqual(holder[0], {"ok": True, "result": "completed"})

    def test_turn_rejects_non_numeric_degrees_at_socket(self):
        # The socket only type-checks; out-of-range magnitudes are clamped later by
        # the executor, so only a non-numeric degrees value is rejected here. NaN and
        # inf survive json round-trips but never finish a timed turn, so reject them too.
        self.assertEqual(
            request_motion_intent(self.socket_path, "turn", timeout=2.0, degrees="lots"),
            {"ok": False, "error": "invalid_degrees"},
        )
        self.assertEqual(
            request_motion_intent(self.socket_path, "turn", timeout=2.0, degrees=float("nan")),
            {"ok": False, "error": "invalid_degrees"},
        )

    def test_face_me_parameters_arrive_at_main_loop(self):
        thread, holder = self._send_request_threaded("face_me", relative_degrees=85)

        deadline = time.monotonic() + 2.0
        pending = None
        while pending is None and time.monotonic() < deadline:
            pending = self.bridge.take_pending()
            if pending is None:
                time.sleep(0.01)
        self.assertIsNotNone(pending)

        request, complete = pending
        self.assertEqual(request, {"tool": "face_me", "relative_degrees": 85})
        complete({"ok": True, "result": "completed"})
        thread.join(timeout=2.0)
        self.assertEqual(holder[0], {"ok": True, "result": "completed"})

    def test_face_me_accepts_range_endpoints_at_socket(self):
        for value in (-FACE_ME_MAX_RELATIVE_DEGREES, 0, FACE_ME_MAX_RELATIVE_DEGREES):
            thread, holder = self._send_request_threaded("face_me", relative_degrees=value)

            deadline = time.monotonic() + 2.0
            pending = None
            while pending is None and time.monotonic() < deadline:
                pending = self.bridge.take_pending()
                if pending is None:
                    time.sleep(0.01)
            self.assertIsNotNone(pending)

            _, complete = pending
            complete({"ok": True, "result": "completed"})
            thread.join(timeout=2.0)
            self.assertEqual(holder[0], {"ok": True, "result": "completed"})

    def test_face_me_rejects_invalid_relative_degrees_at_socket(self):
        too_high = FACE_ME_MAX_RELATIVE_DEGREES + 1
        for value in ({}, "90", True, too_high, -too_high):
            parameters = {} if value == {} else {"relative_degrees": value}
            self.assertEqual(
                request_motion_intent(self.socket_path, "face_me", timeout=2.0, **parameters),
                {"ok": False, "error": "invalid_relative_degrees"},
            )

    def test_stop_replies_immediately_and_sets_flag(self):
        result = request_motion_intent(self.socket_path, "stop", timeout=2.0)
        self.assertEqual(result, {"ok": True, "result": "stopping"})
        self.assertTrue(self.bridge.take_stop())
        self.assertFalse(self.bridge.take_stop())

    def test_stop_replies_while_a_motion_request_is_still_in_flight(self):
        # Occupy the single pending slot with a move that never completes, mirroring a
        # real drive that is mid-motion. The stop must still come straight back.
        move_thread, _ = self._send_request_threaded("move", distance_meters=2.0)

        deadline = time.monotonic() + 2.0
        pending = None
        while pending is None and time.monotonic() < deadline:
            pending = self.bridge.take_pending()
            if pending is None:
                time.sleep(0.01)
        self.assertIsNotNone(pending)

        result = request_motion_intent(self.socket_path, "stop", timeout=2.0)
        self.assertEqual(result, {"ok": True, "result": "stopping"})
        self.assertTrue(self.bridge.take_stop())

        # Release the in-flight move so its client thread can finish cleanly.
        _, complete = pending
        complete({"ok": False, "error": "stopped"})
        move_thread.join(timeout=2.0)

    def test_discard_pending_drops_queued_request_with_stopped(self):
        thread, holder = self._send_request_threaded("move", distance_meters=1.0)

        deadline = time.monotonic() + 2.0
        while self.bridge._pending is None and time.monotonic() < deadline:
            time.sleep(0.01)
        self.assertIsNotNone(self.bridge._pending)

        self.bridge.discard_pending()
        thread.join(timeout=2.0)
        self.assertEqual(holder[0], {"ok": False, "error": "stopped"})

    def test_handler_timeout_does_not_discard_a_newer_queued_request(self):
        # Handler A times out while its request is already executing; a second
        # request queued in the meantime must survive, not be silently dropped.
        self.bridge.INTENT_MAX_SECONDS = 0.3
        thread_a, holder_a = self._send_request_threaded("express", kind="wiggle")
        request_a, _complete_a = self._take_pending()
        self.assertEqual(request_a["tool"], "express")

        # A's handler is now blocked in its wait; later requests use the normal timeout.
        time.sleep(0.05)
        self.bridge.INTENT_MAX_SECONDS = MotionIntentBridge.INTENT_MAX_SECONDS
        thread_b, holder_b = self._send_request_threaded("move", distance_meters=0.5)

        thread_a.join(timeout=2.0)
        self.assertEqual(holder_a[0], {"ok": False, "error": "internal_timeout"})

        request_b, complete_b = self._take_pending()
        self.assertEqual(request_b["tool"], "move")
        complete_b({"ok": True, "result": "completed"})
        thread_b.join(timeout=2.0)
        self.assertEqual(holder_b[0], {"ok": True, "result": "completed"})

    def test_express_rejects_invalid_kind_at_socket(self):
        self.assertEqual(
            request_motion_intent(self.socket_path, "express", timeout=2.0, kind="nod"),
            {"ok": False, "error": "invalid_kind"},
        )

    def test_completion_failure_result_reaches_client(self):
        thread, holder = self._send_request_threaded("move", distance_meters=1.0)

        deadline = time.monotonic() + 2.0
        pending = None
        while pending is None and time.monotonic() < deadline:
            pending = self.bridge.take_pending()
            if pending is None:
                time.sleep(0.01)
        self.assertIsNotNone(pending)

        _, complete = pending
        complete({"ok": False, "error": "preempted_by_gamepad"})

        thread.join(timeout=2.0)
        self.assertEqual(holder[0], {"ok": False, "error": "preempted_by_gamepad"})

    # heard_at: when the person asked, on this machine's monotonic clock

    def test_a_move_heard_at_or_before_the_latest_stop_is_refused(self):
        stop_heard_at = time.monotonic() + 10
        request_motion_intent(self.socket_path, "stop", timeout=2.0, heard_at=stop_heard_at)
        self.assertTrue(self.bridge.take_stop())

        for heard_at in (stop_heard_at - 1, stop_heard_at):
            self.assertEqual(
                request_motion_intent(self.socket_path, "move", timeout=2.0, distance_meters=0.5, heard_at=heard_at),
                {"ok": False, "error": "stopped"},
            )

        thread, holder = self._send_request_threaded("move", distance_meters=0.5, heard_at=stop_heard_at + 1)
        request, complete = self._take_pending()
        self.assertEqual(request["heard_at"], stop_heard_at + 1)
        complete({"ok": True, "result": "completed"})
        thread.join(timeout=2.0)
        self.assertEqual(holder[0], {"ok": True, "result": "completed"})

    def test_a_stop_that_lands_after_the_move_is_queued_still_refuses_it(self):
        # The move waits in the slot; the stop arrives before the main loop takes it.
        heard_at = time.monotonic() + 10
        thread, holder = self._send_request_threaded("move", distance_meters=0.5, heard_at=heard_at)
        deadline = time.monotonic() + 2.0
        while self.bridge._pending is None and time.monotonic() < deadline:
            time.sleep(0.01)
        request_motion_intent(self.socket_path, "stop", timeout=2.0, heard_at=heard_at + 0.1)

        self.assertIsNone(self.bridge.take_pending())
        thread.join(timeout=2.0)
        self.assertEqual(holder[0], {"ok": False, "error": "stopped"})

    def test_a_move_heard_after_the_stop_survives_the_stop_tick(self):
        # "Stop. Turn left.": the turn can land in the slot before the main loop
        # gets to the stop. Only what was heard before the stop is thrown away.
        stop_heard_at = time.monotonic() + 10
        request_motion_intent(self.socket_path, "stop", timeout=2.0, heard_at=stop_heard_at)
        thread, holder = self._send_request_threaded("move", distance_meters=0.5, heard_at=stop_heard_at + 1)
        deadline = time.monotonic() + 2.0
        while self.bridge._pending is None and time.monotonic() < deadline:
            time.sleep(0.01)

        self.assertTrue(self.bridge.take_stop())
        self.bridge.discard_pending()
        request, complete = self._take_pending()
        self.assertEqual(request["heard_at"], stop_heard_at + 1)
        complete({"ok": True, "result": "completed"})
        thread.join(timeout=2.0)
        self.assertEqual(holder[0], {"ok": True, "result": "completed"})

    def test_a_move_heard_before_the_bridge_started_is_refused(self):
        heard_before_restart = time.monotonic() - 1
        self.assertEqual(
            request_motion_intent(self.socket_path, "move", timeout=2.0, distance_meters=0.5, heard_at=heard_before_restart),
            {"ok": False, "error": "stopped"},
        )

    def test_a_bad_heard_at_is_refused_on_a_move_but_a_stop_still_stops_from_now(self):
        for heard_at in ("now", True, float("nan"), float("inf")):
            self.assertEqual(
                request_motion_intent(self.socket_path, "move", timeout=2.0, distance_meters=0.5, heard_at=heard_at),
                {"ok": False, "error": "invalid_heard_at"},
            )

        heard_before_stop = time.monotonic()
        self.assertEqual(
            request_motion_intent(self.socket_path, "stop", timeout=2.0, heard_at="now"),
            {"ok": True, "result": "stopping"},
        )
        self.assertTrue(self.bridge.take_stop())
        self.assertEqual(
            request_motion_intent(self.socket_path, "move", timeout=2.0, distance_meters=0.5, heard_at=heard_before_stop),
            {"ok": False, "error": "stopped"},
        )

    def test_cancel_with_nothing_running_answers_at_once(self):
        self.assertEqual(request_motion_intent(self.socket_path, "cancel", timeout=0.5), {"ok": True, "result": "cancelled"})
        self.assertEqual(self.bridge.take_cancels(), [])

    def test_cancel_answers_only_after_the_running_move_has_answered(self):
        # The move's caller reads nothing until cancel has answered; by then the
        # move's own reply must already be waiting on its connection, even when
        # sending it is slow.
        send = self.bridge._send

        def slow_send(conn, response):
            if response.get("error") == "cancelled":
                time.sleep(0.2)
            send(conn, response)

        self.bridge._send = slow_send
        move = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.addCleanup(move.close)
        move.connect(self.socket_path)
        move.sendall(b'{"tool":"move","distance_meters":0.5}\n')
        _, complete = self._take_pending()
        replies = []
        cancel_thread = threading.Thread(target=lambda: replies.append(request_motion_intent(self.socket_path, "cancel", timeout=2.0)))
        cancel_thread.start()

        cancels = []
        deadline = time.monotonic() + 2.0
        while not cancels and time.monotonic() < deadline:
            cancels = self.bridge.take_cancels()
            time.sleep(0.01)
        self.assertEqual(len(cancels), 1)
        self.assertEqual(replies, [])

        # What the main loop does: end the move, then say the cancel is done.
        complete({"ok": False, "error": "cancelled"})
        cancels[0].set()
        cancel_thread.join(timeout=2.0)
        self.assertEqual(replies, [{"ok": True, "result": "cancelled"}])
        move.setblocking(False)
        self.assertEqual(json.loads(move.recv(4096)), {"ok": False, "error": "cancelled"})

    def test_cancel_drops_a_move_that_has_not_started(self):
        replies = []
        move = threading.Thread(target=lambda: replies.append(request_motion_intent(self.socket_path, "move", timeout=2.0, distance_meters=0.5)))
        move.start()
        while self.bridge._pending is None:
            time.sleep(0.01)
        self.assertEqual(request_motion_intent(self.socket_path, "cancel", timeout=2.0), {"ok": True, "result": "cancelled"})
        move.join(timeout=2.0)
        self.assertEqual(replies, [{"ok": False, "error": "cancelled"}])
        self.assertIsNone(self.bridge.take_pending())

    def test_a_cancel_the_main_loop_never_hears_is_not_reported_as_done(self):
        self.bridge._CANCEL_TIMEOUT = 0.05
        move = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.addCleanup(move.close)
        move.connect(self.socket_path)
        move.sendall(b'{"tool":"move","distance_meters":0.5}\n')
        _, complete = self._take_pending()
        self.assertEqual(request_motion_intent(self.socket_path, "cancel", timeout=2.0), {"ok": False, "error": "cancel_timed_out"})
        complete({"ok": True})


class MotionIntentClientErrorTest(unittest.TestCase):
    def test_missing_socket_returns_motion_socket_missing(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            missing = os.path.join(tmpdir, "nope.sock")
            result = request_motion_intent(missing, "wiggle", timeout=0.5)
        self.assertEqual(result, {"ok": False, "error": "motion_socket_missing"})

    def test_stale_socket_returns_motion_socket_refused(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            socket_path = os.path.join(tmpdir, "stale.sock")
            server = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
            server.bind(socket_path)
            server.close()
            result = request_motion_intent(socket_path, "wiggle", timeout=0.5)
        self.assertEqual(result, {"ok": False, "error": "motion_socket_refused"})

    def test_no_response_when_server_closes_silently(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            socket_path = os.path.join(tmpdir, "silent.sock")
            server = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
            server.bind(socket_path)
            server.listen(1)

            def accept_and_close():
                conn, _ = server.accept()
                # Drain the request so the close happens after send completes —
                # this exercises the "server replied with nothing" path.
                conn.recv(4096)
                conn.close()

            thread = threading.Thread(target=accept_and_close, daemon=True)
            thread.start()
            try:
                result = request_motion_intent(socket_path, "wiggle", timeout=1.0)
            finally:
                thread.join(timeout=1.0)
                server.close()

        self.assertEqual(result, {"ok": False, "error": "no_response"})


class MotionToolDispatchTest(unittest.TestCase):
    def test_motion_tool_calls_caller_and_feeds_result_back(self):
        async def run():
            calls: list[tuple[str, dict]] = []

            def fake_caller(tool, **params):
                calls.append((tool, params))
                return {"ok": True, "result": "completed"}

            class FakeResponses:
                def __init__(self):
                    self.requests: list[dict] = []

                async def create(self, **kwargs):
                    self.requests.append(kwargs)
                    if len(self.requests) == 1:
                        events = [
                            SimpleNamespace(
                                type="response.output_item.done",
                                item=SimpleNamespace(
                                    type="function_call",
                                    name="express",
                                    arguments='{"kind": "wiggle"}',
                                    call_id="call_1",
                                ),
                            ),
                            SimpleNamespace(
                                type="response.completed",
                                response=SimpleNamespace(id="resp_1"),
                            ),
                        ]
                    else:
                        events = [
                            SimpleNamespace(type="response.output_text.delta", delta="Wiggled."),
                            SimpleNamespace(
                                type="response.completed",
                                response=SimpleNamespace(id="resp_2"),
                            ),
                        ]

                    async def stream():
                        for event in events:
                            yield event

                    return stream()

            fake_responses = FakeResponses()

            chunks = [
                chunk
                async for chunk in stream_openai_words(
                    [{"role": "user", "content": "Wiggle please"}],
                    SimpleNamespace(responses=fake_responses),
                    VoiceState("test-voice"),
                    motion_intent_caller=fake_caller,
                )
            ]

            self.assertEqual(calls, [("express", {"kind": "wiggle"})])
            self.assertEqual(chunks, ["Wiggled."])
            second_input = fake_responses.requests[1]["input"]
            self.assertEqual(second_input[0]["type"], "function_call_output")
            self.assertEqual(second_input[0]["call_id"], "call_1")
            self.assertEqual(
                json.loads(second_input[0]["output"]),
                {"ok": True, "result": "completed"},
            )

        asyncio.run(run())

    def test_motion_tool_with_no_caller_reports_motion_caller_missing(self):
        async def run():
            class FakeResponses:
                def __init__(self):
                    self.requests: list[dict] = []

                async def create(self, **kwargs):
                    self.requests.append(kwargs)
                    if len(self.requests) == 1:
                        events = [
                            SimpleNamespace(
                                type="response.output_item.done",
                                item=SimpleNamespace(
                                    type="function_call",
                                    name="move",
                                    call_id="call_x",
                                ),
                            ),
                            SimpleNamespace(
                                type="response.completed",
                                response=SimpleNamespace(id="resp_1"),
                            ),
                        ]
                    else:
                        events = [
                            SimpleNamespace(type="response.output_text.delta", delta="Sorry."),
                            SimpleNamespace(
                                type="response.completed",
                                response=SimpleNamespace(id="resp_2"),
                            ),
                        ]

                    async def stream():
                        for event in events:
                            yield event

                    return stream()

            fake_responses = FakeResponses()

            chunks = [
                chunk
                async for chunk in stream_openai_words(
                    [{"role": "user", "content": "Move forward"}],
                    SimpleNamespace(responses=fake_responses),
                    VoiceState("test-voice"),
                )
            ]

            self.assertEqual(chunks, ["Sorry."])
            second_input = fake_responses.requests[1]["input"]
            self.assertEqual(
                json.loads(second_input[0]["output"]),
                {"ok": False, "error": "motion_caller_missing"},
            )

        asyncio.run(run())


if __name__ == "__main__":
    unittest.main()
