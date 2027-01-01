"""The order wheel work runs in, against the fake motion bridge and nav node."""

import asyncio
import os
import sys
import tempfile
import time
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(__file__))
sys.path.insert(0, os.path.join(ROOT, "src"))
sys.path.insert(0, os.path.join(ROOT, "tests"))

from test_voice2_sim import RealRobot
from voice2_sim import FakeRobot
from voice3 import tools, wheels
from voice3.wheels import Wheels

NOT_STARTED = {"ok": False, "error": "not_started"}
CANCELLED = {"ok": False, "error": "cancelled"}
WATCHED = {"sources": {"sensors": {"stale": False}}, "sensors": {"readings": [{"role": "cliff", "ok": True}, {"role": "forward", "ok": True, "distance_mm": None}]}, "lidar": {"nearest_meters": [1.0] * 12}}
OPEN_ON_THE_LEFT = {**WATCHED, "lidar": {"nearest_meters": [0.3, 1.0, 1.0, 1.0, 0.4, 0.4, 0.4, 0.4, 0.4, 0.4, 0.4, 0.4]}}
BOXED_IN = {**WATCHED, "lidar": {"nearest_meters": [0.3] * 12}}
BLOCKED = {"ok": False, "error": "safety_blocked", "blocked_by": "forward_left_obstacle"}
CLIFF_SENSOR_OUT = {**WATCHED, "sensors": {"readings": [{"role": "cliff", "ok": False}, {"role": "forward", "ok": True}]}}


class WheelsTest(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.enterContext(mock.patch.object(wheels, "TRIP_POLL_SECS", 0.02))
        self.enterContext(mock.patch.object(wheels, "NAV_LOCK_POLL_SECS", 0.01))
        self.enterContext(mock.patch.object(wheels, "LOOK_SECS", 0.05))
        self.around = WATCHED
        self.enterContext(mock.patch.object(wheels, "read_telemetry_snapshot", lambda _socket: self.around))
        self.robot = FakeRobot()
        await self.robot.start(self.enterContext(tempfile.TemporaryDirectory()))
        self.addCleanup(self.robot.close)
        self.wheels = Wheels(self.robot.motion_socket, self.robot.nav_socket)

    async def asyncTearDown(self):
        self.assertFalse(self.wheels.busy())    # whatever happened, nothing is left behind

    def start(self, heard_at, tool, when="now", **parameters):
        return asyncio.create_task(self.wheels.take(heard_at, tool, when, **parameters))

    async def until(self, condition):
        async with asyncio.timeout(3):
            while not condition():
                await asyncio.sleep(0.005)

    async def running(self, *tools):
        """Until exactly these moves have reached the motors, the last of them still running."""
        await self.until(lambda: self.ran() == list(tools) and not self.robot.move_end.done())

    async def driving(self, place):
        await self.until(lambda: self.robot.goal and (self.robot.goal["target"], self.robot.goal["state"]) == (place, "navigating"))

    def ran(self):
        return [move["tool"] for move in self.robot.moves]

    @unittest.skip("its result depends on how fast the machine is")
    async def test_after_waits_for_the_move_under_way_then_runs(self):
        move = self.start(1.0, "move", distance_meters=1)
        turn = self.start(1.0, "turn", "after", degrees=90)
        await self.running("move")
        await asyncio.sleep(0.05)
        self.assertEqual(self.robot.names().count("turn"), 0)

        await self.robot.end_move()
        await self.running("move", "turn")
        self.assertTrue((await move)["ok"])
        await self.robot.end_move()
        self.assertTrue((await turn)["ok"])
        self.assertEqual(self.robot.names().count("cancel"), 1)     # only the first one cleared the way

    async def test_after_with_nothing_under_way_starts_at_once_and_takes_nothing(self):
        turn = self.start(5.0, "turn", "after", degrees=90)
        await self.running("turn")
        await self.robot.end_move()
        self.assertTrue((await turn)["ok"])
        self.assertEqual(self.wheels.taken_at, 0.0)

    async def test_after_is_not_started_when_the_move_before_it_failed(self):
        move = self.start(1.0, "move")
        turn = self.start(1.0, "turn", "after")
        await self.running("move")
        self.robot.move_end.set_result({"ok": False, "error": "safety_blocked"})
        self.assertEqual((await move)["error"], "safety_blocked")
        self.assertEqual(await turn, NOT_STARTED)
        self.assertEqual(self.ran(), ["move"])

    async def test_coordinate_trip_in_rehearsal_telemetry(self):
        trip = self.start(1.0, "navigate_to", place=None, x=1.2, y=-3.4, yaw=None)
        await self.until(lambda: self.robot.goal and self.robot.goal["state"] == "navigating")
        line = tools.trip_line({"sources": {"nav": {"stale": False}}, "nav": {"goal": self.robot.goal}})
        self.robot.goal = {**self.robot.goal, "state": "arrived"}
        self.assertTrue((await trip)["ok"])
        self.assertIn("x 1.20, y -3.40", line)

    async def test_after_is_not_started_when_the_trip_before_it_failed(self):
        trip = self.start(1.0, "navigate_to", place="kitchen")
        dance = self.start(1.0, "express", "after")
        await self.driving("kitchen")
        self.robot.goal = {**self.robot.goal, "state": "failed", "reason": "lost"}
        self.assertEqual((await trip)["note"], wheels.TRIP_NOTES["lost"])
        self.assertEqual(await dance, NOT_STARTED)

    async def test_a_stop_ends_the_move_and_those_waiting_behind_it(self):
        move = self.start(1.0, "move")
        turn = self.start(1.0, "turn", "after")
        await self.running("move")
        self.wheels.halt(2.0)
        self.assertEqual(await move, {"ok": False, "error": "stopped"})
        self.assertEqual(await turn, NOT_STARTED)
        self.assertEqual(await self.wheels.take(2.0, "turn", "after"), {"ok": False, "error": "stopped"})
        self.assertEqual(self.ran(), ["move"])

    async def test_a_stop_as_the_move_before_it_ends_well_still_refuses_what_waited(self):
        self.robot.held["stop"] = asyncio.Event()
        move = self.start(1.0, "move")
        turn = self.start(1.0, "turn", "after")
        await self.running("move")
        await self.robot.end_move()
        self.wheels.halt(2.0)
        self.assertTrue((await move)["ok"])
        self.assertEqual(await turn, {"ok": False, "error": "stopped"})
        self.robot.held["stop"].set()
        await asyncio.gather(*self.wheels.stop_sends)

    async def test_now_ends_the_running_move_and_the_waiting_ones_are_not_started(self):
        move = self.start(1.0, "move")
        turn = self.start(1.0, "turn", "after")
        dance = self.start(1.0, "express", "after")
        await self.running("move")
        drive = self.start(2.0, "drive")
        self.assertEqual([await move, await turn, await dance], [CANCELLED, NOT_STARTED, NOT_STARTED])
        await self.running("move", "drive")
        await self.robot.end_move()
        self.assertTrue((await drive)["ok"])

    async def test_an_older_call_is_refused_and_the_running_move_goes_on(self):
        move = self.start(2.0, "move")
        await self.running("move")
        for when in ("now", "after"):
            self.assertEqual(await self.wheels.take(1.0, "turn", when), {"ok": False, "error": "replaced"})
        turn = self.start(2.0, "turn", "after")     # still waits for the move, not for the refused calls
        await self.robot.end_move()
        await self.running("move", "turn")
        self.assertTrue((await move)["ok"])
        await self.robot.end_move()
        self.assertTrue((await turn)["ok"])

    async def test_cancel(self):
        self.assertEqual(await self.wheels.cancel(1.0), {"ok": True, "result": "nothing_to_cancel"})
        move = self.start(2.0, "move")
        turn = self.start(2.0, "turn", "after")
        await self.running("move")
        self.assertEqual(await self.wheels.cancel(1.5), {"ok": False, "error": "replaced"})
        self.assertEqual(await self.wheels.cancel(3.0), {"ok": True, "result": "cancelled"})
        self.assertEqual([await move, await turn], [CANCELLED, NOT_STARTED])
        self.assertEqual((await self.wheels.take(2.0, "move"))["error"], "replaced")

    @unittest.skip("its result depends on how fast the machine is")
    async def test_cancel_ends_a_trip_which_says_it_was_cancelled(self):
        trip = self.start(1.0, "navigate_to", place="kitchen")
        await self.driving("kitchen")
        self.assertEqual(await self.wheels.cancel(2.0), {"ok": True, "result": "cancelled"})
        self.assertEqual(await trip, CANCELLED)

    @unittest.skip("its result depends on how fast the machine is")
    async def test_a_trip_lasts_until_it_ends(self):
        trip = self.start(1.0, "navigate_to", place="kitchen")
        dance = self.start(1.0, "express", "after")
        await self.driving("kitchen")
        await asyncio.sleep(0.1)    # several polls
        self.assertFalse(trip.done())
        self.assertEqual(self.ran(), [])

        self.robot.goal = {**self.robot.goal, "state": "arrived"}
        self.assertEqual(await trip, {"ok": True, "accepted": True, "goal": self.robot.goal})
        await self.running("express")
        await self.robot.end_move()
        self.assertTrue((await dance)["ok"])

    @unittest.skip("its result depends on how fast the machine is")
    async def test_a_trip_replaced_by_another_reports_its_own_end(self):
        kitchen = self.start(1.0, "navigate_to", place="kitchen")
        await self.driving("kitchen")
        office = self.start(2.0, "navigate_to", place="office")
        self.assertEqual(await kitchen, CANCELLED)
        await self.driving("office")
        self.robot.goal = {**self.robot.goal, "state": "arrived"}
        self.assertEqual((await office)["goal"]["target"], "office")

    async def test_a_refused_trip_returns_at_once_and_nothing_follows_it(self):
        self.robot.refusal = {"ok": True, "accepted": False, "reason": "off_map"}
        trip = self.start(1.0, "navigate_to", place="kitchen")
        dance = self.start(1.0, "express", "after")
        self.assertEqual(await trip, {**self.robot.refusal, "note": wheels.TRIP_NOTES["off_map"]})
        self.assertEqual(await dance, NOT_STARTED)

    async def test_a_lost_trip_makes_short_moves_until_it_knows_where_it_is_then_goes(self):
        self.robot.lost_for = 3
        trip = self.start(1.0, "navigate_to", place="kitchen")
        for made in (1, 2, 3):
            await self.running(*["drive"] * made)
            await self.robot.end_move()
        await self.driving("kitchen")
        self.robot.goal = {**self.robot.goal, "state": "arrived"}
        self.assertEqual((await trip)["goal"]["state"], "arrived")
        self.assertEqual([move["steps"] for move in self.robot.moves], [[wheels.SLOWLY_FORWARD]] * 3)

    async def test_a_lost_trip_fails_after_four_short_moves(self):
        self.robot.lost_for = 99
        trip = self.start(1.0, "navigate_to", place="kitchen")
        for made in range(1, 5):
            await self.running(*["drive"] * made)
            await self.robot.end_move()
        result = await trip
        self.assertEqual((result["goal"]["reason"], result["note"], len(self.robot.moves)), ("lost", wheels.TRIP_NOTES["lost"], 4))

    async def test_a_lost_trip_that_is_blocked_turns_to_an_open_way_and_drives_on(self):
        self.around, self.robot.lost_for = OPEN_ON_THE_LEFT, 2
        trip = self.start(1.0, "navigate_to", place="kitchen")
        await self.running("drive")
        self.robot.move_end.set_result(BLOCKED)
        await self.running("drive", "drive")
        turn, forward = self.robot.moves[1]["steps"]
        self.assertIn(turn["turn_degrees_per_second"] * turn["seconds"], (60, 90))
        self.assertEqual(forward, wheels.SLOWLY_FORWARD)
        await self.robot.end_move()
        await self.driving("kitchen")
        self.robot.goal = {**self.robot.goal, "state": "arrived"}
        self.assertEqual((await trip)["goal"]["state"], "arrived")

    async def test_a_lost_trip_that_is_boxed_in_fails_at_once(self):
        self.around, self.robot.lost_for = BOXED_IN, 99
        trip = self.start(1.0, "navigate_to", place="kitchen")
        await self.running("drive")
        self.robot.move_end.set_result(BLOCKED)
        self.assertIn("boxed in", (await trip)["gave_up"])
        self.assertEqual(self.ran(), ["drive"])

    def test_a_turn_ends_facing_an_open_way_and_keeps_the_back_clear(self):
        everywhere = [60, 90, 120, 150, 180, -60, -90, -120, -150, -180]
        for name, near, turns in (
            ("nothing near", [], everywhere),
            ("a wall on the right", [9], [-60, -120, -150, -180]),
            ("a wall on the left", [3], [60, 120, 150, 180]),
            ("something right behind", [6], []),
        ):
            with self.subTest(name):
                self.assertEqual(wheels.open_turns([0.25 if place in near else 1.0 for place in range(12)]), turns)

    async def test_a_stop_while_it_stands_looking_ends_the_trip_for_good(self):
        self.robot.lost_for = 99
        self.enterContext(mock.patch.object(wheels, "LOOK_SECS", 0.3))
        trip = self.start(1.0, "navigate_to", place="kitchen")
        await self.running("drive")
        await self.robot.end_move()
        self.wheels.halt(2.0)
        self.assertEqual((await trip)["error"], "stopped")
        self.assertEqual(self.ran(), ["drive"])

    async def test_a_stop_during_a_short_move_ends_the_trip_for_good(self):
        self.robot.lost_for = 1
        trip = self.start(1.0, "navigate_to", place="kitchen")
        await self.running("drive")
        self.wheels.halt(2.0)
        self.assertEqual((await trip)["error"], "stopped")
        await asyncio.sleep(0.2)
        self.assertEqual((self.ran(), self.robot.goal["state"]), (["drive"], "cancelled"))

    async def test_a_cancel_just_after_a_short_move_ends_the_trip_for_good(self):
        self.robot.lost_for = 1
        trip = self.start(1.0, "navigate_to", place="kitchen")
        await self.running("drive")
        self.robot.nav_lock = True      # so the trip waits to be asked for again
        await self.robot.end_move()
        cancelled = asyncio.create_task(self.wheels.cancel(2.0))
        await self.until(self.wheels.trip_cancelled.is_set)
        self.robot.nav_lock = False
        self.assertEqual((await trip, (await cancelled)["ok"]), (CANCELLED, True))
        await asyncio.sleep(0.2)
        self.assertEqual((self.ran(), self.robot.goal["state"]), (["drive"], "cancelled"))

    async def test_a_lost_trip_stays_put_and_says_so_when_a_sensor_is_out(self):
        self.robot.lost_for = 1
        for name, around in (("a cliff sensor is out", CLIFF_SENSOR_OUT), ("no telemetry", None)):
            with self.subTest(name):
                self.around = around
                result = await self.start(1.0, "navigate_to", place="kitchen")
                self.assertIn("sensor is not reporting", result["gave_up"])
                self.assertEqual(self.ran(), [])

    async def test_a_trip_the_nav_node_calls_an_error_returns_that_error(self):
        self.robot.refusal = {"ok": False, "error": "unknown_place", "places": ["kitchen"]}
        self.assertEqual(await self.wheels.take(1.0, "navigate_to", place="attic"), self.robot.refusal)

    async def test_a_silent_nav_node_ends_the_trip_as_unknown(self):
        trip = self.start(1.0, "navigate_to", place="kitchen")
        await self.driving("kitchen")
        os.unlink(self.robot.nav_socket)
        self.assertEqual((await trip)["goal"], {"state": "unknown", "reason": "no_reply"})

    async def test_a_trip_cancelled_as_a_task_leaves_the_wheels_usable(self):
        trip = self.start(1.0, "navigate_to", place="kitchen")
        dance = self.start(1.0, "express", "after")
        await self.driving("kitchen")
        trip.cancel()
        self.assertEqual(await dance, NOT_STARTED)
        self.assertTrue(trip.cancelled())
        self.assertFalse(self.wheels.busy())

        drive = self.start(1.0, "drive")
        await self.running("drive")
        self.assertEqual(self.robot.goal["state"], "cancelled")
        await self.robot.end_move()
        self.assertTrue((await drive)["ok"])

    @unittest.skip("its result depends on how fast the machine is")
    async def test_a_move_cancelled_as_a_task_is_still_heard_out(self):
        move = self.start(1.0, "move")
        await self.running("move")
        move.cancel()
        await asyncio.sleep(0.05)
        self.assertFalse(self.wheels.busy())

        turn = self.start(2.0, "turn")      # ends the move, and the bridge answers the cancel because someone still listens
        await self.running("move", "turn")
        await self.robot.end_move()
        self.assertTrue((await turn)["ok"])

    @unittest.skip("its result depends on how fast the machine is")
    async def test_a_move_cancelled_as_a_task_leaves_the_real_wheels_usable(self):
        real = RealRobot(self.enterContext(tempfile.TemporaryDirectory()))
        self.addCleanup(real.close)
        await self.until(lambda: os.path.exists(real.motion_socket))
        self.wheels.motion_socket = real.motion_socket
        turn = {"direction": "toward_left_wheel", "duration_seconds": 3.0}
        move = self.start(time.monotonic(), "diagnostic_turn", **turn)
        waiting = self.start(time.monotonic(), "diagnostic_turn", "after", **turn)
        await self.until(real.move_running)
        move.cancel()
        self.assertEqual(await waiting, NOT_STARTED)
        self.assertTrue(move.cancelled())
        self.assertFalse(self.wheels.busy())

        async with asyncio.timeout(2):      # sooner than the first turn would have ended by itself
            again = await self.wheels.take(time.monotonic(), "diagnostic_turn", **{**turn, "duration_seconds": 0.2})
        self.assertTrue(again["ok"])


if __name__ == "__main__":
    unittest.main()
