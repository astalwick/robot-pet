"""The speaker: one line at a time, in the order lines became ready, never while the person is speaking.

It also writes the robot's side of the record: what the person heard, what was
cut off, and what was left unsaid.
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass, field

from lib.log import setup_logging
from voice2.conversation import Request

log = setup_logging("robot-voice2")


@dataclass(eq=False)
class Line:
    request: Request
    text: str
    piece: int
    audio: asyncio.Queue = field(default_factory=asyncio.Queue, repr=False)    # PCM chunks as they arrive, then None
    synthesis: asyncio.Task | None = field(default=None, repr=False)          # the task filling that queue


class Speaker:
    def __init__(self, audio, synthesize) -> None:
        self.audio = audio              # the ReSpeakerAudio that owns the loudspeaker
        self.synthesize = synthesize    # synthesize(text) yields the line as PCM chunks
        self.lines: list[Line] = []     # ready and waiting, oldest first
        self.playing: Line | None = None
        self.sounding = False                   # whether the playing line has made a sound yet
        self.task: asyncio.Task | None = None   # the task playing that line
        self.person_speaking = False
        self.record: list[str] = []     # the conversation's record, oldest first

    def say(self, request: Request, text: str) -> None:
        """Line up something to say. Words from a hushed piece go in the record, unsaid."""
        if request.piece < request.speaks_from:
            self.record.append(f"You (not said aloud): {text}")
            return
        self.lines.append(Line(request, text, request.piece))
        self.play_next()

    def play_next(self) -> None:
        """Start the oldest ready line, unless a line is playing or the person is speaking.

        A draft's lines are held: they are not ready until its words are confirmed.
        Either way, the next line waiting is synthesized ahead, a held draft's included.
        """
        ready = [line for line in self.lines if line.request.confirmed.is_set()]
        if ready and not self.playing and not self.person_speaking:
            self.playing = ready[0]
            self.lines.remove(self.playing)
            self.sounding = False
            self.start_synthesis(self.playing)
            self.task = asyncio.create_task(self.play(self.playing))
        if self.lines and not any(line.synthesis for line in self.lines):
            self.start_synthesis(self.lines[0])

    def start_synthesis(self, line: Line) -> None:
        if not line.synthesis:
            line.synthesis = asyncio.create_task(self.fetch(line))

    async def fetch(self, line: Line) -> None:
        """Synthesize a line into its queue, so it can play while the rest is still arriving."""
        try:
            async for pcm in self.synthesize(line.text):
                line.audio.put_nowait(pcm)
        finally:
            line.audio.put_nowait(None)

    async def play(self, line: Line) -> None:
        """Put one line in the air as its audio arrives, note that the person heard it, and move on."""
        try:
            playback = await self.audio.begin_playback()
            while (pcm := await line.audio.get()) is not None:
                self.sounding = True
                await self.audio.write_output(pcm)
            await line.synthesis    # raises if the voice failed
            await self.audio.end_playback(playback)
            self.record.append(f"You: {line.text}")
        except Exception:
            log.exception("could not speak a line")
            self.audio.stop_playback_now()
            self.record.append(f"You (speech failed): {line.text}")
        self.playing = None
        self.play_next()

    def person_started(self) -> None:
        """The person began to speak. A line that has not made a sound yet waits for them to finish."""
        self.person_speaking = True
        if self.playing and not self.sounding:
            self.audio.stop_playback_now()
            self.task.cancel()
            self.lines.insert(0, self.playing)  # its audio keeps arriving, ready for when it plays
            self.playing = None

    def hush(self, request: Request, speaks_from: float) -> None:
        """Leave unsaid every piece of a request before `speaks_from`. Its work carries on."""
        request.speaks_from = max(request.speaks_from, speaks_from)
        if self.playing and self.playing.request is request and self.playing.piece < request.speaks_from:
            self.audio.stop_playback_now()
            self.task.cancel()
            self.playing.synthesis.cancel()
            self.record.append(f"You: {self.playing.text} [cut off]")
            self.playing = None
        for line in [line for line in self.lines if line.request is request and line.piece < request.speaks_from]:
            if line.synthesis:
                line.synthesis.cancel()
            if request.confirmed.is_set():  # a dropped draft leaves no trace
                self.record.append(f"You (not said aloud): {line.text}")
            self.lines.remove(line)
        self.play_next()
