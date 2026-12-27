import os
import sys
import threading
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(__file__))
sys.path.insert(0, os.path.join(ROOT, "src"))

from drivers.camera import CameraDriver, CameraUnavailable

try:
    import cv2
    import numpy as np

    HAS_CV2 = True
except ImportError:
    HAS_CV2 = False


@unittest.skipUnless(HAS_CV2, "OpenCV is not installed")
class CameraDriverTest(unittest.TestCase):
    def setUp(self):
        self.capture = mock.Mock()
        self.jpeg = cv2.imencode(".jpg", np.full((4, 6, 3), 128, np.uint8))[1].reshape(1, -1)
        patcher = mock.patch("cv2.VideoCapture", return_value=self.capture)
        patcher.start()
        self.addCleanup(patcher.stop)
        warmup = mock.patch("drivers.camera.WARMUP_SECONDS", 0.0)
        warmup.start()
        self.addCleanup(warmup.stop)

    def run_until_unplugged(self, driver, *frames):
        self.capture.read.side_effect = [(True, frame) for frame in frames] + [(False, None)]
        jpegs, grays = [], []
        driver.start(jpegs.append, lambda *gray: grays.append(gray))
        driver._thread.join(timeout=2.0)
        return jpegs, grays

    def test_the_cameras_own_jpeg_is_passed_through_with_its_gray_pixels(self):
        jpegs, grays = self.run_until_unplugged(CameraDriver(), self.jpeg)

        self.assertEqual(jpegs, [self.jpeg.tobytes()])
        pixels, width, height = grays[0]
        self.assertEqual((len(pixels), width, height), (24, 6, 4))

    def test_extra_frames_are_skipped(self):
        jpegs, _ = self.run_until_unplugged(CameraDriver(fps=0.01), self.jpeg, self.jpeg, self.jpeg)

        self.assertEqual(len(jpegs), 1)

    def test_frames_are_skipped_while_the_exposure_settles(self):
        with mock.patch("drivers.camera.WARMUP_SECONDS", 60.0):
            jpegs, grays = self.run_until_unplugged(CameraDriver(), self.jpeg, self.jpeg)

        self.assertEqual((jpegs, grays), ([], []))

    def test_a_damaged_frame_is_skipped(self):
        damaged = np.zeros((1, 10), np.uint8)

        jpegs, grays = self.run_until_unplugged(CameraDriver(fps=1e9), damaged, self.jpeg)

        self.assertEqual(len(jpegs), 1)
        self.assertEqual(len(grays), 1)

    def test_an_unplugged_camera_is_released_and_no_longer_running(self):
        driver = CameraDriver()

        self.run_until_unplugged(driver, self.jpeg)

        self.assertFalse(driver.is_running())
        self.capture.release.assert_called_once()

    def test_stop_releases_the_camera(self):
        self.capture.read.return_value = (True, self.jpeg)
        got_frame = threading.Event()
        driver = CameraDriver()
        driver.start(lambda jpeg: got_frame.set())
        self.assertTrue(got_frame.wait(2.0))
        self.assertTrue(driver.is_running())

        driver.stop()

        self.assertFalse(driver.is_running())
        self.capture.release.assert_called_once()

    def test_a_camera_that_will_not_open_is_released(self):
        self.capture.isOpened.return_value = False

        with self.assertRaises(CameraUnavailable):
            CameraDriver().start(mock.Mock())

        self.capture.release.assert_called_once()


if __name__ == "__main__":
    unittest.main()
