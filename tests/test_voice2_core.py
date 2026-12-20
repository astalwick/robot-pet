"""The Voice2 core, run against fakes: no keys, no robot, no hardware.

The model, the loudspeaker and the two robot sockets are faked. The
conversation, the speaker and the wheels are the real ones.
"""

import asyncio
import json
import logging
import os
import sys
import tempfile
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(__file__))
sys.path.insert(0, os.path.join(ROOT, "src"))

from voice2 import words
from voice2.conversation import Conversation, Request
from voice2.speaker import Speaker
from voice2.wheels import Wheels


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
        self.sent = []      # every message, in the order it arrived
        self.goal = None
        self.nav_lock = False
        self.move_end = asyncio.get_running_loop().create_future()  # a move answers when this is set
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
        if message["tool"] in ("stop", "cancel"):
            if not self.move_end.done():
                self.move_end.set_result({"ok": False, "error": "stopped"})
            reply = {"ok": True}
        else:
            self.move_end = asyncio.get_running_loop().create_future()
            reply = await self.move_end
        writer.write((json.dumps(reply) + "\n").encode())
        writer.close()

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


class Voice2Test(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        logging.disable(logging.CRITICAL)
        self.addCleanup(logging.disable, logging.NOTSET)
        self.enterContext(mock.patch("voice2.conversation.SETTLE_SECS", 0.03))
        self.enterContext(mock.patch("voice2.wheels.TRIP_POLL_SECS", 0.01))
        self.enterContext(mock.patch("voice2.wheels.NAV_LOCK_POLL_SECS", 0.01))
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
        for server in self.robot.servers:
            server.close()

    async def think(self, request, model_input):
        self.told.append(model_input)
        for some_words, act in self.model.items():
            if some_words in model_input[-1]["content"]:
                await act(request)

    def hear(self, event, text):
        """The person says something. Each thing heard is one tick later than the last."""
        self.clock += 1
        self.events.put_nowait((event, text, self.clock))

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
        await self.until(lambda: self.robot.goal and self.audio.heard)
        self.hear("commit", "What's the weather in Longueuil?")
        self.hear("commit", "How far now?")
        await self.until(lambda: "About three metres." in self.audio.heard)

        # Answered while the search was still running and the trip still going, and knowing about both.
        self.assertEqual(self.robot.goal["state"], "navigating")
        self.assertEqual(
            self.told[-1],
            [
                {
                    "role": "system",
                    "content": "The conversation so far, oldest first:\n"
                    "Person: Go to the kitchen.\n"
                    "You: On my way.\n"
                    "Person: What's the weather in Longueuil?\n"
                    "Still under way: “Go to the kitchen.”, “What's the weather in Longueuil?”",
                },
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
            ["You: On my way.", "Person: What's the weather in Longueuil?", "Person: How far now?",
             "You: About three metres.", "You: Five degrees and snowing.", trip],
        )
        self.assertIsNone(self.wheels.working_for)


class StopTest(Voice2Test):
    async def test_stop_halts_the_wheels_and_nothing_more_is_said(self):
        self.model = {"kitchen": self.go_to_kitchen, "story": self.tell_story}
        self.audio.finish.clear()
        self.hear("commit", "Go to the kitchen.")
        self.hear("commit", "Tell me a story.")
        await self.until(lambda: self.robot.goal and self.audio.in_air)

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
                "Person: Tell me a story.",
                "You: On my way. [cut off]",
                "You (not said aloud): Once upon a time there was a robot.",
                "You (not said aloud): It lived in a kitchen.",
                "[stopped by the person, for “Go to the kitchen.”]",
                "Person: Stop moving!",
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
        self.assertIn("You (not said aloud): Five degrees and snowing.", self.conversation.record)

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

    async def test_a_lone_stop_waits_a_moment_then_halts(self):
        self.model = {"kitchen": self.go_to_kitchen}
        self.hear("commit", "Go to the kitchen.")
        await self.until(lambda: self.robot.goal)

        self.hear("partial", "Stop")
        await asyncio.sleep(0)
        self.assertNotIn("stop", self.robot.names())    # it may yet be "stop talking"
        await self.until(lambda: "stop" in self.robot.names())
        self.assertEqual(self.robot.goal["state"], "cancelled")

    async def test_a_lone_stop_cuts_the_robot_off_while_it_waits(self):
        self.model = {"story": self.tell_story}
        self.audio.finish.clear()
        self.hear("commit", "Tell me a story.")
        await self.until(lambda: self.audio.in_air)

        self.hear("partial", "Stop")
        await self.until(lambda: self.audio.in_air is None)
        self.assertEqual(self.wheels.stopped_at, 0.0)   # silent at once; the halt still waits a moment

    async def test_stop_stop_stop_halts_on_the_second_word_and_asks_the_model_nothing(self):
        self.model = {"kitchen": self.go_to_kitchen}
        self.hear("commit", "Go to the kitchen.")
        await self.until(lambda: self.robot.goal)

        self.hear("partial", "Stop")
        self.hear("partial", "Stop stop")
        await self.until(lambda: "stop" in self.robot.names())
        self.assertEqual(self.wheels.stopped_at, 3.0)   # no wait: "stop stop" cannot become "stop talking"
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

        self.hear("partial", "Stop")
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
        self.assertIn("Person: Don't tell me when you get there.", self.told[-1][0]["content"])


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
        self.assertEqual(self.robot.goal["state"], "navigating")
        self.assertIn("You: On my way. [cut off]", self.conversation.record)

    async def test_one_word_cuts_the_robot_off_and_the_model_hears_what_went_unsaid(self):
        self.model = {"story": self.tell_story}
        self.audio.finish.clear()
        self.hear("commit", "Tell me a story.")
        await self.until(lambda: self.audio.in_air)

        self.hear("partial", "Oh")
        await self.until(lambda: self.audio.in_air is None)
        self.hear("commit", "Oh.")
        await self.until(lambda: len(self.told) == 2)

        self.assertEqual(
            self.told[-1][0]["content"].splitlines()[2:4],
            ["You: Once upon a time there was a robot. [cut off]", "You (not said aloud): It lived in a kitchen."],
        )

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

        self.hear("partial", "Hmm")
        await self.until(lambda: self.audio.in_air is None)
        self.audio.finish.set()
        self.hear("commit", "Hmm.")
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
        self.hear("commit", "What time is it?")
        await self.until(lambda: self.audio.in_air and len(self.speaker.lines) == 2)

        self.hear("partial", "Wait")
        await self.a_moment()
        self.assertIsNone(self.speaker.playing)     # "Ten past four." waits for the person
        self.audio.finish.set()
        self.hear("commit", "Wait.")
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
        first.confirmed.set()
        second.confirmed.set()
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


class DraftTest(Voice2Test):
    async def test_a_draft_thinks_early_but_speaks_and_moves_only_once_confirmed(self):
        self.model = {"kitchen": self.go_to_kitchen}
        self.hear("partial", "Go to the kitchen")
        await self.until(lambda: self.told)
        await self.a_moment()
        self.assertEqual(self.audio.heard, [])
        self.assertEqual(self.robot.names(), [])
        self.assertIsNotNone(self.speaker.lines[0].synthesis)   # held, but ready to play the moment it is confirmed

        self.hear("commit", "Go to the kitchen.")
        await self.until(lambda: self.robot.goal and self.audio.heard)
        self.assertEqual(self.audio.heard, ["On my way."])
        self.assertEqual(len(self.told), 1)     # the draft became the request: the model was asked once

    async def test_a_draft_that_heard_wrong_is_dropped(self):
        self.model = {"kitchen": self.go_to_kitchen, "story": self.tell_story}
        self.hear("partial", "Go to the kitchen")
        await self.until(lambda: self.told)
        draft = self.conversation.draft

        self.hear("commit", "Go to the garden and tell me a story.")
        await self.until(lambda: len(self.audio.heard) == 2)
        await self.a_moment()

        self.assertTrue(draft.task.cancelled())
        self.assertEqual(self.robot.names(), [])
        self.assertEqual(self.audio.heard, ["Once upon a time there was a robot.", "It lived in a kitchen."])
        self.assertNotIn("On my way", "\n".join(self.conversation.record))     # a dropped draft leaves no trace

    async def test_a_draft_is_told_what_happened_while_it_waited_for_its_words(self):
        self.hear("partial", "How far now")
        await self.until(lambda: self.told)
        draft = self.conversation.draft
        self.events.put_nowait(("work_ended", Request(0.5, "Go to the kitchen."), "arrived", True))
        self.hear("commit", "How far now?")
        await self.until(lambda: draft.confirmed.is_set())

        self.assertEqual(
            self.conversation.catch_up(draft)[0]["content"].splitlines()[1:],
            ["[arrived, for “Go to the kitchen.”]", "Person: How far now?"],
        )

    async def test_a_settle_that_arrives_after_the_commit_starts_nothing(self):
        self.model = {"story": self.tell_story}
        self.hear("commit", "Tell me a story.")
        self.events.put_nowait(("settled", "Tell me a story.", 1.0))
        await self.a_moment()
        self.assertIsNone(self.conversation.draft)
        self.assertEqual(len(self.told), 1)

    async def test_lost_input_drops_the_draft_and_frees_the_speaker(self):
        self.model = {"kitchen": self.go_to_kitchen}
        self.hear("partial", "Go to the kitchen")
        await self.until(lambda: self.told)
        self.events.put_nowait(("lost_input",))
        await self.a_moment()
        self.assertIsNone(self.conversation.draft)
        self.assertFalse(self.speaker.person_speaking)
        self.assertEqual(self.robot.names(), [])

    async def test_with_drafts_off_nothing_starts_before_the_commit(self):
        self.enterContext(mock.patch("voice2.conversation.DRAFTS", False))
        self.model = {"kitchen": self.go_to_kitchen}
        self.hear("partial", "Go to the kitchen")
        await self.a_moment()
        self.assertEqual(self.told, [])


class WheelsTest(Voice2Test):
    async def test_a_newer_request_takes_the_wheels_from_a_move(self):
        self.model = {"forward": self.go_forward, "kitchen": self.go_to_kitchen}
        self.hear("commit", "Go forward.")
        await self.until(lambda: "move" in self.robot.names())
        self.hear("commit", "Go to the kitchen.")
        await self.until(lambda: self.robot.goal and len(self.audio.heard) == 1)
        await self.a_moment()

        self.assertEqual(self.robot.names(), ["cancel", "nav_cancel", "move", "cancel", "nav_cancel", "navigate_to"])
        self.assertEqual(self.reply, {"ok": False, "error": "stopped"})
        forward, kitchen = self.conversation.requests
        self.assertIn("[ended: the person asked for something else, for “Go forward.”]", self.conversation.record)
        self.assertEqual(self.audio.heard, ["On my way."])
        self.assertIs(self.wheels.working_for, kitchen)

    async def test_an_older_request_cannot_take_the_wheels_back(self):
        older, newer = Request(1.0, "older"), Request(2.0, "newer")
        older.confirmed.set()
        newer.confirmed.set()
        await self.wheels.take(newer, "navigate_to", place="kitchen")
        reply = await self.wheels.take(older, "move", direction="forward", distance_meters=1.0)
        self.assertEqual(reply, {"ok": False, "error": "replaced"})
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
        request.confirmed.set()
        self.robot.nav_lock = True
        trip = asyncio.create_task(self.wheels.take(request, "navigate_to", place="kitchen"))
        await self.a_moment()
        self.assertIsNone(self.robot.goal)
        self.robot.nav_lock = False
        self.assertTrue((await trip)["accepted"])

    async def test_a_missing_socket_is_an_answer_not_a_crash(self):
        request = Request(1.0, "forward")
        request.confirmed.set()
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
        for text in ("Be quiet.", "Stop talking!", "Shut up, Bloop.", "Tais-toi !", "Arrête de parler.", "Chut."):
            self.assertTrue(words.is_quiet(text), text)
        for text in ("It's quiet in here.", "Stop.", "Silence is golden."):
            self.assertFalse(words.is_quiet(text), text)

    def test_only_a_stop_that_begins_a_quiet_phrase_waits(self):
        self.assertTrue(words.may_become_quiet("Stop"))
        self.assertTrue(words.may_become_quiet("Arrête"))
        self.assertFalse(words.may_become_quiet("Stop moving"))
        self.assertFalse(words.may_become_quiet("Halt"))

    def test_a_draft_matches_only_the_same_words(self):
        self.assertTrue(words.same_words("go to the kitchen", "Go to the kitchen."))
        self.assertFalse(words.same_words("go to the kitchen", "Go to the kitchen now."))
        self.assertFalse(words.same_words("set it to 2", "Set it to -2."))


if __name__ == "__main__":
    unittest.main()
