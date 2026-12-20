"""Fakes for Voice2's tests: the loudspeaker, the voice, and the robot's two sockets.

The fake motion socket behaves like the real motion bridge and motion service
together (`tests/test_voice2_sim.py` holds it up against them): one move runs,
one more may wait in the bridge's single slot, and a third is told it is busy.
A stop is acknowledged at once and acted on at the next control tick, where it
fails the running move and the waiting one. A cancel ends the running move and
replies only after that move's own reply has gone out.
"""

import asyncio
import json
import os


class FakeAudio:
    """The loudspeaker. A line stays in the air until `finish` is set."""

    def __init__(self):
        self.heard = []     # lines that played to the end
        self.in_air = None
        self.finish = asyncio.Event()
        self.finish.set()

    async def begin_playback(self):
        self.in_air = ""
        return 1

    async def write_output(self, pcm):
        self.in_air += pcm.decode()

    async def end_playback(self, playback_id):
        await self.finish.wait()
        self.heard.append(self.in_air)
        self.in_air = None

    def stop_playback_now(self):
        self.in_air = None


async def synthesize(text):
    yield text.encode()


class FakeRobot:
    """The motion bridge and the nav node: two sockets that note what they were sent."""

    async def start(self, folder):
        self.sent = []          # every message, in the order it arrived
        self.goal = None
        self.nav_lock = False
        self.move_end = asyncio.get_running_loop().create_future()  # the running move answers when this is set
        self.move_end.set_result(None)                              # nothing is running yet
        self.move_replied = asyncio.Event()                         # the running move's reply has gone out
        self.move_replied.set()
        self.waiting = None     # the move in the bridge's one slot, answered with "stopped" if a stop discards it
        self.moves = []         # the moves that actually ran, as the motors would see them
        self.motion_socket = os.path.join(folder, "motion.sock")
        self.nav_socket = os.path.join(folder, "nav.sock")
        self.servers = [
            await asyncio.start_unix_server(self.serve_motion, self.motion_socket),
            await asyncio.start_unix_server(self.serve_nav, self.nav_socket),
        ]

    def names(self):
        return [message.get("tool") or message["cmd"] for message in self.sent if message.get("cmd") != "nav_status"]

    async def serve_motion(self, reader, writer):
        message = json.loads(await reader.readline())
        self.sent.append(message)
        replied = None
        if message["tool"] == "stop":
            asyncio.get_running_loop().call_soon(self.stop_tick)
            reply = {"ok": True, "result": "stopping"}
        elif message["tool"] == "cancel":
            if not self.move_end.done():
                self.move_end.set_result({"ok": False, "error": "cancelled"})
            await self.move_replied.wait()
            reply = {"ok": True, "result": "cancelled"}
        elif self.waiting:
            reply = {"ok": False, "error": "busy"}
        else:
            replied = asyncio.Event()
            reply = await self.run_move(message, replied)
        writer.write((json.dumps(reply) + "\n").encode())
        await writer.drain()
        writer.close()
        if replied:
            replied.set()

    async def run_move(self, message, replied):
        """Wait in the slot until the running move is over, then run, unless a stop discards it first."""
        slot = asyncio.get_running_loop().create_future()
        self.waiting = slot
        while not self.move_end.done() and not slot.done():
            await asyncio.wait([self.move_end, slot], return_when=asyncio.FIRST_COMPLETED)
        if slot.done():
            return slot.result()
        self.waiting = None
        self.moves.append(message)
        self.move_end = asyncio.get_running_loop().create_future()
        self.move_replied = replied
        return await self.move_end

    def stop_tick(self):
        """The motion service's next tick after a stop: the running move and the waiting one both fail."""
        if not self.move_end.done():
            self.move_end.set_result({"ok": False, "error": "stopped"})
        if self.waiting and not self.waiting.done():
            self.waiting.set_result({"ok": False, "error": "stopped"})
        self.waiting = None

    async def serve_nav(self, reader, writer):
        message = json.loads(await reader.readline())
        self.sent.append(message)
        reply = {"ok": True, "nav_lock": self.nav_lock, "goal": self.goal}
        if message["cmd"] == "navigate_to":
            self.goal = {"target": message["place"], "state": "navigating"}
            reply = {"ok": True, "accepted": True, "goal": self.goal}
        elif message["cmd"] in ("nav_cancel", "nav_stop") and self.goal:
            self.goal = {**self.goal, "state": "cancelled"}
        writer.write((json.dumps(reply) + "\n").encode())
        writer.close()

    def close(self):
        for server in self.servers:
            server.close()
