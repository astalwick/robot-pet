"""Voice2's tools: the real tools, wheels, chain and conversation, against a fake model and a fake robot."""

import asyncio
import base64
import json
import os
import re
import sys
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(__file__))
sys.path.insert(0, os.path.join(ROOT, "src"))
sys.path.insert(0, os.path.join(ROOT, "tests"))

from drivers.respeaker import DoAReading
from test_voice2_providers import ChainCase
from robot_head import HEAD_MOVES
from voice2 import chain, tools, wheels
from voice2.conversation import MORE_TO_DO
from voice2_sim import called, said, searched


def marked(picture, _clearances):
    return b"marked " + picture

MOVE = called("move", '{"distance_meters": 1.0}')
TURN = called("turn", '{"degrees": 90}')
GO_TO_KITCHEN = called("navigate_to", '{"place": "kitchen"}')
LOOK = called("look", '{"left_degrees": 0, "up_degrees": 0}')


class ToolCase(ChainCase):
    def result(self, call):
        """The tool result one model call was given."""
        return next(json.loads(item["output"]) for item in call["input"] if item.get("type") == "function_call_output")

    def pictures(self, call):
        """The pictures one model call was given, as (caption, what the camera saw)."""
        parts = [part for item in call["input"] if isinstance(item.get("content"), list) for part in item["content"]]
        captions = [part["text"] for part in parts if part["type"] == "input_text"]
        images = [part["image_url"] for part in parts if part["type"] == "input_image"]
        return list(zip(captions, images, strict=True))

    async def ask(self, text, *scripts):
        """Say something the model answers with these scripts, and return the request once it is over."""
        self.answer(text, *scripts)
        self.hear("commit", text)
        await self.until(lambda: self.conversation.requests and self.conversation.requests[-1].text == text)
        request = self.conversation.requests[-1]
        await self.until(lambda: request.task.done())
        return request


class StepLimitTest(ToolCase):
    max_steps = 2

    async def test_a_request_out_of_steps_says_how_far_it_got_and_can_do_nothing_more(self):
        await self.ask("Look around", called("check_health"), called("check_health"), said("I got halfway."))
        await self.until(lambda: self.audio.heard == ["I got halfway."])
        self.assertEqual([call["tool_choice"] for call in self.model.calls], ["auto", "auto", "none"])
        self.assertEqual(self.model.calls[-1]["input"][-1], {"role": "system", "content": chain.OUT_OF_STEPS})

    async def test_an_arrival_does_not_give_it_more_steps(self):
        await self.ask("Go to the kitchen", called("check_health"), GO_TO_KITCHEN, said("On my way."), said("I'm here."))
        self.robot.goal = {**self.robot.goal, "state": "arrived"}
        await self.until(lambda: self.audio.heard == ["On my way.", "I'm here."])
        self.assertEqual([call["tool_choice"] for call in self.model.calls], ["auto", "auto", "none", "none"])

    async def test_the_next_request_has_steps_of_its_own(self):
        await self.ask("Look around", called("check_health"), called("check_health"), said("I got halfway."))
        await self.ask("battery", called("check_health"), said("Eighty percent."))
        self.assertEqual([call["tool_choice"] for call in self.model.calls[-2:]], ["auto", "auto"])


class JobTest(ToolCase):
    async def test_a_job_opens_with_a_few_words_and_then_thinks_before_each_step(self):
        await self.ask("Find the ball", called("start_job", '{"say": "I will go and look."}'), LOOK, LOOK,
                       said("It's under the table."))
        await self.until(lambda: self.audio.heard == ["I will go and look.", "It's under the table."])
        self.assertEqual([call["reasoning"]["effort"] for call in self.model.calls], ["none", "low", "low", "low"])

    async def test_the_opening_words_are_heard_while_the_model_thinks(self):
        hold = asyncio.Event()
        self.answer("Find the ball", called("start_job", '{"say": "I will go and look."}'), [hold] + said("It's here."))
        self.hear("commit", "Find the ball.")
        await self.until(lambda: self.audio.heard == ["I will go and look."])
        hold.set()
        await self.until(lambda: self.audio.heard == ["I will go and look.", "It's here."])

    async def test_other_requests_do_not_think(self):
        await self.ask("Find the ball", called("start_job", '{"say": "I will go and look."}'), said("It's here."))
        await self.ask("battery", called("check_health"), said("Eighty percent."))
        self.assertEqual([call["reasoning"]["effort"] for call in self.model.calls[-2:]], ["none", "none"])


class TimeLimitTest(ToolCase):
    max_minutes = 0.001

    async def test_a_request_out_of_time_says_how_far_it_got_and_can_do_nothing_more(self):
        self.answer("Move forward", MOVE, said("I moved, and that's all I had time for."))
        self.hear("commit", "Move forward.")
        await self.until(lambda: self.robot.moves)
        await asyncio.sleep(0.07)
        await self.robot.end_move(traveled_m=1.0)
        await self.until(lambda: self.audio.heard)
        self.assertEqual([call["tool_choice"] for call in self.model.calls], ["auto", "none"])


class HeldMoveTest(ToolCase):
    async def test_a_battery_question_is_answered_while_a_move_is_held(self):
        self.answer("Move forward", MOVE, said("I've moved."))
        self.answer("battery", called("check_health"), said("Eighty percent."))
        self.hear("commit", "Move forward and tell me when you're done.")
        await self.until(lambda: self.robot.moves)
        self.hear("commit", "What's your battery at?")
        await self.until(lambda: self.audio.heard == ["Eighty percent."])
        self.assertFalse(self.robot.move_end.done())
        self.assertEqual(self.result(self.model.calls[-1])["battery"]["percent_estimate"], 80)

        await self.robot.end_move(traveled_m=1.0)
        await self.until(lambda: self.audio.heard == ["Eighty percent.", "I've moved."])
        await self.a_moment()
        self.assertEqual(self.robot.names(), ["cancel", "nav_cancel", "move"])
        self.assertEqual(self.audio.heard, ["Eighty percent.", "I've moved."])

    async def test_a_quick_move_may_end_in_silence_and_a_stall_goes_back_to_the_model(self):
        self.answer("Back up a bit", MOVE, [])
        self.hear("commit", "Back up a bit.")
        await self.robot.end_move(traveled_m=0.2)
        await self.until(lambda: len(self.model.calls) == 2 and self.conversation.requests[0].task.done())
        self.assertEqual(self.result(self.model.calls[1])["traveled_m"], 0.2)

        self.answer("Now go forward", MOVE, said("I'm stuck on something."))
        self.hear("commit", "Now go forward.")
        await self.until(lambda: len(self.robot.moves) == 2)
        self.robot.move_end.set_result({"ok": False, "error": "encoder_no_progress", "traveled_m": 0.1})
        await self.until(lambda: self.audio.heard)
        self.assertEqual(self.audio.heard, ["I'm stuck on something."])
        self.assertIn("Back up straight", self.result(self.model.calls[-1])["hint"])
        self.assertEqual(self.pictures(self.model.calls[-1])[0][0],
                         "Camera view after moving 0.10 meters forward (stalled). "
                         "Forward sensors: left unavailable, center 0.90 meters, right unavailable.")

    async def test_a_move_refused_because_the_lidar_never_scanned_tells_the_model_why(self):
        self.answer("Go forward", MOVE, said("My lidar isn't working."))
        self.hear("commit", "Go forward.")
        await self.until(lambda: self.robot.moves)
        self.robot.move_end.set_result({"ok": False, "error": "lidar_unavailable"})
        await self.until(lambda: self.audio.heard)
        self.assertIn("lidar did not start scanning", self.result(self.model.calls[-1])["hint"])

    async def test_turn_and_tell_me_what_you_see_answers_from_the_view_after_the_turn(self):
        self.robot.camera.clear()
        self.answer("Turn left", TURN, said("A red chair."))
        self.answer("time", said("Ten past four."))
        self.hear("commit", "Turn left and tell me what you see.")
        await self.until(lambda: self.robot.moves)
        self.hear("commit", "What time is it?")
        await self.until(lambda: self.audio.heard == ["Ten past four."])   # while the turn is held
        await self.robot.end_move(measured_degrees=88.0)
        self.hear("commit", "And what time is it now?")
        await self.until(lambda: self.audio.heard == ["Ten past four."] * 2)    # and while the camera is
        self.robot.camera.set()
        await self.until(lambda: self.audio.heard[-1] == "A red chair.")
        [(caption, _image)] = self.pictures(self.model.calls[-1])
        self.assertIn("Camera view after turning 88 degrees left.", caption)
        self.assertEqual(self.robot.names(), ["cancel", "nav_cancel", "turn"])

    async def test_a_dance_never_ends_a_move(self):
        self.answer("Move forward", MOVE, [])
        self.hear("commit", "Move forward.")
        await self.until(lambda: self.robot.moves)
        await self.ask("Are you happy?", called("dance", '{"kind": "wiggle"}'), said("Very."))
        self.assertIn("busy", self.result(self.model.calls[-1])["error"])
        self.assertFalse(self.robot.move_end.done())
        await self.robot.end_move()
        await self.until(lambda: not self.wheels.working_for)
        self.answer("How about now", called("dance", '{"kind": "wiggle"}'), [])
        self.hear("commit", "How about now?")
        await self.until(lambda: len(self.robot.moves) == 2)
        self.assertEqual(self.robot.moves[1]["kind"], "wiggle")

    async def test_a_dance_never_ends_a_trip_someone_else_started_or_a_scan(self):
        self.robot.goal = {"target": "office", "state": "navigating", "remaining_m": 2.0}     # from the dashboard
        await self.ask("Are you happy?", called("dance", '{"kind": "wiggle"}'), said("Very."))
        self.assertIn("busy", self.result(self.model.calls[-1])["error"])
        self.robot.goal = None
        self.wheels.scanning_for = self.conversation.requests[0]    # a scan, between two of its turns
        await self.ask("Are you sure?", called("dance", '{"kind": "wiggle"}'), said("Quite."))
        self.assertIn("busy", self.result(self.model.calls[-1])["error"])
        self.wheels.scanning_for = None
        with mock.patch.object(self.wheels, "ask_nav", mock.AsyncMock(return_value={"ok": False, "error": "no_reply"})):
            await self.ask("Really?", called("dance", '{"kind": "wiggle"}'), said("Yes."))
        self.assertIn("can't tell", self.result(self.model.calls[-1])["error"])
        self.assertEqual(self.robot.names(), [])

    async def test_a_refused_move_is_not_said_to_have_happened(self):
        self.answer("Go forward", MOVE, said("I can't move just now."))
        self.hear("commit", "Go forward.")
        await self.until(lambda: self.robot.moves)
        self.robot.move_end.set_result({"ok": False, "error": "busy"})
        await self.until(lambda: self.audio.heard)
        self.assertTrue(self.pictures(self.model.calls[-1])[0][0].startswith("The camera view right now."))

    async def test_a_cancel_the_motion_service_did_not_answer_is_not_reported_as_done(self):
        with mock.patch.object(self.wheels, "ask_motion", mock.AsyncMock(return_value={"ok": False, "error": "no_reply"})):
            await self.ask("Never mind.", called("cancel_navigation"), said("I couldn't reach my wheels."))
        self.assertEqual(self.result(self.model.calls[-1]), {"ok": False, "error": "no_reply"})


class StopWhileWorkingTest(ToolCase):
    """After a stop, nothing asked before it can move the wheels, wherever it was held. A fresh command works once."""

    async def a_fresh_command_works_once(self):
        await self.a_moment()
        before = len(self.robot.moves)
        self.answer("Go ahead then", MOVE, said("Done."))
        self.hear("commit", "Go ahead then.")
        await self.until(lambda: len(self.robot.moves) == before + 1)
        await self.robot.end_move()
        await self.until(lambda: self.audio.heard[-1:] == ["Done."])
        self.assertEqual(len(self.robot.moves), before + 1)

    async def test_a_stop_reaches_both_receivers_while_a_move_and_either_reply_is_held(self):
        for held in ("stop", "nav_stop"):
            with self.subTest(held):
                sent_before = len(self.robot.sent)
                self.robot.held = {held: asyncio.Event()}
                self.audio.finish.clear()
                self.answer("Move forward", said("Off I go.") + MOVE, [])
                self.hear("commit", "Move forward.")
                await self.until(lambda: self.audio.in_air == "Off I go." and self.wheels.working_for)
                self.hear("partial", "Stop")
                await self.until(lambda: {"stop", "nav_stop"} <= set(self.robot.names()[-2:]))
                self.assertIsNone(self.audio.in_air)
                self.robot.held[held].set()
                self.audio.finish.set()
                self.hear("commit", "Stop.")
                await self.a_fresh_command_works_once()
                stops = [message for message in self.robot.sent[sent_before:] if "stop" in json.dumps(message)]
                self.assertTrue(all("heard_at" in message for message in stops))

    async def test_a_move_the_model_was_still_deciding_on(self):
        hold = asyncio.Event()
        self.answer("Move forward", [hold] + MOVE, [])
        self.hear("commit", "Move forward.")
        await self.until(lambda: self.model.calls)
        self.hear("commit", "Stop.")
        await self.until(lambda: len(self.robot.sent) == 2)
        hold.set()
        await self.until(lambda: self.conversation.requests[0].task.done())
        self.assertEqual(self.result(self.model.calls[1]), {"ok": False, "error": "stopped"})
        self.assertEqual(self.robot.moves, [])
        await self.a_fresh_command_works_once()

    async def test_a_scan_held_at_a_turn(self):
        self.answer("Look around", called("scan", '{"degrees": 360}'), [])
        self.hear("commit", "Look around.")
        await self.until(lambda: self.robot.moves)
        self.hear("commit", "Stop.")
        await self.until(lambda: self.conversation.requests[0].task.done())
        self.assertEqual(len(self.robot.moves), 1)      # and no turn back either
        self.assertEqual(self.result(self.model.calls[1])["error"], "stopped")
        await self.a_fresh_command_works_once()

    async def test_a_scan_held_at_the_camera(self):
        self.robot.camera.clear()
        self.answer("Look around", called("scan", '{"degrees": 360}'), [])
        self.hear("commit", "Look around.")
        await self.until(lambda: self.model.calls)
        self.hear("commit", "Stop.")
        await self.until(lambda: len(self.robot.sent) == 2)
        self.robot.camera.set()
        await self.until(lambda: self.conversation.requests[0].task.done())
        self.assertEqual(self.robot.moves, [])
        await self.a_fresh_command_works_once()


class ScanTest(ToolCase):
    async def scan(self, degrees, turns):
        self.answer("Look around", called("scan", json.dumps({"degrees": degrees})), said("Nothing much."))
        self.hear("commit", "Look around.")
        for _ in range(turns):
            await self.robot.end_move(measured_degrees=90)
            await asyncio.sleep(0.02)
        await self.until(lambda: self.audio.heard)
        return [move["degrees"] for move in self.robot.moves], self.pictures(self.model.calls[1])

    async def test_a_full_turn_sees_five_views_and_ends_where_it_began(self):
        turned, pictures = await self.scan(360, turns=5)
        self.assertEqual(turned, [72, 72, 72, 72, 72])
        self.assertIn("1 of 5: the view straight ahead", pictures[0][0])
        self.assertIn("288 degrees to your left of start", pictures[4][0])
        self.assertIn("degrees=-72 ", pictures[4][0])
        self.assertEqual(len({image for _caption, image in pictures}), 5)   # each taken after its own turn
        self.assertEqual(self.robot.face, [("head", {"look": [0, 0]})])     # straightened once, before the first view

    async def test_part_of_a_turn_comes_back_the_way_it_went(self):
        turned, pictures = await self.scan(180, turns=3)
        self.assertEqual(turned, [90, 90, -180])
        self.assertEqual(len(pictures), 3)

    async def test_a_turn_that_fails_says_which_way_the_robot_was_left_facing(self):
        self.answer("Look around", called("scan", '{"degrees": 360}'), said("I got stuck."))
        self.hear("commit", "Look around.")
        await self.robot.end_move()
        await self.until(lambda: len(self.robot.moves) == 2)
        self.robot.move_end.set_result({"ok": False, "error": "turn_stalled", "measured_degrees": 30})
        await self.until(lambda: self.audio.heard)
        result = self.result(self.model.calls[1])
        self.assertEqual((result["error"], result["now_facing_degrees_left_of_start"]), ("turn_stalled", 102))
        self.assertEqual(len(self.pictures(self.model.calls[1])), 2)
        self.assertEqual(len(self.robot.moves), 2)


class SeeingAndFacingTest(ToolCase):
    def heard_from(self, raw_degrees, ago=0.0):
        """The person's voice came from here for long enough to be sure of."""
        now = asyncio.get_running_loop().time() - ago
        for moment in (now - 1, now):
            self.direction.update(DoAReading(raw_degrees, True), moment, False)

    async def test_look_gives_the_model_the_picture(self):
        await self.ask("What do you see?", LOOK, said("A chair."))
        self.assertEqual(self.result(self.model.calls[1]), {"ok": True})
        [(caption, image)] = self.pictures(self.model.calls[1])
        self.assertIn("center 0.90 meters", caption)
        self.assertTrue(image.startswith("data:image/jpeg;base64,"))
        self.assertEqual(self.robot.face, [("head", {"look": [0, 0]})])

    async def test_without_a_camera_or_telemetry_the_model_is_told_so(self):
        self.robot.telemetry = None
        self.enterContext(mock.patch("voice2.tools.camera_jpeg", side_effect=OSError("refused")))
        await self.ask("What do you see?", LOOK, said("I can't see."))
        self.assertEqual(self.result(self.model.calls[-1]), {"ok": False, "error": "camera_unavailable"})
        await self.ask("How are you?", called("check_health"), said("No idea."))
        self.assertEqual(self.result(self.model.calls[-1]), {"ok": False, "error": "telemetry_unavailable"})
        self.answer("Turn left", TURN, said("Turned."))
        self.hear("commit", "Turn left.")
        await self.robot.end_move()
        await self.until(lambda: "Turned." in self.audio.heard)     # a turn still counts without a view of it

    async def test_face_me_turns_to_a_fresh_voice_only(self):
        for raw_degrees, ago, expected in ((None, 0, "speaker_direction_unavailable"), (180, 60, "speaker_direction_stale"),
                                           (270, 0, "already_facing")):
            with self.subTest(expected):
                if raw_degrees:
                    self.heard_from(raw_degrees, ago)
                await self.ask(f"Look at me, {expected}.", called("face_me"), [])
                self.assertIn(expected, self.result(self.model.calls[-1]).values())
        self.assertEqual(self.robot.names(), [])

        self.heard_from(180)
        self.answer("Look over here", called("face_me"), said("Hello."))
        self.hear("commit", "Look over here.")
        await self.robot.end_move(measured_degrees=-90)
        await self.until(lambda: self.audio.heard)
        self.assertEqual(self.robot.moves[0]["relative_degrees"], -90)

    async def test_create_place_names_the_spot(self):
        await self.ask("Call this the den.", called("create_place", '{"name": "den"}'), said("Got it."))
        self.assertEqual(self.robot.sent, [{"cmd": "create_place", "name": "den"}])


class FaceTest(ToolCase):
    def seen(self, call):
        """The one picture a model call was given, as (caption, what the camera saw with any marks)."""
        [(caption, image)] = self.pictures(call)
        return caption, base64.b64decode(image.partition(",")[2])

    async def test_an_expression_goes_to_the_eyes_and_the_head(self):
        await self.ask("Are you happy?", called("set_expression", '{"name": "happy"}'), said("Very."))
        self.assertEqual(self.result(self.model.calls[-1]), {"ok": True})
        self.assertEqual(self.robot.face, [("eyes", {"cmd": "happy"}), ("head", {"cmd": "happy"})])

    async def test_every_expression_the_model_may_ask_for_is_one_the_eyes_know(self):
        [name] = [tool["parameters"]["properties"]["name"] for tool in tools.TOOLS if tool.get("name") == "set_expression"]
        with open(os.path.join(ROOT, "docs", "eyes.md")) as file:
            documented = re.findall(r"^\| `([a-z]+)` ", file.read().partition("## Everything else")[0], re.MULTILINE)
        self.assertEqual(name["enum"], documented)
        self.assertLessEqual(set(HEAD_MOVES), set(documented))

    async def test_eyes_that_did_not_take_an_expression_are_an_error(self):
        for reply, error in ((None, "the eyes aren't answering"), ({"ok": False, "error": "eyes not connected"}, "eyes not connected")):
            with self.subTest(error), mock.patch("voice2.tools.send_voice_command", return_value=reply):
                await self.ask(f"Are you happy, {error}?", called("set_expression", '{"name": "happy"}'), said("I can't show it."))
                self.assertEqual(self.result(self.model.calls[-1]), {"ok": False, "error": error})

    async def test_tools_called_together_all_run_in_the_order_they_were_called(self):
        together = called("set_expression", '{"name": "curious"}') + called("look", '{"left_degrees": 40, "up_degrees": 0}', "call_2")
        await self.ask("What's over there?", said("Let me see.") + together, said("A plant."))
        outputs = {item["call_id"]: json.loads(item["output"]) for item in self.model.calls[-1]["input"]
                   if item.get("type") == "function_call_output"}
        self.assertEqual(outputs, {"call_1": {"ok": True}, "call_2": {"ok": True}})
        self.assertEqual(self.robot.face, [("eyes", {"cmd": "curious"}), ("head", {"cmd": "curious"}), ("head", {"look": [40, 0]})])
        self.assertEqual(self.audio.heard, ["Let me see.", "A plant."])

    async def test_a_look_with_the_head_turned_has_no_marks_and_says_which_turn_would_face_it(self):
        self.enterContext(mock.patch("voice2.tools.annotate_snapshot", marked))
        await self.ask("What's on your left?", called("look", '{"left_degrees": 40, "up_degrees": -10}'), said("A plant."))
        caption, picture = self.seen(self.model.calls[-1])
        self.assertTrue(caption.endswith(
            " Your head is turned 40 degrees left and tilted 10 degrees down, so this picture has no marks."
            " To face the middle of it with your wheels, call turn with degrees=40."
        ), caption)
        self.assertEqual(picture, b"the view after 0 moves")

        await self.ask("And above you?", called("look", '{"left_degrees": 0, "up_degrees": 30}'), said("The ceiling."))
        self.assertTrue(self.seen(self.model.calls[-1])[0].endswith(" Your head is tilted 30 degrees up, so this picture has no marks."))

        await self.ask("And ahead?", called("look", '{"left_degrees": 3, "up_degrees": -2}'), said("A door."))
        caption, picture = self.seen(self.model.calls[-1])
        self.assertNotIn("head", caption)
        self.assertEqual(picture, b"marked the view after 0 moves")

    async def test_a_head_that_would_not_look_is_named_with_a_picture_that_has_no_marks(self):
        self.enterContext(mock.patch("voice2.tools.annotate_snapshot", marked))
        self.robot.head_trouble = "the gamepad is moving the head"
        await self.ask("What do you see?", LOOK, said("A chair, I think."))
        caption, picture = self.seen(self.model.calls[-1])
        self.assertIn("Your head didn't do as asked (the gamepad is moving the head)", caption)
        self.assertEqual(picture, b"the view after 0 moves")

    async def test_a_robot_without_a_head_service_sees_as_it_always_did(self):
        self.enterContext(mock.patch("voice2.tools.annotate_snapshot", marked))
        self.enterContext(mock.patch("voice2.tools.send_voice_command", return_value=None))
        await self.ask("What do you see?", LOOK, said("A chair."))
        caption, picture = self.seen(self.model.calls[-1])
        self.assertNotIn("head", caption)
        self.assertEqual(picture, b"marked the view after 0 moves")

    async def test_the_head_is_straightened_before_the_wheels_move_so_the_picture_after_has_its_marks(self):
        self.enterContext(mock.patch("voice2.tools.annotate_snapshot", marked))
        self.answer("Move forward", MOVE, said("Done."))
        self.hear("commit", "Move forward.")
        await self.until(lambda: self.robot.moves)
        self.assertEqual(self.robot.face, [("head", {"look": [0, 0]})])
        await self.robot.end_move(traveled_m=1.0)
        await self.until(lambda: self.audio.heard)
        self.assertEqual(self.seen(self.model.calls[-1])[1], b"marked the view after 1 moves")


def todos(*tasks):
    return json.dumps({"todos": [{"task": task, "status": status} for task, status in tasks]})


class TodoTest(ToolCase):
    LIVING_ROOM_THEN_KITCHEN = todos(("go to the living room", "in_progress"), ("go to the kitchen", "pending"))

    async def go_to_the_living_room(self, *news):
        await self.ask("Go to the living room", called("navigate_to", '{"place": "living room"}'), said("On my way."), *news)

    async def then_the_kitchen(self):
        await self.ask("When you get there, come back to the kitchen", called("update_todos", self.LIVING_ROOM_THEN_KITCHEN),
                       said("Will do."))

    def arrive(self):
        self.robot.goal = {**self.robot.goal, "state": "arrived"}

    async def test_what_is_asked_for_after_a_trip_waits_until_the_trip_is_over(self):
        await self.go_to_the_living_room(
            said("I'm here. Back to the kitchen.")
            + called("update_todos", todos(("go to the living room", "done"), ("go to the kitchen", "in_progress")))
            + called("navigate_to", '{"place": "kitchen"}', "call_2"),
            said("Rolling."),
            called("update_todos", todos(("go to the living room", "done"), ("go to the kitchen", "done"))),
            said("I'm in the kitchen."),
        )
        await self.then_the_kitchen()
        self.assertEqual(self.result(self.model.calls[-1]), {"ok": True})
        await self.a_moment()
        self.assertEqual(self.robot.names().count("navigate_to"), 1)    # still on the first trip

        self.arrive()
        await self.until(lambda: self.robot.names().count("navigate_to") == 2)
        [news] = [call for call in self.model.calls if MORE_TO_DO in str(call["input"])]
        self.assertIn("The to-do list right now:\n- go to the living room (in_progress)\n- go to the kitchen (pending)",
                      news["instructions"])
        await self.until(lambda: "Rolling." in self.audio.heard)
        self.arrive()
        await self.until(lambda: self.audio.heard[-1] == "I'm in the kitchen.")
        self.assertEqual(self.conversation.todos, [])

    async def test_a_stop_drops_the_list(self):
        await self.go_to_the_living_room()
        await self.then_the_kitchen()
        self.hear("commit", "Stop.")
        await self.until(lambda: self.conversation.todos == [])
        await self.ask("battery", said("Eighty percent."))
        self.assertNotIn("The to-do list right now", self.model.calls[-1]["instructions"])

    async def test_a_request_heard_before_a_stop_cannot_bring_the_list_back(self):
        hold = asyncio.Event()
        self.answer("Kitchen, then the hall", [hold] + called("update_todos", self.LIVING_ROOM_THEN_KITCHEN), said("Stopped."))
        self.hear("commit", "Kitchen, then the hall")
        await self.until(lambda: self.model.calls)
        self.hear("commit", "Stop.")
        await self.until(lambda: self.wheels.stopped_at)
        hold.set()
        await self.until(lambda: len(self.model.calls) == 2)
        self.assertEqual(self.result(self.model.calls[-1]), {"ok": False, "error": "stopped"})
        self.assertEqual(self.conversation.todos, [])

    async def test_with_nothing_under_way_the_next_task_is_begun_at_once(self):
        await self.then_the_kitchen()
        self.assertIn("yours to begin now", self.result(self.model.calls[-1])["note"])


class NotesTest(ToolCase):
    def notes(self):
        with open(self.notes_path) as file:
            return file.read()

    async def note(self, tool, note, heard="Noted."):
        """Have the model call one of the notes tools, and return what it was told."""
        self.model.calls.clear()
        await self.ask(f"{tool} {note}", called(tool, json.dumps({"note": note})), said(heard))
        return self.result(self.model.calls[-1])

    async def test_a_note_is_in_the_instructions_of_every_call_from_then_on(self):
        await self.ask("Hello", said("Hi."))
        self.assertNotIn("Your notes", self.model.calls[-1]["instructions"])
        self.assertEqual(await self.note("add_note", "Arlen's keys live\non the hook by the door."), {"ok": True})
        self.assertEqual(await self.note("add_note", "The dog is called Mia."), {"ok": True})
        self.assertEqual(self.notes(), "Arlen's keys live on the hook by the door.\nThe dog is called Mia.\n")
        await self.ask("Where are my keys?", said("On the hook."))
        self.assertIn(
            "\n\nYour notes, which you wrote down in earlier conversations:\n"
            "Arlen's keys live on the hook by the door.\nThe dog is called Mia.\n\nYour request: “Where are my keys?”",
            self.model.calls[-1]["instructions"],
        )

    async def test_a_note_can_be_taken_out_again_word_for_word(self):
        await self.note("add_note", "The dog is called Maya.")
        await self.note("add_note", "Arlen likes jazz.")
        self.assertEqual(await self.note("remove_note", "The dog is called Maya."), {"ok": True})
        self.assertEqual(self.notes(), "Arlen likes jazz.\n")
        self.assertEqual(await self.note("remove_note", "The dog is called Mia."),
                         {"ok": False, "error": "there is no such note", "notes": ["Arlen likes jazz."]})
        self.assertEqual(self.notes(), "Arlen likes jazz.\n")

    async def test_full_notes_take_no_more_until_one_is_removed(self):
        long = "The sofa is blue. " * 60
        self.assertEqual(await self.note("add_note", long), {"ok": True})
        full = await self.note("add_note", "The rug is red. " * 60)
        self.assertEqual((full["ok"], full["error"][:20]), (False, "your notes are full:"))
        self.assertEqual(self.notes(), long.strip() + "\n")
        await self.note("remove_note", long)
        self.assertEqual(await self.note("add_note", "The rug is red. " * 59), {"ok": True})

    async def test_a_note_that_could_not_be_saved_is_an_error_the_model_can_tell_the_person(self):
        self.enterContext(mock.patch("voice2.tools.NOTES_PATH", os.path.join(self.notes_path, "nowhere", "notes.txt")))
        self.assertEqual(await self.note("add_note", "The dog is called Mia.", "I couldn't write that down."),
                         {"ok": False, "error": "the notes could not be saved"})
        self.assertEqual(self.audio.heard[-1], "I couldn't write that down.")


class TripTest(ToolCase):
    async def go_to_the_kitchen(self, *news):
        self.answer("Go to the kitchen", GO_TO_KITCHEN, said("On my way."), *news)
        self.hear("commit", "Go to the kitchen.")
        await self.until(lambda: self.audio.heard == ["On my way."])

    def arrive(self):
        self.robot.goal = {**self.robot.goal, "state": "arrived"}

    async def ask_the_weather_then_how_far(self):
        self.search_done = asyncio.Event()
        self.answer("weather", searched("Let me check.", "Five degrees and snowing.", self.search_done))
        self.answer("How far", called("check_navigation"), said("About three metres."))
        self.hear("commit", "What's the weather in Longueuil today?")
        await self.until(lambda: self.audio.heard[-1] == "Let me check.")
        self.audio.finish.clear()
        self.hear("commit", "How far now?")
        await self.until(lambda: self.audio.in_air == "About three metres.")
        self.assertEqual(self.result(self.model.calls[-1])["goal"]["remaining_m"], 3.2)
        asked = self.calls_with("How far now?")[0]["input"]
        self.assertEqual(asked[:2], [
            {"role": "user", "content": "Go to the kitchen."},
            {"role": "system", "content": "[trip under way, for “Go to the kitchen.”]"},
        ])

    async def test_the_walkthrough_with_the_arrival_during_the_distance_answer(self):
        await self.go_to_the_kitchen(said("I'm in the kitchen."))
        await self.ask_the_weather_then_how_far()
        self.arrive()
        await self.until(lambda: len(self.calls_with("Your work ended")) == 1)
        self.search_done.set()
        self.audio.finish.set()
        await self.until(lambda: len(self.audio.heard) == 5)
        await self.a_moment()
        self.assertEqual(self.audio.heard[:3], ["On my way.", "Let me check.", "About three metres."])
        self.assertCountEqual(self.audio.heard[3:], ["I'm in the kitchen.", "Five degrees and snowing."])
        self.assertEqual(self.robot.names(), ["cancel", "nav_cancel", "navigate_to"])

    async def test_the_walkthrough_with_the_forecast_first(self):
        await self.go_to_the_kitchen(said("I'm in the kitchen."))
        await self.ask_the_weather_then_how_far()
        self.audio.finish.set()
        self.search_done.set()
        await self.until(lambda: self.audio.heard[-1] == "Five degrees and snowing.")
        self.arrive()
        await self.until(lambda: self.audio.heard[-1] == "I'm in the kitchen.")
        await self.a_moment()
        self.assertEqual(self.audio.heard, [
            "On my way.", "Let me check.", "About three metres.", "Five degrees and snowing.", "I'm in the kitchen."])
        self.assertEqual(self.robot.names(), ["cancel", "nav_cancel", "navigate_to"])

    async def test_a_new_destination_replaces_the_trip_and_only_it_reports(self):
        await self.go_to_the_kitchen()
        self.answer("office", called("navigate_to", '{"place": "office"}'), said("The office, then."), said("I'm in the office."))
        self.hear("commit", "Go to the office instead.")
        await self.until(lambda: "The office, then." in self.audio.heard)
        self.arrive()
        await self.until(lambda: "I'm in the office." in self.audio.heard)
        await self.a_moment()
        self.assertEqual(self.audio.heard, ["On my way.", "The office, then.", "I'm in the office."])
        self.assertEqual(len(self.calls_with("Your work ended")), 1)

    async def test_a_refused_or_failed_trip_comes_with_its_reason(self):
        for refusal, reason, note in (
            ({"ok": False, "error": "unknown_place", "places": ["office"]}, "unknown_place", None),
            ({"ok": True, "accepted": False, "reason": "off_map"}, "off_map", "does not know where it is"),
            ({"ok": True, "accepted": False, "reason": "wheels_busy"}, "wheels_busy", "asking again"),
        ):
            with self.subTest(reason):
                self.robot.refusal = refusal
                await self.ask(f"Go to the {reason}.", GO_TO_KITCHEN, said("I can't."))
                result = self.result(self.model.calls[-1])
                self.assertIn(reason, result.values())
                self.assertIn(note or "", result.get("note", ""))
                self.assertIsNone(self.wheels.working_for)
        self.robot.refusal = None
        self.audio.heard.clear()
        await self.go_to_the_kitchen(said("I got lost."))
        self.robot.goal = {**self.robot.goal, "state": "failed", "reason": "lost"}
        await self.until(lambda: "I got lost." in self.audio.heard)
        self.assertIn("could not work out where it is", json.dumps(self.model.calls[-1]["input"]))

    async def test_never_mind_ends_the_trip_and_nothing_more_is_said_of_it(self):
        await self.go_to_the_kitchen()
        await self.ask("Never mind.", called("cancel_navigation"), said("Okay, staying here."))
        self.assertEqual(self.result(self.model.calls[-1]), {"ok": True, "result": "cancelled"})
        self.assertEqual(self.robot.goal["state"], "cancelled")
        await self.ask("Cancel it again.", called("cancel_navigation"), said("There's nothing to cancel."))
        self.assertEqual(self.result(self.model.calls[-1])["result"], "nothing_to_cancel")
        await self.a_moment()
        self.assertEqual(self.calls_with("Your work ended"), [])

    async def test_never_mind_reaches_a_trip_the_model_was_still_deciding_on(self):
        hold = asyncio.Event()
        self.answer("Go to the kitchen", [hold] + GO_TO_KITCHEN, [])
        self.hear("commit", "Go to the kitchen.")
        await self.until(lambda: self.model.calls)
        await self.ask("Never mind.", called("cancel_navigation"), said("Okay."))
        hold.set()
        await self.until(lambda: self.conversation.requests[0].task.done())
        self.assertNotIn("navigate_to", self.robot.names())

    async def test_a_correction_heard_before_the_first_trip_is_sent(self):
        hold = asyncio.Event()
        self.answer("Go to the kitchen", [hold] + GO_TO_KITCHEN, called("stay_quiet"))
        self.hear("commit", "Go to the kitchen.")
        await self.until(lambda: self.model.calls)
        await self.ask("No, the office.", called("navigate_to", '{"place": "office"}'), said("The office, then."))
        hold.set()
        await self.until(lambda: self.conversation.requests[0].task.done())
        refused = self.result(self.model.calls[-1])
        self.assertEqual(refused["error"], "replaced")
        self.assertIn("newer request is handling it", refused["note"])
        self.assertTrue(self.model.calls[-1]["instructions"].endswith("Your request: “Go to the kitchen.”"))
        self.assertEqual(self.robot.goal["target"], "office")
        self.assertEqual(self.robot.goal["state"], "navigating")
        self.assertEqual(self.robot.names().count("navigate_to"), 1)

    async def test_a_trip_that_could_not_be_cancelled_is_still_followed(self):
        self.answer("kitchen", called("navigate_to", '{"place": "kitchen"}'), said("On my way."), said("I'm in the kitchen."))
        self.hear("commit", "Go to the kitchen.")
        await self.until(lambda: self.audio.heard == ["On my way."])
        with mock.patch.object(self.wheels, "ask_nav", mock.AsyncMock(return_value={"ok": False, "error": "no_reply"})):
            await self.ask("Never mind.", called("cancel_navigation"), said("I couldn't cancel it."))
            self.assertEqual(self.result(self.model.calls[-1])["error"], "no_reply")
            await self.ask("Turn left.", called("turn", '{"degrees": 90}'), said("I may still be driving."))
            self.assertEqual(self.result(self.model.calls[-1])["error"], "no_reply")
        self.assertEqual(self.robot.moves, [])
        self.assertIs(self.wheels.working_for, self.conversation.requests[0])
        self.assertFalse([entry for entry in self.conversation.record if "ended:" in entry])
        self.robot.goal = {"target": "kitchen", "state": "arrived"}
        await self.until(lambda: "I'm in the kitchen." in self.audio.heard)

    async def test_a_trip_outlives_a_few_missed_answers_but_not_silence(self):
        await self.go_to_the_kitchen(said("I've lost touch with my legs."))
        silent = {"ok": False, "error": "no_reply"}
        underway = {"ok": True, "goal": self.robot.goal}
        answers = [silent, silent, underway] + [silent] * wheels.TRIP_POLLS_MISSED
        with mock.patch.object(self.wheels, "ask_nav", mock.AsyncMock(side_effect=answers)) as asked:
            await self.until(lambda: "I've lost touch with my legs." in self.audio.heard)
            self.assertEqual(asked.await_count, len(answers))
        self.assertIn("nobody knows whether", json.dumps(self.model.calls[-1]["input"]))

    async def test_stop_then_go_waits_for_the_wheels_to_be_let_go(self):
        self.robot.nav_lock = True
        self.answer("Go to the kitchen", GO_TO_KITCHEN, said("On my way."), said("I'm here."))
        self.hear("partial", "Stop")
        self.hear("commit", "Stop.")
        self.hear("commit", "Go to the kitchen.")
        await self.until(lambda: "nav_cancel" in self.robot.names())
        await self.a_moment()
        self.assertNotIn("navigate_to", self.robot.names())
        self.robot.nav_lock = False
        await self.until(lambda: self.audio.heard == ["On my way."])
        self.assertEqual(self.robot.names().count("navigate_to"), 1)

    async def test_a_stop_while_the_nav_node_is_still_accepting(self):
        self.robot.held["navigate_to"] = asyncio.Event()
        self.answer("Go to the kitchen", GO_TO_KITCHEN, said("On my way."))
        self.hear("commit", "Go to the kitchen.")
        await self.until(lambda: self.robot.goal)
        self.hear("commit", "Stop.")
        await self.until(lambda: self.robot.goal["state"] == "cancelled")
        self.robot.held["navigate_to"].set()
        await self.until(lambda: self.conversation.requests[0].task.done() and not self.wheels.working_for)
        await self.a_moment()
        self.assertEqual(self.audio.heard, [])
        self.assertEqual(self.robot.names()[-2:], ["stop", "nav_stop"])

    async def test_goodbye_during_a_trip_stops_it_and_says_only_goodbye(self):
        await self.go_to_the_kitchen(said("I'm in the kitchen."))
        await self.ask("Goodbye.", said("Bye!") + called("end_session"))
        await self.until(lambda: self.audio.heard[-1] == "Bye!")
        await self.a_moment()
        self.assertTrue(self.session_over.is_set())
        self.assertEqual(self.robot.goal["state"], "cancelled")
        self.assertEqual(self.audio.heard, ["On my way.", "Bye!"])


if __name__ == "__main__":
    unittest.main()
