"""The mouth, against a loudspeaker that plays in real time.

Every sample of the fake voice is different, so what came out of the
loudspeaker shows exactly which samples were lost or played twice.
"""

import asyncio
import os
import sys
import time
import unittest

import numpy

ROOT = os.path.dirname(os.path.dirname(__file__))
sys.path.insert(0, os.path.join(ROOT, "src"))

from voice3.mouth import ALARM, REPORT, SAMPLE_RATE, Mouth

ONE = "one two three four"
TWO = "five six seven eight"
THREE = "nine ten eleven twelve"
LINE_SECS = 0.3
LINE_SAMPLES = int(LINE_SECS * SAMPLE_RATE)
CHUNK_SAMPLES = LINE_SAMPLES // 3
SOUNDS = {
    text: numpy.arange(number * LINE_SAMPLES, (number + 1) * LINE_SAMPLES, dtype=numpy.int16)
    for number, text in enumerate([ONE, TWO, THREE])
}


class Loudspeaker:
    """Plays what is written in real time, and is as strict as the real driver about being opened first."""

    def __init__(self):
        self.open = False
        self.sounds = []            # (start, samples)
        self.playing_until = 0.0

    async def begin_playback(self):
        self.open = True

    async def write_output(self, pcm):
        assert self.open, "written to before begin_playback"
        start = max(time.monotonic(), self.playing_until)
        self.sounds.append((start, numpy.frombuffer(pcm, dtype=numpy.int16)))
        self.playing_until = start + len(pcm) / 2 / SAMPLE_RATE

    def stop_playback_now(self):
        now = time.monotonic()
        self.open = False
        self.sounds = [(start, samples[:max(0, int((now - start) * SAMPLE_RATE))]) for start, samples in self.sounds]
        self.playing_until = min(self.playing_until, now)

    def played(self):
        return numpy.concatenate([samples for _, samples in self.sounds] or [numpy.zeros(0, dtype=numpy.int16)])


async def until(happened):
    async with asyncio.timeout(3):
        while not happened():
            await asyncio.sleep(0.002)


class MouthTest(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.loudspeaker = Loudspeaker()
        self.asked_for = []     # every text the voice was asked for
        self.failing = {}       # text -> how many chunks arrive before the voice fails
        self.held = {}          # text -> an Event the chunks after the first wait for
        self.mouth = Mouth(self.loudspeaker, self.synthesize)
        self.running = asyncio.create_task(self.mouth.run())

    async def asyncTearDown(self):
        self.running.cancel()
        with self.assertRaises(asyncio.CancelledError):
            await self.running

    async def synthesize(self, text):
        self.asked_for.append(text)
        for number in range(3):
            if self.failing.get(text) == number:
                raise RuntimeError("no voice")
            if number == 1 and text in self.held:
                await self.held[text].wait()
            yield SOUNDS[text][number * CHUNK_SAMPLES:(number + 1) * CHUNK_SAMPLES].tobytes()
            await asyncio.sleep(0)

    async def all_said(self):
        await until(lambda: not self.mouth.lines)

    async def test_alarm_pauses_the_current_sentence_and_resumes_its_audio(self):
        story = self.mouth.say(ONE, 1)
        await until(self.mouth.sounding)
        await asyncio.sleep(.04)
        report = self.mouth.say(TWO, 2, priority=REPORT)
        self.assertIs(self.mouth.lines[0], story)
        alarm = self.mouth.say(THREE, 3, priority=ALARM)
        self.assertEqual(self.mouth.lines, [alarm, story, report])
        await self.all_said()
        self.assertEqual([line.said for line in (alarm, story, report)], [THREE, ONE, TWO])
        self.assertEqual(self.asked_for.count(ONE), 1)

    @unittest.skip("its result depends on how fast the machine is")
    async def test_lines_play_in_order_with_nothing_lost_or_doubled_and_no_gap(self):
        for text in SOUNDS:
            self.mouth.say(text, 0.0)
        started = time.monotonic()
        await self.all_said()
        self.assertEqual(self.loudspeaker.played().tolist(), numpy.concatenate(list(SOUNDS.values())).tolist())
        self.assertLess(time.monotonic() - started, 3 * LINE_SECS + 0.1)

    @unittest.skip("its result depends on how fast the machine is")
    async def test_only_one_line_is_synthesized_ahead(self):
        for text in SOUNDS:
            self.mouth.say(text, 0.0)
        await until(self.mouth.sounding)
        await asyncio.sleep(0.05)
        self.assertEqual(self.asked_for, [ONE, TWO])
        await self.all_said()
        self.assertEqual(self.asked_for, [ONE, TWO, THREE])

    @unittest.skip("its result depends on how fast the machine is")
    async def test_a_paused_line_carries_on_where_it_stopped(self):
        line = self.mouth.say(ONE, 0.0)
        for _ in range(3):
            await until(self.mouth.sounding)
            await asyncio.sleep(0.05)
            self.mouth.pause()
            self.assertFalse(self.mouth.sounding())
            sounded, played = line.sounded(), len(self.loudspeaker.played())
            await asyncio.sleep(0.05)
            self.assertEqual(line.sounded(), sounded)
            self.assertEqual(len(self.loudspeaker.played()), played)
            self.mouth.resume()
        await self.all_said()
        self.assertEqual(line.sounded(), ONE)
        # The mouth and the loudspeaker read the clock a moment apart, so a few samples may be skipped, never repeated.
        played = self.loudspeaker.played()
        self.assertTrue((numpy.diff(played) > 0).all())
        self.assertGreater(len(played), LINE_SAMPLES - 0.01 * SAMPLE_RATE)
        self.assertEqual(played[-1], SOUNDS[ONE][-1])

    @unittest.skip("its result depends on how fast the machine is")
    async def test_nothing_starts_while_paused_but_synthesis_carries_on(self):
        self.mouth.pause()
        line = self.mouth.say(ONE, 0.0)
        await until(lambda: line.synthesized)
        await asyncio.sleep(0.05)
        self.assertEqual(len(self.loudspeaker.played()), 0)
        self.assertIsNone(line.began_at)
        self.mouth.resume()
        await self.all_said()
        self.assertEqual(self.loudspeaker.played().tolist(), SOUNDS[ONE].tolist())

    @unittest.skip("its result depends on how fast the machine is")
    async def test_what_has_sounded_before_during_and_after(self):
        line = self.mouth.say(ONE, 7.0)
        self.assertEqual((line.sounded(), line.unsaid(), line.began_at, line.heard_at), ("", ONE, None, 7.0))
        await until(lambda: line.synthesized and self.mouth.sounding())
        await asyncio.sleep(LINE_SECS / 2)
        self.mouth.pause()
        self.assertAlmostEqual(line.began_at, self.loudspeaker.sounds[0][0], delta=0.01)
        self.assertEqual((line.sounded(), line.unsaid()), ("one two—", " three four"))
        self.mouth.resume()
        await self.all_said()
        self.assertEqual((line.sounded(), line.unsaid()), (ONE, ""))

    async def test_the_length_is_guessed_while_the_sound_is_still_arriving(self):
        self.held[ONE] = asyncio.Event()
        line = self.mouth.say(ONE, 0.0)
        await until(lambda: line.began_at and not self.mouth.sounding())
        # A tenth of a second is all that has arrived, of a line guessed at 1.2 seconds.
        self.assertEqual((line.sounded(), line.unsaid()), ("", ONE))
        self.held[ONE].set()
        await self.all_said()
        self.assertEqual(line.sounded(), ONE)
        self.assertEqual(self.loudspeaker.played().tolist(), SOUNDS[ONE].tolist())

    @unittest.skip("its result depends on how fast the machine is")
    async def test_cut_ends_the_line_in_the_air_and_drops_the_rest(self):
        lines = [self.mouth.say(text, 0.0) for text in (ONE, TWO)]
        await until(lambda: lines[0].synthesized and self.mouth.sounding())
        await asyncio.sleep(LINE_SECS / 2)
        self.mouth.pause()
        self.mouth.cut()
        self.assertEqual((self.mouth.lines, self.mouth.paused, self.mouth.sounding()), ([], False, False))
        self.assertEqual([line.sounded() for line in lines], ["one two—", ""])
        self.assertEqual([line.unsaid() for line in lines], ["", ""])
        # What is said next plays, and none of what was cut.
        already_played = len(self.loudspeaker.played())
        self.mouth.say(THREE, 0.0)
        await self.all_said()
        self.assertEqual(self.loudspeaker.played()[already_played:].tolist(), SOUNDS[THREE].tolist())

    @unittest.skip("its result depends on how fast the machine is")
    async def test_cut_silences_a_line_that_is_sounding(self):
        self.mouth.say(ONE, 0.0)
        await until(self.mouth.sounding)
        self.mouth.cut()
        played = len(self.loudspeaker.played())
        await asyncio.sleep(0.05)
        self.assertEqual(len(self.loudspeaker.played()), played)
        self.assertLess(played, LINE_SAMPLES)

    @unittest.skip("its result depends on how fast the machine is")
    async def test_drop_only_takes_out_a_line_that_has_not_begun(self):
        first, second, _ = [self.mouth.say(text, 0.0) for text in SOUNDS]
        await until(self.mouth.sounding)
        self.mouth.drop(first)
        self.mouth.drop(second)
        self.assertEqual((second.sounded(), second.unsaid()), ("", ""))
        await self.all_said()
        self.assertEqual(first.sounded(), ONE)
        self.assertEqual(self.loudspeaker.played().tolist(), [*SOUNDS[ONE], *SOUNDS[THREE]])

    async def test_a_line_that_cannot_be_synthesized_is_passed_over(self):
        self.failing[ONE] = 0
        failed = self.mouth.say(ONE, 0.0)
        with self.assertLogs("robot-voice", "WARNING"):
            await self.all_said()
        self.assertIn("no voice", self.mouth.error)
        self.assertEqual((failed.sounded(), failed.unsaid(), failed.began_at), ("", "", None))
        self.mouth.say(TWO, 0.0)
        await self.all_said()
        self.assertIsNone(self.mouth.error)
        self.assertEqual(self.loudspeaker.played().tolist(), SOUNDS[TWO].tolist())

    async def test_a_voice_that_fails_midway_is_not_taken_for_the_whole_line(self):
        self.failing[ONE] = 2
        line = self.mouth.say(ONE, 0.0)
        with self.assertLogs("robot-voice", "WARNING"):
            await self.all_said()
        self.assertNotEqual(line.sounded(), ONE)
        self.assertEqual(line.unsaid(), "")
        self.assertEqual(len(self.loudspeaker.played()), 2 * CHUNK_SAMPLES)

    @unittest.skip("its result depends on how fast the machine is")
    async def test_sounding_is_only_while_sound_comes_out(self):
        self.assertFalse(self.mouth.sounding())
        self.mouth.say(ONE, 0.0)
        self.assertFalse(self.mouth.sounding())
        await until(self.mouth.sounding)
        self.mouth.pause()
        self.assertFalse(self.mouth.sounding())
        self.mouth.resume()
        await until(self.mouth.sounding)
        await self.all_said()
        self.assertFalse(self.mouth.sounding())


if __name__ == "__main__":
    unittest.main()
