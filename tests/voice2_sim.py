"""Fakes for Voice2's tests: the loudspeaker, the voice, the robot's sockets, face, camera and telemetry, and the three providers.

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
from types import SimpleNamespace

import numpy
import websockets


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


LEAVE_SECS = 0.05   # how long a trip is held before it leaves; the real nav node takes up to half a second


class FakeRobot:
    """The motion bridge and the nav node: two sockets that note what they were sent. Also a face, a camera and telemetry."""

    async def start(self, folder):
        self.sent = []          # every message, in the order it arrived
        self.goal = None
        self.nav_lock = False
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
        if message["cmd"] == "navigate_to" and self.refusal:
            reply = self.refusal
        elif message["cmd"] == "navigate_to":
            self.goal = {"target": message["place"], "state": "held", "remaining_m": None}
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
        if self.goal is goal:
            self.goal = {**goal, "state": "navigating", "remaining_m": 3.2}

    def close(self):
        for server in self.servers:
            server.close()


# The providers. Each fake answers only what it was actually sent, so a dropped
# upload, a missing flush or a lost tool result fails the test that needs it.

FIXTURES = os.path.join(os.path.dirname(__file__), "fixtures", "voice2")
ENDS = "ends"   # in a model script: the stream ends here, without completing


class FakeModel:
    """The OpenAI client, for `client.responses.create(..., stream=True)`.

    `answers` maps a few words of a request to the scripts of its model calls,
    in order. The longest words found in the request pick its scripts. A script is a list of events, as `said`, `called`, `searched` and
    `captured` build them. An asyncio.Event in a script holds the stream there
    until it is set. An exception in it is raised there, and an exception in
    place of a whole script is raised by `create` itself. Every stream ends
    with `response.completed`, unless the script ends with ENDS.
    """

    def __init__(self, answers=None):
        self.answers = answers or {}
        self.calls = []         # every create's keyword arguments, in order
        self.chains = {}        # response id -> (words, how many calls that request has made)
        self.responses = self

    async def create(self, **request):
        self.calls.append(request)
        if request["previous_response_id"]:
            words, count = self.chains[request["previous_response_id"]]
        else:
            words = max((words for words in self.answers if words in request["input"][-1]["content"]), key=len)
            count = 0
        response_id = f"resp_{len(self.calls)}"
        self.chains[response_id] = (words, count + 1)
        script = self.answers[words][count]
        if isinstance(script, Exception):
            raise script
        return self.stream(script, response_id)

    async def stream(self, script, response_id):
        for event in script:
            if isinstance(event, asyncio.Event):
                await event.wait()
            elif isinstance(event, Exception):
                raise event
            elif event == ENDS:
                return
            else:
                yield event
        usage = SimpleNamespace(input_tokens=100, output_tokens=10, input_tokens_details=SimpleNamespace(cached_tokens=0))
        yield SimpleNamespace(type="response.completed", response=SimpleNamespace(id=response_id, usage=usage))


def said(text, item_id="msg_1"):
    """One message item, streamed a word at a time as the model does."""
    words = text.split(" ")
    deltas = [word if i == 0 else " " + word for i, word in enumerate(words)]
    return [SimpleNamespace(type="response.output_text.delta", delta=delta, item_id=item_id) for delta in deltas] + [
        SimpleNamespace(type="response.output_text.done", text=text, item_id=item_id)
    ]


def to_place(name):
    """The arguments of a navigate_to that goes to a saved place."""
    return json.dumps({"place": name, "x": None, "y": None, "heading_degrees": None})


def called(name, arguments="{}", call_id="call_1"):
    item = SimpleNamespace(type="function_call", name=name, arguments=arguments, call_id=call_id)
    return [SimpleNamespace(type="response.output_item.done", item=item)]


def searched(heads_up, answer, hold=None):
    """A hosted search inside one response: a heads-up item, the search, then the answer item."""
    events = said(heads_up, "msg_1") if heads_up else []
    events.append(SimpleNamespace(type="response.web_search_call.in_progress", item_id="ws_1"))
    if hold:
        events.append(hold)
    events.append(SimpleNamespace(type="response.web_search_call.completed", item_id="ws_1"))
    return events + said(answer, "msg_2")


def captured(name):
    """A response captured from the real provider in milestone 0, without its completion."""
    with open(os.path.join(FIXTURES, "responses", f"{name}.json")) as file:
        events = json.load(file, object_hook=lambda fields: SimpleNamespace(**fields)).events
    return [event for event in events if event.type != "response.completed"]


class FakeScribe:
    """Scribe's websocket. A scripted message is sent once enough audio has been uploaded to have heard it.

    `script` is a list of (seconds of audio uploaded, message_type, text).
    With `commits_when_asked`, a request to commit gets the last partial back, as the real one does.
    """

    def __init__(self, script=(), drop_at=None, commits_when_asked=False):
        self.script = list(script)
        self.commits_when_asked = commits_when_asked
        self.last_text = ""
        self.drop_at = drop_at      # the connection drops after this much audio
        self.uploaded = bytearray()
        self.inbox = asyncio.Queue()
        self.closed = False

    async def recv(self):
        return json.dumps({"message_type": "session_started"})

    async def send(self, message):
        if self.closed:
            raise websockets.exceptions.ConnectionClosedError(None, None)
        message = json.loads(message)
        self.uploaded += base64.b64decode(message["audio_base_64"])
        while self.script and len(self.uploaded) / 32000 >= self.script[0][0]:
            _secs, kind, text = self.script.pop(0)
            self.inbox.put_nowait(json.dumps({"message_type": kind, "text": text}))
            self.last_text = text
        if message["commit"] and self.commits_when_asked:
            self.inbox.put_nowait(json.dumps({"message_type": "committed_transcript", "text": self.last_text}))
        if self.drop_at is not None and len(self.uploaded) / 32000 >= self.drop_at:
            self.drop()

    def __aiter__(self):
        return self

    async def __anext__(self):
        message = await self.inbox.get()
        if message is None:
            raise StopAsyncIteration
        return message

    async def close(self):
        self.drop()

    def drop(self):
        """The connection ends, from either side."""
        self.closed = True
        self.inbox.put_nowait(None)


def tone(level, seconds):
    """Mic audio: a constant level, as 16 kHz PCM. Level 0 is silence."""
    return numpy_int16([level, -level] * round(seconds * 8000))


def numpy_int16(samples):
    return numpy.array(samples, dtype=numpy.int16).tobytes()


async def mic(audio, pace=0.0, frame_bytes=3200):
    """Mic audio as 0.1 s frames, as fast as they are taken unless paced."""
    for start in range(0, len(audio), frame_bytes):
        yield audio[start:start + frame_bytes]
        await asyncio.sleep(pace)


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


class FakeStream:
    def __init__(self, callback, blocksize, **settings):
        self.callback = callback
        self.blocksize = blocksize

    def start(self):
        pass

    def stop(self):
        pass

    def close(self):
        pass


class FakeSoundDevice:
    """A stand-in for the sounddevice module. The output stream has no pump: `tick` plays one device block."""

    def __init__(self):
        self.played = bytearray()   # everything the output callback put out, block by block
        self.output = None

    def RawInputStream(self, **settings):
        return FakeStream(**settings)

    def RawOutputStream(self, **settings):
        self.output = FakeStream(**settings)
        return self.output

    def tick(self):
        block = bytearray(self.output.blocksize * 2)
        self.output.callback(block, self.output.blocksize, None, None)
        self.played += block

    def phrases(self, levels):
        """What came out of the loudspeaker, as the phrases whose levels it heard, in order."""
        names = {level: phrase for phrase, level in levels.items()}
        heard = []
        for sample in numpy.frombuffer(bytes(self.played), dtype=numpy.int16):
            if sample and (not heard or heard[-1] != names[sample]):
                heard.append(names[sample])
        return heard
