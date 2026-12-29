import json
import os
import sys
import tempfile
import time
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(__file__))
sys.path.insert(0, os.path.join(ROOT, "src"))

from config.vision import VisionConfig
from robot_vision import (
    CameraFetchError,
    DetectorUnavailable,
    VisionService,
    YuNetFaceDetector,
    fetch_snapshot_http,
    normalize_box,
    voice_wants_faces,
)


def write_config(path: str, values: dict) -> None:
    with open(path, "w") as file_obj:
        json.dump(values, file_obj)


def bump_mtime(path: str, seconds: float = 2.0) -> None:
    """Bump mtime forward so the service notices a config change without flaky timing."""
    stat = os.stat(path)
    os.utime(path, (stat.st_atime, stat.st_mtime + seconds))


class FakeClock:
    def __init__(self, start: float = 1000.0):
        self.now = start

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += seconds


def make_service(
    config_path: str,
    *,
    fetch_snapshot=None,
    detector_factory=None,
    clock=None,
    profile_every=0,
    faces_wanted=lambda: False,
):
    published: list[dict] = []
    fetched_urls: list[str] = []

    def default_fetch(url):
        fetched_urls.append(url)
        return b"fake-jpeg"

    def default_detector(_jpeg):
        return [(100, 200, 50, 80)], 1000, 800

    def default_factory():
        return default_detector

    service = VisionService(
        config_path=config_path,
        camera_url="http://camera/snapshot.jpg",
        publish=published.append,
        fetch_snapshot=fetch_snapshot or default_fetch,
        detector_factory=detector_factory or default_factory,
        faces_wanted=faces_wanted,
        time_fn=clock or FakeClock(),
        profile_every=profile_every,
    )
    return service, published, fetched_urls


class NormalizeBoxTest(unittest.TestCase):
    def test_normalize_box_scales_to_image_size(self):
        box = normalize_box((100, 200, 50, 80), 1000, 800)

        self.assertAlmostEqual(box["x"], 0.1)
        self.assertAlmostEqual(box["y"], 0.25)
        self.assertAlmostEqual(box["width"], 0.05)
        self.assertAlmostEqual(box["height"], 0.1)

    def test_normalize_box_rejects_zero_image_size(self):
        with self.assertRaises(ValueError):
            normalize_box((0, 0, 1, 1), 0, 100)


class FetchSnapshotHttpTest(unittest.TestCase):
    def test_the_cameras_jpeg_is_returned(self):
        class FakeResponse:
            def __enter__(self):
                return self

            def __exit__(self, *_args):
                return False

            def read(self):
                return b"jpeg"

        with mock.patch("robot_vision.urllib.request.urlopen", return_value=FakeResponse()):
            self.assertEqual(fetch_snapshot_http("http://camera/snapshot.jpg"), b"jpeg")

    def test_a_camera_that_does_not_answer_is_a_fetch_error(self):
        with mock.patch("robot_vision.urllib.request.urlopen", side_effect=OSError("refused")):
            with self.assertRaises(CameraFetchError):
                fetch_snapshot_http("http://camera/snapshot.jpg")


class FakeImage:
    def __init__(self, height, width):
        self.shape = (height, width, 3)


class FakeYuNet:
    """Stands in for cv2.FaceDetectorYN: it finds what the test says, in a picture of the size it was told."""

    def __init__(self, found):
        self.found = found
        self.detected = []

    def setInputSize(self, size):
        self.size = size

    def detect(self, image):
        self.detected.append((self.size, image.shape))
        return 1, self.found


class FakeCv2:
    IMREAD_COLOR = 1
    INTER_AREA = 3
    error = RuntimeError

    def __init__(self, yunet, picture=FakeImage(720, 1280)):
        self.yunet = yunet
        self.picture = picture
        self.threads = None
        self.FaceDetectorYN = self

    def setNumThreads(self, threads):
        self.threads = threads

    def create(self, model_path, _config, _size, score_threshold):
        self.model_path = model_path
        if self.yunet is None:
            raise self.error("no such file")
        return self.yunet

    def imdecode(self, _buffer, _mode):
        return self.picture

    def resize(self, _image, size, interpolation=None):
        return FakeImage(size[1], size[0])


class FakeNumpy:
    uint8 = object()

    def frombuffer(self, data, dtype=None):
        return data


class YuNetFaceDetectorTest(unittest.TestCase):
    def detector(self, cv2):
        with mock.patch.dict(sys.modules, {"cv2": cv2, "numpy": FakeNumpy()}):
            return YuNetFaceDetector()

    def test_the_model_is_the_one_in_the_repo_and_runs_on_one_thread(self):
        cv2 = FakeCv2(FakeYuNet(None))

        self.detector(cv2)

        self.assertEqual(cv2.model_path, os.path.join(ROOT, "models", "face", "face_detection_yunet_2023mar.onnx"))
        self.assertTrue(os.path.exists(cv2.model_path))
        self.assertEqual(cv2.threads, 1)

    def test_a_model_that_will_not_load_reports_detector_unavailable(self):
        with self.assertRaises(DetectorUnavailable) as context:
            self.detector(FakeCv2(None))

        self.assertIn("could not load the face model", str(context.exception))

    def test_a_large_picture_is_made_small_for_the_detector_and_its_boxes_scaled_back(self):
        # A row is the box, five points on the face, and the score.
        yunet = FakeYuNet([[50.0, 60.0, 40.0, 30.0] + [0.0] * 10 + [0.9]])

        faces, image_width, image_height = self.detector(FakeCv2(yunet))(b"jpeg")

        self.assertEqual(yunet.detected, [((320, 180), (180, 320, 3))])
        self.assertEqual((image_width, image_height), (1280, 720))
        self.assertEqual(faces, [(200, 240, 160, 120)])

    def test_a_small_picture_is_left_as_it_is(self):
        yunet = FakeYuNet([[10.0, 20.0, 30.0, 40.0] + [0.0] * 10 + [0.9]])

        faces, image_width, image_height = self.detector(FakeCv2(yunet, FakeImage(180, 320)))(b"jpeg")

        self.assertEqual(yunet.detected, [((320, 180), (180, 320, 3))])
        self.assertEqual((image_width, image_height), (320, 180))
        self.assertEqual(faces, [(10, 20, 30, 40)])

    def test_a_picture_with_no_face_has_no_boxes(self):
        self.assertEqual(self.detector(FakeCv2(FakeYuNet(None)))(b"jpeg"), ([], 1280, 720))

    def test_a_jpeg_that_will_not_decode_is_a_fetch_error(self):
        with self.assertRaises(CameraFetchError):
            self.detector(FakeCv2(FakeYuNet(None), picture=None))(b"damaged")


class VisionServiceTest(unittest.TestCase):
    def test_disabled_mode_does_not_fetch_snapshots(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            config_path = os.path.join(tmpdir, "vision.json")
            write_config(config_path, {"enabled": False, "detection_rate_hz": 2.0})

            service, published, fetched = make_service(config_path)
            sleep_seconds = service.tick()

        self.assertEqual(fetched, [])
        self.assertEqual(len(published), 1)
        self.assertEqual(published[0]["status"], "disabled")
        self.assertFalse(published[0]["enabled"])
        self.assertEqual(published[0]["faces"], [])
        self.assertEqual(sleep_seconds, 0.5)

    def test_disabled_mode_still_detects_while_another_service_wants_faces(self):
        wanted = [True]
        with tempfile.TemporaryDirectory() as tmpdir:
            config_path = os.path.join(tmpdir, "vision.json")
            write_config(config_path, {"enabled": False, "detection_rate_hz": 2.0})
            clock = FakeClock()
            service, published, fetched = make_service(config_path, clock=clock, faces_wanted=lambda: wanted[0])
            service.tick()
            wanted[0] = False
            clock.advance(1.0)
            service.tick()
            with open(config_path) as config_file:
                saved = json.load(config_file)

        self.assertEqual(len(fetched), 1)
        self.assertEqual([message["status"] for message in published], ["detecting", "disabled"])
        self.assertEqual(len(published[0]["faces"]), 1)
        self.assertFalse(saved["enabled"])      # the switch is as it was left

    def test_voice_wants_faces_only_while_it_is_up_to_date_and_says_so(self):
        voice = {"faces_wanted": True}
        for around, wanted in [
            (None, False),
            ({"sources": {"voice": {"stale": True}}, "voice": voice}, False),
            ({"sources": {"voice": {"stale": False}}, "voice": {"faces_wanted": False}}, False),
            ({"sources": {"voice": {"stale": False}}, "voice": voice}, True),
        ]:
            with self.subTest(around), mock.patch("robot_vision.read_telemetry_snapshot", return_value=around):
                self.assertEqual(voice_wants_faces(), wanted)

    def test_disabled_mode_publishes_at_most_twice_a_second(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            config_path = os.path.join(tmpdir, "vision.json")
            write_config(config_path, {"enabled": False, "detection_rate_hz": 2.0})

            clock = FakeClock(start=100.0)
            service, published, _ = make_service(config_path, clock=clock)

            service.tick()
            clock.advance(0.2)
            service.tick()
            clock.advance(0.9)
            service.tick()

        self.assertEqual(len(published), 2)

    def test_enabled_mode_fetches_and_publishes_normalized_faces(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            config_path = os.path.join(tmpdir, "vision.json")
            write_config(config_path, {"enabled": True, "detection_rate_hz": 2.0})

            service, published, fetched = make_service(config_path)
            sleep_seconds = service.tick()

        self.assertEqual(fetched, ["http://camera/snapshot.jpg"])
        self.assertEqual(len(published), 1)
        message = published[0]
        self.assertEqual(message["status"], "detecting")
        self.assertEqual(message["image_width"], 1000)
        self.assertEqual(message["image_height"], 800)
        self.assertEqual(len(message["faces"]), 1)
        self.assertAlmostEqual(message["faces"][0]["x"], 0.1)
        self.assertAlmostEqual(message["faces"][0]["width"], 0.05)
        self.assertEqual(sleep_seconds, 0.5)

    def test_while_faces_are_wanted_the_pictures_come_faster_from_that_moment(self):
        wanted = [False]
        with tempfile.TemporaryDirectory() as tmpdir:
            config_path = os.path.join(tmpdir, "vision.json")
            write_config(config_path, {"enabled": True, "detection_rate_hz": 0.5, "conversation_rate_hz": 4.0})
            clock = FakeClock()
            service, published, fetched = make_service(config_path, clock=clock, faces_wanted=lambda: wanted[0])

            self.assertEqual(service.tick(), 0.5)       # the next picture is two seconds off
            wanted[0] = True
            clock.advance(0.5)
            self.assertEqual(service.tick(), 0.25)      # a picture now, and four a second
            clock.advance(0.25)
            self.assertEqual(service.tick(), 0.25)
            wanted[0] = False
            clock.advance(0.25)
            self.assertEqual(service.tick(), 0.5)       # one more now, then slowly again
            clock.advance(0.5)
            service.tick()

        self.assertEqual(len(fetched), 4)
        self.assertEqual([message["detection_rate_hz"] for message in published], [0.5, 4.0, 4.0, 0.5, 0.5])

    def test_between_two_pictures_the_last_faces_are_sent_again_so_they_never_go_stale(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            config_path = os.path.join(tmpdir, "vision.json")
            write_config(config_path, {"enabled": True, "detection_rate_hz": 0.5})
            clock = FakeClock(start=100.0)
            service, published, fetched = make_service(config_path, clock=clock)

            self.assertEqual(service.tick(), 0.5)
            clock.advance(0.5)
            self.assertEqual(service.tick(), 0.5)

        self.assertEqual(len(fetched), 1)   # no new picture yet
        self.assertEqual(published, [published[0]] * 2)     # the same faces, with the time they were found
        self.assertEqual(published[1]["last_detection_time"], 100.0)

    def test_detected_faces_are_logged(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            config_path = os.path.join(tmpdir, "vision.json")
            write_config(config_path, {"enabled": True, "detection_rate_hz": 2.0})

            service, _published, _fetched = make_service(config_path)
            with self.assertLogs("robot-vision", level="INFO") as logs:
                service.tick()

        self.assertIn("detected 1 face(s)", "\n".join(logs.output))

    def test_profile_logs_stage_timings_when_enabled(self):
        class ProfilingDetector:
            last_profile = {"prep": 0.001, "resize": 0.002, "detect": 0.003}

            def __call__(self, _frame):
                return [(100, 200, 50, 80)], 1000, 800

        def factory():
            return ProfilingDetector()

        with tempfile.TemporaryDirectory() as tmpdir:
            config_path = os.path.join(tmpdir, "vision.json")
            write_config(config_path, {"enabled": True, "detection_rate_hz": 2.0})

            service, _published, _fetched = make_service(
                config_path,
                detector_factory=factory,
                profile_every=1,
            )
            with self.assertLogs("robot-vision", level="INFO") as logs:
                service.tick()

        output = "\n".join(logs.output)
        self.assertIn("vision profile:", output)
        self.assertIn("fetch=", output)
        self.assertIn("prep=", output)
        self.assertIn("resize=", output)
        self.assertIn("detect=", output)

    def test_detector_tuning_config_is_applied_live(self):
        seen = {}

        class ConfigurableDetector:
            detection_max_width = 320

            def __call__(self, _frame):
                seen["detection_max_width"] = self.detection_max_width
                return [], 1000, 800

        def factory():
            return ConfigurableDetector()

        with tempfile.TemporaryDirectory() as tmpdir:
            config_path = os.path.join(tmpdir, "vision.json")
            write_config(
                config_path,
                {
                    "enabled": True,
                    "detection_rate_hz": 2.0,
                    "detection_max_width": 480,
                },
            )

            service, _published, _fetched = make_service(config_path, detector_factory=factory)
            service.tick()

        self.assertEqual(seen["detection_max_width"], 480)

    def test_camera_fetch_failure_publishes_camera_unavailable(self):
        def failing_fetch(_url):
            raise CameraFetchError("connection refused")

        with tempfile.TemporaryDirectory() as tmpdir:
            config_path = os.path.join(tmpdir, "vision.json")
            write_config(config_path, {"enabled": True, "detection_rate_hz": 2.0})

            clock = FakeClock(start=100.0)
            service, published, _ = make_service(
                config_path, fetch_snapshot=failing_fetch, clock=clock
            )
            service.tick()
            clock.advance(0.5)
            service.tick()

        self.assertEqual(len(published), 2)
        for message in published:
            self.assertEqual(message["status"], "camera_unavailable")
            self.assertEqual(message["error"], "connection refused")
            self.assertEqual(message["faces"], [])

    def test_detector_decode_failure_publishes_camera_unavailable(self):
        def decode_failing_detector(_jpeg):
            raise CameraFetchError("could not decode jpeg")

        def factory():
            return decode_failing_detector

        with tempfile.TemporaryDirectory() as tmpdir:
            config_path = os.path.join(tmpdir, "vision.json")
            write_config(config_path, {"enabled": True, "detection_rate_hz": 2.0})

            service, published, fetched = make_service(config_path, detector_factory=factory)
            service.tick()

        self.assertEqual(fetched, ["http://camera/snapshot.jpg"])
        self.assertEqual(len(published), 1)
        self.assertEqual(published[0]["status"], "camera_unavailable")
        self.assertEqual(published[0]["error"], "could not decode jpeg")

    def test_detector_factory_unavailable_publishes_detector_unavailable(self):
        def failing_factory():
            raise DetectorUnavailable("OpenCV not installed: no module")

        with tempfile.TemporaryDirectory() as tmpdir:
            config_path = os.path.join(tmpdir, "vision.json")
            write_config(config_path, {"enabled": True, "detection_rate_hz": 2.0})

            service, published, fetched = make_service(
                config_path, detector_factory=failing_factory
            )
            service.tick()

        self.assertEqual(fetched, [])
        self.assertEqual(len(published), 1)
        self.assertEqual(published[0]["status"], "detector_unavailable")
        self.assertIn("OpenCV", published[0]["error"])

    def test_detector_runtime_failure_publishes_detector_unavailable(self):
        def detector(_jpeg):
            raise DetectorUnavailable("cascade missing")

        def factory():
            return detector

        with tempfile.TemporaryDirectory() as tmpdir:
            config_path = os.path.join(tmpdir, "vision.json")
            write_config(config_path, {"enabled": True, "detection_rate_hz": 2.0})

            service, published, _ = make_service(config_path, detector_factory=factory)
            service.tick()

        self.assertEqual(published[-1]["status"], "detector_unavailable")
        self.assertEqual(published[-1]["error"], "cascade missing")

    def test_invalid_config_keeps_last_good_config_and_publishes_error(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            config_path = os.path.join(tmpdir, "vision.json")
            write_config(config_path, {"enabled": True, "detection_rate_hz": 4.0})

            service, published, _ = make_service(config_path)
            service.tick()
            self.assertEqual(published[-1]["status"], "detecting")
            self.assertEqual(service.config.detection_rate_hz, 4.0)

            with open(config_path, "w") as file_obj:
                file_obj.write("{not valid json")
            bump_mtime(config_path)

            service.tick()

        self.assertEqual(published[-1]["status"], "error")
        self.assertEqual(service.config.detection_rate_hz, 4.0)
        self.assertTrue(service.config.enabled)

    def test_low_detection_rate_wakes_about_once_per_second(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            config_path = os.path.join(tmpdir, "vision.json")
            write_config(config_path, {"enabled": True, "detection_rate_hz": 0.2})

            clock = FakeClock(start=100.0)
            service, _published, fetched = make_service(config_path, clock=clock)

            sleeps = []
            for _ in range(6):
                sleeps.append(service.tick())
                clock.advance(1.0)

        for sleep_seconds in sleeps:
            self.assertLessEqual(sleep_seconds, 1.0)
        self.assertEqual(len(fetched), 2)

    def test_missing_config_uses_defaults(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            config_path = os.path.join(tmpdir, "missing.json")

            service, published, fetched = make_service(config_path)
            service.tick()

        self.assertEqual(len(fetched), 1)
        self.assertEqual(published[-1]["status"], "detecting")
        self.assertEqual(published[-1]["detection_rate_hz"], VisionConfig().detection_rate_hz)


if __name__ == "__main__":
    unittest.main()
