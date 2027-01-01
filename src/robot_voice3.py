#!/usr/bin/env python3
"""Voice3 as a service: waits for the wake word, runs one conversation, waits again.

`listen_for_wakes` owns the ReSpeaker and goes round that loop. `session` puts
the parts of voice3/ together for one conversation and, however it ends, halts.
`watch` looks at the running conversation a few times a second and publishes
what it sees. It never touches it, so the conversation knows nothing about
telemetry.

What outlives a session is kept here: the log of the conversation, for ten
minutes, and the timers, until they ring.
"""

from __future__ import annotations

import argparse
import asyncio
import functools
import json
import os
import signal
import statistics
import time
import wave
from collections import deque
from contextlib import aclosing, suppress
from dataclasses import replace
from pathlib import Path

from openai import AsyncOpenAI

from brain import session
from config.voice2 import (
    DEFAULT_CONFIG_PATH,
    Voice2Config,
    VoiceConfigError,
    load_voice2_config,
    save_voice2_config,
)
from drivers.respeaker import WAKE_MIC_QUEUE_SIZE, ReSpeakerAudio, ReSpeakerDoA, set_mic_board_gain
from drivers.status_leds import StatusLeds
from lib.log import setup_logging
from telemetry.messages import encode_json_line, voice_update
from telemetry.paths import (
    DEFAULT_MOTION_INTENT_SOCKET,
    DEFAULT_NAV_SOCKET,
    DEFAULT_PUBLISH_SOCKET,
    DEFAULT_VOICE_COMMAND_SOCKET,
)
from telemetry.socket_client import publish_message
from voice.doa import DoATracker, to_relative_degrees
from voice.personality import load_personalities, lookup_personality
from voice.wakeword import WakeWordDetector, pcm16_rms
from voice3 import alerts, ears, flash, gaze, model, tools
from voice3.bearing import MicBearing
from voice3.conversation import PERSON_QUIET_SECS, Conversation, Message, opening
from voice3.mouth import ALARM, Mouth
from voice3.recording import SAMPLE_RATE, Recording
from voice3.usage import UsageTotals, cost_snapshot
from voice3.wheels import Wheels

POLL_SECS = 1.0             # how often the config file is read
RETRY_SECS = 5.0            # before trying again after the audio device or wake model fails
LOOK_SECS = 0.05            # how often `watch` looks at the conversation
SESSION_PUBLISH_SECS = 0.2
QUIET_PUBLISH_SECS = 1.0
DIRECTION_POLL_SECS = 0.1   # how often the ReSpeaker is asked where the voice is coming from
DIRECTION_LOG_READINGS = 20 # in a session, the log says what became of the mic's readings, this many at a time: two seconds of them
ENDING_SECS = 2.0           # the longest a session waits for its stops to be sent and Scribe to close
# What Scribe is given of the mic from before the wake: 0.16 s, for a person who runs straight on.
# The wake fires a little after "Hey Bloop" ends, and any more than this has the end of "Bloop" in it.
WAKE_HANDOFF_FRAMES = 2
# Every wake is written to disk with the 2 s of mic before it, to learn what wakes the robot by mistake.
# One that doesn't sound like speech, such as music, is only written: the robot stays asleep.
WAKE_SPEECH_MIN = 0.5
WAKE_CLIP_FRAMES = 25
WAKE_CLIPS_DIR = "/home/pi/.config/robot-pet/wake-clips"
TIMELINE_SECS = 30.0
REMEMBER_SECS = 600.0       # a wake this soon after a session carries on the same conversation
# Without it, something asked just before the end looks like a question still waiting for its answer.
WOKEN_AGAIN = "You went to sleep, and the person woke you again. Nothing asked before this is still being done."
WOKEN_BY_TIMER = "You went to sleep, and a timer you set woke you. Nothing asked before this is still being done."

log = setup_logging("robot-voice")


class Timeline:
    """What the dashboard draws: the last 30 seconds of mic level and events."""

    def __init__(self) -> None:
        self.levels: deque[list] = deque(maxlen=round(TIMELINE_SECS / LOOK_SECS))
        self.events: deque[dict] = deque(maxlen=700)
        self.latencies: deque[int] = deque(maxlen=20)   # heard_at to first sound, in ms
        self.mic_peak = 0           # loudest mic frame since the last look
        self.last_event_at = 0.0
        self.new_session()

    def new_session(self) -> None:
        self.turns: dict = {}       # when each of this session's requests was heard, numbered as they were first seen
        self.marked: set = set()    # (event, request) already on the timeline
        self.phases = {"hearing": False, "thinking": False, "speaking": False}
        self.partial: str | None = None
        self.committed: str | None = None
        self.saying = None          # the last line the robot began to say

    def add(self, kind: str, **details) -> None:
        self.last_event_at = max(time.monotonic(), self.last_event_at + 0.0001)  # the dashboard skips events that share a time
        self.events.append({"type": kind, "t": self.last_event_at, **details})

    def mark(self, kind: str, heard_at: float, **details) -> bool:
        """Something that happens once to the request heard at `heard_at`."""
        if (kind, heard_at) in self.marked:
            return False
        self.marked.add((kind, heard_at))
        self.add(kind, turn_id=self.turns.setdefault(heard_at, len(self.turns) + 1), **details)
        return True

    def hear(self, kind: str, text: str) -> None:
        """Something from Scribe, as the conversation takes it."""
        self.partial = text if kind == "partial" else None
        if kind == "commit":
            self.committed = text
        self.add(kind, text=text)

    def look(self, conversation: Conversation) -> None:
        """Note what changed in the conversation since the last look."""
        mouth = conversation.mouth
        self.levels.append([time.monotonic(), self.mic_peak])
        self.mic_peak = 0
        self.enter(hearing=bool(conversation.person_since), thinking=bool(conversation.asking), speaking=mouth.sounding())
        if conversation.asking:
            self.mark("turn_start", conversation.reply.heard_at)
        for line in mouth.lines:
            self.mark("turn_first_token", line.heard_at)    # its first sentence: the first text the mouth can use
        if mouth.sounding() and mouth.lines[0] is not self.saying:
            self.saying = mouth.lines[0]
            self.add("assistant", turn_id=self.turns[self.saying.heard_at], text=self.saying.text)
            if self.mark("assistant_start", self.saying.heard_at):   # the first sound of the answer
                self.latencies.append(round((self.saying.began_at - self.saying.heard_at) * 1000))

    def enter(self, **phases: bool) -> None:
        for name, on in phases.items():
            if on != self.phases[name]:
                self.add("phase", name=name, on=on)
        self.phases = phases

    def snapshot(self) -> dict:
        now = time.monotonic()
        return {
            "ref": now,
            "horizon_secs": TIMELINE_SECS,
            "levels": [level for level in self.levels if level[0] > now - TIMELINE_SECS],
            "events": [event for event in self.events if event["t"] > now - TIMELINE_SECS],
            "latency": {
                "last": {"input_to_audio_ms": self.latencies[-1]} if self.latencies else None,
                "median_input_to_audio_ms": round(statistics.median(self.latencies)) if self.latencies else None,
            },
        }


class RobotVoice3Service:
    def __init__(self, config_path: str, telemetry_socket: str, command_socket: str,
                 motion_socket: str, nav_socket: str) -> None:
        self.brain = self.brain_task = None
        self.engine = "voice3"
        self.config_path = config_path
        self.telemetry_socket = telemetry_socket
        self.command_socket = command_socket
        self.motion_socket = motion_socket
        self.nav_socket = nav_socket
        self.config = Voice2Config()
        self.personalities = load_personalities()
        self.usage = UsageTotals()
        self.leds = StatusLeds()
        self.direction = DoATracker()                       # where the person's voice last came from
        self.direction_reader: ReSpeakerDoA | None = None
        self.bearing = MicBearing()
        self.audio: ReSpeakerAudio | None = None            # the mic board, open while voice is on
        self.words_at = 0.0                                 # when Scribe last heard words, or the wake word was said
        self.half_heard_at = 0.0                            # when it last heard part of a sentence that has not ended yet
        self.timeline = Timeline()
        self.recording = Recording()                        # stays empty unless the dashboard's switch is on
        self.api_errors = {}
        self.last_warning = {}
        self.error: str | None = None
        self.detector: WakeWordDetector | None = None       # loaded and usable while voice is on
        self.armed = False                                  # waiting for the wake word right now
        self.conversation: Conversation | None = None       # the session under way
        self.log: list = []                                 # what was heard, said and done, kept from one session to the next
        self.session_ended_at = 0.0
        self.timers: list[dict] = []                        # set by the model, and kept here so they outlive its session
        self.todos: list[dict] = []                         # the model's to-do list, kept for as long as the log is
        self.pictures: dict[int, list] = {}                 # the pictures the camera took, kept for as long as the log is
        self.talk_now = asyncio.Event()
        self.end_now = asyncio.Event()

    async def run(self, stop_event: asyncio.Event) -> None:
        """Follow the config file: voice is on, off, or started again with new settings."""
        commands = await self.open_command_socket()
        stopping = asyncio.create_task(stop_event.wait())
        watching = asyncio.create_task(self.watch())
        following = asyncio.create_task(self.follow_voice())
        voice = None
        try:
            while not stop_event.is_set():
                try:
                    config = load_voice2_config(self.config_path)
                    if not config.wake_word_enabled:
                        self.error = None
                except (VoiceConfigError, OSError) as exc:
                    config = Voice2Config()     # voice stays off until the file can be read
                    self.error = str(exc)
                # these change without starting again
                live = {"personality": "", "max_steps": 1, "max_minutes": 1.0, "record_conversations": False,
                        "follow_speaker": True}
                if voice and replace(config, **live) != replace(self.config, **live):
                    await end(voice)
                    voice = None
                self.config = config
                if self.conversation:
                    self.brief(self.conversation)
                if config.wake_word_enabled and not voice:
                    voice = asyncio.create_task(self.keep_listening())
                await asyncio.wait([stopping, watching], timeout=POLL_SECS, return_when=asyncio.FIRST_COMPLETED)
                if self.brain_task and self.brain_task.done():
                    self.brain_task.result()
                if watching.done():
                    watching.result()   # it only ends by failing
        finally:
            if voice:
                await end(voice)
            if self.brain_task and not self.brain_task.done():
                await end(self.brain_task)
            await end(watching)
            await end(following)
            stopping.cancel()
            self.config = replace(self.config, wake_word_enabled=False)
            self.publish()
            if commands:
                commands.close()
                Path(self.command_socket).unlink(missing_ok=True)

    async def keep_listening(self) -> None:
        while True:
            try:
                await self.listen_for_wakes()
            except Exception as exc:
                log.exception("voice failed")
                self.error = str(exc)
            await asyncio.sleep(RETRY_SECS)

    async def listen_for_wakes(self) -> None:
        """Own the ReSpeaker: wait for the wake word, hold a session, and wait again."""
        config = self.config
        if not Path(config.wake_chime_path).is_file():
            raise FileNotFoundError(f"Chime WAV not found: {config.wake_chime_path}")
        detector = WakeWordDetector(config.wake_word_model_path, config.wake_threshold, config.wake_debounce_secs,
                                    config.wake_rms_gate_min)
        log.info("wake model loaded: %s", detector.load())
        audio = ReSpeakerAudio(
            input_device=config.input_device,
            output_device=config.output_device,
            sample_rate=config.sample_rate,
            capture_channels=config.capture_channels,
            capture_channel_index=config.capture_channel_index,
            output_channels=config.output_channels,
            input_gain=config.input_gain,
            output_gain=config.output_gain,
        )
        await asyncio.to_thread(set_mic_board_gain, config.mic_board_gain)
        await audio.start_io(asyncio.Event())
        try:
            self.detector, self.audio = detector, audio
            self.error = None
            while True:
                wake_audio = await self.wait_for_wake(audio)
                if not (os.environ.get("ELEVENLABS_API_KEY") and os.environ.get("OPENAI_API_KEY")):
                    self.error = "Missing ELEVENLABS_API_KEY or OPENAI_API_KEY"
                    await play_chime(audio, str(alerts.AUDIO / "key.wav"))
                    continue
                self.error = None
                try:
                    await self.session(audio, wake_audio)
                except Exception as exc:
                    log.exception("the session failed")
                    self.error = str(exc)
                await play_chime(audio, config.session_end_chime_path)
                detector.reset()    # what it last heard is from before the session
        finally:
            self.detector = self.audio = None
            await audio.stop_io()

    async def wait_for_wake(self, audio) -> list[bytes]:
        """Wait for the wake word, the dashboard's talk now, or a timer. Returns the mic audio around the wake word, if that was it."""
        recent: deque[bytes] = deque(maxlen=WAKE_CLIP_FRAMES)
        self.talk_now.clear()
        self.armed = True
        try:
            async with aclosing(audio.mic_frames(queue_size=WAKE_MIC_QUEUE_SIZE, warn_on_drop=False)) as frames:
                async for frame in frames:
                    recent.append(frame)
                    if self.talk_now.is_set() or self.timer_went_off():
                        return []
                    if self.detector.check(frame):
                        speech = self.detector.speech_score(list(recent))
                        verdict = "detected" if speech >= WAKE_SPEECH_MIN else "rejected"
                        log.info("wake %s score=%.4f speech=%.2f", verdict, self.detector.last_score, speech)
                        save_wake_clip(b"".join(recent), self.detector.last_score, speech, verdict)
                        if verdict == "detected":
                            return list(recent)[-WAKE_HANDOFF_FRAMES:]
        finally:
            self.armed = False
        raise RuntimeError("the mic stopped")

    async def session(self, audio, wake_audio: list[bytes]) -> None:
        """One conversation, from the wake word until goodbye, the dashboard's end, or a long silence.

        It ends in a halt, except after a silence: nothing of its own is moving then, and a halt would
        end a trip started from the dashboard.
        """
        self.end_now.clear()
        self.personalities = load_personalities()
        self.timeline.new_session()
        client = AsyncOpenAI()
        events = asyncio.Queue()
        if time.monotonic() - self.session_ended_at > REMEMBER_SECS:
            self.log.clear()
            self.todos.clear()
            if self.brain:
                self.brain.expire_chat()
            else:
                self.pictures.clear()
        fresh = not self.log
        if not fresh:
            self.log.append(Message("developer", WOKEN_BY_TIMER if self.timer_went_off() else WOKEN_AGAIN))
        mouth = Mouth(audio, self.synthesize)
        wheels = Wheels(self.motion_socket, self.nav_socket)
        think = functools.partial(model.reply, client, self.config.openai_model, self.usage)
        conversation = Conversation(events, mouth, wheels, think, self.note, self.log, "")
        conversation.timers = self.timers       # it rings them, and the model sets and cancels them
        conversation.todos = self.todos
        conversation.pictures = self.pictures
        conversation.direction = self.direction
        conversation.think_job = functools.partial(model.reply, client, model.JOB_MODEL, self.usage)
        conversation.search = functools.partial(model.search, client, self.config.openai_model, self.usage)
        conversation.summarise = functools.partial(model.summary, client, self.config.openai_model, self.usage)
        self.brief(conversation)
        if self.engine != "voice3":
            if not self.brain:
                variant = self.engine
                if variant == "monitor" and not os.environ.get("JEV_API_KEY"):
                    variant = "plain"
                self.brain = session.create(variant, self.note)
                self.brain_task = asyncio.create_task(self.brain.run())
            conversation.connected = False
            session.attach(self.brain, conversation)
        self.conversation = conversation
        if self.engine == "monitor" and not self.brain.monitor:
            self.note("api_error", provider="Jev", reason="authentication failed")
        if self.config.record_conversations:
            self.recording.start(wake_audio, 0)
        chime = asyncio.create_task(play_chime(audio, self.config.wake_chime_path if wake_audio else None))
        tasks = [
            asyncio.create_task(mouth.run()),
            asyncio.create_task(ears.listen(self.metered(audio.mic_frames(), mouth), events, os.environ["ELEVENLABS_API_KEY"],
                                            self.config.vad_silence_threshold_secs, self.usage, wake_audio,
                                            self.config.mic_board_gain)),
            asyncio.create_task(self.wait_for_end(conversation)),
        ]
        if wake_audio:
            self.words_at = time.monotonic()
        if self.config.follow_speaker:
            tasks.append(asyncio.create_task(gaze.follow_speaker(self.direction, lambda: self.words_at, conversation.working)))
        idle = False
        try:
            if fresh:   # the ears are open by now: the person may be talking already, and this asks the robot where it is
                self.log.append(await opening(self.timers))
            tasks.append(asyncio.create_task(conversation.run()))
            done, _ = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
            for task in done:
                why = task.result()     # raises if a part failed
                log.info("session over: %s", why)
                idle = why == "idle"
        finally:
            for task in tasks:
                task.cancel()
            if not idle:
                wheels.halt(time.monotonic())
            if self.brain:
                self.brain.detach()
            self.error = conversation.error or mouth.error
            self.conversation = None
            self.session_ended_at = time.monotonic()
            self.timeline.enter(hearing=False, thinking=False, speaking=False)
            # A face the model set to last is not left on a sleeping robot.
            neutral = asyncio.create_task(tools.set_expression("neutral", None))
            await asyncio.wait([chime, neutral, *tasks, *wheels.stop_sends], timeout=ENDING_SECS)
            if self.config.record_conversations:
                self.recording.note("log", conversation.render()[1:])   # as the model would next be shown it

    def brief(self, conversation: Conversation) -> None:
        """The personality and the limits can change in the middle of a session. They reach its next answer."""
        _name, _voice_id, prose = lookup_personality(self.config.personality, self.personalities)
        conversation.prompt = f"{model.PROMPT}\n{prose}"
        conversation.max_steps, conversation.max_minutes = self.config.max_steps, self.config.max_minutes
        if conversation.brain:
            session.brief(conversation)

    async def synthesize(self, text: str):
        _name, voice_id, _prose = lookup_personality(self.config.personality, self.personalities)
        try:
            async for pcm in flash.synthesize(text, os.environ["ELEVENLABS_API_KEY"], voice_id, self.usage):
                yield pcm
        except Exception as error:
            reason = alerts.reason(error)
            self.note("api_error", provider="ElevenLabs voice", reason=reason)
            raise RuntimeError(reason) from None

    def api_warning(self, provider, reason):
        """Keep the latest fault per service visible, but don't speak every retry."""
        self.api_errors[provider] = f"{time.strftime('%H:%M:%S')} {provider} — {reason}"
        if not self.conversation:
            return
        clip = {"Jev": "jev", "Jev fallback": "fallback", "ElevenLabs hearing": "hearing",
                "ElevenLabs voice": "voice"}.get(provider, "openai")
        now = time.monotonic()
        if now - self.last_warning.get((clip, reason), -60) < 60:
            return
        self.last_warning[clip, reason] = now
        log.warning("%s: %s", provider, reason)
        try:
            text, pcm = alerts.recording(clip, reason)
        except (OSError, wave.Error, EOFError) as error:
            log.warning("Cannot play local warning: %s", error)
            return
        line = self.conversation.mouth.say(text, now, priority=ALARM)
        line.sound = pcm
        line.synthesized = True

    def note(self, kind: str, **details) -> None:
        """What the conversation says is happening goes on the timeline, and into the recording if the switch is on."""
        if kind == "judgment_failed":
            self.api_warning("Jev", details["reason"])
        elif kind == "jev_fallback":
            self.api_warning("Jev fallback", "two failed checks, continuing without Jev")
        elif kind == "api_error":
            self.api_warning(details["provider"], details["reason"])
        if kind in ("partial", "commit"):
            self.timeline.hear(kind, details["text"])
            self.words_at = time.monotonic()
            self.half_heard_at = self.words_at if kind == "partial" else 0.0
        if kind in ("stop", "tool"):
            self.timeline.add(kind, text=details.get("name"))
        if self.config.record_conversations:
            self.recording.note(kind, details)

    async def metered(self, frames, mouth: Mouth):
        """The mic, with its level noted on the way past, and recorded if the switch is on."""
        async for frame in frames:
            self.timeline.mic_peak = max(self.timeline.mic_peak, pcm16_rms(frame))
            if self.config.record_conversations:
                self.recording.add(frame, mouth.sounding())
            yield frame

    def timer_went_off(self) -> bool:
        return any(timer["rings_at"] <= time.time() for timer in self.timers)

    async def wait_for_end(self, conversation: Conversation) -> str:
        """Return why the session should end, once it should.

        It goes idle when the robot has said and done nothing for a while. Words it left alone do not count,
        so a television cannot keep it awake. It never goes idle in the middle of a sentence or of an answer.
        """
        active_at = time.monotonic()
        while not self.end_now.is_set():
            await asyncio.sleep(LOOK_SECS)
            now = time.monotonic()
            if conversation.gone():
                return "goodbye"
            brain = conversation.brain
            working = brain and (brain.pending or conversation.working())
            if conversation.mouth.lines or conversation.running or working:
                active_at = now
            elif (not conversation.busy() and now - self.half_heard_at > PERSON_QUIET_SECS
                    and 0 < self.config.session_idle_secs < now - active_at):
                return "idle"
        return "ended from the dashboard"

    async def follow_voice(self) -> None:
        """Keep up with where the person's voice comes from, while voice is on. The robot's own voice does not count.

        The mic board says whether someone is speaking, and the angle is worked out here from its four microphones.
        """
        working = True
        readings: deque[tuple] = deque(maxlen=DIRECTION_LOG_READINGS)   # what stood in the way of each, for the log
        while True:
            await asyncio.sleep(DIRECTION_POLL_SECS if working else RETRY_SECS)
            if not self.audio:
                continue
            heard = await asyncio.to_thread(self.bearing.hear, self.audio.raw_mics)
            try:
                self.direction_reader = self.direction_reader or await asyncio.to_thread(ReSpeakerDoA.open)
                reading = await asyncio.to_thread(self.direction_reader.read)
            except Exception as exc:
                if working:
                    log.warning("no voice direction from the ReSpeaker: %s", exc)
                self.direction_reader, working = None, False
                continue
            working = True
            # The robot's own sounds do not count: its voice, and its head's servos, which are right beside the microphones.
            around = await tools.snapshot()
            head_moving = bool(around and tools.part(around, "head", "head", "moving").get("moving"))
            bloop_speaking = self.conversation is not None and self.conversation.mouth.sounding()
            robot_speaking = head_moving or bloop_speaking
            if robot_speaking:
                self.bearing.fit.fill(0)    # what it added up is the robot's own sound, and would point at it once it stops
            angle_before = self.direction.stable_angle
            if heard is None:   # nothing stood out from the room, so this is not a voice to turn to
                self.direction.update(replace(reading, speech_detected=False), time.monotonic(), robot_speaking)
            else:
                self.direction.update(replace(reading, angle_degrees=heard), time.monotonic(), robot_speaking)
            if self.direction.stable_angle != angle_before:
                log.info(
                    "a voice at %+d degrees, left of ahead; the board's own angle says %+d",
                    to_relative_degrees(self.direction.stable_angle), to_relative_degrees(reading.angle_degrees),
                )
            readings.append((head_moving, bloop_speaking, heard is not None, reading.speech_detected, reading.focused_speech))
            if self.conversation is not None and len(readings) == DIRECTION_LOG_READINGS:
                log.info(
                    "of the mic's last %d readings: %d with the head moving, %d with Bloop speaking, %d louder than the room, "
                    "%d the board called speech, %d in its voice beams. The newest direction is %.1f seconds old",
                    len(readings), *(sum(column) for column in zip(*readings)), time.monotonic() - self.direction.stable_at,
                )
                readings.clear()

    async def watch(self) -> None:
        """Look at the conversation, and publish often enough for the dashboard to follow it."""
        published_at, published_status = 0.0, None
        while True:
            if self.conversation:
                self.timeline.look(self.conversation)
            wait = SESSION_PUBLISH_SECS if self.conversation else QUIET_PUBLISH_SECS
            if self.status() != published_status or time.monotonic() - published_at >= wait:
                published_at, published_status = time.monotonic(), self.status()
                self.publish()
            await asyncio.sleep(LOOK_SECS)

    def status(self) -> str:
        if self.conversation:
            if self.conversation.person_since:
                return "hearing"
            if self.conversation.mouth.sounding():
                return "speaking"
            return "thinking" if self.conversation.asking else "listening"
        if self.detector:
            return "waiting"
        if self.error:
            return "error"
        return "starting" if self.config.wake_word_enabled else "disabled"

    def publish(self) -> None:
        config, conversation, detector = self.config, self.conversation, self.detector
        status = self.status()
        voice_on = config.wake_word_enabled
        self.leds.update(voice_on=voice_on, stt_active=status == "hearing", llm_active=status == "thinking")
        publish_message(self.telemetry_socket, voice_update(
            enabled=voice_on,
            status=status,
            input_device=config.input_device,
            output_device=config.output_device,
            sample_rate=config.sample_rate,
            capture_channels=config.capture_channels,
            capture_channel_index=config.capture_channel_index,
            input_gain=config.input_gain,
            output_gain=config.output_gain,
            assistant_speaking=status == "speaking",
            partial_transcript=self.timeline.partial if conversation else None,
            last_committed_transcript=self.timeline.committed if conversation else None,
            last_assistant_text=self.timeline.saying.text if conversation and self.timeline.saying else None,
            last_error=conversation.error or conversation.mouth.error if conversation else self.error,
            api_errors=list(self.api_errors.values()),
            wake_word_enabled=voice_on,
            wake_threshold=config.wake_threshold if voice_on else None,
            wake_last_score=detector.last_score if detector else None,
            wake_fire_count=detector.fire_count if detector else None,
            wake_last_fire_at=detector.last_fire_at if detector else None,
            personality=config.personality,
            timeline=self.timeline.snapshot(),
            cost=cost_snapshot(self.usage),
            doa={"connected": self.direction_reader is not None, **tools.speaker_direction(self.direction)},
            faces_wanted=conversation is not None and config.follow_speaker,
        ))

    async def open_command_socket(self) -> asyncio.AbstractServer | None:
        try:
            Path(self.command_socket).parent.mkdir(parents=True, exist_ok=True)
            Path(self.command_socket).unlink(missing_ok=True)
            return await asyncio.start_unix_server(self.answer_command, self.command_socket)
        except OSError as exc:
            log.warning("voice command socket disabled: %s", exc)
            return None

    async def answer_command(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        try:
            message = json.loads(await reader.readline())
            reason = self.obey(message) if isinstance(message, dict) else "invalid_payload"
        except ValueError:
            message, reason = None, "invalid_json"
        reply = {"ok": True, "accepted": reason is None, "reason": reason}
        if message == {"cmd": "grab_recording"}:    # the audio follows the reply
            writer.write(encode_json_line(reply | self.recording.description()) + self.recording.audio())
        else:
            writer.write(encode_json_line(reply))
        with suppress(OSError):
            await writer.drain()
        writer.close()

    def obey(self, message: dict) -> str | None:
        """Do what the dashboard asked. Returns the reason if it cannot be done now."""
        log.info("command %s", message)
        match message.get("cmd"):
            case "talk_now":
                if self.conversation:
                    return "session_already_active"
                if not self.armed:
                    return "not_armed"
                self.talk_now.set()
            case "end_session":
                if not self.conversation:
                    return "no_active_session"
                self.end_now.set()
            case "set_personality":
                if message.get("name") not in self.personalities:
                    return "unknown_personality"
                self.config = replace(self.config, personality=message["name"])
                if self.conversation:
                    self.brief(self.conversation)
                try:
                    save_voice2_config(self.config, self.config_path)
                except OSError as exc:
                    log.warning("could not save the personality: %s", exc)
            case "grab_recording":
                pass    # answer_command sends it
            case _:
                return "unknown_cmd"
        return None


async def play_chime(audio, path: str | None) -> None:
    if path is None:
        return
    try:
        await audio.play_wav(path)
    except Exception as exc:
        log.warning("chime failed: %s", exc)


def save_wake_clip(audio: bytes, score: float, speech: float, verdict: str) -> None:
    """Named by when it was heard, its wake and speech scores, and the verdict: 2026-12-22-073610-0.52-0.09-rejected.wav."""
    path = Path(WAKE_CLIPS_DIR) / f"{time.strftime('%Y-%m-%d-%H%M%S')}-{score:.2f}-{speech:.2f}-{verdict}.wav"
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        with wave.open(str(path), "wb") as wav:
            wav.setnchannels(1)
            wav.setsampwidth(2)
            wav.setframerate(SAMPLE_RATE)
            wav.writeframes(audio)
    except OSError:
        log.exception("the wake clip was not saved")    # a full disk must not stop the robot waking


async def end(task: asyncio.Task) -> None:
    task.cancel()
    with suppress(asyncio.CancelledError):
        await task


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Robot voice assistant service, Voice3.")
    parser.add_argument("--engine", choices=("voice3", "plain", "monitor"), default="voice3")
    parser.add_argument("--config", default=DEFAULT_CONFIG_PATH)
    parser.add_argument("--telemetry-socket", default=DEFAULT_PUBLISH_SOCKET)
    parser.add_argument("--command-socket", default=DEFAULT_VOICE_COMMAND_SOCKET)
    parser.add_argument("--motion-intent-socket", default=DEFAULT_MOTION_INTENT_SOCKET)
    parser.add_argument("--nav-socket", default=DEFAULT_NAV_SOCKET)
    return parser


async def run_service(args: argparse.Namespace) -> None:
    stop_event = asyncio.Event()
    for signum in (signal.SIGTERM, signal.SIGINT):
        asyncio.get_running_loop().add_signal_handler(signum, stop_event.set)
    service = RobotVoice3Service(args.config, args.telemetry_socket, args.command_socket,
                                 args.motion_intent_socket, args.nav_socket)
    service.engine = args.engine
    await service.run(stop_event)


if __name__ == "__main__":
    asyncio.run(run_service(build_parser().parse_args()))
