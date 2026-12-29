"""The Voice2 service around the conversation: the launcher, seeding, wake, session, ending and the dashboard's commands.

The conversation, speaker, wheels and chain are the real ones. The ReSpeaker,
the wake model and the three providers are faked, and the robot is two fake sockets.
"""

import asyncio
import json
import logging
import os
import sys
import tempfile
import unittest
import wave
from pathlib import Path
from unittest import mock

import numpy as np

ROOT = os.path.dirname(os.path.dirname(__file__))
sys.path.insert(0, os.path.join(ROOT, "src"))
sys.path.insert(0, os.path.join(ROOT, "tests"))

import robot_voice2
import robot_voice_start
from config.voice import VoiceConfig, save_voice_config
from config.voice2 import Voice2Config, load_voice2_config, save_voice2_config, seed_voice2_config
from config.voice_engine import read_voice_engine, save_voice_engine
from drivers.respeaker import DoAReading
from robot_telemetry import PUBLISH_LINE_LIMIT
from voice2_sim import FakeAudio, FakeModel, FakeRobot, called, said, searched, synthesize, tone


class LauncherTest(unittest.TestCase):
    def setUp(self):
        logging.disable(logging.CRITICAL)
        self.addCleanup(logging.disable, logging.NOTSET)
        self.selector = Path(self.enterContext(tempfile.TemporaryDirectory())) / "voice-engine"

    def started(self):
        """The script the launcher becomes, and the arguments it passes on."""
        with (
            mock.patch("robot_voice_start.read_voice_engine", lambda: read_voice_engine(str(self.selector))),
            mock.patch("os.execv") as execv,
            mock.patch("sys.argv", ["robot_voice_start.py", "--nav-socket", "/tmp/nav.sock"]),
        ):
            robot_voice_start.main()
        python, (same_python, script, *arguments) = execv.call_args.args
        self.assertEqual(python, same_python)
        self.assertTrue(Path(script).is_file())
        self.assertEqual(arguments, ["--nav-socket", "/tmp/nav.sock"])
        return Path(script).name

    def test_a_missing_selector_starts_voice1(self):
        self.assertEqual(self.started(), "robot_voice.py")
        self.assertIn("no selector", read_voice_engine(str(self.selector))[1])

    def test_an_invalid_selector_starts_voice1(self):
        for garbage in (b"", b"voice3\n", b"\xff\x00\x9c", b"voice2 voice1"):
            with self.subTest(garbage):
                self.selector.write_bytes(garbage)
                self.assertEqual(self.started(), "robot_voice.py")
                self.assertIn("not an engine", read_voice_engine(str(self.selector))[1])

    def test_the_selector_picks_the_engine(self):
        for engine, script in (("voice1", "robot_voice.py"), ("voice2", "robot_voice2.py")):
            save_voice_engine(engine, str(self.selector))
            self.assertEqual(self.started(), script)


class SeedingTest(unittest.TestCase):
    def setUp(self):
        folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.voice1, self.voice2 = str(folder / "voice.json"), str(folder / "voice2.json")

    def test_the_first_start_takes_voice1s_settings_and_leaves_its_file_alone(self):
        save_voice_config(VoiceConfig(enabled=True, wake_word_enabled=True, output_gain=1.7, personality="pirate"), self.voice1)
        before = Path(self.voice1).read_bytes()
        seed_voice2_config(self.voice2, self.voice1)
        config = load_voice2_config(self.voice2)
        self.assertEqual((config.wake_word_enabled, config.output_gain, config.personality), (True, 1.7, "pirate"))
        self.assertEqual(Path(self.voice1).read_bytes(), before)

    def test_voice1s_mic_channel_is_not_taken(self):
        save_voice_config(VoiceConfig(capture_channel_index=1), self.voice1)
        seed_voice2_config(self.voice2, self.voice1)
        self.assertEqual(load_voice2_config(self.voice2).capture_channel_index, 0)
        self.assertEqual(load_voice2_config(self.voice2).wake_rms_gate_min, 250)

    def test_voice1_switched_off_seeds_voice2_off(self):
        save_voice_config(VoiceConfig(enabled=False, wake_word_enabled=True), self.voice1)
        seed_voice2_config(self.voice2, self.voice1)
        self.assertFalse(load_voice2_config(self.voice2).wake_word_enabled)

    def test_later_starts_keep_voice2s_own_settings(self):
        save_voice_config(VoiceConfig(output_gain=1.7), self.voice1)
        save_voice2_config(Voice2Config(output_gain=0.4), self.voice2)
        seed_voice2_config(self.voice2, self.voice1)
        self.assertEqual(load_voice2_config(self.voice2).output_gain, 0.4)


class RoomAudio(FakeAudio):
    """The ReSpeaker: the loudspeaker, a mic that hears a quiet room, and the chimes."""

    opened = []     # every device opened, so a test can see that only one is ever open

    def __init__(self, **settings):
        super().__init__()
        self.settings = settings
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
        self.model = FakeModel({
            "Tell me a story.": [said("Once upon a time there was a robot. It lived in a kitchen.")],
            "Bye.": [said("See you later.") + called("end_session")],
            "What time is it?": [said("Ten past four.")],
        })
        self.published = []
        self.followed = []      # where the head was told the speaker is, and None for each time it was let go
        self.scribes = []       # (the queue it reports to, the wake audio it was given) for each session
        RoomAudio.opened = []
        self.board_gains = []
        for name, value in {
            "robot_voice2.POLL_SECS": 0.02,
            "robot_voice2.WAKE_CLIPS_DIR": os.path.join(folder, "wake-clips"),
            "robot_voice2.RETRY_SECS": 0.05,
            "robot_voice2.LOOK_SECS": 0.004,
            "robot_voice2.QUIET_PUBLISH_SECS": 0.02,
            "robot_voice2.SESSION_PUBLISH_SECS": 0.01,
            "robot_voice2.ReSpeakerAudio": RoomAudio,
            "robot_voice2.ReSpeakerDoA": FakeDirection,
            "robot_voice2.MicBearing": FakeBearing,
            "robot_voice2.set_mic_board_gain": self.board_gains.append,
            "robot_voice2.DIRECTION_POLL_SECS": 0.01,
            "robot_voice2.WakeWordDetector": FakeDetector,
            "robot_voice2.StatusLeds": mock.Mock,
            "robot_voice2.AsyncOpenAI": lambda: self.model,
            "robot_voice2.publish_message": lambda _socket, message: self.published.append(message),
            "voice2.gaze.FOLLOW_SECS": 0.01,
            "voice2.gaze.send_voice_command": self.ask_head,
            "voice2.gaze.publish_message": lambda _socket, message: self.followed.append(message["follow"]),
            "voice2.scribe.listen": self.listen,
            "voice2.flash.synthesize": lambda text, _key, voice_id, _usage: self.synthesize(text, voice_id),
        }.items():
            self.enterContext(mock.patch(name, value))
        self.enterContext(mock.patch.dict(os.environ, {"ELEVENLABS_API_KEY": "a", "OPENAI_API_KEY": "b"}))
        chime = Path(folder) / "wake.wav"
        chime.touch()
        self.config_path = os.path.join(folder, "voice2.json")
        self.voice1_path = os.path.join(folder, "voice.json")
        self.command_socket = os.path.join(folder, "commands", "voice.sock")
        self.config = Voice2Config(wake_word_enabled=True, wake_chime_path=str(chime), session_end_chime_path="/end.wav")
        save_voice2_config(self.config, self.config_path)
        self.voices = []        # the voice each line was spoken with
        self.clock = 0.0
        self.stop_event = asyncio.Event()
        self.service = robot_voice2.RobotVoice2Service(
            self.config_path, self.voice1_path, "/telemetry.sock", self.command_socket,
            self.robot.motion_socket, self.robot.nav_socket)
        self.running = asyncio.create_task(self.service.run(self.stop_event))

    async def asyncTearDown(self):
        self.stop_event.set()
        await self.running
        self.robot.close()

    async def listen(self, frames, events, api_key, vad_silence_threshold_secs, usage, wake_audio, upload_rms_min):
        self.upload_rms_min = upload_rms_min
        self.scribes.append((events, wake_audio))
        async for _frame in frames:
            pass

    def ask_head(self, _socket, message, _timeout):
        self.followed.append(message["follow"])
        left, up = message["follow"]
        return {"ok": True, "left": left, "up": up, "seconds": 0.0, "following": True}

    def synthesize(self, text, voice_id):
        self.voices.append(voice_id)
        return synthesize(text)

    def hear(self, event, text):
        self.clock += 1
        self.scribes[-1][0].put_nowait((event, text, self.clock, True))

    async def until(self, condition):
        async with asyncio.timeout(3):
            while not condition():
                await asyncio.sleep(0.005)

    def status(self):
        return self.published[-1]["status"] if self.published else None

    async def command(self, line):
        reader, writer = await asyncio.open_unix_connection(self.command_socket)
        writer.write((line if isinstance(line, str) else json.dumps(line)).encode() + b"\n")
        ack = json.loads(await reader.readline())
        writer.close()
        return ack

    async def armed(self):
        await self.until(lambda: self.service.armed and self.status() == "waiting")

    async def awake(self):
        """Say the wake word, after a moment of quiet room, and wait for the session."""
        await self.armed()
        await asyncio.sleep(0.03)
        sessions = len(self.scribes)
        self.service.detector.wake = True
        await self.until(lambda: len(self.scribes) > sessions)

    @property
    def audio(self):
        return RoomAudio.opened[-1]


class WakeAndSessionTest(ServiceTest):
    async def test_wake_talk_goodbye_and_wake_again(self):
        await self.awake()
        self.assertEqual(len(self.scribes[-1][1]), robot_voice2.WAKE_HANDOFF_FRAMES)
        await self.until(lambda: self.audio.chimes == ["wake.wav"])
        self.hear("commit", "What time is it?")
        await self.until(lambda: self.audio.heard == ["Ten past four."])
        self.hear("commit", "Bye.")
        await self.until(lambda: not self.service.conversation)
        self.assertEqual(self.audio.heard, ["Ten past four.", "See you later."])
        await self.armed()
        self.assertEqual(self.audio.chimes, ["wake.wav", "end.wav"])
        self.assertEqual(self.service.detector.resets, 1)

        await self.awake()
        self.assertEqual(self.service.conversation.record, [
            "Person: What time is it?", "You: Ten past four.", "Person: Bye.", "You: See you later.", robot_voice2.WOKEN_AGAIN])
        self.hear("commit", "What time is it?")
        await self.until(lambda: self.audio.heard[2:] == ["Ten past four."])
        told = [turn["content"] for turn in self.model.calls[-1]["input"]]
        self.assertEqual(told, ["What time is it?", "Ten past four.", "Bye.", "See you later.", robot_voice2.WOKEN_AGAIN, "What time is it?"])
        self.assertEqual(len(RoomAudio.opened), 1)

    async def test_a_wake_long_after_the_last_session_starts_afresh(self):
        await self.awake()
        self.hear("commit", "Bye.")
        await self.until(lambda: not self.service.conversation)
        self.service.session_ended_at -= robot_voice2.REMEMBER_SECS
        await self.awake()
        self.assertEqual(self.service.conversation.record, [])

    async def test_every_wake_is_saved_with_the_two_seconds_before_it(self):
        await self.armed()
        await self.until(lambda: self.service.detector.frames_checked >= robot_voice2.WAKE_CLIP_FRAMES)
        await self.awake()
        clip, = Path(robot_voice2.WAKE_CLIPS_DIR).iterdir()
        with wave.open(str(clip)) as wav:
            self.assertEqual((wav.getframerate(), wav.getnframes()), (16000, 32000))

    async def test_a_wake_that_is_not_speech_is_saved_but_does_not_wake_the_robot(self):
        await self.armed()
        self.service.detector.speech = 0.2
        self.service.detector.wake = True
        clips = Path(robot_voice2.WAKE_CLIPS_DIR)
        await self.until(lambda: clips.is_dir() and list(clips.glob("*-0.20-rejected.wav")))
        checked = self.service.detector.frames_checked
        await self.until(lambda: self.service.detector.frames_checked > checked + 5)
        self.assertTrue(self.service.armed)
        self.assertEqual((self.scribes, self.audio.chimes), ([], []))

    async def test_a_wake_clip_that_cannot_be_saved_does_not_stop_the_wake(self):
        Path(robot_voice2.WAKE_CLIPS_DIR).touch()     # a file where the folder should be
        await self.awake()

    async def test_talk_now_starts_without_a_chime_and_end_session_ends_it(self):
        await self.armed()
        self.assertEqual((await self.command({"cmd": "end_session"}))["reason"], "no_active_session")
        self.assertEqual(await self.command({"cmd": "talk_now"}), {"ok": True, "accepted": True, "reason": None})
        await self.until(lambda: self.scribes)
        self.assertEqual(self.scribes[-1][1], [])
        self.assertEqual(self.audio.chimes, [])
        self.assertEqual((await self.command({"cmd": "talk_now"}))["reason"], "session_already_active")
        self.assertTrue((await self.command({"cmd": "end_session"}))["accepted"])
        await self.armed()

    async def test_a_timer_goes_off_in_the_session_it_was_set_in(self):
        self.model.answers["Tell me in a moment."] = [called("set_timer", '{"seconds": 0.05, "note": "tea is ready"}'), said("Will do.")]
        self.model.answers["tea is ready"] = [said("Your tea is ready.")]
        await self.awake()
        self.hear("commit", "Tell me in a moment.")
        await self.until(lambda: self.audio.heard == ["Will do.", "Your tea is ready."])
        self.assertEqual(self.service.timers, [])
        self.assertEqual(len(self.scribes), 1)

    async def test_a_timer_that_goes_off_after_the_session_wakes_the_robot_to_say_so(self):
        self.model.answers["Tell me in a moment. Bye."] = [
            called("set_timer", '{"seconds": 0.3, "note": "tea is ready"}') + said("Will do.") + called("end_session", "{}", "call_2")]
        self.model.answers["tea is ready"] = [said("Your tea is ready.")]
        await self.awake()
        self.hear("commit", "Tell me in a moment. Bye.")
        await self.until(lambda: not self.service.conversation)
        self.assertEqual(self.audio.heard, ["Will do."])

        await self.until(lambda: self.audio.heard == ["Will do.", "Your tea is ready."])
        self.assertEqual(self.scribes[-1][1], [])       # nobody said the wake word
        self.assertEqual(self.audio.chimes, ["wake.wav", "end.wav"])
        self.assertIn(robot_voice2.WOKEN_BY_TIMER, self.service.conversation.record)
        self.assertEqual(self.service.timers, [])

    async def test_every_ending_halts_the_robot(self):
        await self.awake()
        self.audio.finish.clear()
        self.hear("commit", "Tell me a story.")
        await self.until(lambda: self.audio.in_air)
        await self.command({"cmd": "end_session"})
        await self.armed()
        self.assertIsNone(self.audio.in_air)
        self.assertEqual(sorted(self.robot.names()), ["nav_stop", "stop"])

    async def test_stopping_the_service_mid_sentence_halts_and_hands_back_the_mic(self):
        await self.awake()
        self.audio.finish.clear()
        self.hear("commit", "Tell me a story.")
        await self.until(lambda: self.audio.in_air)
        self.stop_event.set()
        await self.running
        self.assertEqual(sorted(self.robot.names()), ["nav_stop", "stop"])
        self.assertIsNone(self.audio.in_air)
        self.assertFalse(self.audio.is_open)
        self.assertEqual(self.status(), "disabled")
        self.assertFalse(os.path.exists(self.command_socket))

    async def test_a_quiet_session_ends_by_itself_but_not_while_a_request_is_under_way(self):
        answer = asyncio.Event()
        self.model.answers["Look it up."] = [[answer, *said("Found it.")]]
        save_voice2_config(robot_voice2.replace(self.config, session_idle_secs=0.15), self.config_path)
        await self.until(lambda: self.service.config.session_idle_secs == 0.15)
        await self.awake()
        self.hear("commit", "Look it up.")
        await asyncio.sleep(0.4)
        self.assertTrue(self.service.conversation)
        answer.set()
        await self.until(lambda: self.audio.heard == ["Found it."])
        await self.until(lambda: not self.service.conversation)

    async def test_a_session_does_not_go_idle_while_the_robot_is_on_a_trip(self):
        save_voice2_config(robot_voice2.replace(self.config, session_idle_secs=0.1), self.config_path)
        await self.until(lambda: self.service.config.session_idle_secs == 0.1)
        await self.awake()
        self.service.conversation.wheels.working_for = object()
        await asyncio.sleep(0.3)
        self.assertTrue(self.service.conversation)
        self.service.conversation.wheels.working_for = None
        await self.until(lambda: not self.service.conversation)

    async def test_goodbye_is_heard_to_the_end(self):
        await self.awake()
        self.audio.finish.clear()
        self.hear("commit", "Bye.")
        await self.until(lambda: self.audio.in_air == "See you later.")
        await asyncio.sleep(0.1)
        self.assertTrue(self.service.conversation)
        self.audio.finish.set()
        await self.until(lambda: not self.service.conversation)
        self.assertEqual(self.audio.heard, ["See you later."])

    async def test_a_goodbye_does_not_wait_for_an_earlier_question(self):
        search_done = asyncio.Event()
        self.model.answers["weather"] = [searched("Let me check.", "Minus two and cloudy.", search_done)]
        await self.awake()
        self.hear("commit", "What's the weather?")
        await self.until(lambda: self.audio.heard == ["Let me check."])
        self.audio.finish.clear()
        self.hear("commit", "Bye.")
        await self.until(lambda: self.audio.in_air == "See you later.")
        search_done.set()
        await asyncio.sleep(0.1)
        self.audio.finish.set()
        await self.until(lambda: not self.service.conversation)
        self.assertEqual(self.audio.heard, ["Let me check.", "See you later."])

    async def test_going_quiet_leaves_a_trip_from_the_dashboard_alone(self):
        save_voice2_config(robot_voice2.replace(self.config, session_idle_secs=0.05), self.config_path)
        await self.until(lambda: self.service.config.session_idle_secs == 0.05)
        await self.awake()
        await self.armed()
        self.assertEqual(self.robot.names(), [])

    async def test_an_answer_still_being_thought_of_ends_with_the_session(self):
        self.model.answers["Look it up."] = [[asyncio.Event()]]
        await self.awake()
        self.hear("commit", "Look it up.")
        await self.until(lambda: self.model.calls)
        request = self.service.conversation.requests[-1]
        await self.command({"cmd": "end_session"})
        await self.armed()
        self.assertTrue(request.task.cancelled())


class SettingsAndFaultsTest(ServiceTest):
    async def test_a_new_personality_reaches_the_next_answer_and_is_saved(self):
        self.service.personalities = {"default": ("voice-a", "Plain."), "pirate": ("voice-b", "Arr.")}
        with mock.patch("robot_voice2.load_personalities", return_value=self.service.personalities):
            await self.awake()
            self.hear("commit", "What time is it?")
            await self.until(lambda: self.audio.heard == ["Ten past four."])
            self.assertEqual((await self.command({"cmd": "set_personality", "name": "robot"}))["reason"], "unknown_personality")
            self.assertTrue((await self.command({"cmd": "set_personality", "name": "pirate"}))["accepted"])
            self.hear("commit", "What time is it?")
            await self.until(lambda: len(self.audio.heard) == 2)
        self.assertEqual(self.voices, ["voice-a", "voice-b"])
        self.assertIn("Arr.", self.model.calls[-1]["instructions"])
        self.assertEqual(load_voice2_config(self.config_path).personality, "pirate")
        self.assertTrue(self.service.conversation)
        self.assertEqual(len(RoomAudio.opened), 1)
        self.assertFalse(os.path.exists(self.voice1_path))

    async def test_in_a_session_the_head_follows_the_voice_and_faces_are_asked_for(self):
        await self.awake()      # FakeBearing hears every voice from 90 degrees to the right
        await self.until(lambda: self.followed and self.followed[-1] == [-90, 30])
        self.assertTrue(self.published[-1]["faces_wanted"])
        self.hear("commit", "Bye.")
        await self.until(lambda: not self.service.conversation)
        self.assertIsNone(self.followed[-1])
        await self.until(lambda: not self.published[-1]["faces_wanted"])

    async def test_what_the_microphones_heard_of_the_robots_own_voice_is_forgotten(self):
        await self.awake()
        self.assertTrue(self.service.bearing.fit.any())
        self.audio.finish.clear()
        self.hear("commit", "What time is it?")
        await self.until(lambda: self.audio.in_air == "Ten past four.")
        await self.until(lambda: not self.service.bearing.fit.any())
        self.audio.finish.set()

    async def test_what_the_microphones_heard_while_the_head_moved_is_forgotten(self):
        await self.awake()
        self.assertTrue(self.service.bearing.fit.any())
        around = {"sources": {"head": {"stale": False}}, "head": {"moving": True}}
        with mock.patch("voice2.tools.read_telemetry_snapshot", return_value=around):
            await self.until(lambda: not self.service.bearing.fit.any())
            self.service.direction = robot_voice2.DoATracker()
            await asyncio.sleep(0.1)
            self.assertIsNone(self.service.direction.stable_angle)

    async def test_in_a_session_the_log_says_what_became_of_the_mics_readings(self):
        around = {"sources": {"head": {"stale": False}}, "head": {"moving": True}}
        logging.disable(logging.NOTSET)
        with self.assertLogs("robot-voice2") as log, mock.patch("voice2.tools.read_telemetry_snapshot", return_value=around):
            await self.awake()
            await self.until(lambda: sum("of the mic's last" in line for line in log.output) == 2)
        self.assertIn(
            "of the mic's last 20 readings: 20 with the head moving, 0 with Bloop speaking, 20 louder than the room, "
            "20 the board called speech, 20 in its voice beams.", [line for line in log.output if "of the mic's" in line][1],
        )

    async def test_the_head_does_not_turn_to_what_the_microphones_cannot_place(self):
        await self.awake()
        self.audio.raw_mics = np.zeros((4096, 4), dtype=np.int16)   # the board still says someone is speaking
        self.service.direction = robot_voice2.DoATracker()
        await asyncio.sleep(0.1)
        self.assertIsNone(self.service.direction.stable_angle)

    async def test_with_its_switch_off_the_head_is_left_alone(self):
        save_voice2_config(robot_voice2.replace(self.config, follow_speaker=False), self.config_path)
        await self.until(lambda: not self.service.config.follow_speaker)
        await self.awake()
        self.hear("commit", "What time is it?")
        await self.until(lambda: self.audio.heard)
        self.assertEqual(self.followed, [])
        self.assertFalse(self.published[-1]["faces_wanted"])

    async def test_a_personality_changed_in_the_file_does_not_end_the_session(self):
        await self.awake()
        save_voice2_config(robot_voice2.replace(self.config, personality="pirate"), self.config_path)
        await self.until(lambda: self.published[-1]["personality"] == "pirate")
        await asyncio.sleep(0.05)
        self.assertTrue(self.service.conversation)
        self.assertEqual(len(RoomAudio.opened), 1)

    async def test_a_new_step_limit_reaches_the_next_answer_and_does_not_end_the_session(self):
        await self.awake()
        self.model.answers["battery"] = [called("check_health"), said("That's all I had time for.")]
        save_voice2_config(robot_voice2.replace(self.config, max_steps=1), self.config_path)
        await self.until(lambda: self.service.config.max_steps == 1)
        self.hear("commit", "What's your battery at?")
        await self.until(lambda: self.audio.heard)
        self.assertEqual(self.model.calls[-1]["tool_choice"], "none")
        self.assertEqual(len(RoomAudio.opened), 1)

    async def test_turning_voice_off_and_on(self):
        await self.awake()
        save_voice2_config(robot_voice2.replace(self.config, wake_word_enabled=False), self.config_path)
        await self.until(lambda: self.status() == "disabled" and not self.audio.is_open)
        self.assertEqual((await self.command({"cmd": "talk_now"}))["reason"], "not_armed")
        save_voice2_config(self.config, self.config_path)
        await self.armed()
        self.assertEqual([audio.is_open for audio in RoomAudio.opened], [False, True])

    async def test_a_bad_config_file_says_so_and_recovers(self):
        await self.armed()
        Path(self.config_path).write_text("{nope")
        await self.until(lambda: self.status() == "error")
        self.assertIn("Invalid voice2 config", self.published[-1]["last_error"])
        save_voice2_config(self.config, self.config_path)
        await self.armed()
        self.assertIsNone(self.published[-1]["last_error"])

    async def test_the_mic_board_gain_follows_the_config(self):
        await self.armed()
        save_voice2_config(robot_voice2.replace(self.config, mic_board_gain=20), self.config_path)
        await self.until(lambda: len(RoomAudio.opened) == 2)
        self.assertEqual(self.board_gains, [30, 20])
        await self.awake()
        self.assertEqual(self.upload_rms_min, 200)

    async def test_a_missing_mic_says_so_and_is_tried_again(self):
        await self.armed()
        with mock.patch.object(RoomAudio, "start_io", side_effect=RuntimeError("no such device")):
            save_voice2_config(robot_voice2.replace(self.config, input_gain=1.5), self.config_path)
            await self.until(lambda: self.status() == "error")
            self.assertEqual(self.published[-1]["last_error"], "no such device")
        await self.armed()

    async def test_missing_keys_stay_armed_and_say_so(self):
        with mock.patch.dict(os.environ, {"OPENAI_API_KEY": ""}):
            await self.armed()
            self.service.detector.wake = True
            await self.until(lambda: "Missing" in (self.published[-1]["last_error"] or ""))
            self.assertEqual(self.status(), "waiting")
            self.assertEqual(self.scribes, [])

    async def test_a_model_fault_shows_until_the_robot_next_speaks(self):
        self.model.answers["Break."] = [RuntimeError("model down")]
        await self.awake()
        self.hear("commit", "Break.")
        await self.until(lambda: "[model failed" in (self.published[-1]["last_error"] or ""))
        self.assertEqual(self.audio.heard, [])
        self.hear("commit", "What time is it?")
        await self.until(lambda: self.published[-1]["last_assistant_text"] == "Ten past four.")
        self.assertIsNone(self.published[-1]["last_error"])

    async def test_a_part_that_fails_ends_the_session_with_a_halt_and_arms_again(self):
        await self.awake()
        with mock.patch.object(robot_voice2.Timeline, "hear", side_effect=RuntimeError("broken")):
            self.hear("commit", "What time is it?")
            await self.until(lambda: self.published[-1]["last_error"] == "broken")
        await self.armed()
        self.assertEqual(sorted(self.robot.names()), ["nav_stop", "stop"])

    async def test_commands_that_make_no_sense_are_refused(self):
        await self.armed()
        self.assertEqual((await self.command("{nope"))["reason"], "invalid_json")
        self.assertEqual((await self.command("[1]"))["reason"], "invalid_payload")
        self.assertEqual((await self.command({"cmd": "dance"}))["reason"], "unknown_cmd")


class RecordingTest(ServiceTest):
    async def grab(self):
        reader, writer = await asyncio.open_unix_connection(self.command_socket)
        writer.write(b'{"cmd": "grab_recording"}\n')
        reply = await reader.read()
        writer.close()
        description, audio = reply.split(b"\n", 1)
        return json.loads(description), audio

    async def switch(self, on):
        save_voice2_config(robot_voice2.replace(self.config, record_conversations=on), self.config_path)
        await self.until(lambda: self.service.config.record_conversations == on)

    async def test_nothing_is_recorded_unless_the_switch_is_on(self):
        await self.awake()
        self.hear("commit", "What time is it?")
        await self.until(lambda: self.audio.heard)
        recording, audio = await self.grab()
        self.assertEqual((recording["frames"], recording["notes"], audio), ([], [], b""))

    async def test_the_switch_does_not_end_the_session_and_the_recording_outlives_it(self):
        await self.awake()
        await self.switch(True)
        self.audio.finish.clear()
        self.hear("commit", "Tell me a story.")
        await self.until(lambda: any(robot_talking for _time, robot_talking, _audio in self.service.recording.frames))
        self.hear("partial", "Actually wait a second")
        await self.until(lambda: self.audio.in_air is None)
        self.assertEqual(len(self.scribes), 1)
        await self.command({"cmd": "end_session"})
        await self.armed()

        recording, audio = await self.grab()
        self.assertEqual(len(audio), len(recording["frames"]) * len(tone(100, 0.08)))
        notes = [(kind, details[0]) for _time, kind, details in recording["notes"]]
        self.assertIn(("commit", "Tell me a story."), notes)
        self.assertIn(("partial", "Actually wait a second"), notes)
        self.assertIn(("record", "You: Once upon a time there was a robot. [cut off]"), notes)

    async def test_waiting_for_the_wake_word_is_not_recorded(self):
        await self.switch(True)
        await self.armed()
        await asyncio.sleep(0.05)
        self.assertEqual((await self.grab())[0]["frames"], [])


class TelemetryTest(ServiceTest):
    def events(self):
        return [event for event in self.published[-1]["timeline"]["events"] if event["type"] != "phase"]

    async def test_a_turn_as_the_dashboard_sees_it(self):
        await self.awake()
        self.hear("partial", "What time is it?")
        self.hear("commit", "What time is it?")
        await self.until(lambda: any(event["type"] == "turn_committed" for event in self.events()))
        await self.until(lambda: self.audio.heard)
        payload = self.published[-1]
        self.assertEqual(payload["engine"], "voice2")
        self.assertTrue(payload["enabled"])
        self.assertEqual(payload["last_committed_transcript"], "What time is it?")
        kinds = [event["type"] for event in self.events()]
        self.assertEqual(kinds[:4], ["partial", "commit", "turn_start", "turn_committed"])
        start = next(event for event in self.events() if event["type"] == "turn_start")
        committed = next(event for event in self.events() if event["type"] == "turn_committed")
        self.assertFalse(start["speculative"])
        self.assertFalse(committed["from_speculative"])
        self.assertEqual(start["turn_id"], committed["turn_id"])

    async def test_speaking_shows_while_a_line_is_in_the_air(self):
        await self.awake()
        self.audio.finish.clear()
        self.hear("commit", "Tell me a story.")
        await self.until(lambda: self.status() == "speaking")
        self.assertTrue(self.published[-1]["assistant_speaking"])
        self.audio.finish.set()
        await self.until(lambda: self.status() == "listening")

    async def test_a_full_timeline_fits_through_the_telemetry_hub(self):
        await self.awake()
        for _ in range(700):
            self.service.timeline.hear("partial", "What is the weather going to be like in Montreal tomorrow?")
        await self.until(lambda: len(self.published[-1]["timeline"]["events"]) == 700)
        self.assertLess(len(json.dumps(self.published[-1])) + 700 * 40, PUBLISH_LINE_LIMIT)

    async def test_a_stop_is_marked(self):
        await self.awake()
        self.hear("commit", "Stop.")
        await self.until(lambda: any(event["type"] == "stop" for event in self.events()))
        await self.until(lambda: sorted(self.robot.names()) == ["nav_stop", "stop"])


if __name__ == "__main__":
    unittest.main()
