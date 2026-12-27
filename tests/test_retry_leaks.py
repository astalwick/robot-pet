"""An open that fails is retried for as long as the robot is on, so it must not leave anything behind."""

import asyncio
import os
import sys
import tempfile
import types
import unittest
import weakref
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(__file__))
sys.path.insert(0, os.path.join(ROOT, "src"))

from drivers.camera import CameraDriver, CameraUnavailable
from drivers.respeaker import MIC_BLOCKSIZE
from voice.elevenlabs_io import stream_audio_to_scribe
from voice.usage import UsageTotals
from voice.wakeword import WakeWordDetector
from voice2 import scribe


class SelfReferring:
    """Like the real wake model and Picamera2: only a garbage collection frees it."""

    def __init__(self, *args, **kwargs):
        self.me = self
        self.models = {"hey_bloop": None}
        opened.append(weakref.ref(self))

    def close(self):
        pass


opened = []


def still_alive():
    return sum(1 for ref in opened if ref() is not None)


class CameraAndWakeModelTest(unittest.TestCase):
    def setUp(self):
        opened.clear()

    def test_loading_the_wake_model_again_frees_the_last_one(self):
        modules = {"openwakeword": types.ModuleType("openwakeword"), "openwakeword.model": mock.Mock(Model=SelfReferring)}
        with (
            tempfile.NamedTemporaryFile(suffix=".onnx") as model_file,
            mock.patch.dict(sys.modules, modules),
            mock.patch("voice.wakeword.ensure_feature_models"),
            mock.patch.object(WakeWordDetector, "_prime_model"),
        ):
            for _ in range(5):
                WakeWordDetector(model_file.name).load()

        self.assertEqual(len(opened), 5)
        self.assertLessEqual(still_alive(), 1)

    def start_camera(self, picamera2):
        modules = {"picamera2": mock.Mock(Picamera2=picamera2), "picamera2.encoders": mock.Mock()}
        with mock.patch.dict(sys.modules, modules), self.assertRaises(CameraUnavailable):
            CameraDriver().start(mock.Mock())

    def test_a_camera_that_will_not_start_frees_the_last_try(self):
        class BrokenCamera(SelfReferring):
            global_camera_info = staticmethod(lambda: [{"Model": "usb"}])

        for _ in range(5):
            self.start_camera(BrokenCamera)

        self.assertEqual(len(opened), 5)
        self.assertLessEqual(still_alive(), 1)

    def test_no_camera_is_never_opened(self):
        picamera2 = mock.Mock()
        picamera2.global_camera_info.return_value = []

        self.start_camera(picamera2)

        picamera2.assert_not_called()


class FakeSocket:
    def __init__(self, message=None):
        self.message = message
        self.closed = False

    async def recv(self):
        if self.message is None:
            await asyncio.Event().wait()
        return self.message

    async def close(self):
        self.closed = True


async def microphone():
    yield bytes(MIC_BLOCKSIZE * 2)
    await asyncio.sleep(0.05)
    yield bytes(MIC_BLOCKSIZE * 2)
    await asyncio.Event().wait()


class ScribeTest(unittest.IsolatedAsyncioTestCase):
    async def run_then_cancel(self, listening, socket):
        with mock.patch("websockets.connect", mock.AsyncMock(return_value=socket)):
            task = asyncio.create_task(listening)
            await asyncio.wait([task], timeout=0.2)
            task.cancel()
            await asyncio.wait([task])
        self.assertTrue(socket.closed)

    async def test_voice2_closes_a_socket_that_did_not_finish_opening(self):
        for socket in (FakeSocket("junk"), FakeSocket()):
            with self.subTest(message=socket.message):
                await self.run_then_cancel(scribe.connect("wss://scribe", "key", asyncio.Queue()), socket)

    async def test_voice1_closes_a_socket_that_did_not_finish_opening(self):
        for socket in (FakeSocket("junk"), FakeSocket()):
            with self.subTest(message=socket.message):
                listening = stream_audio_to_scribe(microphone(), asyncio.Queue(), "key", usage=UsageTotals())
                await self.run_then_cancel(listening, socket)


if __name__ == "__main__":
    unittest.main()
