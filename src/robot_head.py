"""Owns the head's three servos, so the gamepad and the voice can both move the head.

Send one line of JSON to /run/robot-pet/head.sock and get one back:

    {"look": [30, -10]}    30 degrees left and 10 down  ->  {"ok": true, "left": 30, "up": -10, "roll": 0, "seconds": 0.6}
    {"look": [0, 0, 15]}   a third number rolls the head, here 15 degrees toward its left shoulder
    {"look": [30, 0], "for_seconds": 5}    held for 5 seconds, not the usual minute. An expression takes it too
    {"cmd": "curious"}     the head's part of an expression   ->  {"ok": true}
    {"steer": [1, 0, 0]}   the gamepad's sticks, as HeadDriver.steer takes them

"seconds" is how long the head still needs to get there. docs/head.md has the rest.

The gamepad always wins. While it steers, a look or an expression is refused, and one under way is dropped.

The servos only have power while the motor rail is on. So a look or an expression asks robot-battery for
the rail, through the telemetry hub, and goes on asking for a while after to hold the pose. Then the head
goes level and the rail is let go.
"""

from __future__ import annotations

import argparse
import json
import os
import random
import signal
import socket
import sys
import time

from drivers.head import DEGREES_PER_SECOND, HeadDriver
from lib.log import setup_logging
from telemetry.messages import encode_json_line, head_update
from telemetry.paths import DEFAULT_HEAD_SOCKET, DEFAULT_PUBLISH_SOCKET
from telemetry.socket_client import publish_message

TICK_SECONDS = 0.05
REPORT_SECONDS = 0.4    # the hub calls a source stale after a second
STEER_SECONDS = 0.5     # the gamepad repeats itself while it steers. Once it goes quiet for this long, the joints stop
POWER_SECONDS = 3.0     # how long the servos get to answer after the rail is asked for
HOLD_SECONDS = 60.0     # a pose is held this long after the last look or expression, unless that says how long
LONGEST_HOLD = 600.0    # the servos are powered while a pose is held, so nobody gets to hold one for ever
SETTLE_SECONDS = 0.1    # a joint's time to come to rest at the end of a move
SMALLEST_MOVE = 4.0     # degrees. A joint with less to go is left alone: tiny moves make the servos stick and hop

PAN, ROLL, TILT = 0, 1, 2
LEVEL = [0, 0, 0]

# What the head does for an expression: how it moves, and the least and most degrees. The amount is picked
# afresh each time, so no two are quite alike. For any other expression the head is level, wherever it looks.
HEAD_MOVES = {
    "yes": ("nod", 10, 16),
    "no": ("shake", 15, 25),
    "curious": ("cock", 10, 18),
    "confused": ("cock", 10, 18),
    "sad": ("hang", 12, 20),
    "sleepy": ("hang", 12, 20),
    "embarrassed": ("hang", 8, 15),
    "bored": ("hang", 8, 14),
    "proud": ("lift", 8, 15),
    "excited": ("lift", 6, 12),
    "surprised": ("lift", 8, 15),
}

log = setup_logging("robot-head")


def poses_for(expression: str, pan: float, tilt: float) -> list[list[float]]:
    """The poses an expression takes the head through, when it is looking toward pan and tilt."""
    level = [pan, 0, tilt]
    move, least, most = HEAD_MOVES.get(expression, ("level", 0, 0))
    amount = random.uniform(least, most)
    match move:
        case "nod":
            down = [pan, 0, tilt - amount]
            return [down, level, down, level]
        case "shake":
            amount = random.choice((-amount, amount))
            return [[pan + amount, 0, tilt], [pan - amount, 0, tilt], level]
        case "cock":
            return [[pan, random.choice((-amount, amount)), tilt]]
        case "hang":
            return [[pan, 0, tilt - amount]]
        case "lift":
            return [[pan, 0, tilt + amount]]
    return [level]


class Head:
    """Where the head is, and what it is in the middle of."""

    def __init__(self, driver, publish=publish_message, clock=time.monotonic, sleep=time.sleep) -> None:
        self.driver = driver
        self.publish = publish
        self.clock = clock
        self.sleep = sleep
        self.steered = [0, 0, 0]    # what the gamepad last asked for
        self.steered_until = 0.0
        self.pointing = None        # pan, roll and tilt in degrees. None when unknown: at the start, and after the gamepad
        self.gaze = [0, 0]          # pan and tilt of the last look. Expressions lean from here
        self.poses = []             # still to go to, once the move under way is over
        self.move_ends_at = 0.0
        self.holding = False        # a look or an expression has the servos powered
        self.rest_at = 0.0          # when the pose it holds is given up
        self.next_report_at = 0.0

    def answer(self, line: bytes) -> dict:
        try:
            message = json.loads(line)
            if "steer" in message:
                return self.steer(message["steer"])
            if any(self.steered):
                return {"ok": False, "error": "the gamepad is moving the head"}
            hold = min(float(message.get("for_seconds") or HOLD_SECONDS), LONGEST_HOLD)
            if "look" in message:
                return self.look(*(float(angle) for angle in message["look"]), hold=hold)
            return self.express(message["cmd"], hold)
        except (ValueError, KeyError, TypeError, AttributeError):
            return {"ok": False, "error": 'expected a line like {"look": [30, -10]} or {"cmd": "curious"}'}
        except OSError as error:
            self.lose(error)
            return {"ok": False, "error": "the head's servos aren't answering"}

    def steer(self, directions: list) -> dict:
        self.steered = directions
        self.steered_until = self.clock() + STEER_SECONDS
        if any(directions):
            self.poses = []
            self.holding = False
            self.pointing = None
        self.driver.steer(directions)
        return {"ok": True}

    def look(self, left: float, up: float, roll: float = 0, hold: float = HOLD_SECONDS) -> dict:
        """Point the head, in degrees from straight ahead and level. If it already points there, nothing moves."""
        target = [-left, roll, up]
        if self.poses or self.pointing is None or self.far_from(target):
            self.wake(hold)
            self.go(target)
            self.gaze = [self.pointing[PAN], self.pointing[TILT]]
        elif self.holding:
            self.rest_at = self.clock() + hold
        return {
            "ok": True,
            "left": round(-self.pointing[PAN]),
            "up": round(self.pointing[TILT]),
            "roll": round(self.pointing[ROLL]),
            "seconds": round(max(0.0, self.move_ends_at - self.clock()), 2),
        }

    def express(self, expression: str, hold: float = HOLD_SECONDS) -> dict:
        """Move the head as an expression has it. Most only want it level, and a head that is level needs no power."""
        level = [self.gaze[0], 0, self.gaze[1]]
        if expression not in HEAD_MOVES and not self.poses and (self.pointing is None or not self.far_from(level)):
            return {"ok": True}     # level already, or wherever the gamepad left it
        self.wake(hold)
        self.poses = poses_for(expression, *self.gaze)
        self.go(self.poses.pop(0))
        return {"ok": True}

    def far_from(self, pose: list[float]) -> bool:
        return any(abs(angle - now) >= SMALLEST_MOVE for angle, now in zip(pose, self.pointing))

    def wake(self, hold: float) -> None:
        """Have the servos powered, and find out where the head is. Raises OSError if they don't answer in time."""
        self.poses = []
        self.holding = True
        self.rest_at = self.clock() + hold
        asked_at = self.clock()
        while True:
            try:
                angles = self.driver.angles()
                break
            except OSError:
                if self.clock() >= asked_at + POWER_SECONDS:
                    raise
            self.report()   # this is what asks for the power
            self.sleep(TICK_SECONDS)
        if self.clock() - asked_at >= TICK_SECONDS:     # they were off, so this is how long power-up takes
            log.info("the servos answered %.2f s after their power was asked for", self.clock() - asked_at)
        if self.pointing is None:   # the gamepad left it here, so this is where it looks
            self.gaze = [angles[PAN], angles[TILT]]
        self.pointing = angles

    def go(self, pose: list[float]) -> None:
        """Glide to a pose, and note when the head will be there."""
        sent = self.driver.point([angle if abs(angle - now) >= SMALLEST_MOVE else None
                                  for angle, now in zip(pose, self.pointing)])
        was = self.pointing
        self.pointing = [now if angle is None else angle for angle, now in zip(sent, was)]
        farthest = max(abs(angle - now) for angle, now in zip(self.pointing, was))
        self.move_ends_at = self.clock() + farthest / DEGREES_PER_SECOND + SETTLE_SECONDS

    def lose(self, error: OSError) -> None:
        """The servos don't answer, so there is no telling where the head is."""
        log.warning("head isn't answering: %s", error)
        self.poses = []
        self.holding = False
        self.pointing = None

    def tick(self) -> None:
        """Carry on with whatever is under way. Call it about twenty times a second."""
        now = self.clock()
        if any(self.steered) and now >= self.steered_until:
            self.steered = [0, 0, 0]
        self.driver.steer(self.steered)     # only a change is sent, and one the servos missed is sent again
        try:
            if self.poses and now >= self.move_ends_at:
                self.go(self.poses.pop(0))
            elif self.holding and not self.poses and now >= self.rest_at:
                self.holding = False
                self.gaze = [0, 0]
                self.go(LEVEL)
        except OSError as error:
            self.lose(error)
        if now >= self.next_report_at:
            self.report()

    def report(self) -> None:
        now = self.clock()
        self.next_report_at = now + REPORT_SECONDS
        self.publish(DEFAULT_PUBLISH_SOCKET, head_update(self.holding or now < self.move_ends_at, self.pointing))


def serve(head: Head, server: socket.socket) -> None:
    """Answers one program at a time, and keeps the head moving in between."""
    server.settimeout(TICK_SECONDS)
    while True:
        head.tick()
        try:
            client, _ = server.accept()
        except TimeoutError:
            continue
        with client:
            client.settimeout(1)
            try:
                line = client.makefile("rb").readline()
                client.sendall(encode_json_line(head.answer(line)))
            except OSError:
                pass  # it hung up without waiting for the reply, which is fine


def main() -> None:
    parser = argparse.ArgumentParser(description="Moves Bloop's head for the gamepad and the voice.")
    parser.add_argument("--socket", default=DEFAULT_HEAD_SOCKET)
    args = parser.parse_args()
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))

    if os.path.exists(args.socket):
        os.unlink(args.socket)
    driver = HeadDriver()
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as server:
        server.bind(args.socket)
        os.chmod(args.socket, 0o660)
        server.listen()
        log.info("listening on %s", args.socket)
        try:
            serve(Head(driver), server)
        finally:
            driver.steer((0, 0, 0))  # a joint left moving runs on to its limit


if __name__ == "__main__":
    main()
