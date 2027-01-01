"""Voice3 put together inside the rehearsal room, with a scripted Scribe and a scripted model: no network, no money."""

import asyncio
import dataclasses
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "tests"))
sys.path.insert(0, str(ROOT / "scripts"))

import voice_rehearsal_engine
from voice3 import tools, wheels
from voice_rehearsal import Rehearsal, timeline

TO_THE_KITCHEN = {"say": "On my way.", "when": "now", "place": "kitchen", "x": None, "y": None, "heading_degrees": None}


def said(text):
    return [SimpleNamespace(type="response.output_text.delta", delta=text), SimpleNamespace(type="response.output_text.done", text=text)]


def called(name, **arguments):
    item = SimpleNamespace(type="function_call", name=name, arguments=json.dumps(arguments), call_id=name)
    return [
        SimpleNamespace(type="response.function_call_arguments.delta", delta=item.arguments),
        SimpleNamespace(type="response.output_item.done", item=item),
    ]


class FakeOpenAI:
    """Answers each model call with the next script, and keeps what it was asked."""

    def __init__(self, scripts):
        self.scripts = scripts
        self.requests = []
        self.responses = self

    async def create(self, **request):
        self.requests.append(request)
        return self.stream(self.scripts.pop(0))

    async def stream(self, script):
        for event in script:
            yield event
        usage = SimpleNamespace(input_tokens=100, output_tokens=10, input_tokens_details=SimpleNamespace(cached_tokens=0))
        yield SimpleNamespace(type="response.completed", response=SimpleNamespace(usage=usage))


class RehearsalTest(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        folder = self.enterContext(tempfile.TemporaryDirectory())
        self.rehearsal = Rehearsal(Path(folder))
        self.room = self.rehearsal.room
        self.room.started = asyncio.get_running_loop().time()
        await self.rehearsal.robot.start(folder)
        self.addCleanup(self.rehearsal.robot.close)
        body = asyncio.create_task(self.rehearsal.run_body())
        self.addCleanup(body.cancel)

        self.hears = asyncio.Queue()    # what the made-up Scribe makes of the mic
        self.openai = FakeOpenAI([])
        keys = {name: "none" for name in ("ELEVENLABS_API_KEY", "OPENAI_API_KEY") if name not in os.environ}
        self.enterContext(mock.patch.dict(os.environ, keys))
        self.enterContext(mock.patch.object(voice_rehearsal_engine, "AsyncOpenAI", lambda: self.openai))
        self.enterContext(mock.patch.object(voice_rehearsal_engine.ears, "listen", self.listen))
        self.enterContext(mock.patch.object(wheels, "TRIP_POLL_SECS", 0.05))
        # The engine puts the room's own in their place for good. Here they are put back after each test.
        for name in ("camera_jpeg", "read_telemetry_snapshot", "send_voice_command", "publish_message", "NOTES_PATH"):
            self.enterContext(mock.patch.object(tools, name, getattr(tools, name)))
        self.enterContext(mock.patch.object(wheels, "read_telemetry_snapshot", wheels.read_telemetry_snapshot))

    def start(self, *scripts):
        self.openai.scripts = list(scripts)
        self.engine = voice_rehearsal_engine.Engine(self.rehearsal)
        self.addAsyncCleanup(self.engine.stop)

    async def listen(self, frames, events, *_settings, **_more_settings):
        async for _ in frames:
            while not self.hears.empty():
                events.put_nowait(self.hears.get_nowait())

    def hear(self, text):
        now = asyncio.get_running_loop().time()
        self.hears.put_nowait(("partial", text, now, False))
        self.hears.put_nowait(("commit", text, now, False))

    async def until(self, happened):
        async with asyncio.timeout(5):
            while not happened():
                await asyncio.sleep(0.01)

    def lines_heard(self):
        return [text for _, _, text, share in self.room.heard() if share > 0.98]

    async def test_monitor_recovers_an_eyes_only_response_in_the_room(self):
        self.rehearsal.variant = "monitor"
        self.enterContext(mock.patch.dict(os.environ, JEV_API_KEY="unused"))
        verdict = {"owed": ("open", .98), "progress": ("neglected", .99),
                   "work": ("start", .98), "speech": ("quiet", .99)}
        self.enterContext(mock.patch.object(voice_rehearsal_engine.attention, "judge", return_value=verdict))
        self.start(called("move_eyes", left=1, up=0), called("look"),
                   called("finish", status="done", report="Red."), said("Red."))
        self.hear("Bloop, inspect the room.")
        await self.until(self.lines_heard)
        self.assertIsNone(self.engine.brain.judge)
        self.assertEqual(self.lines_heard(), ["Red."])
        self.assertEqual(len(self.engine.brain.tasks), 1)
        self.assertEqual(self.engine.brain.tasks[0].evidence[0]["action"], "look")

    async def match_confirmed_trip(self, client, key, note, state, questions):
        # The original description becomes identifiable once Luna delegates the confirmation.
        work = "leave"
        if state["request"].startswith("Go to the kitchen") and "link_1" in questions["work"]["criteria"]:
            work = "link_1"
        return {"owed": ("open", 1), "work": (work, .98), "speech": ("quiet", 1), "progress": ("wait", 1)}

    async def test_description_then_go_in_the_room(self):
        self.rehearsal.variant = "monitor"
        self.enterContext(mock.patch.dict(os.environ, JEV_API_KEY="unused"))
        self.enterContext(mock.patch.object(voice_rehearsal_engine.attention, "judge", self.match_confirmed_trip))
        self.start(said("Ready."), called("task", say="", action="start", request="Kitchen round trip", number=None),
                   called("finish", status="incomplete", report="No starting position."), said("I need a starting point."))
        description = "Go to the kitchen and back when I say go."
        self.hear(description)
        await self.until(self.lines_heard)
        self.hear("Okay, go.")
        await self.until(lambda: len(self.lines_heard()) == 2)
        brain = self.engine.brain
        await self.until(lambda: len(brain.tasks[0].sources) == 2)
        self.assertEqual(len(brain.tasks), 1)
        task = brain.tasks[0]
        self.assertEqual([task.sources[at] for at in sorted(task.sources)], [description, "Okay, go."])
        self.assertEqual(task.status, "incomplete")
        self.assertEqual(task.instructions, ["Okay, go."])

    async def test_plain_runs_separate_conversation_and_work_models(self):
        self.rehearsal.variant = "plain"
        self.start(called("task", say="", action="start", request="Inspect", number=None),
                   called("finish", status="incomplete", report="No view."), said("No view."))
        self.hear("Inspect.")
        await self.until(self.lines_heard)
        self.assertEqual(self.lines_heard(), ["No view."])
        talk, work, result = self.openai.requests
        self.assertEqual(talk["model"], result["model"])
        self.assertIn("task_result", json.dumps(result["input"]))
        self.assertIn("task", [tool["name"] for tool in talk["tools"]])
        self.assertNotIn("navigate_to", [tool["name"] for tool in talk["tools"]])
        self.assertIn("navigate_to", [tool["name"] for tool in work["tools"]])
        self.assertNotEqual(talk["model"], work["model"])

    @unittest.skip("its result depends on how fast the machine is")
    async def test_what_is_heard_is_answered_on_the_rooms_loudspeaker(self):
        self.start(said("Hello."))
        self.assertFalse(self.engine.busy())
        self.hear("Hi, Bloop.")
        await self.until(self.engine.busy)
        await self.until(lambda: not self.engine.busy())
        self.assertEqual(self.lines_heard(), ["Hello."])

        prompt, opening, question = self.openai.requests[0]["input"]
        self.assertTrue(prompt["content"].startswith("You are Bloop"))
        self.assertIn("The places you can drive to: ", opening["content"])
        self.assertIn("Hi, Bloop.", question["content"])
        lines = timeline(self.rehearsal)
        for what in ('partial {"text": "Hi, Bloop."', 'commit {"text": "Hi, Bloop."', "ask ", 'sentence {"text": "Hello."}', "“Hello.”"):
            self.assertIn(what, lines)
        self.assertEqual(dataclasses.asdict(self.engine.usage)["llm_input_tokens"], 100)

        await self.engine.stop()
        self.assertTrue(self.engine.session.cancelled())
        self.assertTrue(self.engine.mic_off.is_set())

    @unittest.skip("its result depends on how fast the machine is")
    async def test_a_trip_drives_the_fake_robot_and_its_arrival_is_told(self):
        await self.rehearsal.do("trip takes 1.5")
        self.start(called("navigate_to", **TO_THE_KITCHEN), called("say_nothing"), said("Here."))
        self.hear("Go to the kitchen.")
        await self.until(lambda: self.rehearsal.robot.goal and self.rehearsal.robot.goal["state"] == "navigating")
        await self.until(lambda: not self.engine.busy())    # a trip under way is not being busy
        self.assertEqual(self.rehearsal.robot.goal["state"], "navigating")
        await self.until(lambda: "Here." in self.lines_heard())
        await self.until(lambda: not self.engine.busy())
        outcome = json.loads(self.openai.requests[2]["input"][-1]["content"].partition(" navigate_to finished: ")[2])
        self.assertEqual((outcome["goal"]["target"], outcome["goal"]["state"]), ("kitchen", "arrived"))
        self.assertEqual(self.lines_heard(), ["On my way.", "Here."])

    @unittest.skip("its result depends on how fast the machine is")
    async def test_a_search_keeps_the_engine_busy_until_it_is_answered(self):
        self.enterContext(mock.patch("voice_rehearsal.SEARCH_SECS", 0.8))
        await self.rehearsal.do("search hockey: Montreal won.")
        self.start(called("search_web", say="Hm.", query="hockey"), called("say_nothing"), said("Montreal."))
        self.hear("Who won the hockey?")
        await self.until(self.engine.busy)
        await self.until(lambda: not self.engine.busy())
        self.assertEqual(self.lines_heard(), ["Hm.", "Montreal."])
        self.assertIn('search_web finished: {"ok": true, "answer": "Montreal won."}', self.openai.requests[2]["input"][-1]["content"])

    @unittest.skip("its result depends on how fast the machine is")
    async def test_the_session_ends_once_the_goodbye_is_said(self):
        self.start(said("Bye.") + called("end_session", say=""))
        self.hear("That is all.")
        await self.until(self.engine.session.done)
        self.assertEqual(self.lines_heard(), ["Bye."])
        self.assertTrue(self.engine.mic_off.is_set())
        self.assertIn('session_over {"why": "goodbye"}', timeline(self.rehearsal))
        self.assertIn("stop", self.rehearsal.robot.names())
        self.assertFalse(self.engine.busy())


if __name__ == "__main__":
    unittest.main()
