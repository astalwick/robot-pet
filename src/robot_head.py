"""Owns the head's three servos, so the gamepad and the voice can both move the head.

Send one line of JSON to /run/robot-pet/head.sock and get one back:

    {"look": [30, -10]}    30 degrees left and 10 down  ->  {"ok": true, "left": 30, "up": -10, "roll": 0, "seconds": 0.6}
    {"look": [0, 0, 15]}   a third number rolls the head, here 15 degrees toward its left shoulder
    {"look": [null, null, 15]}    null leaves that as it is, so this only rolls the head, wherever it looks
    {"look": [30, 0], "for_seconds": 5}    held for 5 seconds, not the usual minute. An expression takes it too
    {"cmd": "curious"}     the head's part of an expression   ->  {"ok": true}
    {"follow": [30, 20]}   look toward 30 left and 20 up whenever no look has the head. Say it again every
                           second or so, with where to follow now. {"follow": null} ends it
    {"follow": [30, 20], "keep_look": true}    the same, and a look that has the head keeps it meanwhile
    {"steer": [1, 0, 0]}   the gamepad's sticks, as HeadDriver.steer takes them

"seconds" is how long the head still needs to get there. docs/head.md has the rest.

The head's pose is where it looks, plus how it leans. A look says where it looks, until the look's time is up.
After that it looks toward what it follows, or straight ahead when it follows nothing. An expression only
leans the head from wherever it looks, so the head goes on following under a lean, a nod or a shake.

The gamepad always wins. While it steers, anything else is refused, and what was under way is dropped.

The servos only have power while the motor rail is on. So the head asks robot-battery for the rail, through
the telemetry hub, for as long as a look, a lean or something to follow has it. Then the head goes level
and the rail is let go.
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

from drivers.head import DEGREES_PER_SECOND, JOINTS, HeadDriver
from lib.log import setup_logging
from telemetry.messages import encode_json_line, head_update
from telemetry.paths import DEFAULT_HEAD_SOCKET, DEFAULT_PUBLISH_SOCKET
from telemetry.socket_client import publish_message

TICK_SECONDS = 0.05
REPORT_SECONDS = 0.4    # the hub calls a source stale after a second
STEER_SECONDS = 0.5     # the gamepad repeats itself while it steers. Once it goes quiet for this long, the joints stop
POWER_SECONDS = 3.0     # how long the servos get to answer after the rail is asked for
HOLD_SECONDS = 60.0     # a look or an expression's lean lasts this long, unless it says how long
LONGEST_HOLD = 600.0    # the servos are powered all that time, so nothing gets to last for ever
FOLLOW_SECONDS = 5.0    # whoever has the head follow something repeats itself. Once it goes quiet for this long, that is over
GLANCE_SECONDS = 6.0    # while the head follows, a look that doesn't say how long lasts this long. Then the head follows again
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


def leans_for(expression: str) -> list[list[float]]:
    """How an expression leans the head from where it looks, as pan, roll and tilt. The head goes through them
    one after another and stays at the last."""
    move, least, most = HEAD_MOVES.get(expression, ("level", 0, 0))
    amount = random.uniform(least, most)
    match move:
        case "nod":
            return [[0, 0, -amount], LEVEL, [0, 0, -amount], LEVEL]
        case "shake":
            amount = random.choice((-amount, amount))
            return [[amount, 0, 0], [-amount, 0, 0], LEVEL]
        case "cock":
            return [[0, random.choice((-amount, amount)), 0]]
        case "hang":
            return [[0, 0, -amount]]
        case "lift":
            return [[0, 0, amount]]
    return [LEVEL]


class Head:
    """Where the head is, where it looks, and how it leans."""

    def __init__(self, driver, publish=publish_message, clock=time.monotonic, sleep=time.sleep) -> None:
        self.driver = driver
        self.publish = publish
        self.clock = clock
        self.sleep = sleep
        self.steered = [0, 0, 0]    # what the gamepad last asked for
        self.steered_until = 0.0
        self.pointing = None        # pan, roll and tilt in degrees. None when unknown: at the start, and after the gamepad
        self.gaze = [0, 0]          # pan and tilt of where the head looks, before any lean
        self.look_until = 0.0       # a look keeps the gaze until then
        self.following = None       # the pan and tilt the gaze keeps to whenever no look has it
        self.follow_until = 0.0
        self.lean = LEVEL           # how the head leans from its gaze now: an expression's lean, or a look's roll
        self.leans = []             # the leans it has still to go to, as in the middle of a nod
        self.lean_until = 0.0
        self.move_ends_at = 0.0
        self.next_report_at = 0.0

    def answer(self, line: bytes) -> dict:
        try:
            message = json.loads(line)
            if "steer" in message:
                return self.steer(message["steer"])
            if any(self.steered):
                return {"ok": False, "error": "the gamepad is moving the head"}
            if "follow" in message:
                return self.follow(message["follow"], message.get("keep_look", False))
            seconds = message.get("for_seconds")
            if "look" in message:
                left, up, roll = (message["look"] + [0])[:3]
                return self.look(left if left is None else float(left), up if up is None else float(up), float(roll),
                                 min(float(seconds or (GLANCE_SECONDS if self.following else HOLD_SECONDS)), LONGEST_HOLD))
            return self.express(message["cmd"], min(float(seconds or HOLD_SECONDS), LONGEST_HOLD))
        except (ValueError, KeyError, TypeError, AttributeError):
            return {"ok": False, "error": 'expected a line like {"look": [30, -10]} or {"cmd": "curious"}'}
        except OSError as error:
            self.lose(error)
            return {"ok": False, "error": "the head's servos aren't answering"}

    def steer(self, directions: list) -> dict:
        self.steered = directions
        self.steered_until = self.clock() + STEER_SECONDS
        if any(directions):
            self.lean, self.leans = LEVEL, []
            self.look_until = 0.0
            self.pointing = None
        self.driver.steer(directions)
        return {"ok": True}

    def look(self, left: float | None, up: float | None, roll: float = 0, hold: float = HOLD_SECONDS) -> dict:
        """Point the head, in degrees from straight ahead and level, and keep it there for `hold` seconds.

        None for left or up leaves that as it is. With both None the head only rolls, and goes on looking
        wherever it would anyway. If it already rests where it is pointed, nothing moves and no power is asked for.
        """
        if self.pointing is None:
            self.power()
        gaze = [self.gaze[0] if left is None else -left, self.gaze[1] if up is None else up]
        if self.busy() or self.far_from([gaze[0], roll, gaze[1]]):
            until = self.clock() + hold
            if left is not None or up is not None:
                self.gaze, self.look_until = gaze, until
            self.lean, self.leans, self.lean_until = [0, roll, 0], [], until
            self.settle()
        return {
            "ok": True,
            "left": round(-self.pointing[PAN]),
            "up": round(self.pointing[TILT]),
            "roll": round(self.pointing[ROLL]),
            "seconds": round(max(0.0, self.move_ends_at - self.clock()), 2),
        }

    def express(self, expression: str, hold: float = HOLD_SECONDS) -> dict:
        """Lean the head as an expression has it, from wherever it looks, for `hold` seconds. Most expressions
        only want it level."""
        if self.pointing is None:
            if expression not in HEAD_MOVES:
                return {"ok": True}     # it stays wherever the gamepad left it, with no power
            self.power()
        self.leans = leans_for(expression)
        self.lean_until = self.clock() + hold
        self.settle()
        return {"ok": True}

    def follow(self, direction: list | None, keep_look: bool = False) -> dict:
        """Look toward a direction, as degrees left and up, whenever no look has the head. None ends that.

        With keep_look, a look that has the head goes on having it: each follow keeps it a glance longer.
        """
        if direction is None:
            self.following = None
            return {"ok": True}
        left, up = direction
        self.following = [-float(left), float(up)]
        self.follow_until = self.clock() + FOLLOW_SECONDS
        if keep_look and self.clock() < self.look_until:
            self.look_until = max(self.look_until, self.clock() + GLANCE_SECONDS)
        if self.pointing is None:
            self.power()
        self.settle()
        return {
            "ok": True,
            "left": round(-self.pointing[PAN]),
            "up": round(self.pointing[TILT]),
            "seconds": round(max(0.0, self.move_ends_at - self.clock()), 2),
            "following": self.clock() >= self.look_until and not any(self.lean) and not self.leans,
        }

    def settle(self) -> None:
        """Let go of whatever is over, then glide to where the head belongs now, unless it is there."""
        now = self.clock()
        if self.following and now >= self.follow_until:
            self.following = None
        if now >= self.lean_until:
            self.lean, self.leans = LEVEL, []
        elif self.leans and now >= self.move_ends_at:
            self.lean = self.leans.pop(0)
        if now >= self.look_until:
            self.gaze = self.following or [0, 0]
        pose = [self.gaze[0] + self.lean[PAN], self.lean[ROLL], self.gaze[1] + self.lean[TILT]]
        # kept within the joints' limits here, or a head at its limit would look far from its pose for ever
        pose = [max(lowest, min(highest, angle)) for (_servo, lowest, highest), angle in zip(JOINTS, pose)]
        if self.far_from(pose):
            self.power()
            self.go(pose)

    def busy(self) -> bool:
        """Whether anything has the head. That is when its servos need their power."""
        now = self.clock()
        return (now < self.look_until or any(self.lean) or bool(self.leans)
                or self.following is not None or now < self.move_ends_at)

    def far_from(self, pose: list[float]) -> bool:
        return any(abs(angle - now) >= SMALLEST_MOVE for angle, now in zip(pose, self.pointing))

    def power(self) -> None:
        """Have the servos powered, and find out where the head is. Raises OSError if they don't answer in time,
        or never settle on where they are."""
        asked_at = self.clock()
        while True:
            try:
                angles = self.driver.angles()
                break
            except OSError:
                if self.clock() >= asked_at + POWER_SECONDS:
                    raise
            self.publish(DEFAULT_PUBLISH_SOCKET, head_update(True, self.pointing, False))   # this is what asks for the power
            self.sleep(TICK_SECONDS)
        if self.clock() - asked_at >= TICK_SECONDS:     # they were off, so this is how long power-up takes
            log.info("the servos answered %.2f s after their power was asked for", self.clock() - asked_at)
            # A servo that has only just woken says where it is before it knows: its reading climbs from the far
            # end to the truth, and roll was once read at -150 degrees. So it is believed once two readings agree.
            while True:
                self.sleep(TICK_SECONDS)
                before, angles = angles, self.driver.angles()
                if all(abs(angle - was) < SMALLEST_MOVE for angle, was in zip(angles, before)):
                    break
                log.info("the servos were still waking: they said pan %d, roll %d, tilt %d", *map(round, before))
                if self.clock() >= asked_at + POWER_SECONDS:
                    raise OSError("the servos' readings never came to rest")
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
        self.next_report_at = 0.0   # at once: a picture taken when the head is there needs to know where that is
        log.info("head goes from pan %d, roll %d, tilt %d to pan %d, roll %d, tilt %d",
                 *[round(angle) for angle in [*was, *self.pointing]])

    def lose(self, error: OSError) -> None:
        """The servos don't answer, so there is no telling where the head is."""
        log.warning("head isn't answering: %s", error)
        self.lean, self.leans = LEVEL, []
        self.look_until = 0.0
        self.following = None
        self.pointing = None

    def tick(self) -> None:
        """Carry on with whatever is under way. Call it about twenty times a second."""
        now = self.clock()
        if any(self.steered) and now >= self.steered_until:
            self.steered = [0, 0, 0]
        self.driver.steer(self.steered)     # only a change is sent, and one the servos missed is sent again
        try:
            if self.pointing is not None:
                self.settle()
        except OSError as error:
            self.lose(error)
        if now >= self.next_report_at:
            self.report()

    def report(self) -> None:
        now = self.clock()
        self.next_report_at = now + REPORT_SECONDS
        self.publish(DEFAULT_PUBLISH_SOCKET, head_update(self.busy(), self.pointing, now < self.move_ends_at))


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
