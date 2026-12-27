"""
USB camera driver, for the Waveshare OV4689 4MP USB Camera (A).

The camera compresses its own JPEGs, so we pass them straight through instead
of encoding on the Pi. OpenCV comes from apt (python3-opencv), so the venv
needs --system-site-packages to see it.
"""

from __future__ import annotations

import logging
import threading
import time
from collections.abc import Callable
from typing import Any


# The /dev/videoN number can change between boots; this name does not.
CAMERA_DEVICE = "/dev/v4l/by-id/usb-SunplusIT_Inc_AK-Camera_JV-video-index0"

# The camera opens with its last exposure. If the view has changed since, the
# first second or so comes out far too bright or dark, so we throw it away.
WARMUP_SECONDS = 1.5


log = logging.getLogger(__name__)


class CameraUnavailable(RuntimeError):
    """Raised when OpenCV is missing or the camera will not open."""


class CameraDriver:
    """Streams JPEG frames from the USB camera on a background thread."""

    def __init__(self, size: tuple[int, int] = (1280, 720), fps: float = 10.0):
        self.size = size
        self.fps = fps
        self._thread: threading.Thread | None = None
        self._stopping = threading.Event()

    def start(
        self,
        sink: Callable[[bytes], None],
        vision_sink: Callable[[bytes, int, int], None] | None = None,
    ) -> None:
        """Open the camera and stream JPEGs to `sink` and grayscale pixels to `vision_sink`.

        Both are called from the capture thread, so they must be thread-safe.
        """
        try:
            import cv2
        except ImportError as exc:
            raise CameraUnavailable("OpenCV not installed (sudo apt install python3-opencv)") from exc

        capture = cv2.VideoCapture(CAMERA_DEVICE, cv2.CAP_V4L2)
        if not capture.isOpened():
            capture.release()
            raise CameraUnavailable(f"could not open {CAMERA_DEVICE}")
        capture.set(cv2.CAP_PROP_FOURCC, cv2.VideoWriter_fourcc(*"MJPG"))
        capture.set(cv2.CAP_PROP_FRAME_WIDTH, self.size[0])
        capture.set(cv2.CAP_PROP_FRAME_HEIGHT, self.size[1])
        # Hand us the camera's own JPEG bytes instead of decoded pixels.
        capture.set(cv2.CAP_PROP_CONVERT_RGB, 0)

        self._stopping.clear()
        self._thread = threading.Thread(
            target=self._stream, args=(capture, sink, vision_sink), name="camera-capture", daemon=True
        )
        self._thread.start()

    def is_running(self) -> bool:
        """False once the camera stops sending frames, such as when it is unplugged."""
        return self._thread is not None and self._thread.is_alive()

    def stop(self) -> None:
        """Release the camera."""
        if self._thread is None:
            return
        self._stopping.set()
        self._thread.join()
        self._thread = None

    def _stream(
        self,
        capture: Any,
        sink: Callable[[bytes], None],
        vision_sink: Callable[[bytes, int, int], None] | None,
    ) -> None:
        import cv2

        next_frame_time = time.monotonic() + WARMUP_SECONDS
        try:
            while not self._stopping.is_set():
                ok, jpeg = capture.read()
                if not ok:
                    log.error("camera stopped sending frames")
                    return

                # The camera ignores requests as slow as ours and runs at up to 30 fps, so skip the extra frames.
                now = time.monotonic()
                if now < next_frame_time:
                    continue
                next_frame_time = max(next_frame_time + 1 / self.fps, now)

                if vision_sink is not None:
                    gray = cv2.imdecode(jpeg, cv2.IMREAD_GRAYSCALE)
                    if gray is None:
                        log.warning("skipping a damaged camera frame")
                        continue
                    vision_sink(gray.tobytes(), gray.shape[1], gray.shape[0])
                sink(jpeg.tobytes())
        finally:
            capture.release()
