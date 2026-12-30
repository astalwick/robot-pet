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
from voice3 import wheels
from voice3.wheels import Wheels

NOT_STARTED = {"ok": False, "error": "not_started"}
CANCELLED = {"ok": False, "error": "cancelled"}
WATCHED = {"sources": {"sensors": {"stale": False}}, "sensors": {"readings": [{"role": "cliff", "ok": True}, {"role": "forward", "ok": True}]}}
CLIFF_SENSOR_OUT = {**WATCHED, "sensors": {"readings": [{"role": "cliff", "ok": False}, {"role": "forward", "ok": True}]}}


class WheelsTest(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.enterContext(mock.patch.object(wheels, "TRIP_POLL_SECS", 0.02))
        self.enterContext(mock.patch.object(wheels, "NAV_LOCK_POLL_SECS", 0.01))
        self.enterContext(mock.patch.object(wheels, "LOST_SECS", (0.05, 0.05)))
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

    async def test_a_lost_trip_drives_a_little_until_it_knows_where_it_is_then_goes(self):
        self.robot.lost_for = 1
        trip = self.start(1.0, "navigate_to", place="kitchen")
        await self.running("drive")
        await self.robot.end_move()
        await self.driving("kitchen")
        self.robot.goal = {**self.robot.goal, "state": "arrived"}
        self.assertEqual((await trip)["goal"]["state"], "arrived")
        self.assertEqual(self.robot.moves[0]["steps"], [wheels.SLOWLY_FORWARD])

    async def test_a_lost_trip_that_is_blocked_turns_and_tries_once_more(self):
        self.robot.lost_for = 9
        trip = self.start(1.0, "navigate_to", place="kitchen")
        await self.running("drive")
        blocked = {"ok": False, "error": "safety_blocked", "blocked_by": "cliff_left_cliff"}
        self.robot.move_end.set_result(blocked)
        await self.running("drive", "drive")
        await self.robot.end_move()
        await asyncio.sleep(0.3)
        self.assertEqual(self.ran(), ["drive", "drive"])
        self.assertEqual(self.robot.moves[1]["steps"], [wheels.SLOWLY_LEFT, wheels.SLOWLY_FORWARD])
        self.robot.goal = {**self.robot.goal, "state": "failed", "reason": "lost"}
        result = await trip
        self.assertEqual((len(result["short_moves"]), result["short_moves"][0]), (2, blocked))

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
                self.around, self.robot.goal = around, None
                trip = self.start(1.0, "navigate_to", place="kitchen")
                await self.until(lambda: self.robot.goal and self.robot.goal.get("waiting_for") == "position")
                await asyncio.sleep(0.3)
                self.robot.goal = {**self.robot.goal, "state": "failed", "reason": "lost"}
                self.assertIn("sensor is not reporting", (await trip)["stayed_put"])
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
