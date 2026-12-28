#!/usr/bin/env python3
"""Vision service: polls camera snapshots, detects faces, publishes telemetry."""

from __future__ import annotations

import argparse
import os
import signal
import threading
import time
import urllib.error
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from config.vision import (
    DEFAULT_CONFIG_PATH,
    VisionConfig,
    VisionConfigError,
    load_vision_config,
)
from lib.log import setup_logging
from telemetry.messages import vision_update
from telemetry.paths import DEFAULT_PUBLISH_SOCKET, DEFAULT_SUBSCRIBE_SOCKET
from telemetry.socket_client import publish_message, read_telemetry_snapshot


DEFAULT_CAMERA_URL = "http://127.0.0.1:8081/vision.gray"
DEFAULT_SNAPSHOT_TIMEOUT = 3.0
# The telemetry hub calls a source stale after a second without a message. So the service wakes twice a second,
# and between two pictures it sends its last result again.
CONFIG_POLL_INTERVAL = 0.5
DISABLED_PUBLISH_INTERVAL = 0.5
log = setup_logging("robot-vision")

PixelBox = tuple[int, int, int, int]
DetectorResult = tuple[list[PixelBox], int, int]


@dataclass(frozen=True)
class GrayFrame:
    data: bytes
    width: int
    height: int


CameraFrame = bytes | GrayFrame
Detector = Callable[[CameraFrame], DetectorResult]


class CameraFetchError(RuntimeError):
    """Raised when fetching a camera snapshot fails."""


class DetectorUnavailable(RuntimeError):
    """Raised when the face detector cannot be created or run."""


def normalize_box(box: PixelBox, image_width: int, image_height: int) -> dict[str, float]:
    if image_width <= 0 or image_height <= 0:
        raise ValueError("image dimensions must be positive")
    x, y, width, height = box
    return {
        "x": x / image_width,
        "y": y / image_height,
        "width": width / image_width,
        "height": height / image_height,
    }


def fetch_snapshot_http(url: str, timeout: float = DEFAULT_SNAPSHOT_TIMEOUT) -> CameraFrame:
    try:
        with urllib.request.urlopen(url, timeout=timeout) as response:
            body = response.read()
            if response.headers.get("X-Frame-Format") != "gray8":
                return body

            width = int(response.headers["X-Frame-Width"])
            height = int(response.headers["X-Frame-Height"])
            if len(body) != width * height:
                raise CameraFetchError("gray frame size did not match dimensions")
            return GrayFrame(body, width, height)
    except (urllib.error.URLError, OSError, ValueError, KeyError) as exc:
        raise CameraFetchError(str(exc)) from exc


class HaarFaceDetector:
    """OpenCV Haar cascade face detector. Imports cv2 lazily so tests don't need it."""

    def __init__(self):
        try:
            import cv2  # type: ignore[import-not-found]
            import numpy  # type: ignore[import-not-found]
        except ImportError as exc:
            raise DetectorUnavailable(f"OpenCV not installed: {exc}") from exc

        cascade_name = "haarcascade_frontalface_default.xml"
        cascade_paths = [
            os.path.join("/usr/share/opencv4/haarcascades", cascade_name),
            os.path.join("/usr/share/opencv/haarcascades", cascade_name),
        ]
        cv2_data = getattr(cv2, "data", None)
        if cv2_data is not None:
            cascade_paths.insert(0, os.path.join(cv2_data.haarcascades, cascade_name))

        cascade_path = next((path for path in cascade_paths if os.path.exists(path)), cascade_paths[0])
        cascade = cv2.CascadeClassifier(cascade_path)
        if cascade.empty():
            raise DetectorUnavailable(f"could not load Haar cascade at {cascade_path}")

        self._cv2 = cv2
        self._numpy = numpy
        self._cascade = cascade
        defaults = VisionConfig()
        self.detection_max_width = defaults.detection_max_width
        self.haar_scale_factor = defaults.haar_scale_factor
        self.haar_min_size = defaults.haar_min_size
        self.last_profile: dict[str, float] = {}

    def __call__(self, frame: CameraFrame) -> DetectorResult:
        cv2 = self._cv2
        numpy = self._numpy

        prep_started = time.perf_counter()
        if isinstance(frame, GrayFrame):
            gray = numpy.frombuffer(frame.data, dtype=numpy.uint8).reshape((frame.height, frame.width))
            width = frame.width
            height = frame.height
        else:
            buffer = numpy.frombuffer(frame, dtype=numpy.uint8)
            gray = cv2.imdecode(buffer, cv2.IMREAD_GRAYSCALE)
            if gray is None:
                raise CameraFetchError("could not decode jpeg")
            height, width = gray.shape[:2]
        prep_seconds = time.perf_counter() - prep_started

        detect_gray = gray
        scale = 1.0
        resize_seconds = 0.0
        if width > self.detection_max_width:
            resize_started = time.perf_counter()
            scale = self.detection_max_width / width
            detect_gray = cv2.resize(
                gray,
                (self.detection_max_width, max(1, int(height * scale))),
                interpolation=cv2.INTER_AREA,
            )
            resize_seconds = time.perf_counter() - resize_started

        detect_started = time.perf_counter()
        rects = self._cascade.detectMultiScale(
            detect_gray,
            scaleFactor=self.haar_scale_factor,
            minNeighbors=4,
            minSize=(self.haar_min_size, self.haar_min_size),
        )
        detect_seconds = time.perf_counter() - detect_started
        faces = []
        for x, y, w, h in rects:
            faces.append(
                (
                    int(x / scale),
                    int(y / scale),
                    int(w / scale),
                    int(h / scale),
                )
            )
        self.last_profile = {
            "prep": prep_seconds,
            "resize": resize_seconds,
            "detect": detect_seconds,
        }
        return faces, width, height


class VisionService:
    """One-loop face detection service. The run loop calls `tick()` and sleeps the returned seconds."""

    def __init__(
        self,
        *,
        config_path: str,
        camera_url: str,
        publish: Callable[[dict[str, Any]], Any],
        fetch_snapshot: Callable[[str], CameraFrame],
        detector_factory: Callable[[], Detector],
        faces_wanted: Callable[[], bool] = lambda: False,
        time_fn: Callable[[], float] = time.time,
        profile_every: int = 0,
    ):
        self.config_path = config_path
        self.camera_url = camera_url
        self.publish = publish
        self.fetch_snapshot = fetch_snapshot
        self.detector_factory = detector_factory
        self.faces_wanted = faces_wanted    # true while another service needs faces found, whatever the switch says
        self.time_fn = time_fn
        self.profile_every = profile_every

        self.config = VisionConfig()
        self._config_mtime: float | None = None
        self._config_error: str | None = None
        self._detector: Detector | None = None
        self._detector_error: str | None = None
        self._last_detection_time: float | None = None
        self._last_update: dict[str, Any] | None = None     # sent again between two pictures
        self._last_disabled_publish: float | None = None
        self._next_detection_time: float | None = None
        self._profile_count = 0

    def tick(self) -> float:
        """Run one iteration. Returns the recommended sleep before the next tick.

        Always returns at most CONFIG_POLL_INTERVAL so the run loop wakes
        twice a second to re-check the config file and to send the last result
        again, even when the detection period is longer than that (e.g. 0.2 Hz = 5s).
        """
        self._reload_config_if_changed()

        if self._config_error is not None:
            self._publish_status("error", error=self._config_error)
            return CONFIG_POLL_INTERVAL

        if not self.config.enabled and not self.faces_wanted():
            now = self.time_fn()
            if (
                self._last_disabled_publish is None
                or now - self._last_disabled_publish >= DISABLED_PUBLISH_INTERVAL
            ):
                self._publish_status("disabled")
                self._last_disabled_publish = now
            return CONFIG_POLL_INTERVAL

        now = self.time_fn()
        if self._next_detection_time is not None and now < self._next_detection_time:
            self.publish(self._last_update)     # its last_detection_time says how old the faces are
            return min(self._next_detection_time - now, CONFIG_POLL_INTERVAL)

        if self._detector is None:
            try:
                self._detector = self.detector_factory()
                self._detector_error = None
            except DetectorUnavailable as exc:
                self._detector_error = str(exc)
                log.warning("face detector unavailable: %s", exc)
                self._publish_status("detector_unavailable", error=self._detector_error)
                self._next_detection_time = now + self._detection_period()
                return self._next_sleep(now)

        self._next_detection_time = now + self._detection_period()

        tick_started = time.perf_counter()
        fetch_started = time.perf_counter()
        try:
            frame = self.fetch_snapshot(self.camera_url)
        except CameraFetchError as exc:
            self._publish_status("camera_unavailable", error=str(exc))
            return self._next_sleep(now)
        fetch_seconds = time.perf_counter() - fetch_started

        detector_started = time.perf_counter()
        try:
            self._configure_detector(self._detector)
            faces_pixels, image_width, image_height = self._detector(frame)
        except CameraFetchError as exc:
            self._publish_status("camera_unavailable", error=str(exc))
            return self._next_sleep(now)
        except DetectorUnavailable as exc:
            self._detector = None
            self._detector_error = str(exc)
            log.warning("face detector failed: %s", exc)
            self._publish_status("detector_unavailable", error=self._detector_error)
            return self._next_sleep(now)
        detector_seconds = time.perf_counter() - detector_started

        faces = [normalize_box(box, image_width, image_height) for box in faces_pixels]
        if faces:
            log.info("detected %d face(s) in %dx%d image", len(faces), image_width, image_height)
        self._last_detection_time = now
        publish_started = time.perf_counter()
        self._last_update = vision_update(
            enabled=True,
            status="detecting",
            faces=faces,
            image_width=image_width,
            image_height=image_height,
            detection_rate_hz=self.config.detection_rate_hz,
            last_detection_time=self._last_detection_time,
        )
        self.publish(self._last_update)
        publish_seconds = time.perf_counter() - publish_started
        self._maybe_log_profile(
            image_width,
            image_height,
            len(faces),
            fetch_seconds,
            detector_seconds,
            publish_seconds,
            time.perf_counter() - tick_started,
        )
        return self._next_sleep(now)

    def _configure_detector(self, detector: Detector) -> None:
        if hasattr(detector, "detection_max_width"):
            detector.detection_max_width = self.config.detection_max_width
        if hasattr(detector, "haar_scale_factor"):
            detector.haar_scale_factor = self.config.haar_scale_factor
        if hasattr(detector, "haar_min_size"):
            detector.haar_min_size = self.config.haar_min_size

    def _maybe_log_profile(
        self,
        image_width: int,
        image_height: int,
        face_count: int,
        fetch_seconds: float,
        detector_seconds: float,
        publish_seconds: float,
        total_seconds: float,
    ) -> None:
        if self.profile_every <= 0:
            return
        self._profile_count += 1
        if self._profile_count % self.profile_every != 0:
            return
        detector_profile = getattr(self._detector, "last_profile", {}) or {}
        prep_seconds = float(detector_profile.get("prep", 0.0))
        resize_seconds = float(detector_profile.get("resize", 0.0))
        detect_seconds = float(detector_profile.get("detect", detector_seconds))
        other_detector_seconds = max(0.0, detector_seconds - prep_seconds - resize_seconds - detect_seconds)
        log.info(
            "vision profile: image=%dx%d faces=%d fetch=%.1fms prep=%.1fms resize=%.1fms detect=%.1fms detector_other=%.1fms publish=%.1fms total=%.1fms",
            image_width,
            image_height,
            face_count,
            fetch_seconds * 1000,
            prep_seconds * 1000,
            resize_seconds * 1000,
            detect_seconds * 1000,
            other_detector_seconds * 1000,
            publish_seconds * 1000,
            total_seconds * 1000,
        )

    def _detection_period(self) -> float:
        return 1.0 / self.config.detection_rate_hz

    def _next_sleep(self, now: float) -> float:
        if self._next_detection_time is None:
            return CONFIG_POLL_INTERVAL
        return min(max(self._next_detection_time - now, 0.0), CONFIG_POLL_INTERVAL)

    def _publish_status(self, status: str, error: str | None = None) -> None:
        self._last_update = vision_update(
            enabled=self.config.enabled,
            status=status,
            faces=[],
            image_width=None,
            image_height=None,
            detection_rate_hz=self.config.detection_rate_hz,
            last_detection_time=self._last_detection_time,
            error=error,
        )
        self.publish(self._last_update)

    def _reload_config_if_changed(self) -> None:
        try:
            mtime = os.path.getmtime(self.config_path)
        except OSError:
            mtime = None

        if mtime == self._config_mtime:
            return
        self._config_mtime = mtime

        if mtime is None:
            self.config = VisionConfig()
            self._config_error = None
            self._next_detection_time = None
            return

        try:
            self.config = load_vision_config(self.config_path)
            self._config_error = None
            self._next_detection_time = None
            log.info(
                "vision config loaded: enabled=%s rate_hz=%.2f",
                self.config.enabled,
                self.config.detection_rate_hz,
            )
        except VisionConfigError as exc:
            self._config_error = str(exc)
            log.warning("vision config invalid, keeping last good config: %s", exc)


def voice_wants_faces() -> bool:
    """The voice service asks for faces while it turns the head to whoever is talking."""
    around = read_telemetry_snapshot(DEFAULT_SUBSCRIBE_SOCKET)
    return (around is not None and around["sources"].get("voice", {}).get("stale") is False
            and around["voice"].get("faces_wanted") is True)


def run_loop(service: VisionService, stop: threading.Event) -> None:
    while not stop.is_set():
        try:
            sleep_seconds = service.tick()
        except Exception as exc:  # noqa: BLE001 -- never let the service die mid-loop
            log.exception("vision tick failed: %s", exc)
            sleep_seconds = CONFIG_POLL_INTERVAL
        stop.wait(sleep_seconds)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Robot vision service.")
    parser.add_argument("--config", default=DEFAULT_CONFIG_PATH)
    parser.add_argument("--camera-url", default=DEFAULT_CAMERA_URL)
    parser.add_argument("--telemetry-socket", default=DEFAULT_PUBLISH_SOCKET)
    parser.add_argument("--profile-every", type=int, default=0, help="Log vision stage timings every N detections")
    return parser


def main() -> None:
    args = build_parser().parse_args()
    service = VisionService(
        config_path=args.config,
        camera_url=args.camera_url,
        publish=lambda message: publish_message(args.telemetry_socket, message),
        fetch_snapshot=fetch_snapshot_http,
        detector_factory=HaarFaceDetector,
        faces_wanted=voice_wants_faces,
        profile_every=args.profile_every,
    )

    stop = threading.Event()
    signal.signal(signal.SIGTERM, lambda *_: stop.set())
    signal.signal(signal.SIGINT, lambda *_: stop.set())

    log.info("vision service starting")
    run_loop(service, stop)
    log.info("vision service stopped")


if __name__ == "__main__":
    main()
