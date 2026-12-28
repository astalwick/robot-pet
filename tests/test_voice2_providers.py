"""Voice2 with its providers: the real Scribe, Flash and chain code against fake websockets and a fake model.

No keys, no robot, no hardware. The conversation, speaker and wheels are the
real ones. So are the ReSpeaker playback buffer and output callback, driven one
device block at a time.
"""

import asyncio
import functools
import json
import math
import os
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(__file__))
sys.path.insert(0, os.path.join(ROOT, "src"))
sys.path.insert(0, os.path.join(ROOT, "tests"))

import numpy

from drivers.respeaker import ReSpeakerAudio
from test_voice2_core import Voice2Test
from voice.doa import DoATracker
from voice2 import chain, flash, scribe, tools
from voice2.conversation import CATCH_UP, HANDLED, Request
from voice2.speaker import Speaker
from voice2.usage import UsageTotals
from voice2_sim import (
    ENDS, FIXTURES, FakeFlash, FakeModel, FakeScribe, FakeSoundDevice, called, captured, mic, said, searched, to_place, tone,
)

SECOND = 32000  # bytes of 16 kHz mono PCM


class SpeechInTest(unittest.IsolatedAsyncioTestCase):
    """Mic frames through the real gate, pre-roll, tail and upload, to a fake Scribe."""

    async def listen(self, audio, *sockets, pace=0.0, wake_audio=()):
        self.events = asyncio.Queue()
        connect = mock.AsyncMock(side_effect=list(sockets))
        with mock.patch("websockets.connect", connect):
            await scribe.listen(mic(audio, pace), self.events, "key", 0.7, wake_audio=wake_audio)
        events = drain(self.events)
        self.loud = [event[3] for event in events if event[0] in ("partial", "commit")]
        return [event[:2] for event in events]

    async def test_the_first_words_arrive_with_the_pre_roll_and_a_silent_tail(self):
        audio = tone(0, 1.0) + tone(1000, 0.5) + tone(0, 3.0)
        socket = FakeScribe()
        await self.listen(audio, socket)

        speech_and_hold = audio[int(0.5 * SECOND):int(2.4 * SECOND)]
        self.assertEqual(bytes(socket.uploaded[:len(speech_and_hold)]), speech_and_hold)
        tail = socket.uploaded[len(speech_and_hold):]
        self.assertFalse(any(tail))
        self.assertAlmostEqual(len(tail) / SECOND, scribe.TAIL_SECS + 0.1, delta=0.11)

    async def test_audio_heard_while_the_connection_opens_is_sent_not_dropped(self):
        """Even if it opens long after the person has finished talking."""
        for opens_after in (1.8, 3.5):
            with self.subTest(opens_after=opens_after):
                await self.hear_through_a_slow_connection(opens_after)

    async def hear_through_a_slow_connection(self, opens_after):
        audio = tone(0, 1.0) + tone(1000, 0.5) + tone(0, 5.0)
        socket = FakeScribe()
        opened = asyncio.Event()

        async def slow_connect(*args, **kwargs):
            await opened.wait()
            return socket

        async def open_after_the_speech():
            while len(seen) < opens_after * 10:
                await asyncio.sleep(0)
            opened.set()

        seen = []

        async def frames():
            async for frame in mic(audio):
                seen.append(frame)
                yield frame

        events = asyncio.Queue()
        opener = asyncio.create_task(open_after_the_speech())
        with mock.patch("websockets.connect", slow_connect):
            await scribe.listen(frames(), events, "key", 0.7)
        await opener
        speech_and_hold = audio[int(0.5 * SECOND):int(2.4 * SECOND)]
        self.assertEqual(bytes(socket.uploaded[:len(speech_and_hold)]), speech_and_hold)
        self.assertGreaterEqual(len(socket.uploaded) - len(speech_and_hold), scribe.TAIL_SECS * SECOND)     # so Scribe commits

    async def test_what_scribe_hears_becomes_partials_and_a_commit_never_empty(self):
        socket = FakeScribe([
            (0.3, "committed_transcript", ""),
            (0.4, "partial_transcript", " "),
            (0.6, "partial_transcript", "What's"),
            (0.8, "partial_transcript", "What's the time"),
            (1.2, "committed_transcript", "What's the time?"),
        ])
        events = await self.listen(tone(0, 0.5) + tone(1000, 1.0) + tone(0, 3.0), socket)
        self.assertEqual(events, [("partial", "What's"), ("partial", "What's the time"), ("commit", "What's the time?")])

    async def test_words_are_loud_only_when_the_sound_was(self):
        """A quiet sound is transcribed all the same, and so is a loud one too short to be a person talking."""
        for level, seconds, loud in ((1000, 0.5, True), (120, 0.5, False), (1000, 0.2, False)):
            with self.subTest(level=level, seconds=seconds):
                socket = FakeScribe([(1.0, "partial_transcript", "What"), (1.5, "committed_transcript", "What time?")])
                await self.listen(tone(0, 0.5) + tone(level, seconds) + tone(0, 3.0), socket)
                self.assertEqual(self.loud, [loud, loud])

    async def test_a_dropped_upload_never_hears_the_transcript(self):
        """The transcript is scripted, but only audio that was uploaded can be heard."""
        socket = FakeScribe([(5.0, "committed_transcript", "Never heard.")])
        events = await self.listen(tone(0, 0.5) + tone(1000, 1.0) + tone(0, 3.0), socket)
        self.assertEqual(events, [])

    async def test_an_empty_commit_after_partials_is_lost_input(self):
        socket = FakeScribe([(0.6, "partial_transcript", "What"), (1.5, "committed_transcript", "")])
        events = await self.listen(tone(0, 0.5) + tone(1000, 1.0) + tone(0, 3.0), socket)
        self.assertEqual(events, [("partial", "What"), ("lost_input",)])

    async def test_a_connection_that_drops_mid_words_is_lost_input_and_the_next_one_hears(self):
        first = FakeScribe([(0.6, "partial_transcript", "What")], drop_at=0.8)
        second = FakeScribe([(1.0, "committed_transcript", "Turn left.")])
        audio = tone(0, 0.5) + tone(1000, 1.0) + tone(0, 2.0) + tone(1000, 1.0) + tone(0, 3.0)
        events = await self.listen(audio, first, second)
        self.assertEqual(events, [("partial", "What"), ("lost_input",), ("commit", "Turn left.")])

    async def test_frames_a_failed_upload_could_not_send_go_to_the_next_connection(self):
        broken = FakeScribe()
        broken.closed = True
        working = FakeScribe([(1.4, "committed_transcript", "Turn left.")])
        audio = tone(0, 1.0) + tone(1000, 0.5) + tone(0, 3.0)
        events = await self.listen(audio, broken, working)
        speech_and_hold = audio[int(0.5 * SECOND):int(2.4 * SECOND)]
        self.assertEqual(bytes(working.uploaded[:len(speech_and_hold)]), speech_and_hold)
        self.assertEqual(events, [("commit", "Turn left.")])

    async def test_words_scribe_does_not_commit_by_itself_are_asked_for_after_the_silence(self):
        socket = FakeScribe([(0.5, "partial_transcript", "Turn around.")], commits_when_asked=True)
        events = await self.listen(tone(1000, 1) + tone(0, 4), socket)
        self.assertEqual([event[:2] for event in events], [("partial", "Turn around."), ("commit", "Turn around.")])

    async def test_words_scribe_never_commits_are_lost_input_and_a_new_connection_hears(self):
        socket = FakeScribe([(0.6, "partial_transcript", "What")])
        fresh = FakeScribe([(1.0, "committed_transcript", "Turn left.")])
        audio = tone(0, 0.5) + tone(1000, 1.0) + tone(0, 2.0) + tone(1000, 1.0) + tone(0, 3.0)
        with mock.patch("voice2.scribe.LOST_INPUT_SECS", 0.05):
            events = await self.listen(audio, socket, fresh, pace=0.01)
        self.assertEqual(events, [("partial", "What"), ("lost_input",), ("commit", "Turn left.")])

    async def test_words_said_straight_through_the_wake_word_are_sent_first(self):
        wake = tone(300, 0.3)
        socket = FakeScribe()
        await self.listen(tone(1000, 0.5) + tone(0, 3.0), socket, wake_audio=[wake])
        self.assertEqual(bytes(socket.uploaded[:len(wake)]), wake)
        self.assertEqual(bytes(socket.uploaded[len(wake):len(wake) + SECOND // 2]), tone(1000, 0.5))


def drain(queue):
    events = []
    while not queue.empty():
        events.append(queue.get_nowait())
    return events


class FlashTest(unittest.IsolatedAsyncioTestCase):
    async def synthesize(self, socket, text):
        with mock.patch("websockets.connect", lambda *args, **kwargs: socket):
            return [pcm async for pcm in flash.synthesize(text, "key", "voice", self.usage)]

    async def asyncSetUp(self):
        self.usage = UsageTotals()

    async def test_the_whole_line_and_a_flush_go_out_and_its_audio_comes_back(self):
        socket = FakeFlash({"Hello there.": 1234})
        chunks = await self.synthesize(socket, "Hello there.")
        self.assertEqual(socket.sent[0]["xi_api_key"], "key")
        self.assertEqual([message["text"] for message in socket.sent[1:]], ["Hello there. ", ""])
        self.assertEqual(b"".join(chunks), numpy.full(2000, 1234, dtype=numpy.int16).tobytes())
        self.assertEqual(self.usage.tts_characters, len("Hello there."))

    async def test_a_line_that_ends_with_no_audio_raises(self):
        with self.assertRaises(RuntimeError):
            await self.synthesize(FakeFlash({"Hello.": 1}, audio=False), "Hello.")

    async def test_a_line_that_stalls_raises(self):
        socket = FakeFlash({"Hello.": 1})
        socket.send = mock.AsyncMock()  # Flash takes the text and says nothing
        with mock.patch("voice2.flash.STALL_SECS", 0.05), self.assertRaises(TimeoutError):
            await self.synthesize(socket, "Hello.")


class SpeechOutTest(unittest.IsolatedAsyncioTestCase):
    """The real speaker, Flash code and ReSpeaker buffer, with a loudspeaker that plays one block at a time."""

    LEVELS = {"One.": 1000, "Two.": 2000, "Three.": 3000, "A long line.": 4000, "Next.": 5000}

    async def asyncSetUp(self, samples=2000, output_gain=1.0):
        self.device = FakeSoundDevice()
        self.enterContext(mock.patch.dict(sys.modules, {"sounddevice": self.device}))
        self.enterContext(mock.patch("websockets.connect", lambda *args, **kwargs: FakeFlash(self.LEVELS, samples)))
        self.audio = ReSpeakerAudio("in", "out", output_gain=output_gain)
        await self.audio.start_io(asyncio.Event())
        self.speaker = Speaker(self.audio, functools.partial(flash.synthesize, api_key="key", voice_id="voice"))
        self.request = Request(0.0, "Count to three.")
        self.ticking = True
        self.ticker = asyncio.create_task(self.tick())

    async def asyncTearDown(self):
        self.ticker.cancel()
        await self.audio.stop_io()

    async def tick(self):
        while True:
            if self.ticking:
                self.device.tick()
            await asyncio.sleep(0.001)

    async def until(self, condition):
        async with asyncio.timeout(3):
            while not condition():
                await asyncio.sleep(0.002)

    def samples(self):
        return numpy.frombuffer(bytes(self.device.played), dtype=numpy.int16)

    async def test_phrases_reach_the_device_whole_and_in_order(self):
        for text in ("One.", "Two.", "Three."):
            self.speaker.say(self.request, text)
        await self.until(lambda: self.speaker.record == ["You: One.", "You: Two.", "You: Three."])
        self.assertEqual(self.device.phrases(self.LEVELS), ["One.", "Two.", "Three."])
        for level in (1000, 2000, 3000):
            self.assertEqual(numpy.count_nonzero(self.samples() == level), 2000)

    async def test_nothing_of_a_hushed_line_reaches_the_device_after_the_hush(self):
        await self.asyncTearDown()
        await self.asyncSetUp(samples=160000)
        self.speaker.say(self.request, "A long line.")
        await self.until(lambda: 4000 in self.samples())
        self.speaker.hush(self.request, math.inf)
        hushed_at = len(self.device.played) // 2

        later = Request(1.0, "And then?")
        self.speaker.say(later, "Next.")
        await self.until(lambda: self.speaker.record[-1] == "You: Next.")
        after = self.samples()[hushed_at:]
        self.assertNotIn(4000, after)
        self.assertEqual(numpy.count_nonzero(after == 5000), 160000)
        self.assertEqual(self.speaker.record, ["You: A long line. [cut off]", "You: Next."])

    async def test_the_device_gets_exactly_the_samples_after_gain_and_silence_between(self):
        await self.asyncTearDown()
        await self.asyncSetUp(output_gain=2.0)
        self.speaker.say(self.request, "One.")
        await self.until(lambda: self.speaker.record == ["You: One."])
        self.assertEqual(set(self.samples().tolist()), {0, 2000})
        self.assertEqual(numpy.count_nonzero(self.samples()), 2000)

    async def test_a_line_flash_has_no_audio_for_is_recorded_as_failed_and_the_next_plays(self):
        await self.asyncTearDown()
        await self.asyncSetUp()
        self.enterContext(mock.patch("websockets.connect", lambda *args, **kwargs: FakeFlash(
            self.LEVELS, audio=not self.speaker.playing or self.speaker.playing.text != "One.")))
        self.speaker.say(self.request, "One.")
        self.speaker.say(self.request, "Two.")
        await self.until(lambda: len(self.speaker.record) == 2)
        self.assertEqual(self.speaker.record, ["You (speech failed): One.", "You: Two."])
        self.assertEqual(self.device.phrases(self.LEVELS), ["Two."])


class ChainCase(Voice2Test):
    """The real chain and tools, between the real conversation and a fake model. The face, camera and telemetry are the fake robot's."""

    max_steps = 60
    max_minutes = 7.0

    async def asyncSetUp(self):
        await super().asyncSetUp()
        self.model = FakeModel()
        self.session_over = asyncio.Event()
        self.usage = UsageTotals()
        self.direction = DoATracker()
        self.enterContext(mock.patch("voice2.tools.camera_jpeg", self.robot.picture))
        self.enterContext(mock.patch("voice2.tools.read_telemetry_snapshot", lambda _socket: self.robot.telemetry))
        self.enterContext(mock.patch("voice2.tools.save_model_frame"))
        self.enterContext(mock.patch("voice2.tools.send_voice_command", self.robot.ask_face))
        self.enterContext(mock.patch("voice2.tools.publish_message", self.robot.ask_face))
        self.notes_path = os.path.join(self.enterContext(tempfile.TemporaryDirectory()), "notes.txt")
        self.enterContext(mock.patch("voice2.tools.NOTES_PATH", self.notes_path))
        run_tool = functools.partial(tools.run, self.conversation, self.session_over, self.direction)
        self.conversation.think = functools.partial(
            chain.think, self.conversation, self.model, "gpt-6-luna", "You are Bloop.", run_tool, self.usage,
            self.max_steps, self.max_minutes
        )

    def answer(self, words, *scripts):
        self.model.answers[words] = list(scripts)

    def calls_with(self, words):
        return [call for call in self.model.calls if words in json.dumps(call["input"], ensure_ascii=False)]


class ChainTest(ChainCase):
    async def test_each_sentence_is_said_as_soon_as_it_is_finished(self):
        hold = asyncio.Event()
        events = said("Hello there. How are you today?")
        self.answer("Hello", events[:3] + [hold] + events[3:])
        self.hear("commit", "Hello.")
        await self.until(lambda: self.audio.heard == ["Hello there."])
        hold.set()
        await self.until(lambda: self.audio.heard == ["Hello there.", "How are you today?"])

    async def test_the_model_is_given_the_prompt_the_personality_the_time_and_the_place(self):
        self.answer("Hello", said("Hi."))
        self.hear("commit", "Hello.")
        await self.until(lambda: self.audio.heard)
        call = self.model.calls[0]
        self.assertTrue(call["instructions"].startswith(chain.PROMPT))
        self.assertIn("You are Bloop.", call["instructions"])
        self.assertIn("in Longueuil, Quebec.", call["instructions"])
        self.assertEqual((call["model"], call["reasoning"], call["stream"]), ("gpt-6-luna", {"effort": "none"}, True))
        self.assertEqual(call["tools"], tools.TOOLS)
        self.assertIsNone(call["previous_response_id"])
        self.assertEqual(call["input"][-1], {"role": "user", "content": "Hello."})
        self.assertEqual(self.usage.llm_input_tokens, 100)

    async def test_markdown_and_citations_from_a_search_are_not_spoken(self):
        self.answer("Stanley Cup", captured("search_2"))
        self.hear("commit", "Who won the Stanley Cup?")
        await self.until(lambda: len(self.audio.heard) == 2)
        self.assertEqual(self.audio.heard, [
            "Let me check.",
            "The Carolina Hurricanes won the 2026 Stanley Cup, beating the Vegas Golden Knights in six games.",
        ])

    async def test_a_heads_up_talked_over_does_not_silence_the_answer_after_the_search(self):
        hold = asyncio.Event()
        self.audio.finish.clear()
        self.answer("weather", searched("Let me check.", "Five degrees and snowing.", hold))
        self.answer("Oh wait", said("Sure."))
        self.hear("commit", "What's the weather?")
        await self.until(lambda: self.audio.in_air == "Let me check.")
        self.hear("partial", "Oh wait a")
        self.audio.finish.set()
        self.hear("commit", "Oh wait a second.")
        await self.until(lambda: self.audio.heard == ["Sure."])
        hold.set()
        await self.until(lambda: self.audio.heard == ["Sure.", "Five degrees and snowing."])
        self.assertIn("You: Let me check. [cut off]", self.conversation.record)

    async def test_a_split_function_call_runs_once_and_its_result_goes_back_with_its_call_id(self):
        self.answer("forward", captured("function_call"), said("Done."))
        self.hear("commit", "Move forward one and a half metres.")
        await self.robot.end_move(traveled_m=1.5)
        await self.until(lambda: self.audio.heard)
        first, second = self.model.calls
        self.assertEqual(second["previous_response_id"], "resp_1")
        self.assertEqual(second["input"][0]["type"], "function_call_output")
        self.assertEqual(second["input"][0]["call_id"], "call_004b3e6550eb46c1a986418d93c9d7ce")
        self.assertEqual(json.loads(second["input"][0]["output"])["traveled_m"], 1.5)
        self.assertEqual(self.robot.names(), ["cancel", "nav_cancel", "move"])
        self.assertEqual(self.robot.moves[0]["distance_meters"], 1.5)

    async def test_a_tool_result_goes_back_after_what_the_request_missed_in_order(self):
        hold = asyncio.Event()
        self.answer("Count", said("One.") + called("check_health") + [hold], said("Two."))
        self.answer("time", said("Ten past four."))
        self.hear("commit", "Count to two.")
        await self.until(lambda: self.audio.heard == ["One."])
        self.hear("commit", "What time is it?")
        await self.until(lambda: self.audio.heard == ["One.", "Ten past four."])
        hold.set()
        await self.until(lambda: self.audio.heard == ["One.", "Ten past four.", "Two."])
        second = self.model.calls[-1]
        self.assertTrue(second["input"][0]["content"].startswith(CATCH_UP))
        self.assertTrue(second["input"][0]["content"].endswith(HANDLED.format("What time is it?") + "\nYou: Ten past four."))
        self.assertEqual(second["input"][1]["type"], "function_call_output")

    async def test_a_response_with_no_function_call_ends_the_chain_whatever_happens_next(self):
        self.answer("Hello", said("Hi."))
        self.answer("time", said("Ten past four."))
        self.hear("commit", "Hello.")
        await self.until(lambda: self.audio.heard == ["Hi."])
        self.hear("commit", "What time is it?")
        await self.until(lambda: self.audio.heard == ["Hi.", "Ten past four."])
        await self.a_moment()
        self.assertEqual(len(self.model.calls), 2)

    async def test_a_search_answer_after_a_stop_is_recorded_and_never_said(self):
        hold = asyncio.Event()
        self.answer("weather", searched("Let me check.", "Five degrees and snowing.", hold))
        self.hear("commit", "What's the weather?")
        await self.until(lambda: self.audio.heard == ["Let me check."])
        self.hear("commit", "Stop.")
        hold.set()
        await self.until(lambda: "You (not said aloud): Five degrees and snowing." in self.conversation.record)
        await self.a_moment()
        self.assertEqual(self.audio.heard, ["Let me check."])

    async def test_a_model_that_fails_says_nothing_and_the_next_request_works(self):
        self.answer("joke", RuntimeError("The model `no-such-model` does not exist"))
        self.answer("time", said("Ten past four."))
        self.hear("commit", "Tell me a joke.")
        await self.until(lambda: chain.FAILED.format("Tell me a joke.") in self.conversation.record)
        self.hear("commit", "What time is it?")
        await self.until(lambda: self.audio.heard == ["Ten past four."])
        # The failed question is a note to the next request, not a turn still waiting for its answer.
        turns = [item["content"] for item in self.calls_with("What time is it?")[0]["input"] if item["role"] == "user"]
        self.assertEqual(turns, ["What time is it?"])

    async def test_the_same_words_twice_are_two_requests(self):
        hold = asyncio.Event()
        hold.set()
        self.answer("joke", said("Knock knock.") + [hold])
        self.answer("time", said("Ten past four."))
        self.hear("commit", "Tell me a joke.")
        await self.until(lambda: self.conversation.requests and self.conversation.requests[0].task.done())
        hold.clear()    # the second joke is still being told when the time is asked
        self.hear("commit", "Tell me a joke.")
        await self.until(lambda: self.audio.heard == ["Knock knock.", "Knock knock."])
        self.hear("commit", "What time is it?")
        await self.until(lambda: "Ten past four." in self.audio.heard)
        told = self.calls_with("What time is it?")[0]["input"]
        self.assertEqual([item["role"] for item in told], ["user", "assistant", "system", "assistant", "user"])
        hold.set()

    async def test_a_stream_that_ends_without_completing_is_a_failure(self):
        self.answer("joke", said("Why did the robot")[:-1] + [ENDS])
        self.hear("commit", "Tell me a joke.")
        await self.until(lambda: chain.FAILED.format("Tell me a joke.") in self.conversation.record)
        self.assertEqual(self.audio.heard, [])

    async def test_a_stream_that_stalls_is_a_failure(self):
        self.enterContext(mock.patch("voice2.chain.STALL_SECS", 0.05))
        self.answer("joke", [asyncio.Event()])
        self.hear("commit", "Tell me a joke.")
        await self.until(lambda: chain.FAILED.format("Tell me a joke.") in self.conversation.record)

    async def test_words_heard_before_an_answer_has_begun_join_the_request(self):
        """From Bloop's log of 2026-12-28: a stray "S-" and then "Do you see me?" were answered one over the other."""
        hold = asyncio.Event()
        self.answer("S-", [hold] + said("Sorry, I only caught that."))
        self.answer("S- Do you see me?", said("Yes, I see you."))
        self.hear("commit", "S-")
        await self.until(lambda: self.model.calls)
        self.hear("commit", "Do you see me?")
        await self.until(lambda: self.audio.heard == ["Yes, I see you."])
        hold.set()
        await self.a_moment()
        self.assertEqual(self.audio.heard, ["Yes, I see you."])
        self.assertEqual(self.conversation.record, ["Person: S- Do you see me?", "You: Yes, I see you."])
        self.assertEqual(self.model.calls[1]["input"], [{"role": "user", "content": "S- Do you see me?"}])
        self.assertTrue(self.model.calls[1]["instructions"].endswith("Your request: “S- Do you see me?”"))

    async def test_words_heard_once_an_answer_has_begun_are_a_request_of_their_own(self):
        hold = asyncio.Event()
        self.answer("joke", said("A robot walks into a bar.") + [hold] + said("It orders a byte."))
        self.answer("time", said("Ten past four."))
        self.hear("commit", "Tell me a joke.")
        await self.until(lambda: self.audio.heard == ["A robot walks into a bar."])
        self.hear("commit", "What time is it?")
        await self.until(lambda: self.audio.heard == ["A robot walks into a bar.", "Ten past four."])
        hold.set()
        await self.until(lambda: self.audio.heard[-1] == "It orders a byte.")
        self.assertEqual([request.text for request in self.conversation.requests], ["Tell me a joke.", "What time is it?"])

    async def test_stay_quiet_says_nothing(self):
        self.answer("Mm-hmm", called("stay_quiet"), called("end_session"))
        self.hear("commit", "Mm-hmm.")
        await self.until(lambda: self.model.calls)
        await self.a_moment()
        self.assertEqual(self.audio.heard, [])
        self.assertEqual(len(self.model.calls), 1)      # not asked what comes next
        self.assertFalse(self.session_over.is_set())

    async def test_news_after_staying_quiet_goes_on_from_there(self):
        self.answer("Mm-hmm", called("stay_quiet"), said("I'm in the kitchen."))
        self.hear("commit", "Mm-hmm.")
        await self.until(lambda: self.conversation.requests and self.conversation.requests[0].task.done())
        self.events.put_nowait(("work_ended", self.conversation.requests[0], "arrived at the kitchen", False))
        await self.until(lambda: self.audio.heard == ["I'm in the kitchen."])
        news = self.model.calls[1]
        self.assertEqual(news["previous_response_id"], "resp_1")
        self.assertEqual(news["input"][0]["type"], "function_call_output")    # the provider refuses the call without it
        self.assertIn("Your work ended: arrived at the kitchen", news["input"][-1]["content"])

    async def test_end_session_ends_the_session_after_the_sign_off(self):
        self.answer("Goodbye", said("Bye for now.") + called("end_session"), [])
        self.hear("commit", "Goodbye.")
        await self.until(lambda: self.session_over.is_set() and self.audio.heard)
        self.assertEqual(self.audio.heard, ["Bye for now."])
        self.assertEqual(len(self.model.calls), 1)      # not asked what comes next

    async def test_the_stop_moving_tool_halts_both_receivers(self):
        self.answer("Hold on", called("stop_moving"), [])
        self.hear("commit", "Hold on a second.")
        await self.until(lambda: len(self.robot.sent) == 2)
        self.assertEqual(sorted(self.robot.names()), ["nav_stop", "stop"])
        self.assertTrue(all(message["heard_at"] == 1 for message in self.robot.sent))

    async def test_stop_moving_silences_nothing(self):
        """From Bloop's recording of 2026-12-21: asked for a new story after a stop, the model stopped again and lost it."""
        self.answer("different story", said("A fox found a key.") + called("stop_moving"), said("It fit a door."))
        self.hear("commit", "Okay, stop.")
        self.hear("commit", "Tell me a different story, please.")
        await self.until(lambda: self.audio.heard == ["A fox found a key.", "It fit a door."])


class OthersWorkTest(ChainCase):
    """What a request is told about the work and the speech of the others."""

    async def test_an_answer_waiting_to_be_said_is_known_to_the_next_request(self):
        search_done = asyncio.Event()
        search_done.set()
        self.answer("weather", searched("Let me check.", "Five degrees and snowing.", search_done))
        self.answer("Hang on", [])
        self.audio.finish.clear()       # the heads-up stays in the air
        self.hear("commit", "What's the weather?")
        await self.until(lambda: self.speaker.sounding and self.conversation.requests[0].task.done())
        self.hear("commit", "Hang on a second.")
        await self.until(lambda: len(self.model.calls) == 2)
        self.audio.finish.set()
        self.assertEqual([turn["content"] for turn in self.model.calls[1]["input"]], [
            "What's the weather?",
            "You: Let me check. [cut off]",
            "You are saying this now, or are about to: “Five degrees and snowing.”",
            "Hang on a second.",
        ])

    async def test_a_later_question_is_not_the_moves_to_answer(self):
        self.answer("Move forward", called("move", '{"distance_meters": 1}'), said("Done."))
        self.answer("battery", said("Eighty percent."))
        self.hear("commit", "Move forward.")
        await self.until(lambda: self.robot.moves)
        self.audio.finish.clear()       # its answer is still in the air when the move ends
        self.hear("commit", "What's your battery at?")
        await self.until(lambda: self.speaker.sounding)
        await self.robot.end_move()
        await self.until(lambda: len(self.model.calls) == 3)
        self.audio.finish.set()
        missed = self.model.calls[2]["input"][0]["content"]
        self.assertIn(HANDLED.format("What's your battery at?"), missed)
        self.assertIn("You are saying this now, or are about to: “Eighty percent.”", missed)
        self.assertNotIn("Person: What's your battery at?", missed)


class HeldSearchTest(ChainCase):
    """A search held while a second question is asked, finishing in either order."""

    async def ask_both(self):
        self.search_done = asyncio.Event()
        self.time_done = asyncio.Event()
        self.answer("weather", searched("Let me check.", "Five degrees and snowing.", self.search_done))
        self.answer("time", [self.time_done] + said("Ten past four."))
        self.hear("commit", "What's the weather in Longueuil?")
        await self.until(lambda: self.audio.heard == ["Let me check."])
        self.hear("commit", "What time is it?")
        await self.until(lambda: len(self.model.calls) == 2)
        self.assertIn({"role": "system", "content":
                       "The person asked: “What's the weather in Longueuil?” Another request is doing that right now. Don't start it again."},
                      self.model.calls[1]["input"])

    async def test_the_second_answer_first(self):
        await self.ask_both()
        self.time_done.set()
        await self.until(lambda: self.audio.heard == ["Let me check.", "Ten past four."])
        self.search_done.set()
        await self.until(lambda: self.audio.heard == ["Let me check.", "Ten past four.", "Five degrees and snowing."])

    async def test_the_search_answer_first(self):
        await self.ask_both()
        self.search_done.set()
        await self.until(lambda: self.audio.heard == ["Let me check.", "Five degrees and snowing."])
        self.time_done.set()
        await self.until(lambda: self.audio.heard == ["Let me check.", "Five degrees and snowing.", "Ten past four."])


class InterruptionTest(ChainCase):
    """Scenario 11: the interruption cases of the core tests, through the real chain."""

    async def test_a_fast_result_queued_behind_a_cut_heads_up_is_still_said(self):
        self.audio.finish.clear()
        self.answer("battery", said("Let me check.") + called("check_health"), said("Eighty percent."))
        self.answer("Hurry", said("Okay."))
        self.hear("commit", "What's your battery at?")
        await self.until(lambda: self.audio.in_air == "Let me check." and len(self.model.calls) == 2)
        self.hear("partial", "Hurry up please")
        self.audio.finish.set()
        self.hear("commit", "Hurry up please.")
        await self.until(lambda: sorted(self.audio.heard) == ["Eighty percent.", "Okay."])

    async def test_an_answer_waits_until_the_person_is_done(self):
        hold = asyncio.Event()
        self.answer("battery", [hold] + said("Eighty percent."))
        self.answer("time", said("Ten past four."))
        self.hear("commit", "What's your battery at?")
        await self.until(lambda: self.model.calls)
        self.hear("partial", "And what")
        hold.set()
        await self.a_moment()
        self.assertEqual(self.audio.heard, [])
        self.hear("commit", "And what time is it?")
        await self.until(lambda: sorted(self.audio.heard) == ["Eighty percent.", "Ten past four."])

    async def test_a_commit_with_no_partial_cuts_the_robot_off(self):
        self.audio.finish.clear()
        self.answer("story", said("Once upon a time there was a robot."))
        self.answer("Thanks", said("You're welcome."))
        self.hear("commit", "Tell me a story.")
        await self.until(lambda: self.audio.in_air)
        self.hear("commit", "Thanks a lot, Bloop.")
        self.audio.finish.set()
        await self.until(lambda: self.audio.heard == ["You're welcome."])
        self.assertIn("You: Once upon a time there was a robot. [cut off]", self.conversation.record)

    async def test_the_person_repeating_the_robots_word_is_a_request(self):
        self.audio.finish.clear()
        self.answer("Where", said("The kitchen."))
        self.answer("Kitchen", said("Heading there."))
        self.hear("commit", "Where should we go?")
        await self.until(lambda: self.audio.in_air)
        self.hear("commit", "Kitchen.")
        self.audio.finish.set()
        await self.until(lambda: "Heading there." in self.audio.heard)

    async def test_nothing_from_before_a_quiet_is_said_until_a_model_call_told_of_it(self):
        hold = asyncio.Event()
        self.answer("story", said("Once upon a time.") + called("check_health") + [hold], said("The end."))
        self.hear("commit", "Tell me a story.")
        await self.until(lambda: self.audio.heard == ["Once upon a time."])
        self.hear("commit", "Be quiet.")
        await self.a_moment()
        hold.set()
        await self.until(lambda: len(self.model.calls) == 2)
        self.assertIn("Person: Be quiet.", self.model.calls[1]["input"][0]["content"])
        await self.until(lambda: self.audio.heard == ["Once upon a time.", "The end."])

    async def test_words_of_a_piece_written_before_a_quiet_are_not_said(self):
        hold = asyncio.Event()
        self.answer("story", said("Once upon a time.") + [hold] + said("There was a robot.", "msg_2"))
        self.hear("commit", "Tell me a story.")
        await self.until(lambda: self.audio.heard == ["Once upon a time."])
        self.hear("commit", "Be quiet.")
        hold.set()
        await self.until(lambda: "You (not said aloud): There was a robot." in self.conversation.record)
        self.assertEqual(self.audio.heard, ["Once upon a time."])


class StopAndQuietFixtureTest(ChainCase):
    """Scenario 7: the recorded Scribe message sequences, replayed into the conversation at a tenth of their timing."""

    async def replay(self, name):
        with open(os.path.join(FIXTURES, "scribe", f"{name}.json")) as file:
            messages = json.load(file)["messages"]
        start = asyncio.get_running_loop().time()
        for message in messages:
            await asyncio.sleep(max(0.0, start + message["at"] / 10 - asyncio.get_running_loop().time()))
            heard_at = asyncio.get_running_loop().time()
            if message["message_type"] == "partial_transcript":
                self.events.put_nowait(("partial", message["text"], heard_at, True))
            else:
                self.events.put_nowait(("commit", message["text"], heard_at, True))
        await self.a_moment()

    async def during_a_trip_and_a_story(self, name):
        """Replay a fixture while the robot is driving to the kitchen and telling a long story."""
        self.audio.finish.clear()
        self.answer("kitchen", said("Heading to the kitchen."))
        self.answer("story", said("Once upon a time there was a robot."))
        self.model.answers.setdefault("", [said("Okay.")] * 3)
        request = Request(0.5, "Go to the kitchen.")
        await self.wheels.take(request, "navigate_to", place="kitchen")
        self.hear("commit", "Tell me a story.")
        await self.until(lambda: self.audio.in_air)
        self.robot.sent.clear()
        await self.replay(name)
        self.audio.finish.set()
        await self.a_moment()

    async def test_stop_forms_halt(self):
        for name in ("stop", "stop_stop_stop", "arrete", "arrete_toi"):
            with self.subTest(name):
                await self.during_a_trip_and_a_story(name)
                self.assertEqual(set(self.robot.names()), {"nav_stop", "stop"})     # every hearing of a stop sends one
                self.assertEqual(self.robot.goal["state"], "cancelled")
                self.assertNotIn("Once upon a time there was a robot.", self.audio.heard)
                await self.asyncTearDown()
                await self.asyncSetUp()

    async def test_stop_talking_cuts_speech_and_the_trip_carries_on(self):
        for name in ("stop_talking", "stop_talking_lead2.5"):
            with self.subTest(name):
                await self.during_a_trip_and_a_story(name)
                self.assertEqual(self.robot.names(), [])
                self.assertEqual(self.robot.goal["state"], "navigating")
                self.assertIn("You: Once upon a time there was a robot. [cut off]", self.conversation.record)
                await self.asyncTearDown()
                await self.asyncSetUp()

    async def test_negations_and_sentences_with_stop_in_them_are_requests(self):
        for name in ("dont_stop", "narrete_pas", "robot_line_with_stop"):
            with self.subTest(name):
                await self.during_a_trip_and_a_story(name)
                self.assertEqual(self.robot.names(), [])
                self.assertEqual(self.robot.goal["state"], "navigating")
                with open(os.path.join(FIXTURES, "scribe", f"{name}.json")) as file:
                    commit = json.load(file)["messages"][-1]["text"]
                self.assertTrue(self.calls_with(commit))
                await self.asyncTearDown()
                await self.asyncSetUp()

    async def test_a_stop_then_a_new_destination_halts_then_asks(self):
        await self.during_a_trip_and_a_story("stop_then_kitchen_lead2.5")
        self.assertEqual(set(self.robot.names()), {"nav_stop", "stop"})
        self.assertIn("Stop. Go to the kitchen instead.", json.dumps(self.model.calls[-1]["input"]))


class JudgmentConversationTest(ChainCase):
    """The conversation that needs judgment, with a fake model: checks what each model call is told.

    The trip runs against the fake robot. Simulated.
    """

    async def test_the_eight_steps(self):
        search_done = asyncio.Event()
        self.audio.finish.clear()
        self.answer("kitchen", said("On my way.") + called("navigate_to", to_place("kitchen")), [],
                    called("stay_quiet"))
        self.answer("weather", searched("Let me check the weather.", "Minus two and cloudy.", search_done))
        self.answer("Hang on", said("Sure, what is it?"))
        self.answer("How far", said("About three metres."))
        self.answer("Don't tell me", called("stay_quiet"))
        self.answer("temperature", said("Minus two."))

        # 1 and 2: a trip, and a search while it runs.
        self.hear("commit", "Go to the kitchen.")
        await self.until(lambda: self.conversation.requests and self.conversation.requests[0].task.done())
        self.audio.finish.set()
        await self.until(lambda: self.audio.heard == ["On my way."])
        self.audio.finish.clear()
        self.hear("commit", "What's the weather in Longueuil?")
        await self.until(lambda: self.audio.in_air == "Let me check the weather.")
        # 3: talked over. The new request is told the heads-up was cut off.
        self.hear("partial", "Hang on a")
        self.audio.finish.set()
        self.hear("commit", "Hang on a second.")
        await self.until(lambda: "Sure, what is it?" in self.audio.heard)
        self.assertIn("You: Let me check the weather. [cut off]", json.dumps(self.calls_with("Hang on a second.")[0]["input"]))
        # 4 and 5.
        self.hear("commit", "How far is it?")
        await self.until(lambda: "About three metres." in self.audio.heard)
        self.hear("commit", "Don't tell me when you get there.")
        await self.until(lambda: self.calls_with("Don't tell me"))
        await self.until(lambda: self.conversation.requests[-1].task.done())
        # 6: the forecast.
        search_done.set()
        await self.until(lambda: "Minus two and cloudy." in self.audio.heard)
        # 7: the trip arrives. The kitchen chain hears about step 5 before the news, and stays quiet.
        heard_before = list(self.audio.heard)
        self.robot.goal = {**self.robot.goal, "state": "arrived"}
        await self.until(lambda: any("Your work ended" in json.dumps(call["input"]) for call in self.model.calls))
        news = next(call for call in self.model.calls if "Your work ended" in json.dumps(call["input"]))
        told = json.dumps(news["input"], ensure_ascii=False)
        self.assertLess(told.index("Don't tell me when you get there."), told.index("Your work ended"))
        await self.a_moment()
        self.assertEqual(self.audio.heard, heard_before)
        # 8: the figure is in the record the new request is given.
        self.hear("commit", "What was the temperature again?")
        await self.until(lambda: self.audio.heard[-1] == "Minus two.")
        self.assertIn({"role": "assistant", "content": "Minus two and cloudy.", "phase": "final_answer"}, self.calls_with("temperature again")[0]["input"])


class TalkingOverTest(ChainCase):
    """The three talking-over cases, offline. Whether the model picks the explanation up again is for the live rehearsal."""

    async def explaining(self):
        self.audio.finish.clear()
        self.answer("Explain", said("First, the wheels turn. Then, the robot moves. Finally, it stops."))
        self.hear("commit", "Explain how you move.")
        await self.until(lambda: self.audio.in_air == "First, the wheels turn.")

    async def test_the_explanation_carries_on_through_an_mm_hmm(self):
        await self.explaining()
        self.answer("Mm-hmm", called("stay_quiet"))
        self.hear("partial", "Mm-hmm")
        self.audio.finish.set()
        self.hear("commit", "Mm-hmm.")
        await self.until(lambda: self.calls_with("Mm-hmm.") and len(self.audio.heard) == 3)
        self.assertEqual(self.audio.heard, ["First, the wheels turn.", "Then, the robot moves.", "Finally, it stops."])

    async def test_actually_wait_a_second_stops_the_robot_and_it_listens(self):
        await self.explaining()
        self.answer("Actually", said("Yes?"))
        self.hear("partial", "Actually, wait a")
        await self.until(lambda: self.audio.in_air is None)
        self.audio.finish.set()
        self.hear("commit", "Actually, wait a second.")
        await self.until(lambda: self.audio.heard == ["Yes?"])

    async def test_the_answer_survives_a_stray_word_that_never_commits(self):
        await self.explaining()
        self.hear("partial", "Uh")
        self.audio.finish.set()
        self.events.put_nowait(("lost_input",))
        await self.until(lambda: len(self.audio.heard) == 3)


class ImportIsolationTest(unittest.TestCase):
    ALLOWED = ("drivers.", "telemetry.", "config.", "lib.", "voice2.")
    ALLOWED_MODULES = {
        "voice2", "drivers", "telemetry", "config", "lib", "control", "voice", "control.motion_intent", "robot_nav",
        "voice.wakeword", "voice.personality", "voice.doa", "voice.camera_overlay", "voice.model_frames",
        "robot_voice2", "voice.turn_policy",    # the wake detector's own import, for its loudness measure
        "robot_model",                          # the camera overlay's own import, for the robot's size
    }
    VOICE1 = {"voice.assistant", "voice.tools", "voice.elevenlabs_io", "voice.agent_runner", "voice.session"}

    def test_voice2_imports_none_of_voice1(self):
        script = (
            "import sys, json\n"
            f"sys.path.insert(0, {os.path.join(ROOT, 'src')!r})\n"
            "import voice2.conversation, voice2.speaker, voice2.wheels, voice2.words, voice2.scribe, voice2.flash\n"
            "import voice2.chain, voice2.tools, voice2.usage, config.voice2, robot_voice2\n"
            f"src = {os.path.join(ROOT, 'src')!r}\n"
            "print(json.dumps([name for name, module in sys.modules.items()"
            " if (getattr(module, '__file__', None) or '').startswith(src)]))\n"
        )
        ours = json.loads(subprocess.run([sys.executable, "-c", script], capture_output=True, text=True, check=True).stdout)
        self.assertFalse(self.VOICE1 & set(ours))
        for name in ours:
            with self.subTest(name):
                self.assertTrue(name in self.ALLOWED_MODULES or name.startswith(self.ALLOWED), name)


if __name__ == "__main__":
    unittest.main()
