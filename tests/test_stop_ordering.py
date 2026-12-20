"""Stops, held up against the real receivers.

Voice2's `Wheels` talks to the real motion service (with a fake motor board,
so we can see every wheel command) and to the real nav request handler. The
question each test asks: can anything heard before a stop move the wheels
after it?

The nav node is the half-built one `TripTest` makes; only its status is cut
down, since the full one needs a running ROS node.
"""

import asyncio
import json
import os
import sys
import tempfile
import time
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(__file__))
sys.path.insert(0, os.path.join(ROOT, "src"))
sys.path.insert(0, os.path.join(ROOT, "tests"))

import test_nav_node
import test_voice2_sim
from voice2 import wheels
from voice2.conversation import Request
from voice2.wheels import Wheels


def turn(seconds):
    return {"direction": "toward_left_wheel", "duration_seconds": seconds}


def heard_now(text):
    """A request heard this moment, its words already final."""
    request = Request(time.monotonic(), text)
    request.confirmed.set()
    return request


class StopOrderingTest(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        folder = self.enterContext(tempfile.TemporaryDirectory())
        self.robot = test_voice2_sim.RealRobot(folder)
        self.addCleanup(self.robot.close)
        test_nav_node.TripTest.setUp(self)    # builds self.node
        self.node.status = lambda: {"goal": self.node.goal, "nav_lock": self.node.nav_lock}
        self.nav_heard = []     # every nav command, in the order it arrived
        self.nav_socket = os.path.join(folder, "nav.sock")
        server = await asyncio.start_unix_server(self.serve_nav, self.nav_socket)
        self.addAsyncCleanup(server.wait_closed)
        self.addCleanup(server.close)
        while not os.path.exists(self.robot.motion_socket):
            await asyncio.sleep(0.01)
        self.events = asyncio.Queue()
        self.wheels = Wheels(self.events, self.robot.motion_socket, self.nav_socket)

    async def serve_nav(self, reader, writer):
        message = json.loads(await reader.readline())
        self.nav_heard.append(message["cmd"])
        reply = await asyncio.to_thread(self.node.handle_request, message)
        writer.write((json.dumps(reply) + "\n").encode())
        await writer.drain()
        writer.close()

    async def until(self, condition):
        while not condition():
            await asyncio.sleep(0.01)

    def outcome(self, reply):
        return {key: reply[key] for key in ("ok", "result", "error") if key in reply}

    async def test_a_newer_request_takes_the_wheels_mid_move(self):
        first = heard_now("Turn left.")
        first_move = asyncio.create_task(self.wheels.take(first, "diagnostic_turn", **turn(3.0)))
        await self.until(self.robot.move_running)

        second = heard_now("No, turn the other way.")
        second_reply = await self.wheels.take(second, "diagnostic_turn", **turn(0.2))

        self.assertEqual(self.outcome(await first_move), {"ok": False, "error": "cancelled"})
        self.assertEqual(self.outcome(second_reply), {"ok": True, "result": "completed"})
        self.assertEqual(self.events.get_nowait()[:2], ("work_ended", first))

    async def test_a_stop_mid_move_ends_it_and_nothing_heard_before_it_moves_again(self):
        move = asyncio.create_task(self.wheels.take(heard_now("Turn left."), "diagnostic_turn", **turn(3.0)))
        await self.until(self.robot.move_running)
        older = heard_now("Go forward a bit.")     # heard just before the stop, acted on after it

        self.wheels.halt(time.monotonic())
        self.assertEqual(self.outcome(await move), {"ok": False, "error": "stopped"})
        commands_at_stop = len(self.robot.motor.commands)

        self.assertEqual(await self.wheels.take(older, "diagnostic_turn", **turn(1.0)), {"ok": False, "error": "stopped"})
        # The bridge refuses it too, for a caller that skips the check in Wheels.
        reply = await self.wheels.ask_motion("diagnostic_turn", heard_at=older.heard_at, **turn(1.0))
        self.assertEqual(reply, {"ok": False, "error": "stopped"})
        await asyncio.sleep(0.1)   # several control ticks
        self.assertEqual([command for command in self.robot.motor.commands[commands_at_stop:] if command != (0, 0)], [])

    async def test_an_older_move_held_back_until_after_the_stop_tick_never_turns_a_wheel(self):
        heard_at = time.monotonic()
        reader, writer = await asyncio.open_unix_connection(self.robot.motion_socket)   # connected, nothing sent yet

        self.wheels.halt(time.monotonic())
        await asyncio.gather(*self.wheels.stop_sends)
        await asyncio.sleep(0.1)   # the motion service has taken the stop on its tick
        writer.write((json.dumps({"tool": "diagnostic_turn", "heard_at": heard_at, **turn(1.0)}) + "\n").encode())
        reply = json.loads(await reader.readline())
        writer.close()

        self.assertEqual(reply, {"ok": False, "error": "stopped"})
        await asyncio.sleep(0.1)
        self.assertFalse(self.robot.wheels_turned())

    async def test_a_request_heard_after_the_stop_moves(self):
        self.wheels.halt(time.monotonic())
        await asyncio.gather(*self.wheels.stop_sends)
        reply = await self.wheels.take(heard_now("Turn left."), "diagnostic_turn", **turn(0.2))
        self.assertEqual(self.outcome(reply), {"ok": True, "result": "completed"})
        self.assertTrue(self.robot.wheels_turned())

    async def test_a_nav_stop_with_no_trip_refuses_an_older_trip_that_arrives_later(self):
        heard_at = time.monotonic()
        self.wheels.halt(time.monotonic())
        await asyncio.gather(*self.wheels.stop_sends)
        reply = await self.wheels.ask_nav("navigate_to", place="kitchen", heard_at=heard_at)
        self.assertEqual(reply, {"ok": True, "accepted": False, "reason": "stopped"})
        self.assertIsNone(self.node.goal)

    async def test_stop_then_kitchen_waits_for_the_lock_then_asks_once(self):
        # The stop just ended a voice move, so the nav node holds its lock a moment.
        self.node.nav_lock = True
        asyncio.get_running_loop().call_later(0.5, setattr, self.node, "nav_lock", False)

        reply = await self.wheels.take(heard_now("Go to the kitchen."), "navigate_to", place="kitchen")

        self.assertTrue(reply["accepted"])
        self.assertEqual(self.nav_heard.count("navigate_to"), 1)
        self.assertEqual(self.node.goal["target"], "kitchen")

    async def test_a_lock_held_past_the_limit_is_reported_as_refused(self):
        self.node.nav_lock = True
        with mock.patch.object(wheels, "NAV_LOCK_POLL_SECS", 0.01):
            reply = await self.wheels.take(heard_now("Go to the kitchen."), "navigate_to", place="kitchen")
        self.assertEqual(reply, {"ok": True, "accepted": False, "reason": "wheels_busy"})
        self.assertIsNone(self.wheels.working_for)
        self.assertIsNone(self.node.goal)


if __name__ == "__main__":
    unittest.main()
