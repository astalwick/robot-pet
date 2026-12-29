"""The head turning to whoever is talking: the real Gaze and its loop, against a fake head, camera and mic."""

import asyncio
import math
import os
import sys
import tempfile
import time
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(__file__))
sys.path.insert(0, os.path.join(ROOT, "src"))

from voice.doa import ROBOT_FRONT_RAW_DEGREES, DoATracker
from voice2 import gaze, tools
from voice2.gaze import EMPTY_PICTURES, LOOK_AGAIN_PICTURES, Gaze


class GazeTest(unittest.TestCase):
    def test_it_starts_out_looking_up_and_ahead(self):
        self.assertEqual(Gaze().target, [0, 30])

    def test_a_voice_from_the_side_turns_the_head_that_way(self):
        speaker = Gaze()
        speaker.update(70, None)
        self.assertEqual(speaker.target, [70, 30])

    def test_with_no_face_that_way_it_tries_higher_then_gives_up_looking(self):
        speaker = Gaze()
        speaker.update(70, None)
        targets = []
        for _guess in range(4):
            for _picture in range(EMPTY_PICTURES):
                targets.append(speaker.target)      # as it was before this picture
                speaker.update(None, [])
        self.assertEqual(targets, [[70, 30]] * EMPTY_PICTURES + [[70, 55]] * EMPTY_PICTURES + [[70, 30]] * 2 * EMPTY_PICTURES)

    def test_a_voice_from_the_same_place_has_it_look_again_once_no_face_was_there_for_a_while(self):
        speaker = Gaze()
        speaker.update(70, None)
        for _picture in range(2 * EMPTY_PICTURES):      # both heights, and no face
            speaker.update(None, [])
        for _picture in range(LOOK_AGAIN_PICTURES - 1):
            speaker.update(80, [])
        self.assertEqual(speaker.target, [70, 30])      # not yet: it has only just looked
        speaker.update(80, [])
        self.assertEqual(speaker.target, [80, 30])
        for _picture in range(EMPTY_PICTURES):
            speaker.update(80, [])                      # they go on talking, and the look is not begun again
        self.assertEqual(speaker.target, [80, 55])

    def test_a_face_where_the_voice_came_from_is_followed_as_it_moves(self):
        speaker = Gaze()
        speaker.update(70, None)
        speaker.update(None, [[58, 41]])
        self.assertEqual(speaker.target, [58, 41])
        speaker.update(None, [[61, 44]])        # too little to turn for
        self.assertEqual(speaker.target, [58, 41])
        speaker.update(None, [[40, 35]])
        self.assertEqual(speaker.target, [40, 35])

    def test_a_face_that_goes_out_of_the_picture_leaves_the_head_where_it_was(self):
        speaker = Gaze()
        speaker.update(None, [[10, 40]])
        for _picture in range(5):
            speaker.update(None, [])
        self.assertEqual(speaker.target, [10, 40])

    def test_of_two_faces_it_keeps_to_the_one_nearer_the_voice(self):
        speaker = Gaze()
        speaker.update(None, [[-25, 40], [20, 35]])
        self.assertEqual(speaker.target, [20, 35])      # nobody has spoken: the one nearer where it looked
        speaker.update(-30, [[-25, 40], [20, 35]])
        self.assertEqual(speaker.target, [-25, 40])

    def test_a_sound_from_elsewhere_does_not_turn_the_head_from_a_face_it_sees(self):
        speaker = Gaze()
        speaker.update(None, [[10, 40]])
        speaker.update(-100, [[10, 40]])
        speaker.update(-100, None)
        self.assertEqual(speaker.target, [10, 40])

    def test_once_the_face_is_gone_a_voice_from_elsewhere_turns_the_head_again(self):
        speaker = Gaze()
        speaker.update(None, [[10, 40]])
        for _picture in range(EMPTY_PICTURES - 1):
            speaker.update(-100, [])
        self.assertEqual(speaker.target, [10, 40])      # a few pictures without them is not gone
        speaker.update(-100, [])
        self.assertEqual(speaker.target, [-100, 30])
        for _picture in range(EMPTY_PICTURES):
            speaker.update(None, [])
        self.assertEqual(speaker.target, [-100, 55])    # and the search for a face begins again

    def test_when_the_body_turns_the_speaker_stays_where_they_are(self):
        speaker = Gaze()
        speaker.update(None, [[10, 40]])
        speaker.turned(90)
        self.assertEqual(speaker.target, [-80, 40])
        speaker.turned(120)                             # now they are behind, a little to the left
        self.assertEqual(speaker.target, [160, 40])

    def test_a_voice_from_just_across_straight_behind_is_still_from_about_the_same_place(self):
        speaker = Gaze()
        speaker.update(170, None)
        speaker.update(-175, None)
        self.assertEqual(speaker.target, [170, 30])

    def test_a_voice_from_about_where_it_looks_already_moves_nothing(self):
        speaker = Gaze()
        speaker.update(None, [[10, 40]])
        speaker.update(25, None)
        self.assertEqual(speaker.target, [10, 40])


class FollowSpeakerTest(unittest.IsolatedAsyncioTestCase):
    """The loop, with a head that points where it is told at once."""

    def setUp(self):
        self.asked = []             # what the head was told to follow
        self.head_reply = None      # set to have the head answer something else
        self.person = None          # where somebody's face is, as degrees left and up from the robot's front
        self.yaw = None             # the way the body points, as the IMU counts it, on a robot that has one
        self.words_at = 0.0
        self.direction = DoATracker()
        self.kept = self.enterContext(tempfile.TemporaryDirectory())    # the pictures of where no face was found
        self.enterContext(mock.patch("voice2.gaze.NO_FACE_PICTURE", self.kept + "/up-{:.0f}.jpg"))
        self.enterContext(mock.patch("voice2.tools.camera_jpeg", lambda: b"what the camera sees"))
        self.enterContext(mock.patch("voice2.gaze.FOLLOW_SECS", 0.01))
        self.enterContext(mock.patch("voice2.gaze.RETRY_SECS", 0.01))
        self.enterContext(mock.patch("voice2.gaze.send_voice_command", self.ask_head))
        self.enterContext(mock.patch("voice2.gaze.publish_message", lambda _socket, message: self.asked.append(message["follow"])))
        self.enterContext(mock.patch("voice2.tools.read_telemetry_snapshot", self.snapshot))

    def ask_head(self, _socket, message, _timeout):
        self.asked.append(message["follow"])
        left, up = message["follow"]
        return self.head_reply or {"ok": True, "left": left, "up": up, "seconds": 0.0, "following": True}

    def snapshot(self, _socket):
        """What the camera in the head sees: the person's face, if the head points near enough to it."""
        sensors = {"imu": {"ok": self.yaw is not None, "yaw_degrees": self.yaw}}
        if self.person is None:
            return {"sensors": sensors, "vision": {"status": "disabled", "faces": [], "last_detection_time": None}}
        reach = 2 * math.tan(math.radians(tools.HALF_FOV_H_DEGREES))
        across = 0.5 - math.tan(math.radians(self.person[0] - self.asked[-1][0])) / reach
        down = 0.5 - math.tan(math.radians(self.person[1] - self.asked[-1][1])) / (reach * 0.75)
        faces = [{"x": across - 0.1, "y": down - 0.1, "width": 0.2, "height": 0.2}] if 0.1 < across < 0.9 and 0.1 < down < 0.9 else []
        return {"sensors": sensors, "vision": {"status": "detecting", "faces": faces, "image_width": 640, "image_height": 480,
                                               "last_detection_time": time.time()}}

    def hear(self, left_degrees, words=True):
        """A voice from this far left of the robot's front. Scribe makes words of it, unless it was only a noise."""
        self.direction.stable_angle = ROBOT_FRONT_RAW_DEGREES + left_degrees
        self.direction.stable_at = time.monotonic()
        if words:
            self.words_at = time.monotonic()

    async def follow(self, seconds=0.1):
        task = asyncio.create_task(gaze.follow_speaker(self.direction, lambda: self.words_at))
        await asyncio.sleep(seconds)
        return task

    async def test_it_turns_to_the_wake_word_then_to_the_face_it_finds_there(self):
        self.hear(60)
        task = await self.follow()
        self.assertEqual(self.asked[-1], [60, 30])
        self.person = [80, 48]
        await asyncio.sleep(0.1)
        self.assertEqual(self.asked[-1], [80, 48])
        self.person = [50, 40]                  # they walk, and stay in the picture
        await asyncio.sleep(0.1)
        self.assertEqual(self.asked[-1], [50, 40])
        task.cancel()
        await asyncio.wait([task])
        self.assertIsNone(self.asked[-1])       # the head is let go

    async def test_the_head_is_told_of_a_new_place_at_once(self):
        self.enterContext(mock.patch("voice2.gaze.FOLLOW_SECS", 5.0))
        self.person = [20, 40]
        task = await self.follow()
        self.assertEqual(self.asked, [[0, 30], [20, 40]])
        task.cancel()

    async def test_the_wake_word_counts_when_it_took_two_tries(self):
        self.hear(60)
        self.direction.stable_at -= 3.0     # the try the mic placed was not the one that woke the robot
        task = await self.follow()
        self.assertEqual(self.asked[0], [60, 30])       # from the first, with no look straight ahead before it
        task.cancel()

    async def test_a_voice_from_long_before_the_wake_word_turns_nothing(self):
        self.hear(60)
        self.direction.stable_at -= 5.0
        task = await self.follow()
        self.assertEqual(self.asked[-1], [0, 30])
        task.cancel()

    async def test_a_picture_is_kept_of_each_height_where_no_face_was_found(self):
        self.person = [90, 30]      # off to the side, where the camera does not see
        task = await self.follow(0.5)
        self.assertEqual(self.asked[-1], [0, 30])       # it has looked at both heights
        self.assertEqual(sorted(os.listdir(self.kept)), ["up-30.jpg", "up-55.jpg"])
        task.cancel()

    async def test_a_noise_that_scribe_made_no_words_of_turns_nothing(self):
        task = await self.follow()
        self.hear(-90, words=False)
        await asyncio.sleep(0.1)
        self.assertEqual(self.asked[-1], [0, 30])
        self.hear(-90)
        await asyncio.sleep(0.1)
        self.assertEqual(self.asked[-1], [-90, 30])
        task.cancel()

    async def test_a_picture_from_while_the_head_was_still_turning_is_not_used(self):
        self.person = [30, 30]
        self.head_reply = {"ok": True, "left": 0, "up": 30, "seconds": 0.3, "following": True}
        task = await self.follow()
        self.assertEqual(self.asked[-1], [0, 30])
        self.head_reply = None
        await asyncio.sleep(0.4)
        self.assertEqual(self.asked[-1], [30, 30])
        task.cancel()

    async def test_the_head_stays_on_the_speaker_while_the_body_turns(self):
        self.yaw = 170.0
        self.hear(60)
        task = await self.follow()
        self.assertEqual(self.asked[-1], [60, 30])
        self.yaw = -150.0       # 40 degrees further left, across the place where the IMU's count wraps
        await asyncio.sleep(0.1)
        self.assertEqual(self.asked[-1], [20, 30])
        task.cancel()

    async def test_no_face_where_a_look_has_the_head_does_not_count_as_the_speaker_gone(self):
        self.person = [0, 30]
        task = await self.follow()
        self.person = [0, -200]     # out of the picture, as when Bloop looks at something else
        self.head_reply = {"ok": True, "left": -90, "up": 0, "seconds": 0.0, "following": False}
        await asyncio.sleep(0.1)
        self.hear(120)
        await asyncio.sleep(0.1)
        self.assertEqual(self.asked[-1], [0, 30])
        task.cancel()

    async def test_a_head_that_refuses_is_asked_again_later(self):
        self.head_reply = {"ok": False, "error": "the gamepad is moving the head"}
        task = await self.follow()
        self.head_reply = None
        self.hear(40)
        await asyncio.sleep(0.1)
        self.assertEqual(self.asked[-1], [40, 30])
        task.cancel()


if __name__ == "__main__":
    unittest.main()
