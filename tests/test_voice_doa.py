import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(__file__))
sys.path.insert(0, os.path.join(ROOT, "src"))

from drivers.respeaker import DoAReading
from voice.doa import (
    DoATracker,
    circular_distance,
    to_relative_degrees,
)


def speech(angle):
    return DoAReading(angle, True, True)


def feed_stable(tracker, angle, *, start=0.0, count=6, step=0.1):
    for index in range(count):
        tracker.update(speech(angle), start + index * step, assistant_speaking=False)


class DoAConversionTest(unittest.TestCase):
    def test_front_converts_to_zero(self):
        self.assertEqual(to_relative_degrees(270), 0)

    def test_left_converts_to_positive_ninety(self):
        self.assertEqual(to_relative_degrees(0), 90)

    def test_right_converts_to_negative_ninety(self):
        self.assertEqual(to_relative_degrees(180), -90)

    def test_rear_left_converts_to_about_positive_one_seventy_four(self):
        self.assertEqual(to_relative_degrees(84), 174)

    def test_circular_distance_wraps(self):
        self.assertEqual(circular_distance(359, 1), 2)
        self.assertEqual(circular_distance(10, 200), 170)


class DoATrackerTest(unittest.TestCase):
    def test_silence_readings_do_not_become_candidates(self):
        tracker = DoATracker()
        for index in range(6):
            tracker.update(DoAReading(270, False, False), index * 0.1, assistant_speaking=False)
        self.assertIsNone(tracker.stable_angle)

    def test_a_gap_in_the_speech_keeps_what_was_heard(self):
        tracker = DoATracker()
        tracker.update(speech(270), 0.0, assistant_speaking=False)
        tracker.update(speech(270), 0.1, assistant_speaking=False)
        tracker.update(DoAReading(270, False, False), 0.2, assistant_speaking=False)
        tracker.update(speech(271), 0.3, assistant_speaking=False)
        self.assertEqual(tracker.stable_angle, 271)

    def test_a_sound_no_focused_beam_heard_gives_no_bearing(self):
        # The board's flag is on, but its angle is where it was before the sound.
        tracker = DoATracker()
        for index in range(10):
            tracker.update(DoAReading(58, True, False), index * 0.1, assistant_speaking=False)
        self.assertIsNone(tracker.stable_angle)

    def test_the_angle_counts_for_a_second_after_a_focused_beam_heard_speech(self):
        tracker = DoATracker()
        tracker.update(DoAReading(58, True, True), 0.0, assistant_speaking=False)
        for index, angle in enumerate((287, 279, 275, 275)):    # the angle follows a few readings behind
            tracker.update(DoAReading(angle, True, False), 0.1 + index * 0.1, assistant_speaking=False)
        self.assertEqual(tracker.stable_angle, 279)     # the one the most of them are near
        for index in range(10):     # and later the flag alone is not enough
            tracker.update(DoAReading(120, True, False), 1.1 + index * 0.1, assistant_speaking=False)
        self.assertEqual(tracker.stable_angle, 279)

    def test_two_readings_are_not_enough(self):
        tracker = DoATracker()
        tracker.update(speech(270), 0.0, assistant_speaking=False)
        tracker.update(speech(270), 0.1, assistant_speaking=False)
        self.assertIsNone(tracker.stable_angle)

    def test_readings_older_than_the_history_do_not_vote(self):
        tracker = DoATracker()
        tracker.update(speech(270), 0.0, assistant_speaking=False)
        tracker.update(speech(270), 0.1, assistant_speaking=False)
        tracker.update(speech(270), 2.0, assistant_speaking=False)
        self.assertIsNone(tracker.stable_angle)

    def test_assistant_playback_clears_what_was_heard_and_cannot_cache(self):
        tracker = DoATracker()
        tracker.update(speech(270), 0.0, assistant_speaking=False)
        tracker.update(speech(270), 0.1, assistant_speaking=False)
        # Half a second of "speech" while the robot is talking must not cache.
        for index in range(6):
            tracker.update(speech(270), 0.2 + index * 0.1, assistant_speaking=True)
        self.assertIsNone(tracker.stable_angle)
        # And the two readings from before it are gone.
        tracker.update(speech(270), 0.8, assistant_speaking=False)
        self.assertIsNone(tracker.stable_angle)

    def test_scattered_samples_do_not_cache(self):
        tracker = DoATracker()
        for index, angle in enumerate((10, 40, 80, 120, 200, 300)):
            tracker.update(speech(angle), index * 0.1, assistant_speaking=False)
        self.assertIsNone(tracker.stable_angle)

    def test_a_wake_word_gives_a_bearing_once_the_board_settles(self):
        # The board swinging over to a new voice on the right, as it was seen to in 2026-06.
        tracker = DoATracker()
        for index, angle in enumerate((27, 121, 161, 174, 178, 180, 180)):
            tracker.update(speech(angle), index * 0.1, assistant_speaking=False)
        self.assertEqual(tracker.stable_angle, 180)
        self.assertAlmostEqual(tracker.stable_at, 0.6)

    def test_a_stray_reading_does_not_move_the_bearing_or_its_time(self):
        tracker = DoATracker()
        feed_stable(tracker, 84)
        tracker.update(speech(200), 0.6, assistant_speaking=False)
        self.assertEqual(tracker.stable_angle, 84)
        self.assertAlmostEqual(tracker.stable_at, 0.5)

    def test_a_new_voice_takes_over_once_it_has_the_most_readings(self):
        tracker = DoATracker()
        feed_stable(tracker, 84, count=4)
        for index in range(4):
            tracker.update(speech(200), 0.4 + index * 0.1, assistant_speaking=False)
        self.assertEqual(tracker.stable_angle, 84)      # four against four
        tracker.update(speech(200), 0.8, assistant_speaking=False)
        self.assertEqual(tracker.stable_angle, 200)

    def test_angles_either_side_of_zero_back_each_other(self):
        tracker = DoATracker()
        for index, angle in enumerate((357, 2, 359)):
            tracker.update(speech(angle), index * 0.1, assistant_speaking=False)
        self.assertEqual(tracker.stable_angle, 359)

    def test_half_second_of_stable_speech_caches(self):
        tracker = DoATracker()
        feed_stable(tracker, 84)
        self.assertEqual(tracker.stable_angle, 84)

    def test_stable_cache_survives_silence(self):
        tracker = DoATracker()
        feed_stable(tracker, 84)
        tracker.update(DoAReading(84, False, False), 0.6, assistant_speaking=False)
        self.assertEqual(tracker.stable_angle, 84)

    def test_cache_age_available_for_stale_checks(self):
        tracker = DoATracker()
        self.assertIsNone(tracker.age(1.0))
        feed_stable(tracker, 84)
        self.assertAlmostEqual(tracker.age(3.5), 3.0)


if __name__ == "__main__":
    unittest.main()
