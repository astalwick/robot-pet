"""Voice3's tools: what the model may call, and what each call does and returns, against a fake robot."""

import asyncio
import base64
import json
import math
import os
import re
import sys
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(__file__))
sys.path.insert(0, os.path.join(ROOT, "src"))
sys.path.insert(0, os.path.join(ROOT, "tests"))

from drivers.respeaker import DoAReading
from robot_head import HEAD_MOVES
from voice.doa import DoATracker
from voice3 import tools

ANSWERED_BY_THE_CONVERSATION = ["say_nothing", "end_session"]
TOOLS = {tool["name"]: tool for tool in tools.TOOLS}

# Something to call each tool with, and nothing more than its schema asks for.
ARGUMENTS = {
    "end_session": {"say": "Goodbye!"},
    "search_web": {"say": "Let me check.", "query": "weather in Longueuil"},
    "move": {"say": "Off I go.", "when": "now", "distance_meters": 1.0},
    "turn": {"say": "Turning.", "when": "after", "degrees": 90},
    "drive": {"say": "Watch this.", "when": "now", "steps": [
        {"forward_meters_per_second": 0.2, "turn_degrees_per_second": 30, "seconds": 3}]},
    "navigate_to": {"say": "On my way.", "when": "now", "place": "kitchen", "x": None, "y": None, "heading_degrees": None},
    "create_place": {"name": "den"},
    "look": {},
    "show_pictures": {"picture_ids": [1]},
    "move_head": {"left_degrees": 30, "up_degrees": 10, "roll_degrees": -15, "seconds": 5},
    "move_eyes": {"left": 0.5, "up": -0.2},
    "set_expression": {"say": "", "name": "happy", "seconds": 20},
    "wait": {"seconds": 0},
    "set_timer": {"seconds": 300, "note": "tea is ready"},
    "cancel_timer": {"note": "tea is ready"},
    "add_note": {"note": "The dog is called Mia."},
    "remove_note": {"note": "The dog is called Mia."},
    "update_todos": {"changes": [{"id": None, "task": "go to the kitchen", "status": "pending", "finding": None}]},
}


def marked(picture, _clearances):
    return b"marked " + picture


class ToolCase(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        with open(os.path.join(ROOT, "data", "voice2-rehearsal", "telemetry.json")) as file:
            self.telemetry = json.load(file)
        self.face = []      # what the eyes and the head were sent, as (which, message)
        folder = self.enterContext(tempfile.TemporaryDirectory())
        self.notes_path = os.path.join(folder, "notes.txt")
        self.wheels = SimpleNamespace(
            take=mock.AsyncMock(return_value={"ok": True, "result": "completed"}),
            cancel=mock.AsyncMock(return_value={"ok": True, "result": "cancelled"}),
            ask_nav=mock.AsyncMock(return_value={"ok": True, "goal": None}),
        )
        self.conversation = SimpleNamespace(
            wheels=self.wheels, note=mock.Mock(), timers=[], todos=[], pictures={}, direction=DoATracker(), search=mock.AsyncMock(return_value="Five degrees."),
        )
        for name, fake in {
            "camera_jpeg": lambda: b"the view",
            "annotate_snapshot": marked,
            "save_model_frame": mock.Mock(),
            "read_telemetry_snapshot": lambda _socket: self.telemetry,
            "send_voice_command": self.ask_face,
            "publish_message": self.ask_face,
            "NOTES_PATH": self.notes_path,
        }.items():
            self.enterContext(mock.patch.object(tools, name, fake))

    def ask_face(self, socket_path, message, timeout=None):
        """The eyes and the head, in place of their sockets. The head points wherever it is told, at once."""
        self.face.append((os.path.basename(socket_path).removesuffix(".sock"), message))
        if "look" not in message:
            return {"ok": True}
        left, up, roll = message["look"]
        return {"ok": True, "left": left, "up": up, "roll": roll, "seconds": 0.0}

    async def call(self, name, **changes):
        return await tools.run(self.conversation, 50.0, name, {**ARGUMENTS.get(name, {}), **changes})


    async def call_and_see(self, name, **changes):
        """Call a tool that comes back with a picture, and return its result without the picture, and the caption."""
        result = await self.call(name, **changes)
        caption, _image = result.pop("views")
        return result, caption["text"]


class TableTest(ToolCase):
    async def test_every_tool_but_the_conversations_own_three_does_something(self):
        for name in TOOLS:
            if name not in ANSWERED_BY_THE_CONVERSATION:
                with self.subTest(name):
                    result = await self.call(name)
                    self.assertNotIn("unknown tool", result.get("error", ""))
        self.assertEqual(await self.call("fly"), {"ok": False, "error": "unknown tool fly"})

    def test_every_expression_the_model_may_ask_for_is_one_the_eyes_know(self):
        with open(os.path.join(ROOT, "docs", "eyes.md")) as file:
            documented = re.findall(r"^\| `([a-z]+)` ", file.read().partition("## Everything else")[0], re.MULTILINE)
        self.assertEqual(TOOLS["set_expression"]["parameters"]["properties"]["name"]["enum"], documented)
        self.assertLessEqual(set(HEAD_MOVES), set(documented))


class WheelToolTest(ToolCase):
    async def test_a_move_and_a_turn_go_to_the_wheels_and_come_back_with_a_picture(self):
        self.assertEqual(await self.call_and_see("move"), ({"ok": True, "result": "completed"}, "Picture ID# 1. Head straight ahead."))
        self.wheels.take.assert_awaited_with(50.0, "move", "now", distance_meters=1.0)
        self.assertEqual(await self.call_and_see("turn"), ({"ok": True, "result": "completed"}, "Picture ID# 2. Head straight ahead."))
        self.wheels.take.assert_awaited_with(50.0, "turn", "after", degrees=90)
        self.assertEqual(self.face, [])     # the head stays toward whoever is talking

    async def test_a_drive_sends_its_steps_and_says_whether_the_map_was_known(self):
        self.assertEqual(await self.call("drive"), {"ok": True, "result": "completed", "map_known": False})
        self.wheels.take.assert_awaited_with(50.0, "drive", "now", steps=ARGUMENTS["drive"]["steps"])
        self.telemetry["nav"]["localized"] = True
        self.assertTrue((await self.call("drive"))["map_known"])

    async def test_a_trip_goes_to_a_place_or_to_a_point_and_returns_how_it_ended(self):
        arrived = {"ok": True, "accepted": True, "goal": {"target": "kitchen", "state": "arrived"}}
        self.wheels.take.return_value = arrived
        self.assertEqual(await self.call("navigate_to"), arrived)
        self.wheels.take.assert_awaited_with(50.0, "navigate_to", "now", place="kitchen", x=None, y=None, yaw=None)
        await self.call("navigate_to", when="after", place=None, x=2.5, y=-1.0, heading_degrees=90)
        self.wheels.take.assert_awaited_with(50.0, "navigate_to", "after", place=None, x=2.5, y=-1.0, yaw=math.pi / 2)

    async def test_a_blocked_trip_names_the_sensor_and_its_distance(self):
        self.wheels.take.return_value = {"ok": True, "goal": {"state": "failed", "reason": "blocked"}, "note": tools.TRIP_NOTES["blocked"]}
        self.telemetry["drive_status"].update(roboclaw_ready=True, safety_reason="forward_left_obstacle")
        next(reading for reading in self.telemetry["sensors"]["readings"] if reading["name"] == "forward_left")["distance_mm"] = 180
        self.assertEqual((await self.call("navigate_to"))["note"], "Trip failed: blocked. Forward left sensor: 180 mm (forward movement blocked).")

    async def test_a_blocked_or_stalled_move_comes_with_what_usually_helps(self):
        for error, details, hint in (
            ("encoder_no_progress", {}, "Back up straight"),
            ("lidar_unavailable", {}, "lidar did not start scanning"),
            ("safety_blocked", {"blocked_by": "forward_left"}, "blocked on the left side"),
            ("safety_blocked", {"blocked_by": "cliff_right"}, "Back away from the edge"),
        ):
            with self.subTest(error=error, details=details):
                self.wheels.take.return_value = {"ok": False, "error": error, **details}
                result = await self.call("move")
                self.assertIn(hint, result["hint"])
                self.assertIn("views", result)      # what stopped it
        self.wheels.take.return_value = {"ok": False, "error": "encoder_no_progress"}
        self.assertIn("Drive forward straight", (await self.call("move", distance_meters=-0.5))["hint"])

    async def test_a_stopped_move_has_no_picture(self):
        self.wheels.take.return_value = {"ok": False, "error": "stopped"}
        self.assertNotIn("views", await self.call("move"))

    async def test_stop_moving_cancels_and_is_not_a_stop(self):
        self.assertEqual(await self.call("stop_moving"), {"ok": True, "result": "cancelled"})
        self.wheels.cancel.assert_awaited_once_with(50.0)

    async def test_check_navigation_says_what_a_trip_waits_for(self):
        self.assertEqual(await self.call("check_navigation"), {"ok": True, "goal": None, "note": "no navigation goal has been given"})
        self.wheels.ask_nav.return_value = {"ok": True, "goal": {"state": "held", "waiting_for": "lidar"}, "pose": None}
        self.assertIn("the lidar is starting up", (await self.call("check_navigation"))["note"])
        self.wheels.ask_nav.return_value = {"ok": False, "error": "no_reply"}
        self.assertEqual(await self.call("check_navigation"), {"ok": False, "error": "no_reply"})

    async def test_create_place_names_the_spot(self):
        await self.call("create_place")
        self.wheels.ask_nav.assert_awaited_once_with("create_place", name="den")


class SearchTest(ToolCase):
    async def test_a_search_returns_its_answer(self):
        self.assertEqual(await self.call("search_web"), {"ok": True, "answer": "Five degrees."})
        self.conversation.search.assert_awaited_once_with("weather in Longueuil")

    async def test_a_search_for_nothing_is_not_made(self):
        self.assertEqual(await self.call("search_web", query=" "), {"ok": False, "error": "nothing to search for"})
        self.conversation.search.assert_not_awaited()

    async def test_a_search_that_breaks_is_a_result_too(self):
        self.conversation.search.side_effect = ConnectionError("no route")
        with self.assertLogs(tools.log, "WARNING"):
            self.assertEqual(await self.call("search_web"), {"ok": False, "error": "the search failed"})


class TimerNoteAndTodoTest(ToolCase):
    async def test_a_timer_is_kept_until_it_is_cancelled(self):
        timers = self.conversation.timers       # the voice service's own list, so it is changed in place
        with mock.patch("voice3.tools.time.time", return_value=1000.0):
            self.assertEqual(await self.call("set_timer"), {"ok": True})
        self.assertEqual(timers, [{"note": "tea is ready", "rings_at": 1300.0}])
        self.assertEqual(await self.call("cancel_timer"), {"ok": True})
        self.assertEqual(timers, [])
        self.assertEqual(await self.call("cancel_timer"), {"ok": False, "error": "no timer has that note"})

    async def test_notes_are_kept_a_line_each_and_taken_out_word_for_word(self):
        self.assertEqual(tools.read_notes(), [])
        self.assertEqual(await self.call("add_note", note="Arlen's keys live\non the hook by the door."), {"ok": True})
        self.assertEqual(await self.call("add_note"), {"ok": True})
        self.assertEqual(tools.read_notes(), ["Arlen's keys live on the hook by the door.", "The dog is called Mia."])
        self.assertEqual(await self.call("remove_note"), {"ok": True})
        self.assertEqual(Path(self.notes_path).read_text(), "Arlen's keys live on the hook by the door.\n")
        self.assertEqual(await self.call("remove_note"), {
            "ok": False, "error": "there is no such note", "notes": ["Arlen's keys live on the hook by the door."]})

    async def change_todos(self, *changes):
        """Each change is an id, a task, a status and a finding."""
        return await self.call("update_todos", changes=[
            dict(zip(("id", "task", "status", "finding"), change)) for change in changes])

    async def test_the_to_do_list_is_changed_a_task_at_a_time_until_everything_on_it_is_done(self):
        todos = self.conversation.todos     # the voice service's own list, so it is changed in place
        result = await self.change_todos((None, "look in the kitchen", "in_progress", None), (None, "report", None, None))
        self.assertEqual(result, {"ok": True, "added_as_number": [1, 2]})
        await self.change_todos((1, None, None, "A red ball."))
        await self.change_todos((1, None, "done", "A blue box."))
        kitchen = {"id": 1, "task": "look in the kitchen", "status": "done", "findings": ["A red ball.", "A blue box."]}
        self.assertEqual(todos, [kitchen, {"id": 2, "task": "report", "status": "pending", "findings": []}])

        result = await self.change_todos((2, "report to Sam", "done", None))
        report = {"id": 2, "task": "report to Sam", "status": "done", "findings": []}
        self.assertEqual((result["ok"], result["list"]), (True, [kitchen, report]))     # seen once more, then gone
        self.assertEqual(todos, [])

    async def test_a_removed_task_is_gone_and_the_others_keep_their_numbers(self):
        await self.change_todos((None, "kitchen", None, None), (None, "office", None, None))
        self.assertEqual(await self.change_todos((1, None, "removed", None)), {"ok": True})
        self.assertEqual([(todo["id"], todo["task"]) for todo in self.conversation.todos], [(2, "office")])

    async def test_a_wrong_change_to_the_to_do_list_changes_nothing(self):
        await self.change_todos((None, "kitchen", None, None))
        for wrong in ((7, None, "done", None), (None, None, "pending", None)):
            with self.subTest(wrong):
                self.assertFalse((await self.change_todos((1, None, "done", None), wrong))["ok"])
                self.assertEqual(self.conversation.todos, [{"id": 1, "task": "kitchen", "status": "pending", "findings": []}])

    async def test_full_notes_take_no_more_until_one_is_removed(self):
        long = "The sofa is blue. " * 60
        self.assertEqual(await self.call("add_note", note=long), {"ok": True})
        full = await self.call("add_note", note="The rug is red. " * 60)
        self.assertEqual((full["ok"], full["error"][:20]), (False, "your notes are full:"))
        self.assertEqual(tools.read_notes(), [long.strip()])
        await self.call("remove_note", note=long)
        self.assertEqual(await self.call("add_note", note="The rug is red. " * 59), {"ok": True})

    async def test_a_note_that_could_not_be_saved_is_an_error(self):
        nowhere = os.path.join(self.notes_path, "nowhere", "notes.txt")
        with mock.patch.object(tools, "NOTES_PATH", nowhere), self.assertLogs(tools.log, "WARNING"):
            self.assertEqual(await self.call("add_note"), {"ok": False, "error": "the notes could not be saved"})


class LookTest(ToolCase):
    async def look(self):
        """Look, and return the result, the caption and the picture."""
        result = await self.call("look")
        caption, image = result["views"]
        self.assertEqual((caption["type"], image["type"]), ("input_text", "input_image"))
        kind, _, picture = image["image_url"].partition(",")
        self.assertEqual(kind, "data:image/jpeg;base64")
        return result, caption["text"], base64.b64decode(picture)

    def head_points(self, pointing):
        self.telemetry["sources"]["head"] = {"stale": False}
        self.telemetry["head"] = {"pointing": pointing}

    async def test_a_look_returns_the_picture_and_moves_nothing(self):
        result, caption, picture = await self.look()    # this telemetry has no head in it
        self.assertEqual((result["ok"], result["head"]), (True, {"available": False}))
        self.assertEqual(caption, "Picture ID# 1. Head straight ahead.")
        self.assertEqual(picture, b"marked the view")
        self.assertEqual(self.face, [])

    async def test_a_picture_with_the_head_turned_has_no_marks_and_says_where_it_points(self):
        self.head_points([-25, 12, 40])
        result, caption, picture = await self.look()
        self.assertEqual(result["head"], {"available": True, "left_degrees": 25, "up_degrees": 40, "roll_degrees": 12})
        self.assertEqual(
            caption, "Picture ID# 1. Head turned 25 degrees left, tilted 40 degrees up, rolled 12 degrees toward your left shoulder.")
        self.assertEqual(picture, b"the view")

    async def test_a_head_as_good_as_straight_or_moved_by_the_gamepad_gets_the_marks(self):
        for pointing in ([-3, 0, -2], None):
            self.head_points(pointing)
            _result, caption, picture = await self.look()
            self.assertTrue(caption.endswith(" Head straight ahead."), caption)
            self.assertEqual(picture, b"marked the view")

    async def test_a_picture_says_where_on_the_map_it_was_taken_once_that_is_known(self):
        self.telemetry["nav"]["pose"] = {"x": -1.9, "y": 1.7, "yaw": math.pi / 2}
        _result, caption, _picture = await self.look()      # it has a position, but does not trust it yet
        self.assertEqual(caption, "Picture ID# 1. Head straight ahead.")
        self.telemetry["nav"].update(localized=True, state="ok")
        _result, caption, _picture = await self.look()
        self.assertEqual(caption, "Picture ID# 2. Head straight ahead. Taken near kitchen, at x -1.9, y 1.7, "
                                  "heading_degrees 90 on the map groundfloor.")
        self.telemetry["nav"]["pose"]["y"] = -4.0
        _result, caption, _picture = await self.look()
        self.assertTrue(caption.endswith(" Taken at x -1.9, y -4.0, heading_degrees 90 on the map groundfloor."), caption)

    async def test_pictures_are_shown_again_by_id(self):
        taken = [(await self.call("look"))["views"] for _ in range(3)]
        result = await self.call("show_pictures", picture_ids=[3, 1, 9])
        self.assertEqual(result, {"ok": True, "shown": [3, 1], "no_such_picture": [9], "views": taken[2] + taken[0]})
        self.assertEqual(await self.call("show_pictures", picture_ids=[9]), {
            "ok": False, "shown": [], "no_such_picture": [9], "views": []})

    async def test_a_look_says_where_each_face_is(self):
        self.telemetry["vision"] = {"status": "detecting", "image_width": 640, "image_height": 480, "faces": [
            {"x": 0.4, "y": 0.4, "width": 0.2, "height": 0.2},      # in the middle
            {"x": 0.0, "y": 0.0, "width": 0.1, "height": 0.1},      # top left
        ]}
        result, _caption, _picture = await self.look()
        self.assertEqual(result["face_detection"], {"available": True, "status": "detecting", "faces": [
            {"left_degrees": 0, "up_degrees": 0, "width": 0.2},
            {"left_degrees": 40, "up_degrees": 32, "width": 0.1},
        ]})

    async def test_without_telemetry_there_is_still_a_picture_and_without_a_camera_an_error(self):
        self.telemetry = None
        result, _caption, picture = await self.look()
        self.assertEqual((set(result), picture), ({"ok", "views"}, b"marked the view"))
        with mock.patch.object(tools, "camera_jpeg", side_effect=OSError("refused")), self.assertLogs(tools.log, "WARNING"):
            self.assertEqual(await self.call("look"), {"ok": False, "error": "camera_unavailable"})


class FaceTest(ToolCase):
    async def test_an_expression_goes_to_the_eyes_and_the_head(self):
        self.assertEqual(await self.call("set_expression"), {"ok": True})
        happy = {"cmd": "happy", "for_seconds": 20}     # both go back to neutral by themselves
        self.assertEqual(self.face, [("eyes", happy), ("head", happy)])

    async def test_an_expression_can_leave_the_head_alone(self):
        await tools.set_expression("happy", 8, head=False)
        self.assertEqual(self.face, [("eyes", {"cmd": "happy", "for_seconds": 8})])

    async def test_the_eyes_move_by_themselves(self):
        self.assertEqual(await self.call("move_eyes"), {"ok": True})
        self.assertEqual(self.face, [("eyes", {"cmd": "look 0.5 0.2"})])     # the eyes count down as plus

    async def test_eyes_that_did_not_take_an_expression_are_an_error(self):
        for reply, error in ((None, "the eyes aren't answering"), ({"ok": False, "error": "eyes not connected"}, "eyes not connected")):
            with self.subTest(error), mock.patch.object(tools, "send_voice_command", return_value=reply):
                self.assertEqual(await self.call("set_expression"), {"ok": False, "error": error})

    async def test_move_head_turns_tilts_and_rolls_it(self):
        result, _caption = await self.call_and_see("move_head")
        self.assertEqual(result, {"ok": True, "left": 30, "up": 10, "roll": -15, "seconds": 0.0})
        self.assertEqual(self.face, [("head", {"look": [30, 10, -15], "for_seconds": 5})])
        with mock.patch.object(tools, "send_voice_command", return_value=None):
            self.assertEqual(await self.call("move_head"), {"ok": False, "error": "head_unavailable"})

    async def test_a_head_asked_to_turn_past_its_limit_says_to_turn_the_body(self):
        result, _caption = await self.call_and_see("move_head", left_degrees=-160)
        self.assertEqual(result["note"], "Your head stopped at 120 degrees, its limit. To face further around, turn your body.")

    async def test_a_wait_lasts_its_seconds_up_to_a_limit(self):
        with mock.patch.object(asyncio, "sleep", mock.AsyncMock()) as slept:
            for seconds in (5, 600):
                self.assertEqual(await self.call("wait", seconds=seconds), {"ok": True})
        self.assertEqual([call.args for call in slept.await_args_list], [(5,), (60.0,)])


class TelemetryTest(ToolCase):
    async def test_where_am_i_gives_the_places_and_the_position_once_it_is_known(self):
        result = await self.call("where_am_i")
        self.assertEqual((result["map"], result["localized"], result["position"]), ("groundfloor", False, None))
        self.assertEqual(result["note"], "not localized yet on this map")
        self.assertEqual(result["places_on_map"], [
            {"name": "kitchen", "x": -1.93, "y": 2.71}, {"name": "living room", "x": 1.3, "y": -0.3}])

        self.telemetry["nav"].update(localized=True, state="ok", pose={"x": -1.9, "y": 1.7, "yaw": math.pi / 2})
        result = await self.call("where_am_i")
        self.assertEqual(result["position"], {"x": -1.9, "y": 1.7, "heading_degrees": 90})
        self.assertEqual((result["at_place"], result["nearest_place"]), ("kitchen", {"name": "kitchen", "distance_m": 1.0}))

    async def test_check_health_gives_the_batteries_even_when_the_last_reading_is_old(self):
        result = await self.call("check_health")
        self.assertEqual((result["battery"]["available"], result["battery"]["stale"]), (True, True))
        self.assertEqual((result["pi_battery"]["percent"], result["motor_rail"]["state"]), (48, "low_battery_cutoff"))

    async def test_check_distances_gives_the_sensors_and_the_lidar_by_direction_while_it_scans(self):
        result = await self.call("check_distances")
        self.assertEqual(result["sensors"]["readings"][:2], [
            {"name": "cliff_left", "role": "cliff", "status": "floor_normal"},
            {"name": "forward_left", "role": "forward", "clearance_m": 0.42, "stops_below_m": 0.25, "tripped": False},
        ])
        self.assertEqual(result["lidar"], {"available": True, "status": "off"})

        self.telemetry["lidar"] = {"status": "ok", "nearest_meters": [0.8, 1.5, None] + [2.0] * 9}
        nearest = (await self.call("check_distances"))["lidar"]["nearest"]
        self.assertEqual(nearest[:3], [
            {"left_degrees": 0, "meters": 0.8}, {"left_degrees": 30, "meters": 1.5}, {"left_degrees": 60, "meters": None}])
        self.assertEqual([each["left_degrees"] for each in nearest[5:8]], [150, -180, -150])

    async def test_without_telemetry_the_model_is_told_so(self):
        self.telemetry = None
        for name, error in (("check_health", "telemetry_unavailable"), ("check_distances", "telemetry_unavailable"), ("where_am_i", "nav_unavailable")):
            self.assertEqual(await self.call(name), {"ok": False, "error": error})


class RightNowTest(ToolCase):
    def setUp(self):
        super().setUp()
        self.telemetry["nav"].update(localized=True, state="tracking", pose={"x": -2.07, "y": 3.05, "yaw": math.radians(135)}, goal=None)
        self.telemetry["motor_rail"]["state"] = "off"

    def state(self):
        return tools.right_now(self.telemetry).splitlines()

    def drive(self, **drive_status):
        self.telemetry["drive_status"].update(roboclaw_ready=True, safety_reason=None, **drive_status)

    def test_parked_with_the_motors_and_the_lidar_off_is_no_fault(self):
        self.telemetry["nav"].update(localized=False, state="stale")
        self.assertEqual(self.state(), ["Last known position: x -2.07, y 3.05, heading 135."])

    def test_a_trip_and_being_lost(self):
        goal = {"target": "living room", "x": 1.3, "y": -0.3, "state": "navigating", "remaining_m": 5.48}
        self.telemetry["nav"]["goal"] = goal
        self.assertEqual(self.state()[0], "Trip to living room: navigating, 5.48 m to go.")
        self.telemetry["nav"].update(state="searching", localized=False)
        self.telemetry["nav"]["goal"] = {**goal, "target": None, "state": "held", "remaining_m": None, "waiting_for": "position"}
        self.assertEqual(self.state(), [
            "Trip to x 1.30, y -0.30: waiting to know the position on the map.", "Position unknown: searching."])

    def test_what_is_in_the_way_is_told_with_its_distance(self):
        self.drive()
        self.telemetry["drive_status"].update(
            safety_reason="forward_center_obstacle", safety_reverse_reason="lidar_rear_obstacle", clearances_mm={"lidar_rear": 120})
        next(reading for reading in self.telemetry["sensors"]["readings"] if reading["name"] == "forward_center")["distance_mm"] = 26
        self.assertEqual(self.state()[1:], [
            "Forward center sensor: 26 mm (forward movement blocked).", "Lidar, behind: 120 mm (backward movement blocked)."])

    def test_a_block_that_cleared_is_told_for_ten_seconds(self):
        self.drive(last_block={"reason": "barrier_ahead", "age_seconds": 1.2}, clearances_mm={"barrier_ahead": 400})
        self.assertEqual(self.state()[1:], ["No-go line ahead: 400 mm (forward movement was blocked until 1 s ago)."])
        self.telemetry["drive_status"]["last_block"]["age_seconds"] = 10.1
        self.assertEqual(self.state()[1:], [])

    def test_a_block_from_before_the_motors_went_off_is_not_told(self):
        self.telemetry["drive_status"].update(roboclaw_ready=False, safety_reason="forward_center_obstacle")
        self.assertEqual(self.state()[1:], [])

    def test_faults_and_low_batteries(self):
        self.telemetry["sensors"]["readings"][0]["ok"] = False
        self.telemetry["lidar"]["status"] = "unplugged"
        self.telemetry["pi_battery"].update(status="low", percent=9)
        self.telemetry["motor_battery"].update(status="low", percent_estimate=12, stale=False)
        self.assertEqual(self.state()[1:], [
            "Left cliff sensor: not working.", "Lidar: not working (unplugged).",
            "Pi battery: low, 9 percent.", "Motor battery: low, 12 percent."])
        self.telemetry["motor_battery"]["stale"] = True
        self.assertNotIn("Motor battery: low, 12 percent.", self.state())


class SpeakerDirectionTest(ToolCase):
    def heard_from(self, raw_degrees, ago=0.0):
        """The person's voice came from here for long enough to be sure of."""
        now = time.monotonic() - ago
        for moment in (now - 0.2, now - 0.1, now):
            self.conversation.direction.update(DoAReading(raw_degrees, True, True), moment, False)

    async def test_where_a_voice_came_from_is_a_number_turn_can_take(self):
        self.assertEqual(await self.call("inspect_speaker_direction"),
                         {"ok": True, "relative_degrees": None, "age_seconds": None, "fresh": False})
        self.heard_from(180, ago=60)
        self.assertFalse((await self.call("inspect_speaker_direction"))["fresh"])
        self.heard_from(180)
        heard = await self.call("inspect_speaker_direction")
        self.assertEqual((heard["relative_degrees"], heard["fresh"]), (-90, True))     # to the right, as turn counts it


if __name__ == "__main__":
    unittest.main()
