"""The fake motion socket, held up against the real motion bridge and motion service.

Each scenario runs twice, once against `FakeRobot` and once against the real
`MotionRunner` with a fake motor board, and both must answer the same way.
Moves are timed diagnostic turns, so the real ones end on their own.
"""

import asyncio
import json
import logging
import os
import sys
import tempfile
import threading
import unittest

ROOT = os.path.dirname(os.path.dirname(__file__))
sys.path.insert(0, os.path.join(ROOT, "src"))
sys.path.insert(0, os.path.join(ROOT, "tests"))

from robot_motion import MotionConfig, MotionRunner
from test_robot_motion import FakeMotor
from voice2_sim import FakeRobot

TURN = {"tool": "diagnostic_turn", "direction": "toward_left_wheel", "duration_seconds": 1.0}


class RealRobot:
    """The motion service on a thread of its own, with its bridge on a temporary socket."""

    def __init__(self, folder):
        self.motion_socket = os.path.join(folder, "motion.sock")
        self.motor = None   # opened by the motion service when a move wants the wheels
        self.runner = MotionRunner(
            MotionConfig(
                loop_interval=0.02,
                sensors_config_path=os.path.join(folder, "sensors.json"),
                telemetry_subscribe_socket=os.path.join(folder, "telemetry.sock"),
                motion_intent_socket=self.motion_socket,
            ),
            motor_factory=self.open_motor,
            telemetry_publisher=lambda *_args: True,
        )
        self.runner._rail_on = True   # nothing here plays robot-battery
        self.thread = threading.Thread(target=self.runner.run_forever, daemon=True)
        self.thread.start()

    def open_motor(self):
        self.motor = FakeMotor()
        return self.motor

    def wheels_turned(self):
        return self.motor is not None and any(command != (0, 0) for command in self.motor.commands)

    def move_running(self):
        return self.runner.pending_intent_complete is not None

    def move_waiting(self):
        return self.runner.intent_bridge is not None and self.runner.intent_bridge._pending is not None

    async def end_move(self):
        while self.move_running():   # a timed turn ends by itself
            await asyncio.sleep(0.01)

    def close(self):
        self.runner.request_stop()
        self.thread.join(timeout=2.0)


class SimRobot(FakeRobot):
    def move_running(self):
        return not self.move_end.done()

    def move_waiting(self):
        return self.waiting is not None

    async def end_move(self):
        self.move_end.set_result({"ok": True, "result": "completed"})


class MotionSocketTest(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        logging.disable(logging.CRITICAL)
        self.addCleanup(logging.disable, logging.NOTSET)
        self.folder = self.enterContext(tempfile.TemporaryDirectory())

    async def both(self, scenario):
        """The scenario's answers from the fake and from the real thing."""
        # Each in a folder of its own: a closed asyncio server leaves its socket file behind.
        os.mkdir(os.path.join(self.folder, "sim"))
        os.mkdir(os.path.join(self.folder, "real"))
        sim = SimRobot()
        await sim.start(os.path.join(self.folder, "sim"))
        try:
            from_sim = await asyncio.wait_for(scenario(sim), 5)
        finally:
            sim.close()
        real = RealRobot(os.path.join(self.folder, "real"))
        try:
            await self.until(lambda: os.path.exists(real.motion_socket))
            from_real = await asyncio.wait_for(scenario(real), 10)
        finally:
            real.close()
        return from_sim, from_real

    async def until(self, condition):
        while not condition():
            await asyncio.sleep(0.01)

    async def ask(self, robot, message):
        reader, writer = await asyncio.open_unix_connection(robot.motion_socket)
        writer.write((json.dumps(message) + "\n").encode())
        await writer.drain()
        reply = json.loads(await reader.readline())
        writer.close()
        return {key: reply[key] for key in ("ok", "result", "error") if key in reply}

    async def test_one_move_runs_one_waits_and_a_third_is_busy(self):
        async def scenario(robot):
            first = asyncio.create_task(self.ask(robot, TURN))
            await self.until(robot.move_running)
            second = asyncio.create_task(self.ask(robot, TURN))
            await self.until(robot.move_waiting)
            busy = await self.ask(robot, TURN)
            await robot.end_move()
            await self.until(lambda: first.done() and robot.move_running())
            await robot.end_move()
            return [busy, await first, await second]

        from_sim, from_real = await self.both(scenario)
        self.assertEqual(from_sim, from_real)
        self.assertEqual(from_real, [
            {"ok": False, "error": "busy"},
            {"ok": True, "result": "completed"},
            {"ok": True, "result": "completed"},
        ])

    async def test_a_stop_fails_the_running_move_and_the_waiting_one(self):
        async def scenario(robot):
            first = asyncio.create_task(self.ask(robot, TURN))
            await self.until(robot.move_running)
            second = asyncio.create_task(self.ask(robot, TURN))
            await self.until(robot.move_waiting)
            stop = await self.ask(robot, {"tool": "stop"})
            return [stop, await first, await second]

        from_sim, from_real = await self.both(scenario)
        self.assertEqual(from_sim, from_real)
        self.assertEqual(from_real, [
            {"ok": True, "result": "stopping"},
            {"ok": False, "error": "stopped"},
            {"ok": False, "error": "stopped"},
        ])

    async def test_a_stop_with_nothing_running_holds_nothing_back(self):
        async def scenario(robot):
            stop = await self.ask(robot, {"tool": "stop"})
            await asyncio.sleep(0.1)    # past the next control tick
            move = asyncio.create_task(self.ask(robot, TURN))
            await self.until(robot.move_running)
            await robot.end_move()
            return [stop, await move]

        from_sim, from_real = await self.both(scenario)
        self.assertEqual(from_sim, from_real)
        self.assertEqual(from_real, [{"ok": True, "result": "stopping"}, {"ok": True, "result": "completed"}])

    async def test_cancel_answers_after_the_running_move_has_answered(self):
        async def scenario(robot):
            move = asyncio.create_task(self.ask(robot, TURN))
            await self.until(robot.move_running)
            cancel = await self.ask(robot, {"tool": "cancel"})
            # The move's reply is already on its way, so it lands at once.
            return [cancel, await asyncio.wait_for(move, 0.5)]

        from_sim, from_real = await self.both(scenario)
        self.assertEqual(from_sim, from_real)
        self.assertEqual(from_real, [{"ok": True, "result": "cancelled"}, {"ok": False, "error": "cancelled"}])

    async def test_cancel_with_nothing_running_answers_at_once_and_the_next_move_runs(self):
        async def scenario(robot):
            cancel = await asyncio.wait_for(self.ask(robot, {"tool": "cancel"}), 0.5)
            move = asyncio.create_task(self.ask(robot, TURN))
            await self.until(robot.move_running)
            await robot.end_move()
            return [cancel, await move]

        from_sim, from_real = await self.both(scenario)
        self.assertEqual(from_sim, from_real)
        self.assertEqual(from_real, [{"ok": True, "result": "cancelled"}, {"ok": True, "result": "completed"}])


if __name__ == "__main__":
    unittest.main()
