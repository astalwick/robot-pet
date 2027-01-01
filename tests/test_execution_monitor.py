"""Independent execution, playback, late decisions and lifecycle. No providers."""
import asyncio
import json
import os
import sys
import time
import unittest
from unittest.mock import AsyncMock, Mock, patch

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(__file__)), "src"))

from brain.mind import Brain
from brain.monitor import Monitor
from voice3.conversation import Call, Conversation, Message, Reply

ANSWER = dict(owed=("open", .97), work=("leave", 1), speech=("answer", .96))
START = dict(ANSWER, work=("start", .98), speech=("quiet", 1))
FAIL = dict(ANSWER, speech=("explain", .99))
WAIT = dict(START, work=("leave", 1))
DONE = dict(WAIT, owed=("done", .99))


class ExecutionTest(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.enterContext(patch("voice3.tools.snapshot", AsyncMock(return_value=None)))
        self.judge = AsyncMock(return_value=ANSWER)
        self.brain = Brain(Mock(), self.answer, Mock())
        self.brain.wheels.busy.return_value = False
        self.monitor = self.brain.monitor = Monitor(self.brain, self.judge)
        self.voice = Conversation(asyncio.Queue(), Mock(lines=[], paused=False), self.brain.wheels,
                                  self.answer, self.brain.note, [], "")
        self.brain.listen(self.voice)

    async def answer(self, context, choice):
        yield "sentence", "Sixty-three."

    def request(self, words="What is nine times seven?"):
        at = time.monotonic()
        self.monitor.hear(at, words, False)
        item = self.monitor.open[at]
        item.due = 0
        return item

    async def check(self):
        self.monitor.tick()
        await asyncio.gather(*self.brain.observers)
        self.monitor.tick()

    async def test_provider_failures_do_not_use_successful_checks(self):
        item = self.request()
        self.judge.return_value = {}
        for _ in range(2):
            item.due = 0
            await self.check()
            self.assertEqual(item.checks, 0)
            self.assertIn(item.at, self.monitor.open)
        self.judge.return_value = ANSWER
        item.due = 0
        await self.check()
        self.assertIsNotNone(self.monitor.next_result())

    async def test_low_confidence_start_clarifies_even_when_speech_is_quiet(self):
        self.judge.return_value = dict(START, work=("start", .84))
        self.request("Look over there.")
        await self.check()
        self.assertFalse(self.brain.tasks)
        self.assertIn("clarification", self.monitor.next_result().result["now"])

    async def test_successful_look_resolves_camera_failure(self):
        self.brain.update(1, "start", None, "Inspect", "")
        job = self.brain.job(1)
        self.monitor.outcome(job, {"action": "look", "result": {"ok": False, "error": "camera offline"}})
        self.monitor.outcome(job, {"action": "look", "result": {"ok": True}})
        self.assertIsNone(self.monitor.setback)

    async def test_new_failure_replaces_old_reason_and_advice(self):
        job = self.blocked_trip()
        self.monitor.setback.rejected = [("move", {})]
        self.monitor.outcome(job, {"action": "look", "result": {"ok": False, "error": "camera offline"}})
        self.assertEqual(self.monitor.setback.reason, "camera offline")
        self.assertFalse(self.monitor.setback.rejected)

    async def test_two_provider_failures_pass_the_exact_plan_to_the_worker(self):
        job = self.blocked_trip()
        self.actions = [("look", {}), ("finish", {"status": "done", "report": "Here."})]
        self.judge.return_value = {}
        with patch("brain.monitor.RECHECK", .01), patch("brain.mind.tools.run", AsyncMock(return_value={"ok": True})) as run:
            await asyncio.wait_for(self.brain.pursue(job), .5)
        self.assertEqual(self.judge.await_count, 2)
        self.assertEqual(run.await_args.args[2], "look")
        self.assertEqual(job.status, "done")
        self.assertIn("jev_fallback", [call.args[0] for call in self.brain.note.call_args_list])

    async def test_next_setback_update_knows_when_the_last_one_played(self):
        self.blocked_trip()
        self.judge.return_value = {"response": ("explain", .9)}
        await self.check()
        issue = self.monitor.setback
        issue.due = 0
        await self.check()
        self.judge.assert_awaited_once()
        call = self.monitor.next_result()
        line = Mock(over=True, text="I'm blocked.")
        line.sounded.return_value = line.text
        self.brain.delivering.append(([call], [line]))
        self.brain.deliver()
        await self.check()
        self.assertLess(self.judge.await_args.args[0]["seconds_since_update"], 1)

    async def test_approved_change_clears_reconsideration(self):
        job = self.blocked_trip()
        self.monitor.setback.rejected = [("move", {})]
        self.judge.return_value = {"response": ("continue", .6)}
        self.assertTrue(await self.monitor.approve(job, [("look", {})], time.monotonic() + 10))
        self.assertFalse(self.monitor.setback.rejected)

    async def test_uncertain_start_can_ask_instead(self):
        self.judge.return_value = dict(START, work=("start", .58), speech=("clarify", .98))
        self.request("Could you get that one?")
        await self.check()
        self.assertIn("clarification", self.monitor.next_result().result["now"])
        self.assertFalse(self.brain.tasks)

    async def test_chatter_does_not_cancel_hold_or_restart_job_checks(self):
        item = self.request("Find my bag.")
        self.brain.update(item.at, "start", None, item.words, "")
        self.judge.return_value = WAIT
        self.monitor.hold = True
        await self.check()
        self.assertEqual(item.checks, 1)
        self.monitor.hear(item.at + 1, "Sam, are you there?", False)
        self.assertTrue(self.monitor.hold)
        await self.check()
        self.assertEqual(item.checks, 1)

    async def test_dispatch_can_continue_during_an_aside_but_not_a_redirect(self):
        self.brain.update(1, "start", None, "Inspect hall", "")
        self.brain.tasks[0].status = "working"
        self.judge.return_value = {"dispatch": ("continue", .98)}
        self.voice.hear_partial("What are we having for dinner?", False)
        self.assertFalse(self.brain.free.is_set())
        await asyncio.gather(*self.brain.observers)
        self.assertTrue(self.voice.person_since)
        self.assertTrue(self.brain.free.is_set())
        self.judge.return_value = {"dispatch": ("change", .98)}
        self.voice.hear_partial("Actually try the kitchen", False)
        await asyncio.gather(*self.brain.observers)
        self.assertFalse(self.brain.free.is_set())
        self.voice.hear("Try the kitchen instead", 2, True)
        await asyncio.gather(*self.brain.observers)
        self.assertFalse(self.brain.free.is_set())
        self.brain.answered(2)
        self.assertTrue(self.brain.free.is_set())

    async def test_a_held_finish_is_planned_again_when_the_person_says_to_keep_going(self):
        """Luna said "I'm continuing the search", and the finish decided before those words went through."""
        self.judge.return_value = {"dispatch": ("change", .85)}
        seen = []

        async def think(context, choice):
            seen.append(json.loads(context[1]["content"])["instructions"])
            if len(seen) == 1:
                self.voice.hear("There is no obstacle, keep going.", 2, False)
                yield "call", "finish", {"status": "incomplete", "report": "Blocked."}
            else:
                yield "call", "finish", {"status": "done", "report": "Found it."}

        self.brain.think = think
        self.brain.update(1, "start", None, "Find the vacuum", "")
        job = self.brain.job(1)
        job.status = "working"
        planning = asyncio.create_task(self.brain.plan(job, time.monotonic()))
        while not self.brain.observers:
            await asyncio.sleep(0)
        await asyncio.gather(*self.brain.observers)
        self.assertEqual(job.status, "working")
        self.brain.answered(2)
        await planning
        self.assertEqual(seen, [["Find the vacuum"], ["Find the vacuum", "There is no obstacle, keep going."]])
        self.assertEqual(job.report, "Found it.")

    async def test_each_job_keeps_its_own_to_do_list_and_sees_it_at_every_step(self):
        seen = []

        async def think(context, choice):
            seen.append(json.loads(context[1]["content"])["your_to_do_list"])
            if len(seen) == 1:
                yield "call", "update_todos", {"changes": [
                    {"id": None, "task": "behind the sofa", "status": "pending", "finding": "Only the left side seen."}]}
                yield "call", "update_todos", {"changes": [{"id": 9, "task": None, "status": "done", "finding": None}]}
            else:
                yield "call", "finish", {"status": "done", "report": "Looked."}

        self.brain.think = think
        for number, request in ((1, "Find the vacuum"), (2, "Look at the plants")):
            self.brain.update(number, "start", None, request, "")
            job = self.brain.job(number)
            job.status = "working"
            await self.brain.plan(job, time.monotonic())
        kept = [{"id": 1, "task": "behind the sofa", "status": "pending", "findings": ["Only the left side seen."]}]
        self.assertEqual(seen, [[], kept, []])
        self.assertIsNone(self.monitor.setback)     # a wrong number on the list is not a blocked body

    async def test_words_that_queue_an_errand_are_not_also_done_by_the_job_under_way(self):
        self.judge.return_value = {"dispatch": ("change", .76)}
        self.brain.update(1, "start", None, "Find the vacuum", "")
        job = self.brain.job(1)
        job.status = "working"
        self.voice.hear("When you're done, go to the kitchen.", 2, False)
        await asyncio.gather(*self.brain.observers)
        self.assertEqual(len(job.instructions), 2)
        self.brain.update(2, "queue", 1, "Go to the kitchen", "")
        self.assertEqual(job.instructions, ["Find the vacuum"])
        self.assertEqual(self.brain.job(2).instructions, ["Go to the kitchen"])
        self.assertIs(self.monitor.open[2].job, self.brain.job(2))

    async def test_released_worker_acts_before_the_conversation_ends(self):
        self.brain.update(1, "start", None, "Inspect hall", "")
        job = self.brain.tasks[0]
        job.status = "working"
        self.judge.return_value = {"dispatch": ("continue", .51)}
        self.voice.hear_partial("Sam, dinner is ready", False)
        with patch("brain.mind.tools.run", AsyncMock(return_value={"ok": True})) as run:
            await asyncio.wait_for(self.brain.act(job, "look", {}), 1)
            run.assert_awaited_once()
        self.assertTrue(self.voice.person_since)

    async def test_missing_dispatch_leaves_the_hold_alone(self):
        self.brain.update(1, "start", None, "Find bag", "")
        self.brain.tasks[0].status = "working"
        self.judge.return_value = {}
        self.voice.hear_partial("Where's Sam?", False)
        await asyncio.gather(*self.brain.observers)
        self.assertFalse(self.brain.free.is_set())

    async def test_recurrent_block_is_a_new_decision_without_any_transcript(self):
        self.brain.update(1, "start", None, "Drive", "")
        job = self.brain.job(1)
        job.status = "working"
        blocked = {"sources": {}, "drive_status": {"safety_reason": "forward_center_obstacle"}}
        self.judge.return_value = {"response": ("explain", .96)}
        failure = {"action": "navigate_to", "arguments": {"place": "kitchen"},
                   "result": {"ok": True, "goal": {"state": "failed", "reason": "blocked"}}}
        self.brain.observe_body(blocked)
        job.evidence.append(failure)
        self.monitor.outcome(job, failure)
        await self.check()
        self.assertEqual(self.monitor.next_result().name, "recovery")
        self.assertIsNone(self.monitor.next_result())
        self.brain.observe_body({"sources": {}, "drive_status": {}})
        self.assertIsNone(self.monitor.setback)
        self.brain.observe_body(blocked)
        self.judge.return_value = {"response": ("help", .98)}
        self.brain.worker = Mock()
        self.monitor.outcome(job, failure)
        await self.check()
        self.assertEqual(job.status, "paused")
        self.brain.deliver()
        self.assertIn("help", self.voice.log[-1].text)
        self.assertTrue(self.voice.unseen_at)
        self.assertFalse(self.monitor.open)

    async def test_resolved_block_drops_a_late_decision(self):
        self.brain.update(1, "start", None, "Drive", "")
        job = self.brain.job(1)
        job.status = "working"
        self.brain.observe_body({"sources": {}, "drive_status": {"safety_reason": "blocked"}})
        self.monitor.setback.due = 0
        self.judge.return_value = {"response": ("explain", .96)}
        self.monitor.tick()
        self.brain.observe_body({"sources": {}, "drive_status": {}})
        await asyncio.gather(*self.brain.observers)
        self.assertIsNone(self.monitor.next_result())

    async def propose(self, context, choice):
        self.inputs.append(json.loads(context[1]["content"]))
        yield "call", *self.actions.pop(0)

    def blocked_trip(self):
        self.brain.update(1, "start", None, "Find the door", "")
        job = self.brain.job(1)
        job.status = "working"
        failure = {"action": "move", "arguments": {"distance_meters": 1}, "result": {"ok": False}}
        job.evidence.append(failure)
        self.monitor.outcome(job, failure)
        self.inputs = []
        self.brain.think = self.propose
        return job

    async def test_replan_is_about_a_specific_proposal_and_can_happen_twice(self):
        job = self.blocked_trip()
        self.actions = [("move", {"distance_meters": 1}), ("turn", {"degrees": 90}),
                        ("move", {"distance_meters": 1}), ("finish", {"status": "done", "report": "Here."})]
        self.judge.side_effect = [{"response": (choice, .51)} for choice in ("replan", "replan", "continue")]
        with patch("brain.mind.tools.run", AsyncMock(return_value={"ok": True})) as run:
            await self.brain.pursue(job)
        run.assert_awaited_once()
        self.assertEqual(run.await_args.args[2], "move")
        self.assertEqual(job.status, "done")
        self.assertIn("turn", str(self.inputs[2]["reconsider"]))
        self.assertEqual([call.args[0]["proposed"][0][0] for call in self.judge.await_args_list], ["move", "turn", "move"])
        self.assertFalse(self.judge.await_args.args[0]["failed"]["result"]["ok"])

    async def test_updates_can_follow_changed_evidence_on_the_same_job(self):
        job = self.blocked_trip()
        self.judge.return_value = {"response": ("explain", .53)}
        await self.check()
        self.assertEqual(self.monitor.next_result().name, "recovery")
        self.assertIsNone(self.monitor.next_result())
        self.voice.log.append(Message("user", "I moved the box."))
        job.evidence.append(dict(job.evidence[0], result={"ok": False, "error": "wheel stuck"}))
        self.monitor.outcome(job, job.evidence[-1])
        await self.check()
        self.assertEqual(self.monitor.next_result().result["evidence"][-1]["result"]["error"], "wheel stuck")

    async def test_another_update_is_allowed_after_a_new_finding(self):
        item = self.request("Inspect upstairs.")
        self.brain.update(item.at, "start", None, item.words, "")
        self.judge.return_value = dict(WAIT, speech=("delay", .54))
        await self.check()
        self.assertIsNotNone(self.monitor.next_result())
        item.job.evidence.append({"finding": "The landing is clear."})
        await self.check()
        self.assertIsNotNone(self.monitor.next_result())

    async def test_uncertain_match_does_not_link_or_amend(self):
        self.brain.update(1, "start", None, "Inspect", "")
        for match in ("link_1", "amend_1"):
            self.judge.return_value = dict(WAIT, match=(match, .7))
            item = self.request("Look over there.")
            await self.check()
            self.assertIsNone(item.job)
            self.assertNotIn(item.at, self.brain.job(1).sources)
        self.assertEqual(self.brain.job(1).instructions, ["Inspect"])

    async def test_clearance_releases_held_proposal_before_another_poll(self):
        job = self.blocked_trip()
        self.actions = [("turn", {"degrees": 90}), ("finish", {"status": "done", "report": "Turned."})]
        self.judge.return_value = {"response": ("wait", .93)}
        with patch("brain.mind.tools.run", AsyncMock(return_value={"ok": True})) as run:
            self.brain.worker = asyncio.create_task(self.brain.pursue(job))
            await asyncio.sleep(0)
            self.assertEqual(self.monitor.setback.decision, "wait")
            run.assert_not_awaited()
            self.monitor.resolved()
            await asyncio.wait_for(self.brain.worker, 1)
            run.assert_awaited_once()
        self.judge.assert_awaited_once()
        self.assertEqual(job.status, "done")

    async def test_help_pauses_without_sending_the_proposal(self):
        job = self.blocked_trip()
        self.actions = [("move", {"distance_meters": 1})]
        self.judge.return_value = {"response": ("help", .53)}
        with patch("brain.mind.tools.run", AsyncMock()) as run:
            self.brain.worker = asyncio.create_task(self.brain.pursue(job))
            await asyncio.gather(self.brain.worker, return_exceptions=True)
            run.assert_not_awaited()
        self.assertEqual(job.status, "paused")
        self.assertIn("help", self.brain.pending[0][1])

    async def test_setback_poll_cannot_discard_an_unseen_plan(self):
        job = self.blocked_trip()
        self.judge.return_value = {"response": ("replan", .99)}
        await self.check()
        self.assertNotIn("replan", self.judge.await_args.args[1]["response"]["criteria"])
        self.assertFalse(job.replan)

    async def test_wait_and_missing_judgment_keep_the_same_proposal(self):
        job = self.blocked_trip()
        self.actions = [("move", {"distance_meters": 1}), ("finish", {"status": "done", "report": "Here."})]
        self.judge.side_effect = [{"response": ("wait", .6)}, {}, {"response": ("continue", .53)}]
        with patch("brain.monitor.RECHECK", .01, create=True), patch("brain.mind.tools.run", AsyncMock(return_value={"ok": True})) as run:
            await asyncio.wait_for(self.brain.pursue(job), 1)
        self.assertEqual(self.judge.await_count, 3)
        self.assertEqual(job.steps, 2)
        run.assert_awaited_once()
        self.assertEqual(job.status, "done")

    async def test_body_notice_before_speech(self):
        self.judge.return_value = {"notice": ("tell", .95)}
        for charge in (32, 9, 9):
            self.brain.observe_body({"sources": {}, "motor_battery": {"percent_estimate": charge}})
        await asyncio.gather(*self.brain.observers)
        self.judge.assert_awaited_once()
        self.assertEqual(len(self.brain.pending), 1)

    async def retrieve_earlier_view(self, context, choice):
        self.plans.append(context)
        if len(self.plans) == 1:
            yield "call", "show_pictures", {"picture_ids": [2]}
        else:
            yield "call", "finish", {"status": "done", "report": "The bag is blue."}

    async def test_twenty_views_are_retrievable_without_resending_them(self):
        self.plans = []
        self.brain.think = self.retrieve_earlier_view
        self.brain.update(1, "start", None, "Find bag", "")
        job = self.brain.job(1)
        job.starting_position = {"x": 2.0}
        for number in range(1, 21):
            self.brain.pictures[number] = [{"text": f"View {number}"}]
            job.evidence.append({"action": "look", "pictures": [number], "captions": [f"View {number}"],
                                 "result": {"ok": True, "detail": "full sensor data"}})
        await self.brain.pursue(job)
        self.assertEqual([entry["content"][0]["text"] for entry in self.plans[0][2:]], ["View 18", "View 19", "View 20"])
        self.assertEqual(self.plans[0][1]["content"].count("full sensor data"), 6)
        self.assertIn("View 2", [entry["content"][0]["text"] for entry in self.plans[1][2:]])
        self.assertEqual(json.loads(self.plans[1][1]["content"])["starting_position"], {"x": 2.0})
        self.assertEqual(len(self.brain.pictures), 20)
        self.assertEqual(job.evidence[-1]["pictures"], [2])
        self.assertNotIn("private progress", str(self.voice.log))

    async def test_jev_cannot_start_explicitly_scheduled_work_early(self):
        self.judge.return_value = START
        item = self.request("Check the stove in five minutes.")
        self.brain.heard[item.at] = item.words
        reply = Reply(item.at)
        self.voice.start(reply, Call("1", "schedule_task", {"request": "Check stove", "seconds": 300}, item.at))
        self.monitor.replied(reply, (item.at, []))
        await self.check()
        self.assertFalse(self.brain.tasks)
        self.assertEqual(len(self.voice.timers), 1)

    async def slow_dispatch(self, state, questions):
        self.last_dispatch = state["words"]
        if not self.gate.is_set():
            await self.gate.wait()
            return {"dispatch": ("continue", .99)}
        return {"dispatch": ("change", .99)}

    async def test_late_continue_does_not_release_a_new_correction(self):
        self.brain.update(1, "start", None, "Inspect hall", "")
        self.brain.job(1).status = "working"
        self.gate = asyncio.Event()
        self.monitor.judge = self.slow_dispatch
        self.voice.hear_partial("Sam, where", False)
        await asyncio.sleep(0)
        self.voice.hear_partial("Actually look left", False)
        self.gate.set()
        await asyncio.gather(*self.brain.observers)
        self.assertEqual(self.last_dispatch, "Actually look left")
        self.assertFalse(self.brain.free.is_set())

    async def test_clarify_can_precede_a_confident_start(self):
        self.judge.return_value = dict(START, speech=("clarify", .52))
        self.request("Take a look at that one.")
        await self.check()
        self.assertFalse(self.brain.tasks)
        self.assertIn("clarification", self.monitor.next_result().result["now"])

    async def test_question_reopened_without_repeating_tools(self):
        item = self.request()
        item.calls.append(Call("a", "move_eyes", {}, item.at, result={"ok": True}))
        await self.check()
        self.voice.look_again()
        self.assertEqual([call.name for call in self.voice.asked[1]], ["recovery"])
        await self.voice.asking
        self.voice.take(await self.voice.events.get())
        self.voice.mouth.say.assert_called_once_with("Sixty-three.", item.at)
        self.assertIsNone(self.monitor.next_result())

    async def test_interrupted_recovery_is_not_requeued(self):
        line = Mock(over=True, text="Sixty-three.")
        line.sounded.return_value = "Sixty"
        for name in ("recovery", "task_result"):
            self.brain.delivering.append(([Call("", name, {}, time.monotonic())], [line]))
        self.brain.deliver()
        self.assertEqual([call.name for call in self.voice.news], ["task_result"])

    async def test_cannot_start_duplicate_job(self):
        self.judge.return_value = START
        item = self.request("Take a photo.")
        await self.check()
        self.assertEqual(item.job.instructions, [item.words])
        await self.check()
        self.assertEqual(len(self.brain.tasks), 1)

    async def test_uncertain_start_never_moves(self):
        item = self.request("Inspect.")
        self.judge.return_value = dict(START, work=("start", .55))
        item.due = 0
        await self.check()
        self.assertFalse(self.brain.tasks)

    async def test_progress_despite_long_wait(self):
        self.judge.return_value = WAIT
        item = self.request("Go home.")
        self.brain.update(item.at, "start", None, item.words, "")
        item.job.status = "working"
        item.job.evidence.append({"action": "navigate_to"})
        with patch("brain.monitor.time") as clock:
            clock.monotonic.return_value = item.at + 30
            await self.check()
        self.assertFalse(self.voice.news)

    async def test_failed_goal_wakes_speaker(self):
        item = self.request("Go to the kitchen.")
        self.brain.update(item.at, "start", None, item.words, "")
        item.job.status = "working"
        item.job.evidence.append({"action": "navigate_to", "arguments": {"place": "kitchen"},
                                  "result": {"ok": True, "goal": {"state": "failed"}}})
        self.judge.return_value = FAIL
        await self.check()
        self.assertEqual(self.monitor.next_result().result["request"], item.words)
        self.assertIsNone(self.monitor.next_result())

    async def test_changed_evidence_invalidates_announcement(self):
        item = self.request("Go home.")
        self.brain.update(item.at, "start", None, item.words, "")
        item.job.status = "working"
        self.judge.return_value = FAIL
        self.monitor.tick()
        await asyncio.gather(*self.brain.observers)
        item.job.evidence.append({"action":"navigate_to", "arguments":{}, "result":{"ok":True}})
        self.assertIsNone(self.monitor.next_result())
        self.judge.return_value = WAIT
        await self.check()
        self.assertFalse(self.voice.news)

    async def delayed(self, state, questions):
        await self.gate.wait()
        return START

    async def test_hung_judge_does_not_delay_reply_or_survive_stop(self):
        self.gate = asyncio.Event()
        self.monitor.judge = self.delayed
        self.request("Visit the hall.")
        self.monitor.tick()
        self.voice.hear("Nine times seven?", time.monotonic(), False)
        self.voice.look_again()
        await asyncio.wait_for(self.voice.asking, 1)
        self.voice.mouth.say.assert_called_once()
        self.voice.take(await self.voice.events.get())
        self.voice.stop()
        self.gate.set()
        await asyncio.gather(*self.brain.observers)
        self.assertFalse(self.brain.tasks)
        self.assertFalse(self.monitor.open)

    async def test_one_result_promoted_without_consuming_another(self):
        item = self.request()
        other = Call("1","search_web",{},item.at-1,result={"answer": "Tomorrow"})
        result = Call("2","search_web",{},item.at,result={"answer":"63"})
        self.voice.news = [other, result]
        await self.check()
        self.voice.look_again()
        self.assertEqual(self.voice.asked[1], [result])
        self.assertEqual(self.voice.news, [other])
        await self.voice.asking

    async def test_judge_sees_only_heard_prefix(self):
        item = self.request()
        line = Mock(over=True, text="They are under the sofa.")
        line.sounded.return_value = "They are under—"
        item.lines.append(line)
        await self.check()
        self.assertEqual(self.judge.await_args.args[0]["heard"], ["They are under—"])
        self.assertNotIn("sofa", str(self.judge.await_args))

    async def test_hold_suppresses_recovery(self):
        item = self.request("Hang on")
        self.brain.heard[item.at] = item.words
        reply = Reply(item.at, calls=[Call("", "say_nothing", {"reason":"asked_to_wait"}, item.at)])
        self.monitor.replied(reply, (item.at, []))
        await self.check()
        self.judge.assert_not_awaited()

    async def test_no_provider_result_no_intervention(self):
        self.judge.return_value = {}
        self.request()
        await self.check()
        self.assertFalse(self.voice.news)
        self.assertFalse(self.brain.tasks)

    async def test_ten_minutes_of_work_with_interleaved_questions(self):
        # Advance just the monitor clock. Keep one job open across a revision and a log fold.
        clock = self.enterContext(patch("brain.monitor.time"))
        start = time.monotonic()
        clock.monotonic.return_value = start
        job = self.request("Inspect both rooms")
        self.brain.update(job.at, "start", None, job.words, "")
        job.job.status = "working"
        self.monitor.judge = self.judge_progress
        for seconds in range(0, 601, 10):
            clock.monotonic.return_value = start + seconds
            if seconds == 300:
                self.voice.log.clear()
                self.brain.worker = Mock()
                self.brain.update(start+seconds, "revise", 1, "Office only", "")
            if seconds % 30 == 0:
                self.monitor.hear(start+seconds+1, "What's the time?", False)
                clock.monotonic.return_value += 6
            await self.check()
            self.assertEqual(list(self.monitor.open), [job.at])
        self.assertEqual(job.job.request, "Office only")
        self.assertFalse(self.voice.news)
        self.assertEqual(job.job.sources[job.at], "Inspect both rooms")

    async def judge_progress(self, state, questions):
        return WAIT if state.get("job") else DONE

    async def test_answer_in_a_different_reply_invalidates_planned_recovery(self):
        item = self.request("What colour was it?")
        later = self.request("And what shape?")
        await self.check()
        self.assertEqual(item.speech, "answer")
        self.brain.heard[later.at] = later.words
        line = Mock(over=True, text="A red circle.")
        line.sounded.return_value = line.text
        self.monitor.replied(Reply(later.at, lines=[line]), (later.at, []))
        self.assertIsNone(self.monitor.next_result())
        self.assertEqual(self.monitor.snapshot(item)["also_heard"], ["A red circle."])
        self.judge.return_value = DONE
        await self.check()
        self.assertFalse(self.monitor.open)

    async def test_withdrawn_request_overrides_start(self):
        self.judge.return_value = dict(START, owed=("withdrawn", .99))
        self.request("Inspect the hall.")
        latest = self.request("Forget it.")
        self.monitor.open.pop(latest.at)
        await self.check()
        self.assertFalse(self.brain.tasks)
        self.assertFalse(self.monitor.open)

    async def test_unrelated_question_does_not_prevent_inspection(self):
        self.judge.return_value = dict(START, speech=("explain", .9))
        item = self.request("Look to the left and tell me the colour.")
        self.monitor.hear(item.at + 1, "What is nine times seven?", False)
        self.brain.free.clear()
        await self.check()
        self.assertTrue(item.start_pending)
        self.assertIsNone(self.monitor.next_result())
        self.brain.free.set()
        self.monitor.tick()
        self.assertEqual(item.job.request, item.words)
        self.assertEqual(item.job.instructions, [item.words])

    async def test_new_words_invalidate_deferred_start(self):
        self.judge.return_value = START
        self.brain.free.clear()
        item = self.request("Go to the hall.")
        await self.check()
        self.brain.free.set()
        self.monitor.hear(item.at + 1, "Actually, never mind.", False)
        self.judge.return_value = dict(WAIT, owed=("withdrawn", 1))
        await self.check()
        self.assertFalse(self.brain.tasks)

    async def test_pending_finding_cannot_be_replaced_by_a_guess(self):
        item = self.request("Look up and tell me what you see.")
        self.brain.update(item.at, "start", None, item.words, "")
        await self.check()
        self.assertIsNone(self.monitor.next_result())
        self.judge.return_value = dict(WAIT, speech=("delay", .9))
        item.due = 0
        await self.check()
        self.assertIn("ongoing work", self.monitor.next_result().result["now"])

        item.job.status = "done"
        item.job.report = "A blue lamp."
        self.judge.return_value = ANSWER
        await self.check()
        self.assertEqual(self.monitor.next_result().result["findings"], "A blue lamp.")

    async def test_speech_follows_the_choice_even_below_the_physical_threshold(self):
        self.request("Four minutes for tea.")
        self.judge.return_value = dict(ANSWER, speech=("answer", .57))
        await self.check()
        self.assertEqual(self.monitor.next_result().name, "recovery")

    async def test_fragment_cannot_borrow_later_instruction_for_intent(self):
        self.request("So you-")
        self.monitor.hear(time.monotonic(), "Drive home.", False)
        self.voice.log.append(Message("user", "Drive home."))
        self.judge.return_value = WAIT
        await self.check()
        speech, intent = self.judge.await_args_list
        self.assertIn("Drive home.", str(speech))
        self.assertNotIn("Drive home.", str(intent))
        self.assertEqual(intent.args[0]["request"], "So you-")

    async def trip_steps(self, context, choice):
        self.plans.append(json.loads(context[1]["content"]))
        if len(self.plans) == 1:
            yield "call", "navigate_to", {"place": "kitchen"}
        else:
            yield "call", "finish", {"status": "done", "report": "Here."}

    async def test_worker_remembers_position_after_moving(self):
        self.plans = []
        item = self.request("Go to the kitchen and back.")
        self.brain.update(item.at, "start", None, item.words, "")
        self.brain.think = self.trip_steps
        self.brain.act = AsyncMock()
        positions = [{"sources": {"nav": {"stale": False}},
                      "nav": {"map": "home", "localized": True, "pose": {"x": x, "y": 1, "yaw": 0}}}
                     for x in (2, 7)]
        with patch("brain.mind.tools.snapshot", AsyncMock(side_effect=positions)):
            await self.brain.pursue(item.job)
        self.assertEqual(self.plans[1]["starting_position"], {"map": "home", "x": 2, "y": 1, "heading_degrees": 0})
        self.assertIn("x 7", self.plans[1]["where"])

    async def test_cancellation_invalidates_an_inflight_start(self):
        self.gate = asyncio.Event()
        self.monitor.judge = self.delayed
        item = self.request("Inspect the hall.")
        self.monitor.tick()
        self.monitor.hear(item.at + 1, "Forget it.", False)
        self.gate.set()
        await asyncio.gather(*self.brain.observers)
        self.assertFalse(self.brain.tasks)
        self.assertFalse(item.start_pending)

    async def test_conversation_is_eight_messages_of_playback_and_tool_context(self):
        for number in range(9):
            self.voice.log.append(Message("user", f"Turn {number}"))
        line = Mock(text="A red square.", over=True)
        line.sounded.return_value = "A red"
        call = Call("", "look", {"say": "A red square."}, 1)
        self.voice.log.append(Reply(1, lines=[line], calls=[call], thoughts=[{"private": "unused"}]))
        self.request()
        await self.check()
        context = self.judge.await_args_list[0].args[0]["context"]
        self.assertEqual(len(context), 8)
        self.assertEqual(context[0], {"person": "Turn 2"})
        self.assertEqual(context[-1]["bloop"], "A red")
        self.assertNotIn("square", str(context))
        self.assertNotIn("private", str(context))
        self.assertFalse(call.shown_running)

    async def test_go_links_the_description_instead_of_starting_a_second_trip(self):
        description = self.request("Go to the kitchen, look left and come back.")
        self.brain.free.clear()
        self.judge.return_value = START
        await self.check()
        self.assertTrue(description.start_pending)
        go = self.request("Okay, go.")
        self.brain.hearing(go.words, False, go.at)
        self.brain.update(go.at, "start", None, "Kitchen round trip with left inspection", "")
        self.brain.answered(go.at)
        self.monitor.judge = self.link_trip
        await self.check()
        self.assertEqual(list(self.monitor.open), [go.at])
        self.assertEqual(go.job.sources, {description.at: description.words, go.at: "Okay, go."})
        self.assertEqual(go.job.instructions, ["Okay, go."])
        self.brain.complete(go.job, "incomplete", "Blue box. Starting point unknown.")
        await self.check()
        self.assertEqual(len(self.brain.tasks), 1)
        self.assertEqual(go.job.report, "Blue box. Starting point unknown.")

    async def link_trip(self, state, questions):
        if "match" not in questions:
            return WAIT
        self.assertEqual(state["commitments"][0]["goal"], "Kitchen round trip with left inspection")
        self.assertIn("link_1", questions["match"]["criteria"])
        self.assertNotIn("start", questions["match"]["criteria"])
        return dict(WAIT, match=("link_1", .97))

    async def test_finished_job_only_shown_for_matching(self):
        job = self.request("Look left.")
        self.brain.update(job.at, "start", None, job.words, "")
        self.brain.complete(job.job, "done", "Blue box.")
        self.request("What's the time?")
        self.judge.return_value = DONE
        await self.check()
        for call in self.judge.await_args_list:
            if "speech" in call.args[1]:
                self.assertNotIn("commitments", call.args[0])
        state, questions = self.judge.await_args.args
        self.assertEqual(state["commitments"][0]["findings"], "Blue box.")
        self.assertNotIn("amend_1", questions["match"]["criteria"])

    async def inspect_boxes(self, context, choice):
        instructions = json.loads(context[1]["content"])["instructions"]
        if "Check the right box too." not in instructions:
            self.request("Check the right box too.")
            await self.check()
            yield "call", "finish", {"status": "done", "report": "Left only."}
        else:
            yield "call", "finish", {"status": "done", "report": "Left blue, right red."}

    async def add_box(self, state, questions):
        if "match" not in questions:
            return WAIT
        self.assertIn("amend_1", questions["match"]["criteria"])
        return dict(WAIT, match=("amend_1", .96))

    async def test_add_instruction_before_worker_finishes_without_losing_evidence(self):
        item = self.request("Inspect the left box.")
        self.brain.update(item.at, "start", None, item.words, "")
        item.job.status = "working"
        item.job.evidence.append({"finding": "Left blue."})
        self.monitor.judge = self.add_box
        self.brain.think = self.inspect_boxes
        await self.brain.pursue(item.job)
        self.assertEqual(item.job.report, "Left blue, right red.")
        self.assertEqual(item.job.steps, 2)
        self.assertEqual(item.job.instructions, [item.words, "Check the right box too."])
        self.assertEqual(item.job.evidence, [{"finding": "Left blue."}])
        self.assertEqual(len(self.brain.tasks), 1)
        self.assertEqual(list(self.monitor.open), [item.at])

    async def test_cancel_while_checking_retires_job(self):
        self.gate = asyncio.Event()
        self.monitor.judge = self.delayed
        item = self.request("Inspect the room.")
        self.brain.update(item.at, "start", None, item.words, "")
        self.monitor.tick()
        self.brain.update(item.at+1, "cancel", 1, "", "")
        self.gate.set()
        await asyncio.gather(*self.brain.observers)
        self.assertFalse(self.monitor.open)
        self.assertFalse(self.brain.active())
        self.assertIsNone(self.monitor.next_result())
