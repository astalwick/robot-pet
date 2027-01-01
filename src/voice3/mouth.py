"""The mouth: a queue of sentences, played in order, that always knows what has been heard.

Each line keeps its whole sound. The loudspeaker plays in real time, so the
clock says how much of that sound has come out. That is what lets a line pause
and carry on where it stopped (the loudspeaker itself can only play and stop),
and what lets the log say which words the person heard.
"""

from __future__ import annotations

import asyncio
import time
from contextlib import suppress
from dataclasses import dataclass, field

from lib.log import setup_logging

log = setup_logging("robot-voice")

SAMPLE_RATE = 16000
SAMPLE_BYTES = 2
REPORT = 1
ALARM = 2
CHARACTERS_PER_SEC = 15     # how fast the voice talks, for guessing a line's length before it has all arrived


@dataclass(eq=False)
class Line:
    """One sentence to say."""

    text: str
    heard_at: float
    priority: int = 0
    began_at: float | None = None       # when its first sound came out
    over: bool = False                  # said to the end, cut, dropped or failed
    said: str = ""                      # once it is over: the words that came out
    sound: bytearray = field(default_factory=bytearray, repr=False)     # everything the synthesizer has sent
    synthesis: asyncio.Task | None = field(default=None, repr=False)    # the task filling `sound`
    synthesized: bool = False           # `sound` is the whole line
    written: int = 0                    # how many bytes of `sound` the loudspeaker has been given
    playing_until: float = 0.0          # when the loudspeaker will have played all of those

    def played(self) -> int:
        """How many bytes of the sound have come out."""
        samples_to_come = int(max(0.0, self.playing_until - time.monotonic()) * SAMPLE_RATE)
        return self.written - samples_to_come * SAMPLE_BYTES

    def sounded(self) -> str:
        """The words that have come out so far, with a dash where they break off."""
        if self.over:
            return self.said
        played = self.played()
        if self.synthesized and played == len(self.sound):
            return self.text
        length = len(self.sound)
        if not self.synthesized:
            length = max(length, len(self.text) / CHARACTERS_PER_SEC * SAMPLE_RATE * SAMPLE_BYTES)
        characters = int(len(self.text) * played / length)
        # One character further, so that a word counts once the space after it is reached.
        words = self.text[:characters + 1].rpartition(" ")[0]
        return words + "—" if words else ""

    def unsaid(self) -> str:
        """The words still to come, from the space after the last one that came out."""
        sounded = self.sounded()
        if self.over or sounded == self.text:
            return ""
        return self.text[len(sounded.removesuffix("—")):]

    def end(self) -> None:
        """Nothing more of this line will sound. The words that did are kept, and the sound is let go."""
        self.said = self.sounded()
        self.over = True
        self.sound = bytearray()
        if self.synthesis:
            self.synthesis.cancel()


class Mouth:
    def __init__(self, audio, synthesize) -> None:
        self.audio = audio              # the loudspeaker
        self.synthesize = synthesize    # synthesize(text) yields the line as PCM chunks
        self.lines: list[Line] = []     # still to be said or being said, in order
        self.paused = False
        self.error: str | None = None   # the last line that could not be synthesized, until one is
        self.playback_open = False      # the loudspeaker is ready to be written to
        self.changed = asyncio.Event()  # something for `run` to look at

    async def run(self) -> None:
        """Say the lines, one after another, for as long as the session lasts."""
        try:
            while True:
                self.changed.clear()
                for line in self.lines[:2]:     # the one being said, and one ahead
                    if not line.synthesis:
                        line.synthesis = asyncio.create_task(self.fetch(line))
                if self.paused or not self.lines:
                    await self.changed.wait()
                    continue
                line = self.lines[0]
                if line.written < len(line.sound):
                    if self.playback_open:
                        await self.write(line)
                    else:
                        # Opening can wait for a chime to end, so look at everything again afterwards.
                        await self.audio.begin_playback()
                        self.playback_open = True
                elif self.sounding():
                    with suppress(TimeoutError):
                        await asyncio.wait_for(self.changed.wait(), line.playing_until - time.monotonic())
                elif line.synthesis.done():
                    line.end()
                    self.lines.remove(line)
                    log.info("speech ends %r", line.said)
                else:
                    await self.changed.wait()
        finally:
            self.cut()

    async def fetch(self, line: Line) -> None:
        """Collect a line's sound as it arrives. If the voice fails, what did arrive is all there will be."""
        if line.synthesized:  # Pre-recorded service alert.
            return
        try:
            async for pcm in self.synthesize(line.text):
                line.sound += pcm
                self.changed.set()
            line.synthesized = True
            self.error = None
        except Exception as error:
            log.warning("could not synthesize %r: %r", line.text, error)
            self.error = f"The voice failed: {error or type(error).__name__}"
        self.changed.set()

    async def write(self, line: Line) -> None:
        """Give the loudspeaker all the sound it doesn't have yet, in one piece so its queue never fills up."""
        pcm = bytes(line.sound[line.written:])
        starts_at = max(time.monotonic(), line.playing_until)
        if line.began_at is None:
            line.began_at = starts_at
            log.info("speech starts %r", line.text)
        line.playing_until = starts_at + len(pcm) / SAMPLE_BYTES / SAMPLE_RATE
        line.written = len(line.sound)
        await self.audio.write_output(pcm)

    def say(self, text: str, heard_at: float, priority: int = 0) -> Line:
        line = Line(text, heard_at, priority=priority)
        # Reports go next at a sentence boundary. A timer pauses the current
        # sentence, which resumes at its first unplayed sample after the cue.
        if priority == ALARM and self.lines and self.lines[0].priority < ALARM and not self.paused:
            self.pause()
            self.resume()
        index = len(self.lines)
        while index and self.lines[index - 1].priority < priority:
            if priority == REPORT and self.lines[index - 1].began_at is not None:
                break
            index -= 1
        self.lines.insert(index, line)
        self.changed.set()
        return line

    def pause(self) -> None:
        """Stop where we are. What the loudspeaker had not played yet counts as never written."""
        self.paused = True
        if self.sounding():
            line = self.lines[0]
            self.audio.stop_playback_now()
            self.playback_open = False
            # Read the clock after the stop: better to skip a sample than to play one twice.
            line.written = line.played()
            line.playing_until = 0.0
        self.changed.set()

    def resume(self) -> None:
        self.paused = False
        self.changed.set()

    def cut(self, keep: list = ()) -> None:
        """End the line in the air where it is, and drop every line waiting, but for the ones to keep."""
        self.pause()
        for line in [line for line in self.lines if line not in keep]:
            line.end()
            if line.began_at is not None:
                log.info("speech cut %r", line.said)
            self.lines.remove(line)
        self.paused = False

    def drop(self, line: Line) -> None:
        """Take out a line that has not begun to sound. One that has begun is left alone."""
        if line in self.lines and line.began_at is None:
            line.end()
            self.lines.remove(line)
            self.changed.set()

    def sounding(self) -> bool:
        """Sound is coming out right now."""
        return bool(self.lines) and self.lines[0].playing_until > time.monotonic()
