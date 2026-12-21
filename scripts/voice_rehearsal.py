#!/usr/bin/env python3
"""Play recorded speech to a voice engine, with the real providers and a fake robot, and time the answers.

    .venv/bin/python scripts/voice_rehearsal.py --engine voice1
    .venv/bin/python scripts/voice_rehearsal.py --engine voice2 [--no-drafts] [--scene judgment]

Keys come from the environment (ELEVENLABS_API_KEY, OPENAI_API_KEY). The speech
is the synthetic WAVs that scripts/voice2_capture.py makes. The robot is the test
sim's fake motion and nav sockets on temporary paths, so nothing here can move a
wheel. The engine's settings are a copy of the Pi's:

    ssh pi@robot-pi.local cat .config/robot-pet/voice.json > data/voice2-rehearsal/voice.json

Each run writes its events, a stereo WAV (the person on the left, the robot on
the right) and a summary into its own folder under data/voice2-rehearsal/.

Every time is taken on this computer, so the network is this computer's, not
the Pi's. Latency runs from the end of the person's last word, as fed to the
engine, to the first robot sample handed to the loudspeaker.
"""

from __future__ import annotations

import argparse
import asyncio
import dataclasses
import functools
import io
import json
import os
import sys
import time
import wave
from pathlib import Path

import numpy

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "tests"))

from openai import AsyncOpenAI

from voice.personality import load_personalities, lookup_personality
from voice2_capture import SAMPLE_RATE, SPEECH_DIR, read_wav, speech_end_secs
from voice2_sim import FakeRobot

REHEARSAL_DIR = ROOT / "data" / "voice2-rehearsal"
FRAME_SAMPLES = 1280        # the mic block size the ReSpeaker driver hands out
MOVE_SECS = 1.5             # how long every fake move takes
QUIET_SECS = 3.0            # the robot is done once it has been quiet and idle this long
STEP_TIMEOUT_SECS = 45.0
TALK_OVER_AFTER_SECS = 1.5  # how long the robot talks before the person talks over it
ARRIVE = "(the trip arrives)"

# A step is one prompt. A pair means: say the first, and once the robot has been answering
# for a moment, say the second over it. A third item is how long that moment is.
SCENES = {
    # The ten comparison prompts from the verification plan, in order.
    "baseline": [
        "battery_en", "battery_fr", "joke_en", "joke_fr", "weather", "turn_left",
        "turn_left_look", "kitchen_no_office", "quiet_battery", ("moon", "battery_en"),
    ],
    "judgment": [
        "kitchen", ("weather", "hang_on", 0.3), "how_far_is_it", "dont_tell_me", ARRIVE, "temperature_again",
    ],
    "talk_over": [("rainbow", "mm_hmm", 6.0), ("rainbow", "actually_wait", 6.0)],
    "stops": [
        ("rainbow", "stop_talking", 3.0), "kitchen", ("rainbow", "stop_talking", 3.0), "stop",
        "kitchen", "stop_stop_stop", "kitchen", "arrete",
    ],
    "sustained": [
        "battery_en", "kitchen", ("weather", "what_time", 0.3), "how_far_is_it", ("moon", "be_quiet"), "joke_fr",
        "turn_left", "office_instead", ("rainbow", "actually_wait"), "how_far_is_it", "dont_tell_me", ARRIVE,
        "what_time", "kitchen_no_office", "battery_fr", ("joke_en", "stop_talking"), "stop", "temperature_again",
        ("weather", "battery_en", 0.3), "joke_en", "quiet_battery", ("moon", "what_time"), "au_revoir",
    ],
}


class Noted(list):
    """A list that also notes each thing added to it."""

    def __init__(self, note):
        self.note = note

    def append(self, message):
        super().append(message)
        self.note("robot_got", message=message)


class Room:
    """The mic and the loudspeaker. The mic hears silence until the rehearsal speaks; the loudspeaker plays in real time."""

    def __init__(self):
        self.started = None         # the loop time of the mic's first sample
        self.mic_sent = 0           # samples handed to the engine so far
        self.to_say = numpy.zeros(0, dtype=numpy.int16)
        self.mic = []               # every frame the engine heard, for the WAV
        self.sounds = []            # (start, samples) the loudspeaker played, or will play unless it is cleared
        self.playing_until = 0.0
        self.playback_id = 0

    def say(self, samples):
        """Queue speech for the mic. Returns the loop time its first sample is heard."""
        heard_from = self.mic_sent + len(self.to_say)
        self.to_say = numpy.concatenate([self.to_say, samples])
        return self.started + heard_from / SAMPLE_RATE

    async def mic_frames(self, stop_event):
        loop = asyncio.get_running_loop()
        self.started = loop.time()
        while not stop_event.is_set():
            frame = numpy.zeros(FRAME_SAMPLES, dtype=numpy.int16)
            spoken = self.to_say[:FRAME_SAMPLES]
            frame[:len(spoken)] = spoken
            self.to_say = self.to_say[FRAME_SAMPLES:]
            self.mic.append(frame)
            self.mic_sent += FRAME_SAMPLES
            # A block is ready once its last sample has been spoken, as on the real device.
            await asyncio.sleep(max(0.0, self.started + self.mic_sent / SAMPLE_RATE - loop.time()))
            yield frame.tobytes()

    async def begin_playback(self):
        self.playback_id += 1
        return self.playback_id

    async def write_output(self, pcm):
        start = max(asyncio.get_running_loop().time(), self.playing_until)
        samples = numpy.frombuffer(pcm, dtype=numpy.int16)
        self.sounds.append((start, samples))
        self.playing_until = start + len(samples) / SAMPLE_RATE

    async def end_playback(self, playback_id, drain=True):
        if not drain:
            self.stop_playback_now()
        elif playback_id == self.playback_id:
            await asyncio.sleep(max(0.0, self.playing_until - asyncio.get_running_loop().time()))

    def stop_playback_now(self):
        """Clear the loudspeaker: whatever it hasn't played yet is never heard."""
        now = asyncio.get_running_loop().time()
        self.sounds = [(start, samples[:max(0, int((now - start) * SAMPLE_RATE))]) for start, samples in self.sounds]
        self.playing_until = min(self.playing_until, now)

    def audible(self):
        """When the robot could be heard, as (start, end) spans."""
        spans = []
        for start, samples in self.sounds:
            end = start + len(samples) / SAMPLE_RATE
            if not len(samples):
                continue
            if spans and start - spans[-1][1] < 0.05:
                spans[-1][1] = end
            else:
                spans.append([start, end])
        return spans

    def wav(self):
        """The run as a stereo WAV: the person on the left, the robot on the right."""
        person = numpy.concatenate(self.mic) if self.mic else numpy.zeros(0, dtype=numpy.int16)
        robot = numpy.zeros(len(person), dtype=numpy.int16)
        for start, samples in self.sounds:
            at = int((start - self.started) * SAMPLE_RATE)
            heard = samples[:max(0, len(robot) - at)]
            robot[at:at + len(heard)] = heard
        buffer = io.BytesIO()
        with wave.open(buffer, "wb") as out:
            out.setnchannels(2)
            out.setsampwidth(2)
            out.setframerate(SAMPLE_RATE)
            out.writeframes(numpy.column_stack([person, robot]).tobytes())
        return buffer.getvalue()


def speech_start_secs(samples):
    """Where the first word starts: the start of the first 20 ms window that isn't near silence."""
    window = SAMPLE_RATE // 50
    for index in range(0, len(samples) - window, window):
        if numpy.sqrt(numpy.mean(samples[index:index + window].astype(numpy.float64) ** 2)) > 300:
            return index / SAMPLE_RATE
    return 0.0


def camera_jpeg():
    """A made-up room for "tell me what you see": a red ball and a blue box on a grey floor."""
    from PIL import Image, ImageDraw

    image = Image.new("RGB", (640, 480), (225, 215, 195))
    draw = ImageDraw.Draw(image)
    draw.rectangle((0, 300, 640, 480), fill=(130, 130, 135))
    draw.ellipse((160, 300, 260, 400), fill=(210, 30, 30))
    draw.rectangle((380, 260, 520, 390), fill=(40, 70, 190))
    buffer = io.BytesIO()
    image.save(buffer, format="JPEG")
    return buffer.getvalue()


async def finish_moves(robot):
    """The fake motors: every move ends by itself after MOVE_SECS."""
    loop = asyncio.get_running_loop()
    running, started = None, 0.0
    while True:
        if robot.move_end is not running and not robot.move_end.done():
            running, started = robot.move_end, loop.time()
        if running is robot.move_end and not running.done() and loop.time() - started >= MOVE_SECS:
            running.set_result({"ok": True, "result": "completed"})
        await asyncio.sleep(0.05)


class Rehearsal:
    def __init__(self, engine, config_path, folder, drafts=True):
        self.engine = engine
        self.drafts = drafts
        self.config_path = config_path
        self.folder = folder
        self.room = Room()
        self.robot = FakeRobot()
        self.status = {}
        self.events = []        # (loop time, what happened)

    def note(self, kind, **details):
        self.events.append((asyncio.get_running_loop().time(), {"kind": kind, **details}))

    def on_status(self, update):
        self.status.update(update)
        for key in ("last_committed_transcript", "last_assistant_text", "last_error"):
            if update.get(key):
                self.note(key, text=update[key])

    def on_event(self, event):
        if event.get("type") != "audio_activity":
            self.note(event["type"], **{key: value for key, value in event.items() if key not in ("type", "t")})

    def busy(self):
        if self.engine == "voice2":
            return self.session.busy()
        return self.status.get("status") in ("thinking", "speaking") or bool(self.status.get("assistant_working"))

    async def start_voice1(self):
        from config.voice import load_voice_config
        from control.motion_intent import MOTION_INTENT_CLIENT_TIMEOUT_SECONDS, request_motion_intent
        from robot_nav import request_nav
        from voice.session import VoiceSession

        config = load_voice_config(str(self.config_path))
        telemetry = json.loads((REHEARSAL_DIR / "telemetry.json").read_text())
        jpeg = camera_jpeg()
        motion_socket, nav_socket = self.robot.motion_socket, self.robot.nav_socket
        self.session = VoiceSession(
            config,
            os.environ["ELEVENLABS_API_KEY"],
            AsyncOpenAI(api_key=os.environ["OPENAI_API_KEY"]),
            self.on_status,
            audio=self.room,
            event_callback=self.on_event,
            motion_intent_caller=lambda tool, **params: request_motion_intent(
                motion_socket, tool, timeout=MOTION_INTENT_CLIENT_TIMEOUT_SECONDS, **params
            ),
            nav_caller=lambda cmd, **params: request_nav(nav_socket, cmd, **params),
            camera_snapshot_caller=lambda: jpeg,
            robot_inspection_caller=lambda: {**telemetry, "time": time.time()},
            personalities=load_personalities(),
        )
        self.session.set_personality(config.personality)
        await self.session.start()
        return config

    async def start_voice2(self):
        from config.voice2 import load_voice2_config

        config = load_voice2_config(str(self.config_path))
        self.session = Voice2Run(self, config)
        return config

    async def run(self, steps):
        loop = asyncio.get_running_loop()
        await self.robot.start(str(self.folder))
        for path in (self.robot.motion_socket, self.robot.nav_socket):
            if path.startswith("/run/robot-pet"):
                raise SystemExit(f"refusing a real robot socket: {path}")
        self.robot.sent = Noted(self.note)
        motors = asyncio.create_task(finish_moves(self.robot))
        config = await (self.start_voice1() if self.engine == "voice1" else self.start_voice2())
        while self.room.started is None:
            await asyncio.sleep(0.01)
        await asyncio.sleep(1.0)

        results = []
        try:
            for step in steps:
                if step == ARRIVE:
                    self.robot.goal = {**(self.robot.goal or {}), "state": "arrived"}
                    results.append(await self.step(None, None))
                else:
                    first, over, after = (*step, TALK_OVER_AFTER_SECS)[:3] if isinstance(step, tuple) else (step, None, 0)
                    results.append(await self.step(first, over, after))
                print(format_result(results[-1]), flush=True)
        finally:
            await self.session.stop()
            motors.cancel()
            self.robot.close()
        return config, results

    async def step(self, name, over, talk_over_after=0):
        """Say one prompt, and maybe a second over the answer, then wait until the robot is done."""
        loop = asyncio.get_running_loop()
        samples = read_wav(SPEECH_DIR / f"{name}.wav") if name else numpy.zeros(FRAME_SAMPLES, dtype=numpy.int16)
        name = name or ARRIVE
        said_at = self.room.say(samples)
        speech_end = said_at + speech_end_secs(samples)
        self.note("said", name=name, speech_end=speech_end)
        result = {"name": name, "said_at": said_at, "speech_end": speech_end, "sent": len(self.robot.sent)}
        if self.engine == "voice2":
            result["record"] = len(self.session.conversation.record)
        deadline = loop.time() + STEP_TIMEOUT_SECS
        if over:
            while not self.sounding_after(speech_end) and loop.time() < deadline:
                await asyncio.sleep(0.02)
            await asyncio.sleep(talk_over_after)
            over_samples = read_wav(SPEECH_DIR / f"{over}.wav")
            over_at = self.room.say(over_samples)
            result["over"] = {
                "name": over,
                "onset": over_at + speech_start_secs(over_samples),
                "speech_end": over_at + speech_end_secs(over_samples),
            }
            self.note("said", name=over, speech_end=result["over"]["speech_end"])
        last_speech_end = result["over"]["speech_end"] if over else speech_end
        while loop.time() < deadline:
            quiet_since = max(last_speech_end, self.room.playing_until)
            if loop.time() - quiet_since > QUIET_SECS and not self.busy():
                break
            await asyncio.sleep(0.05)
        result["ended"] = loop.time()
        result["timed_out"] = loop.time() >= deadline
        return self.measure(result)

    def sounding_after(self, moment):
        return any(start >= moment for start, _end in self.room.audible())

    def measure(self, result):
        spans = [span for span in self.room.audible() if result["said_at"] <= span[1] and span[0] < result["ended"]]
        answer_spans = [span for span in spans if span[0] >= result["speech_end"]]
        result["latency"] = answer_spans[0][0] - result["speech_end"] if answer_spans else None
        gaps = [later[0] - earlier[1] for earlier, later in zip(answer_spans, answer_spans[1:])]
        result["longest_gap"] = max(gaps, default=None)
        result["sounding_secs"] = sum(end - start for start, end in answer_spans)
        happened = [(at, event) for at, event in self.events if result["said_at"] <= at <= result["ended"]]
        result["heard"] = [event["text"] for _at, event in happened if event["kind"] == "last_committed_transcript"]
        result["said"] = [event["text"] for _at, event in happened if event["kind"] == "last_assistant_text"]
        result["errors"] = [event["text"] for _at, event in happened if event["kind"] == "last_error"]
        result["robot"] = [message.get("tool") or message.get("cmd") for message in self.robot.sent[result.pop("sent"):]
                           if message.get("cmd") != "nav_status"]
        if "record" in result:
            result["record"] = self.session.conversation.record[result["record"]:]
            result["heard"] = [entry[8:] for entry in result["record"] if entry.startswith("Person: ")]
            result["said"] = [entry for entry in result["record"] if not entry.startswith("Person: ")]
        if "over" in result:
            over = result["over"]
            covering = [span for span in spans if span[0] <= over["onset"] < span[1]]
            over["robot_kept_sounding"] = covering[0][1] - over["onset"] if covering else None
            after = [span for span in spans if span[0] >= over["speech_end"]]
            over["latency"] = after[0][0] - over["speech_end"] if after else None
        return result


class Voice2Run:
    """Voice2's parts, put together as its service will, with stand-ins for the robot tools it does not have yet."""

    def __init__(self, rehearsal, config):
        from voice2 import chain, conversation, flash, scribe, speaker, tools, usage, wheels

        conversation.DRAFTS = rehearsal.drafts
        self.note = rehearsal.note
        self.usage = usage.UsageTotals()
        self.session_over = asyncio.Event()
        self.mic_off = asyncio.Event()
        self.drafts = {"started": 0, "dropped": 0}
        _name, voice_id, prose = lookup_personality(config.personality, load_personalities())
        key = os.environ["ELEVENLABS_API_KEY"]

        async def synthesize(text):
            async for pcm in flash.synthesize(text, key, voice_id, self.usage):
                self.note("pcm", text=text)
                yield pcm

        events = asyncio.Queue()
        self.wheels = wheels.Wheels(events, rehearsal.robot.motion_socket, rehearsal.robot.nav_socket)
        self.speaker = speaker.Speaker(rehearsal.room, synthesize)
        self.conversation = conversation.Conversation(events, self.speaker, self.wheels, None)
        self.conversation.think = functools.partial(
            chain.think, self.conversation, AsyncOpenAI(), config.openai_model, prose, self.session_over, self.usage
        )
        self.add_stand_in_tools(tools)
        self.note_what_happens(events, chain)
        self.tasks = [
            asyncio.create_task(self.conversation.run()),
            asyncio.create_task(scribe.listen(
                rehearsal.room.mic_frames(self.mic_off), events, key, config.vad_silence_threshold_secs, self.usage
            )),
        ]

    def add_stand_in_tools(self, tools):
        """SIMULATED. Voice1's schemas and telemetry reading, on the fake robot, until Voice2 has its own tools."""
        from voice.tools import CHECK_HEALTH_TOOL, CHECK_NAVIGATION_TOOL, NAVIGATE_TO_TOOL, TURN_TOOL, check_health_snapshot

        telemetry = json.loads((REHEARSAL_DIR / "telemetry.json").read_text())
        real_run = tools.run
        tools.TOOLS = [*tools.TOOLS, CHECK_HEALTH_TOOL, TURN_TOOL, NAVIGATE_TO_TOOL, CHECK_NAVIGATION_TOOL]

        async def run(conversation, session_over, request, name, arguments):
            self.note("tool", name=name, arguments=arguments, request=request.text)
            match name:
                case "check_health":
                    return check_health_snapshot({**telemetry, "time": time.time()})
                case "turn" | "navigate_to":
                    return await self.wheels.take(request, name, **json.loads(arguments))
                case "check_navigation":
                    reply = await self.wheels.ask_nav("nav_status")
                    if reply.get("goal") and reply["goal"]["state"] == "navigating":
                        reply["goal"] = {**reply["goal"], "distance_m": 3.2}
                    return reply
            return await real_run(conversation, session_over, request, name, arguments)

        tools.run = run

    def note_what_happens(self, events, chain):
        """Put the times that explain a delay in the event log: hearing, drafts, and each sentence."""
        put, say = events.put_nowait, chain.say
        on_settled, drop_draft = self.conversation.on_settled, self.conversation.drop_draft

        def noted_put(event):
            self.note(event[0], details=[str(detail) for detail in event[1:]])
            put(event)

        def noted_say(speaker, request, text):
            self.note("sentence", text=text, request=request.text)
            say(speaker, request, text)

        def noted_settled(text, heard_at):
            before = self.conversation.draft
            on_settled(text, heard_at)
            self.drafts["started"] += self.conversation.draft is not before

        def noted_drop():
            self.drafts["dropped"] += 1
            drop_draft()

        events.put_nowait, chain.say = noted_put, noted_say
        self.conversation.on_settled, self.conversation.drop_draft = noted_settled, noted_drop

    def busy(self):
        return bool(self.speaker.playing or self.speaker.lines or self.speaker.person_speaking
                    or any(not request.task.done() for request in self.conversation.requests))

    async def stop(self):
        self.mic_off.set()
        for task in self.tasks:
            task.cancel()
        await asyncio.gather(*self.tasks, return_exceptions=True)
        self.left_behind = {
            "lines": [line.text for line in self.speaker.lines],
            "under_way": [request.text for request in self.conversation.requests if not request.task.done()],
            "news": [outcome for _request, outcome in self.conversation.news],
            "record_entries": len(self.conversation.record),
            "record_chars": sum(map(len, self.conversation.record)),
            "session_over": self.session_over.is_set(),
        }


def format_result(result):
    latency = "miss" if result["latency"] is None else f"{result['latency']:.2f}s"
    gap = "" if result["longest_gap"] is None else f" gap {result['longest_gap']:.2f}s"
    line = f"{result['name']:<18} {latency:>6}{gap}  heard {result['heard']}  robot {result['robot']}  said {[text[:70] for text in result['said']]}"
    if "over" in result:
        over = result["over"]
        kept = "not sounding" if over["robot_kept_sounding"] is None else f"{over['robot_kept_sounding']:.2f}s"
        over_latency = "miss" if over["latency"] is None else f"{over['latency']:.2f}s"
        line += f"\n  over it: {over['name']}: robot kept sounding {kept}, next sound after {over_latency}"
    return line


def summarize(results):
    """Counts sounds, not right answers: read what was said to judge those."""
    latencies = sorted(result["latency"] for result in results if result["latency"] is not None)
    over = [result["over"] for result in results if "over" in result]
    latencies += [item["latency"] for item in over if item["latency"] is not None]
    latencies.sort()
    asked = len(results) + len(over)
    return {
        "asked": asked,
        "made_a_sound": len(latencies),
        "silent": asked - len(latencies),
        "median_latency": latencies[len(latencies) // 2] if latencies else None,
        "worst_latency": latencies[-1] if latencies else None,
        "over_3s": sum(latency > 3 for latency in latencies),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--engine", choices=["voice1", "voice2"], required=True)
    parser.add_argument("--no-drafts", action="store_true", help="voice2: wait for the commit before thinking")
    parser.add_argument("--scene", choices=SCENES, default="baseline")
    parser.add_argument("--debug", action="store_true", help="report every callback that holds the event loop over 100 ms")
    parser.add_argument("--config", type=Path, default=REHEARSAL_DIR / "voice.json")
    parser.add_argument("prompts", nargs="*", help="run only these prompts from the scene")
    args = parser.parse_args()

    steps = [step for step in SCENES[args.scene] if not args.prompts or (step[0] if isinstance(step, tuple) else step) in args.prompts]
    folder = REHEARSAL_DIR / f"{time.strftime('%Y%m%d-%H%M%S')}-{args.engine}{'-nodrafts' if args.no_drafts else ''}-{args.scene}"
    folder.mkdir(parents=True)
    rehearsal = Rehearsal(args.engine, args.config, folder, not args.no_drafts)
    config, results = asyncio.run(rehearsal.run(steps), debug=args.debug)

    started = rehearsal.room.started
    summary = {
        "engine": args.engine,
        "model": config.openai_model,
        "personality": config.personality,
        "vad_silence_threshold_secs": config.vad_silence_threshold_secs,
        "measured_on": "this computer, not the Pi",
        **summarize(results),
        "results": results,
    }
    if args.engine == "voice2":
        summary |= {"drafts": rehearsal.session.drafts, "left_behind": rehearsal.session.left_behind,
                    "usage": dataclasses.asdict(rehearsal.session.usage)}
    (folder / "summary.json").write_text(json.dumps(summary, indent=1, ensure_ascii=False, default=str) + "\n")
    (folder / "events.jsonl").write_text("".join(
        json.dumps({"at": round(at - started, 3), **event}, ensure_ascii=False, default=str) + "\n"
        for at, event in rehearsal.events
    ))
    (folder / "run.wav").write_bytes(rehearsal.room.wav())
    print(json.dumps({key: value for key, value in summary.items() if key != "results"}, indent=1))
    print("saved", folder)


if __name__ == "__main__":
    main()
