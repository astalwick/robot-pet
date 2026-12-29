"""The Voice2 core, run against fakes: no keys, no robot, no hardware.

The model, the loudspeaker and the two robot sockets are faked. The
conversation, the speaker and the wheels are the real ones.
"""

import asyncio
import logging
import os
import sys
import tempfile
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(__file__))
sys.path.insert(0, os.path.join(ROOT, "src"))
sys.path.insert(0, os.path.join(ROOT, "tests"))

from voice2 import words
from voice2.conversation import HANDLED, Conversation, Request
from voice2.speaker import Speaker
from voice2.wheels import Wheels
from voice2_sim import FakeAudio, FakeRobot, synthesize


class Voice2Test(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        logging.disable(logging.CRITICAL)
        self.addCleanup(logging.disable, logging.NOTSET)
        self.enterContext(mock.patch("voice2.wheels.TRIP_POLL_SECS", 0.01))
        self.enterContext(mock.patch("voice2.wheels.NAV_LOCK_POLL_SECS", 0.01))
        self.enterContext(mock.patch("voice2.wheels.TRIP_START_POLL_SECS", 0.02))
        self.robot = FakeRobot()
        await self.robot.start(self.enterContext(tempfile.TemporaryDirectory()))
        self.audio = FakeAudio()
        self.events = asyncio.Queue()
        self.speaker = Speaker(self.audio, synthesize)
        self.wheels = Wheels(self.events, self.robot.motion_socket, self.robot.nav_socket)
        self.conversation = Conversation(self.events, self.speaker, self.wheels, self.think)
        self.model = {}     # what the fake model does: a few words of its input -> what it does with the request
        self.told = []      # every input the model was given
        self.clock = 0.0
        self.loop = asyncio.create_task(self.conversation.run())

    async def asyncTearDown(self):
        self.loop.cancel()
        self.robot.close()

    async def think(self, request, model_input):
        self.told.append(model_input)
        for some_words, act in self.model.items():
            if some_words in model_input[-1]["content"]:
                request.begun = True
                await act(request)

    def hear(self, event, text, loud=True):
        """The person says something. Each thing heard is one tick later than the last."""
        self.clock += 1
        self.events.put_nowait((event, text, self.clock, loud))

    async def until(self, condition):
        async with asyncio.timeout(2):
            while not condition():
                await asyncio.sleep(0.005)

    async def a_moment(self):
        """Long enough for anything that was going to happen to have happened."""
        await asyncio.sleep(0.15)

    def next_call(self, request):
        """What the chain does before each model call after a request's first: catch up on the conversation."""
        self.told.append(self.conversation.catch_up(request))

    # The fake model's side of a few requests.

    async def go_to_kitchen(self, request):
        self.speaker.say(request, "On my way.")
        await self.wheels.take(request, "navigate_to", place="kitchen")

    async def go_forward(self, request):
        self.reply = await self.wheels.take(request, "move", direction="forward", distance_meters=1.0)
        self.next_call(request)
        if self.reply["ok"]:
            self.speaker.say(request, "Done.")

    async def tell_story(self, request):
        self.speaker.say(request, "Once upon a time there was a robot.")
        self.speaker.say(request, "It lived in a kitchen.")

    async def time_now(self, request):
        self.speaker.say(request, "Ten past four.")


class WalkthroughTest(Voice2Test):
    async def test_kitchen_weather_how_far_arrival(self):
        """The walkthrough in the architecture: a request may wait, the conversation never does."""
        search_done = asyncio.Event()

        async def weather(request):
            await search_done.wait()
            self.next_call(request)
            self.speaker.say(request, "Five degrees and snowing.")

        async def how_far(request):
            self.speaker.say(request, "About three metres.")

        async def arrived(request):
            self.speaker.say(request, "I'm in the kitchen.")

        self.model = {"Go to the kitchen.": self.go_to_kitchen, "weather": weather, "How far": how_far, "Your work ended": arrived}

        self.hear("commit", "Go to the kitchen.")
        await self.until(lambda: self.audio.heard and self.conversation.requests[0].task.done())
        self.hear("commit", "What's the weather in Longueuil?")
        await self.until(lambda: len(self.told) == 2)
        self.hear("commit", "How far now?")
        await self.until(lambda: "About three metres." in self.audio.heard)

        # Answered while the search was still running and the trip still going, and knowing about both.
        self.assertEqual(self.robot.goal["state"], "navigating")
        self.assertEqual(
            self.told[-1],
            [
                {"role": "user", "content": "Go to the kitchen."},
                {"role": "assistant", "content": "On my way.", "phase": "final_answer"},
                {"role": "system", "content": "The person asked: “What's the weather in Longueuil?” Another request is doing that right now. Don't start it again."},
                {"role": "user", "content": "How far now?"},
            ],
        )

        search_done.set()
        await self.until(lambda: "Five degrees and snowing." in self.audio.heard)
        self.robot.goal = {"target": "kitchen", "state": "arrived"}
        await self.until(lambda: "I'm in the kitchen." in self.audio.heard)

        self.assertEqual(self.audio.heard, ["On my way.", "About three metres.", "Five degrees and snowing.", "I'm in the kitchen."])
        trip = '[trip {"target": "kitchen", "state": "arrived"}, for “Go to the kitchen.”]'
        self.assertEqual(
            self.conversation.record,
            [
                "Person: Go to the kitchen.",
                "You: On my way.",
                "Person: What's the weather in Longueuil?",
                "Person: How far now?",
                "You: About three metres.",
                "You: Five degrees and snowing.",
                trip,
                "You: I'm in the kitchen.",
            ],
        )
        # The arrival went back to the kitchen request, told everything it missed, in the order it happened.
        self.assertEqual(
            self.told[-1][0]["content"].splitlines()[1:],
            ["You: On my way.", HANDLED.format("What's the weather in Longueuil?"), HANDLED.format("How far now?"),
             "You: About three metres.", "You: Five degrees and snowing.", trip],
        )
        self.assertIsNone(self.wheels.working_for)

    async def test_sentences_said_back_to_back_are_given_back_as_one_message(self):
        """As a message each, the model took several messages a reply for its own habit and wrote its answer twice."""
        self.model = {"story": self.tell_story, "time": self.time_now}
        self.hear("commit", "Tell me a story.")
        await self.until(lambda: "You: It lived in a kitchen." in self.conversation.record)
        self.hear("commit", "What time is it?")
        await self.until(lambda: "Ten past four." in self.audio.heard)

        self.assertEqual(
            self.told[-1],
            [
                {"role": "user", "content": "Tell me a story."},
                {"role": "assistant", "content": "Once upon a time there was a robot. It lived in a kitchen.", "phase": "final_answer"},
                {"role": "user", "content": "What time is it?"},
            ],
        )


class StopTest(Voice2Test):
    async def test_stop_halts_the_wheels_and_nothing_more_is_said(self):
        self.model = {"kitchen": self.go_to_kitchen, "story": self.tell_story}
        self.audio.finish.clear()
        self.hear("commit", "Go to the kitchen.")
        await self.until(lambda: self.told)
        self.hear("commit", "A story.")     # too few words to cut "On my way." off
        await self.until(lambda: self.wheels.working_for and self.audio.in_air)

        self.hear("partial", "Stop moving!")
        await self.until(lambda: {"stop", "nav_stop"} <= set(self.robot.names()))

        self.assertEqual(self.wheels.stopped_at, 3.0)
        stops = [message for message in self.robot.sent if message.get("tool") == "stop" or message.get("cmd") == "nav_stop"]
        self.assertEqual([stop["heard_at"] for stop in stops], [3.0, 3.0])
        self.hear("commit", "Stop moving!")
        self.audio.finish.set()
        await self.a_moment()
        self.assertEqual(self.audio.heard, [])
        self.assertEqual(self.speaker.lines, [])
        self.assertEqual(
            self.conversation.record,
            [
                "Person: Go to the kitchen.",
                "Person: A story.",
                "You: On my way. [cut off]",
                "[stopped by the person, for “Go to the kitchen.”]",
                "Person: Stop moving!",
                "[you stopped]",
            ],
        )
        self.assertEqual(len(self.told), 2)     # the stopped trip went back to no chain

    async def test_a_request_heard_before_the_stop_stays_silent(self):
        search_done = asyncio.Event()

        async def weather(request):
            await search_done.wait()
            self.next_call(request)
            self.speaker.say(request, "Five degrees and snowing.")

        self.model = {"weather": weather, "time": self.time_now}
        self.hear("commit", "What's the weather?")
        self.hear("commit", "Stop.")
        await self.until(lambda: "stop" in self.robot.names())
        search_done.set()
        self.hear("commit", "What time is it?")
        await self.until(lambda: self.audio.heard)
        await self.a_moment()

        self.assertEqual(self.audio.heard, ["Ten past four."])
        self.assertEqual(self.conversation.record, ["Person: What's the weather?", "Person: Stop.", "[you stopped]",
                                                    "Person: What time is it?", "You: Ten past four."])

    async def test_a_request_heard_before_the_stop_cannot_move_the_wheels(self):
        slow_model = asyncio.Event()

        async def go_forward_late(request):
            await slow_model.wait()
            await self.go_forward(request)

        self.model = {"forward": go_forward_late}
        self.hear("commit", "Go forward.")
        self.hear("commit", "Stop.")
        await self.until(lambda: "stop" in self.robot.names())
        slow_model.set()
        await self.until(lambda: self.conversation.requests[0].task.done())

        self.assertEqual(self.reply, {"ok": False, "error": "stopped"})
        self.assertNotIn("move", self.robot.names())
        self.assertEqual(self.audio.heard, [])

    async def test_a_lone_stop_halts_at_once_whatever_the_commit_says(self):
        self.model = {"kitchen": self.go_to_kitchen}
        self.hear("commit", "Go to the kitchen.")
        await self.until(lambda: self.robot.goal)

        self.hear("partial", "Stop.")
        self.hear("commit", "Sure. The kitchen is just down the hallway.")   # the robot's own voice, as Scribe really sent it
        await self.until(lambda: "stop" in self.robot.names())
        self.assertEqual(self.wheels.stopped_at, 2.0)
        self.assertEqual(self.robot.goal["state"], "cancelled")

    async def test_stop_stop_stop_halts_on_the_first_word_and_asks_the_model_nothing(self):
        self.model = {"kitchen": self.go_to_kitchen}
        self.hear("commit", "Go to the kitchen.")
        await self.until(lambda: self.robot.goal)

        self.hear("partial", "Stop")
        self.hear("partial", "Stop stop")
        await self.until(lambda: "stop" in self.robot.names())
        self.hear("commit", "Stop stop stop.")
        await self.a_moment()

        self.assertEqual(self.robot.goal["state"], "cancelled")
        self.assertEqual(len(self.told), 1)     # only the kitchen request ever reached the model
        self.assertEqual(self.audio.heard, ["On my way."])

    async def test_stop_talking_ends_speech_and_the_trip_carries_on(self):
        self.model = {"kitchen": self.go_to_kitchen}
        self.audio.finish.clear()
        self.hear("commit", "Go to the kitchen.")
        await self.until(lambda: self.robot.goal and self.audio.in_air)

        self.hear("partial", "Stop talking")
        self.hear("commit", "Stop talking.")
        await self.a_moment()

        self.assertIsNone(self.audio.in_air)
        self.assertNotIn("stop", self.robot.names())
        self.assertEqual(self.robot.goal["state"], "navigating")
        self.assertIs(self.wheels.working_for, self.conversation.requests[0])

    async def test_be_quiet_lasts_until_the_model_has_heard_it(self):
        async def kitchen_with_chatter(request):
            await self.go_to_kitchen(request)
            self.next_call(request)
            self.speaker.say(request, "It should take a minute.")

        async def arrived(request):
            self.speaker.say(request, "I'm in the kitchen.")

        self.model = {"Go to the kitchen.": kitchen_with_chatter, "Your work ended": arrived}
        self.audio.finish.clear()
        self.hear("commit", "Go to the kitchen.")
        await self.until(lambda: self.speaker.lines)    # the chatter came after the trip started: a later piece

        self.hear("commit", "Be quiet.")
        self.audio.finish.set()
        await self.a_moment()
        self.assertEqual(self.audio.heard, [])

        self.robot.goal = {"target": "kitchen", "state": "arrived"}
        await self.until(lambda: self.audio.heard)
        self.assertEqual(self.audio.heard, ["I'm in the kitchen."])
        self.assertIn("Person: Be quiet.", self.told[-1][0]["content"])  # the model knew, and chose to speak

    async def test_news_waits_until_the_person_has_finished_speaking(self):
        async def arrived(request):
            self.speaker.say(request, "I'm in the kitchen.")

        self.model = {"Go to the kitchen.": self.go_to_kitchen, "Your work ended": arrived}
        self.hear("commit", "Go to the kitchen.")
        await self.until(lambda: self.robot.goal and self.audio.heard)

        self.hear("partial", "Don't tell me when you get")
        self.robot.goal = {"target": "kitchen", "state": "arrived"}
        await self.until(lambda: self.wheels.working_for is None)
        await self.a_moment()
        self.assertFalse(any("Your work ended" in str(model_input) for model_input in self.told))

        self.hear("commit", "Don't tell me when you get there.")
        await self.until(lambda: "Your work ended" in str(self.told[-1]))
        self.assertIn(HANDLED.format("Don't tell me when you get there."), self.told[-1][0]["content"])


class SpeakerTest(Voice2Test):
    async def test_talking_over_ends_what_it_was_saying_not_what_it_was_doing(self):
        self.model = {"kitchen": self.go_to_kitchen, "time": self.time_now}
        self.audio.finish.clear()
        self.hear("commit", "Go to the kitchen.")
        await self.until(lambda: self.robot.goal and self.audio.in_air)

        self.hear("partial", "What time is")
        await self.until(lambda: self.audio.in_air is None)
        self.audio.finish.set()
        self.hear("commit", "What time is it?")
        await self.until(lambda: self.audio.heard)

        self.assertEqual(self.audio.heard, ["Ten past four."])
        await self.until(lambda: self.robot.goal["state"] == "navigating")
        self.assertIn("You: On my way. [cut off]", self.conversation.record)

    async def test_three_words_cut_the_robot_off_and_the_model_hears_only_what_was_cut(self):
        self.model = {"story": self.tell_story}
        self.audio.finish.clear()
        self.hear("commit", "Tell me a story.")
        await self.until(lambda: self.audio.in_air)

        self.hear("partial", "Oh really now")
        await self.until(lambda: self.audio.in_air is None)
        self.hear("commit", "Oh really now?")
        await self.until(lambda: len(self.told) == 2)

        self.assertEqual(
            [message["content"] for message in self.told[-1]],
            ["Tell me a story.", "You: Once upon a time there was a robot. [cut off]", "Oh really now?"],
        )

    async def test_the_sentence_being_said_is_given_and_the_one_waiting_is_not(self):
        """A reply is written from what the person has heard. A sentence nobody has heard yet is no part of that."""
        self.model = {"story": self.tell_story, "Why": self.time_now}
        self.audio.finish.clear()       # the first sentence stays in the air
        self.hear("commit", "Tell me a story.")
        await self.until(lambda: self.audio.in_air)
        self.hear("commit", "Why?")
        await self.until(lambda: len(self.told) == 2)

        self.assertEqual(
            self.told[-1],
            [
                {"role": "user", "content": "Tell me a story."},
                {"role": "assistant", "content": "Once upon a time there was a robot.", "phase": "final_answer"},
                {"role": "user", "content": "Why?"},
            ],
        )

    async def test_two_words_change_nothing_until_a_third_follows(self):
        self.model = {"story": self.tell_story}
        self.audio.finish.clear()
        self.hear("commit", "Tell me a story.")
        await self.until(lambda: self.audio.in_air)

        self.hear("partial", "Actually, wait")
        await self.a_moment()
        self.assertTrue(self.audio.in_air)
        self.assertFalse(self.speaker.person_speaking)  # so the next line isn't held up either
        self.hear("partial", "Actually, wait a")
        await self.until(lambda: self.audio.in_air is None)

    async def test_quiet_words_change_nothing_and_are_not_answered(self):
        """Most likely the robot's own voice coming back through the mic."""
        self.model = {"story": self.tell_story}
        self.audio.finish.clear()
        self.hear("commit", "Tell me a story.")
        await self.until(lambda: self.audio.in_air)

        self.hear("partial", "Once upon a time", loud=False)
        self.hear("commit", "Once upon a time there was a robot.", loud=False)
        await self.a_moment()
        self.assertTrue(self.audio.in_air)
        self.assertEqual(len(self.told), 1)

    async def test_a_quiet_stop_still_cuts_the_robot_off(self):
        self.model = {"story": self.tell_story}
        self.audio.finish.clear()
        self.hear("commit", "Tell me a story.")
        await self.until(lambda: self.audio.in_air)

        self.hear("partial", "Stop", loud=False)
        await self.until(lambda: self.audio.in_air is None)

    async def test_wait_quiets_the_robot_and_leaves_the_wheels_alone(self):
        self.model = {"story": self.tell_story}
        self.audio.finish.clear()
        self.hear("commit", "Tell me a story.")
        await self.until(lambda: self.audio.in_air)

        self.hear("partial", "Wait")
        await self.until(lambda: self.audio.in_air is None)
        self.hear("commit", "Wait.")
        await self.a_moment()
        self.assertEqual(self.speaker.lines, [])
        self.assertEqual(len(self.told), 1)     # nothing for the model to answer
        self.assertEqual(self.wheels.stopped_at, 0)

    async def test_a_result_queued_behind_an_interrupted_line_is_still_said(self):
        async def look_it_up(request):
            self.speaker.say(request, "Let me check.")
            await asyncio.sleep(0)  # a quick local tool
            self.next_call(request)
            self.speaker.say(request, "Three metres.")

        self.model = {"far": look_it_up}
        self.audio.finish.clear()
        self.hear("commit", "How far is the door?")
        await self.until(lambda: self.audio.in_air and self.speaker.lines)

        self.hear("partial", "Hang on a")
        await self.until(lambda: self.audio.in_air is None)
        self.audio.finish.set()
        self.hear("commit", "Hang on a second.")
        await self.until(lambda: self.audio.heard)

        self.assertEqual(self.audio.heard, ["Three metres."])
        self.assertIn("You: Let me check. [cut off]", self.conversation.record)

    async def test_a_line_that_has_not_made_a_sound_waits_for_the_person(self):
        voice_ready = asyncio.Event()

        async def slow_voice(text):
            await voice_ready.wait()
            yield text.encode()

        async def battery(request):
            self.speaker.say(request, "Eighty percent.")

        self.speaker.synthesize = slow_voice
        self.model = {"battery": battery, "time": self.time_now}
        self.hear("commit", "How much battery?")
        await self.until(lambda: self.speaker.playing)

        self.hear("partial", "And the time")
        await self.a_moment()
        voice_ready.set()
        await self.a_moment()
        self.assertEqual(self.audio.heard, [])      # held while the person speaks, not thrown away
        self.hear("commit", "And the time?")
        await self.until(lambda: len(self.audio.heard) == 2)

        self.assertEqual(self.audio.heard, ["Eighty percent.", "Ten past four."])
        self.assertNotIn("You: Eighty percent. [cut off]", self.conversation.record)

    async def test_a_waiting_line_does_not_start_while_the_person_is_speaking(self):
        self.model = {"story": self.tell_story, "time": self.time_now}
        self.audio.finish.clear()
        self.hear("commit", "Tell me a story.")
        await self.until(lambda: self.told)
        self.hear("commit", "The time?")    # too few words to cut the story off
        await self.until(lambda: self.audio.in_air and len(self.speaker.lines) == 2)

        self.hear("partial", "Hang on a")
        await self.a_moment()
        self.assertIsNone(self.speaker.playing)     # "Ten past four." waits for the person
        self.audio.finish.set()
        self.hear("commit", "Hang on a second.")
        await self.until(lambda: self.audio.heard)
        self.assertEqual(self.audio.heard, ["Ten past four."])

    async def test_words_that_arrive_only_as_a_commit_still_cut_the_robot_off(self):
        self.model = {"story": self.tell_story}
        self.audio.finish.clear()
        self.hear("commit", "Tell me a story.")
        await self.until(lambda: self.audio.in_air)

        self.hear("commit", "What time is it?")
        await self.until(lambda: self.audio.in_air is None)
        self.assertIn("You: Once upon a time there was a robot. [cut off]", self.conversation.record)

    async def test_the_person_saying_the_robots_words_is_still_the_person(self):
        async def which_room(request):
            self.speaker.say(request, "Which room, the kitchen or the garden?")

        self.model = {"Take me": which_room}
        self.audio.finish.clear()
        self.hear("commit", "Take me somewhere.")
        await self.until(lambda: self.audio.in_air)

        self.hear("partial", "Kitchen")
        self.hear("commit", "Kitchen.")
        await self.until(lambda: len(self.told) == 2)
        self.assertEqual(self.told[-1][-1], {"role": "user", "content": "Kitchen."})
        self.assertEqual(len(self.conversation.requests), 2)

    async def test_lines_play_in_the_order_they_became_ready_and_wait_for_the_person(self):
        first, second = Request(1.0, "first"), Request(2.0, "second")
        self.speaker.person_speaking = True
        self.speaker.say(second, "Second asked, first ready.")
        self.speaker.say(first, "First asked, second ready.")
        await self.a_moment()
        self.assertEqual(self.audio.heard, [])

        self.speaker.person_speaking = False
        self.speaker.play_next()
        await self.until(lambda: len(self.audio.heard) == 2)
        self.assertEqual(self.audio.heard, ["Second asked, first ready.", "First asked, second ready."])

    async def test_the_next_line_is_synthesized_while_one_plays(self):
        self.model = {"story": self.tell_story}
        self.audio.finish.clear()
        self.hear("commit", "Tell me a story.")
        await self.until(lambda: self.audio.in_air and self.speaker.lines)
        self.assertIsNotNone(self.speaker.lines[0].synthesis)

    async def test_a_line_that_cannot_be_spoken_does_not_block_the_next(self):
        async def broken_then_fine(text):
            if "robot" in text:
                raise OSError("no voice")
            yield text.encode()

        self.speaker.synthesize = broken_then_fine
        self.model = {"story": self.tell_story}
        self.hear("commit", "Tell me a story.")
        await self.until(lambda: self.audio.heard)
        self.assertEqual(self.audio.heard, ["It lived in a kitchen."])
        self.assertEqual(
            self.conversation.record,
            ["Person: Tell me a story.", "You (speech failed): Once upon a time there was a robot.", "You: It lived in a kitchen."],
        )


class WheelsTest(Voice2Test):
    async def test_a_newer_request_takes_the_wheels_from_a_move(self):
        self.model = {"forward": self.go_forward, "kitchen": self.go_to_kitchen}
        self.hear("commit", "Go forward.")
        await self.until(lambda: "move" in self.robot.names())
        self.hear("commit", "Go to the kitchen.")
        await self.until(lambda: self.robot.goal and len(self.audio.heard) == 1)
        await self.a_moment()

        self.assertEqual(self.robot.names(), ["cancel", "nav_cancel", "move", "cancel", "nav_cancel", "navigate_to"])
        self.assertEqual(self.reply, {"ok": False, "error": "cancelled"})
        forward, kitchen = self.conversation.requests
        self.assertIn("[ended: the person asked for something else, for “Go forward.”]", self.conversation.record)
        self.assertEqual(self.audio.heard, ["On my way."])
        self.assertIs(self.wheels.working_for, kitchen)

    async def test_an_older_request_cannot_take_the_wheels_back(self):
        older, newer = Request(1.0, "older"), Request(2.0, "newer")
        await self.wheels.take(newer, "navigate_to", place="kitchen")
        reply = await self.wheels.take(older, "move", direction="forward", distance_meters=1.0)
        self.assertEqual(reply["error"], "replaced")
        self.assertEqual(self.robot.goal["state"], "navigating")

    async def test_a_move_that_ends_by_itself_answers_its_own_chain(self):
        self.model = {"forward": self.go_forward}
        self.hear("commit", "Go forward.")
        await self.until(lambda: "move" in self.robot.names())
        self.assertIs(self.wheels.working_for, self.conversation.requests[0])
        self.robot.move_end.set_result({"ok": True, "result": "moved"})
        await self.until(lambda: self.audio.heard)
        self.assertEqual(self.reply, {"ok": True, "result": "moved"})
        self.assertEqual(self.robot.sent[2], {"tool": "move", "heard_at": 1.0, "direction": "forward", "distance_meters": 1.0})
        self.assertIsNone(self.wheels.working_for)

    async def test_a_trip_waits_for_the_nav_lock(self):
        request = Request(1.0, "kitchen")
        self.robot.nav_lock = True
        trip = asyncio.create_task(self.wheels.take(request, "navigate_to", place="kitchen"))
        await self.a_moment()
        self.assertIsNone(self.robot.goal)
        self.robot.nav_lock = False
        self.assertTrue((await trip)["accepted"])

    async def test_a_missing_socket_is_an_answer_not_a_crash(self):
        request = Request(1.0, "forward")
        wheels = Wheels(self.events, "/nowhere/motion.sock", "/nowhere/nav.sock")
        reply = await wheels.take(request, "move", direction="forward", distance_meters=1.0)
        self.assertEqual(reply, {"ok": False, "error": "no_reply"})


class WordsTest(unittest.TestCase):
    def test_stop_phrases_in_english_and_french(self):
        for text in ("Stop.", "STOP!", "Bloop, stop!", "Okay stop now", "Stop moving.", "Arrête !", "Arrête-toi.", "Ne bouge plus.",
                     "Stop stop stop.", "Stop, stop!", "Arrête, arrête !"):
            self.assertTrue(words.is_stop(text), text)
        for text in ("Can you stop by the kitchen?", "Don't stop.", "Stop talking.", "Go to the bus stop."):
            self.assertFalse(words.is_stop(text), text)

    def test_quiet_phrases_in_english_and_french(self):
        for text in ("Be quiet.", "Stop talking!", "Shut up, Bloop.", "Wait.", "Tais-toi !", "Arrête de parler.", "Chut."):
            self.assertTrue(words.is_quiet(text), text)
        for text in ("It's quiet in here.", "Stop.", "Wait for me in the kitchen.", "Silence is golden."):
            self.assertFalse(words.is_quiet(text), text)


if __name__ == "__main__":
    unittest.main()
