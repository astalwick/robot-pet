#!/usr/bin/env python3
"""Play recorded speech to a voice engine, with the real providers and a fake robot, and time the answers.

    .venv/bin/python scripts/voice_rehearsal.py --engine voice1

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

from voice2_capture import SAMPLE_RATE, SPEECH_DIR, read_wav, speech_end_secs
from voice2_sim import FakeRobot

REHEARSAL_DIR = ROOT / "data" / "voice2-rehearsal"
FRAME_SAMPLES = 1280        # the mic block size the ReSpeaker driver hands out
MOVE_SECS = 1.5             # how long every fake move takes
QUIET_SECS = 3.0            # the robot is done once it has been quiet and idle this long
STEP_TIMEOUT_SECS = 45.0
TALK_OVER_AFTER_SECS = 1.5  # how long the robot talks before the person talks over it

# The ten comparison prompts from the verification plan, in order. A pair means: say the
# first, and once the robot has been answering for a moment, say the second over it.
BASELINE = [
    "battery_en", "battery_fr", "joke_en", "joke_fr", "weather", "turn_left",
    "turn_left_look", "kitchen_no_office", "quiet_battery", ("moon", "battery_en"),
]


class Room:
    """The mic and the loudspeaker. The mic hears silence until the rehearsal speaks; the loudspeaker plays in real time."""

    def __init__(self):
        self.started = None         # the loop time of the mic's first sample
        self.mic_sent = 0           # samples handed to the engine so far
        self.to_say = numpy.zeros(0, dtype=numpy.int16)
        self.mic = []               # every frame the engine heard, for the WAV
        self.sounds = []            # (start, samples) handed to the loudspeaker
        self.cuts = []              # when the loudspeaker was cleared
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
        now = asyncio.get_running_loop().time()
        if self.playing_until > now:
            self.cuts.append(now)
            self.playing_until = now

    def audible(self):
        """When the robot could be heard: (start, end) spans, cut short where the loudspeaker was cleared."""
        spans = []
        for start, samples in self.sounds:
            end = start + len(samples) / SAMPLE_RATE
            end = min([end] + [cut for cut in self.cuts if start <= cut < end])
            if spans and start - spans[-1][1] < 0.05:
                spans[-1][1] = max(spans[-1][1], end)
            elif end > start:
                spans.append([start, end])
        return spans

    def wav(self):
        """The run as a stereo WAV: the person on the left, the robot on the right."""
        person = numpy.concatenate(self.mic) if self.mic else numpy.zeros(0, dtype=numpy.int16)
        robot = numpy.zeros(len(person), dtype=numpy.int16)
        for start, samples in self.sounds:
            at = int((start - self.started) * SAMPLE_RATE)
            end = min([start + len(samples) / SAMPLE_RATE] + [cut for cut in self.cuts if cut >= start])
            heard = samples[: int((end - start) * SAMPLE_RATE)][: max(0, len(robot) - at)]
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
    def __init__(self, engine, config_path, folder):
        self.engine = engine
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
        return self.status.get("status") in ("thinking", "speaking") or bool(self.status.get("assistant_working"))

    async def start_voice1(self):
        from openai import AsyncOpenAI

        from config.voice import load_voice_config
        from control.motion_intent import MOTION_INTENT_CLIENT_TIMEOUT_SECONDS, request_motion_intent
        from robot_nav import request_nav
        from voice.personality import load_personalities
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

    async def run(self, steps):
        loop = asyncio.get_running_loop()
        await self.robot.start(str(self.folder))
        for path in (self.robot.motion_socket, self.robot.nav_socket):
            if path.startswith("/run/robot-pet"):
                raise SystemExit(f"refusing a real robot socket: {path}")
        motors = asyncio.create_task(finish_moves(self.robot))
        config = await self.start_voice1()
        while self.room.started is None:
            await asyncio.sleep(0.01)
        await asyncio.sleep(1.0)

        results = []
        try:
            for step in steps:
                first, over = step if isinstance(step, tuple) else (step, None)
                results.append(await self.step(first, over))
                print(format_result(results[-1]), flush=True)
        finally:
            await self.session.stop()
            motors.cancel()
            self.robot.close()
        return config, results

    async def step(self, name, over):
        """Say one prompt, and maybe a second over the answer, then wait until the robot is done."""
        loop = asyncio.get_running_loop()
        samples = read_wav(SPEECH_DIR / f"{name}.wav")
        said_at = self.room.say(samples)
        speech_end = said_at + speech_end_secs(samples)
        self.note("said", name=name, speech_end=speech_end)
        result = {"name": name, "said_at": said_at, "speech_end": speech_end, "sent": len(self.robot.sent)}
        deadline = loop.time() + STEP_TIMEOUT_SECS
        if over:
            while not self.sounding_after(speech_end) and loop.time() < deadline:
                await asyncio.sleep(0.02)
            await asyncio.sleep(TALK_OVER_AFTER_SECS)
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
        if "over" in result:
            over = result["over"]
            covering = [span for span in spans if span[0] <= over["onset"] < span[1]]
            over["robot_kept_sounding"] = covering[0][1] - over["onset"] if covering else None
            after = [span for span in spans if span[0] >= over["speech_end"]]
            over["latency"] = after[0][0] - over["speech_end"] if after else None
        return result


def format_result(result):
    latency = "miss" if result["latency"] is None else f"{result['latency']:.2f}s"
    gap = "" if result["longest_gap"] is None else f" gap {result['longest_gap']:.2f}s"
    line = f"{result['name']:<18} {latency:>6}{gap}  heard {result['heard']}  robot {result['robot']}  said {[text[:70] for text in result['said']]}"
    if "over" in result:
        over = result["over"]
        kept = "not sounding" if over["robot_kept_sounding"] is None else f"{over['robot_kept_sounding']:.2f}s"
        over_latency = "miss" if over["latency"] is None else f"{over['latency']:.2f}s"
        line += f"\n  over it: {over['name']}: robot kept sounding {kept}, answered after {over_latency}"
    return line


def summarize(results):
    latencies = sorted(result["latency"] for result in results if result["latency"] is not None)
    over = [result["over"] for result in results if "over" in result]
    latencies += [item["latency"] for item in over if item["latency"] is not None]
    latencies.sort()
    asked = len(results) + len(over)
    return {
        "asked": asked,
        "answered": len(latencies),
        "missed": asked - len(latencies),
        "median_latency": latencies[len(latencies) // 2] if latencies else None,
        "worst_latency": latencies[-1] if latencies else None,
        "over_3s": sum(latency > 3 for latency in latencies),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--engine", choices=["voice1"], required=True)
    parser.add_argument("--config", type=Path, default=REHEARSAL_DIR / "voice.json")
    parser.add_argument("prompts", nargs="*", help="run only these prompts from the baseline")
    args = parser.parse_args()

    steps = [step for step in BASELINE if not args.prompts or (step[0] if isinstance(step, tuple) else step) in args.prompts]
    folder = REHEARSAL_DIR / f"{time.strftime('%Y%m%d-%H%M%S')}-{args.engine}"
    folder.mkdir(parents=True)
    rehearsal = Rehearsal(args.engine, args.config, folder)
    config, results = asyncio.run(rehearsal.run(steps))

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
