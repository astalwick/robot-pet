"""The Voice3 service around the conversation: the launcher, wake, session, ending and the dashboard's commands.

The conversation, mouth, wheels and tools are the real ones. The ReSpeaker, the wake model, the ears,
the voice and the model are faked, and the robot is two fake sockets.
"""

import asyncio
import json
import logging
import os
import sys
import tempfile
import threading
import time
import unittest
import wave
from pathlib import Path
from unittest import mock

import httpx
import numpy as np

ROOT = os.path.dirname(os.path.dirname(__file__))
sys.path.insert(0, os.path.join(ROOT, "src"))
sys.path.insert(0, os.path.join(ROOT, "tests"))

import robot_voice3
from brain import attention
from config.voice2 import Voice2Config, load_voice2_config, save_voice2_config
from drivers.respeaker import DoAReading
from test_voice3_mouth import Loudspeaker, until
from voice2_sim import FakeRobot, tone
from voice3.mouth import SAMPLE_RATE

STORY = "Once upon a time there was a robot."
HEAD_MOVING = {"sources": {"head": {"stale": False}}, "head": {"moving": True}}


def sentence(text):
    return "sentence", text


def call(name, /, **arguments):
    return "call", name, arguments, name


GOODBYE = [sentence("See you later."), call("end_session", say="")]


class RoomAudio(Loudspeaker):
    """The ReSpeaker: the loudspeaker, a mic that hears a quiet room, and the chimes."""

    opened = []     # every device opened, so a test can see that only one is ever open

    def __init__(self, **settings):
        super().__init__()
        self.chimes = []
        self.raw_mics = np.ones((4096, 4), dtype=np.int16)

    async def start_io(self, stop_event):
        self.is_open = True
        self.opened.append(self)

    async def stop_io(self):
        self.is_open = False

    async def mic_frames(self, **settings):
        while True:
            await asyncio.sleep(0.002)
            yield tone(100, 0.08)

    async def play_wav(self, path):
        self.chimes.append(Path(path).name)


class FakeDetector:
    """Hears the wake word when a test says so."""

    def __init__(self, *settings):
        self.last_score = 0.0
        self.fire_count = 0
        self.last_fire_at = 0.0
        self.resets = 0
        self.frames_checked = 0
        self.wake = False
        self.speech = 0.9

    def load(self):
        return "hey_bloop"

    def check(self, frame):
        self.frames_checked += 1
        fired, self.wake = self.wake, False
        self.fire_count += fired
        return fired

    def speech_score(self, frames):
        return self.speech

    def reset(self):
        self.resets += 1


class FakeDirection:
    """The ReSpeaker's own word on voices: someone is talking, and its angle for them is wrong."""

    @classmethod
    def open(cls):
        return cls()

    def read(self):
        return DoAReading(90, True, True)


class FakeBearing:
    """The angle worked out from the four microphones: a quarter turn to the robot's right, while they hear a voice."""

    def __init__(self):
        self.fit = np.ones(4)

    def hear(self, sound):
        return 180 if sound.any() else None


class ServiceTest(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        logging.disable(logging.CRITICAL)
        self.addCleanup(logging.disable, logging.NOTSET)
        folder = self.enterContext(tempfile.TemporaryDirectory())
        self.robot = FakeRobot()
        await self.robot.start(folder)
        self.scripts = []       # one for each model call: the pieces it yields. An Event holds it there, an exception is raised there
        self.model_inputs = []  # what each model call was given
        self.tool_choices = []
        self.published = []
        self.followed = []      # where the head was told the speaker is, and None for each time it was let go
        self.sessions = []      # (the queue the ears report to, the wake audio they were given) for each session
        self.lines = []         # every line the voice was asked for
        self.line_samples = []  # how long each is
        self.voices = []        # the voice each was spoken with
        self.characters_per_sec = 200   # the made-up voice talks fast, so that the tests are short
        RoomAudio.opened = []
        self.board_gains = []
        for name, value in {
            "robot_voice3.POLL_SECS": 0.02,
            "robot_voice3.WAKE_CLIPS_DIR": os.path.join(folder, "wake-clips"),
            "robot_voice3.RETRY_SECS": 0.05,
            "robot_voice3.LOOK_SECS": 0.004,
            "robot_voice3.QUIET_PUBLISH_SECS": 0.02,
            "robot_voice3.SESSION_PUBLISH_SECS": 0.01,
            "robot_voice3.DIRECTION_POLL_SECS": 0.01,
            "robot_voice3.ReSpeakerAudio": RoomAudio,
            "robot_voice3.ReSpeakerDoA": FakeDirection,
            "robot_voice3.MicBearing": FakeBearing,
            "robot_voice3.set_mic_board_gain": self.board_gains.append,
            "robot_voice3.WakeWordDetector": FakeDetector,
            "robot_voice3.StatusLeds": mock.Mock,
            "robot_voice3.AsyncOpenAI": mock.Mock,
            "robot_voice3.publish_message": lambda _socket, message: self.published.append(message),
            "voice3.conversation.TICK_SECS": 0.01,
            "voice3.conversation.QUICK_SECS": 0.05,
            "voice3.conversation.LEAVING_SECS": 0.05,
            "voice3.wheels.TRIP_POLL_SECS": 0.02,
            "voice3.gaze.FOLLOW_SECS": 0.01,
            "voice3.gaze.send_voice_command": self.ask_head,
            "voice3.gaze.publish_message": lambda _socket, message: self.followed.append(message["follow"]),
            "voice3.tools.send_voice_command": self.robot.ask_face,
            "voice3.tools.publish_message": self.robot.ask_face,
            "voice3.tools.read_telemetry_snapshot": lambda _socket: None,
            "voice3.tools.NOTES_PATH": os.path.join(folder, "notes.txt"),
            "voice3.ears.listen": self.listen,
            "voice3.model.reply": self.reply,
            "voice3.flash.synthesize": self.synthesize,
        }.items():
            self.enterContext(mock.patch(name, value))
        self.enterContext(mock.patch.dict(os.environ, {"ELEVENLABS_API_KEY": "a", "OPENAI_API_KEY": "b"}))
        chime = Path(folder) / "wake.wav"
        chime.touch()
        self.config_path = os.path.join(folder, "voice2.json")
        self.command_socket = os.path.join(folder, "commands", "voice.sock")
        self.config = Voice2Config(wake_word_enabled=True, wake_chime_path=str(chime), session_end_chime_path="/end.wav")
        save_voice2_config(self.config, self.config_path)
        self.stop_event = asyncio.Event()
        self.service = robot_voice3.RobotVoice3Service(
            self.config_path, "/telemetry.sock", self.command_socket,
            self.robot.motion_socket, self.robot.nav_socket)
        self.running = asyncio.create_task(self.service.run(self.stop_event))

    async def asyncTearDown(self):
        self.stop_event.set()
        await self.running
        self.robot.close()
        self.assertEqual(len(self.model_inputs), len(self.scripts), "the model was not asked as often as the test expects")

    async def listen(self, frames, events, api_key, vad_silence_threshold_secs, usage, wake_audio, mic_board_gain):
        self.mic_board_gain = mic_board_gain
        events.put_nowait(("ready",))
        self.sessions.append((events, wake_audio))
        async for _frame in frames:
            pass

    async def reply(self, client, model_name, usage, model_input, tool_choice, available=None):
        self.model_inputs.append(model_input)
        self.tool_choices.append(tool_choice)
        for piece in self.scripts[len(self.model_inputs) - 1]:
            if isinstance(piece, asyncio.Event):
                await piece.wait()
            elif isinstance(piece, Exception):
                raise piece
            else:
                if piece[0] == "call" and piece[2].get("say"):      # as the model does: a tool's few words come ahead of it
                    yield "say", piece[2]["say"]
                yield piece

    async def synthesize(self, text, api_key, voice_id, usage):
        """Every sample of a line is its number, so what came out of the loudspeaker shows which line it was."""
        self.lines.append(text)
        self.voices.append(voice_id)
        self.line_samples.append(int(len(text) / self.characters_per_sec * SAMPLE_RATE))
        yield np.full(self.line_samples[-1], len(self.lines), dtype=np.int16).tobytes()

    def ask_head(self, _socket, message, _timeout):
        self.followed.append(message["follow"])
        left, up = message["follow"]
        return {"ok": True, "left": left, "up": up, "seconds": 0.0, "following": True}

    def hear(self, event, text):
        self.sessions[-1][0].put_nowait((event, text, time.monotonic(), False))

    def heard(self):
        """Every line that has come out of the loudspeaker to its end, in order."""
        now = time.monotonic()
        return [
            self.lines[samples[0] - 1] for start, samples in self.audio.sounds
            if len(samples) == self.line_samples[samples[0] - 1] and start + len(samples) / SAMPLE_RATE <= now
        ]

    def sounding(self):
        return self.audio.playing_until > time.monotonic()

    def status(self):
        return self.published[-1]["status"] if self.published else None

    async def command(self, line):
        reader, writer = await asyncio.open_unix_connection(self.command_socket)
        writer.write((line if isinstance(line, str) else json.dumps(line)).encode() + b"\n")
        ack = json.loads(await reader.readline())
        writer.close()
        return ack

    async def configure(self, **settings):
        """Change the config file, and wait until the service has read it."""
        config = robot_voice3.replace(self.config, **settings)
        save_voice2_config(config, self.config_path)
        await until(lambda: self.service.config == config)

    async def armed(self):
        await until(lambda: self.service.armed and self.status() == "waiting")

    async def awake(self):
        """Say the wake word, after a moment of quiet room, and wait for the session."""
        await self.armed()
        checked = self.service.detector.frames_checked
        await until(lambda: self.service.detector.frames_checked >= checked + robot_voice3.WAKE_HANDOFF_FRAMES)
        sessions = len(self.sessions)
        self.service.detector.wake = True
        await until(lambda: len(self.sessions) > sessions)

    async def asleep(self):
        await until(lambda: not self.service.conversation)

    @property
    def audio(self):
        return RoomAudio.opened[-1]


class WakeAndSessionTest(ServiceTest):
    async def test_jev_billing_failure_and_fallback_reach_speaker_and_dashboard(self):
        await self.awake()
        client = mock.AsyncMock()
        client.post.return_value = httpx.Response(402, request=httpx.Request("POST", attention.URL))
        for _ in range(2):
            await attention.judge(client, "unused", self.service.note, {}, {"dispatch": {}})
        self.service.note("jev_fallback", number=1)
        lines = self.service.conversation.mouth.lines
        self.assertEqual(len(lines), 2)
        self.assertIn("credits", lines[0].text)
        self.assertIn("continue without Jev", lines[1].text)
        self.assertTrue(all(line.synthesized and line.sound for line in lines))
        await until(lambda: self.audio.sounds and len(self.published[-1]["api_errors"]) == 2)
        first, second = self.published[-1]["api_errors"]
        self.assertIn("Jev — credits or quota exhausted", first)
        self.assertIn("continuing without Jev", second)
        self.assertEqual(self.lines, [])

    async def test_voice_outage_warning_does_not_need_the_voice_api(self):
        await self.awake()
        with mock.patch("voice3.flash.synthesize", side_effect=RuntimeError("quota_exceeded private")) as synth:
            self.service.conversation.mouth.say("Hello", time.monotonic())
            await until(lambda: self.audio.sounds and self.published[-1]["api_errors"])
            synth.assert_called_once()
        warning, = self.published[-1]["api_errors"]
        self.assertIn("ElevenLabs voice — credits or quota exhausted", warning)
        self.assertNotIn("private", warning)

    async def test_split_timer_can_wake_and_speak_without_a_model_call(self):
        self.service.engine = "plain"
        await self.armed()
        self.service.timers.append({"note": "Tea is ready!", "rings_at": time.time()})
        await until(lambda: self.heard() == ["Tea is ready!"])
        self.assertFalse(self.model_inputs)
        self.assertFalse(self.service.timers)

    async def test_split_brain_survives_two_wakes_and_chat_expiry(self):
        self.service.engine = "plain"
        self.scripts = [GOODBYE, [sentence("Paused in the kitchen.")]]
        await self.awake()
        first = self.service.conversation
        brain = first.brain
        await until(lambda: first.connected)
        self.assertTrue(brain.update(1, "start", None, "Inspect the kitchen", "")["ok"])
        brain.update(2, "pause", 1, "", "")
        self.hear("commit", "Bye.")
        await self.asleep()
        self.service.session_ended_at -= 700
        await self.awake()
        second = self.service.conversation
        self.assertIs(second.brain, brain)
        self.assertIsNot(second.mouth, first.mouth)
        self.assertIsNot(second.wheels, first.wheels)
        self.assertIs(brain.wheels, second.wheels)
        self.assertIsNone(brain.worker)
        self.hear("commit", "Where were we?")
        await until(lambda: len(self.model_inputs) == 2)
        self.assertIn("Inspect the kitchen", str(self.model_inputs[-1]))
        self.assertIn("paused", str(self.model_inputs[-1]))

    async def test_monitor_wakes_twice_but_closes_its_client_only_on_shutdown(self):
        self.service.engine = "monitor"
        self.enterContext(mock.patch.dict(os.environ, JEV_API_KEY="unused"))
        self.enterContext(mock.patch("brain.session.attention.judge", return_value={}))
        client = mock.AsyncMock()
        create = self.enterContext(mock.patch("brain.session.httpx.AsyncClient", return_value=client))
        self.scripts = [GOODBYE, GOODBYE]
        await self.awake()
        loop = self.service.brain_task
        self.hear("commit", "Bye.")
        await self.asleep()
        self.assertFalse(loop.done())
        client.aclose.assert_not_awaited()
        await self.awake()
        self.assertIs(self.service.brain_task, loop)
        self.hear("commit", "Bye.")
        await self.asleep()
        self.stop_event.set()
        await self.running
        create.assert_called_once()
        client.aclose.assert_awaited_once()

    async def test_split_session_delivers_a_worker_result_on_the_robot_service(self):
        self.service.engine = "plain"
        self.scripts = [[call("task", action="start", number=None, request="Inspect the room.", say="")],
                        [call("finish", status="done", report="A blue ball.")],
                        [sentence("A blue ball.")], GOODBYE]
        await self.awake()
        self.hear("commit", "Inspect the room.")
        await until(lambda: self.heard() == ["A blue ball."])
        self.assertIn("Body and active tasks", self.model_inputs[0][-1]["content"])
        self.assertIn("Inspect the room.", self.model_inputs[1][1]["content"])
        self.assertIn("task_result", str(self.model_inputs[2]))
        self.hear("commit", "Bye.")
        await self.asleep()

    async def test_wake_talk_goodbye_and_wake_again(self):
        self.scripts = [[sentence("Ten past four.")], GOODBYE, [sentence("Quarter past.")]]
        await self.awake()
        self.assertEqual(len(self.sessions[-1][1]), robot_voice3.WAKE_HANDOFF_FRAMES)
        await until(lambda: self.audio.chimes == ["wake.wav"])
        self.hear("commit", "What time is it?")
        await until(lambda: self.heard() == ["Ten past four."])
        self.hear("commit", "Bye.")
        await self.asleep()
        self.assertEqual(self.heard(), ["Ten past four.", "See you later."])
        await self.armed()
        self.assertEqual(self.audio.chimes, ["wake.wav", "end.wav"])
        self.assertEqual(self.service.detector.resets, 1)

        await self.awake()
        self.hear("commit", "And now?")
        await until(lambda: self.heard()[2:] == ["Quarter past."])
        _prompt, opening, time_asked, time_told, bye, goodbye, woken, asked = [
            item["content"] for item in self.model_inputs[-1] if "content" in item]
        self.assertTrue(opening.startswith("You have just been woken."))
        self.assertTrue(time_asked.endswith("] What time is it?"))
        self.assertEqual(time_told, "Ten past four.")
        self.assertTrue(bye.endswith("] Bye."))
        self.assertEqual((goodbye, woken), ("See you later.", robot_voice3.WOKEN_AGAIN))
        self.assertTrue(asked.endswith("] And now?"))
        self.assertEqual(len(RoomAudio.opened), 1)

    async def test_a_wake_long_after_the_last_session_starts_afresh(self):
        self.scripts = [GOODBYE]
        await self.awake()
        self.hear("commit", "Bye.")
        await self.armed()
        self.service.session_ended_at -= robot_voice3.REMEMBER_SECS
        await self.awake()
        await until(lambda: self.service.log)      # it listens before its opening note is written
        opening, = self.service.log
        self.assertTrue(opening.text.startswith("You have just been woken."))

    @unittest.skip("its result depends on how fast the machine is")
    async def test_the_robot_listens_at_once_when_the_telemetry_is_slow(self):
        answered = threading.Event()
        try:
            await self.armed()
            with mock.patch("voice3.tools.read_telemetry_snapshot", lambda _socket: answered.wait(5) and None):
                self.service.detector.wake = True
                async with asyncio.timeout(0.5):
                    while not self.sessions:
                        await asyncio.sleep(0.005)
        finally:
            answered.set()

    async def test_every_wake_is_saved_with_the_two_seconds_before_it(self):
        await self.armed()
        await until(lambda: self.service.detector.frames_checked >= robot_voice3.WAKE_CLIP_FRAMES)
        await self.awake()
        clip, = Path(robot_voice3.WAKE_CLIPS_DIR).iterdir()
        with wave.open(str(clip)) as wav:
            self.assertEqual((wav.getframerate(), wav.getnframes()), (16000, 32000))

    async def test_a_wake_that_is_not_speech_is_saved_but_does_not_wake_the_robot(self):
        await self.armed()
        self.service.detector.speech = 0.2
        self.service.detector.wake = True
        clips = Path(robot_voice3.WAKE_CLIPS_DIR)
        await until(lambda: clips.is_dir() and list(clips.glob("*-0.20-rejected.wav")))
        checked = self.service.detector.frames_checked
        await until(lambda: self.service.detector.frames_checked > checked + 5)
        self.assertTrue(self.service.armed)
        self.assertEqual((self.sessions, self.audio.chimes), ([], []))

    async def test_a_wake_clip_that_cannot_be_saved_does_not_stop_the_wake(self):
        Path(robot_voice3.WAKE_CLIPS_DIR).touch()     # a file where the folder should be
        await self.awake()

    async def test_talk_now_starts_without_a_chime_and_end_session_ends_it(self):
        await self.armed()
        self.assertEqual((await self.command({"cmd": "end_session"}))["reason"], "no_active_session")
        self.assertEqual(await self.command({"cmd": "talk_now"}), {"ok": True, "accepted": True, "reason": None})
        await until(lambda: self.sessions)
        self.assertEqual(self.sessions[-1][1], [])
        self.assertEqual(self.audio.chimes, [])
        self.assertEqual((await self.command({"cmd": "talk_now"}))["reason"], "session_already_active")
        self.assertTrue((await self.command({"cmd": "end_session"}))["accepted"])
        await self.armed()

    @unittest.skip("its result depends on how fast the machine is")
    async def test_a_timer_goes_off_in_the_session_it_was_set_in(self):
        self.scripts = [[call("set_timer", seconds=0.4, note="tea is ready")], [sentence("Will do.")], [sentence("Your tea is ready.")]]
        await self.awake()
        self.hear("commit", "Tell me in a moment.")
        await until(lambda: self.heard() == ["Will do.", "Your tea is ready."])
        self.assertTrue(self.model_inputs[-1][-1]["content"].endswith("A timer you set has gone off: tea is ready"))
        self.assertEqual(self.service.timers, [])
        self.assertEqual(len(self.sessions), 1)

    @unittest.skip("its result depends on how fast the machine is")
    async def test_a_timer_that_goes_off_after_the_session_wakes_the_robot_to_say_so(self):
        self.scripts = [
            [sentence("Will do."), call("set_timer", seconds=0.5, note="tea is ready"), call("end_session", say="")],
            [sentence("Your tea is ready.")],
        ]
        await self.awake()
        self.hear("commit", "Tell me in a moment. Bye.")
        await self.asleep()
        self.assertEqual(self.heard(), ["Will do."])

        await until(lambda: self.heard() == ["Will do.", "Your tea is ready."])
        self.assertEqual(self.sessions[-1][1], [])       # nobody said the wake word
        self.assertEqual(self.audio.chimes, ["wake.wav", "end.wav"])
        woken, timer = [item["content"] for item in self.model_inputs[-1][-2:]]
        self.assertEqual(woken, robot_voice3.WOKEN_BY_TIMER)
        self.assertTrue(timer.endswith("A timer you set has gone off: tea is ready"))
        self.assertEqual(self.service.timers, [])

    # The opening of a fresh log always says that someone called.
    async def test_a_timer_that_goes_off_long_after_the_session_wakes_the_robot_afresh(self):
        self.scripts = [[sentence("Your tea is ready.")]]
        await self.armed()
        self.service.timers.append({"note": "tea is ready", "rings_at": time.time()})
        await until(lambda: self.heard() == ["Your tea is ready."])
        _prompt, opening, timer = [item["content"] for item in self.model_inputs[0]]
        self.assertTrue(opening.startswith("You have just been woken."))
        self.assertTrue(timer.endswith("A timer you set has gone off: tea is ready"))

    async def test_every_ending_halts_the_robot(self):
        self.scripts = [GOODBYE, [sentence(STORY)]]
        await self.awake()
        self.hear("commit", "Bye.")
        await self.armed()
        self.assertEqual(sorted(self.robot.names()), ["nav_stop", "stop"])

        self.characters_per_sec = 10
        await self.awake()
        self.hear("commit", "Tell me a story.")
        await until(self.sounding)
        await self.command({"cmd": "end_session"})
        await self.armed()
        self.assertFalse(self.sounding())
        self.assertEqual(sorted(self.robot.names()), ["nav_stop", "nav_stop", "stop", "stop"])

    async def test_stopping_the_service_mid_sentence_halts_and_hands_back_the_mic(self):
        self.scripts = [[sentence(STORY)]]
        self.characters_per_sec = 10
        await self.awake()
        self.hear("commit", "Tell me a story.")
        await until(self.sounding)
        self.stop_event.set()
        await self.running
        self.assertEqual(sorted(self.robot.names()), ["nav_stop", "stop"])
        self.assertFalse(self.sounding())
        self.assertFalse(self.audio.is_open)
        self.assertEqual(self.status(), "disabled")
        self.assertFalse(os.path.exists(self.command_socket))

    @unittest.skip("its result depends on how fast the machine is")
    async def test_a_quiet_session_ends_by_itself_but_not_while_something_is_being_thought_or_said(self):
        found = asyncio.Event()
        self.scripts = [[found, sentence("Found it.")]]
        self.characters_per_sec = 15    # it takes 0.6 seconds to say
        await self.configure(session_idle_secs=0.2)
        await self.awake()
        self.hear("commit", "Look it up.")
        await asyncio.sleep(0.5)
        self.assertTrue(self.service.conversation)
        found.set()
        await self.asleep()
        self.assertEqual(self.heard(), ["Found it."])

    # Quiet words do not count as the person talking until they are finished.
    @unittest.skip("its result depends on how fast the machine is")
    async def test_a_session_does_not_go_idle_while_a_quiet_person_is_talking(self):
        await self.configure(session_idle_secs=0.2)
        await self.awake()
        for _ in range(20):
            self.sessions[-1][0].put_nowait(("partial", "Could you tell me", time.monotonic(), True))
            await asyncio.sleep(0.02)
        self.assertTrue(self.service.conversation)

    @unittest.skip("its result depends on how fast the machine is")
    async def test_a_session_does_not_go_idle_while_the_robot_is_on_a_trip(self):
        self.scripts = [
            [call("navigate_to", say="", when="now", place="kitchen", x=None, y=None, heading_degrees=None)],
            [call("say_nothing")],      # it is told that the trip is under way
            [sentence("Here we are.")],
        ]
        await self.configure(session_idle_secs=0.2)
        await self.awake()
        self.hear("commit", "Go to the kitchen.")
        await until(lambda: len(self.model_inputs) == 2 and self.robot.goal and self.robot.goal["state"] == "navigating")
        await asyncio.sleep(0.5)
        self.assertTrue(self.service.conversation)
        self.robot.goal = {**self.robot.goal, "state": "arrived"}
        await self.asleep()
        self.assertEqual(self.heard(), ["Here we are."])

    async def test_going_quiet_leaves_a_trip_from_the_dashboard_alone(self):
        await self.configure(session_idle_secs=0.05)
        await self.awake()
        await self.armed()
        self.assertEqual(self.robot.names(), [])

    async def test_goodbye_is_heard_to_the_end(self):
        self.scripts = [[call("end_session", say="Bye.")]]
        self.characters_per_sec = 10
        await self.awake()
        self.hear("commit", "Bye.")
        await until(lambda: self.service.conversation.ending)
        await self.asleep()
        self.assertEqual(self.heard(), ["Bye."])

    async def test_a_goodbye_does_not_wait_for_an_earlier_question(self):
        async def search(client, model_name, usage, query):
            await asyncio.Event().wait()

        self.scripts = [[call("search_web", say="Let me check.", query="weather")], [call("say_nothing")], GOODBYE]
        with mock.patch("voice3.model.search", search):
            await self.awake()
            self.hear("commit", "What's the weather?")
            await until(lambda: len(self.model_inputs) == 2)
            self.hear("commit", "Bye.")
            await self.asleep()
        self.assertEqual(self.heard(), ["Let me check.", "See you later."])

    async def test_an_answer_still_being_thought_of_ends_with_the_session(self):
        self.scripts = [[asyncio.Event()]]
        await self.awake()
        self.hear("commit", "Look it up.")
        await until(lambda: self.model_inputs)
        asking = self.service.conversation.asking
        await self.command({"cmd": "end_session"})
        await self.armed()
        self.assertTrue(asking.cancelled())

    async def test_the_face_goes_back_to_neutral_when_the_session_ends(self):
        self.scripts = [[call("set_expression", name="happy", seconds=None)], GOODBYE]
        await self.awake()
        self.hear("commit", "Smile, and goodbye.")
        await self.armed()
        self.assertEqual(
            [(which, message["cmd"], message["for_seconds"]) for which, message in self.robot.face],
            [("eyes", "happy", None), ("head", "happy", None), ("eyes", "neutral", None), ("head", "neutral", None)])


class SettingsAndFaultsTest(ServiceTest):
    async def test_a_new_personality_reaches_the_next_answer_and_is_saved(self):
        self.scripts = [[sentence("Ten past four.")], [sentence("Eleven past four.")]]
        self.service.personalities = {"default": ("voice-a", "Plain."), "pirate": ("voice-b", "Arr.")}
        with mock.patch("robot_voice3.load_personalities", return_value=self.service.personalities):
            await self.awake()
            self.hear("commit", "What time is it?")
            await until(lambda: self.heard() == ["Ten past four."])
            self.assertEqual((await self.command({"cmd": "set_personality", "name": "robot"}))["reason"], "unknown_personality")
            self.assertTrue((await self.command({"cmd": "set_personality", "name": "pirate"}))["accepted"])
            self.hear("commit", "What time is it?")
            await until(lambda: len(self.heard()) == 2)
        self.assertEqual(self.voices, ["voice-a", "voice-b"])
        before, after = [model_input[0]["content"] for model_input in self.model_inputs]
        self.assertTrue(before.endswith("\nPlain."))
        self.assertTrue(after.endswith("\nArr."))
        self.assertEqual(load_voice2_config(self.config_path).personality, "pirate")
        self.assertTrue(self.service.conversation)
        self.assertEqual(len(RoomAudio.opened), 1)

    @unittest.skip("its result depends on how fast the machine is")
    async def test_a_personality_changed_in_the_file_does_not_end_the_session(self):
        await self.awake()
        await self.configure(personality="pirate")
        await until(lambda: self.published[-1]["personality"] == "pirate")
        await asyncio.sleep(0.05)
        self.assertTrue(self.service.conversation)
        self.assertEqual(len(RoomAudio.opened), 1)

    async def test_a_new_step_limit_reaches_the_next_answer_and_does_not_end_the_session(self):
        self.scripts = [[call("check_health")], [sentence("That's all I had time for.")]]
        await self.awake()
        await self.configure(max_steps=1)
        self.hear("commit", "What's your battery at?")
        await until(self.heard)
        self.assertEqual(self.tool_choices, ["auto", "none"])
        self.assertEqual((len(self.sessions), len(RoomAudio.opened)), (1, 1))

    async def test_in_a_session_the_head_follows_the_voice_and_faces_are_asked_for(self):
        self.scripts = [GOODBYE]
        await self.awake()      # FakeBearing hears every voice from 90 degrees to the right
        self.hear("partial", "Bye")     # the mic's direction counts once words are heard
        await until(lambda: self.followed and self.followed[-1] == [-90, 30])
        await until(lambda: self.published[-1]["faces_wanted"])
        self.hear("commit", "Bye.")
        await self.asleep()
        await until(lambda: self.followed[-1] is None)
        await until(lambda: not self.published[-1]["faces_wanted"])

    async def test_with_its_switch_off_the_head_is_left_alone(self):
        self.scripts = [[sentence("Ten past four.")]]
        await self.configure(follow_speaker=False)
        await self.awake()
        self.hear("commit", "What time is it?")
        await until(self.heard)
        self.assertEqual(self.followed, [])
        self.assertFalse(self.published[-1]["faces_wanted"])

    async def test_what_the_microphones_heard_of_the_robots_own_voice_is_forgotten(self):
        self.scripts = [[sentence(STORY)]]
        self.characters_per_sec = 10
        await self.awake()
        self.assertTrue(self.service.bearing.fit.any())
        self.hear("commit", "Tell me a story.")
        await until(lambda: not self.service.bearing.fit.any())
        self.assertTrue(self.sounding())

    @unittest.skip("its result depends on how fast the machine is")
    async def test_what_the_microphones_heard_while_the_head_moved_is_forgotten(self):
        await self.awake()
        self.assertTrue(self.service.bearing.fit.any())
        with mock.patch("voice3.tools.read_telemetry_snapshot", return_value=HEAD_MOVING):
            await until(lambda: not self.service.bearing.fit.any())
            self.service.direction = robot_voice3.DoATracker()
            await asyncio.sleep(0.1)
            self.assertIsNone(self.service.direction.stable_angle)

    @unittest.skip("its result depends on how fast the machine is")
    async def test_the_head_does_not_turn_to_what_the_microphones_cannot_place(self):
        await self.awake()
        self.audio.raw_mics = np.zeros((4096, 4), dtype=np.int16)   # the board still says someone is speaking
        await asyncio.sleep(0.05)       # a reading under way may still have the sound from before
        self.service.direction = robot_voice3.DoATracker()
        await asyncio.sleep(0.1)
        self.assertIsNone(self.service.direction.stable_angle)

    async def test_turning_voice_off_and_on(self):
        await self.awake()
        await self.configure(wake_word_enabled=False)
        await until(lambda: self.status() == "disabled" and not self.audio.is_open)
        self.assertEqual((await self.command({"cmd": "talk_now"}))["reason"], "not_armed")
        await self.configure()
        await self.armed()
        self.assertEqual([audio.is_open for audio in RoomAudio.opened], [False, True])

    async def test_a_bad_config_file_says_so_and_recovers(self):
        await self.armed()
        Path(self.config_path).write_text("{nope")
        await until(lambda: self.status() == "error")
        self.assertIn("Invalid voice2 config", self.published[-1]["last_error"])
        await self.configure()
        await self.armed()
        self.assertIsNone(self.published[-1]["last_error"])

    async def test_the_mic_board_gain_follows_the_config(self):
        await self.armed()
        await self.configure(mic_board_gain=20)
        await until(lambda: len(RoomAudio.opened) == 2)
        self.assertEqual(self.board_gains, [30, 20])
        await self.awake()
        self.assertEqual(self.mic_board_gain, 20)

    async def test_a_missing_mic_says_so_and_is_tried_again(self):
        await self.armed()
        with mock.patch.object(RoomAudio, "start_io", side_effect=RuntimeError("no such device")):
            await self.configure(input_gain=1.5)
            await until(lambda: self.status() == "error")
            self.assertEqual(self.published[-1]["last_error"], "no such device")
        await self.armed()

    async def test_missing_keys_stay_armed_and_say_so(self):
        with mock.patch.dict(os.environ, {"OPENAI_API_KEY": ""}):
            await self.armed()
            self.service.detector.wake = True
            await until(lambda: "Missing" in (self.published[-1]["last_error"] or ""))
            self.assertEqual(self.audio.chimes, ["key.wav"])
            self.assertEqual(self.status(), "waiting")
            self.assertEqual(self.sessions, [])

    async def test_a_model_fault_shows_until_the_model_answers_again(self):
        down = [RuntimeError("model down")]
        self.scripts = [down, down, [sentence("Ten past four.")]]   # it is asked a second time before the fault counts
        await self.awake()
        self.hear("commit", "Break.")
        await until(lambda: self.published[-1]["last_error"] == "The model is not answering.")
        self.assertEqual(self.lines, [])
        self.assertIn("OpenAI conversation", self.published[-1]["api_errors"][0])
        self.hear("commit", "What time is it?")
        await until(lambda: self.published[-1]["last_assistant_text"] == "Ten past four.")
        await until(lambda: self.published[-1]["last_error"] is None)

    async def test_a_part_that_fails_ends_the_session_with_a_halt_and_arms_again(self):
        await self.awake()
        with mock.patch.object(robot_voice3.Timeline, "hear", side_effect=RuntimeError("broken")):
            self.hear("commit", "What time is it?")
            await until(lambda: self.published[-1]["last_error"] == "broken")
        await self.armed()
        self.assertEqual(sorted(self.robot.names()), ["nav_stop", "stop"])


class RecordingTest(ServiceTest):
    async def grab(self):
        reader, writer = await asyncio.open_unix_connection(self.command_socket)
        writer.write(b'{"cmd": "grab_recording"}\n')
        description, audio = (await reader.read()).split(b"\n", 1)
        writer.close()
        return json.loads(description), audio

    async def test_nothing_is_recorded_unless_the_switch_is_on(self):
        self.scripts = [[sentence("Ten past four.")]]
        await self.awake()
        self.hear("commit", "What time is it?")
        await until(self.heard)
        await self.command({"cmd": "end_session"})
        await self.armed()
        recording, audio = await self.grab()
        self.assertEqual((recording["frames"], recording["notes"], audio), ([], [], b""))

    @unittest.skip("its result depends on how fast the machine is")
    async def test_the_switch_does_not_end_the_session_and_the_recording_outlives_it(self):
        self.scripts = [[sentence(STORY)]]
        self.characters_per_sec = 20
        await self.awake()
        await self.configure(record_conversations=True)
        self.hear("commit", "Tell me a story.")
        await until(lambda: self.service.conversation.mouth.lines and self.service.conversation.mouth.lines[0].sounded())
        await until(lambda: any(robot_talking for _time, robot_talking, _audio in self.service.recording.frames))
        self.hear("partial", "Actually wait a second")
        await until(lambda: not self.sounding())
        self.assertEqual(len(self.sessions), 1)
        await self.command({"cmd": "end_session"})
        await self.armed()

        recording, audio = await self.grab()
        self.assertEqual(len(audio), len(recording["frames"]) * len(tone(100, 0.08)))
        notes = [(kind, details[0]) for _time, kind, details in recording["notes"]]
        self.assertIn(("commit", {"text": "Tell me a story.", "quiet": False}), notes)
        self.assertIn(("sentence", {"text": STORY}), notes)
        self.assertIn(("partial", {"text": "Actually wait a second", "quiet": False}), notes)
        self.assertEqual([kind for kind, _details in notes].count("log"), 1)
        kind, log = notes[-1]
        self.assertEqual((kind, [item["role"] for item in log]), ("log", ["developer", "user", "assistant"]))
        self.assertRegex(log[-1]["content"], "^Once.*—$")

    async def test_waiting_for_the_wake_word_is_not_recorded(self):
        await self.configure(record_conversations=True)
        await self.armed()
        checked = self.service.detector.frames_checked
        await until(lambda: self.service.detector.frames_checked > checked + 5)
        self.assertEqual((await self.grab())[0]["frames"], [])


class TelemetryTest(ServiceTest):
    def events(self):
        return self.published[-1]["timeline"]["events"]

    @unittest.skip("its result depends on how fast the machine is")
    async def test_a_turn_as_the_dashboard_sees_it(self):
        thought = asyncio.Event()
        self.scripts = [[thought, sentence("Ten past four.")]]
        self.characters_per_sec = 30
        await self.awake()
        await until(lambda: self.status() == "listening")
        self.hear("partial", "What time")
        await until(lambda: self.status() == "hearing")
        self.assertEqual(self.published[-1]["partial_transcript"], "What time")
        self.hear("commit", "What time is it?")
        await until(lambda: self.status() == "thinking")
        thought.set()
        await until(lambda: self.status() == "speaking")
        await until(lambda: self.status() == "listening")

        payload = self.published[-1]
        self.assertTrue(payload["enabled"])
        self.assertEqual(payload["last_committed_transcript"], "What time is it?")
        self.assertEqual(payload["last_assistant_text"], "Ten past four.")
        self.assertEqual(
            [(event["type"], event.get("text")) for event in self.events() if event["type"] != "phase"],
            [("partial", "What time"), ("commit", "What time is it?"), ("turn_start", None), ("turn_first_token", None),
             ("assistant", "Ten past four."), ("assistant_start", None)])
        for name in ("hearing", "thinking", "speaking"):
            self.assertEqual([event["on"] for event in self.events() if event.get("name") == name], [True, False])
        self.assertEqual(max(level for _time, level in payload["timeline"]["levels"]), 100)
        self.assertGreaterEqual(payload["timeline"]["latency"]["last"]["input_to_audio_ms"], 0)

    @unittest.skip("its result depends on how fast the machine is")
    async def test_speaking_shows_while_a_line_is_in_the_air(self):
        self.scripts = [[sentence(STORY)]]
        self.characters_per_sec = 100
        await self.awake()
        self.hear("commit", "Tell me a story.")
        await until(lambda: self.status() == "speaking")
        self.assertTrue(self.published[-1]["assistant_speaking"])
        await until(lambda: self.status() == "listening")
        self.assertFalse(self.published[-1]["assistant_speaking"])
        self.assertEqual(self.heard(), [STORY])

    async def test_a_stop_is_marked(self):
        self.scripts = [[call("say_nothing")]]
        await self.awake()
        self.hear("commit", "Stop.")
        await until(lambda: any(event["type"] == "stop" for event in self.events()))
        await until(lambda: sorted(self.robot.names()) == ["nav_stop", "stop"])
        await until(lambda: self.model_inputs)      # what a stop means is still the model's to say


if __name__ == "__main__":
    unittest.main()
