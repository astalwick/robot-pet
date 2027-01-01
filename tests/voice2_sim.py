"""Fakes for the voice's tests: the robot's sockets, face, camera and telemetry, the mic's audio, and Flash.

The fake motion socket behaves like the real motion bridge and motion service
together (`tests/test_voice2_sim.py` holds it up against them): one move runs,
one more may wait in the bridge's single slot, and a third is told it is busy.
A stop is acknowledged at once and acted on at the next control tick, where it
fails the running move and the waiting one. A cancel ends both too, and
replies only after that move's own reply has gone out.
"""

import asyncio
import base64
import json
import os
import threading

import numpy


LEAVE_SECS = 0.05   # how long a trip is held before it leaves; the real nav node takes up to half a second


class FakeRobot:
    """The motion bridge and the nav node: two sockets that note what they were sent. Also a face, a camera and telemetry."""

    async def start(self, folder):
        self.sent = []          # every message, in the order it arrived
        self.goal = None
        self.nav_lock = False
        self.lost_for = 0       # trips wait, lost, until the robot has made this many moves
        self.refusal = None     # what the nav node answers instead of accepting a trip
        self.move_end = asyncio.get_running_loop().create_future()  # the running move answers when this is set
        self.move_end.set_result(None)                              # nothing is running yet
        self.move_replied = asyncio.Event()                         # the running move's reply has gone out
        self.move_replied.set()
        self.waiting = None     # the move in the bridge's one slot, answered with "stopped" if a stop discards it
        self.moves = []         # the moves that actually ran, as the motors would see them
        self.held = {}          # a message's name -> an Event its reply waits for
        self.face = []          # what the eyes and the head were sent, as (which, message)
        self.head_trouble = None    # why the head won't look anywhere, when it won't
        self.camera = threading.Event()     # the camera answers while this is set
        self.camera.set()
        self.telemetry = {
            "sources": {name: {"stale": False} for name in ("robot_motion", "sensors", "vision", "nav")},
            "motor_battery": {"status": "ok", "percent_estimate": 80},
            "sensors": {"status": "ok", "readings": [
                {"name": "front_center", "role": "forward", "ok": True, "distance_mm": 900, "stop_below_mm": 150}]},
        }
        self.motion_socket = os.path.join(folder, "motion.sock")
        self.nav_socket = os.path.join(folder, "nav.sock")
        self.servers = [
            await asyncio.start_unix_server(self.serve_motion, self.motion_socket),
            await asyncio.start_unix_server(self.serve_nav, self.nav_socket),
        ]

    def names(self):
        return [message.get("tool") or message["cmd"] for message in self.sent if message.get("cmd") != "nav_status"]

    def ask_face(self, socket_path, message, timeout=None):
        """The eyes and the head, in place of their sockets. The head points wherever it is told, at once."""
        self.face.append((os.path.basename(socket_path).removesuffix(".sock"), message))
        if "look" not in message:
            return {"ok": True}
        if self.head_trouble:
            return {"ok": False, "error": self.head_trouble}
        left, up, roll = message["look"]
        return {"ok": True, "left": left, "up": up, "roll": roll, "seconds": 0.0}

    def picture(self):
        """The camera. What it sees tells how many moves the robot had made."""
        self.camera.wait(5)
        return f"the view after {len(self.moves)} moves".encode()

    async def end_move(self, **details):
        """The running move is over, once there is one."""
        while self.move_end.done():
            await asyncio.sleep(0)
        self.move_end.set_result({"ok": True, "result": "completed", **details})

    async def hold(self, name):
        if name in self.held:
            await self.held[name].wait()

    async def serve_motion(self, reader, writer):
        message = json.loads(await reader.readline())
        self.sent.append(message)
        replied = None
        if message["tool"] == "stop":
            asyncio.get_running_loop().call_soon(self.stop_tick)
            await self.hold("stop")
            reply = {"ok": True, "result": "stopping"}
        elif message["tool"] == "cancel":
            if self.waiting and not self.waiting.done():
                self.waiting.set_result({"ok": False, "error": "cancelled"})
            self.waiting = None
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
        if self.goal and self.goal["state"] in ("held", "navigating"):
            self.goal = {**self.goal, "state": "cancelled", "reason": "stopped"}     # a move takes the wheels from a trip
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
        lost = len(self.moves) < self.lost_for
        reply = {"ok": True, "nav_lock": self.nav_lock, "goal": self.goal, "state": "searching" if lost else "tracking", "localized": not lost}
        if message["cmd"] == "navigate_to" and self.refusal:
            reply = self.refusal
        elif message["cmd"] == "navigate_to":
            self.goal = {"target": message["place"], "state": "held", "remaining_m": None,
                         "x": message.get("x"), "y": message.get("y")}
            reply = {"ok": True, "accepted": True, "goal": self.goal}
            asyncio.get_running_loop().call_later(LEAVE_SECS, self.leave, self.goal)
        elif message["cmd"] in ("nav_cancel", "nav_stop"):
            reply["accepted"] = bool(self.goal) and self.goal["state"] in ("held", "navigating")
            if reply["accepted"]:
                self.goal = {**self.goal, "state": "cancelled"}
        await self.hold(message["cmd"])
        writer.write((json.dumps(reply) + "\n").encode())
        writer.close()

    def leave(self, goal):
        """The nav node's next tick after accepting a trip."""
        if self.goal is goal and len(self.moves) < self.lost_for:
            self.goal = {**goal, "waiting_for": "position"}
        elif self.goal is goal:
            self.goal = {**goal, "state": "navigating", "remaining_m": 3.2}

    def close(self):
        for server in self.servers:
            server.close()


def tone(level, seconds):
    """Mic audio: a constant level, as 16 kHz PCM. Level 0 is silence."""
    return numpy_int16([level, -level] * round(seconds * 8000))


def numpy_int16(samples):
    return numpy.array(samples, dtype=numpy.int16).tobytes()


class FakeFlash:
    """Flash's websocket. Speaks only after it has the whole line and the flush, as distinct sample blocks."""

    def __init__(self, levels, samples=2000, audio=True):
        self.levels = levels    # phrase -> the sample level that identifies it
        self.samples = samples  # how long each phrase is
        self.audio = audio
        self.sent = []
        self.outbox = asyncio.Queue()

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exception):
        return False

    async def send(self, message):
        self.sent.append(json.loads(message))
        if self.sent[-1]["text"] == "":
            text = "".join(sent["text"] for sent in self.sent[1:]).strip()
            if self.audio:
                pcm = numpy_int16([self.levels[text]] * self.samples)
                for half in (pcm[:len(pcm) // 2], pcm[len(pcm) // 2:]):
                    self.outbox.put_nowait(json.dumps({"audio": base64.b64encode(half).decode()}))
            self.outbox.put_nowait(json.dumps({"isFinal": True}))

    async def recv(self):
        return await self.outbox.get()
