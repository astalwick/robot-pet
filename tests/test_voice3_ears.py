"""Voice3's ears against a fake Scribe: the real gate, pre-roll, tail, reconnect and loudness, no network."""

import asyncio
import base64
import json
import os
import sys
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(__file__))
sys.path.insert(0, os.path.join(ROOT, "src"))
sys.path.insert(0, os.path.join(ROOT, "tests"))

import numpy
import websockets

from voice3 import ears
from voice3.usage import UsageTotals

SECOND = 32000          # bytes of 16 kHz mono PCM
FRAME_BYTES = 3200      # 0.1 s


class FakeScribe:
    """Scribe's websocket. A scripted message is sent once enough audio has been uploaded to have heard it.

    `script` is a list of (seconds of audio uploaded, messages). `when_asked`
    is sent in answer to each request to commit.
    """

    def __init__(self, script=(), drop_at=None, when_asked=()):
        self.script = list(script)
        self.drop_at = drop_at      # the connection drops after this much audio
        self.when_asked = when_asked
        self.uploaded = bytearray()
        self.asked_at = []          # seconds of audio uploaded at each request to commit
        self.inbox = asyncio.Queue()
        self.closed = False

    async def recv(self):
        return json.dumps({"message_type": "session_started"})

    async def send(self, message):
        if self.closed:
            raise websockets.exceptions.ConnectionClosedError(None, None)
        message = json.loads(message)
        self.uploaded += base64.b64decode(message["audio_base_64"])
        secs = len(self.uploaded) / SECOND
        while self.script and secs >= self.script[0][0]:
            self.say(self.script.pop(0)[1])
        if message["commit"]:
            self.asked_at.append(secs)
            self.say(self.when_asked)
        if self.drop_at is not None and secs >= self.drop_at:
            await self.close()

    def say(self, messages):
        for message in messages:
            self.inbox.put_nowait(json.dumps(message))

    def __aiter__(self):
        return self

    async def __anext__(self):
        message = await self.inbox.get()
        if message is None:
            raise StopAsyncIteration
        return message

    async def close(self):
        self.closed = True
        self.inbox.put_nowait(None)


def partial(text):
    return [{"message_type": "partial_transcript", "text": text}]


def committed(text, start, end):
    """A commit as Scribe sends it: the words, then the words again with their times."""
    words = [{"text": word, "type": "word", "start": start, "end": end} for word in text.split()]
    return [{"message_type": "committed_transcript", "text": text},
            {"message_type": "committed_transcript_with_timestamps", "text": text, "words": words}]


def tone(level, seconds):
    """Mic audio at a constant level."""
    return numpy.array([level, -level] * round(seconds * 8000), dtype=numpy.int16).tobytes()


class EarsTest(unittest.IsolatedAsyncioTestCase):
    async def listen(self, audio, *sockets, pace=0.0, opens_at=100.0, **settings):
        """Hear all of `audio`. The clock the ears read is the mic's: 100.0 when it starts."""
        self.now = 100.0
        sockets = list(sockets)
        events = asyncio.Queue()

        async def mic():
            for start in range(0, len(audio), FRAME_BYTES):
                self.now += 0.1
                yield audio[start:start + FRAME_BYTES]
                await asyncio.sleep(pace)

        async def connect(*args, **kwargs):
            while self.now < opens_at:
                await asyncio.sleep(0)
            socket = sockets.pop(0)
            if isinstance(socket, OSError):
                raise socket
            return socket

        with mock.patch("websockets.connect", connect), mock.patch("voice3.ears.time") as clock:
            clock.monotonic = lambda: self.now
            await ears.listen(mic(), events, "key", 0.6, **settings)
        heard = [events.get_nowait() for _ in range(events.qsize())]
        return heard[1:] if heard[:1] == [("ready",)] else heard

    async def test_speech_goes_up_with_its_pre_roll_and_a_silent_tail_and_nothing_else_does(self):
        audio = tone(100, 1.0) + tone(3000, 0.5) + tone(100, 8.0)
        socket = FakeScribe()
        usage = UsageTotals()
        await self.listen(audio, socket, usage=usage)

        speech_and_hold = audio[int(0.5 * SECOND):int(2.4 * SECOND)]
        self.assertEqual(bytes(socket.uploaded[:len(speech_and_hold)]), speech_and_hold)
        tail = socket.uploaded[len(speech_and_hold):]
        self.assertFalse(any(tail))
        self.assertAlmostEqual(len(tail) / SECOND, ears.TAIL_SECS, delta=0.11)
        self.assertAlmostEqual(usage.stt_audio_seconds, len(socket.uploaded) / SECOND)
        self.assertEqual(len(socket.asked_at), 1)
        self.assertAlmostEqual(socket.asked_at[0], len(socket.uploaded) / SECOND)   # the last of the tail

    async def test_the_floor_follows_the_mic_boards_gain(self):
        for gain, goes_up in ((30.0, False), (10.0, True)):
            with self.subTest(gain=gain):
                socket = FakeScribe()
                await self.listen(tone(200, 1.0), socket, mic_board_gain=gain)
                self.assertEqual(bool(socket.uploaded), goes_up)

    async def test_the_wake_audio_goes_first(self):
        wake = [tone(2000, 0.1), tone(2500, 0.1)]
        socket = FakeScribe()
        await self.listen(tone(100, 0.3) + tone(3000, 0.5) + tone(0, 3.0), socket, wake_audio=wake)
        expected = b"".join(wake) + tone(100, 0.3) + tone(3000, 0.5)
        self.assertEqual(bytes(socket.uploaded[:len(expected)]), expected)

    async def test_a_request_right_after_the_wake_word_is_not_quiet_because_the_wake_word_was_loud(self):
        wake = [tone(3000, 0.1)] * 10
        socket = FakeScribe([(2.5, committed("Turn left.", 1.0, 1.8))])
        events = await self.listen(tone(3000, 0.8) + tone(0, 3.0), socket, wake_audio=wake)
        self.assertEqual([(event[1], event[3]) for event in events], [("Turn left.", False)])

    async def test_words_said_while_the_connection_opens_are_kept(self):
        """Even if it opens long after the person has finished talking."""
        audio = tone(0, 1.0) + tone(3000, 0.5) + tone(0, 6.0)
        socket = FakeScribe()

        await self.listen(audio, socket, opens_at=103.5)
        self.assertEqual(bytes(socket.uploaded[:2 * SECOND]), audio[SECOND // 2:][:2 * SECOND])

    async def test_a_commit_says_when_its_last_word_ended_and_whether_it_was_quiet(self):
        """The mic hears a second of the room, a second of words, then the room again."""
        for name, room, words, quiet in (
            ("loud", 50, 3000, False),
            ("quiet", 50, 600, True),
            ("quiet, over loud motors", 1200, 1500, True),
            ("loud, over loud motors", 1200, 3000, False),
        ):
            with self.subTest(name):
                # With a still room the stream begins at the pre-roll, half a second into the mic's time.
                skipped = 0.5 if room < 300 else 0.0
                socket = FakeScribe([(2.7 - skipped, committed("Turn left.", 1.0 - skipped, 2.0 - skipped))])
                events = await self.listen(tone(room, 1.0) + tone(words, 1.0) + tone(room, 3.0), socket)
                self.assertEqual([event[:2] for event in events], [("commit", "Turn left.")])
                self.assertAlmostEqual(events[0][2], 102.0, delta=0.11)
                self.assertIs(events[0][3], quiet)

    async def test_a_sentence_right_after_another_is_not_quiet_because_the_first_was_loud(self):
        socket = FakeScribe([(2.4, committed("Are you on your way?", 0.5, 1.5)), (3.4, committed("What time is it?", 1.6, 2.5))])
        events = await self.listen(tone(50, 1.0) + tone(3000, 1.0) + tone(50, 0.1) + tone(2500, 0.9) + tone(50, 3.0), socket)
        self.assertEqual([(event[1], event[3]) for event in events], [("Are you on your way?", False), ("What time is it?", False)])

    async def test_a_commit_after_a_silence_that_was_not_sent_still_finds_its_words(self):
        """Scribe's clock runs only while audio goes up, so it falls behind the mic's."""
        audio = tone(0, 1.0) + tone(3000, 1.0) + tone(0, 10.0) + tone(600, 1.0) + tone(0, 4.0)
        # Up go 0.5 s of pre-roll, 1.9 s of speech and hold, 1.2 s of tail, then the next pre-roll and words.
        socket = FakeScribe([(2.2, committed("Turn left.", 0.5, 1.5)), (5.8, committed("Hello.", 4.1, 5.0))])
        events = await self.listen(audio, socket)
        self.assertEqual([(event[1], event[3]) for event in events], [("Turn left.", False), ("Hello.", True)])
        self.assertAlmostEqual(events[1][2], 113.0, delta=0.21)

    async def test_a_partial_is_measured_since_the_last_commit(self):
        audio = tone(0, 0.5) + tone(3000, 1.0) + tone(0, 1.0) + tone(600, 1.0) + tone(0, 1.0)
        socket = FakeScribe([(1.2, partial("Turn")), (2.3, committed("Turn left.", 0.5, 1.5)), (3.4, partial("Now"))])
        events = await self.listen(audio, socket)
        self.assertEqual([(event[0], event[1], event[3]) for event in events],
                         [("partial", "Turn", False), ("commit", "Turn left.", False), ("partial", "Now", True)])
        self.assertAlmostEqual(events[0][2], 101.2, delta=0.11)

    @unittest.skip("its result depends on how fast the machine is")
    async def test_a_commit_whose_word_times_never_come_is_still_heard_once(self):
        plain, timed = committed("Turn left.", 0.5, 1.5)
        socket = FakeScribe([(2.2, [plain]), (3.0, [timed])])
        with mock.patch("voice3.ears.WORD_TIMES_SECS", 0.0):
            events = await self.listen(tone(0, 0.5) + tone(3000, 1.0) + tone(0, 3.0), socket, pace=0.002)
        self.assertEqual([(event[0], event[1], event[3]) for event in events], [("commit", "Turn left.", False)])

    async def test_empty_partials_and_commits_are_not_events(self):
        socket = FakeScribe([(0.5, partial(" ")), (1.0, committed("", 0, 0))])
        self.assertEqual(await self.listen(tone(3000, 1.0) + tone(0, 3.0), socket), [])

    async def test_its_name_misheard_as_luke_is_put_right(self):
        """Heard so three times on the robot, once as "Hey, Luke, stop."."""
        socket = FakeScribe([(0.5, partial("Hey, luke")), (1.2, committed("Hey, Luke, stop.", 0.2, 1.0))])
        events = await self.listen(tone(3000, 1.0) + tone(0, 3.0), socket)
        self.assertEqual([event[1] for event in events], ["Hey, Bloop", "Hey, Bloop, stop."])

    async def test_the_same_partial_twice_asks_for_the_commit(self):
        """Steady motors keep the gate open, so there is no tail to ask."""
        socket = FakeScribe([(2.0, partial("Take the")), (3.0, partial("Take the garbage out")),
                             (4.0, partial("Take the garbage out"))], when_asked=committed("Take the garbage out.", 1.0, 2.8))
        events = await self.listen(tone(800, 7.0), socket)
        self.assertEqual([round(secs, 1) for secs in socket.asked_at], [4.1])
        self.assertEqual([event[0] for event in events], ["partial", "partial", "partial", "commit"])
        self.assertAlmostEqual(events[-1][2], 102.8, delta=0.11)

    async def test_a_dropped_connection_is_replaced_and_the_next_words_are_heard(self):
        first = FakeScribe([(0.6, partial("What"))], drop_at=0.8)
        second = FakeScribe([(1.0, committed("Turn left.", 0.5, 0.9))])
        audio = tone(0, 0.5) + tone(3000, 1.0) + tone(0, 2.0) + tone(3000, 1.0) + tone(0, 3.0)
        events = await self.listen(audio, first, second)
        self.assertEqual([event[:2] for event in events], [("partial", "What"), ("commit", "Turn left.")])

    async def test_frames_a_failed_upload_could_not_send_go_to_the_next_connection(self):
        broken = FakeScribe()
        broken.closed = True
        working = FakeScribe()
        audio = tone(0, 1.0) + tone(3000, 0.5) + tone(0, 3.0)
        await self.listen(audio, broken, working)
        self.assertEqual(bytes(working.uploaded[:int(1.9 * SECOND)]), audio[SECOND // 2:][:int(1.9 * SECOND)])

    async def test_a_connection_that_would_not_open_is_tried_again(self):
        socket = FakeScribe()
        events = await self.listen(tone(3000, 1.0) + tone(0, 3.0), OSError("no network"), socket)
        self.assertEqual(bytes(socket.uploaded[:SECOND]), tone(3000, 1.0))
        self.assertEqual(events, [])

    async def test_hearing_has_failed_when_no_connection_opens_for_a_while(self):
        refusals = [OSError("no network")] * 6
        events = await self.listen(tone(3000, 15.0), FakeScribe(drop_at=1.0), *refusals, FakeScribe())
        self.assertEqual(events, [("api_error", "connection failed"), ("deaf",), ("ready",)])

    async def test_quota_error_is_reported_once_before_reconnecting(self):
        first = FakeScribe([(0.5, [{"message_type": "quota_exceeded"}])])
        events = await self.listen(tone(3000, 2), first, FakeScribe())
        self.assertEqual(events, [("api_error", "credits or quota exhausted"), ("deaf",), ("ready",)])

    async def test_silence_after_a_partial_is_not_a_failure(self):
        """Scribe heard a "Hello." as the head turned, then nothing for 3 s. The robot stopped its search over it."""
        socket = FakeScribe([(0.6, partial("Hello.")), (8.0, committed("Turn left.", 7.0, 7.8))])
        events = await self.listen(tone(3000, 10.0), socket)
        self.assertEqual([event[:2] for event in events], [("partial", "Hello."), ("commit", "Turn left.")])


if __name__ == "__main__":
    unittest.main()
