import asyncio
import os
import sys
import threading
import unittest

ROOT = os.path.dirname(os.path.dirname(__file__))
sys.path.insert(0, os.path.join(ROOT, "src"))


ROBOT_CAMERA_IMPORT_ERROR = None
try:
    from aiohttp.test_utils import TestClient, TestServer

    from drivers.camera import CameraUnavailable
    from robot_camera import (
        CameraServiceState,
        FrameStore,
        MJPEG_BOUNDARY,
        VisionFrameStore,
        build_app,
        mjpeg_part,
        wait_for_frame,
        wait_for_vision_frame,
    )
except ModuleNotFoundError as exc:
    if exc.name != "aiohttp":
        raise
    ROBOT_CAMERA_IMPORT_ERROR = exc


@unittest.skipIf(ROBOT_CAMERA_IMPORT_ERROR is not None, "aiohttp is not installed")
class FrameStoreTest(unittest.IsolatedAsyncioTestCase):
    async def test_latest_is_none_before_any_publish(self):
        store = FrameStore(asyncio.get_running_loop())

        self.assertIsNone(store.latest())

    async def test_latest_returns_most_recent_published_jpeg(self):
        store = FrameStore(asyncio.get_running_loop())

        store.publish(b"first-jpeg")
        self.assertEqual(store.latest(), b"first-jpeg")

        store.publish(b"second-jpeg")
        self.assertEqual(store.latest(), b"second-jpeg")

    async def test_wait_for_next_returns_frame_published_after_wait(self):
        store = FrameStore(asyncio.get_running_loop())
        store.publish(b"already-here")

        async def publish_after_delay():
            await asyncio.sleep(0.01)
            store.publish(b"streamed")

        publisher = asyncio.create_task(publish_after_delay())
        try:
            result = await asyncio.wait_for(store.wait_for_next(), timeout=1.0)
        finally:
            await publisher

        self.assertEqual(result, b"streamed")


@unittest.skipIf(ROBOT_CAMERA_IMPORT_ERROR is not None, "aiohttp is not installed")
class VisionFrameStoreTest(unittest.IsolatedAsyncioTestCase):
    async def test_latest_returns_most_recent_gray_frame(self):
        store = VisionFrameStore(asyncio.get_running_loop())

        store.publish(b"\x01\x02\x03\x04", 2, 2)

        frame = store.latest()
        self.assertIsNotNone(frame)
        self.assertEqual(frame.data, b"\x01\x02\x03\x04")
        self.assertEqual(frame.width, 2)
        self.assertEqual(frame.height, 2)


@unittest.skipIf(ROBOT_CAMERA_IMPORT_ERROR is not None, "aiohttp is not installed")
class MjpegPartTest(unittest.TestCase):
    def test_mjpeg_part_emits_boundary_headers_and_trailing_crlf(self):
        chunk = mjpeg_part(b"\xff\xd8\xff\xe0FAKE", boundary="my-boundary")

        self.assertEqual(
            chunk,
            b"--my-boundary\r\n"
            b"Content-Type: image/jpeg\r\n"
            b"Content-Length: 8\r\n"
            b"\r\n"
            b"\xff\xd8\xff\xe0FAKE"
            b"\r\n",
        )

    def test_mjpeg_part_uses_default_boundary_when_unspecified(self):
        chunk = mjpeg_part(b"x")

        self.assertTrue(chunk.startswith(f"--{MJPEG_BOUNDARY}\r\n".encode("ascii")))


@unittest.skipIf(ROBOT_CAMERA_IMPORT_ERROR is not None, "aiohttp is not installed")
class CameraServiceHandlersTest(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.store = FrameStore(asyncio.get_running_loop())
        self.vision_store = VisionFrameStore(asyncio.get_running_loop())
        self.state = CameraServiceState(
            self.store,
            vision_store=self.vision_store,
            first_frame_timeout=0.01,
        )
        self.client = TestClient(TestServer(build_app(self.state)))
        await self.client.start_server()

    async def asyncTearDown(self):
        await self.client.close()

    async def test_health_returns_503_when_camera_failed_to_open(self):
        self.state.camera_ok = False
        self.state.error = "fake camera failure"

        async with self.client.get("/health") as resp:
            self.assertEqual(resp.status, 503)
            payload = await resp.json()

        self.assertEqual(
            payload, {"status": "unavailable", "error": "fake camera failure"}
        )

    async def test_health_returns_ok_with_frame_flag_when_camera_running(self):
        self.state.camera_ok = True
        self.store.publish(b"any-jpeg")

        async with self.client.get("/health") as resp:
            self.assertEqual(resp.status, 200)
            payload = await resp.json()

        self.assertEqual(payload, {"status": "ok", "has_frame": True, "active_streams": 0})

    async def test_snapshot_returns_503_before_first_frame(self):
        self.state.camera_ok = True

        async with self.client.get("/snapshot.jpg") as resp:
            self.assertEqual(resp.status, 503)

    async def test_snapshot_returns_latest_jpeg_bytes(self):
        self.state.camera_ok = True
        self.store.publish(b"\xff\xd8\xff\xe0FAKEJPEG")

        async with self.client.get("/snapshot.jpg") as resp:
            self.assertEqual(resp.status, 200)
            self.assertEqual(resp.headers["Content-Type"], "image/jpeg")
            body = await resp.read()

        self.assertEqual(body, b"\xff\xd8\xff\xe0FAKEJPEG")

    async def test_vision_gray_returns_raw_frame_with_dimensions(self):
        self.state.camera_ok = True
        self.vision_store.publish(b"\x00\x01\x02\x03", 2, 2)

        async with self.client.get("/vision.gray") as resp:
            self.assertEqual(resp.status, 200)
            self.assertEqual(resp.headers["Content-Type"], "application/octet-stream")
            self.assertEqual(resp.headers["X-Frame-Width"], "2")
            self.assertEqual(resp.headers["X-Frame-Height"], "2")
            self.assertEqual(resp.headers["X-Frame-Format"], "gray8")
            body = await resp.read()

        self.assertEqual(body, b"\x00\x01\x02\x03")

    async def test_stream_returns_503_before_first_frame(self):
        self.state.camera_ok = True

        async with self.client.get("/stream.mjpg") as resp:
            self.assertEqual(resp.status, 503)

    async def test_stream_emits_published_frame_as_mjpeg_part(self):
        self.state.camera_ok = True
        self.store.publish(b"initial-jpeg")

        async with self.client.get("/stream.mjpg") as resp:
            self.assertEqual(resp.status, 200)
            self.assertEqual(
                resp.headers["Content-Type"],
                f"multipart/x-mixed-replace; boundary={MJPEG_BOUNDARY}",
            )

            target = mjpeg_part(b"streamed-jpeg")
            publisher = asyncio.create_task(
                self._publish_repeatedly(b"streamed-jpeg")
            )
            try:
                buffer = await asyncio.wait_for(
                    self._read_until(resp.content, target), timeout=2.0
                )
            finally:
                publisher.cancel()
                try:
                    await publisher
                except asyncio.CancelledError:
                    pass

        self.assertIn(target, buffer)

    async def test_stream_reopens_the_camera_when_frames_stop(self):
        drivers = []

        def open_camera():
            drivers.append(FakeCameraDriver())
            return drivers[-1]

        self.state._driver_factory = open_camera
        self.state.first_frame_timeout = 0.1

        async with self.client.get("/stream.mjpg") as resp:
            await asyncio.wait_for(self._read_until(resp.content, b"fake-frame"), timeout=2.0)
            drivers[0].started = False
            async with asyncio.timeout(2.0):
                while len(drivers) < 2:
                    await asyncio.sleep(0.01)
            publisher = asyncio.create_task(self._publish_repeatedly(b"back-again"))
            try:
                await asyncio.wait_for(self._read_until(resp.content, b"back-again"), timeout=2.0)
            finally:
                publisher.cancel()

    async def _publish_repeatedly(self, jpeg: bytes) -> None:
        while True:
            self.store.publish(jpeg)
            await asyncio.sleep(0.01)

    @staticmethod
    async def _read_until(content, marker: bytes) -> bytes:
        buffer = b""
        while marker not in buffer:
            chunk = await content.read(4096)
            if not chunk:
                raise AssertionError(
                    f"stream closed before {marker!r}; got {buffer!r}"
                )
            buffer += chunk
        return buffer


@unittest.skipIf(ROBOT_CAMERA_IMPORT_ERROR is not None, "aiohttp is not installed")
class CameraServiceLifecycleTest(unittest.IsolatedAsyncioTestCase):
    async def test_camera_starts_on_demand_and_stops_after_idle_timeout(self):
        store = FrameStore(asyncio.get_running_loop())
        vision_store = VisionFrameStore(asyncio.get_running_loop())
        driver = FakeCameraDriver()
        state = CameraServiceState(
            store,
            vision_store=vision_store,
            driver_factory=lambda: driver,
            idle_timeout=0.01,
            first_frame_timeout=0.5,
            loop=asyncio.get_running_loop(),
        )

        self.assertFalse(state.camera_ok)

        self.assertTrue(await state.ensure_started())
        self.assertIsNotNone(await wait_for_frame(state))
        self.assertIsNotNone(await wait_for_vision_frame(state))
        state.schedule_idle_stop()
        await asyncio.sleep(0.05)

        self.assertFalse(driver.started)
        self.assertFalse(state.camera_ok)
        self.assertIsNone(store.latest())
        self.assertIsNone(vision_store.latest())

    async def test_active_stream_keeps_camera_running_until_release(self):
        store = FrameStore(asyncio.get_running_loop())
        driver = FakeCameraDriver()
        state = CameraServiceState(
            store,
            driver_factory=lambda: driver,
            idle_timeout=0.01,
            first_frame_timeout=0.5,
            loop=asyncio.get_running_loop(),
        )

        state.acquire_stream()
        self.assertTrue(await state.ensure_started())
        state.schedule_idle_stop()
        await asyncio.sleep(0.05)
        self.assertTrue(driver.started)

        state.release_stream()
        await asyncio.sleep(0.05)
        self.assertFalse(driver.started)

    async def test_concurrent_first_clients_start_camera_once(self):
        store = FrameStore(asyncio.get_running_loop())
        driver = FakeCameraDriver()
        state = CameraServiceState(
            store,
            driver_factory=lambda: driver,
            idle_timeout=0.01,
            first_frame_timeout=0.5,
            loop=asyncio.get_running_loop(),
        )

        await asyncio.gather(state.ensure_started(), state.ensure_started())

        self.assertEqual(driver.starts, 1)
        state.stop_camera(force=True)

    async def test_unplugged_camera_is_reopened_and_its_last_frame_dropped(self):
        store = FrameStore(asyncio.get_running_loop())
        first_driver = FakeCameraDriver()
        second_driver = FakeCameraDriver()
        drivers = iter((first_driver, UnpluggedCameraDriver(), second_driver))
        state = CameraServiceState(store, driver_factory=lambda: next(drivers))

        self.assertTrue(await state.ensure_started())
        first_driver.started = False

        self.assertFalse(await state.ensure_started())
        self.assertFalse(state.camera_ok)
        self.assertIsNone(store.latest())

        self.assertTrue(await state.ensure_started())
        self.assertEqual(second_driver.starts, 1)
        self.assertEqual(store.latest(), b"fake-frame")

    async def test_camera_waits_for_idle_stop_before_restarting(self):
        store = FrameStore(asyncio.get_running_loop())
        first_driver = BlockingStopCameraDriver()
        second_driver = FakeCameraDriver()
        drivers = iter((first_driver, second_driver))
        state = CameraServiceState(
            store,
            driver_factory=lambda: next(drivers),
            idle_timeout=0.01,
            first_frame_timeout=0.5,
            loop=asyncio.get_running_loop(),
        )

        self.assertTrue(await state.ensure_started())
        state._idle_stop()
        self.assertTrue(await asyncio.to_thread(first_driver.stop_started.wait, 1.0))

        restart = asyncio.create_task(state.ensure_started())
        await asyncio.sleep(0.02)
        self.assertEqual(second_driver.starts, 0)

        first_driver.allow_stop.set()
        self.assertTrue(await restart)
        self.assertEqual(second_driver.starts, 1)
        state.stop_camera(force=True)


class FakeCameraDriver:
    def __init__(self):
        self.started = False
        self.starts = 0

    def start(self, sink, vision_sink=None):
        self.starts += 1
        self.started = True
        sink(b"fake-frame")
        if vision_sink is not None:
            vision_sink(b"\x00", 1, 1)

    def is_running(self):
        return self.started

    def stop(self):
        self.started = False


class UnpluggedCameraDriver(FakeCameraDriver):
    def start(self, sink, vision_sink=None):
        raise CameraUnavailable("unplugged")


class BlockingStopCameraDriver(FakeCameraDriver):
    def __init__(self):
        super().__init__()
        self.stop_started = threading.Event()
        self.allow_stop = threading.Event()

    def stop(self):
        self.stop_started.set()
        self.allow_stop.wait(timeout=1.0)
        super().stop()


if __name__ == "__main__":
    unittest.main()
