import asyncio
import json
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

import numpy

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

import voice_rehearsal
from voice_rehearsal import SAMPLE_RATE, Rehearsal, Room, read_scene, timeline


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

    async def test_a_line_cut_off_is_heard_only_so_far(self):
        room = Room()
        room.started = asyncio.get_running_loop().time()
        for text in ("Sure.", "A rainbow forms when sunlight passes through drops of rain."):
            async for pcm in room.voice(text):
                await room.write_output(pcm)
        await asyncio.sleep(0.5)        # "Sure." takes a quarter of a second to say
        room.stop_playback_now()

        (_, _, first, all_of_it), (_, _, second, some_of_it) = room.heard()
        self.assertEqual((first, all_of_it), ("Sure.", 1.0))
        self.assertEqual(second, "A rainbow forms when sunlight passes through drops of rain.")
        self.assertTrue(0 < some_of_it < 0.2)


class SceneTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.rehearsal = Rehearsal(Path(self.folder.name))
        self.rehearsal.room.started = asyncio.get_running_loop().time()
        await self.rehearsal.robot.start(self.folder.name)
        self.addCleanup(self.rehearsal.robot.close)
        body = asyncio.create_task(self.rehearsal.run_body())
        self.addCleanup(body.cancel)

    async def ask_nav(self, **message):
        reader, writer = await asyncio.open_unix_connection(self.rehearsal.robot.nav_socket)
        writer.write((json.dumps(message) + "\n").encode())
        return json.loads(await reader.readline())

    def test_a_scene_is_its_lines_without_the_comments(self):
        scene = Path(self.folder.name) / "scene.txt"
        scene.write_text("# A trip.\ntrip takes 40\n\nsay Go to the kitchen.\n  wait arrived\n")
        self.assertEqual(read_scene(scene), ["trip takes 40", "say Go to the kitchen.", "wait arrived"])

        scene.write_text("say Hello.\nshout Hello!\n")
        with self.assertRaisesRegex(SystemExit, "shout Hello!"):
            read_scene(scene)

    async def test_a_trip_counts_down_and_arrives_and_the_mic_hears_the_motors(self):
        await self.rehearsal.do("trip takes 0.6")
        await self.ask_nav(cmd="navigate_to", place="kitchen")
        await asyncio.sleep(0.4)
        self.assertEqual(self.rehearsal.robot.goal["state"], "navigating")
        self.assertTrue(0 < self.rehearsal.robot.goal["remaining_m"] < voice_rehearsal.TRIP_METERS)
        self.assertTrue(self.rehearsal.room.moving)

        await self.rehearsal.do("wait arrived")
        self.assertEqual(self.rehearsal.robot.goal["state"], "arrived")
        self.rehearsal.engine = SimpleNamespace(busy=lambda: False)
        self.assertFalse(self.rehearsal.finished())     # the robot gets a moment to say it has arrived
        await asyncio.sleep(0.1)
        self.assertFalse(self.rehearsal.room.moving)
        self.assertIn("trip_arrived", timeline(self.rehearsal))
        self.assertEqual(self.rehearsal.place, "kitchen")

    async def test_a_trip_can_be_refused_and_then_allowed_again(self):
        await self.rehearsal.do("trip refused lost")
        self.assertEqual(await self.ask_nav(cmd="navigate_to", place="office"), {"ok": True, "accepted": False, "reason": "lost"})

        await self.rehearsal.do("trip takes 30")
        self.assertTrue((await self.ask_nav(cmd="navigate_to", place="office"))["accepted"])

    async def test_a_search_finds_what_the_scene_says(self):
        voice_rehearsal.SEARCH_SECS, search_secs = 0.0, voice_rehearsal.SEARCH_SECS
        self.addCleanup(setattr, voice_rehearsal, "SEARCH_SECS", search_secs)
        await self.rehearsal.do("search hockey: Montreal beat Toronto four to two.")

        self.assertEqual(await self.rehearsal.search("NHL hockey score last night"), "Montreal beat Toronto four to two.")
        self.assertEqual(await self.rehearsal.search("weather in Longueuil"), voice_rehearsal.NOTHING_FOUND)

    def test_the_face_is_noted_and_does_as_it_is_told(self):
        reply = self.rehearsal.face("/run/robot-pet/head.sock", {"look": [20, 10, 0]})
        self.assertEqual((reply["left"], reply["up"]), (20, 10))
        self.assertIn('head             {"look": [20, 10, 0]}', timeline(self.rehearsal))


if __name__ == "__main__":
    unittest.main()
