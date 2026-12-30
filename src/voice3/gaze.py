"""Keeps Bloop's head toward whoever it is talking with, for as long as a session lasts.

The mic says which way a voice came from, roughly, and only how far left or right. It is fooled by other
sound. The camera is in the head, so it says where a face is once the head has turned far enough to see it.
So the head goes the way the mic says, then to the face it finds there. After that it keeps to the face, and
the mic moves it again only once the face is gone. With no face found, a voice has it look again every ten
seconds or so. When the robot's body turns, the head turns back by as much.

robot-head does the pointing. A look somewhere else wins for a while, and for as long as the robot is working
on something. An expression leans the head from wherever this has it look: see "Following" in docs/head.md.
"""

from __future__ import annotations

import asyncio
import time
from pathlib import Path

from lib.log import setup_logging
from telemetry.paths import DEFAULT_HEAD_SOCKET
from telemetry.socket_client import publish_message, send_voice_command
from voice.doa import to_relative_degrees
from voice3 import tools

FOLLOW_SECS = 0.25          # how often the head is told where the speaker is. It gives up after five seconds without.
                            # robot-vision takes a picture as often in a conversation: conversation_rate_hz
RETRY_SECS = 10.0           # before asking again after the head refused, as it does when its servos have no power
WORDS_SECS = 2.0            # the mic's direction counts when Scribe heard words this close to it: other sound is not a speaker
WAKE_SECS = 4.0             # and for the wake word, this close: "Hey Bloop" is sometimes said twice before it wakes
UP_GUESSES = [30, 55, 30]   # degrees up to look for a face, when only the mic knows the way. People stand over the robot
EMPTY_PICTURES = 8          # pictures without a face before the next guess, or before a face it followed counts as gone.
                            # Two seconds of them
SAME_PERSON_DEGREES = 30    # a face this close to where a voice came from is taken to be the one speaking
SAME_PLACE_DEGREES = 20     # a voice from this close to where the head points already moves nothing: the mic is rough
LOOK_AGAIN_PICTURES = 40    # unless this many pictures there showed no face. Ten seconds of them
# What the camera saw at a height where no face was found, to learn why. The newest for each height.
NO_FACE_PICTURE = "/tmp/robot-pet-no-face-up-{:.0f}.jpg"
SMALLEST_TURN = 8           # degrees. A face nearer than this to where the head points is left alone

log = setup_logging("robot-voice")


def apart(left_degrees: float, other_left_degrees: float) -> float:
    """How many degrees lie between two directions, the short way around."""
    return abs((left_degrees - other_left_degrees + 180) % 360 - 180)


class Gaze:
    """Where the speaker is, as far as the mic and the camera can tell: degrees left and up from the robot's front."""

    def __init__(self) -> None:
        self.target = [0, UP_GUESSES[0]]
        self.guesses = UP_GUESSES[1:]   # still to try, until a face is found
        self.face = False               # the target is a face the camera found, and has not lost
        self.empty = 0                  # pictures without a face since the last one with a face, or the last guess

    def turned(self, left_degrees: float) -> None:
        """The robot's body turned this far left, so the speaker is that much further right of its front."""
        self.target = [(self.target[0] - left_degrees + 180) % 360 - 180, self.target[1]]

    def update(self, heard: float | None, faces: list[list[float]] | None) -> None:
        """Take in what is new. heard is the way a voice just came from, in degrees left. faces are the ones in a
        new picture, each as left and up from the robot's front, or None when no new picture shows where the
        speaker should be."""
        toward = self.target[0]
        if heard is not None and any(apart(face[0], heard) <= SAME_PERSON_DEGREES for face in faces or []):
            toward = heard      # of two people in the picture, the one who spoke
        face = min(faces or [], key=lambda face: apart(face[0], toward), default=None)
        if face:
            self.face, self.guesses, self.empty = True, [], 0
            if max(apart(face[0], self.target[0]), abs(face[1] - self.target[1])) >= SMALLEST_TURN:
                self.target = face
            return
        if faces == []:
            self.empty += 1
            if self.empty == EMPTY_PICTURES and self.face:
                self.face, self.empty = False, 0    # gone. The head stays, and the mic may move it again
            elif self.empty == EMPTY_PICTURES and self.guesses:
                self.target, self.empty = [self.target[0], self.guesses.pop(0)], 0
        if heard is not None and not self.face and (apart(heard, self.target[0]) > SAME_PLACE_DEGREES or self.empty >= LOOK_AGAIN_PICTURES):
            self.target, self.guesses, self.empty = [heard, UP_GUESSES[0]], UP_GUESSES[1:], 0


async def follow_speaker(direction, words_at, working) -> None:
    """Keep the head toward the speaker until cancelled. Then the head goes level.

    direction is the service's DoATracker, and words_at() is when Scribe last heard words, on the same clock.
    working() is whether the robot is in the middle of something it was asked to do. While it is, a look that
    has the head keeps it: the model pointed the camera there, and goes on using it.
    """
    gaze = Gaze()
    heard_at = time.monotonic()
    if direction.stable_at > heard_at - WAKE_SECS and abs(words_at() - direction.stable_at) <= WAKE_SECS:
        gaze.update(to_relative_degrees(direction.stable_angle), None)      # the wake word counts
        log.info("head toward %s: the wake word came from there", gaze.target)
    pointing, still_at, seen_at, yaw = None, 0.0, 0.0, None
    try:
        while True:
            head = await asyncio.to_thread(send_voice_command, DEFAULT_HEAD_SOCKET, {"follow": gaze.target, "keep_look": working()}, tools.HEAD_SECS)
            if not head or not head["ok"]:
                await asyncio.sleep(RETRY_SECS)
                continue
            if head["seconds"] or [head["left"], head["up"]] != pointing:
                still_at = time.time() + head["seconds"]    # a picture from before then says nothing: the head was elsewhere
            pointing = [head["left"], head["up"]]
            around = await tools.snapshot() or {}
            imu = (around.get("sensors") or {}).get("imu") or {}
            if imu.get("ok"):
                if yaw is not None:
                    gaze.turned(imu["yaw_degrees"] - yaw)   # plus is a turn to the left
                yaw = imu["yaw_degrees"]
            vision = around.get("vision") or {}
            faces = None    # the picture's own time says whether it is new
            if vision.get("status") == "detecting" and vision["last_detection_time"] > max(still_at, seen_at):
                seen_at = vision["last_detection_time"]
                in_picture = [tools.face_direction(face, vision["image_height"] / vision["image_width"]) for face in vision["faces"]]
                faces = [[pointing[0] + face["left_degrees"], pointing[1] + face["up_degrees"]] for face in in_picture]
                if not faces and not head["following"]:
                    faces = None    # the head looks elsewhere or leans: no face there says nothing about the speaker
            heard = None
            if direction.stable_at > heard_at and abs(words_at() - direction.stable_at) <= WORDS_SECS:
                heard_at, heard = direction.stable_at, to_relative_degrees(direction.stable_angle)
            was = gaze.target
            gaze.update(heard, faces)
            if gaze.target != was:
                log.info("head toward %s: a voice from %s, faces at %s", gaze.target, heard, faces)
                if faces == [] and gaze.target[0] == was[0]:    # on to the next height: no face at this one
                    try:
                        Path(NO_FACE_PICTURE.format(pointing[1])).write_bytes(await asyncio.to_thread(tools.camera_jpeg))
                    except OSError as exc:
                        log.warning("no picture kept of where no face was found: %s", exc)
                continue    # the head is told now, not a second from now
            await asyncio.sleep(FOLLOW_SECS)
    finally:
        publish_message(DEFAULT_HEAD_SOCKET, {"follow": None})
