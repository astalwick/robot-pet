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
    rehearsal.folder                this run's own folder
    rehearsal.real_voice, rehearsal.real_search

This one is Voice2. Its settings are a copy of the Pi's:

    ssh pi@robot-pi.local cat .config/robot-pet/voice2.json > data/voice2-rehearsal/voice.json

The wake word, the session ending after a silence and the timers ringing belong to the service, and are not here.
"""

import asyncio
import functools
import json
import os
from pathlib import Path

from openai import AsyncOpenAI

from config.voice2 import load_voice2_config
from voice.doa import DoATracker
from voice.personality import load_personalities, lookup_personality
from voice2 import chain, conversation, flash, scribe, speaker, tools, usage, wheels

SETTINGS = Path(__file__).resolve().parent.parent / "data" / "voice2-rehearsal" / "voice.json"


class Engine:
    def __init__(self, rehearsal):
        config = load_voice2_config(str(SETTINGS))
        self.rehearsal = rehearsal
        self.note = rehearsal.note
        self.usage = usage.UsageTotals()
        self.session_over = asyncio.Event()
        self.mic_off = asyncio.Event()
        _name, voice_id, prose = lookup_personality(config.personality, load_personalities())
        key = os.environ["ELEVENLABS_API_KEY"]
        synthesize = rehearsal.room.voice
        if rehearsal.real_voice:
            synthesize = functools.partial(flash.synthesize, api_key=key, voice_id=voice_id, usage=self.usage)

        events = asyncio.Queue()
        self.wheels = wheels.Wheels(events, rehearsal.robot.motion_socket, rehearsal.robot.nav_socket)
        self.speaker = speaker.Speaker(rehearsal.room, synthesize)
        self.conversation = conversation.Conversation(events, self.speaker, self.wheels, None)
        self.conversation.think = functools.partial(
            chain.think, self.conversation, AsyncOpenAI(), config.openai_model, prose, self.run_tool, self.usage,
            config.max_steps, config.max_minutes,
        )
        tools.camera_jpeg = rehearsal.camera_jpeg
        tools.read_telemetry_snapshot = rehearsal.telemetry
        tools.send_voice_command = tools.publish_message = rehearsal.face   # never the real eyes or head
        tools.NOTES_PATH = str(rehearsal.folder / "notes.txt")   # its own notes, which start empty: never the robot's
        if not rehearsal.real_search:   # the hosted search becomes a function, which `run_tool` answers
            tools.TOOLS = [tools.tool("web_search", "Search the web.", query={"type": "string"}), *tools.TOOLS[1:]]
        self.note_what_happens(events)
        self.tasks = [
            asyncio.create_task(self.conversation.run()),
            asyncio.create_task(scribe.listen(
                rehearsal.room.mic_frames(self.mic_off), events, key, config.vad_silence_threshold_secs, self.usage,
                upload_rms_min=scribe.UPLOAD_RMS_MIN * config.mic_board_gain / 10,
            )),
        ]

    async def run_tool(self, request, name, arguments):
        self.note("tool", name=name, arguments=arguments, request=request.text)
        if name == "web_search":
            result = {"found": await self.rehearsal.search(json.loads(arguments)["query"])}
        else:
            result = await tools.run(self.conversation, self.session_over, DoATracker(), request, name, arguments)
        self.note("tool_result", name=name, result={key: value for key, value in result.items() if key != "views"})
        return result

    def note_what_happens(self, events):
        """Put the times that explain a delay on the timeline: what Scribe heard, and each sentence the model wrote."""
        put, say = events.put_nowait, chain.say

        def noted_put(event):
            match event:
                case ("partial" | "commit" as kind, text, *_):
                    self.note(kind, text=text)
                case ("work_ended", request, why, *_):
                    self.note("work_ended", request=request.text, why=why)
                case (kind, *_):
                    self.note(kind)
            put(event)

        def noted_say(speaker, request, text):
            self.note("sentence", text=text, request=request.text)
            say(speaker, request, text)

        events.put_nowait, chain.say = noted_put, noted_say

    def busy(self):
        """Is an answer still being thought of or said? A trip under way is not that."""
        return bool(self.speaker.playing or self.speaker.lines or self.speaker.person_speaking
                    or any(not request.task.done() for request in self.conversation.requests))

    async def stop(self):
        self.mic_off.set()
        for task in self.tasks:
            task.cancel()
        await asyncio.gather(*self.tasks, return_exceptions=True)
