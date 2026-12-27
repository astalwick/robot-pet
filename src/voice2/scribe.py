"""Scribe: mic frames in, what the person said out, as events on the conversation's queue.

Two promises to the conversation: never an empty partial or commit, and every
run of partials ends in a commit or a lost_input, so the speaker is never held
forever.

The hearing settings are Voice1's (voice/elevenlabs_io.py), unchanged: the
upload gate, the pre-roll, the silent tail and Scribe's VAD settings. How the
connection lives is simpler. One connection is opened when the session starts
and kept, so it is warm when the person speaks. It is replaced only when it
drops or loses the person's words, and audio heard while a new one opens is
kept and sent, not dropped.
"""

from __future__ import annotations

import asyncio
import base64
import json
import math
import time
from contextlib import suppress
from dataclasses import dataclass
from urllib.parse import urlencode

import numpy
import websockets

from lib.log import setup_logging
from voice2.flash import ssl_context

log = setup_logging("robot-voice2")

SAMPLE_RATE = 16000
SCRIBE_MODEL = "scribe_v2_realtime"
VAD_THRESHOLD = 0.6
MIN_SPEECH_DURATION_MS = 200
MIN_SILENCE_DURATION_MS = 300
UPLOAD_RMS_MIN = 100        # a frame louder than this opens the upload gate, at the mic board's own gain of 10
GATE_HOLD_SECS = 1.0        # the gate stays open this long after the last loud frame
PREROLL_SECS = 0.5          # audio from just before the gate opened, so the first word is not clipped
TAIL_SECS = 1.2             # silence sent after the gate closes, so Scribe's VAD hears the end and commits
TALK_OVER_RMS_MIN = 150     # words count as loud, enough to talk over the robot, when the mic stayed above this
TALK_OVER_SECS = 0.35       # for this long. Both are Voice1's barge-in settings.
LOUD_FOR_SECS = 2.0         # Scribe's words trail the sound, so they count as loud for this long after it
LOST_INPUT_SECS = 3.0       # a partial followed by nothing from Scribe for this long is lost
BACKLOG_SECS = 10.0         # the most audio kept while a connection opens
RECONNECT_BASE_SECS = 0.2
RECONNECT_MAX_SECS = 2.0
COMMITS = ("committed_transcript", "committed_transcript_with_timestamps")
ERRORS = ("error", "auth_error", "quota_exceeded", "input_error")


@dataclass(eq=False)
class Link:
    """One Scribe connection, and whether words it started on are still waiting for their commit."""

    ws: object
    receiver: asyncio.Task | None = None
    waiting: bool = False       # a partial went out and its commit has not
    heard_at: float = 0.0       # when Scribe last said anything
    spoke_up_at: float = -math.inf  # when the mic was last loud enough to talk over the robot


async def listen(frames, events: asyncio.Queue, api_key: str, vad_silence_threshold_secs: float,
                 usage=None, wake_audio: list[bytes] = (), upload_rms_min: float = UPLOAD_RMS_MIN) -> None:
    """Hear the person for one session, until the frames end or this is cancelled.

    `wake_audio` is what the mic heard around the wake word. It is sent ahead of
    the first speech, so words said straight through "Hey Bloop" are heard.
    """
    url = "wss://api.elevenlabs.io/v1/speech-to-text/realtime?" + urlencode({
        "model_id": SCRIBE_MODEL,
        "language_code": "en",      # left to guess, it hears short or muffled words as other languages
        "audio_format": "pcm_16000",
        "commit_strategy": "vad",
        "vad_silence_threshold_secs": str(vad_silence_threshold_secs),
        "vad_threshold": str(VAD_THRESHOLD),
        "min_speech_duration_ms": str(MIN_SPEECH_DURATION_MS),
        "min_silence_duration_ms": str(MIN_SILENCE_DURATION_MS),
    })
    link = None
    opening = asyncio.create_task(connect(url, api_key, events))
    retry_at = 0.0
    retry_secs = RECONNECT_BASE_SECS
    unsent = list(wake_audio)   # the pre-roll, and anything heard while no connection is open
    preroll_frames = None
    heard_secs = 0.0            # mic time: the gate and the tail count audio, not the clock
    loud_at = -GATE_HOLD_SECS
    spoke_up_secs = 0.0         # how long the mic has stayed loud enough to talk over the robot
    spoke_up_at = -math.inf
    speech_waiting = False      # someone spoke, and no connection has taken it yet
    uploading = False
    tail_secs = 0.0             # silence sent since the gate closed
    try:
        async for frame in frames:
            frame_secs = len(frame) / 2 / SAMPLE_RATE
            heard_secs += frame_secs
            if preroll_frames is None:
                preroll_frames = round(PREROLL_SECS / frame_secs)
                keep_frames = preroll_frames + len(unsent)  # the wake audio leads the pre-roll, as in Voice1
            rms = numpy.sqrt(numpy.mean(numpy.frombuffer(frame, dtype=numpy.int16).astype(numpy.float64) ** 2))
            if rms > upload_rms_min:
                loud_at = heard_secs
            spoke_up_secs = spoke_up_secs + frame_secs if rms >= TALK_OVER_RMS_MIN else 0.0
            if spoke_up_secs >= TALK_OVER_SECS:
                spoke_up_at = time.monotonic()
            gate_open = heard_secs - loud_at < GATE_HOLD_SECS

            if opening and opening.done():
                link, opening = opening.result(), None
                if link:
                    retry_secs = RECONNECT_BASE_SECS
                else:
                    retry_at = time.monotonic() + retry_secs
                    retry_secs = min(retry_secs * 2, RECONNECT_MAX_SECS)
            if link and (link.receiver.done() or link.waiting and time.monotonic() - link.heard_at > LOST_INPUT_SECS):
                await close(link, events)
                link = None
            if not link and not opening and time.monotonic() >= retry_at:
                opening = asyncio.create_task(connect(url, api_key, events))

            if link:
                link.spoke_up_at = spoke_up_at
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
                    await send(link, [bytes(len(frame))], usage, commit=tail_secs >= TAIL_SECS)
                else:
                    uploading = False
                unsent.append(frame)
                del unsent[:-keep_frames]
    finally:
        if opening:
            opening.cancel()
            with suppress(asyncio.CancelledError):
                link = link or await opening
        if link:
            await close(link, events)


async def connect(url: str, api_key: str, events: asyncio.Queue) -> Link | None:
    """Open a connection and start hearing from it. None if it will not open right now."""
    try:
        ws = await websockets.connect(url, additional_headers={"xi-api-key": api_key}, ssl=ssl_context())
        try:
            session = json.loads(await ws.recv())
        except BaseException:   # cancelled too: the session can end while this is opening
            await ws.close()
            raise
    except Exception as error:
        log.warning("scribe would not open: %r", error)
        return None
    if session.get("message_type") in ERRORS:
        log.warning("scribe: %s", session)
        await ws.close()
        return None
    link = Link(ws, heard_at=time.monotonic())
    link.receiver = asyncio.create_task(receive(link, events))
    return link


async def receive(link: Link, events: asyncio.Queue) -> None:
    """Turn Scribe's messages into events. Every partial is the whole utterance so far."""
    async for message in link.ws:
        data = json.loads(message)
        kind = data.get("message_type")
        text = (data.get("text") or "").strip()
        link.heard_at = time.monotonic()
        loud = link.heard_at - link.spoke_up_at < LOUD_FOR_SECS
        if kind == "partial_transcript" and text:
            link.waiting = True
            events.put_nowait(("partial", text, link.heard_at, loud))
        elif kind in COMMITS:
            if text:
                events.put_nowait(("commit", text, link.heard_at, loud))
            elif link.waiting:
                events.put_nowait(("lost_input",))
            link.waiting = False
        elif kind in ERRORS:
            log.warning("scribe: %s", data)


async def send(link: Link, frames: list[bytes], usage, commit: bool = False) -> bool:
    """Upload frames in order. False if the connection failed: they stay unsent for the next one."""
    try:
        for frame in frames:
            await link.ws.send(json.dumps({
                "message_type": "input_audio_chunk",
                "audio_base_64": base64.b64encode(frame).decode("ascii"),
                "commit": commit,
                "sample_rate": SAMPLE_RATE,
            }))
            if usage is not None:
                usage.stt_audio_seconds += len(frame) / 2 / SAMPLE_RATE
    except websockets.exceptions.ConnectionClosed as error:
        log.warning("scribe upload failed: %r", error)
        link.receiver.cancel()  # the frame loop sees it ended and opens another
        return False
    return True


async def close(link: Link, events: asyncio.Queue) -> None:
    """End a connection. Words it started on and never committed are lost, and the conversation is told."""
    if link.waiting:
        events.put_nowait(("lost_input",))
    if link.receiver.done() and not link.receiver.cancelled() and link.receiver.exception():
        log.warning("scribe stopped hearing: %r", link.receiver.exception())
    link.receiver.cancel()
    with suppress(Exception):
        await link.ws.close()
