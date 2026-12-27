"""Voice2's tools: the real tools, wheels, chain and conversation, against a fake model and a fake robot."""

import asyncio
import json
import os
import sys
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(__file__))
sys.path.insert(0, os.path.join(ROOT, "src"))
sys.path.insert(0, os.path.join(ROOT, "tests"))

from drivers.respeaker import DoAReading
from test_voice2_providers import ChainCase
from voice2 import wheels
from voice2_sim import called, said, searched

MOVE = called("move", '{"distance_meters": 1.0}')
TURN = called("turn", '{"degrees": 90}')
GO_TO_KITCHEN = called("navigate_to", '{"place": "kitchen"}')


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

    async def test_an_expression_never_ends_a_move(self):
        self.answer("Move forward", MOVE, [])
        self.hear("commit", "Move forward.")
        await self.until(lambda: self.robot.moves)
        await self.ask("Are you happy?", called("express", '{"kind": "wiggle"}'), said("Very."))
        self.assertIn("busy", self.result(self.model.calls[-1])["error"])
        self.assertFalse(self.robot.move_end.done())
        await self.robot.end_move()
        await self.until(lambda: not self.wheels.working_for)
        self.answer("How about now", called("express", '{"kind": "wiggle"}'), [])
        self.hear("commit", "How about now?")
        await self.until(lambda: len(self.robot.moves) == 2)
        self.assertEqual(self.robot.moves[1]["kind"], "wiggle")

    async def test_an_expression_never_ends_a_trip_someone_else_started_or_a_scan(self):
        self.robot.goal = {"target": "office", "state": "navigating", "remaining_m": 2.0}     # from the dashboard
        await self.ask("Are you happy?", called("express", '{"kind": "wiggle"}'), said("Very."))
        self.assertIn("busy", self.result(self.model.calls[-1])["error"])
        self.robot.goal = None
        self.wheels.scanning_for = self.conversation.requests[0]    # a scan, between two of its turns
        await self.ask("Are you sure?", called("express", '{"kind": "wiggle"}'), said("Quite."))
        self.assertIn("busy", self.result(self.model.calls[-1])["error"])
        self.wheels.scanning_for = None
        with mock.patch.object(self.wheels, "ask_nav", mock.AsyncMock(return_value={"ok": False, "error": "no_reply"})):
            await self.ask("Really?", called("express", '{"kind": "wiggle"}'), said("Yes."))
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
        await self.ask("What do you see?", called("look"), said("A chair."))
        self.assertEqual(self.result(self.model.calls[1]), {"ok": True})
        [(caption, image)] = self.pictures(self.model.calls[1])
        self.assertIn("center 0.90 meters", caption)
        self.assertTrue(image.startswith("data:image/jpeg;base64,"))

    async def test_without_a_camera_or_telemetry_the_model_is_told_so(self):
        self.robot.telemetry = None
        self.enterContext(mock.patch("voice2.tools.camera_jpeg", side_effect=OSError("refused")))
        await self.ask("What do you see?", called("look"), said("I can't see."))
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
