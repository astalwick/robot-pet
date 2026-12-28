"""The tools the model can call, and what each one does.

Adapted from voice/tools.py. `run` is the only way in. A tool that moves goes
through `Wheels.take`, and one that sees puts what it saw under "views", which
the chain gives the model as pictures. The hosted web search runs inside the
provider.
"""

from __future__ import annotations

import asyncio
import base64
import http.client
import json
import math
import os
import time
import urllib.request
from dataclasses import replace
from pathlib import Path

from config.vision import VisionConfigError, load_vision_config, save_vision_config
from lib.log import setup_logging
from robot_nav import nearest_place, places_on_map
from telemetry.paths import DEFAULT_CAMERA_PORT, DEFAULT_EYES_SOCKET, DEFAULT_HEAD_SOCKET, DEFAULT_SUBSCRIBE_SOCKET
from telemetry.socket_client import publish_message, read_telemetry_snapshot, send_voice_command
from voice.camera_overlay import HALF_FOV_H_DEGREES, annotate_snapshot
from voice.doa import STABLE_CACHE_MAX_AGE_SECONDS, to_relative_degrees
from voice.model_frames import save_model_frame
from voice2.wheels import TRIP_NOTES, with_trip_note

log = setup_logging("robot-voice2")

CAMERA_URL = f"http://127.0.0.1:{DEFAULT_CAMERA_PORT}/snapshot.jpg"
CAMERA_SECS = 5.0
AT_PLACE_METERS = 2.0       # closer than this to a saved place is being there
HEAD_SECS = 5.0             # robot-head may wait three seconds for its servos to be powered before it answers
STRAIGHT_DEGREES = 5        # a head within this of straight ahead and level gets the marks on its picture
PICTURE_SECS = 4.0          # how long the head looks straight ahead for the picture after a move: time to get there and take it
LONGEST_WAIT = 60.0         # seconds. A request that waits keeps the session open, so `wait` is for short pauses
NOTES_PATH = "/home/pi/.config/robot-pet/voice2-notes.txt"    # one note to a line. Delete a line, or the file, to forget
NOTES_ROOM = 2000           # characters. The notes go to the model with every call, so they have to stay few

# The eyes' expressions, from docs/eyes.md. The last four play once. robot-head moves the head for some of them.
EXPRESSIONS = [
    "neutral", "happy", "excited", "laughing", "loving", "playful", "curious", "listening", "thinking", "confused",
    "surprised", "scared", "sad", "angry", "annoyed", "suspicious", "sleepy", "embarrassed", "pleading", "proud",
    "bored", "yes", "no", "celebrate", "dizzy",
]

PICTURE_MARKS = (
    "The image includes a degree ruler along the bottom (L20 means turn left 20 degrees; R20 means turn "
    "right with degrees=-20), fixed corridor lines at half a meter and one meter ahead, and an orange "
    "SENSED corridor pair at the nearest forward sensor distance."
)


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
    {"type": "web_search"},
    tool(
        "start_job",
        "Begin a job: something you'll have to look, decide and act more than once to do, such as finding a thing. "
        "It says your opening words aloud and gives you time to think before each step. Call it first, by itself.",
        say={"type": "string", "description": "What you tell the person as you begin, in one short sentence."},
    ),
    tool(
        "update_todos",
        "Change the to-do list, which all requests share. Tasks are done one at a time, from the top. Use it to plan a "
        "job, and to put off what the person wants done after something else: add it as pending, and it is begun when "
        "the work under way ends. Send the whole list each time, with what is already on it. An empty list drops "
        "everything. Nobody hears it.",
        todos={
            "type": "array",
            "description": "Every task, in the order they are to be done.",
            "items": {
                "type": "object",
                "properties": {
                    "task": {"type": "string", "description": "What to do, in a few words."},
                    "status": {"type": "string", "enum": ["pending", "in_progress", "done"]},
                },
                "required": ["task", "status"],
                "additionalProperties": False,
            },
        },
    ),
    tool(
        "stop_moving",
        "Stop the wheels at once. It ends any move or trip in progress. Use it when the person wants the robot "
        "to stop moving. It has nothing to do with talking.",
    ),
    tool(
        "move",
        "Drive the robot straight by distance, up to 2 meters at a time. Returns when the move is over.",
        distance_meters={"type": "number", "description": "Distance to drive: positive forward, negative backward."},
    ),
    tool(
        "turn",
        "Turn the robot in place. Returns when the turn is over.",
        degrees={"type": "number", "description": "How far to turn: positive for left, negative for right, 1 to 360 degrees."},
    ),
    tool(
        "set_expression",
        "Show a feeling on your face. Your eyes take the expression and your head moves with it: it nods for 'yes', "
        "shakes for 'no', cocks to one side for 'curious', hangs for 'sad'. It does that from wherever it is looking, "
        "and goes on facing whoever you are talking with. 'yes', 'no', 'celebrate' and 'dizzy' play "
        "once. Any other stays until you set another, or for the seconds you give it. It returns at once, so call it "
        "along with whatever else you do.",
        name={"type": "string", "enum": EXPRESSIONS, "description": "Which expression to show."},
        seconds={"type": ["number", "null"], "description": "After this many seconds your face goes back to neutral. null keeps it until you set another."},
    ),
    tool(
        "move_eyes",
        "Look to one side, up or down with your eyes alone, without moving your head. They stay that way, under "
        "whatever expression you show, until you move them again. The camera is in your head, so this changes "
        "nothing about what you see.",
        left={"type": "number", "description": "From -1, all the way to your right, to 1, all the way to your left. 0 is straight ahead."},
        up={"type": "number", "description": "From -1, all the way down, to 1, all the way up. 0 is straight ahead."},
    ),
    tool(
        "drive",
        "Drive your wheels freely: a list of steps done one after another without a pause, each a forward speed "
        "and a turn rate held for some seconds. The two together make a curve, and a turn rate alone turns you on "
        "the spot. Speeds are held to 0.4 meters a second and 120 degrees a second, and a drive is at most 10 "
        "seconds in all. Returns when the drive is over, and ends a trip under way. A drop in the floor or "
        "something in the way ends the drive, and the result says which. The barriers drawn on your map end it "
        "only while you know where you are on the map, which the result's map_known says. A drive that goes "
        "forward or back first waits for the lidar to start scanning, which can take several seconds.",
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
    tool(
        "look",
        "See through the camera in your head: one picture of what your head faces right now, about 85 degrees "
        "across. It moves nothing. " + PICTURE_MARKS + " A picture taken with the head turned, tilted or rolled "
        "has none of these. With the picture come where your head points and the faces a detector found. A face's "
        "left_degrees and up_degrees are counted from the middle of the picture, so from where your head points, "
        "and its width is its share of the picture's width.",
    ),
    tool(
        "move_head",
        "Move your head, and the camera in it: turn it as far as 120 degrees to a side, tilt it up or down, and "
        "roll it, which tips it toward a shoulder as a person cocks their head. 0 and 0 is straight ahead of your "
        "wheels, which stay still. It takes no picture, and returns once the head is there. "
        "The head stays that way until its seconds are up or you move it again. Then it turns back toward whoever "
        "you are talking with. With null for both left_degrees and up_degrees it only rolls, and goes on facing "
        "them. An expression sets its own roll, and the picture after a move or a turn of your wheels is taken "
        "with the head straight ahead.",
        left_degrees={"type": ["number", "null"], "description": "How far to turn the head: positive for left, negative for right, up to 120 either way. null leaves it as it is."},
        up_degrees={"type": ["number", "null"], "description": "How far to tilt the head: positive for up, up to 65, and negative for down, down to -40. null leaves it as it is."},
        roll_degrees={"type": "number", "description": "How far to tip the head: positive toward your left shoulder, negative toward your right, up to 25 either way."},
        seconds={"type": ["number", "null"], "description": "How long your head stays that way, up to 600. null is about six seconds."},
    ),
    tool(
        "wait",
        "Do nothing for a while. Whatever you call after it begins when the wait is over.",
        seconds={"type": "number", "description": "How long to wait, up to 60."},
    ),
    tool(
        "check_health",
        "Check the robot's own body: motor battery, Pi battery, motor rail, drive and safety state, and computer "
        "health. Use this for questions about how the robot is doing, its power, or whether its motors are ready.",
    ),
    tool(
        "check_distances",
        "How far things are from the robot right now: the distance sensors' readings and the lidar's scan. The "
        "lidar gives the nearest thing in each of twelve directions all the way around, in meters from the middle "
        "of your body, with null where nothing came back. It only scans while your wheels are in use or were in "
        "the last minute.",
    ),
    tool(
        "set_face_detection",
        "Turn the camera's face detection on or off. While it is off, `look` gives you its picture without any faces' "
        "directions. While your head is turning toward whoever you talk with, faces are "
        "detected whatever this is set to, and the setting holds for afterwards.",
        on={"type": "boolean", "description": "true to turn it on, false to turn it off."},
    ),
    tool(
        "where_am_i",
        "Where the robot is: the map it is on, whether it has localized, its position on that map, the nearest "
        "saved place and how far away it is, and every saved place on this map with its position. Positions are x "
        "and y in meters on the map. heading_degrees is the way the robot faces: 0 along the map's x axis, 90 along "
        "its y axis. Does not move the robot.",
    ),
    tool(
        "inspect_speaker_direction",
        "Check the most recent direction the person's voice came from, relative to the robot, and whether that is "
        "fresh enough to act on. Its relative_degrees is positive for left and negative for right, as `turn` and "
        "`move_head` take them. Does not move the robot.",
    ),
    tool(
        "create_place",
        "Remember the robot's current spot on the map under a name, so it can drive back to it later. "
        "Only works once the robot knows where it is on a saved map.",
        name={
            "type": "string",
            "description": "The place name, for example 'kitchen' or 'living room': lowercase letters, digits, spaces, - and _ only.",
        },
    ),
    tool(
        "navigate_to",
        "Drive to a saved place by name, or to any point on the map by its x and y, planning around obstacles. "
        "Returns once the trip is accepted or refused, and you are told when it ends. A trip can be held, waiting "
        "for the lidar, the robot's position or the planner: it leaves by itself. An unknown place returns the "
        "places that exist. A point the robot cannot reach, such as one inside a wall, fails the trip. A new trip "
        "replaces the one under way. Follow the note in the result.",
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
    tool("cancel_navigation", "End the trip under way and stay here. Use it when the person no longer wants to go."),
    tool(
        "add_note",
        "Write something down so that you still know it in later conversations: a name, where a thing is kept, what "
        "someone likes. Your notes are listed at the end of your instructions. Note only what will matter another day.",
        note={"type": "string", "description": "One short sentence that will make sense by itself, weeks from now."},
    ),
    tool(
        "remove_note",
        "Take out a note that is wrong or no longer matters. To correct a note, remove it and add the right one.",
        note={"type": "string", "description": "The note, word for word as it is in your instructions."},
    ),
    tool(
        "set_timer",
        "Set a timer. When it goes off you are told so, with its note, as a request of its own. It goes off whether "
        "or not anyone is talking with you then: if you are asleep, it wakes you. Your instructions list the timers "
        "that are running. A restart of your voice program loses them.",
        seconds={"type": "number", "description": "How long from now until it goes off."},
        note={"type": "string", "description": "What you are told when it goes off. You may remember nothing else of this conversation by then."},
    ),
    tool(
        "cancel_timer",
        "Cancel a timer that is running.",
        note={"type": "string", "description": "The timer's note, word for word as it is in your instructions."},
    ),
    tool("stay_quiet", "Say nothing this time. Use it when there is nothing the person would want to hear."),
    tool(
        "end_session",
        "Stop listening until the person says the wake word again. "
        "Use when the person says goodbye or says they're finished.",
    ),
]


async def run(conversation, session_over: asyncio.Event, direction, request, name: str, arguments: str) -> dict:
    """Run one function call for a request and return its result for the model."""
    log.info("tool %s %s for %r", name, arguments, request.text)
    wheels = conversation.wheels
    arguments = json.loads(arguments)
    match name:
        case "start_job":
            request.is_job = True
            conversation.speaker.say(request, arguments["say"])
            return {"ok": True}
        case "update_todos":
            return update_todos(conversation, request, arguments["todos"])
        case "stop_moving":     # not its speech: talking over the robot has already ended that
            wheels.halt(request.heard_at)
            conversation.todos = []
            return {"ok": True, "stopped": True}
        case "move" | "turn":
            return await drive(wheels, request, name, **arguments)
        case "navigate_to":
            heading = arguments["heading_degrees"]
            result = await wheels.take(
                request, "navigate_to", place=arguments["place"], x=arguments["x"], y=arguments["y"],
                yaw=None if heading is None else math.radians(heading),
            )
            if result.get("accepted"):  # so a question asked on the way doesn't set off again
                conversation.record.append(f"[trip under way, for “{request.text}”]")
            return result
        case "check_navigation":
            return await check_navigation(wheels)
        case "cancel_navigation":
            return await wheels.cancel(request)
        case "set_expression":
            return await set_expression(**arguments)
        case "move_eyes":
            eyes = await asyncio.to_thread(send_voice_command, DEFAULT_EYES_SOCKET, {"cmd": f"look {arguments['left']} {-arguments['up']}"})
            return eyes_reply(eyes)
        case "wait":
            await asyncio.sleep(min(arguments["seconds"], LONGEST_WAIT))
            return {"ok": True}
        case "set_face_detection":
            return set_face_detection(arguments["on"])
        case "drive":
            result = await wheels.take(request, "drive", **arguments)
            result["map_known"] = where_am_i(await snapshot()).get("localized") is True
            return result
        case "look":
            around = await snapshot()
            views = await see("Here is the current camera snapshot from the robot.", "look", around, head_now(around))
            return {"ok": True, **faces_and_head(around), "views": views} if views else {"ok": False, "error": "camera_unavailable"}
        case "move_head":
            return await point_head(**arguments) or {"ok": False, "error": "head_unavailable"}
        case "check_health":
            return check_health(await snapshot())
        case "check_distances":
            return check_distances(await snapshot())
        case "where_am_i":
            return where_am_i(await snapshot())
        case "inspect_speaker_direction":
            return {"ok": True, **speaker_direction(direction)}
        case "create_place":
            return await wheels.ask_nav("create_place", **arguments)
        case "add_note" | "remove_note":
            return change_notes(name, arguments["note"])
        case "set_timer":
            conversation.timers.append({"note": arguments["note"], "rings_at": time.time() + arguments["seconds"]})
            return {"ok": True}
        case "cancel_timer":
            timer = next((timer for timer in conversation.timers if timer["note"] == arguments["note"]), None)
            if not timer:
                return {"ok": False, "error": "no timer has that note"}
            conversation.timers.remove(timer)   # in place: the list is the voice service's
            return {"ok": True}
        case "stay_quiet":
            return {"ok": True}
        case "end_session":
            conversation.goodbye(request)
            session_over.set()
            return {"ok": True, "ended": True}
    log.warning("unknown tool %s %s", name, arguments)
    return {"ok": False, "error": f"unknown tool {name}"}


# Moving


async def check_navigation(wheels) -> dict:
    status = await wheels.ask_nav("nav_status")
    if not status["ok"]:
        return status
    if not status.get("goal"):
        return {"ok": True, "goal": None, "note": "no navigation goal has been given"}
    return with_trip_note({"ok": True, "goal": status["goal"], "pose": status.get("pose")})


async def drive(wheels, request, name: str, **parameters) -> dict:
    """Do one thing with the wheels, then see where that left the robot."""
    result = await wheels.take(request, name, **parameters)
    if result.get("error") in ("stopped", "replaced", "cancelled"):
        return result   # the person ended it, so there is nothing here to go on with
    around = await snapshot()
    distances = check_distances(around)
    if distances["ok"]:
        result["distances"] = distances
    if hint := trouble_hint(result, parameters):
        result["hint"] = hint
    head = await point_head(0, 0, seconds=PICTURE_SECS)     # the picture's marks are drawn for a camera that looks straight ahead
    result["views"] = await see(caption_after(name, parameters, result), f"motion-{name}", around, head)
    return result


def caption_after(name: str, parameters: dict, result: dict) -> str:
    """What the camera view shows. Only a move that finished or was measured is said to have happened."""
    if not result["ok"] and "traveled_m" not in result and "measured_degrees" not in result:
        return "The camera view right now."
    if name == "move":
        meters = result.get("traveled_m", parameters["distance_meters"])
        moved = f"moving {abs(meters):.2f} meters {'forward' if meters >= 0 else 'backward'}"
    else:
        degrees = result.get("measured_degrees", parameters["degrees"])
        moved = f"turning {abs(degrees):.0f} degrees {'left' if degrees > 0 else 'right'}"
    trouble = {"safety_blocked": " (blocked)", "encoder_no_progress": " (stalled)"}.get(result.get("error"), "")
    return f"Camera view after {moved}{trouble}."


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


async def set_expression(name: str, seconds: float | None) -> dict:
    """The eyes take the expression, and the head is told of it. The head's part isn't waited for: it is only for show.

    Both go back to neutral by themselves after `seconds`, if there are any.
    """
    eyes = await asyncio.to_thread(send_voice_command, DEFAULT_EYES_SOCKET, {"cmd": name, "for_seconds": seconds})
    publish_message(DEFAULT_HEAD_SOCKET, {"cmd": name, "for_seconds": seconds})
    return eyes_reply(eyes)


def eyes_reply(eyes: dict | None) -> dict:
    if eyes is None:
        return {"ok": False, "error": "the eyes aren't answering"}
    return {"ok": True} if eyes["ok"] else {"ok": False, "error": eyes["error"]}


def set_face_detection(on: bool) -> dict:
    """robot-vision reads its config file again when it changes, as it does for the dashboard's switch."""
    try:
        save_vision_config(replace(load_vision_config(), enabled=on))
    except (OSError, VisionConfigError) as error:
        log.warning("face detection not switched: %r", error)
        return {"ok": False, "error": "the vision settings could not be changed"}
    return {"ok": True, "on": on}


async def point_head(left_degrees: float | None, up_degrees: float | None, roll_degrees: float = 0, seconds: float | None = None) -> dict | None:
    """Point the head and wait until it is there. None for left or up leaves that as it is. Returns robot-head's
    reply, or None on a robot without one."""
    message = {"look": [left_degrees, up_degrees, roll_degrees], "for_seconds": seconds}
    head = await asyncio.to_thread(send_voice_command, DEFAULT_HEAD_SOCKET, message, HEAD_SECS)
    if head and head["ok"]:
        await asyncio.sleep(head["seconds"])
    return head


# Seeing


async def see(caption: str, label: str, around: dict | None, head: dict | None) -> list[dict]:
    """What the camera sees, as the parts of a model input. Nothing if the camera does not answer.

    `head` is what `point_head` or `head_now` returned. The marks are drawn for a camera that looks straight
    ahead, so a picture taken any other way goes without them and says where the head points. With no
    robot-head, the head is taken to be straight.
    """
    clearances = forward_clearances(check_distances(around))
    caption += clearances_sentence(clearances)
    straight = head is None or (
        head["ok"] and all(abs(head[joint]) <= STRAIGHT_DEGREES for joint in ("left", "up", "roll"))
    )
    if not straight:
        caption += head_sentence(head)
    try:
        picture = await asyncio.to_thread(take_picture, clearances if straight else None)
    except (OSError, http.client.HTTPException) as error:
        log.warning("no picture from the camera: %r", error)
        return []
    save_model_frame(picture, label, caption)
    return [
        {"type": "input_text", "text": caption},
        {"type": "input_image", "image_url": f"data:image/jpeg;base64,{base64.b64encode(picture).decode()}"},
    ]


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


def clearances_sentence(clearances: dict) -> str:
    if all(clearance is None for clearance in clearances.values()):
        return ""
    parts = []
    for side, clearance in clearances.items():
        if clearance is None:
            parts.append(f"{side} unavailable")
        else:
            parts.append(f"{side} clear beyond range" if math.isinf(clearance) else f"{side} {clearance:.2f} meters")
    return f" Forward sensors: {', '.join(parts)}."


def head_sentence(head: dict) -> str:
    """Why a picture has no marks, and how to face what it shows."""
    if not head["ok"]:
        return f" Your head didn't do as asked ({head['error']}), so it may not point straight ahead. This picture has no marks."
    left, up, roll = head["left"], head["up"], head["roll"]
    turned = f"turned {abs(left)} degrees {'left' if left > 0 else 'right'}" if left else ""
    tilted = f"tilted {abs(up)} degrees {'up' if up > 0 else 'down'}" if up else ""
    rolled = f"rolled {abs(roll)} degrees toward your {'left' if roll > 0 else 'right'} shoulder" if roll else ""
    sentence = f" Your head is {' and '.join(filter(None, (turned, tilted, rolled)))}, so this picture has no marks."
    if abs(left) > STRAIGHT_DEGREES:
        sentence += f" To face the middle of it with your wheels, call turn with degrees={left}."
    return sentence


# The to-do list and the notes


def update_todos(conversation, request, todos: list[dict]) -> dict:
    """Keep the list for the whole conversation. Whoever's work ends next is told to carry on with it."""
    if request.heard_at <= conversation.wheels.stopped_at:
        return {"ok": False, "error": "stopped"}    # the stop dropped the list, and this would bring it back
    conversation.todos = [] if all(todo["status"] == "done" for todo in todos) else todos
    others_at_work = any(other is not request and not other.task.done() for other in conversation.requests)
    if conversation.todos and not conversation.wheels.working_for and not others_at_work:
        return {"ok": True, "note": "nothing else is under way, so the next task is yours to begin now"}
    return {"ok": True}


def read_notes() -> list[str]:
    """What the model wrote down in earlier conversations. The chain puts it in the instructions of every call."""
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
    """Where the head points now, as `point_head` replies, for a picture taken without moving it. None when
    robot-head doesn't say: on a robot without one, or after the gamepad has moved the head."""
    pose = head_pose(around) if around else {"available": False}
    if not pose["available"]:
        return None
    return {"ok": True, "left": pose["left_degrees"], "up": pose["up_degrees"], "roll": pose["roll_degrees"]}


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
