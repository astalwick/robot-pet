import asyncio
import sys
import unittest
from pathlib import Path

import numpy

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

from voice_rehearsal import SAMPLE_RATE, Room


class RoomTests(unittest.IsolatedAsyncioTestCase):
    async def test_cleared_sound_is_never_heard(self):
        room = Room()
        second = numpy.full(SAMPLE_RATE, 3000, dtype=numpy.int16).tobytes()
        await room.write_output(second)
        await room.write_output(second)
        began = room.sounds[0][0]
        await asyncio.sleep(0.02)
        room.stop_playback_now()
        (start, end), = room.audible()
        self.assertEqual(start, began)
        self.assertLess(end - start, 0.9)

        await room.write_output(second)     # the next answer is a sound of its own
        self.assertAlmostEqual(room.audible()[-1][1], room.playing_until)


if __name__ == "__main__":
    unittest.main()
