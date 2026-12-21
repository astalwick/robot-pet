"""The wheels: one thing at a time, for one request.

Taking the wheels ends whatever they were doing. A request may take them only
if it was heard after the last stop, and no later request has taken them
since. The motion bridge and the nav node check the stop time again on their
side, so a move that slips past here is refused there.
"""

from __future__ import annotations

import asyncio
import json

from lib.log import setup_logging
from voice2.conversation import Request

log = setup_logging("robot-voice2")

MOTION_REPLY_SECS = 40.0    # the bridge answers a move when the move is over
NAV_REPLY_SECS = 3.0
TRIP_POLL_SECS = 1.0
NAV_LOCK_POLL_SECS = 0.25   # the nav node holds its lock for a moment after a voice move
NAV_LOCK_POLLS = 20
TRIP_START_POLL_SECS = 0.25 # a trip is accepted before the nav node has looked at whether it can leave
TRIP_START_POLLS = 4
TRIP_POLLS_MISSED = 5       # the nav node silent for this many polls in a row, and nobody knows how the trip is going

# What the model is told about a trip, by what it waits for, why it ended or why it was refused.
TRIP_NOTES = {
    "position": "still working out where it is; the trip leaves by itself once it knows",
    "lidar": "the lidar is starting up; the trip leaves by itself",
    "nav2": "the planner is starting up; the trip leaves by itself",
    "lost": "could not work out where it is; moving the robot a little and asking again may help",
    "off_map": "the robot does not know where it is: this spot is on none of its saved maps. It needs putting somewhere it knows, or this area mapping",
    "place_on_other_map": "that place is on another saved map (another floor, named in the result); the robot has to be carried there first",
    "no_reply": "the part that drives trips has stopped answering, so nobody knows whether this one is still going",
    "replaced": "the person has asked for something else since, and that newer request is handling it and will tell them",
    "wheels_busy": "the wheels have not been let go of yet; asking again in a moment may help",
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


class Wheels:
    def __init__(self, events: asyncio.Queue, motion_socket: str, nav_socket: str) -> None:
        self.events = events
        self.motion_socket = motion_socket
        self.nav_socket = nav_socket
        self.stopped_at = 0.0       # nothing heard at or before this moment may move the wheels
        self.taken_at = 0.0         # when the request that last took the wheels was heard
        self.working_for: Request | None = None     # the request whose move or trip is under way
        self.scanning_for: Request | None = None    # the request looking around, also between its turns
        self.watcher: asyncio.Task | None = None    # the task following that trip
        self.changing = asyncio.Lock()              # one take at a time
        self.stop_sends: set[asyncio.Task] = set()

    async def take(self, request: Request, tool: str, **parameters) -> dict:
        """Do one thing with the wheels for a request, ending whatever they were doing."""
        async with self.changing:
            if request.heard_at <= self.stopped_at:
                return {"ok": False, "error": "stopped"}
            if request.heard_at < self.taken_at:
                return with_trip_note({"ok": False, "error": "replaced"})
            self.taken_at = request.heard_at
            move, trip = await asyncio.gather(self.ask_motion("cancel"), self.ask_nav("nav_cancel"))
            if not move["ok"]:
                return move
            if not trip["ok"] and self.watcher and not self.watcher.done():
                return with_trip_note(trip)     # our trip may still be driving; without one, a silent nav node is no obstacle
            self.release(request, "ended: the person asked for something else")
            if tool == "navigate_to":
                return await self.start_trip(request, **parameters)
            self.working_for = request
            move = asyncio.create_task(self.ask_motion(tool, heard_at=request.heard_at, **parameters))
        return await self.finish(request, move)

    async def express(self, request: Request, kind: str) -> dict:
        """A gesture, if the wheels are free. It takes nothing, so it can never end work, whoever started it."""
        async with self.changing:
            status = await self.ask_nav("nav_status")
            goal = status.get("goal") or {}
            if request.heard_at <= self.stopped_at:
                return {"ok": False, "error": "stopped"}
            if not status["ok"]:
                return {"ok": False, "error": "can't tell whether a trip is under way, so no expression this time"}
            if self.working_for or self.scanning_for or goal.get("state") in ("held", "navigating"):
                return {"ok": False, "error": "busy moving, so no expression this time"}
            self.working_for = request
            move = asyncio.create_task(self.ask_motion("express", heard_at=request.heard_at, kind=kind))
        return await self.finish(request, move)

    async def finish(self, request: Request, move: asyncio.Task) -> dict:
        """Wait for a move outside the lock, so a newer request can take the wheels while it runs."""
        reply = await move
        async with self.changing:   # a cancel under way decides first how this ended
            if self.working_for is request:
                self.working_for = None
        return reply

    async def cancel(self, request: Request) -> dict:
        """End whatever the wheels are doing, for a person who changed their mind. Not a stop: a new command may follow."""
        async with self.changing:
            if request.heard_at < self.taken_at:
                return with_trip_note({"ok": False, "error": "replaced"})
            self.taken_at = request.heard_at
            was_working = self.working_for is not None
            move, trip = await asyncio.gather(self.ask_motion("cancel"), self.ask_nav("nav_cancel"))
            if not move["ok"]:
                return move     # it may still be going, so it keeps its owner and its watcher
            if not trip["ok"]:
                return with_trip_note(trip)
            self.release(request, "ended: the person cancelled it")
        return {"ok": True, "result": "cancelled" if was_working or trip.get("accepted") else "nothing_to_cancel"}

    def halt(self, heard_at: float) -> None:
        """Stop now. Nothing heard up to this moment may move the wheels again."""
        self.stopped_at = heard_at
        self.release(None, "stopped by the person")
        for send in (self.ask_motion("stop", heard_at=heard_at), self.ask_nav("nav_stop", heard_at=heard_at)):
            task = asyncio.create_task(send)
            self.stop_sends.add(task)
            task.add_done_callback(self.stop_sends.discard)

    def release(self, taker: Request | None, why: str) -> None:
        """The person ended what the wheels were doing. Tell the conversation whose work that was."""
        if self.watcher:
            self.watcher.cancel()
        if self.working_for not in (None, taker):
            self.events.put_nowait(("work_ended", self.working_for, why, True))
        self.working_for = None

    async def start_trip(self, request: Request, place: str) -> dict:
        for _ in range(NAV_LOCK_POLLS):
            if not (await self.ask_nav("nav_status")).get("nav_lock"):
                break
            await asyncio.sleep(NAV_LOCK_POLL_SECS)
        reply = await self.ask_nav("navigate_to", place=place, heard_at=request.heard_at)
        if reply.get("accepted"):
            self.working_for = request
            self.watcher = asyncio.create_task(self.watch_trip(request))
            for _ in range(TRIP_START_POLLS):
                if reply["goal"]["state"] != "held" or reply["goal"].get("waiting_for"):
                    break
                await asyncio.sleep(TRIP_START_POLL_SECS)
                reply["goal"] = (await self.ask_nav("nav_status")).get("goal") or reply["goal"]
        return with_trip_note(reply)

    async def watch_trip(self, request: Request) -> None:
        """Follow a trip until it ends by itself, then take the news to the conversation."""
        goal = {"state": "held"}
        missed = 0
        while goal["state"] in ("held", "navigating"):
            await asyncio.sleep(TRIP_POLL_SECS)
            status = await self.ask_nav("nav_status")
            missed = 0 if status["ok"] else missed + 1
            if status["ok"]:
                goal = status.get("goal") or {"state": "forgotten"}
            elif missed == TRIP_POLLS_MISSED:
                goal = {"state": "unknown", "reason": "no_reply"}
        async with self.changing:   # a cancel under way decides first how this ended, and ends this watch
            self.working_for = None
            self.events.put_nowait(("work_ended", request, f"trip {json.dumps(with_trip_note(goal))}", False))

    async def ask_motion(self, tool: str, **parameters) -> dict:
        return await ask(self.motion_socket, {"tool": tool, **parameters}, MOTION_REPLY_SECS)

    async def ask_nav(self, cmd: str, **parameters) -> dict:
        return await ask(self.nav_socket, {"cmd": cmd, **parameters}, NAV_REPLY_SECS)
