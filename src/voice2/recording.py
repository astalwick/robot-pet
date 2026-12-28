"""The recording: the last few minutes of conversation, kept in memory so bad behaviour can become a test.

It holds what Voice2 heard and what it made of it. The recording is never written
to disk on the robot, so a restart wipes it. `scripts/grab_voice_recording.py` fetches it.
"""

from __future__ import annotations

import time
from collections import deque

from drivers.respeaker import MIC_BLOCKSIZE

SAMPLE_RATE = 16000
RECORDING_SECS = 600.0      # about 20 MB


class Recording:
    def __init__(self) -> None:
        self.frames: deque[tuple] = deque(maxlen=round(RECORDING_SECS * SAMPLE_RATE / MIC_BLOCKSIZE))  # (time, robot talking, audio)
        self.notes: deque[tuple] = deque(maxlen=5000)   # (time, kind, details), oldest first
        self.entries_noted = 0      # how much of this conversation's record is in the notes

    def start(self, wake_audio: list[bytes], entries_noted: int) -> None:
        self.entries_noted = entries_noted     # the record may go on from the last session
        self.note("session_start")
        for frame in wake_audio:
            self.add(frame, robot_talking=False)

    def add(self, frame: bytes, robot_talking: bool) -> None:
        self.frames.append((time.time(), robot_talking, frame))

    def note(self, kind: str, *details) -> None:
        self.notes.append((time.time(), kind, details))

    def note_record(self, record: list[str]) -> None:
        """Note what is new in the conversation's record: what was said, cut off or left unsaid."""
        for entry in record[self.entries_noted:]:
            self.note("record", entry)
        self.entries_noted = len(record)

    def description(self) -> dict:
        """Everything but the audio. The frames say when each piece of the audio was heard."""
        return {
            "sample_rate": SAMPLE_RATE,
            "frames": [(heard_at, robot_talking) for heard_at, robot_talking, _audio in self.frames],
            "notes": list(self.notes),
        }

    def audio(self) -> bytes:
        return b"".join(audio for _heard_at, _robot_talking, audio in self.frames)
