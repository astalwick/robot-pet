"""Where a voice came from, out of the mic board's direction readings.

The board gives an angle ten times a second, and says whether it hears speech.
Two things make one reading say little.

Its speech flag goes on for any sound, from anywhere, but its angle only follows
the two beams it keeps on a talker. A knock gives "speech" and an angle from
minutes ago. So a reading counts only close to speech in one of those beams.

And for the first half second of a voice the angle is still swinging over from
wherever it last pointed. So the tracker keeps the last second and a half of
readings and lets them vote: the bearing is the one most of the others agree with.

It does not touch USB; `drivers.respeaker.ReSpeakerDoA` remains the hardware
boundary. Readings come in with their time, so this can be tested without
sleeping or real hardware.
"""

from __future__ import annotations

from collections import deque

from drivers.respeaker import DoAReading

ROBOT_FRONT_RAW_DEGREES = 270
HISTORY_SECONDS = 1.5           # how far back the vote looks: "Hey Bloop" and a little more
SAME_DIRECTION_DEGREES = 10     # readings this close together back each other
FEWEST_BACKERS = 3              # 0.3 s of a voice from one direction
FOCUSED_SPEECH_SECONDS = 1.0    # the angle goes on moving for about this long after a focused beam heard speech
# Generous enough to survive the round-trip from the user finishing their
# sentence, through speech-to-text end-of-utterance + commit, to the assistant
# deciding to act on it. A tight window (a couple seconds) always expired
# before the tool ran. Still short enough to reject a speaker who spoke once and
# walked away.
STABLE_CACHE_MAX_AGE_SECONDS = 10.0
ALREADY_FACING_TOLERANCE_DEGREES = 15


def circular_distance(a: float, b: float) -> float:
    """Shortest distance between two angles in degrees, so 359 and 1 are 2."""
    gap = abs(a - b) % 360
    return min(gap, 360 - gap)


def to_relative_degrees(raw_doa: int) -> int:
    """Signed robot-relative angle. Positive turns toward the left drive wheel."""
    return ((raw_doa - ROBOT_FRONT_RAW_DEGREES + 180) % 360) - 180


class DoATracker:
    def __init__(self) -> None:
        self._heard: deque[tuple[int, float]] = deque()     # (angle, when) of the readings with speech, oldest first
        self._focused_speech_at = float("-inf")
        self.stable_angle: int | None = None
        self.stable_at = 0.0

    def update(self, reading: DoAReading, now: float, assistant_speaking: bool) -> None:
        if assistant_speaking:      # the robot's own voice does not count
            self._heard.clear()
            return
        while self._heard and now - self._heard[0][1] > HISTORY_SECONDS:
            self._heard.popleft()
        if reading.focused_speech:
            self._focused_speech_at = now
        if not reading.speech_detected or now - self._focused_speech_at > FOCUSED_SPEECH_SECONDS:
            return      # the angle is left over from the last voice

        self._heard.append((reading.angle_degrees, now))
        backers = [
            sum(circular_distance(angle, other) <= SAME_DIRECTION_DEGREES for other, _ in self._heard)
            for angle, _ in self._heard
        ]
        most = max(backers)
        if most < FEWEST_BACKERS or most * 2 <= len(self._heard):
            return
        for (angle, when), count in zip(self._heard, backers):
            if count == most:   # the newest of them is kept: the board has had the longest to settle
                self.stable_angle, self.stable_at = angle, when

    def age(self, now: float) -> float | None:
        if self.stable_angle is None:
            return None
        return now - self.stable_at
