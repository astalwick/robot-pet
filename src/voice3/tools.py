"""The tools the model can call, and what each one does.

`run` is the only way in, and it returns when the tool is done. A tool that
turns the wheels goes through `Wheels.take`, and `look` puts what it saw under
"views", which the conversation shows the model as a picture.
"""

from __future__ import annotations

import asyncio
import base64
import http.client
import math
import os
import time
import urllib.request
from pathlib import Path

from lib.log import setup_logging
from robot_nav import nearest_place, places_on_map
from telemetry.paths import DEFAULT_CAMERA_PORT, DEFAULT_EYES_SOCKET, DEFAULT_HEAD_SOCKET, DEFAULT_SUBSCRIBE_SOCKET
from telemetry.socket_client import publish_message, read_telemetry_snapshot, send_voice_command
from voice.camera_overlay import HALF_FOV_H_DEGREES, annotate_snapshot
from voice.doa import STABLE_CACHE_MAX_AGE_SECONDS, to_relative_degrees
from voice.model_frames import save_model_frame
from voice3 import alerts
from voice3.wheels import TRIP_NOTES, with_trip_note

log = setup_logging("robot-voice")

CAMERA_URL = f"http://127.0.0.1:{DEFAULT_CAMERA_PORT}/snapshot.jpg"
CAMERA_SECS = 5.0
AT_PLACE_METERS = 2.0       # closer than this to a saved place is being there
HEAD_SECS = 5.0             # robot-head may wait three seconds for its servos to be powered before it answers
HEAD_TURN_DEGREES = 120     # as far as the head turns to either side
STRAIGHT_DEGREES = 5        # a head within this of straight ahead and level gets the marks on its picture
LONGEST_WAIT = 60.0         # seconds. A tool still running keeps the session open, so `wait` is for short pauses
NOTES_PATH = "/home/pi/.config/robot-pet/voice2-notes.txt"    # one note to a line. Delete a line, or the file, to forget
NOTES_ROOM = 2000           # characters. The notes are told to the model in every conversation, so they have to stay few

# The eyes' expressions, from docs/eyes.md. The last four play once. robot-head moves the head for some of them.
EXPRESSIONS = [
    "neutral", "happy", "excited", "laughing", "loving", "playful", "curious", "listening", "thinking", "confused",
    "surprised", "scared", "sad", "angry", "annoyed", "suspicious", "sleepy", "embarrassed", "pleading", "proud",
    "bored", "yes", "no", "celebrate", "dizzy",
]

# What the model is told when the wheels did not do as it asked, by the error that came back.
REFUSAL_NOTES = {
    "stopped": "the person said stop after this was asked",
    "replaced": "something asked later took the wheels",
    "cancelled": "ended early, by a newer move or by stop_moving",
    "not_started": "the move before it did not finish, so this one was not started",
}

# What the model is told about its own state each time it is asked, in names it can say.
BLOCK_SHOWN_SECS = 10.0     # a block that has cleared is still told for this long
SENSOR_NAMES = {
    "forward_left": "Forward left sensor", "forward_center": "Forward center sensor", "forward_right": "Forward right sensor",
    "cliff_left": "Left cliff sensor", "cliff_right": "Right cliff sensor", "lidar_forward": "Lidar, ahead", "lidar_rear": "Lidar, behind",
    "barrier_ahead": "No-go line ahead", "barrier_behind": "No-go line behind", "sensors_stale": "Distance sensors",
}
WAITING_FOR = {
    "lidar": "waiting for the lidar to start", "position": "waiting to know the position on the map",
    "nav2": "waiting for the route planner to start",
}

# The first parameter of every tool that takes time, and of the goodbye. The conversation speaks it.
SAY = {
    "type": "string",
    "description": "Spoken aloud as this tool starts, only when your reply has no words of its own. A few words, about this tool.",
}
# The second parameter of every tool that turns the wheels.
WHEN = {
    "type": "string",
    "enum": ["now", "after"],
    "description": "now: ends any move or trip under way and starts at once. after: waits for it to finish, and does not run if it failed.",
}


def tool(name: str, description: str, /, **parameters: dict) -> dict:
    """One function the model can call. Every parameter is required."""
    return {
        "type": "function",
        "name": name,
        "description": description,
        "parameters": {
            "type": "object", "properties": parameters, "required": list(parameters), "additionalProperties": False,
        },
        "strict": True,
    }


TOOLS = [
    tool(
        "say_nothing",
        "Says nothing in reply. Give the reason.",
        reason={
            "type": "string",
            "enum": ["not_for_me", "asked_to_wait", "nothing_to_add"],
            "description": "not_for_me: the words just heard were not said to you. You carry on as if they had not "
                           "been said. asked_to_wait: the person wants you quiet, like \"hang on\". What you had not "
                           "finished saying is dropped; your tools carry on. nothing_to_add: a fragment that is not "
                           "yet a sentence, or nothing new to say. Anything you were doing or saying carries on.",
        },
    ),
    tool("end_session", "Ends the conversation and stops listening, until your wake word is said again.", say=SAY),
    tool(
        "search_web",
        "Searches the web and returns a short answer. It takes a few seconds.",
        say=SAY,
        query={"type": "string", "description": "What to search for."},
    ),
    tool(
        "move",
        "Drive the robot straight by distance, up to 2 meters at a time. Returns when the move is over, with a "
        "picture of what your head faces then: there is no need to look as well.",
        say=SAY,
        when=WHEN,
        distance_meters={"type": "number", "description": "Distance to drive: positive forward, negative backward."},
    ),
    tool(
        "turn",
        "Turn the robot in place. Returns when the turn is over, with a picture of what your head faces then: "
        "there is no need to look as well.",
        say=SAY,
        when=WHEN,
        degrees={"type": "number", "description": "How far to turn: positive for left, negative for right, 1 to 360 degrees."},
    ),
    tool(
        "drive",
        "Drive the wheels through a list of steps, one after another. Each step is a forward speed and a turn "
        "rate, held for some seconds. A speed and a turn rate together make a curve. The top speed is 0.4 meters "
        "a second, the top turn rate is 120 degrees a second, and the whole drive can last 10 seconds. It returns "
        "when the drive is over. If the drive ends early, the result says why.",
        say=SAY,
        when=WHEN,
        steps={
            "type": "array",
            "description": "The steps, in the order they are driven.",
            "items": {
                "type": "object",
                "properties": {
                    "forward_meters_per_second": {"type": "number", "description": "Positive forward, negative backward, 0 to stay on the spot."},
                    "turn_degrees_per_second": {"type": "number", "description": "Positive to the left, negative to the right, 0 to go straight."},
                    "seconds": {"type": "number", "description": "How long this step lasts."},
                },
                "required": ["forward_meters_per_second", "turn_degrees_per_second", "seconds"],
                "additionalProperties": False,
            },
        },
    ),
    tool("stop_moving", "Stops the wheels. Ends any move or trip under way, and those waiting to follow it."),
    tool(
        "navigate_to",
        "Drive to a saved place by name, or to a point on the map by its x and y. The robot plans its own way "
        "around obstacles. It returns when the robot has arrived, or says why it did not. A trip may wait before it "
        "leaves: it then leaves by itself. If the robot is lost, it makes short moves by itself to work "
        "out where it is, then makes the trip. If you name a place that does not exist, the result lists the places "
        "that do.",
        say=SAY,
        when=WHEN,
        place={"type": ["string", "null"], "description": "A saved place name, exactly as where_am_i or an earlier error listed it. null to go to a point."},
        x={"type": ["number", "null"], "description": "The point's x on the map in meters, as where_am_i gives positions. null with a place."},
        y={"type": ["number", "null"], "description": "The point's y on the map in meters. null with a place."},
        heading_degrees={
            "type": ["number", "null"],
            "description": "The way to face on arriving at a point, as where_am_i gives headings. null to keep the way it arrives. A saved place has its own.",
        },
    ),
    tool(
        "check_navigation",
        "How the trip is going right now: held (and what it waits for), navigating (with the distance remaining), "
        "arrived, cancelled or failed. Answers at once.",
    ),
    tool(
        "create_place",
        "Permanently saves the robot's current spot on the map under a name. Use it only when a person asks for a "
        "place to be saved or remembered. To come back to a spot during a task, get its x and y from where_am_i and "
        "give them to navigate_to. Only works once the robot knows where it is on a saved map.",
        name={
            "type": "string",
            "description": "The place name, for example 'kitchen' or 'living room': lowercase letters, digits, spaces, - and _ only.",
        },
    ),
    tool(
        "where_am_i",
        "Where the robot is: the map it is on, whether it has localized, its position on that map, the nearest "
        "saved place and how far away it is, and every saved place on this map with its position. Positions are x "
        "and y in meters on the map. heading_degrees is the way the robot faces: 0 along the map's x axis, 90 along "
        "its y axis.",
    ),
    tool(
        "check_distances",
        "How far things are from the robot right now: the distance sensors' readings and the lidar's scan. The "
        "lidar gives the nearest thing in each of twelve directions all the way around, in meters from the middle "
        "of your body, with null where nothing came back. It only scans while your wheels are in use or were in "
        "the last minute.",
    ),
    tool(
        "check_health",
        "Check the robot's own body: motor battery, Pi battery, motor rail, drive and safety state, and computer "
        "health.",
    ),
    tool(
        "look",
        "Take a picture with the camera in your head: what your head faces right now, about 85 degrees across. "
        "The result also says where your head points and where each face in the picture is, in degrees left and "
        "up from the middle of the picture.",
    ),
    tool(
        "show_pictures",
        "Retrieves pictures by ID#. Can retrieve multiple pictures in one tool call.",
        picture_ids={"type": "array", "items": {"type": "integer"}},
    ),
    tool(
        "move_head",
        "Turn, tilt and roll your head, and the camera in it. 0 and 0 is straight ahead of your body. It returns "
        "once the head is there, with a picture of what it faces then: there is no need to look as well. The head "
        "stays that way until you move it again. Once its seconds are up and what you are doing is finished, it "
        "turns back toward whoever you are talking with.",
        left_degrees={"type": ["number", "null"], "description": "How far to turn the head: positive for left, negative for right, up to 120 either way. null leaves it as it is."},
        up_degrees={"type": ["number", "null"], "description": "How far to tilt the head: positive for up, up to 65, and negative for down, down to -40. null leaves it as it is."},
        roll_degrees={"type": "number", "description": "How far to tip the head: positive toward your left shoulder, negative toward your right, up to 25 either way."},
        seconds={"type": ["number", "null"], "description": "How long your head stays that way at least, up to 600. null is about six seconds."},
    ),
    tool(
        "move_eyes",
        "Move your eyes without moving your head. They stay that way until you move them again. The camera does "
        "not move with them.",
        left={"type": "number", "description": "From -1, all the way to your right, to 1, all the way to your left. 0 is straight ahead."},
        up={"type": "number", "description": "From -1, all the way down, to 1, all the way up. 0 is straight ahead."},
    ),
    tool(
        "set_expression",
        "Show a feeling on your face. Your eyes take the expression, and with some your head moves too. 'yes' is "
        "a nod and 'no' is a shake of the head. 'yes', 'no', 'celebrate' and 'dizzy' play once. Any other stays "
        "for the seconds you give it, or until you set another. It returns at once.",
        say={"type": "string", "description": "What you say with this expression, only when your reply has no words of its own. Empty to say nothing."},
        name={"type": "string", "enum": EXPRESSIONS, "description": "Which expression to show."},
        seconds={"type": "number", "description": "After this many seconds your face goes back to neutral."},
    ),
    tool(
        "inspect_speaker_direction",
        "The direction the person's voice last came from, and whether that is fresh. relative_degrees is positive "
        "for left and negative for right, as `turn` and `move_head` take them.",
    ),
    tool(
        "wait",
        "Do nothing for a while. Returns when the wait is over.",
        seconds={"type": "number", "description": "How long to wait, up to 60."},
    ),
    tool(
        "set_timer",
        "Set a timer. When it goes off, you are told and given its note. It goes off even if the conversation "
        "has ended.",
        seconds={"type": "number", "description": "How long from now until it goes off."},
        note={"type": "string", "description": "What you are told when it goes off. You may remember nothing else of this conversation by then."},
    ),
    tool(
        "cancel_timer",
        "Cancel a timer that is running.",
        note={"type": "string", "description": "The timer's note, word for word as you set it."},
    ),
    tool(
        "add_note",
        "Write something down so that you still know it in later conversations: a name, where a thing is kept, what "
        "someone likes. You are told your notes when a conversation starts.",
        note={"type": "string", "description": "One short sentence that will make sense by itself, weeks from now."},
    ),
    tool(
        "remove_note",
        "Take out one of your notes.",
        note={"type": "string", "description": "The note, word for word as you wrote it."},
    ),
    tool(
        "update_todos",
        "Changes your to-do list. While there is a list, it is shown to you every time under \"Your to-do list:\", "
        "each task with its number, its status, and its findings under it. Send one change for each task to add or to "
        "change. A task you send no change for stays exactly as it is. To add a task, send id null with its task and "
        "its status: it goes to the end of the list and is given the next number. To change a task, send its number "
        "as id, and for each of task, status and finding either the new value, or null to leave that as it is. Write "
        "each result as a finding as soon as you have it, also while its task is still in progress: a task can have "
        "several findings. The person does not hear the list.",
        changes={
            "type": "array",
            "description": "One change for each task to add or to change. Tasks that stay as they are are not sent.",
            "items": {
                "type": "object",
                "properties": {
                    "id": {
                        "type": ["integer", "null"],
                        "description": "To change a task on the list: its number, as the list shows it. To add a new task: null.",
                    },
                    "task": {
                        "type": ["string", "null"],
                        "description": "For a new task: what to do, in a few words. For a task on the list: new words "
                                       "for it, or null to leave its words as they are.",
                    },
                    "status": {
                        "type": ["string", "null"],
                        "enum": ["pending", "in_progress", "done", "removed", None],
                        "description": "The task's new status. removed takes the task off the list, and its findings "
                                       "with it. null leaves the status as it is. A new task sent with null is pending.",
                    },
                    "finding": {
                        "type": ["string", "null"],
                        "description": "One new finding to put under this task: a sentence saying what you found, or "
                                       "what the result was. It is added to the findings already there. null adds "
                                       "none. A finding cannot be changed or taken out.",
                    },
                },
                "required": ["id", "task", "status", "finding"],
                "additionalProperties": False,
            },
        },
    ),
]


async def run(conversation, heard_at: float, name: str, arguments: dict) -> dict:
    """Run one tool call and return its result for the model. heard_at is when the words that led to it were spoken."""
    log.info("tool %s %s", name, arguments)
    wheels = conversation.wheels
    match name:
        case "search_web":
            return await search_web(conversation, arguments["query"])
        case "move" | "turn":
            result = await use_wheels(wheels, heard_at, name, **arguments)
            if hint := trouble_hint(result, arguments):
                result["hint"] = hint
            if result["ok"] or hint:    # what is ahead now, or what stopped it, so it need not ask to look
                result["views"] = await see(conversation.pictures, await snapshot())
            return result
        case "drive":
            result = await use_wheels(wheels, heard_at, name, **arguments)
            result["map_known"] = where_am_i(await snapshot()).get("localized") is True
            return result
        case "navigate_to":
            heading = arguments["heading_degrees"]
            trip = await use_wheels(
                wheels, heard_at, name, arguments["say"], arguments["when"],
                place=arguments["place"], x=arguments["x"], y=arguments["y"],
                yaw=None if heading is None else math.radians(heading),
            )
            if (trip.get("goal") or {}).get("reason") == "blocked":
                trip["note"] = " ".join([trip["note"], *block_lines(await snapshot())])
            return trip
        case "stop_moving":
            return with_refusal_note(await wheels.cancel(heard_at))
        case "check_navigation":
            return await check_navigation(wheels)
        case "create_place":
            return await wheels.ask_nav("create_place", **arguments)
        case "where_am_i":
            return where_am_i(await snapshot())
        case "check_distances":
            return check_distances(await snapshot())
        case "check_health":
            return check_health(await snapshot())
        case "look":
            around = await snapshot()
            views = await see(conversation.pictures, around)
            return {"ok": True, **faces_and_head(around), "views": views} if views else {"ok": False, "error": "camera_unavailable"}
        case "move_head":
            head = await point_head(**arguments) or {"ok": False, "error": "head_unavailable"}
            if head["ok"]:
                if abs(arguments["left_degrees"] or 0) > HEAD_TURN_DEGREES:
                    head["note"] = f"Your head stopped at {HEAD_TURN_DEGREES} degrees, its limit. To face further around, turn your body."
                head["views"] = await see(conversation.pictures, await snapshot())     # what the head faces now
            return head
        case "show_pictures":
            picture_ids = arguments["picture_ids"]
            stored = [picture_id for picture_id in picture_ids if picture_id in conversation.pictures]
            return {
                "ok": bool(stored),
                "shown": stored,
                "no_such_picture": [picture_id for picture_id in picture_ids if picture_id not in stored],
                "views": [part for picture_id in stored for part in conversation.pictures[picture_id]],
            }
        case "move_eyes":
            eyes = await asyncio.to_thread(send_voice_command, DEFAULT_EYES_SOCKET, {"cmd": f"look {arguments['left']} {-arguments['up']}"})
            return eyes_reply(eyes)
        case "set_expression":
            return await set_expression(arguments["name"], arguments["seconds"])
        case "inspect_speaker_direction":
            return {"ok": True, **speaker_direction(conversation.direction)}
        case "wait":
            await asyncio.sleep(min(arguments["seconds"], LONGEST_WAIT))
            return {"ok": True}
        case "set_timer":
            conversation.timers.append({"note": arguments["note"], "rings_at": time.time() + arguments["seconds"]})
            return {"ok": True}
        case "cancel_timer":
            timer = next((timer for timer in conversation.timers if timer["note"] == arguments["note"]), None)
            if not timer:
                return {"ok": False, "error": "no timer has that note"}
            conversation.timers.remove(timer)   # in place: the list is the voice service's
            return {"ok": True}
        case "add_note" | "remove_note":
            return change_notes(name, arguments["note"])
        case "update_todos":    # in place: the list is the voice service's
            todos = conversation.todos
            listed = {todo["id"]: todo for todo in todos}
            changes = arguments["changes"]
            if wrong := [change["id"] for change in changes if change["id"] is not None and change["id"] not in listed]:
                return {"ok": False, "error": f"no task on the list has the number {wrong[0]}. Nothing was changed."}
            if any(change["id"] is None and not change["task"] for change in changes):
                return {"ok": False, "error": "a new task needs its task. Nothing was changed."}
            added = []
            for change in changes:
                todo = listed.get(change["id"])
                if not todo:
                    todo = {"id": max([0] + [todo["id"] for todo in todos]) + 1, "task": "", "status": "pending", "findings": []}
                    todos.append(todo)
                    added.append(todo["id"])
                todo["task"] = change["task"] or todo["task"]
                todo["status"] = change["status"] or todo["status"]
                if change["finding"]:
                    todo["findings"].append(change["finding"])
            todos[:] = [todo for todo in todos if todo["status"] != "removed"]
            if todos and all(todo["status"] == "done" for todo in todos):
                finished = list(todos)
                todos.clear()
                return {"ok": True, "note": "Every task is done, so the list is put away. This is the last you see of it.", "list": finished}
            # Told only "ok", it takes the task it sees on the list for an older one, and removes the one it thinks it added twice.
            return {"ok": True, "added_as_number": added} if added else {"ok": True}
    log.warning("unknown tool %s %s", name, arguments)
    return {"ok": False, "error": f"unknown tool {name}"}


async def search_web(conversation, query: str) -> dict:
    if not query.strip():
        return {"ok": False, "error": "nothing to search for"}
    try:
        return {"ok": True, "answer": await conversation.search(query)}
    except Exception as error:      # whatever went wrong at the provider, the person is told the search failed
        conversation.note("api_error", provider="OpenAI search", reason=alerts.reason(error))
        log.warning("the search for %r failed: %r", query, error)
        return {"ok": False, "error": "the search failed"}


# Moving


async def check_navigation(wheels) -> dict:
    status = await wheels.ask_nav("nav_status")
    if not status["ok"]:
        return status
    if not status.get("goal"):
        return {"ok": True, "goal": None, "note": "no navigation goal has been given"}
    return with_trip_note({"ok": True, "goal": status["goal"], "pose": status.get("pose")})


async def use_wheels(wheels, heard_at: float, name: str, say: str, when: str, **parameters) -> dict:
    """Do one thing with the wheels, from the call to its end. `say` is not for the wheels: the conversation speaks it."""
    return with_refusal_note(await wheels.take(heard_at, name, when, **parameters))


def with_refusal_note(result: dict) -> dict:
    """What the wheels answered, with a sentence about why if they did not do it, or not to the end."""
    note = REFUSAL_NOTES.get(result.get("error"))
    if result.get("error") in ("replaced", "cancelled"):
        return {**result, "note": note, "own_doing": True}  # the model's own newer call did this
    return {**result, "note": note} if note else result


def trouble_hint(result: dict, parameters: dict) -> str | None:
    """What usually helps when a move was blocked or the wheels stalled."""
    if result.get("error") == "encoder_no_progress":
        way_out = "Drive forward" if parameters.get("distance_meters", 0) < 0 else "Back up"
        return (
            "Your wheels stalled but no front sensor tripped. You are probably snagged on something beside your "
            "body at wheel height, like a doorframe edge or a furniture leg. "
            f"{way_out} straight to free yourself. Do not turn in place while snagged."
        )
    if result.get("error") == "lidar_unavailable":
        return (
            "Your lidar did not start scanning, so you did not drive: you do not drive forward or back without it. "
            "You can still turn. Say that your lidar is not working."
        )
    if result.get("error") != "safety_blocked":
        return None
    blocked_by = str(result.get("blocked_by")).lower()
    if "cliff" in blocked_by:
        return "A cliff sensor tripped. Back away from the edge before anything else."
    if blocked_by == "lidar_forward_obstacle":
        return "The lidar sees something within reach straight ahead. Back up, then pick a direction with more clearance."
    if blocked_by == "lidar_rear_obstacle":
        return "The lidar sees something within reach behind you. Drive forward, then turn before backing up again."
    for side in ("right", "left"):
        if side in blocked_by:
            return (
                f"You are blocked on the {side} side. Back up 0.2 to 0.3 meters to create clearance before turning; "
                f"turning in place will sweep your {side} corner into the obstacle."
            )
    if "center" in blocked_by:
        return "Blocked straight ahead. Back up, then pick a direction with more clearance."
    return None


# The face


async def set_expression(name: str, seconds: float | None, head: bool = True) -> dict:
    """The eyes take the expression, and the head is told of it. The head's part isn't waited for: it is only for show.
    Without `head` only the eyes show it, and the camera stays where it points.

    Both go back to neutral by themselves after `seconds`, if there are any.
    """
    eyes = await asyncio.to_thread(send_voice_command, DEFAULT_EYES_SOCKET, {"cmd": name, "for_seconds": seconds})
    if head:
        publish_message(DEFAULT_HEAD_SOCKET, {"cmd": name, "for_seconds": seconds})
    return eyes_reply(eyes)


def eyes_reply(eyes: dict | None) -> dict:
    if eyes is None:
        return {"ok": False, "error": "the eyes aren't answering"}
    return {"ok": True} if eyes["ok"] else {"ok": False, "error": eyes["error"]}


async def point_head(left_degrees: float | None, up_degrees: float | None, roll_degrees: float = 0, seconds: float | None = None) -> dict | None:
    """Point the head and wait until it is there. None for left or up leaves that as it is. Returns robot-head's
    reply, or None on a robot without one."""
    message = {"look": [left_degrees, up_degrees, roll_degrees], "for_seconds": seconds}
    head = await asyncio.to_thread(send_voice_command, DEFAULT_HEAD_SOCKET, message, HEAD_SECS)
    if head and head["ok"]:
        await asyncio.sleep(head["seconds"])
    return head


# Seeing


async def see(pictures: dict[int, list], around: dict | None) -> list[dict]:
    """What the camera sees, as the parts of a model input. Nothing if the camera does not answer.

    The picture is given the next ID# and kept in pictures, for show_pictures.

    The marks are drawn for a camera that looks straight ahead, so a picture taken any other way goes without
    them. With no robot-head, the head is taken to be straight.
    """
    head = head_now(around)
    straight = head is None or all(abs(head[joint]) <= STRAIGHT_DEGREES for joint in ("left", "up", "roll"))
    caption = (" Head straight ahead." if straight else head_sentence(head)) + position_sentence(where_am_i(around))
    try:
        picture = await asyncio.to_thread(take_picture, forward_clearances(check_distances(around)) if straight else None)
    except (OSError, http.client.HTTPException) as error:
        log.warning("no picture from the camera: %r", error)
        return []
    picture_id = max(pictures, default=0) + 1      # only now: another tool may have taken a picture while the camera answered
    caption = f"Picture ID# {picture_id}.{caption}"
    save_model_frame(picture, "look", caption)
    pictures[picture_id] = [
        {"type": "input_text", "text": caption},
        {"type": "input_image", "image_url": f"data:image/jpeg;base64,{base64.b64encode(picture).decode()}"},
    ]
    return pictures[picture_id]


def take_picture(clearances: dict | None) -> bytes:
    """A picture from the camera. Given the forward clearances, it has the marks drawn on it."""
    return camera_jpeg() if clearances is None else annotate_snapshot(camera_jpeg(), clearances)


def camera_jpeg() -> bytes:
    with urllib.request.urlopen(CAMERA_URL, timeout=CAMERA_SECS) as response:
        return response.read()


def forward_clearances(distances: dict) -> dict[str, float | None]:
    """How far each forward sensor sees, in meters. Infinite when nothing is in range, None when it is not reporting."""
    clearances = {"left": None, "center": None, "right": None}
    for reading in distances.get("sensors", {}).get("readings", []):
        for side in clearances:
            if reading.get("role") == "forward" and side in reading["name"].lower():
                clearances[side] = math.inf if reading.get("status") == "no_object_in_range" else reading.get("clearance_m")
    return clearances


def head_sentence(head: dict) -> str:
    """Which way the picture looks, in the words of move_head."""
    left, up, roll = head["left"], head["up"], head["roll"]
    turned = f"turned {abs(left)} degrees {'left' if left > 0 else 'right'}" if left else ""
    tilted = f"tilted {abs(up)} degrees {'up' if up > 0 else 'down'}" if up else ""
    rolled = f"rolled {abs(roll)} degrees toward your {'left' if roll > 0 else 'right'} shoulder" if roll else ""
    return f" Head {', '.join(filter(None, (turned, tilted, rolled)))}."


def position_sentence(here: dict) -> str:
    """Where the robot stood on the map, as where_am_i and navigate_to give positions. Nothing when it does not know."""
    if not here["ok"] or not here["localized"] or not here["position"]:
        return ""
    near = f" near {here['at_place']}," if here["at_place"] else ""
    position = here["position"]
    return f" Taken{near} at x {position['x']}, y {position['y']}, heading_degrees {position['heading_degrees']} on the map {here['map']}."


# The notes, and where a voice came from


def read_notes() -> list[str]:
    """What the model wrote down in earlier conversations. It is told so when a conversation starts."""
    try:
        return Path(NOTES_PATH).read_text().splitlines()
    except FileNotFoundError:   # nothing noted yet
        return []


def change_notes(name: str, note: str) -> dict:
    """Add a note to the file, or take one out. A note is one line."""
    note = " ".join(note.split())
    notes = read_notes()
    if name == "add_note":
        notes.append(note)
        if sum(map(len, notes)) > NOTES_ROOM:
            return {"ok": False, "error": "your notes are full: remove one that no longer matters, then add this one"}
    elif note in notes:
        notes.remove(note)
    else:
        return {"ok": False, "error": "there is no such note", "notes": notes}
    try:
        Path(f"{NOTES_PATH}.tmp").write_text("".join(f"{line}\n" for line in notes))
        os.replace(f"{NOTES_PATH}.tmp", NOTES_PATH)    # all of it or none of it, if the power goes
    except OSError as error:
        log.warning("the notes were not saved: %r", error)
        return {"ok": False, "error": "the notes could not be saved"}
    return {"ok": True}


def speaker_direction(direction) -> dict:
    """Where the person's voice last came from, relative to the robot's front."""
    age = direction.age(time.monotonic())
    if age is None:
        return {"relative_degrees": None, "age_seconds": None, "fresh": False}
    return {
        "relative_degrees": to_relative_degrees(direction.stable_angle),
        "age_seconds": round(age, 1),
        "fresh": age <= STABLE_CACHE_MAX_AGE_SECONDS,
    }


# Reading the telemetry


async def snapshot() -> dict | None:
    return await asyncio.to_thread(read_telemetry_snapshot, DEFAULT_SUBSCRIBE_SOCKET)


def part(around: dict, name: str, source: str, *fields: str) -> dict:
    """Some fields of one part of a snapshot, if the service that publishes it is up to date."""
    value = around.get(name)
    if around["sources"].get(source, {}).get("stale") is not False or not isinstance(value, dict):
        return {"available": False}
    return {"available": True, **{field: value.get(field) for field in fields}}


def right_now(around: dict) -> str:
    """The robot's state as the model is told it each time it is asked: the trip, the position, and what is in the way or not working.

    Motor power, the wheel controller and the lidar are off while the robot is parked, so that is not told as a fault.
    """
    lines = [trip_line(around), position_line(around), *block_lines(around), *fault_lines(around)]
    return "\n".join(filter(None, lines))


def trip_line(around: dict) -> str:
    goal = part(around, "nav", "nav", "goal").get("goal")
    if not goal or goal["state"] not in ("held", "navigating"):
        return ""
    where = goal["target"] or f"x {goal['x']:.2f}, y {goal['y']:.2f}"
    if goal["state"] == "held":
        return f"Trip to {where}: {WAITING_FOR.get(goal.get('waiting_for'), 'getting ready to leave')}."
    left = f", {goal['remaining_m']} m to go" if goal["remaining_m"] is not None else ""
    return f"Trip to {where}: navigating{left}."


def position_line(around: dict) -> str:
    here = where_am_i(around)
    if not here["ok"]:
        return ""
    state = around["nav"].get("state")
    if state in ("searching", "off_map"):
        return f"Position unknown: {'searching' if state == 'searching' else 'off the map'}."
    if not here["position"]:
        return "Position unknown."
    position = here["position"]
    known = "Position" if here["localized"] else "Last known position"
    return f"{known}: x {position['x']}, y {position['y']}, heading {position['heading_degrees']}."


def block_lines(around: dict) -> list[str]:
    """What holds the wheels back, or did a moment ago. It is only judged while the wheel controller is on."""
    drive = part(around, "drive_status", "robot_motion", "roboclaw_ready", "safety_reason", "safety_reverse_reason", "clearances_mm", "last_block")
    if not drive.get("roboclaw_ready"):
        return []
    distances = dict(drive["clearances_mm"] or {})
    for reading in part(around, "sensors", "sensors", "readings").get("readings") or []:
        distances[reading["name"]] = reading["distance_mm"]
    blocks = [(reason, "blocked") for reason in (drive["safety_reason"], drive["safety_reverse_reason"]) if reason]
    last = drive["last_block"]
    if last and last["age_seconds"] <= BLOCK_SHOWN_SECS and last["reason"] not in (drive["safety_reason"], drive["safety_reverse_reason"]):
        blocks.append((last["reason"], f"was blocked until {last['age_seconds']:.0f} s ago"))
    lines = []
    for reason, blocked in blocks:
        sensor = reason.removesuffix("_obstacle").removesuffix("_cliff")
        direction = "backward" if sensor in ("lidar_rear", "barrier_behind") else "forward"
        distance = distances.get(sensor)
        nothing = "no readings" if reason == "sensors_stale" else "nothing in range"
        seen = nothing if distance is None else f"{distance} mm"
        lines.append(f"{SENSOR_NAMES.get(sensor, sensor)}: {seen} ({direction} movement {blocked}).")
    return lines


def fault_lines(around: dict) -> list[str]:
    lines = []
    sensors = part(around, "sensors", "sensors", "status", "readings")
    if sensors.get("status") in ("driver_unavailable", "error"):
        lines.append("Distance and cliff sensors: not working.")
    for reading in sensors.get("readings") or []:
        if not reading["ok"]:
            lines.append(f"{SENSOR_NAMES.get(reading['name'], reading['name'])}: not working.")
    lidar = part(around, "lidar", "lidar", "status").get("status")
    if lidar in ("unplugged", "driver_stopped", "fault"):
        lines.append(f"Lidar: not working ({lidar.replace('_', ' ')}).")
    pi_battery = part(around, "pi_battery", "pi_battery", "status", "percent", "shutdown_pending")
    if pi_battery.get("shutdown_pending"):
        lines.append("Pi battery: empty, about to shut down.")
    elif pi_battery.get("status") in ("low", "critical"):
        lines.append(f"Pi battery: low, {pi_battery['percent']} percent.")
    motor_battery = around.get("motor_battery") or {}
    if part(around, "motor_rail", "motor_rail", "state").get("state") == "low_battery_cutoff":
        lines.append("Motor battery: too low, so motor power is cut off.")
    elif motor_battery.get("status") in ("low", "critical") and not motor_battery.get("stale"):
        lines.append(f"Motor battery: low, {motor_battery['percent_estimate']} percent.")
    return lines


def check_health(around: dict | None) -> dict:
    if around is None:
        return {"ok": False, "error": "telemetry_unavailable"}
    battery = around.get("motor_battery") or {}
    battery_fields = ("status", "pack_voltage", "cell_voltage", "percent_estimate", "chemistry", "cell_count",
                      "capacity_mah", "stale", "stale_reason", "cached_at")
    return {
        "ok": True,
        # With the motors off there is no fresh reading, so the last one is kept and marked stale.
        "battery": {"available": True, **{field: battery.get(field) for field in battery_fields}} if battery.get("stale")
        else part(around, "motor_battery", "robot_motion", *battery_fields),
        "pi_battery": part(around, "pi_battery", "pi_battery", "status", "pack_voltage", "percent", "current_amps",
                           "power_state", "runtime_minutes", "warning_voltage", "shutdown_voltage", "shutdown_pending"),
        "drive": part(around, "drive_status", "robot_motion", "state", "stop_reason", "safety_blocked", "safety_reason",
                      "safety_reverse_blocked", "safety_reverse_reason", "roboclaw_ready"),
        "motor_rail": part(around, "motor_rail", "motor_rail", "state", "reason", "last_pack_voltage"),
        "pi": part(around, "pi", "system", "uptime_seconds", "load_1m", "soc_temp_c", "disk_used_percent", "throttled_flags"),
    }


def check_distances(around: dict | None) -> dict:
    if around is None:
        return {"ok": False, "error": "telemetry_unavailable"}
    sensors = part(around, "sensors", "sensors", "status", "readings")
    if sensors["available"]:
        sensors["readings"] = [sensor_reading(reading) for reading in sensors["readings"] or []]
    lidar = part(around, "lidar", "lidar", "status", "nearest_meters")
    if lidar["available"]:
        nearest = lidar.pop("nearest_meters")
        if nearest:     # the first is straight ahead, and they go round to the left
            lidar["nearest"] = [{"left_degrees": (place * 30 + 180) % 360 - 180, "meters": meters} for place, meters in enumerate(nearest)]
    return {"ok": True, "sensors": sensors, "lidar": lidar}


def faces_and_head(around: dict | None) -> dict:
    """What `look` gives with its picture: where the head points, and where the faces in the picture are."""
    if around is None:
        return {}
    faces = part(around, "vision", "vision", "status", "faces", "image_width", "image_height")
    if faces["available"]:
        width, height = faces.pop("image_width"), faces.pop("image_height")
        faces["faces"] = [face_direction(face, height / width) for face in faces["faces"] or []]
    # "face_detection", not "vision" as in telemetry: when that was disabled, the model thought its camera was off.
    return {"head": head_pose(around), "face_detection": faces}


def face_direction(face: dict, tall: float) -> dict:
    """Where a face is from the middle of the picture, in the degrees `move_head` takes. `tall` is the picture's height over its width."""
    reach = 2 * math.tan(math.radians(HALF_FOV_H_DEGREES))  # the picture's width, one meter in front of the lens
    left = (0.5 - face["x"] - face["width"] / 2) * reach
    up = (0.5 - face["y"] - face["height"] / 2) * reach * tall
    return {
        "left_degrees": round(math.degrees(math.atan(left))),
        "up_degrees": round(math.degrees(math.atan(up))),
        "width": round(face["width"], 2),
    }


def head_pose(around: dict) -> dict:
    """Where the head points, as `move_head` takes it. robot-head doesn't know after the gamepad has moved it."""
    pointing = part(around, "head", "head", "pointing").get("pointing")
    if not pointing:
        return {"available": False}
    pan, roll, tilt = pointing
    return {"available": True, "left_degrees": round(-pan), "up_degrees": round(tilt), "roll_degrees": round(roll)}


def head_now(around: dict | None) -> dict | None:
    """Where the head points now, in degrees left, up and rolled to the left. None when
    robot-head doesn't say: on a robot without one, or after the gamepad has moved the head."""
    pose = head_pose(around) if around else {"available": False}
    if not pose["available"]:
        return None
    return {"left": pose["left_degrees"], "up": pose["up_degrees"], "roll": pose["roll_degrees"]}


def sensor_reading(reading: dict) -> dict:
    """One distance sensor, in words the model can use."""
    name, role, distance_mm = reading.get("name"), reading.get("role"), reading.get("distance_mm")
    if role == "forward" and reading.get("ok"):
        if distance_mm is None:     # a good measurement of nothing in range
            return {"name": name, "role": role, "status": "no_object_in_range"}
        stop_below_mm = reading["stop_below_mm"]
        return {
            "name": name, "role": role, "clearance_m": round(distance_mm / 1000, 2),
            "stops_below_m": round(stop_below_mm / 1000, 2), "tripped": distance_mm < stop_below_mm,
        }
    if role == "cliff" and reading.get("ok") and distance_mm is not None:
        cliff = distance_mm > reading["trip_above_mm"]
        return {"name": name, "role": role, "status": "cliff_detected" if cliff else "floor_normal"}
    return {"name": name, "role": role, "distance_mm": distance_mm, "ok": reading.get("ok")}


def where_am_i(around: dict | None) -> dict:
    nav = part(around, "nav", "nav", "mode", "state", "map", "localized", "pose", "places") if around else {"available": False}
    if not nav["available"]:
        return {"ok": False, "error": "nav_unavailable"}
    places, pose = nav["places"] or {}, nav["pose"]
    output = {
        "ok": True, "mode": nav["mode"], "map": nav["map"], "localized": nav["localized"] is True,
        "position": pose and {"x": round(pose["x"], 2), "y": round(pose["y"], 2), "heading_degrees": round(math.degrees(pose["yaw"]))},
        "places_on_map": [
            {"name": name, "x": round(places[name]["x"], 2), "y": round(places[name]["y"], 2)}
            for name in places_on_map(places, nav["map"])
        ],
        "at_place": None, "nearest_place": None,
    }
    if nav["mode"] == "mapping":
        output["note"] = "building a new map; save it before saving places"
    elif nav["state"] == "off_map":
        output["note"] = TRIP_NOTES["off_map"]
    elif not nav["localized"]:
        output["note"] = "not localized yet on this map"
    nearest = nearest_place(places, nav["map"], pose["x"], pose["y"]) if nav["localized"] and pose else None
    if nearest:
        name, distance = nearest
        output["nearest_place"] = {"name": name, "distance_m": round(distance, 1)}
        output["at_place"] = name if distance <= AT_PLACE_METERS else None
    return output
