"""The wheels: one thing at a time, in the order the model asked for.

A move or trip asked for `now` ends whatever the wheels were doing. One asked
for `after` waits for the work before it, and runs only if that went well.
Neither may start if it was heard at or before the last stop, or before the
words that last took the wheels. The motion bridge and the nav node check the
stop time again on their side, so a move that slips past here is refused there.

A trip that waits because the robot is lost drives a short way forward and looks
again. Still lost, or blocked, it turns and tries once more another way.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import time

from lib.log import setup_logging
from telemetry.paths import DEFAULT_SUBSCRIBE_SOCKET
from telemetry.socket_client import read_telemetry_snapshot

log = setup_logging("robot-voice")

MOTION_REPLY_SECS = 40.0    # the bridge answers a move when the move is over
NAV_REPLY_SECS = 3.0
TRIP_POLL_SECS = 0.5
NAV_LOCK_POLL_SECS = 0.25   # the nav node holds its lock for a moment after a voice move
NAV_LOCK_POLLS = 20
TRIP_POLLS_MISSED = 5       # the nav node silent for this many polls in a row, and nobody knows how the trip is going
LOST_SECS = (5.0, 8.0)      # how long a trip waits, lost, before its first short move and before its second
SLOWLY_FORWARD = {"forward_meters_per_second": 0.1, "turn_degrees_per_second": 0, "seconds": 2}     # 20 cm
SLOWLY_LEFT = {"forward_meters_per_second": 0, "turn_degrees_per_second": 30, "seconds": 3}         # 90 degrees
SHORT_MOVES = ([SLOWLY_FORWARD], [SLOWLY_LEFT, SLOWLY_FORWARD])

# What the model is told about a trip, by what it waits for, why it ended or why it was refused.
TRIP_NOTES = {
    "position": "still working out where it is; the trip leaves by itself once it knows",
    "lidar": "the lidar is starting up; the trip leaves by itself",
    "nav2": "the planner is starting up; the trip leaves by itself",
    "lost": "could not work out where it is",
    "off_map": "the robot does not know where it is: this spot is on none of its saved maps. It needs putting somewhere it knows, or this area mapping",
    "place_on_other_map": "that place is on another saved map (another floor, named in the result); the robot has to be carried there first",
    "no_reply": "the part that drives trips has stopped answering, so nobody knows whether this one is still going",
    "replaced": "a newer request has taken over the wheels; leave it alone",
    "wheels_busy": "the wheels are busy; try again in a moment",
}


async def ask(socket_path: str, message: dict, timeout: float) -> dict:
    """Send one JSON line and wait for the one-line reply. Trouble comes back as a reply too."""
    try:
        async with asyncio.timeout(timeout):
            reader, writer = await asyncio.open_unix_connection(socket_path)
            try:
                writer.write((json.dumps(message) + "\n").encode())
                await writer.drain()
                return json.loads(await reader.readline())
            finally:
                writer.close()
    except (OSError, ValueError) as error:  # no socket, no answer in time, or an answer that is not JSON
        log.warning("no reply from %s to %s: %r", socket_path, message, error)
        return {"ok": False, "error": "no_reply"}


def with_trip_note(result: dict) -> dict:
    """The nav node's word on a trip, with a sentence about what it waits for or what went wrong."""
    goal = result.get("goal") or {}
    if goal.get("state") == "held" and not goal.get("waiting_for"):
        return {**result, "note": "getting ready to leave; nothing is known to be in the way"}
    note = TRIP_NOTES.get(goal.get("waiting_for") or goal.get("reason") or result.get("reason") or result.get("error"))
    return {**result, "note": note} if note else result


async def front_is_watched() -> bool:
    """Every cliff and distance sensor is reporting. The motion service's safety gate passes over one that isn't."""
    around = await asyncio.to_thread(read_telemetry_snapshot, DEFAULT_SUBSCRIBE_SOCKET)
    if around is None or around["sources"].get("sensors", {}).get("stale") is not False:
        return False
    readings = around["sensors"].get("readings") or []
    return {reading["role"] for reading in readings} >= {"cliff", "forward"} and all(reading["ok"] for reading in readings)


class Wheels:
    def __init__(self, motion_socket: str, nav_socket: str) -> None:
        self.motion_socket = motion_socket
        self.nav_socket = nav_socket
        self.stopped_at = 0.0       # nothing heard at or before this moment may move the wheels
        self.taken_at = 0.0         # when the words that last took the wheels with `now` were heard
        self.work: list[asyncio.Future] = []    # every take under way or waiting, oldest first; each will hold whether it went well
        self.trip: asyncio.Task | None = None   # follows our trip to its end
        self.trip_cancelled = asyncio.Event()   # tells that task to take its last look now
        self.changing = asyncio.Lock()          # one start or cancel at a time
        self.stop_sends: set[asyncio.Task] = set()

    async def take(self, heard_at: float, tool: str, when: str = "now", **parameters) -> dict:
        """Do one thing with the wheels, from its turn to its end."""
        before = self.work[-1] if when == "after" and self.work else None
        ending = asyncio.get_running_loop().create_future()
        self.work.append(ending)
        went_well = False
        try:
            result = await self.take_turn(before, heard_at, tool, when, **parameters)
            went_well = result["ok"] and (tool != "navigate_to" or result["accepted"] and result["goal"]["state"] == "arrived")
            return result
        finally:    # also when this task is cancelled: whatever waits behind it must hear
            self.work.remove(ending)
            ending.set_result(went_well)

    async def take_turn(self, before: asyncio.Future | None, heard_at: float, tool: str, when: str, **parameters) -> dict:
        refusal = self.refusal(heard_at)
        if refusal:
            return refusal
        if before and not await asyncio.shield(before):     # shielded: cancelling this wait must not cancel the work it waits for
            return {"ok": False, "error": "not_started"}
        async with self.changing:
            refusal = self.refusal(heard_at)    # a stop or a newer request may have come while this waited
            if refusal:
                return refusal
            if when == "now":
                self.taken_at = heard_at
            if not before:
                move, trip = await self.end_work()
                if not move["ok"]:
                    return move
                if not trip["ok"] and self.trip and not self.trip.done():
                    return with_trip_note(trip)     # our trip may still be driving; without one, a silent nav node is no obstacle
            if tool == "navigate_to":
                reply = await self.start_trip(heard_at, **parameters)
                if not reply.get("accepted"):
                    return with_trip_note(reply)
                self.trip_cancelled.clear()
                under_way = self.trip = asyncio.create_task(self.follow_trip(heard_at, **parameters))
            else:
                under_way = asyncio.create_task(self.ask_motion(tool, heard_at=heard_at, **parameters))
        # Outside the lock, so newer work can take the wheels meanwhile. Shielded: if whoever asked gives up,
        # the bridge is still heard out, so it is never left holding a move nobody is listening to.
        return await asyncio.shield(under_way)

    def refusal(self, heard_at: float) -> dict | None:
        if heard_at <= self.stopped_at:
            return {"ok": False, "error": "stopped"}
        if heard_at < self.taken_at:
            return {"ok": False, "error": "replaced"}
        return None

    async def end_work(self) -> tuple[dict, dict]:
        """End the move and the trip under way. Returns what the motion bridge and the nav node said."""
        move, trip = await asyncio.gather(self.ask_motion("cancel"), self.ask_nav("nav_cancel"))
        if trip["ok"] and self.trip and not self.trip.done():
            self.trip_cancelled.set()
            await asyncio.wait([self.trip])     # the nav node knows one goal, so read how this one ended before the next replaces it
        return move, trip

    async def cancel(self, heard_at: float) -> dict:
        """End whatever the wheels are doing, for a person who changed their mind. Not a stop: a new command may follow."""
        async with self.changing:
            if heard_at < self.taken_at:
                return {"ok": False, "error": "replaced"}
            self.taken_at = heard_at
            was_busy = self.busy()
            move, trip = await self.end_work()
        if not move["ok"]:
            return move
        if not trip["ok"]:
            return with_trip_note(trip)
        return {"ok": True, "result": "cancelled" if was_busy or trip["accepted"] else "nothing_to_cancel"}

    def halt(self, at: float) -> None:
        """Stop now. Nothing heard up to this moment may move the wheels again."""
        self.stopped_at = at
        for send in (self.ask_motion("stop", heard_at=at), self.ask_nav("nav_stop", heard_at=at)):
            task = asyncio.create_task(send)
            self.stop_sends.add(task)
            task.add_done_callback(self.stop_sends.discard)

    def busy(self) -> bool:
        """A move or trip of ours is under way or waiting its turn."""
        return bool(self.work)

    async def start_trip(self, heard_at: float, **goal) -> dict:
        for _ in range(NAV_LOCK_POLLS):
            if not (await self.ask_nav("nav_status")).get("nav_lock"):
                break
            await asyncio.sleep(NAV_LOCK_POLL_SECS)
        return await self.ask_nav("navigate_to", heard_at=heard_at, **goal)

    async def follow_trip(self, heard_at: float, **asked) -> dict:
        """Watch a trip until it is over, by itself or because we cancelled it. While it waits lost, make a short move."""
        goal = {"state": "held"}
        missed = 0
        lost_since = None
        short_moves = []    # what the motion bridge said of each
        stayed_put = {}     # why it made none
        last_look = False
        while goal["state"] in ("held", "navigating") and not last_look:
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(self.trip_cancelled.wait(), TRIP_POLL_SECS)
            last_look = self.trip_cancelled.is_set()
            status = await self.ask_nav("nav_status")
            missed = 0 if status["ok"] else missed + 1
            if status["ok"]:
                goal = status.get("goal") or {"state": "forgotten"}
            elif last_look or missed == TRIP_POLLS_MISSED:
                goal = {"state": "unknown", "reason": "no_reply"}

            if goal["state"] != "held" or goal.get("waiting_for") != "position":
                lost_since = None
                continue
            lost_since = lost_since or time.monotonic()
            if len(short_moves) == len(LOST_SECS) or time.monotonic() - lost_since < LOST_SECS[len(short_moves)]:
                continue
            if not await front_is_watched():
                stayed_put = {"stayed_put": "a cliff or distance sensor is not reporting, so it did not move to find out where it is"}
                continue
            if self.changing.locked():  # newer work is about to end this trip
                continue
            lost_since, stayed_put = None, {}
            log.info("lost: making a short move to look again")
            moved = await self.ask_motion("drive", heard_at=heard_at, steps=SHORT_MOVES[len(short_moves)])
            if moved.get("error") in ("cancelled", "stopped"):
                return moved
            short_moves.append(moved)
            reply = await self.start_trip(heard_at, **asked)    # the nav node drops its trip when a move takes the wheels
            if self.trip_cancelled.is_set():
                await self.ask_nav("nav_cancel")
                return {"ok": False, "error": "cancelled"}
            if not reply.get("accepted"):
                return {**with_trip_note(reply), "short_moves": short_moves}
            goal = reply["goal"]
        if last_look and goal["state"] == "cancelled":
            return {"ok": False, "error": "cancelled"}  # we ended it for newer work: said as a move cut short says it
        ended = {**with_trip_note({"ok": True, "accepted": True, "goal": goal}), **stayed_put}
        return {**ended, "short_moves": short_moves} if short_moves else ended

    async def ask_motion(self, tool: str, **parameters) -> dict:
        return await ask(self.motion_socket, {"tool": tool, **parameters}, MOTION_REPLY_SECS)

    async def ask_nav(self, cmd: str, **parameters) -> dict:
        return await ask(self.nav_socket, {"cmd": cmd, **parameters}, NAV_REPLY_SECS)
