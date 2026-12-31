"""The voice engine, put together for the rehearsal room as its service puts it together for the robot.

The room (scripts/voice_rehearsal.py) makes one Engine for a scene, and asks three things of it:
`busy()`, `stop()` and `usage`. In place of the robot, the engine takes from `rehearsal`:

    rehearsal.room                  the mic and the loudspeaker
    rehearsal.room.voice(text)      the fake voice, in place of Flash
    rehearsal.robot                 the fake motion and nav sockets
    rehearsal.search(query)         the fake web
    rehearsal.face(socket, message) the fake eyes and head
    rehearsal.camera_jpeg()         a made-up picture
    rehearsal.telemetry()           one saved reading of the real robot
    rehearsal.note(kind, ...)       anything worth a line on the timeline
    rehearsal.folder                this run's own folder (the engine keeps `asks.jsonl` there: what each model call was
                                    sent, and `calls.jsonl`: how long each took and how many tokens)
    rehearsal.real_voice, rehearsal.real_search

This one is Voice3. Its settings are a copy of the Pi's:

    ssh pi@robot-pi.local cat .config/robot-pet/voice2.json > data/voice2-rehearsal/voice.json

A scene is one session, already woken. It ends as on the robot when the model ends it: the mic is closed and
the wheels are halted. The wake word and the session ending after a silence belong to the service, and are not here.
"""

import asyncio
import functools
import json
import os
import time
from pathlib import Path

import httpx
from openai import AsyncOpenAI

from brain import attention, mind, monitor

from config.voice2 import load_voice2_config
from voice.doa import DoATracker
from voice.personality import load_personalities, lookup_personality
from voice3 import conversation, ears, flash, model, mouth, tools, usage, wheels

SETTINGS = Path(__file__).resolve().parent.parent / "data" / "voice2-rehearsal" / "voice.json"
LOOK_SECS = 0.05
ENDING_SECS = 2.0   # the longest the end waits for its stops to reach the wheels


class Engine:
    def __init__(self, rehearsal):
        config = load_voice2_config(str(SETTINGS))
        self.usage = usage.UsageTotals()
        self.mic_off = asyncio.Event()
        _name, voice_id, prose = lookup_personality(config.personality, load_personalities())
        key = os.environ["ELEVENLABS_API_KEY"]
        client = AsyncOpenAI()
        synthesize = rehearsal.room.voice
        if rehearsal.real_voice:
            synthesize = functools.partial(flash.synthesize, api_key=key, voice_id=voice_id, usage=self.usage)

        tools.camera_jpeg = rehearsal.camera_jpeg
        tools.read_telemetry_snapshot = wheels.read_telemetry_snapshot = rehearsal.telemetry
        tools.send_voice_command = tools.publish_message = rehearsal.face   # never the real eyes or head
        tools.NOTES_PATH = str(rehearsal.folder / "notes.txt")   # its own notes, which start empty: never the robot's

        events = asyncio.Queue()
        self.mouth = mouth.Mouth(rehearsal.room, synthesize)
        self.wheels = wheels.Wheels(rehearsal.robot.motion_socket, rehearsal.robot.nav_socket)
        self.client = client
        self.asks_path = rehearsal.folder / "asks.jsonl"
        self.calls_path = rehearsal.folder / "calls.jsonl"
        self.started_at = time.monotonic()
        self.brain = None
        self.jev_client = None
        self.conversation = conversation.Conversation(
            events, self.mouth, self.wheels, functools.partial(self.think, config.openai_model), rehearsal.note, [], f"{model.PROMPT}\n{prose}",
        )
        self.conversation.max_steps, self.conversation.max_minutes = config.max_steps, config.max_minutes
        self.conversation.direction = DoATracker()
        self.conversation.think_job = functools.partial(self.think, model.JOB_MODEL)
        self.conversation.summarise = functools.partial(model.summary, client, config.openai_model, self.usage)
        self.conversation.search = rehearsal.search
        if rehearsal.real_search:
            self.conversation.search = functools.partial(model.search, client, config.openai_model, self.usage)
        if getattr(rehearsal, "variant", None) == "prompt":
            self.conversation.prompt += "\nAnswer what was just said first, then take the next step."
        if getattr(rehearsal, "variant", None) in ("brain", "plain", "monitor", "shadow"):
            judge = None
            if rehearsal.variant != "plain":
                self.jev_client = httpx.AsyncClient()
                judge = functools.partial(attention.judge, self.jev_client, os.environ["JEV_API_KEY"], rehearsal.note)
            self.brain = mind.Brain(self.wheels, self.conversation.think_job, rehearsal.note,
                                    judge if rehearsal.variant == "brain" else None)
            if rehearsal.variant in ("monitor", "shadow"):
                self.brain.monitor = monitor.Monitor(self.brain, judge, rehearsal.variant == "shadow")
            self.brain.listen(self.conversation)
            self.conversation.think_job = self.conversation.think
            paragraphs = self.conversation.prompt.split("\n\n")
            self.conversation.prompt = "\n\n".join(
                paragraph for paragraph in paragraphs if not paragraph.startswith("When a task takes several steps")
            ) + "\n" + mind.TALK
        rehearsal.note("engine", variant=getattr(rehearsal, "variant", "voice3"), brain=bool(self.brain), jev=bool(self.jev_client),
                       monitor=bool(self.brain and self.brain.monitor), advice=bool(self.brain and self.brain.judge))
        hearing = ears.listen(rehearsal.room.mic_frames(self.mic_off), events, key, config.vad_silence_threshold_secs,
                              self.usage, mic_board_gain=config.mic_board_gain)
        self.session = asyncio.create_task(self.hold_session(hearing, rehearsal.note))

    async def hold_session(self, hearing, note):
        """One session: from the wake word, which the scene leaves out, until the model ends it or the scene is over."""
        talk = self.conversation
        talk.log.append(await conversation.opening(talk.timers))
        parts = [asyncio.create_task(part) for part in (self.mouth.run(), talk.run(), hearing)]
        if self.brain:
            parts.append(asyncio.create_task(self.brain.run()))
        try:
            while not talk.gone():
                await asyncio.sleep(LOOK_SECS)
                for part in parts:
                    if part.done():
                        part.result()   # a part only ends by failing
            note("session_over", why="goodbye")
        except Exception as error:
            note("fault", error=repr(error))
            raise
        finally:
            self.mic_off.set()
            self.wheels.halt(time.monotonic())
            for part in parts:
                part.cancel()
            await asyncio.wait([*parts, *self.wheels.stop_sends, *model.UNFINISHED], timeout=ENDING_SECS)

            if self.jev_client:
                await self.jev_client.aclose()

    async def think(self, model_name, model_input, tool_choice):
        """The model call. What it was sent is kept, so that any one question of a run can be put to it again.
        How long it took and what it used is kept too, so that a late minute can be set beside the first."""
        available = tools.TOOLS
        if self.brain:
            if model_name == model.JOB_MODEL:
                available = mind.WORK_TOOLS
            else:
                available = mind.TALK_TOOLS
                model_input.append({"role": "developer", "content": "Body and active tasks: " + json.dumps(self.brain.state())})
        with open(self.asks_path, "a") as asks:
            asks.write(json.dumps({"tool_choice": tool_choice, "input": model_input}) + "\n")
        asked_at, first_piece_secs = time.monotonic(), None
        before = dict(self.usage.llm_by_model.get(model_name, {}))
        async for piece in model.reply(self.client, model_name, self.usage, model_input, tool_choice, available):
            first_piece_secs = first_piece_secs or round(time.monotonic() - asked_at, 3)
            yield piece
        with open(self.calls_path, "a") as calls:
            calls.write(json.dumps({
                "at": round(asked_at - self.started_at, 2), "model": model_name, "first_piece_secs": first_piece_secs,
                "secs": round(time.monotonic() - asked_at, 3),
                **{key: value - before.get(key, 0) for key, value in self.usage.llm_by_model.get(model_name, {}).items()},
            }) + "\n")

    def busy(self):
        """Is an answer still being thought of or said, or a tool it waits for still running? A trip under way is not that."""
        if self.brain and (self.brain.pending or any(task.status in ("pending", "working") for task in self.brain.tasks)
                           and not self.wheels.busy()):
            return True
        return self.conversation.busy() or any(call.name != "navigate_to" for call in self.conversation.running)

    async def stop(self):
        self.session.cancel()
        await asyncio.gather(self.session, return_exceptions=True)
