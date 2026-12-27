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
import time
import urllib.request

from lib.log import setup_logging
from robot_nav import nearest_place, places_on_map
from telemetry.paths import DEFAULT_CAMERA_PORT, DEFAULT_SUBSCRIBE_SOCKET
from telemetry.socket_client import read_telemetry_snapshot
from voice.camera_overlay import annotate_snapshot
from voice.doa import ALREADY_FACING_TOLERANCE_DEGREES, STABLE_CACHE_MAX_AGE_SECONDS, to_relative_degrees
from voice.model_frames import save_model_frame
from voice2.wheels import TRIP_NOTES, with_trip_note

log = setup_logging("robot-voice2")

CAMERA_URL = f"http://127.0.0.1:{DEFAULT_CAMERA_PORT}/snapshot.jpg"
CAMERA_SECS = 5.0
SCAN_STEP_DEGREES = 72.0    # the camera sees about 86 degrees across, so five views cover a full turn
AT_PLACE_METERS = 2.0       # closer than this to a saved place is being there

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
        "face_me",
        "Turn the robot to face whoever is speaking, based on the most recent direction "
        "the voice came from. Use this when the person asks the robot to look at them or face them.",
    ),
    tool(
        "express",
        "Express an emotion with a short body motion. The robot only has wheels, so every "
        "expression is a movement in place: 'wiggle' is a small playful left-right sway, "
        "'spin' is an excited full turn, and 'shake' is a quick back-and-forth like saying no. "
        "It does nothing while the robot is busy moving.",
        kind={"type": "string", "enum": ["wiggle", "spin", "shake"], "description": "Which expression to perform."},
    ),
    tool("look", "See what is in front of the robot right now, through its camera. " + PICTURE_MARKS),
    tool(
        "scan",
        "Look around by turning left a requested number of degrees, taking pictures on the way, then facing the "
        "starting direction again. Use this to survey more than what is directly ahead. " + PICTURE_MARKS,
        degrees={"type": "number", "description": "Degrees to sweep, up to 360. Pass 360 to look all the way around."},
    ),
    tool(
        "check_health",
        "Check the robot's own body: motor battery, Pi battery, motor rail, drive and safety state, and computer "
        "health. Use this for questions about how the robot is doing, its power, or whether its motors are ready.",
    ),
    tool(
        "check_surroundings",
        "Check what is around the robot right now: distance sensor readings and how many faces are in view. "
        "Use it to tell whether something is close or whether anyone is nearby.",
    ),
    tool(
        "where_am_i",
        "Where the robot is: the map it is on, whether it has localized, the nearest saved place and how far away "
        "it is, and the names of all places on this map. Does not move the robot.",
    ),
    tool(
        "inspect_speaker_direction",
        "Check the most recent direction the person's voice came from, relative to the robot, and whether that is "
        "fresh enough to act on. Does not move the robot.",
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
        "Drive to a saved place by name, planning around obstacles. Returns once the trip is accepted or refused, "
        "and you are told when it ends. A trip can be held, waiting for the lidar, the robot's position or the "
        "planner: it leaves by itself. An unknown place returns the places that exist. A new trip replaces the one "
        "under way. Follow the note in the result.",
        place={"type": "string", "description": "A saved place name, exactly as where_am_i or an earlier error listed it."},
    ),
    tool(
        "check_navigation",
        "How the trip is going right now: held (and what it waits for), navigating (with the distance remaining), "
        "arrived, cancelled or failed. Answers at once.",
    ),
    tool("cancel_navigation", "End the trip under way and stay here. Use it when the person no longer wants to go."),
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
        case "stop_moving":     # the wheels only: talking over the robot has already ended its speech
            wheels.halt(request.heard_at)
            return {"ok": True, "stopped": True}
        case "move" | "turn":
            return await drive(wheels, request, name, **arguments)
        case "navigate_to":
            result = await wheels.take(request, "navigate_to", **arguments)
            if result.get("accepted"):  # so a question asked on the way doesn't set off again
                conversation.record.append(f"[trip under way, for “{request.text}”]")
            return result
        case "check_navigation":
            return await check_navigation(wheels)
        case "cancel_navigation":
            return await wheels.cancel(request)
        case "face_me":
            return await face_me(wheels, request, speaker_direction(direction))
        case "express":
            return await wheels.express(request, **arguments)
        case "look":
            views = await see("Here is the current camera snapshot from the robot.", "look", await snapshot())
            return {"ok": True, "views": views} if views else {"ok": False, "error": "camera_unavailable"}
        case "scan":
            wheels.scanning_for = request
            try:
                return await scan(wheels, request, arguments["degrees"])
            finally:
                if wheels.scanning_for is request:
                    wheels.scanning_for = None
        case "check_health":
            return check_health(await snapshot())
        case "check_surroundings":
            return check_surroundings(await snapshot())
        case "where_am_i":
            return where_am_i(await snapshot())
        case "inspect_speaker_direction":
            return {"ok": True, **speaker_direction(direction)}
        case "create_place":
            return await wheels.ask_nav("create_place", **arguments)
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
    surroundings = check_surroundings(around)
    if surroundings["ok"]:
        result["surroundings"] = surroundings
    if hint := trouble_hint(result, parameters):
        result["hint"] = hint
    result["views"] = await see(caption_after(name, parameters, result), f"motion-{name}", around)
    return result


async def face_me(wheels, request, heard_from: dict) -> dict:
    degrees = heard_from["relative_degrees"]
    if degrees is None:
        return {"ok": False, "error": "speaker_direction_unavailable"}
    if not heard_from["fresh"]:
        return {"ok": False, "error": "speaker_direction_stale"}
    if abs(degrees) <= ALREADY_FACING_TOLERANCE_DEGREES:
        return {"ok": True, "result": "already_facing", "relative_degrees": degrees}
    return await drive(wheels, request, "face_me", relative_degrees=degrees)


async def scan(wheels, request, degrees: float) -> dict:
    """Turn left in coarse steps, taking a picture at each, then face the starting direction again."""
    if not degrees:
        return {"ok": False, "error": "invalid_degrees"}
    sweep = min(abs(degrees), 360.0)
    steps = max(1, round(sweep / SCAN_STEP_DEGREES))
    step = sweep / steps
    pictures = steps if sweep == 360.0 else steps + 1   # a full turn ends on the view it began with
    views = []
    for index in range(pictures):
        facing = round(index * step)
        if index:
            turn = await wheels.take(request, "turn", degrees=step)
            if not turn["ok"]:
                left_facing = round((index - 1) * step + turn.get("measured_degrees", 0))
                return {**turn, "pictures": index, "now_facing_degrees_left_of_start": left_facing, "views": views}
            label = (
                f"Scan picture {index + 1} of {pictures}: the view {facing} degrees to your left of start. "
                f"To face what you see here, call turn with degrees={facing if facing <= 180 else facing - 360} "
                "once the scan is over."
            )
        else:
            label = f"Scan picture 1 of {pictures}: the view straight ahead, where you started."
        view = await see(label, "scan", await snapshot())
        if not view:
            break
        views += view

    if facing:
        turn = await wheels.take(request, "turn", degrees=-facing if facing <= 180 else 360 - facing)
        if not turn["ok"]:
            return {**turn, "now_facing_degrees_left_of_start": facing + turn.get("measured_degrees", 0), "views": views}
    if not view:
        return {"ok": False, "error": "camera_unavailable", "views": views}
    return {"ok": True, "pictures": pictures, "facing": "your starting direction again", "views": views}


def caption_after(name: str, parameters: dict, result: dict) -> str:
    """What the camera view shows. Only a move that finished or was measured is said to have happened."""
    if not result["ok"] and "traveled_m" not in result and "measured_degrees" not in result:
        return "The camera view right now."
    if name == "move":
        meters = result.get("traveled_m", parameters["distance_meters"])
        moved = f"moving {abs(meters):.2f} meters {'forward' if meters >= 0 else 'backward'}"
    elif name == "turn":
        degrees = result.get("measured_degrees", parameters["degrees"])
        moved = f"turning {abs(degrees):.0f} degrees {'left' if degrees > 0 else 'right'}"
    else:
        moved = "facing the person"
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


# Seeing


async def see(caption: str, label: str, around: dict | None) -> list[dict]:
    """What the camera sees, as the parts of a model input. Nothing if the camera does not answer."""
    clearances = forward_clearances(check_surroundings(around))
    caption += clearances_sentence(clearances)
    try:
        picture = await asyncio.to_thread(marked_picture, clearances)
    except (OSError, http.client.HTTPException) as error:
        log.warning("no picture from the camera: %r", error)
        return []
    save_model_frame(picture, label, caption)
    return [
        {"type": "input_text", "text": caption},
        {"type": "input_image", "image_url": f"data:image/jpeg;base64,{base64.b64encode(picture).decode()}"},
    ]


def marked_picture(clearances: dict) -> bytes:
    return annotate_snapshot(camera_jpeg(), clearances)


def camera_jpeg() -> bytes:
    with urllib.request.urlopen(CAMERA_URL, timeout=CAMERA_SECS) as response:
        return response.read()


def forward_clearances(surroundings: dict) -> dict[str, float | None]:
    """How far each forward sensor sees, in meters. Infinite when nothing is in range, None when it is not reporting."""
    clearances = {"left": None, "center": None, "right": None}
    for reading in surroundings.get("sensors", {}).get("readings", []):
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


def check_surroundings(around: dict | None) -> dict:
    if around is None:
        return {"ok": False, "error": "telemetry_unavailable"}
    sensors = part(around, "sensors", "sensors", "status", "readings")
    if sensors["available"]:
        sensors["readings"] = [sensor_reading(reading) for reading in sensors["readings"] or []]
    faces = part(around, "vision", "vision", "status", "faces")
    if faces["available"]:
        faces["face_count"] = len(faces.pop("faces") or [])
    # Not "vision", as in telemetry: when that was disabled, the model thought its camera was off.
    return {"ok": True, "sensors": sensors, "face_detection": faces}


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
        "ok": True, "mode": nav["mode"], "map": nav["map"], "localized": nav["localized"] is True, "pose": pose,
        "places_on_map": places_on_map(places, nav["map"]), "at_place": None, "nearest_place": None,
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
