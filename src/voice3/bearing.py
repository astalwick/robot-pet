"""Where a sound came from, worked out from the mic board's four raw microphones.

A voice from the left reaches the left microphones a fraction of a millisecond
before the right ones. Every direction has its own set of gaps between the six
pairs of microphones, and the bearing is the direction whose gaps fit the sound
best. Textbooks call this SRP-PHAT.

Three things make that hold up in a room.

A room is never silent, and its own sound comes from everywhere at once. A voice
only fills some frequencies, and in all the others the room is what is heard. So
`MicBearing` keeps track of how loud the room is at each frequency, and counts
only the frequencies where the sound stands well above that.

A quarter second of a voice is little to go on. So what each one says is added
to what the ones before it said, and that fades in about half a second.

The robot sits on the floor and people stand, so a voice also comes from above,
which shrinks every gap by the same share. So each direction is tried at five
heights.

The angle is in the board's own numbering, the one `voice.doa` already turns
into "left of the robot's front".
"""

import numpy as np

SAMPLE_RATE = 16000
WINDOW_SAMPLES = 4096       # a quarter of a second
SPEED_OF_SOUND = 343.0      # metres a second
# Where the board says its microphones are (AEC_MIC_ARRAY_GEO), in metres: a 44 mm square.
MIC_POSITIONS = np.array([[0.0222, -0.0222], [0.0222, 0.0222], [-0.0222, 0.0222], [-0.0222, -0.0222]])
MIC_PAIRS = [(first, second) for first in range(4) for second in range(first + 1, 4)]
STEP_DEGREES = 2
HEIGHTS_DEGREES = (0, 15, 30, 45, 60)   # above level: a standing adult is at 35 from two metres, and 55 from one

ABOVE_ROOM = 10             # times as loud as the room, for a frequency to count
FEWEST_FREQUENCIES = 150    # of the 947 a voice can be in; fewer than this is the room, or the tail of a word
ROOM_CREEP = 1.02           # the room's loudness is the least heard lately; it doubles in about four seconds if nothing is that quiet
FADE = 0.8                  # what is left of an earlier quarter second after each new one

FREQUENCIES = np.fft.rfftfreq(WINDOW_SAMPLES, 1 / SAMPLE_RATE)
VOICE = (FREQUENCIES >= 300) & (FREQUENCIES <= 4000)    # below is hum; above, the gaps repeat within the square
WINDOW_SHAPE = np.hanning(WINDOW_SAMPLES)[:, None]
NEIGHBOURS = np.ones(9) / 9     # loudness is taken over 35 Hz, so one quiet instant at one frequency does not pass for the room

# Every gap a pair of microphones can have, from one corner of the square hearing a sound first to the other.
LONGEST_GAP = 0.0444 * np.sqrt(2) / SPEED_OF_SOUND
GAPS = np.linspace(-LONGEST_GAP, LONGEST_GAP, 401)
# Row by row, what a sound with that gap looks like across the voice frequencies.
GAP_PATTERNS = np.exp(2j * np.pi * np.outer(GAPS, FREQUENCIES[VOICE])).astype(np.complex64)

# Every direction, at every height, and which of GAPS it gives each pair of microphones.
# A sound reaches a microphone further along its direction earlier.
AROUND = np.radians(np.arange(0, 360, STEP_DEGREES))
TOWARD = np.concatenate([
    np.stack([np.cos(AROUND), np.sin(AROUND)], axis=1) * np.cos(np.radians(height)) for height in HEIGHTS_DEGREES
])
FIRST, SECOND = np.array(MIC_PAIRS).T
GAP_OF_DIRECTION = np.rint(
    ((MIC_POSITIONS[SECOND] - MIC_POSITIONS[FIRST]) @ TOWARD.T / SPEED_OF_SOUND + LONGEST_GAP) / (GAPS[1] - GAPS[0])
).astype(int)      # a row for each pair


class MicBearing:
    def __init__(self) -> None:
        self.room = np.full(int(VOICE.sum()), np.inf)   # how loud the room itself is, at each voice frequency
        self.fit = np.zeros(len(TOWARD))                # how well each direction fits what was heard lately

    def hear(self, sound: np.ndarray) -> int | None:
        """The angle the newest sound came from, or None when it is the room and no more.

        `sound` is the four microphones, one column each, and the newest WINDOW_SAMPLES of it are used.
        """
        if len(sound) < WINDOW_SAMPLES:     # the microphones have only just been opened
            return None
        spectra = np.fft.rfft(sound[-WINDOW_SAMPLES:] * WINDOW_SHAPE, axis=0)[VOICE]
        loudness = np.convolve(np.mean(np.abs(spectra) ** 2, axis=1), NEIGHBOURS, mode="same")
        # Never nothing: the silence before the first sound would stay the quietest for good.
        self.room = np.maximum(1.0, np.minimum(self.room * ROOM_CREEP, loudness))
        above = loudness > ABOVE_ROOM * self.room
        self.fit *= FADE
        if above.sum() < FEWEST_FREQUENCIES:
            return None
        between = spectra[above][:, FIRST] * np.conj(spectra[above][:, SECOND])    # a column for each pair of microphones
        between /= np.abs(between) + 1e-9   # every frequency that counts, counts the same
        fit_of_gap = np.real(GAP_PATTERNS[:, above] @ between.astype(np.complex64))
        self.fit += np.take_along_axis(fit_of_gap, GAP_OF_DIRECTION.T, axis=0).sum(axis=1)
        return int(np.argmax(self.fit)) % len(AROUND) * STEP_DEGREES
