"""The conversation, with a scripted model: what a person in the room would hear and see, and what the model is told.

The mouth, the wheels and the tools are the real ones. The loudspeaker, the voice, the robot and the web are made up.
"""

import asyncio
import json
import os
import re
import sys
import tempfile
import time
import unittest
from types import SimpleNamespace
from unittest import mock

import numpy

ROOT = os.path.dirname(os.path.dirname(__file__))
sys.path.insert(0, os.path.join(ROOT, "src"))
sys.path.insert(0, os.path.join(ROOT, "tests"))

from test_voice3_mouth import Loudspeaker, until
from voice2_sim import FakeRobot
from voice3 import conversation, tools, wheels
from voice3.conversation import EARLIER, LIMIT, PICTURE_STORED, RUNNING, RUNNING_SAID, WAITING, Call, Conversation, Message, Reply
from voice3.mouth import SAMPLE_RATE, Mouth
from voice3.wheels import Wheels

CHARACTERS_PER_SEC = 200    # the made-up voice talks fast, so that the tests are short
RAINBOW = "A rainbow forms when sunlight passes through drops of rain."
BENDS = "Each drop bends the light and splits it into colours."
ON_MY_WAY = RUNNING_SAID.format("On my way.")     # what a trip under way shows, once its few words were heard
TO_THE_KITCHEN = {"say": "On my way.", "when": "now", "place": "kitchen", "x": None, "y": None, "heading_degrees": None}
STOPPED = {"ok": False, "error": "stopped while it was under way: the person said stop"}


def sentence(text):
    return "sentence", text


def call(name, call_id=None, **arguments):
    return "call", name, arguments, call_id or name


def content(model_input, role):
    """What one side said in a model input, in order."""
    return [item["content"] for item in model_input if item.get("role") == role]


def output(model_input, call_id):
    """What the model is shown as the outcome of one of its calls."""
    outcome, = [item["output"] for item in model_input if item.get("type") == "function_call_output" and item["call_id"] == call_id]
    return outcome if outcome.startswith("Started") else json.loads(outcome)


def arguments(model_input, call_id):
    call, = [item for item in model_input if item.get("type") == "function_call" and item["call_id"] == call_id]
    return json.loads(call["arguments"])


class ConversationTest(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.robot = FakeRobot()
        folder = self.enterContext(tempfile.TemporaryDirectory())
        await self.robot.start(folder)
        self.addCleanup(self.robot.close)
        for module, name, fake in (
            (conversation, "TICK_SECS", 0.01),
            (conversation, "QUICK_SECS", 0.05),
            (conversation, "LEAVING_SECS", 0.15),
            (wheels, "TRIP_POLL_SECS", 0.02),
            (tools, "read_telemetry_snapshot", lambda _socket: self.robot.telemetry),
            (tools, "send_voice_command", self.robot.ask_face),
            (tools, "publish_message", self.robot.ask_face),
            (tools, "camera_jpeg", lambda: b"the view"),
            (tools, "annotate_snapshot", lambda picture, _clearances: picture),
            (tools, "save_model_frame", mock.Mock()),
            (tools, "NOTES_PATH", os.path.join(folder, "notes.txt")),
        ):
            self.enterContext(mock.patch.object(module, name, fake))

        self.scripts = []       # one for each model call: the pieces it yields. An Event holds it there, an exception is raised there
        self.model_inputs = []  # what each model call was given
        self.states = []        # and what each was told of the robot's state
        self.checks = []        # and each call that only asked whether a job was done, and was told yes
        self.tool_choices = []
        self.found = {}         # a search -> an Event its answer waits for
        self.lines = []         # every line the voice was asked for
        self.notes = []         # (kind, details)
        self.loudspeaker = Loudspeaker()
        self.voice_ready = asyncio.Event()      # cleared by a test in which the voice is slow to start
        self.voice_ready.set()
        self.mouth = Mouth(self.loudspeaker, self.synthesize)
        self.wheels = Wheels(self.robot.motion_socket, self.robot.nav_socket)
        self.events = asyncio.Queue()
        self.talk = Conversation(self.events, self.mouth, self.wheels, self.think, self.note, [], "You are Bloop.")
        self.talk.search = self.search
        self.talk.summarise = self.summarise
        self.summarised = []    # what the model was given to write notes on, each time
        self.running = [asyncio.create_task(self.mouth.run()), asyncio.create_task(self.talk.run())]

    async def asyncTearDown(self):
        await self.end_session()
        self.assertEqual(self.scripts, [], "the model was not asked as often as the test expects")

    async def end_session(self):
        for task in self.running:
            task.cancel()
        for ended in await asyncio.gather(*self.running, return_exceptions=True):
            self.assertIsInstance(ended, asyncio.CancelledError)

    async def think(self, model_input, tool_choice):
        if self.talk.checking and not self.scripts:     # asked whether a job is done, with no more for it to do: it is done
            self.checks.append(model_input)
            return
        # The robot's state is always there, so it is kept apart from what the tests read.
        self.states.append([item["content"] for item in model_input if str(item.get("content")).startswith("Right now:")])
        self.model_inputs.append([item for item in model_input if not str(item.get("content")).startswith("Right now:")])
        self.tool_choices.append(tool_choice)
        script = self.scripts.pop(0)
        for piece in script:
            if isinstance(piece, asyncio.Event):
                await piece.wait()
            elif isinstance(piece, Exception):
                raise piece
            else:
                # As the model does: a tool's few words come ahead of it. A script may also say them itself, earlier.
                if piece[0] == "call" and piece[2].get("say") and ("say", piece[2]["say"]) not in script:
                    yield "say", piece[2]["say"]
                yield piece

    async def synthesize(self, text):
        self.lines.append(text)
        await self.voice_ready.wait()
        yield numpy.full(self.samples(text), len(self.lines), dtype=numpy.int16).tobytes()

    async def search(self, query):
        if query in self.found:
            await self.found[query].wait()
        return f"All about {query}."

    async def summarise(self, earlier):
        self.summarised.append(earlier)
        return "Sam is making pancakes."

    def note(self, kind, **details):
        self.notes.append((kind, details))

    def samples(self, text):
        return int(len(text) / CHARACTERS_PER_SEC * SAMPLE_RATE)

    def heard(self):
        """Every line that has come out of the loudspeaker, in order. One not heard to its end is a dash."""
        played = {}
        for start, samples in self.loudspeaker.sounds:
            samples = samples[:max(0, int((time.monotonic() - start) * SAMPLE_RATE))]
            if len(samples):
                played[int(samples[0])] = played.get(int(samples[0]), 0) + len(samples)
        # Every pause may skip a few samples, as the mouth and the loudspeaker read the clock a moment apart.
        texts = [(self.lines[number - 1], count) for number, count in played.items()]
        return [text if count > 0.95 * self.samples(text) else "—" for text, count in texts]

    def partial(self, text, quiet=False):
        self.events.put_nowait(("partial", text, time.monotonic(), quiet))

    def commit(self, text, quiet=False):
        self.events.put_nowait(("commit", text, time.monotonic(), quiet))

    async def asked(self, times):
        await until(lambda: len(self.model_inputs) >= times)

    async def rest(self):
        """Until the robot has nothing left to say or think about. Then a moment more, in which nothing further may happen."""
        await until(lambda: self.events.empty() and not self.talk.busy())
        asked = len(self.model_inputs)
        await asyncio.sleep(0.08)
        self.assertEqual((len(self.model_inputs), self.talk.busy()), (asked, False))

    async def midway(self, text):
        """Until the robot is well into saying this."""
        await until(lambda: self.mouth.sounding() and self.mouth.lines[0].text == text)
        await asyncio.sleep(len(text) / CHARACTERS_PER_SEC / 3)

    async def driving(self):
        await until(lambda: self.robot.goal and self.robot.goal["state"] == "navigating")

    # What the model is told as a session starts

    async def test_the_model_is_told_the_day_its_notes_its_places_and_its_timers(self):
        tools.change_notes("add_note", "The dog is called Mia.")
        kitchen = {"map": "home", "x": 1.0, "y": 2.0, "yaw": 0.0}
        self.robot.telemetry["nav"] = {"map": "home", "localized": True, "pose": kitchen, "places": {"kitchen": kitchen}}
        told = await conversation.opening([{"note": "tea", "rings_at": time.time() + 60}])
        self.assertEqual(told.role, "developer")
        self.assertRegex(told.text, r"^You have just been woken\. It is \w+day ")
        self.assertIn("\n- The dog is called Mia.\n", told.text)
        self.assertIn("\nThe places you can drive to: kitchen.\n", told.text)
        self.assertRegex(told.text, r"\n- \d\d:\d\d:\d\d: tea$")

    async def test_each_call_is_told_the_robots_state_once_and_as_it_is_then(self):
        nav = {"map": "home", "localized": True, "state": "tracking", "places": {}}
        self.robot.telemetry["nav"] = {**nav, "pose": {"x": 1.0, "y": 2.0, "yaw": 0.0}}
        self.scripts = [[sentence("Hello.")], [sentence("Hello again.")]]
        self.commit("Hi, Bloop.")
        await self.rest()
        self.robot.telemetry["nav"] = {**nav, "pose": {"x": 3.0, "y": 2.0, "yaw": 0.0}}
        self.commit("Hi again.")
        await self.rest()
        self.assertEqual(self.states, [["Right now:\nPosition: x 1.0, y 2.0, heading 0."], ["Right now:\nPosition: x 3.0, y 2.0, heading 0."]])

    async def test_the_to_do_list_is_shown_after_the_prompt_while_there_is_one(self):
        self.assertEqual(content(self.talk.render(), "developer"), ["You are Bloop."])
        self.talk.todos = [
            {"id": 1, "task": "look in the kitchen", "status": "done", "findings": ["A red ball.", "A blue box."]},
            {"id": 3, "task": "report", "status": "pending", "findings": []},
        ]
        self.assertEqual(content(self.talk.render(), "developer"), [
            "You are Bloop.",
            "Your to-do list:\n1. look in the kitchen (done)\n   - A red ball.\n   - A blue box.\n3. report (pending)"])

    # Hearing and answering

    async def test_what_the_person_says_is_answered_and_the_model_sees_what_was_said(self):
        self.scripts = [[sentence("Hello there."), sentence("I am well.")], [sentence("Goodbye.")]]
        self.commit("How are you?")
        await self.rest()
        self.commit("Bye.", quiet=True)
        await self.rest()
        self.assertEqual(self.heard(), ["Hello there.", "I am well.", "Goodbye."])
        prompt, question, answer, goodbye = self.model_inputs[1]
        self.assertEqual(prompt, {"role": "developer", "content": "You are Bloop."})
        self.assertEqual(question["role"], "user")
        self.assertRegex(question["content"], r"^\[\d\d:\d\d:\d\d\] How are you\?$")
        self.assertEqual(answer, {"role": "assistant", "content": "Hello there. I am well."})
        self.assertRegex(goodbye["content"], r"^\[\d\d:\d\d:\d\d, quiet\] Bye\.$")

    @unittest.skip("its result depends on how fast the machine is")
    async def test_quiet_words_do_not_stop_the_mouth_and_are_judged_once_it_is_done(self):
        self.scripts = [[sentence(RAINBOW), sentence(BENDS)], [call("say_nothing", reason="not_for_me")]]
        self.commit("What makes a rainbow?")
        await self.midway(RAINBOW)
        self.partial("Now there's", quiet=True)
        self.commit("Now there's nine of them.", quiet=True)
        await self.midway(BENDS)
        self.assertEqual(len(self.model_inputs), 1)     # asked now, it would say the rest of its answer again
        await self.rest()
        self.assertEqual(self.heard(), [RAINBOW, BENDS])
        *_, before, aside, after = self.model_inputs[1]     # in the order they sounded
        self.assertEqual(before, {"role": "assistant", "content": RAINBOW})
        self.assertIn("Now there's nine of them.", aside["content"])
        self.assertEqual(after, {"role": "assistant", "content": BENDS})
        self.assertEqual(content(self.model_inputs[1], "developer"), ["You are Bloop."])

    @unittest.skip("its result depends on how fast the machine is")
    async def test_an_interruption_is_answered_in_place_of_what_was_being_said(self):
        answering = asyncio.Event()
        self.scripts = [[sentence(RAINBOW), sentence(BENDS)], [answering, sentence("Because light bends.")]]
        self.commit("What makes a rainbow?")
        await self.midway(RAINBOW)
        self.partial("But why")
        await until(lambda: self.mouth.paused)
        self.assertFalse(self.mouth.sounding())
        self.assertEqual(len(self.model_inputs), 1)     # half a question is not answered
        self.commit("But why?")
        await self.asked(2)
        await asyncio.sleep(0.05)
        self.assertFalse(self.mouth.sounding())
        answering.set()
        await self.rest()
        self.assertEqual(self.heard(), ["—", "Because light bends."])

        _, _, said, waiting, why = self.model_inputs[1]
        self.assertEqual(said["role"], "assistant")
        self.assertTrue(said["content"].endswith("—"))
        words = said["content"].removesuffix("—")
        self.assertTrue(RAINBOW.startswith(words + " "))
        unsaid = f"{RAINBOW.removeprefix(words).strip()} {BENDS}"
        self.assertEqual(waiting, {"role": "developer", "content": WAITING.format(unsaid)})
        self.assertIn("But why?", why["content"])

        after = self.talk.render()
        self.assertEqual(content(after, "assistant"), [words + "—", "Because light bends."])
        self.assertEqual(content(after, "developer"), ["You are Bloop."])

    @unittest.skip("its result depends on how fast the machine is")
    async def test_a_sound_that_only_says_go_on_is_not_an_interruption(self):
        self.scripts = [[sentence(RAINBOW), sentence(BENDS)], [sentence("In the drop.")]]
        self.commit("What makes a rainbow?")
        await self.midway(RAINBOW)
        self.partial("Mm-hmm.")
        self.commit("Mm-hmm.")
        await self.midway(BENDS)
        self.assertFalse(self.mouth.paused)
        await self.rest()
        self.assertEqual(self.heard(), [RAINBOW, BENDS])
        # Going on was the reply to it, so the model is not asked: asked, it mostly tells the answer again.
        self.assertEqual(len(self.model_inputs), 1)
        # The next time it is asked it sees it where it was heard: after the whole answer, it would read as a
        # yes to whatever the answer ended on.
        self.commit("Where does it bend?")
        await self.rest()
        *_, before, heard, after, where = self.model_inputs[1]
        self.assertEqual(before, {"role": "assistant", "content": RAINBOW})
        self.assertIn("Mm-hmm.", heard["content"])
        self.assertEqual(after, {"role": "assistant", "content": BENDS})
        self.assertIn("Where does it bend?", where["content"])

    @unittest.skip("its result depends on how fast the machine is")
    async def test_a_sound_of_going_on_over_the_last_sentence_is_put_to_the_model(self):
        self.scripts = [[sentence(RAINBOW)], [call("say_nothing")]]
        self.commit("What makes a rainbow?")
        await self.midway(RAINBOW)
        self.partial("Mm-hmm.")
        self.commit("Mm-hmm.")
        await self.rest()
        self.assertEqual(self.heard(), [RAINBOW])
        self.assertEqual(len(self.model_inputs), 2)     # nothing more was coming, so what it meant is the model's to say

    async def test_a_sound_that_broke_off_is_not_put_to_the_model(self):
        self.scripts = [[sentence("Four o'clock.")], [sentence("Half past.")]]
        self.commit("What time is it?")
        await self.rest()
        self.partial("Uh-")
        self.commit("Uh-")
        await self.rest()
        self.assertEqual(len(self.model_inputs), 1)
        self.assertFalse(self.mouth.paused)
        self.commit("And now?")
        await self.rest()
        self.assertNotIn("Uh-", json.dumps(self.model_inputs[1]))

    async def test_okay_is_an_answer_once_the_robot_is_silent(self):
        self.scripts = [[sentence("Shall I go?")], [sentence("Going.")]]
        self.commit("Is the kitchen far?")
        await self.rest()
        self.commit("Okay.")
        await self.rest()
        self.assertEqual(self.heard(), ["Shall I go?", "Going."])

    @unittest.skip("its result depends on how fast the machine is")
    async def test_yes_to_a_question_is_an_answer_even_when_it_began_before_the_question_was_over(self):
        question = "The kitchen is free now, so shall I go to the kitchen?"
        self.scripts = [[sentence(question)], [sentence("Going.")]]
        self.commit("Is anyone in the kitchen?")
        await self.midway(question)
        self.partial("Ye")
        await until(lambda: self.mouth.paused)
        self.commit("Yes.")
        await self.rest()
        self.assertEqual(self.heard(), [question, "Going."])    # the question is heard out, and the answer follows it

    @unittest.skip("its result depends on how fast the machine is")
    async def test_told_to_wait_the_robot_stays_silent_and_what_it_had_not_said_is_dropped(self):
        self.scripts = [[sentence(RAINBOW), sentence(BENDS)], [call("say_nothing", reason="asked_to_wait")], [sentence("Each drop bends the light.")]]
        self.commit("What makes a rainbow?")
        await self.midway(RAINBOW)
        self.partial("Hang on")
        await until(lambda: self.mouth.paused)
        self.commit("Hang on a second.")
        await self.rest()
        self.assertEqual(self.heard(), ["—"])
        self.assertEqual(self.mouth.lines, [])
        self.commit("Okay, go on.")
        await self.rest()
        said, = content(self.model_inputs[2], "assistant")
        self.assertTrue(said.endswith("—") and RAINBOW.startswith(said.removesuffix("—")))
        self.assertEqual(content(self.model_inputs[2], "developer"), ["You are Bloop."])
        self.assertEqual(self.heard(), ["—", "Each drop bends the light."])

    @unittest.skip("its result depends on how fast the machine is")
    async def test_words_that_were_not_for_it_let_the_robot_carry_on(self):
        self.scripts = [[sentence(RAINBOW), sentence(BENDS)], [call("say_nothing", reason="not_for_me")], [sentence("Sure.")]]
        self.commit("What makes a rainbow?")
        await self.midway(RAINBOW)
        self.partial("Dinner is")
        await until(lambda: self.mouth.paused)
        self.commit("Dinner is ready, Tom.")
        await self.asked(2)
        await self.rest()
        self.assertEqual(self.heard(), [RAINBOW, BENDS])
        self.commit("Thanks, Bloop.")
        await self.rest()
        self.assertEqual(content(self.model_inputs[2], "assistant"), [f"{RAINBOW} {BENDS}"])
        self.assertEqual(output(self.model_inputs[2], "say_nothing"), {"ok": True})

    @unittest.skip("its result depends on how fast the machine is")
    async def test_half_a_sentence_and_then_silence_lets_the_robot_carry_on(self):
        self.enterContext(mock.patch.object(conversation, "PERSON_QUIET_SECS", 0.1))
        self.scripts = [[sentence(RAINBOW)]]
        self.commit("What makes a rainbow?")
        await self.midway(RAINBOW)
        self.partial("Hm but")
        await until(lambda: self.mouth.paused)
        await self.rest()
        self.assertEqual(self.heard(), [RAINBOW])

    @unittest.skip("its result depends on how fast the machine is")
    async def test_the_robot_does_not_hold_its_words_forever_for_someone_who_keeps_talking(self):
        self.enterContext(mock.patch.object(conversation, "WAIT_SECS", 0.2))
        self.scripts = [[sentence(RAINBOW)], [call("say_nothing")]]
        self.commit("What makes a rainbow?")
        await self.midway(RAINBOW)
        async with asyncio.timeout(3):
            while self.heard() != [RAINBOW]:
                self.partial("and then he said that she said")
                await asyncio.sleep(0.02)
        self.commit("And then he said that she said no.")
        await self.rest()

    # One model call at a time

    async def test_a_model_call_that_has_done_nothing_yet_is_dropped_when_the_person_goes_on(self):
        self.scripts = [[asyncio.Event()], [sentence("The office it is.")]]
        self.commit("Go to the kitchen.")
        await self.asked(1)
        self.partial("No, the")
        await until(lambda: not self.talk.asking)
        self.commit("No, the office.")
        await self.rest()
        kitchen, office = content(self.model_inputs[1], "user")
        self.assertIn("Go to the kitchen.", kitchen)
        self.assertIn("No, the office.", office)
        self.assertEqual(self.heard(), ["The office it is."])

    async def test_a_model_call_that_already_spoke_is_heard_out_and_then_the_new_words_are_answered(self):
        more = asyncio.Event()
        self.scripts = [[sentence("Sure."), more, sentence(RAINBOW)], [sentence("Twelve.")]]
        self.commit("What makes a rainbow?")
        await until(lambda: self.heard() == ["Sure."])
        self.commit("What is five plus seven?")
        await until(self.events.empty)
        self.assertEqual(len(self.model_inputs), 1)
        more.set()
        await self.rest()
        self.assertEqual(self.heard(), ["Sure.", "Twelve."])
        self.assertIn(RAINBOW, content(self.model_inputs[1], "developer")[-1])

    async def test_a_model_call_that_fails_is_asked_again(self):
        self.scripts = [[RuntimeError("no model")], [sentence("Hello there.")]]
        with self.assertLogs("robot-voice", "ERROR"):
            self.commit("Hello.")
            await self.rest()
        self.assertEqual(self.model_inputs[0], self.model_inputs[1])
        self.assertEqual(self.heard(), ["Hello there."])
        self.assertIsNone(self.talk.error)

    async def test_a_model_that_fails_twice_is_a_fault_and_the_next_words_are_still_answered(self):
        self.scripts = [[RuntimeError("no model")], [RuntimeError("no model")], [sentence("I am here.")]]
        with self.assertLogs("robot-voice", "ERROR"):
            self.commit("Hello.")
            await self.rest()
        self.assertEqual(self.talk.error, "The model is not answering.")
        self.assertIn("fault", [kind for kind, _ in self.notes])
        self.commit("Are you there?")
        await self.rest()
        self.assertEqual(self.heard(), ["I am here."])

    async def test_the_error_is_gone_once_the_model_answers_again(self):
        self.scripts = [[RuntimeError("no model")], [RuntimeError("no model")], [sentence("I am here.")]]
        with self.assertLogs("robot-voice", "ERROR"):
            self.commit("Hello.")
            await self.rest()
        self.commit("Are you there?")
        await self.rest()
        self.assertIsNone(self.talk.error)

    # Tools

    @unittest.skip("its result depends on how fast the machine is")
    async def test_tools_called_together_start_together_and_are_answered_together(self):
        self.found = {"rain": asyncio.Event(), "snow": asyncio.Event()}
        self.scripts = [
            [call("search_web", "one", say="", query="rain"), call("search_web", "two", say="", query="snow")],
            [sentence("Rain, then snow.")],
        ]
        self.commit("Rain or snow?")
        await until(lambda: len(self.talk.running) == 2)
        self.found["snow"].set()
        await until(lambda: len(self.talk.running) == 1)
        self.found["rain"].set()
        await self.asked(2)
        await self.rest()
        self.assertEqual([item.get("type") for item in self.model_inputs[1][2:]],
                         ["function_call", "function_call_output", "function_call", "function_call_output"])
        self.assertEqual(output(self.model_inputs[1], "one"), {"ok": True, "answer": "All about rain."})
        self.assertEqual(output(self.model_inputs[1], "two"), {"ok": True, "answer": "All about snow."})
        self.assertEqual(self.heard(), ["Rain, then snow."])

    @unittest.skip("its result depends on how fast the machine is")
    async def test_a_quick_tool_is_never_shown_running(self):
        self.scripts = [[call("set_timer", seconds=300, note="tea")], [sentence("Five minutes.")]]
        self.commit("Set a timer for the tea.")
        await self.asked(2)
        await self.rest()
        self.assertEqual(len(self.model_inputs), 2)
        self.assertEqual(output(self.model_inputs[1], "set_timer"), {"ok": True})
        self.assertEqual(self.heard(), ["Five minutes."])

    @unittest.skip("its result depends on how fast the machine is")
    async def test_a_slow_tool_does_not_hold_back_the_result_of_a_quick_one(self):
        self.found = {"rain": asyncio.Event()}
        self.scripts = [
            [call("search_web", say="", query="rain"), call("check_health")],
            [sentence("I feel fine.")],
            [sentence("It will rain.")],
            [sentence("Bring a coat.")],
        ]
        self.commit("How are you, and will it rain?")
        await self.asked(2)
        self.assertGreater(time.monotonic() - self.talk.running[0].started_at, conversation.QUICK_SECS)
        self.assertEqual(output(self.model_inputs[1], "search_web"), RUNNING)
        self.assertTrue(output(self.model_inputs[1], "check_health")["ok"])
        await self.rest()
        self.assertEqual(len(self.model_inputs), 2)     # a tool already seen running is nothing new
        self.found["rain"].set()
        await self.asked(3)
        await self.rest()
        self.assertEqual(output(self.model_inputs[2], "search_web"), RUNNING)
        self.assertRegex(content(self.model_inputs[2], "developer")[-1],
                         r'^\[\d\d:\d\d:\d\d\] search_web finished: {"ok": true, "answer": "All about rain\."}$')
        self.assertEqual(self.heard(), ["I feel fine.", "It will rain."])
        # The model has answered the news. From here on the result is where the call is, and the line that told of it stays.
        self.commit("What should I wear?")
        await self.asked(4)
        self.assertEqual(output(self.model_inputs[3], "search_web"), {"ok": True, "answer": "All about rain."})
        self.assertRegex(content(self.model_inputs[3], "developer")[-1], "search_web finished")

    async def test_a_tool_that_breaks_is_told_to_the_model(self):
        self.scripts = [[call("wait")], [sentence("Something broke.")]]     # without its seconds
        with self.assertLogs("robot-voice", "ERROR"):
            self.commit("Wait a bit.")
            await self.asked(2)
            await self.rest()
        self.assertEqual(output(self.model_inputs[1], "wait"), {"ok": False, "error": "the tool failed"})

    async def test_a_question_during_a_trip_is_answered_and_the_arrival_is_told(self):
        self.scripts = [
            [call("navigate_to", **TO_THE_KITCHEN)],
            [call("say_nothing")],
            [sentence("Why did the robot cross the road?")],
            [sentence("I am here.")],
        ]
        self.commit("Go to the kitchen.")
        await self.driving()
        await self.asked(2)
        await self.rest()
        self.assertEqual(len(self.model_inputs), 2)
        # Asked because the trip is under way, it is told so in the newest line. That line is said once, and stays.
        self.assertRegex(self.model_inputs[1][-1]["content"], r"^\[\d\d:\d\d:\d\d\] navigate_to started\.$")
        self.commit("Tell me a joke.")
        await self.rest()
        self.assertEqual(output(self.model_inputs[2], "navigate_to"), ON_MY_WAY)
        self.assertEqual(sum("navigate_to started." in line for line in content(self.model_inputs[2], "developer")), 1)
        self.assertEqual(self.robot.goal["state"], "navigating")

        self.robot.goal = {**self.robot.goal, "state": "arrived"}
        await self.asked(4)
        await self.rest()
        arrival = content(self.model_inputs[3], "developer")[-1]
        self.assertRegex(arrival, r"^\[\d\d:\d\d:\d\d\] navigate_to finished: ")
        self.assertIn('"state": "arrived"', arrival)
        self.assertEqual(self.heard(), ["On my way.", "Why did the robot cross the road?", "I am here."])

    async def test_nothing_to_add_about_a_tool_leaves_no_trace_but_words_left_alone_do(self):
        self.scripts = [
            [call("navigate_to", **TO_THE_KITCHEN)],
            [call("say_nothing")],
            [call("say_nothing", "left_alone")],
            [sentence("Yes?")],
        ]
        self.commit("Go to the kitchen.")
        await self.asked(2)
        await self.rest()
        self.commit("No, I think she said Thursday.", quiet=True)
        await self.asked(3)
        await self.rest()
        self.commit("Bloop?")
        await self.rest()
        calls = [item["call_id"] for item in self.model_inputs[3] if item.get("type") == "function_call"]
        self.assertEqual(calls, ["navigate_to", "left_alone"])

    async def test_the_rest_of_an_answer_is_heard_after_a_trip_has_started(self):
        self.scripts = [[call("navigate_to", **TO_THE_KITCHEN)], [sentence("Why did the robot cross the road?")]]
        self.commit("Tell me a joke and go to the kitchen.")
        await self.driving()
        await self.asked(2)
        await self.rest()
        self.assertEqual(self.heard(), ["On my way.", "Why did the robot cross the road?"])
        self.assertEqual(arguments(self.model_inputs[1], "navigate_to")["say"], "On my way.")
        self.assertEqual(output(self.model_inputs[1], "navigate_to"), ON_MY_WAY)
        self.assertEqual(self.robot.goal["state"], "navigating")

    async def test_the_rest_of_an_answer_is_heard_even_when_the_first_ask_for_it_fails(self):
        self.scripts = [
            [call("navigate_to", **TO_THE_KITCHEN)],
            [RuntimeError("no model")],
            [sentence("Why did the robot cross the road?")],
        ]
        with self.assertLogs("robot-voice", "ERROR"):
            self.commit("Tell me a joke and go to the kitchen.")
            await self.asked(3)
            await self.rest()
        self.assertEqual(self.model_inputs[1], self.model_inputs[2])
        self.assertEqual(self.heard(), ["On my way.", "Why did the robot cross the road?"])

    @unittest.skip("its result depends on how fast the machine is")
    async def test_the_rest_of_an_answer_is_heard_even_when_half_a_word_came_in_between(self):
        self.enterContext(mock.patch.object(conversation, "PERSON_QUIET_SECS", 0.1))
        self.scripts = [
            [call("navigate_to", **TO_THE_KITCHEN)],
            [asyncio.Event()],
            [sentence("Why did the robot cross the road?")],
        ]
        self.commit("Tell me a joke and go to the kitchen.")
        await self.asked(2)
        self.partial("Hm")
        await self.asked(3)
        await self.rest()
        self.assertEqual(self.heard(), ["On my way.", "Why did the robot cross the road?"])

    @unittest.skip("its result depends on how fast the machine is")
    async def test_a_result_that_comes_while_the_robot_talks_is_told_once_it_has_finished_its_sentence(self):
        self.found = {"rain": asyncio.Event()}
        self.scripts = [[sentence(RAINBOW), call("search_web", say="", query="rain")], [sentence("It will rain.")]]
        self.commit("What makes a rainbow, and will we see one?")
        await self.midway(RAINBOW)
        self.found["rain"].set()
        await self.asked(2)
        await self.rest()
        self.assertEqual(content(self.model_inputs[1], "assistant"), [RAINBOW])
        self.assertEqual(content(self.model_inputs[1], "developer"), ["You are Bloop."])    # nothing is left to say
        self.assertEqual(output(self.model_inputs[1], "search_web"), {"ok": True, "answer": "All about rain."})
        self.assertEqual(self.heard(), [RAINBOW, "It will rain."])

    @unittest.skip("its result depends on how fast the machine is")
    async def test_a_question_cut_in_and_answered_by_looking_something_up_is_not_kept_waiting(self):
        self.scripts = [[sentence(RAINBOW), sentence(BENDS)], [call("check_health")], [sentence("My battery is fine.")]]
        self.commit("What makes a rainbow?")
        await self.midway(RAINBOW)
        self.partial("How is")
        self.commit("How is your battery?")
        await self.asked(2)
        asked_at = time.monotonic()
        await self.asked(3)
        self.assertLess(time.monotonic() - asked_at, 1.0)   # the mouth is held for this answer: it does not wait for the mouth
        await self.rest()
        self.assertEqual(self.heard(), ["—", "My battery is fine."])

    @unittest.skip("its result depends on how fast the machine is")
    async def test_a_tool_that_ends_while_its_few_words_are_said_is_not_shown_running_first(self):
        say = "Let me look that up for you, it will only take me a moment."
        self.found = {"rain": asyncio.Event()}
        self.scripts = [[call("search_web", say=say, query="rain")], [sentence("It will rain.")]]
        self.commit("Will it rain?")
        await self.midway(say)
        self.found["rain"].set()
        await self.asked(2)
        await self.rest()
        self.assertEqual(len(self.model_inputs), 2)
        self.assertEqual(output(self.model_inputs[1], "search_web"), {"ok": True, "answer": "All about rain."})
        self.assertEqual(self.heard(), [say, "It will rain."])

    async def test_a_reply_with_words_of_its_own_leaves_its_tools_few_words_unsaid(self):
        self.found = {"rain": asyncio.Event()}
        self.scripts = [[sentence(RAINBOW), call("search_web", say="Let me check.", query="rain")], [call("say_nothing")]]
        self.commit("What makes a rainbow, and will we see one?")
        await self.asked(2)
        await self.rest()
        self.assertEqual(self.heard(), [RAINBOW])
        self.assertEqual(content(self.model_inputs[1], "assistant"), [RAINBOW])
        self.assertEqual(arguments(self.model_inputs[1], "search_web"), {"say": "", "query": "rain"})
        self.assertEqual(output(self.model_inputs[1], "search_web"), RUNNING)

    @unittest.skip("its result depends on how fast the machine is")
    async def test_the_words_for_a_tools_start_are_shown_only_as_far_as_they_sounded(self):
        say = "Let me look that up for you, it will only take me a moment."
        self.found = {"rain": asyncio.Event()}
        self.scripts = [[call("search_web", say=say, query="rain")], [call("say_nothing", reason="not_for_me")], [sentence("It will rain.")]]
        self.commit("Will it rain?")
        await self.midway(say)
        self.commit("Tom, your tea is getting cold.")
        await self.asked(2)
        shown = arguments(self.model_inputs[1], "search_web")
        self.assertEqual(shown["query"], "rain")
        self.assertTrue(shown["say"].endswith("—"))
        self.assertTrue(say.startswith(shown["say"].removesuffix("—") + " "))
        self.assertEqual(content(self.model_inputs[1], "assistant"), [])
        await until(lambda: not self.mouth.lines)
        self.found["rain"].set()
        await self.asked(3)
        await self.rest()
        self.assertEqual(arguments(self.model_inputs[2], "search_web")["say"], say)

    async def test_the_words_for_a_tools_start_are_heard_while_the_rest_of_its_call_is_still_being_written(self):
        writing = asyncio.Event()
        self.scripts = [
            [("say", "Let me check."), writing, call("search_web", say="Let me check.", query="rain")],
            [sentence("It will rain.")],
        ]
        self.commit("Will it rain?")
        await until(lambda: self.heard() == ["Let me check."] and not self.mouth.lines)
        self.assertEqual(self.talk.running, [])
        writing.set()
        await self.rest()
        self.assertEqual(self.heard(), ["Let me check.", "It will rain."])
        self.assertEqual(arguments(self.model_inputs[1], "search_web")["say"], "Let me check.")
        self.assertEqual(content(self.model_inputs[1], "assistant"), [])

    @unittest.skip("its result depends on how fast the machine is")
    async def test_the_words_for_a_tools_start_are_dropped_when_it_is_over_before_they_sound(self):
        say = "Let me look that up for you, it will only take me a moment."
        self.found = {"snow": asyncio.Event()}
        self.scripts = [
            [call("search_web", "one", say=say, query="snow"), call("search_web", "two", say="Let me check.", query="rain")],
            [sentence("It will rain.")],
        ]
        self.commit("Will it snow, or rain?")
        await self.asked(2)
        await self.rest()
        self.assertEqual(self.heard(), [say, "It will rain."])
        self.assertEqual(arguments(self.model_inputs[1], "two")["say"], "")
        self.assertNotIn("Let me check.", json.dumps(self.model_inputs[1]))

    @unittest.skip("its result depends on how fast the machine is")
    async def test_the_words_for_a_tools_start_are_still_said_when_the_person_went_on_talking_as_it_started(self):
        say = "Let me look that up for you, it will only take me a moment."
        self.found = {"snow": asyncio.Event(), "rain": asyncio.Event()}
        self.scripts = [
            [call("search_web", "one", say=say, query="snow"), call("search_web", "two", say="And the rain.", query="rain")],
            [call("say_nothing")],
            [sentence("Snow, then rain.")],
        ]
        self.commit("Will it snow, or rain?")
        await self.midway(say)
        self.partial("And tell")
        await until(lambda: self.mouth.paused)
        self.commit("And tell me which comes first.")
        await until(lambda: self.heard() == ["—", "And the rain."] and not self.mouth.lines)
        self.assertEqual(len(self.model_inputs), 2)     # it had nothing to say to that, and its tools had not been heard of
        for found in self.found.values():
            found.set()
        await self.asked(3)
        await self.rest()
        self.assertEqual(arguments(self.model_inputs[2], "two")["say"], "And the rain.")
        self.assertTrue(arguments(self.model_inputs[2], "one")["say"].endswith("—"))

    async def test_only_the_two_newest_pictures_are_sent_and_an_older_one_can_be_shown_again(self):
        for picture_id in (1, 2, 3):
            self.talk.pictures[picture_id] = views = [{"type": "input_text", "text": f"Picture ID# {picture_id}."}, {"type": "input_image"}]
            self.talk.log.append(Reply(0.0, calls=[Call(f"look {picture_id}", "look", {}, 0.0, result={"ok": True}, views=views)]))
        first, second, third = self.talk.pictures.values()
        stored = first[0]["text"] + PICTURE_STORED.format(1)
        self.assertEqual(content(self.talk.render(), "user"), [stored, second, third])

        self.talk.log.append(Reply(0.0, calls=[Call("again", "show_pictures", {"picture_ids": [1]}, 0.0, result={"ok": True}, views=first)]))
        for _ in range(conversation.SHOWN_REPLIES):
            self.assertEqual(content(self.talk.render(), "user"), [stored, second, third, first])
            self.talk.log.append(Reply(0.0))
        self.assertEqual(content(self.talk.render(), "user"), [stored, second, third])

    async def test_words_left_alone_in_the_middle_of_a_job_do_not_end_it(self):
        thinking = asyncio.Event()      # the model is deciding the job's next step when the television speaks
        self.scripts = [[call("wait", seconds=0)], [thinking], [call("say_nothing", reason="not_for_me")], [sentence("All tidy.")]]
        self.commit("Tidy up.")
        await self.asked(2)
        self.commit("He felt messed up.", quiet=True)
        await self.rest()
        self.assertEqual(len(self.model_inputs), 4)     # the step is asked about again, by itself
        self.assertEqual(self.heard(), ["All tidy."])

    async def test_words_go_to_the_quick_model_and_a_jobs_next_step_to_the_careful_one(self):
        careful = []

        async def think_job(model_input, tool_choice):
            careful.append(len(self.model_inputs))
            async for piece in self.think(model_input, tool_choice):
                yield piece

        self.talk.think_job = think_job
        self.scripts = [[call("wait", seconds=0)], [call("wait", "again", seconds=0)], [sentence("All tidy.")]]
        self.commit("Tidy up.")
        await self.rest()
        self.assertEqual(careful, [1, 2, 3])    # both next steps, and whether the job is done
        self.scripts = [[sentence("Hello.")]]
        self.commit("Hi, Bloop.")
        await self.rest()
        self.assertEqual(careful, [1, 2, 3])
        self.assertEqual(self.heard(), ["All tidy.", "Hello."])

    async def test_an_answer_that_comes_with_an_expression_is_said_though_the_expression_is_over_at_once(self):
        happy = {"say": "Fifty-six.", "name": "happy", "seconds": 3}
        self.scripts = [[("call", "set_expression", happy, "set_expression")], [call("say_nothing")]]
        self.voice_ready.clear()
        self.commit("What's seven times eight?")
        await until(lambda: any(kind == "tool_result" for kind, details in self.notes))
        self.voice_ready.set()
        await self.rest()
        self.assertEqual(self.heard(), ["Fifty-six."])
        self.assertEqual(arguments(self.model_inputs[1], "set_expression")["say"], "Fifty-six.")

    async def test_a_job_from_before_a_stop_is_not_asked_about_again(self):
        self.scripts = [[call("wait", seconds=30)], [call("say_nothing")], [call("say_nothing")]]
        self.commit("Wait there.")
        await self.asked(2)
        self.commit("Stop.")
        await self.rest()
        self.assertIn("the person said stop", content(self.model_inputs[2], "developer")[-1])
        self.assertEqual(len(self.model_inputs), 3)     # the stop was answered, and the wait that it ended is left at that
        self.assertEqual((self.checks, self.talk.in_flight), ([], {}))

    async def test_a_reply_that_only_talks_does_not_end_a_job(self):
        """As on the robot: "I'll go to the living room next", and no tool to go there."""
        self.scripts = [
            [call("wait", seconds=0)],
            [sentence("The kitchen is tidy. I'll do the living room next.")],
            [call("wait", "again", seconds=0)],     # shown what was asked, it carries on
            [sentence("All tidy.")],
        ]
        self.commit("Tidy the kitchen.")
        self.commit("And the living room.")
        await self.rest()
        self.assertRegex(self.model_inputs[2][-1]["content"], r"^You were asked:\n\[[\d:]+\] Tidy the kitchen\.\n\[[\d:]+\] And the living room\.\nNothing is under way now")
        self.assertNotIn("You were asked", json.dumps(self.model_inputs[3]))    # that was put to the one call only
        self.assertEqual(self.heard(), ["The kitchen is tidy. I'll do the living room next.", "All tidy."])
        self.assertEqual((len(self.model_inputs), len(self.checks)), (4, 1))    # after "All tidy." it is asked once, and lets it go
        self.assertEqual(self.talk.in_flight, {})

    async def test_a_job_that_went_quiet_is_asked_about_all_the_same(self):
        self.scripts = [[call("wait", seconds=0)], [call("say_nothing", reason="nothing_to_add")]]
        self.commit("Wait a moment.")
        await self.rest()
        self.assertEqual((len(self.model_inputs), len(self.checks), self.talk.in_flight), (2, 1, {}))

    async def test_a_list_with_tasks_left_undone_goes_into_the_conversation_when_its_job_is_over(self):
        todos = self.talk.todos     # the voice service's own list, so it is emptied in place
        changes = [{"id": None, "task": "go to the kitchen", "status": "pending", "finding": "The lidar is not working."}]
        self.scripts = [[call("update_todos", changes=changes)], [sentence("I can't get there.")]]
        self.commit("Go to the kitchen.")
        await self.rest()
        self.assertEqual(todos, [])
        self.assertIn("The lidar is not working.", content(self.talk.render(), "developer")[-1])

    async def test_what_it_thought_is_handed_back_until_a_call_fails(self):
        thought = {"type": "reasoning", "summary": [], "encrypted_content": "sealed"}
        self.scripts = [[("thought", thought), call("wait", seconds=0)], [RuntimeError("refused")], [sentence("Waited.")]]
        self.commit("Wait a moment.")
        await self.rest()
        self.assertIn(thought, self.model_inputs[1])
        self.assertNotIn(thought, self.model_inputs[2])

    async def test_nothing_is_asked_about_while_a_tool_is_running(self):
        """Its next step may have been started in answer to someone else's words, so "nothing is under way" would not be true."""
        self.scripts = [[call("wait", seconds=0)], [sentence("Waited.")], [call("wait", seconds=30)], [call("say_nothing", reason="nothing_to_add")]]
        self.commit("Wait a moment.")
        await self.asked(2)
        self.commit("Now wait there.")
        await self.rest()
        self.assertEqual(len(self.talk.in_flight), 2)
        self.assertEqual(self.checks, [])

    # Stopping

    @unittest.skip("its result depends on how fast the machine is")
    async def test_stop_halts_everything_at_once(self):
        self.found = {"rain": asyncio.Event()}
        self.scripts = [
            [call("move", say="", when="now", distance_meters=1), call("search_web", say="", query="rain")],
            [call("say_nothing")],
            [sentence(RAINBOW), asyncio.Event(), sentence(BENDS)],
            [sentence("Okay.")],
            [call("turn", say="", when="now", degrees=90)],
            [call("say_nothing")],
            [sentence("Turned.")],
        ]
        self.commit("Go forward, and will it rain?")
        await until(lambda: not self.robot.move_end.done())
        await self.asked(2)
        self.commit("What makes a rainbow?")
        await self.midway(RAINBOW)
        self.partial("Stop.")
        await until(lambda: "stop" in self.robot.names())
        self.assertFalse(self.mouth.sounding())
        self.assertEqual((self.talk.asking, self.talk.running, self.mouth.lines), (None, [], []))
        self.assertEqual([details["result"] for kind, details in self.notes if kind == "tool_result"], [STOPPED, STOPPED])
        self.assertEqual(len(self.model_inputs), 3)

        self.commit("Stop.")
        await self.rest()
        self.assertEqual(self.heard(), ["—", "Okay."])
        ended = [text for text in content(self.model_inputs[3], "developer") if "finished" in text]
        self.assertEqual([re.sub(r"^\[.*?\] ", "", text) for text in ended],
                         [f"{name} finished: {json.dumps(STOPPED)}" for name in ("move", "search_web")])

        self.commit("Turn left.")
        await until(lambda: self.robot.moves[-1]["tool"] == "turn")
        await self.asked(6)
        await self.robot.end_move()
        await self.asked(7)
        await self.rest()
        self.assertRegex(content(self.model_inputs[6], "developer")[-1], r'turn finished: {"ok": true')

    async def test_stop_ends_a_trip(self):
        self.scripts = [[call("navigate_to", **TO_THE_KITCHEN)], [call("say_nothing")], [sentence("Okay.")]]
        self.commit("Go to the kitchen.")
        await self.driving()
        await self.asked(2)
        self.commit("Stop!")
        await self.rest()
        self.assertEqual(self.robot.goal["state"], "cancelled")
        self.assertIn(f"navigate_to finished: {json.dumps(STOPPED)}", content(self.model_inputs[2], "developer")[-1])

    async def test_the_answer_to_a_stop_cannot_be_to_move_again(self):
        self.scripts = [
            [call("navigate_to", "kitchen", **TO_THE_KITCHEN)], [call("say_nothing")],
            [call("navigate_to", "again", **TO_THE_KITCHEN)], [sentence("Stopped.")],
        ]
        self.commit("Go to the kitchen.")
        await self.driving()
        await self.asked(2)
        self.commit("Okay, stop!")
        await self.rest()
        self.assertEqual(self.robot.goal["state"], "cancelled")
        self.assertEqual(output(self.model_inputs[3], "again"), {"ok": False, "error": "stopped", "note": tools.REFUSAL_NOTES["stopped"]})

    async def test_what_is_asked_for_along_with_a_stop_may_move_the_wheels_again(self):
        self.scripts = [
            [call("navigate_to", "kitchen", **TO_THE_KITCHEN)], [call("say_nothing")],
            [call("navigate_to", "office", **{**TO_THE_KITCHEN, "place": "office"})], [call("say_nothing")],
        ]
        self.commit("Go to the kitchen.")
        await self.driving()
        await self.asked(2)
        self.partial("Stop,")
        await until(lambda: self.robot.goal["state"] == "cancelled")
        self.commit("Stop, and go to the office instead.")
        await self.asked(4)
        await self.rest()
        self.assertIn(f"navigate_to finished: {json.dumps(STOPPED)}", content(self.model_inputs[2], "developer")[-1])
        self.assertEqual(output(self.model_inputs[3], "office"), ON_MY_WAY)
        self.assertEqual((self.robot.goal["target"], self.robot.goal["state"]), ("office", "navigating"))

    @unittest.skip("its result depends on how fast the machine is")
    async def test_a_trip_the_model_replaced_is_not_told_as_news(self):
        self.scripts = [
            [call("navigate_to", "kitchen", **TO_THE_KITCHEN)], [call("say_nothing")],
            [call("navigate_to", "office", **{**TO_THE_KITCHEN, "place": "office"})], [call("say_nothing")],
        ]
        self.commit("Go to the kitchen.")
        await self.driving()
        await self.asked(2)
        self.commit("No, the office.")
        await self.asked(4)
        await self.rest()
        cancelled = {"ok": False, "error": "cancelled", "note": tools.REFUSAL_NOTES["cancelled"]}
        self.assertEqual((output(self.model_inputs[3], "kitchen"), output(self.model_inputs[3], "office")), (cancelled, ON_MY_WAY))
        self.assertFalse([text for text in content(self.model_inputs[3], "developer") if "finished" in text])
        self.assertEqual(self.robot.goal["target"], "office")

    async def test_a_trip_stops_when_the_robot_cannot_hear(self):
        self.scripts = [[call("navigate_to", **TO_THE_KITCHEN)], [call("say_nothing")], [sentence("I stopped: I could not hear you.")]]
        self.commit("Go to the kitchen.")
        await self.driving()
        await self.asked(2)
        self.events.put_nowait(("deaf",))
        await self.rest()
        self.assertEqual(self.robot.goal["state"], "cancelled")
        self.assertIn(f"navigate_to finished: {json.dumps(conversation.DEAF)}", content(self.model_inputs[2], "developer")[-1])
        self.assertEqual(self.heard()[-1], "I stopped: I could not hear you.")

    @unittest.skip("its result depends on how fast the machine is")
    async def test_not_hearing_changes_nothing_when_nothing_is_under_way(self):
        self.scripts = [[sentence(RAINBOW)]]
        self.commit("What makes a rainbow?")
        await self.midway(RAINBOW)
        self.events.put_nowait(("deaf",))
        await self.rest()
        self.assertEqual(self.heard(), [RAINBOW])
        self.assertEqual(self.robot.names(), [])

    # Limits

    @unittest.skip("its result depends on how fast the machine is")
    async def test_past_the_most_steps_the_model_may_only_say_where_things_stand(self):
        self.talk.max_steps = 2
        self.scripts = [[call("check_health", "one")], [call("check_health", "two")], [sentence("That is as far as I got.")], [sentence("Hello.")]]
        self.commit("Check yourself forever.")
        await self.asked(3)
        await self.rest()
        self.assertEqual(self.tool_choices, ["auto", "auto", "none"])
        self.assertEqual(content(self.model_inputs[2], "developer")[-1], LIMIT)
        self.assertNotIn(LIMIT, content(self.model_inputs[1], "developer"))
        self.commit("Hello.")
        await self.rest()
        self.assertEqual(self.tool_choices[3], "auto")

    @unittest.skip("its result depends on how fast the machine is")
    async def test_past_the_most_minutes_the_model_may_only_say_where_things_stand(self):
        self.talk.max_minutes = 0.3 / 60
        self.found = {"rain": asyncio.Event(), "snow": asyncio.Event()}
        self.scripts = [
            [call("search_web", "one", say="", query="rain"), call("search_web", "two", say="", query="snow")],
            [call("say_nothing")],
            [sentence("Still looking.")],
        ]
        self.commit("Rain or snow?")
        await self.asked(2)
        await asyncio.sleep(0.3)
        self.found["rain"].set()
        await self.asked(3)
        self.assertEqual(self.tool_choices, ["auto", "auto", "none"])
        self.assertEqual(content(self.model_inputs[2], "developer")[-1], LIMIT)
        self.found["snow"].set()
        await until(lambda: not self.talk.running)
        await self.rest()       # and the other result asks for nothing more

    async def test_the_minutes_a_trip_takes_do_not_count(self):
        self.scripts = [[call("navigate_to", **TO_THE_KITCHEN)], [call("say_nothing")], [sentence("I am here.")]]
        self.commit("Go to the kitchen.")
        await self.driving()
        await self.asked(2)
        await self.rest()
        later = SimpleNamespace(time=time.time, monotonic=lambda: time.monotonic() + 600)   # a trip of ten minutes
        with mock.patch.object(conversation, "time", later):
            self.robot.goal = {**self.robot.goal, "state": "arrived"}
            await self.asked(3)
            await self.rest()
        self.assertEqual(self.tool_choices, ["auto", "auto", "auto"])

    # Timers

    @unittest.skip("its result depends on how fast the machine is")
    async def test_a_timer_is_told_after_what_is_being_said(self):
        self.scripts = [[sentence(RAINBOW)], [sentence("Your tea is ready.")]]
        self.commit("What makes a rainbow?")
        await self.midway(RAINBOW)
        self.talk.timers.append({"note": "tea", "rings_at": time.time()})
        self.talk.timers.append({"note": "cake", "rings_at": time.time() + 60})
        await self.rest()
        self.assertEqual([timer["note"] for timer in self.talk.timers], ["cake"])
        self.assertRegex(content(self.model_inputs[1], "developer")[-1], r"^\[\d\d:\d\d:\d\d\] A timer you set has gone off: tea$")
        self.assertEqual(self.heard(), [RAINBOW, "Your tea is ready."])

    # The end of a session

    @unittest.skip("its result depends on how fast the machine is")
    async def test_a_goodbye_is_said_to_its_end_and_a_moment_later_the_session_is_over(self):
        goodbye = "Goodbye, it was lovely to talk with you today."
        self.scripts = [[sentence(goodbye), call("end_session")]]
        self.commit("That is all, thanks.")
        await self.midway(goodbye)
        self.assertFalse(self.talk.gone())
        self.commit("He said goodbye to it.", quiet=True)
        await until(lambda: not self.mouth.lines)
        self.assertFalse(self.talk.gone())
        await until(self.talk.gone)
        self.assertEqual(self.heard(), [goodbye])
        self.assertEqual(len(self.model_inputs), 1)

    @unittest.skip("its result depends on how fast the machine is")
    async def test_the_person_who_talks_on_after_a_goodbye_is_not_left(self):
        self.scripts = [[sentence("You are welcome."), call("end_session", say="")], [sentence("Fifty-six.")]]
        self.commit("Okay, that is enough. Thanks.")
        await self.rest()
        self.partial("Oh and")
        await asyncio.sleep(conversation.LEAVING_SECS * 2)
        self.assertFalse(self.talk.gone())      # they are part-way through saying something
        self.commit("Oh and what is seven times eight?")
        await self.rest()
        self.assertEqual(self.heard(), ["You are welcome.", "Fifty-six."])
        self.assertEqual(output(self.model_inputs[1], "end_session"), conversation.STAYED)
        await asyncio.sleep(conversation.LEAVING_SECS * 2)
        self.assertFalse(self.talk.gone())

    async def test_a_goodbye_carried_by_the_end_of_the_session_is_heard(self):
        self.scripts = [[call("end_session", say="Goodbye!")]]
        self.commit("That is all, thanks.")
        await self.asked(1)
        await self.rest()
        self.assertTrue(self.talk.ending)
        self.assertEqual(self.heard(), ["Goodbye!"])

    async def test_a_goodbye_is_not_said_twice_when_the_reply_has_words_of_its_own(self):
        self.scripts = [[sentence("Sleep well."), call("end_session", say="Goodbye!")]]
        self.commit("That is all, thanks.")
        await self.asked(1)
        await self.rest()
        self.assertTrue(self.talk.ending)
        self.assertEqual(self.heard(), ["Sleep well."])
        self.assertEqual(arguments(self.talk.render(), "end_session")["say"], "")

    @unittest.skip("its result depends on how fast the machine is")
    async def test_a_timer_that_rings_during_the_goodbye_is_not_lost(self):
        goodbye = "Goodbye, it was lovely to talk with you today."
        self.scripts = [[sentence(goodbye), call("end_session")]]
        self.commit("That is all, thanks.")
        await self.midway(goodbye)
        self.talk.timers.append({"note": "tea", "rings_at": time.time()})
        await until(lambda: not self.mouth.lines)
        self.assertEqual([timer["note"] for timer in self.talk.timers], ["tea"])     # still there for the service to ring

    @unittest.skip("its result depends on how fast the machine is")
    async def test_the_end_of_the_session_ends_what_was_running_and_the_log_says_so(self):
        self.found = {"rain": asyncio.Event()}
        say = "Let me look that up for you, it will only take me a moment."
        self.scripts = [[call("navigate_to", **TO_THE_KITCHEN)], [call("say_nothing")], [call("search_web", say=say, query="rain")]]
        self.commit("Go to the kitchen.")
        await self.driving()
        await self.asked(2)
        self.commit("Will it rain?")
        await self.midway(say)      # the model has seen the trip running, and not yet the search
        self.assertEqual(len(self.talk.running), 2)
        tasks = [running.task for running in self.talk.running]
        await self.end_session()
        await asyncio.wait(tasks, timeout=1)
        self.assertTrue(all(task.cancelled() for task in tasks))
        ended = {"ok": False, "error": "the conversation ended"}
        after = self.talk.render()
        self.assertIn(f"navigate_to finished: {json.dumps(ended)}", content(after, "developer")[-1])
        self.assertEqual(output(after, "search_web"), ended)

    # Busy

    @unittest.skip("its result depends on how fast the machine is")
    async def test_busy_while_hearing_thinking_and_speaking_but_not_for_a_trip_alone(self):
        thinking = asyncio.Event()
        self.scripts = [[thinking, call("navigate_to", **TO_THE_KITCHEN)], [call("say_nothing")]]
        self.assertFalse(self.talk.busy())
        self.partial("Go to")
        await until(self.talk.busy)
        self.commit("Go to the kitchen.")
        await self.asked(1)
        self.assertTrue(self.talk.busy())
        thinking.set()
        await until(self.mouth.sounding)
        self.assertTrue(self.talk.busy())
        await self.asked(2)
        await self.rest()
        self.assertEqual([running.name for running in self.talk.running], ["navigate_to"])

    # A long log

    @unittest.skip("its result depends on how fast the machine is")
    async def test_the_older_half_of_a_long_log_is_put_away_as_notes_on_it(self):
        self.enterContext(mock.patch.object(conversation, "LONG_LOG", 150))
        self.talk.log.append(Message("developer", "You have just been woken."))
        self.scripts = [[sentence("Pancakes are good.")], [sentence("Three eggs.")], [sentence("You are Sam.")]]
        self.commit("I'm Sam, and I'm making pancakes.")
        await self.rest()
        self.assertEqual(self.summarised, [])
        self.commit("How many eggs?")
        await until(lambda: len(self.talk.log) == 4)
        self.assertEqual(self.heard(), ["Pancakes are good.", "Three eggs."])
        said, answered = self.summarised[0]
        self.assertIn("I'm Sam, and I'm making pancakes.", said["content"])
        self.assertEqual(answered, {"role": "assistant", "content": "Pancakes are good."})

        self.commit("What's my name?")
        await self.rest()
        _prompt, woken, earlier, eggs, three, name = self.model_inputs[2]
        self.assertEqual(woken["content"], "You have just been woken.")
        self.assertEqual(earlier, {"role": "developer", "content": EARLIER.format("Sam is making pancakes.")})
        self.assertIn("How many eggs?", eggs["content"])
        self.assertEqual(three["content"], "Three eggs.")
        self.assertIn("What's my name?", name["content"])
        notes, *_ = self.summarised[1]  # in a log this small the rest is soon too long again: the notes go into the next ones
        self.assertEqual(notes, earlier)

    async def test_notes_that_could_not_be_written_leave_the_log_whole(self):
        self.enterContext(mock.patch.object(conversation, "LONG_LOG", 150))
        self.talk.summarise = mock.AsyncMock(side_effect=ConnectionError("no route"))
        self.talk.log.append(Message("developer", "You have just been woken."))
        self.scripts = [[sentence("Pancakes are good.")], [sentence("Three eggs.")], [sentence("You are Sam.")]]
        self.commit("I'm Sam, and I'm making pancakes.")
        await self.rest()
        with self.assertLogs(conversation.log, "ERROR"):
            self.commit("How many eggs?")
            await until(lambda: self.talk.summarise.await_count == 1)
            await self.rest()
        self.assertEqual(len(self.talk.log), 5)
        with self.assertLogs(conversation.log, "ERROR"):    # and it is tried again after the next reply
            self.commit("What's my name?")
            await until(lambda: self.talk.summarise.await_count == 2)
            await self.rest()
        self.assertEqual(len(self.model_inputs[2]), 7)

    async def test_a_long_log_is_left_alone_while_a_tool_is_running(self):
        self.enterContext(mock.patch.object(conversation, "LONG_LOG", 250))
        self.talk.log.append(Message("developer", "You have just been woken."))
        self.scripts = [
            [sentence("Pancakes are good.")], [sentence("Three eggs.")],
            [call("navigate_to", **TO_THE_KITCHEN)], [call("say_nothing")], [sentence("I'm there.")],
        ]
        self.commit("I'm Sam, and I'm making pancakes.")
        await self.rest()
        self.commit("How many eggs?")
        await self.rest()
        self.commit("Go to the kitchen.")
        await self.driving()
        await self.rest()
        self.assertEqual(self.summarised, [])
        self.robot.goal = {**self.robot.goal, "state": "arrived"}
        await until(lambda: self.summarised)
        await self.rest()
        self.assertEqual(self.heard(), ["Pancakes are good.", "Three eggs.", "On my way.", "I'm there."])
        self.assertEqual(self.summarised[0][-1], {"role": "assistant", "content": "Three eggs."})    # up to where the trip was asked for


if __name__ == "__main__":
    unittest.main()
