#!/usr/bin/env python3
"""Play a scene to the voice engine and write down what happened.

    .venv/bin/python scripts/voice_rehearsal.py scenes/walk_and_talk.txt
    .venv/bin/python scripts/voice_rehearsal.py --spent

Scribe and the model are the real ones, so keys come from the environment
(ELEVENLABS_API_KEY, OPENAI_API_KEY). Everything else is made up here: the
person, the robot's voice, the web, the wheels, the head, the eyes and the
camera. Nothing here can move a wheel.

A scene is a text file, one thing to a line, done in order:

    say <words>               the person says this
    quiet <words>             the person says this quietly
    aside <words>             someone else in the room says this, quietly, to somebody else
    wait                      until the robot has finished answering. A trip may still be under way
    wait <seconds>
    wait arrived              until the trip is over
    when answering <seconds>  once the robot has been talking or moving for this long: the next line is said over it
    trip takes <seconds>      how long a trip takes, from here on. 20 at first
    trip arrives              the trip under way arrives now
    trip refused <reason>     trips are refused from here on, as the nav service refuses them: off_map, busy
    trip lost <moves>         the robot is lost, and finds itself once it has made this many more moves
    move takes <seconds>      how long a turn or a drive takes, from here on. 6 at first
    search <word>: <answer>   what a web search finds when it asks about this word
    # a comment

The fake house has a kitchen, a living room and an office. The robot starts in
the living room and knows where it is, unless the scene says it is lost.

Speech that hasn't been said before is made once with a stock voice and kept.
The mic also hears the motors while the robot moves: 22 s of the real robot
driving, cut from data/voice-recordings/2026-12-28-213925.wav.

The robot's voice is silence of the right length, because nobody here can
listen and the real voice costs more than everything else together. The web
search is the scene's own answer after a few seconds. --real-voice and
--real-search bring the real ones back.

Each run writes timeline.txt, events.jsonl and run.wav (the mic on the left,
the robot on the right) into its own folder under data/voice2-rehearsal/,
in a folder named after the git branch.
Every time is taken on this computer, so the network is this computer's, not
the Pi's.

What a branch spends is added up in data/voice2-rehearsal/, and no run starts
once it has reached CAP_USD. One run at a time.

The engine is put together in scripts/voice_rehearsal_engine.py.
"""

from __future__ import annotations

import argparse
import asyncio
import dataclasses
import fcntl
import io
import json
import math
import re
import subprocess
import sys
import tempfile
import time
import wave
import zlib
from pathlib import Path

import numpy

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "tests"))

from voice3.flash import ELEVEN_FLASH_MODEL
from voice3.usage import TTS_USD_PER_1K_CHARS, cost_snapshot
from voice2_capture import PERSON_VOICE, ROBOT_VOICE, SAMPLE_RATE, SPEECH_DIR, read_wav, speech_end_secs, tts, write_wav
from voice2_sim import FakeRobot

REHEARSAL_DIR = ROOT / "data" / "voice2-rehearsal"
MOTOR_NOISE = SPEECH_DIR / "noise_driving.wav"
FRAME_SAMPLES = 1280        # the mic block size the ReSpeaker driver hands out
MOVE_SECS = 6.0             # how long a fake move takes: long enough to talk during one
GESTURE_SECS = 0.5          # and a gesture, as long as a real wiggle
TRIP_SECS = 20.0
TRIP_METERS = 3.2           # how far the fake nav says a trip is
QUIET_SECS = 3.0            # the robot has finished once it has been quiet and idle this long
WAIT_SECS = 45.0            # a scene waits no longer than this for the robot
VOICE_STARTS_SECS = 0.35    # Flash's first sound came this long after a line was asked for,
VOICE_CHARS_PER_SEC = 18.7  # and it spoke this fast: the medians of the 37 runs made with the real voice
SEARCH_SECS = 6.0           # the hosted search takes 5 to 8 s
NOTHING_FOUND = "The search found nothing about that."
CAP_USD = 10.0

# Where the fake robot can go, as the nav service tells of its places.
PLACES = {
    "kitchen": {"map": "groundfloor", "x": -1.93, "y": 2.71, "yaw": 2.94},
    "living room": {"map": "groundfloor", "x": 1.30, "y": -0.30, "yaw": -0.54},
    "office": {"map": "groundfloor", "x": 2.60, "y": 2.40, "yaw": 1.57},
}

# What the made-up camera shows: each room has its own shape, in another colour ahead, to the left, behind and to the right.
SHAPES = {"living room": "ball", "kitchen": "box", "office": "cone"}
COLOURS = [("red", (210, 30, 30)), ("blue", (40, 70, 190)), ("green", (30, 150, 60)), ("yellow", (235, 200, 40))]
HEAD_LIMIT = 120    # degrees. The real head turns no further either way

# How each kind of speech sounds: whose voice, and how loud. Both voices are stock ElevenLabs ones.
VOICES = {"say": (PERSON_VOICE, 1.0), "quiet": (PERSON_VOICE, 0.1), "aside": (ROBOT_VOICE, 0.1)}
WHO = {"say": "person", "quiet": "person, quietly", "aside": "someone else"}
SCENE_WORDS = {*VOICES, "wait", "when", "trip", "move", "search", "battery"}


class Noted(list):
    """A list that also notes each thing added to it."""

    def __init__(self, note):
        self.note = note

    def append(self, message):
        super().append(message)
        self.note("robot_got", message=message)


class Room:
    """The mic and the loudspeaker. The mic hears silence until someone speaks or the motors run; the loudspeaker plays in real time."""

    def __init__(self):
        self.started = None         # the loop time of the mic's first sample
        self.mic_sent = 0           # samples handed to the engine so far
        self.to_say = numpy.zeros(0, dtype=numpy.int16)
        self.mic = []               # every frame the engine heard, for the WAV
        self.moving = False         # the fake motors are running, and the mic hears them
        self.motor_noise = read_wav(MOTOR_NOISE) if MOTOR_NOISE.exists() else None
        self.lines = []             # every line the fake voice was asked for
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
            frame = numpy.zeros(FRAME_SAMPLES, dtype=numpy.int32)
            spoken = self.to_say[:FRAME_SAMPLES]
            frame[:len(spoken)] = spoken
            self.to_say = self.to_say[FRAME_SAMPLES:]
            if self.moving and self.motor_noise is not None:
                at = self.mic_sent % (len(self.motor_noise) - FRAME_SAMPLES)
                frame += self.motor_noise[at:at + FRAME_SAMPLES]
            frame = numpy.clip(frame, -32768, 32767).astype(numpy.int16)
            self.mic.append(frame)
            self.mic_sent += FRAME_SAMPLES
            # A block is ready once its last sample has been spoken, as on the real device.
            await asyncio.sleep(max(0.0, self.started + self.mic_sent / SAMPLE_RATE - loop.time()))
            yield frame.tobytes()

    async def voice(self, text):
        """In place of Flash: silence as long as the line takes to say, once Flash would have begun.

        Every sample of a line is that line's number. That is how `heard` knows which lines reached the
        loudspeaker and how much of each, so an engine has to hand these samples on as they are.
        """
        self.lines.append(text)
        number = len(self.lines)
        await asyncio.sleep(VOICE_STARTS_SECS)
        yield numpy.full(voice_samples(text), number, dtype=numpy.int16).tobytes()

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

    def heard(self):
        """What the fake voice got out of the loudspeaker, as (start, end, the line, how much of it was heard)."""
        played = {}     # a line's number -> its start, its end, and how many of its samples were heard
        for start, samples in self.sounds:
            if len(samples):
                line = played.setdefault(int(samples[0]), [start, start, 0])
                line[1] = start + len(samples) / SAMPLE_RATE
                line[2] += len(samples)
        return [
            (start, end, self.lines[number - 1], count / voice_samples(self.lines[number - 1]))
            for number, (start, end, count) in played.items()
        ]

    def wav(self):
        """The run as a stereo WAV: the mic on the left, the robot on the right."""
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


def voice_samples(text):
    return int(len(text) / VOICE_CHARS_PER_SEC * SAMPLE_RATE)


def clip_path(how, words):
    name = re.sub(r"[^a-z0-9]+", "_", words.lower()).strip("_")[:40]
    return SPEECH_DIR / f"{name}_{zlib.crc32((VOICES[how][0] + words).encode()):08x}.wav"


def read_scene(path):
    """The scene's lines, without its comments. A line that isn't a scene line stops the run before it costs anything."""
    lines = [line.strip() for line in path.read_text().splitlines()]
    lines = [line for line in lines if line and not line.startswith("#")]
    for line in lines:
        if line.split()[0] not in SCENE_WORDS:
            raise SystemExit(f"not a scene line: {line}")
    return lines


def make_clips(lines):
    """Make the speech that hasn't been said in any scene before. Returns how many characters were sent to be spoken."""
    characters = 0
    for line in lines:
        how, _, words = line.partition(" ")
        if how in VOICES and not clip_path(how, words).exists():
            write_wav(clip_path(how, words), tts(words, VOICES[how][0], ELEVEN_FLASH_MODEL))
            characters += len(words)
            print("made", clip_path(how, words).name)
    return characters


class Rehearsal:
    """A scene being played. The engine takes its mic, its loudspeaker and its robot from here."""

    def __init__(self, folder, real_voice=False, real_search=False):
        self.folder = folder
        self.real_voice = real_voice
        self.real_search = real_search
        self.room = Room()
        self.robot = FakeRobot()
        self.events = []            # (loop time, what happened)
        self.charge = 76
        self.move_secs = MOVE_SECS
        self.trip_secs = TRIP_SECS
        self.found = {}             # a word in a search -> what the search finds
        self.place = "living room"  # where the robot is, or was when it last set off
        self.head = [0, 0, 0]       # degrees left, up and rolled to the left
        self.moves_elsewhere = 0    # how many moves were made before it came to this place
        self.faced = 0              # degrees left of the place's own heading that it faced when it came
        self.last_speech_end = 0.0
        self.arrived_at = 0.0       # when the last trip arrived: the robot may have something to say about it
        self.engine = None

    # What the engine is given in place of the robot.

    def note(self, kind, **details):
        self.events.append((time.monotonic(), {"kind": kind, **details}))   # the loop's clock, from any thread

    async def search(self, query):
        """In place of the web: what the scene says is found, after as long as a real search takes."""
        self.note("search", query=query)
        await asyncio.sleep(SEARCH_SECS)
        answer = next((answer for word, answer in self.found.items() if word in query.lower()), NOTHING_FOUND)
        self.note("search_found", answer=answer)
        return answer

    def face(self, socket_path, message, timeout=None):
        """In place of the eyes and the head: they do as they are told, at once."""
        self.note("face", part=Path(socket_path).stem, message=message)
        if "look" in message:
            left, up, roll = message["look"]
            left = self.head[0] if left is None else max(-HEAD_LIMIT, min(HEAD_LIMIT, left))
            self.head = [left, self.head[1] if up is None else up, roll]
            message = {**message, "look": self.head}
        return self.robot.ask_face(socket_path, message)

    def turned(self):
        """How far left of the place's own heading the wheels face, in degrees."""
        return self.faced + sum(move["degrees"] for move in self.robot.moves[self.moves_elsewhere:] if move["tool"] == "turn")

    def telemetry(self, _socket_path=None):
        """One real reading of the robot, saved, with the fake robot's place and trip put into it.

        The reading was taken with the drive battery flat and cut off. This robot drives, so its battery is fine.
        """
        reading = json.loads((REHEARSAL_DIR / "telemetry.json").read_text())
        yaw = PLACES[self.place]["yaw"] + math.radians(self.turned())
        pose = {**PLACES[self.place], "yaw": math.remainder(yaw, math.tau)}
        lost = len(self.robot.moves) < self.robot.lost_for
        nav = {**reading["nav"], "localized": not lost, "state": "searching" if lost else "tracking", "places": PLACES,
               "pose": pose, "goal": self.robot.goal}
        battery = {**reading["motor_battery"], "pack_voltage": 11.7, "cell_voltage": 3.9, "status": "ok",
                   "percent_estimate": self.charge, "stale": False, "stale_reason": None}
        rail = {**reading["motor_rail"], "state": "on", "reason": None, "last_pack_voltage": 11.7}
        drive = {**reading["drive_status"], "state": "stopped", "roboclaw_ready": True}
        left, up, roll = self.head
        head = {"pointing": [-left, roll, up]}
        sources = {**reading["sources"], "head": {"stale": False}}
        return {**reading, "sources": sources, "head": head, "nav": nav, "motor_battery": battery, "motor_rail": rail, "drive_status": drive, "time": time.time()}

    def camera_jpeg(self):
        """A made-up room with one thing in it, which depends on the room and on where the wheels and the head face."""
        from PIL import Image, ImageDraw

        colour, paint = COLOURS[round((self.turned() + self.head[0]) / 90) % 4]
        shape = SHAPES[self.place]
        self.note("picture", place=self.place, shows=f"{colour} {shape}")
        image = Image.new("RGB", (640, 480), (225, 215, 195))
        draw = ImageDraw.Draw(image)
        draw.rectangle((0, 300, 640, 480), fill=(130, 130, 135))
        if shape == "ball":
            draw.ellipse((240, 240, 400, 400), fill=paint)
        elif shape == "box":
            draw.rectangle((240, 240, 400, 400), fill=paint)
        else:
            draw.polygon([(320, 200), (230, 400), (410, 400)], fill=paint)
        buffer = io.BytesIO()
        image.save(buffer, format="JPEG")
        return buffer.getvalue()

    # The scene.

    async def play(self, lines):
        from voice_rehearsal_engine import Engine

        await self.robot.start(tempfile.mkdtemp())     # a socket's path must be short, and a run's folder isn't
        for path in (self.robot.motion_socket, self.robot.nav_socket):
            if path.startswith("/run/robot-pet"):
                raise SystemExit(f"refusing a real robot socket: {path}")
        self.robot.sent = Noted(self.note)
        body = asyncio.create_task(self.run_body())
        self.engine = Engine(self)
        while self.room.started is None:
            await asyncio.sleep(0.01)
        await asyncio.sleep(1.0)
        try:
            for line in lines:
                print(f"{time.monotonic() - self.room.started:8.2f}  {line}", flush=True)
                await self.do(line)
        finally:
            await self.engine.stop()
            body.cancel()
            self.robot.close()

    async def do(self, line):
        """One line of the scene."""
        match line.split():
            case ["say" | "quiet" | "aside" as how, *_]:
                await self.say(how, line.partition(" ")[2])
            case ["wait"]:
                await self.until(self.finished, WAIT_SECS)
            case ["wait", "arrived"]:
                await self.until(lambda: (self.robot.goal or {}).get("state") not in ("held", "navigating"), self.trip_secs + WAIT_SECS)
            case ["wait", seconds]:
                await asyncio.sleep(float(seconds))
            case ["when", "answering", seconds]:
                await self.until(lambda: self.sounding_after(self.last_speech_end) or not self.robot.move_end.done(), WAIT_SECS)
                await asyncio.sleep(float(seconds))
            case ["trip", "takes", seconds]:
                self.trip_secs = float(seconds)
                self.robot.refusal = None
            case ["trip", "arrives"]:
                if (self.robot.goal or {}).get("state") == "navigating":    # a cancelled trip arrives nowhere
                    self.arrive()
            case ["battery", percent]:
                self.charge = int(percent)
                self.note("battery", percent=self.charge)
            case ["trip", "blocked"]:
                if (self.robot.goal or {}).get("state") == "navigating":
                    self.robot.goal = {**self.robot.goal, "state": "failed", "reason": "blocked"}
                    self.note("trip_blocked", place=self.robot.goal["target"])
            case ["trip", "refused", reason]:
                self.robot.refusal = {"ok": True, "accepted": False, "reason": reason}
            case ["trip", "lost", moves]:
                self.robot.lost_for = len(self.robot.moves) + int(moves)
            case ["move", "takes", seconds]:
                self.move_secs = float(seconds)
            case ["search", _word, *_]:
                word, _, answer = line.partition(" ")[2].partition(":")
                self.found[word.lower()] = answer.strip()
            case _:
                raise SystemExit(f"not a scene line: {line}")

    async def say(self, how, words):
        """Speak into the mic, and come back when the words are out."""
        clip = read_wav(clip_path(how, words))
        said_at = self.room.say((clip * VOICES[how][1]).astype(numpy.int16))
        self.last_speech_end = said_at + speech_end_secs(clip)
        self.events.append((said_at, {"kind": how, "words": words, "speech_end": self.last_speech_end}))
        await asyncio.sleep(max(0.0, said_at + len(clip) / SAMPLE_RATE - time.monotonic()))

    async def until(self, done, at_most):
        deadline = time.monotonic() + at_most
        while not done():
            if time.monotonic() > deadline:
                self.note("the_scene_gave_up_waiting")
                return
            await asyncio.sleep(0.05)

    def finished(self):
        quiet_since = max(self.last_speech_end, self.room.playing_until, self.arrived_at)
        return time.monotonic() - quiet_since > QUIET_SECS and not self.engine.busy()

    def sounding_after(self, moment):
        return any(start >= moment for start, _end in self.room.audible())

    def arrive(self):
        self.robot.goal = {**self.robot.goal, "state": "arrived", "remaining_m": 0.0}
        self.note("trip_arrived", place=self.robot.goal["target"])
        self.arrived_at = time.monotonic()
        trip = [message for message in self.robot.sent if message.get("cmd") == "navigate_to"][-1]
        self.place = trip["place"]
        if not self.place:      # a spot on the map is in the room it is nearest to
            self.place = min(PLACES, key=lambda name: math.dist((trip["x"], trip["y"]), (PLACES[name]["x"], PLACES[name]["y"])))
        self.faced = 0 if trip["yaw"] is None else math.degrees(trip["yaw"] - PLACES[self.place]["yaw"])
        self.moves_elsewhere = len(self.robot.moves)

    async def run_body(self):
        """The fake motors: a move ends by itself after `move_secs`, a gesture after GESTURE_SECS, and a trip
        counts its distance down and arrives after `trip_secs`. The mic hears them all the while."""
        robot = self.robot
        move, move_began, trip_began = None, 0.0, None
        while True:
            now = time.monotonic()
            if robot.move_end is not move and not robot.move_end.done():
                move, move_began = robot.move_end, now
            asked = robot.moves[-1] if robot.moves else {}
            lasts = GESTURE_SECS if asked.get("tool") == "express" else self.move_secs
            if move is robot.move_end and not move.done() and now - move_began >= lasts:
                move.set_result({"ok": True, "result": "completed", "traveled_m": asked.get("distance_meters"),
                                 "measured_degrees": asked.get("degrees")})
            if (robot.goal or {}).get("state") != "navigating":
                trip_began = None
            else:
                trip_began = trip_began or now
                left = 1 - (now - trip_began) / self.trip_secs
                if left > 0:
                    robot.goal = {**robot.goal, "remaining_m": round(TRIP_METERS * left, 1)}
                else:
                    self.arrive()
            self.room.moving = not robot.move_end.done() or trip_began is not None
            await asyncio.sleep(0.05)


def timeline(rehearsal):
    """The run as lines to read: who said what and when, what the robot was sent, what its face did."""
    room = rehearsal.room
    lines = []      # (when, who, what)
    for at, event in rehearsal.events:
        match event:
            case {"kind": "say" | "quiet" | "aside" as how, "words": words}:
                lines.append((at, WHO[how], f"“{words}”"))
            case {"kind": "robot_got", "message": {"cmd": "nav_status"}}:
                pass
            case {"kind": "robot_got", "message": message}:
                lines.append((at, "wheels", json.dumps(message, ensure_ascii=False)))
            case {"kind": "face", "part": part, "message": message}:
                lines.append((at, part, json.dumps(message, ensure_ascii=False)))
            case {"kind": kind, **details}:
                lines.append((at, "", f"{kind} {json.dumps(details, ensure_ascii=False, default=str)[:300]}"))
    if rehearsal.real_voice:    # which line a real sound belongs to can't be told
        for start, end in room.audible():
            lines.append((start, "robot", f"a sound (until {end - room.started:.2f})"))
    for start, end, text, share in [] if rehearsal.real_voice else room.heard():
        cut = int(len(text) * share)
        what = f"“{text}”" if share > 0.98 else f"“{text[:cut]}” [cut off here. Never heard: “{text[cut:]}”]"
        lines.append((start, "robot", f"{what} (until {end - room.started:.2f})"))
    return "".join(f"{at - room.started:8.2f}  {who:<16} {what}\n" for at, who, what in sorted(lines))


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("scene", type=Path, nargs="?")
    parser.add_argument("--engine", choices=("voice3", "prompt", "brain", "plain", "monitor", "shadow"), default="voice3")
    parser.add_argument("--spent", action="store_true", help="show what this branch has spent, and stop")
    parser.add_argument("--real-voice", action="store_true", help="the robot speaks with Flash, to be listened to")
    parser.add_argument("--real-search", action="store_true", help="searches go to the web")
    parser.add_argument("--debug", action="store_true", help="report every callback that holds the event loop over 100 ms")
    args = parser.parse_args()

    branch = subprocess.run(["git", "branch", "--show-current"], cwd=ROOT, capture_output=True, text=True).stdout.strip()
    branch = branch.replace("/", "-") or "no-branch"
    ledger = REHEARSAL_DIR / f"spent-{branch}.json"
    spent = json.loads(ledger.read_text()) if ledger.exists() else {"usd": 0.0, "runs": 0}
    if args.spent or not args.scene:
        print(f"{branch}: ${spent['usd']:.2f} of ${CAP_USD:.2f} in {spent['runs']} runs")
        return
    if spent["usd"] >= CAP_USD:
        raise SystemExit(f"{branch} has spent ${spent['usd']:.2f}: the cap is ${CAP_USD:.2f}")

    lines = read_scene(args.scene)
    clip_characters = make_clips(lines)
    folder = REHEARSAL_DIR / branch / f"{time.strftime('%Y%m%d-%H%M%S')}-{args.engine}-{args.scene.stem}"
    folder.mkdir(parents=True)
    rehearsal = Rehearsal(folder, args.real_voice, args.real_search)
    rehearsal.variant = args.engine
    try:
        asyncio.run(rehearsal.play(lines), debug=args.debug)
    finally:
        if rehearsal.engine:    # a run that failed part-way was paid for too
            usage = rehearsal.engine.usage
            usd = cost_snapshot(usage)["total_usd"] + clip_characters / 1000 * TTS_USD_PER_1K_CHARS
            lock = open(REHEARSAL_DIR / f"running-{ledger.stem}.lock", "w")
            fcntl.flock(lock, fcntl.LOCK_EX)    # runs may go side by side. Let go of when this process ends
            spent = json.loads(ledger.read_text()) if ledger.exists() else spent
            ledger.write_text(json.dumps({"usd": spent["usd"] + usd, "runs": spent["runs"] + 1}) + "\n")
            started = rehearsal.room.started
            (folder / "timeline.txt").write_text(timeline(rehearsal))
            (folder / "events.jsonl").write_text("".join(
                json.dumps({"at": round(at - started, 3), **event}, ensure_ascii=False, default=str) + "\n"
                for at, event in sorted(rehearsal.events, key=lambda event: event[0])
            ))
            (folder / "run.wav").write_bytes(rehearsal.room.wav())
            (folder / "summary.json").write_text(json.dumps({
                "scene": str(args.scene), "branch": branch, "real_voice": args.real_voice, "real_search": args.real_search,
                "engine": args.engine, "measured_on": "this computer, not the Pi", "usd": usd, "usage": dataclasses.asdict(usage),
            }, indent=1) + "\n")
    print(f"this run ${usd:.3f}, {branch} so far ${spent['usd'] + usd:.2f} of ${CAP_USD:.2f}")
    print("saved", folder / "timeline.txt")


if __name__ == "__main__":
    main()
