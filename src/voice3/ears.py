"""Hears the room: the microphone to Scribe, and Scribe's words back.

Everything heard becomes one of two events: a partial (the words so far) or a
commit (the words, final), never empty, each with when it was heard and whether
it was quiet. What the words mean is the conversation's business.

One connection is opened when the session starts and kept, so it is warm when
the person speaks. When it drops, another is opened, and audio heard meanwhile
is kept and sent. Words the old one never committed are lost. Silence from Scribe
is not a drop: websockets pings it, and closes a connection that is really dead.
Nor is a drop a failure: only when Scribe cannot be reached again is anyone told.
"""

from __future__ import annotations

import asyncio
import base64
import json
import re
import time
from collections import deque
from contextlib import suppress
from dataclasses import dataclass, field, replace
from urllib.parse import urlencode

import numpy
import websockets

from lib.log import setup_logging
from voice3 import alerts
from voice3.flash import ssl_context

log = setup_logging("robot-voice")

SAMPLE_RATE = 16000
SCRIBE_MODEL = "scribe_v2_realtime"
VAD_THRESHOLD = 0.6
MIN_SPEECH_DURATION_MS = 200
MIN_SILENCE_DURATION_MS = 300
FLOOR_RMS = 10              # a frame louder than this opens the upload gate. Times the mic board's gain: 300 at 30
QUIET_RMS = 1000 / 30       # words under this are quiet. Also times the gain: 1,000 at 30
QUIET_OVER_ROOM = 1.5       # and so are words under this many times the level of the room
ROOM_SECS = 3.0             # the room's level is taken from this much of the mic, up to the words
GATE_HOLD_SECS = 1.0        # the gate stays open this long after the last loud frame
PREROLL_SECS = 0.5          # audio from just before the gate opened, so the first word is not clipped
TAIL_SECS = 1.2             # silence sent after the gate closes, so Scribe's VAD hears the end and commits
NEWEST_SECS = 2.0           # words without times are measured over this much of the newest audio
WORD_TIMES_SECS = 0.3       # Scribe sends the words' times just after the commit. It goes without them after this
BACKLOG_SECS = 10.0         # the most audio kept while a connection opens
SENT_FRAMES = 1000          # how many sent frames are remembered: 80 s, and Scribe commits within about 36 s
RECONNECT_BASE_SECS = 0.2
RECONNECT_MAX_SECS = 2.0
DOWN_SECS = 5.0             # hearing has failed once no connection has opened for this long
REFUSED = ("credits or quota exhausted", "authentication failed")     # trying again does not help
MISHEARD_NAME = re.compile(r"\bluke\b", re.IGNORECASE)     # what Scribe often makes of "Bloop"


@dataclass(eq=False)
class Frame:
    """A moment of the mic."""

    pcm: bytes
    rms: float
    quiet_rms: float    # words that begin here are quiet if they stay under this
    heard_at: float


@dataclass(eq=False)
class Link:
    """One Scribe connection, and what it has been sent."""

    ws: object
    receiver: asyncio.Task | None = None
    sent: deque[tuple[float, Frame]] = field(default_factory=lambda: deque(maxlen=SENT_FRAMES))  # and where each ends
    sent_secs: float = 0.0          # how long the stream is so far. Scribe's word times are places in it
    committed_secs: float = 0.0     # how long it was at the last commit
    partial: str = ""               # words still waiting for their commit
    problem: str = "connection lost"     # why it ended
    ask_commit: bool = False        # the next audio asks Scribe to commit
    commit_timer: asyncio.TimerHandle | None = None  # a commit waiting for its word times


async def listen(frames, events: asyncio.Queue, api_key: str, vad_silence_threshold_secs: float,
                 usage=None, wake_audio: list[bytes] = (), mic_board_gain: float = 30.0) -> None:
    """Hear the room for one session, until the frames end or this is cancelled.

    `wake_audio` is what the mic heard around the wake word. It is sent ahead of
    the first speech, so words said straight through "Hey Bloop" are heard.
    """
    url = "wss://api.elevenlabs.io/v1/speech-to-text/realtime?" + urlencode({
        "model_id": SCRIBE_MODEL,
        "language_code": "en",      # left to guess, it hears short or muffled words as other languages
        "audio_format": "pcm_16000",
        "include_timestamps": "true",
        "commit_strategy": "vad",
        "vad_silence_threshold_secs": str(vad_silence_threshold_secs),
        "vad_threshold": str(VAD_THRESHOLD),
        "min_speech_duration_ms": str(MIN_SPEECH_DURATION_MS),
        "min_silence_duration_ms": str(MIN_SILENCE_DURATION_MS),
    })
    link = None
    connected = None            # what the events last said
    down_since = time.monotonic()
    problem = "connection failed"
    opening = asyncio.create_task(connect(url, api_key, events))
    retry_at = 0.0
    retry_secs = RECONNECT_BASE_SECS
    quiet_rms = QUIET_RMS * mic_board_gain
    # The pre-roll, and anything heard while no connection is open. The wake word is as loud as the
    # words after it, so the wake audio is not taken for the level of the room.
    unsent = [Frame(pcm, level(pcm), quiet_rms, time.monotonic()) for pcm in wake_audio]
    preroll_frames = None
    room_levels = []            # the last few seconds of the mic
    heard_secs = 0.0            # mic time: the gate and the tail count audio, not the clock
    loud_at = -GATE_HOLD_SECS
    speech_waiting = False      # someone spoke, and no connection has taken it yet
    uploading = False
    tail_secs = 0.0             # silence sent since the gate closed
    try:
        async for pcm in frames:
            frame_secs = len(pcm) / 2 / SAMPLE_RATE
            heard_secs += frame_secs
            if preroll_frames is None:
                preroll_frames = round(PREROLL_SECS / frame_secs)
                keep_frames = preroll_frames + len(unsent)  # the wake audio leads the pre-roll
            # The room is the level the mic rarely drops under: motors hum without a break, and a voice has gaps.
            # Taken as the level just before the words, a sentence right after another was measured against the first.
            room_rms = numpy.percentile(room_levels, 10) if room_levels else 0.0
            frame = Frame(pcm, level(pcm), max(quiet_rms, QUIET_OVER_ROOM * room_rms), time.monotonic())
            room_levels.append(frame.rms)
            del room_levels[:-round(ROOM_SECS / frame_secs)]
            if frame.rms > FLOOR_RMS * mic_board_gain:
                loud_at = heard_secs
            gate_open = heard_secs - loud_at < GATE_HOLD_SECS

            if opening and opening.done():
                (link, failure), opening = opening.result(), None
                if link:
                    retry_secs = RECONNECT_BASE_SECS
                else:
                    problem = failure
                    retry_at = time.monotonic() + retry_secs
                    retry_secs = min(retry_secs * 2, RECONNECT_MAX_SECS)
            if link and link.receiver.done():
                problem = link.problem
                down_since = time.monotonic()
                await close(link)
                link = None
            if link and not connected:
                connected = True
                events.put_nowait(("ready",))
            down = not link and (problem in REFUSED or time.monotonic() - down_since > DOWN_SECS)
            if down and connected is not False:
                connected = False
                events.put_nowait(("api_error", problem))
                events.put_nowait(("deaf",))
            if not link and not opening and time.monotonic() >= retry_at:
                opening = asyncio.create_task(connect(url, api_key, events))

            speech_waiting = speech_waiting or gate_open
            if speech_waiting:  # even if they have finished talking by the time a connection opens
                unsent.append(frame)
                del unsent[:-round(BACKLOG_SECS / frame_secs)]
                if link and await send(link, unsent, usage):
                    unsent.clear()
                    speech_waiting = False
                    keep_frames = preroll_frames
                    uploading = True
                    tail_secs = 0.0
            else:
                if uploading and link and tail_secs < TAIL_SECS:
                    tail_secs += frame_secs
                    # Scribe sometimes has the words and never commits them. The last of the silence asks it to.
                    link.ask_commit = link.ask_commit or tail_secs >= TAIL_SECS
                    await send(link, [replace(frame, pcm=bytes(len(pcm)))], usage)
                else:
                    uploading = False
                unsent.append(frame)
                del unsent[:-keep_frames]
    finally:
        if opening:
            opening.cancel()
            with suppress(asyncio.CancelledError):
                link = link or (await opening)[0]
        if link:
            await close(link)


def level(pcm: bytes) -> float:
    """How loud a frame is: its RMS."""
    return numpy.sqrt(numpy.mean(numpy.frombuffer(pcm, dtype=numpy.int16).astype(numpy.float64) ** 2))


async def connect(url: str, api_key: str, events: asyncio.Queue) -> tuple[Link | None, str]:
    """Open a connection and start hearing from it. No link and the reason if it will not open right now."""
    try:
        ws = await websockets.connect(url, additional_headers={"xi-api-key": api_key}, ssl=ssl_context())
        try:
            session = json.loads(await ws.recv())
        except BaseException:   # cancelled too: the session can end while this is opening
            await ws.close()
            raise
    except Exception as error:
        log.warning("scribe would not open: %r", error)
        return None, alerts.reason(error)
    if alerts.elevenlabs_error(session):
        log.warning("scribe: %s", session)
        await ws.close()
        return None, alerts.reason(session)
    link = Link(ws)
    link.receiver = asyncio.create_task(receive(link, events))
    return link, ""


async def receive(link: Link, events: asyncio.Queue) -> None:
    """Turn Scribe's messages into events. Every partial is the whole utterance so far."""
    async for message in link.ws:
        data = json.loads(message)
        kind = data.get("message_type")
        text = MISHEARD_NAME.sub("Bloop", (data.get("text") or "").strip())
        if kind == "partial_transcript" and text:
            # Under motor noise Scribe can hold quiet words forever, sending the same partial every second.
            link.ask_commit = text == link.partial
            link.partial = text
            events.put_nowait(("partial", text, time.monotonic(), is_quiet(since_commit(link))))
        elif kind == "committed_transcript":
            link.partial = ""
            link.ask_commit = False
            link.commit_timer = asyncio.get_running_loop().call_later(WORD_TIMES_SECS, commit, link, events, text, [])
        elif kind == "committed_transcript_with_timestamps" and link.commit_timer:
            link.commit_timer.cancel()
            commit(link, events, text, data.get("words") or [])
        elif alerts.elevenlabs_error(data):
            log.warning("scribe: %s", data)
            link.problem = alerts.reason(data)
            return


def commit(link: Link, events: asyncio.Queue, text: str, words: list[dict]) -> None:
    """Put a commit on the queue, timed and measured by its words, or by all since the last commit without them."""
    link.commit_timer = None
    if text:
        spoken = [frame for ends_at, frame in link.sent
                  if words and words[0]["start"] < ends_at and ends_at - len(frame.pcm) / 2 / SAMPLE_RATE < words[-1]["end"]]
        spoken = spoken or since_commit(link)
        events.put_nowait(("commit", text, spoken[-1].heard_at, is_quiet(spoken)))
    link.committed_secs = link.sent_secs


def since_commit(link: Link) -> list[Frame]:
    """The newest frames sent since the last commit, and the one before them, so there is always one.

    Only the newest, because a drive can keep the upload open for a minute before anyone speaks.
    """
    return [frame for ends_at, frame in link.sent if ends_at >= max(link.committed_secs, link.sent_secs - NEWEST_SECS)]


def is_quiet(spoken: list[Frame]) -> bool:
    """Whether the mic stayed under the quiet level for nine tenths of these frames."""
    return bool(numpy.percentile([frame.rms for frame in spoken], 90) < spoken[0].quiet_rms)


async def send(link: Link, frames: list[Frame], usage) -> bool:
    """Upload frames in order. False if the connection failed: they stay unsent for the next one."""
    try:
        for frame in frames:
            ask_commit, link.ask_commit = link.ask_commit, False
            frame_secs = len(frame.pcm) / 2 / SAMPLE_RATE
            link.sent_secs += frame_secs
            link.sent.append((link.sent_secs, frame))
            await link.ws.send(json.dumps({
                "message_type": "input_audio_chunk",
                "audio_base_64": base64.b64encode(frame.pcm).decode("ascii"),
                "commit": ask_commit,
                "sample_rate": SAMPLE_RATE,
            }))
            if usage is not None:
                usage.stt_audio_seconds += frame_secs
    except websockets.exceptions.ConnectionClosed as error:
        log.warning("scribe upload failed: %r", error)
        link.receiver.cancel()  # the frame loop sees it ended and opens another
        return False
    return True


async def close(link: Link) -> None:
    """End a connection. Words it has not committed are lost."""
    if link.receiver.done() and not link.receiver.cancelled() and link.receiver.exception():
        log.warning("scribe stopped hearing: %r", link.receiver.exception())
    link.receiver.cancel()
    with suppress(Exception):
        await link.ws.close()
