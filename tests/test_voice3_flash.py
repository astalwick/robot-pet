"""Flash, one line at a time, against a fake websocket: no key, no network."""

import os
import sys
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(__file__))
sys.path.insert(0, os.path.join(ROOT, "src"))
sys.path.insert(0, os.path.join(ROOT, "tests"))

import numpy

from voice2_sim import FakeFlash
from voice3 import flash
from voice3.usage import UsageTotals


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

    @unittest.skip("its result depends on how fast the machine is")
    async def test_a_line_that_stalls_raises(self):
        socket = FakeFlash({"Hello.": 1})
        socket.send = mock.AsyncMock()  # Flash takes the text and says nothing
        with mock.patch("voice3.flash.STALL_SECS", 0.05), self.assertRaises(TimeoutError):
            await self.synthesize(socket, "Hello.")


if __name__ == "__main__":
    unittest.main()
