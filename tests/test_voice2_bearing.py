import os
import sys
import unittest

import numpy as np

ROOT = os.path.dirname(os.path.dirname(__file__))
sys.path.insert(0, os.path.join(ROOT, "src"))

from voice2.bearing import MIC_POSITIONS, SAMPLE_RATE, SPEED_OF_SOUND, WINDOW_SAMPLES, MicBearing
from voice.doa import circular_distance

SECOND = SAMPLE_RATE


def room(seconds: float, seed: int = 0) -> np.ndarray:
    """A quiet room: a hiss of its own in each microphone."""
    return np.random.default_rng(seed).normal(0, 20, (int(seconds * SECOND), 4))


def voice(angle_degrees: float, height_degrees: float, seconds: float, loudness: float = 400, seed: int = 1) -> np.ndarray:
    """A sound from one direction: the same in the four microphones, earlier in the ones nearer to it."""
    samples = int(seconds * SECOND)
    spectrum = np.fft.rfft(np.random.default_rng(seed).normal(0, loudness, samples))
    frequencies = np.fft.rfftfreq(samples, 1 / SECOND)
    toward = np.array([np.cos(np.radians(angle_degrees)), np.sin(np.radians(angle_degrees))]) * np.cos(np.radians(height_degrees))
    earlier = MIC_POSITIONS @ toward / SPEED_OF_SOUND
    return np.stack([np.fft.irfft(spectrum * np.exp(2j * np.pi * frequencies * seconds_earlier), samples) for seconds_earlier in earlier], axis=1)


def hear_all(bearing: MicBearing, sound: np.ndarray) -> list[int | None]:
    """What the bearing says for each tenth of a second of `sound`, as the voice service asks it."""
    return [bearing.hear(sound[:end]) for end in range(WINDOW_SAMPLES, len(sound) + 1, SECOND // 10)]


class MicBearingTests(unittest.TestCase):
    def test_finds_a_voice_wherever_it_is(self):
        for angle, height in [(270, 0), (0, 35), (90, 35), (180, 55), (317, 35), (44, 20)]:
            with self.subTest(angle=angle, height=height):
                bearing = MicBearing()
                hear_all(bearing, room(2))
                heard = hear_all(bearing, room(1, seed=2) + voice(angle, height, 1))
                self.assertLessEqual(circular_distance(heard[-1], angle), 4)

    def test_the_room_alone_gives_no_bearing(self):
        self.assertEqual(set(hear_all(MicBearing(), room(5))), {None})

    def test_silence_gives_no_bearing(self):
        self.assertIsNone(MicBearing().hear(np.zeros((WINDOW_SAMPLES, 4))))

    def test_a_steady_sound_becomes_the_room(self):
        # A fan comes on. It is a bearing at first, and after a while it is how the room sounds.
        bearing = MicBearing()
        hear_all(bearing, room(2))
        heard = hear_all(bearing, room(30, seed=2) + voice(90, 0, 30, loudness=100))
        self.assertIsNotNone(heard[0])
        self.assertEqual(set(heard[-20:]), {None})

    def test_a_voice_is_found_over_a_steady_sound_from_elsewhere(self):
        bearing = MicBearing()
        fan = voice(90, 0, 31, loudness=100)
        hear_all(bearing, room(30) + fan[:30 * SECOND])
        heard = hear_all(bearing, room(1, seed=2) + fan[30 * SECOND:] + voice(317, 35, 1, seed=3))
        self.assertLessEqual(circular_distance(heard[-1], 317), 4)

    def test_a_voice_from_a_new_place_takes_over_in_half_a_second(self):
        bearing = MicBearing()
        hear_all(bearing, room(2))
        hear_all(bearing, room(1, seed=2) + voice(0, 35, 1))
        heard = hear_all(bearing, room(1, seed=3) + voice(180, 35, 1, seed=4))
        self.assertLessEqual(circular_distance(heard[5], 180), 4)


if __name__ == "__main__":
    unittest.main()
