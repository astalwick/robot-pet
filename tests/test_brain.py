import asyncio
import os
import sys
import time
import unittest
from unittest.mock import AsyncMock, Mock, patch

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(__file__)), "src"))

from brain.mind import Brain
from voice3.conversation import Call, Conversation, Reply
from voice3.mouth import ALARM, Mouth

FINISHED = ("call", "finish", {"status": "done", "report": "Blue on the left."}, "end")


class BrainTest(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.enterContext(patch("brain.mind.tools.snapshot", AsyncMock(return_value=None)))
        self.act = self.enterContext(patch("brain.mind.tools.run", AsyncMock(return_value={"ok": True})))
        self.plan = asyncio.Queue()
        self.thinking = asyncio.Event()
        self.waiting = asyncio.Event()
        self.note = Mock()
        self.brain = Brain(Mock(), self.think, self.note)
        self.brain.wheels.busy.return_value = False

    async def think(self, context, choice):
        self.thinking.set()
        yield await self.plan.get()
        self.waiting.set()

    async def start_job(self):
        self.brain.update(1, "start", None, "Inspect the kitchen", "")
        self.loop_task = asyncio.create_task(self.brain.run())
        self.addAsyncCleanup(self.shutdown)
        await asyncio.wait_for(self.thinking.wait(), 2)

    async def shutdown(self):
        self.loop_task.cancel()
        with self.assertRaises(asyncio.CancelledError):
            await self.loop_task

    async def test_cancel_and_replace_in_one_turn(self):
        self.brain.hearing("Go to the kitchen.", False, 1)
        self.brain.update(1, "start", None, "Go to the kitchen.", "")
        self.brain.answered(1)
        self.brain.hearing("Forget the kitchen, inspect the hall.", False, 2)
        self.brain.update(2, "cancel", 1, "", "")
        result = self.brain.update(2, "start", None, "Inspect the hall.", "")
        self.brain.answered(2)
        self.assertEqual(result["number"], 2)
        first, second = self.brain.tasks
        self.assertEqual((first.status, second.status), ("cancelled", "pending"))
        self.assertEqual(second.instructions, ["Inspect the hall."])

    async def test_same_turn_queue_and_replay(self):
        self.brain.hearing("Inspect the kitchen, then the hall.", False, 1)
        for _ in range(2):
            first = self.brain.update(1, "start", None, "Inspect the kitchen.", "")
            second = self.brain.update(1, "queue", first["number"], "Inspect the hall.", "")
            self.assertEqual((first["number"], second["number"]), (1, 2))
        self.brain.answered(1)
        self.assertEqual([job.request for job in self.brain.tasks],
                         ["Inspect the kitchen.", "Inspect the hall."])
        self.assertEqual(self.brain.tasks[1].instructions, ["Inspect the hall."])

    async def test_paused_job_does_not_own_the_body(self):
        self.brain.update(1, "start", None, "Check kitchen", "")
        self.brain.update(2, "pause", 1, "", "")
        result = self.brain.update(3, "start", None, "Inspect hall", "")
        self.assertTrue(result["ok"])
        self.assertFalse(self.brain.update(4, "resume", 1, "", "")["ok"])
        self.assertEqual([job.status for job in self.brain.tasks], ["paused", "pending"])

    async def test_cancel_running_job_and_replace_in_one_reply(self):
        voice = Conversation(asyncio.Queue(), Mock(lines=[]), self.brain.wheels, self.think, self.note, [], "")
        self.brain.listen(voice)
        await self.start_job()
        self.brain.wheels.busy.return_value = True
        self.brain.hearing("Cancel that and go to the hall", False, 2)
        reply = Reply(2)
        for action, number, request in [("cancel", 1, ""), ("start", None, "Inspect hall")]:
            voice.start(reply, Call(action, "task", dict(action=action, number=number, request=request, say=""), 2))
        self.assertEqual([call.result["number"] for call in reply.calls], [1, 2])
        self.brain.wheels.halt.assert_called_once()
        with self.assertRaises(asyncio.CancelledError):
            await self.brain.worker
        self.brain.answered(2)
        self.plan.put_nowait(("call", "move", {"distance_meters": 1}))
        self.plan.put_nowait(FINISHED)
        await asyncio.wait_for(self.waiting.wait(), 2)
        await self.brain.worker
        self.assertGreater(self.act.await_args.args[1], self.brain.wheels.halt.call_args.args[0])

    async def test_confirmation_cannot_duplicate_rescued_trip(self):
        started = self.brain.update(1, "start", None, "Go to the kitchen and back.", "")
        self.brain.hearing("Okay, go.", False, 2)
        duplicate = self.brain.update(2, "start", None, "Make the round trip to the kitchen.", "")
        self.assertFalse(duplicate["ok"])
        self.assertEqual(len(self.brain.tasks), 1)
        self.assertEqual(duplicate["tasks"][0]["number"], started["number"])
        self.brain.answered(2)
        queued = self.brain.update(3, "queue", started["number"], "Inspect the hall.", "")
        self.assertEqual(queued["number"], 2)

    async def test_one_request_cannot_launch_twice_after_completion(self):
        self.brain.update(1, "start", None, "Look left.", "")
        self.brain.complete(self.brain.tasks[0], "done", "Blue.")
        self.brain.update(1, "start", None, "Inspect the left side.", "")
        self.assertEqual(len(self.brain.tasks), 1)

    async def test_timer_speaks_without_waiting_for_model_or_losing_queued_story(self):
        mouth = Mouth(Mock(), Mock())
        voice = Conversation(asyncio.Queue(), mouth, self.brain.wheels, self.think, self.note, [], "")
        self.brain.listen(voice)
        story = mouth.say("Then the fox came home.", 1)
        voice.timers.append({"note": "Ten seconds left!", "rings_at": time.time() - 1})
        voice.look_again()
        self.assertIsNone(voice.asking)
        self.assertEqual(mouth.lines[0].priority, ALARM)
        self.assertEqual(mouth.lines[0].text, "Ten seconds left!")
        self.assertIs(mouth.lines[1], story)
        self.assertFalse(voice.timers)

    async def test_result_overtakes_queued_chatter_and_lookup(self):
        mouth = Mouth(Mock(), Mock())
        voice = Conversation(asyncio.Queue(), mouth, self.brain.wheels, self.think, self.note, [], "")
        self.brain.listen(voice)
        story = mouth.say("More story.", 1)
        voice.log.append(Reply(1, lines=[story]))
        self.assertIn("Already queued", voice.render()[-1]["content"])
        lookup = Call("1", "search_web", {}, 1, result={"answer": "Tomorrow"})
        voice.news.append(lookup)
        self.brain.update(2, "start", None, "Hold the pose.", "")
        self.brain.complete(self.brain.tasks[0], "done", "Twenty seconds are up.")
        self.brain.deliver()
        self.plan.put_nowait(("sentence", "Time's up."))
        voice.look_again()
        await voice.asking
        self.assertEqual(voice.asked[1][0].name, "task_result")
        self.assertEqual(voice.news, [lookup])
        self.assertEqual(mouth.lines[0].text, "Time's up.")
        self.assertIs(mouth.lines[1], story)

    async def test_new_words_and_a_completed_job_get_one_reply(self):
        mouth = Mouth(Mock(), Mock())
        voice = Conversation(asyncio.Queue(), mouth, self.brain.wheels, self.think, self.note, [], "")
        self.brain.listen(voice)
        self.brain.update(1, "start", None, "Find the cone.", "")
        self.brain.complete(self.brain.tasks[0], "done", "Green cone.")
        self.brain.deliver()
        voice.hear("What's nine plus five?", time.monotonic(), False)
        self.plan.put_nowait(("sentence", "Green cone. Fourteen."))
        voice.look_again()
        await voice.asking
        voice.take(await voice.events.get())
        self.assertTrue(self.brain.free.is_set())
        self.assertIsNone(voice.unseen_at)
        self.assertFalse(voice.news)
        self.assertEqual([line.text for line in mouth.lines], ["Green cone. Fourteen."])

    async def test_milestone_does_not_wait_for_talker_and_precedes_finish(self):
        voice = Conversation(asyncio.Queue(), Mock(lines=[]), self.brain.wheels, self.think, self.note, [], "")
        self.brain.listen(voice)
        await self.start_job()
        self.plan.put_nowait(("call", "tell", {"finding": "At the door."}))
        self.plan.put_nowait(("call", "look", {}))
        self.plan.put_nowait(FINISHED)
        await self.brain.worker
        self.act.assert_awaited_once()
        self.assertEqual(self.act.await_args.args[2], "look")
        self.brain.deliver()
        self.assertEqual(voice.news.pop().result["report_type"], "milestone")
        self.brain.deliver()
        self.assertEqual(voice.news.pop().result["report_type"], "final")

    async def test_due_work_waits_for_hearing_and_never_uses_current_words(self):
        voice = Conversation(asyncio.Queue(), Mock(lines=[]), self.brain.wheels, self.think, self.note, [], "")
        self.brain.listen(voice)
        voice.start(Reply(1), Call("1", "schedule_task", {"seconds": 0, "request": "Check stove"}, 1))
        voice.connected = False
        voice.look_again()
        self.assertFalse(self.brain.tasks)
        self.brain.hearing("How is Sam?", False, 2)
        voice.take(("ready",))
        voice.look_again()
        voice.look_again()
        self.assertFalse(voice.timers)
        self.assertEqual([job.instructions for job in self.brain.tasks], [["Check stove"]])

    async def test_stop_preserves_reminders_but_drops_scheduled_motion(self):
        voice = Conversation(asyncio.Queue(), Mock(lines=[]), self.brain.wheels, self.think, self.note, [], "")
        self.brain.listen(voice)
        voice.start(Reply(1), Call("1", "schedule_task", {"seconds": 10, "request": "Drive"}, 1))
        voice.timers.append({"note": "Tea", "rings_at": time.time() + 2})
        voice.stop()
        self.assertEqual([timer["note"] for timer in voice.timers], ["Tea"])

    async def test_due_job_cannot_displace_an_active_trip(self):
        voice = Conversation(asyncio.Queue(), Mock(lines=[]), self.brain.wheels, self.think, self.note, [], "")
        self.brain.listen(voice)
        self.brain.update(1, "start", None, "Drive", "")
        voice.start(Reply(2), Call("2", "schedule_task", {"seconds": 0, "request": "Look"}, 2))
        voice.look_again()
        self.assertEqual([task.status for task in self.brain.tasks], ["pending", "paused"])
        self.brain.complete(self.brain.job(1), "done", "Arrived")
        self.assertIsNone(self.brain.next_job())

    async def test_detach_carries_only_the_heard_part_of_a_report(self):
        brain = self.brain
        first = Conversation(asyncio.Queue(), Mock(lines=[]), brain.wheels, self.think, self.note, [], "")
        brain.listen(first)
        brain.update(1, "start", None, "Look", "")
        brain.complete(brain.job(1), "done", "Blue bag on the left")
        brain.deliver()
        line = Mock(over=True, text="Blue bag on the left")
        line.sounded.return_value = "Blue bag—"
        brain.delivering.append(([first.news.pop()], [line]))
        brain.detach()
        later = Conversation(asyncio.Queue(), Mock(lines=[]), Mock(), self.think, self.note, [], "")
        brain.listen(later)
        brain.deliver()
        self.assertEqual(len(later.news), 1)
        self.assertEqual(later.news[0].result["already_heard"], ["Blue bag—"])

    async def test_hold_cue_does_not_wait_for_worker_finish(self):
        mouth = Mouth(Mock(), Mock())
        voice = Conversation(asyncio.Queue(), mouth, self.brain.wheels, self.think, self.note, [], "")
        self.brain.listen(voice)
        self.brain.update(1, "start", None, "Hold the pose.", "")
        task = self.brain.tasks[0]
        await self.brain.act(task, "wait", {"seconds": 20, "cue": "Time's up."})
        self.assertEqual(mouth.lines[0].text, "Time's up.")
        self.assertEqual(mouth.lines[0].priority, ALARM)
        self.brain.complete(task, "done", "Hold complete.")
        self.brain.deliver()
        self.assertEqual(voice.news[0].result["already_announced"], ["Time's up."])

    async def test_two_transcript_parts_can_only_add_the_instruction_once(self):
        self.brain.monitor = Mock()
        self.brain.update(1, "start", None, "Take the pose.", "")
        self.brain.hearing("Hold for 20 seconds.", False, 2)
        self.brain.hearing("I want to see it.", False, 3)
        self.brain.update(3, "report", 1, "Tell me at the end.", "")
        task = self.brain.tasks[0]
        self.brain.associate(task, "amend", 2, "Hold for 20 seconds.")
        self.assertEqual(task.instructions.count("Hold for 20 seconds."), 1)

    async def test_paused_chain_yields_body_then_propagates_failure(self):
        brain = self.brain
        brain.update(1, "start", None, "Drive", "")
        brain.update(1, "queue", None, "Inspect", "")
        brain.update(2, "queue", 2, "Return", "")
        brain.update(3, "pause", 1, "", "")
        self.assertFalse(brain.occupied())
        brain.update(4, "start", None, "Look", "")
        self.assertEqual(brain.next_job().number, 4)
        brain.complete(brain.tasks[3], "done", "Looked")
        brain.update(5, "resume", 1, "", "")
        self.assertEqual(brain.next_job().number, 1)
        brain.complete(brain.tasks[0], "incomplete", "Blocked")
        self.assertIsNone(brain.next_job())
        self.assertEqual([task.status for task in brain.tasks], ["incomplete"] * 3 + ["done"])
        self.assertEqual([job.number for job, _ in brain.pending], [4, 1, 2, 3])

    async def test_independent_errand_after_failed_trip(self):
        self.brain.update(1, "start", None, "Drive", "")
        self.brain.update(2, "queue_always", 1, "Look left", "")
        self.brain.complete(self.brain.tasks[0], "incomplete", "Blocked")
        self.assertEqual(self.brain.next_job().request, "Look left")

    async def interrupted_stream(self, context, choice):
        self.thinking.set()
        yield "call", "move", {"distance_meters": 1}
        if self.failures:
            self.failures -= 1
            raise TimeoutError()

    async def test_partial_plans_are_never_executed(self):
        self.failures = 2
        self.brain.think = self.interrupted_stream
        await self.start_job()
        await self.brain.worker
        self.assertEqual(self.failures, 0)
        self.act.assert_not_awaited()
        self.assertEqual(self.brain.tasks[0].status, "incomplete")

    async def retry_stream(self, context, choice):
        if self.failures:
            async for piece in self.interrupted_stream(context, choice):
                yield piece
        yield FINISHED

    async def test_failed_plan_retries_without_replaying_partial_calls(self):
        self.failures = 1
        self.brain.think = self.retry_stream
        await self.start_job()
        await self.brain.worker
        self.act.assert_not_awaited()
        self.assertEqual(self.brain.tasks[0].status, "done")

    async def test_queue_time_and_navigation_do_not_consume_planning_budget(self):
        clock = self.enterContext(patch("brain.mind.time"))
        clock.monotonic.return_value = 10
        self.brain.max_minutes = 1
        self.brain.update(1, "start", None, "Drive", "")
        task = self.brain.tasks[0]
        clock.monotonic.return_value = 1000
        self.plan.put_nowait(("call", "navigate_to", {"place": "hall"}))
        self.plan.put_nowait(FINISHED)
        self.act.side_effect = self.long_trip
        self.clock = clock
        await self.brain.pursue(task)
        self.assertEqual(task.status, "done")
        self.assertEqual(task.elapsed, 0)

    async def long_trip(self, *args):
        self.clock.monotonic.return_value += 100
        return {"ok": True}

    async def test_work_without_conversation(self):
        await self.start_job()
        self.plan.put_nowait(FINISHED)
        await self.brain.worker
        self.assertEqual(self.brain.tasks[0].report, "Blue on the left.")
        self.assertEqual(len(self.brain.pending), 1)

    async def test_revision_drops_old_action_and_preserves_evidence(self):
        await self.start_job()
        task = self.brain.tasks[0]
        task.evidence.append({"finding": "blue"})
        self.brain.hearing("office instead", False, 2)
        self.plan.put_nowait(("call", "navigate_to", {"place": "kitchen"}, "trip"))
        await self.waiting.wait()
        previous = self.brain.worker
        self.brain.update(2, "revise", 1, "Go to the office", "")
        self.brain.answered(2)
        with self.assertRaises(asyncio.CancelledError):
            await previous
        self.act.assert_not_awaited()
        self.assertEqual(task.evidence[0]["finding"], "blue")
        self.assertEqual(task.request, "Go to the office")

    async def test_no_decision_keeps_the_computed_step(self):
        await self.start_job()
        self.brain.hearing("How are you?", False, 2)
        self.plan.put_nowait(FINISHED)
        await self.waiting.wait()
        self.assertFalse(self.brain.worker.done())
        self.brain.answered(2)
        await self.brain.worker
        self.assertEqual(self.brain.tasks[0].steps, 1)

    async def test_observation_before_anyone_speaks(self):
        for percent in (76, 7, 7):
            self.brain.observe_body({"motor_battery": {"percent_estimate": percent}})
        await asyncio.gather(*self.brain.observers)
        self.assertEqual(self.brain.physical["battery"], 7)
        self.assertEqual(len(self.brain.pending), 1)

    async def test_hearing_loss_pauses_once_and_stop_cancels(self):
        voice = Conversation(asyncio.Queue(), Mock(lines=[], paused=False), self.brain.wheels, self.think, self.note, [], "")
        self.brain.listen(voice)
        await self.start_job()
        voice.take(("deaf",))
        voice.take(("deaf",))
        self.brain.wheels.halt.assert_called_once()
        self.assertEqual(self.brain.tasks[0].status, "paused")
        self.brain.deliver()
        self.assertFalse(voice.unseen_at)
        voice.take(("ready",))
        voice.take(("ready",))
        self.brain.deliver()
        self.assertTrue(voice.unseen_at)
        self.assertFalse(self.brain.pending)
        self.assertFalse(self.brain.occupied())
        voice.stop()
        self.assertFalse(self.brain.active())

    async def test_old_chat_expires_but_report_and_paused_evidence_survive(self):
        brain = self.brain
        voice = Conversation(asyncio.Queue(), Mock(lines=[]), brain.wheels, self.think, self.note, [], "")
        brain.listen(voice)
        for i in range(1, 6):
            brain.update(i, "start", None, "Look", "")
            brain.complete(brain.job(i), "done", "Blue")
            brain.deliver()
            if i < 5:
                voice.news.clear()
        brain.update(6, "start", None, "Find ball", "")
        brain.job(6).evidence.append({"pictures": [2]})
        brain.pictures.update({1: [], 2: []})
        brain.detach()
        brain.expire_chat()
        self.assertIsNone(brain.job(1))
        self.assertEqual(list(brain.pictures), [2])
        later = Conversation(asyncio.Queue(), Mock(lines=[]), Mock(), self.think, self.note, [], "")
        brain.listen(later)
        brain.deliver()
        self.assertEqual([call.result["number"] for call in later.news], [5])
        self.assertEqual(brain.update(7, "start", None, "Look left", "")["number"], 7)

    async def test_session_can_end_while_the_brain_remembers_and_notices(self):
        first = Conversation(asyncio.Queue(), Mock(lines=[], paused=False), self.brain.wheels, self.think, self.note, [], "")
        self.brain.listen(first)
        await self.start_job()
        job = self.brain.tasks[0]
        job.evidence.append({"finding": "blue"})
        self.brain.detach()
        with self.assertRaises(asyncio.CancelledError):
            await self.brain.worker
        self.brain.observe_body({"motor_battery": {"percent_estimate": 23}})
        later = Conversation(asyncio.Queue(), Mock(lines=[], paused=False), self.brain.wheels, self.think, self.note, [], "")
        self.brain.listen(later)
        self.assertEqual(self.brain.state()["physical"]["battery"], 23)
        self.assertEqual(self.brain.active()[0].status, "paused")
        self.assertEqual(self.brain.active()[0].evidence, [{"finding": "blue"}])
        self.assertEqual(self.brain.active()[0].request, "Inspect the kitchen")

    async def test_answer_during_thinking_then_resume_same_plan(self):
        mouth = Mock(lines=[], paused=False)
        answered = asyncio.Event()

        async def talk(context, choice):
            yield "sentence", "Fifty-six."
            answered.set()

        voice = Conversation(asyncio.Queue(), mouth, self.brain.wheels, talk, self.note, [], "")
        self.brain.listen(voice)
        await self.start_job()
        voice.hear("Seven times eight?", time.monotonic(), False)
        voice.look_again()
        await asyncio.wait_for(answered.wait(), 2)
        mouth.say.assert_called_once()
        self.assertFalse(self.brain.worker.done())
        voice.take(await voice.events.get())
        self.plan.put_nowait(FINISHED)
        await self.brain.worker
        self.assertEqual(self.brain.tasks[0].steps, 1)

    async def test_new_question_does_not_consume_a_lookup_result(self):
        voice = Conversation(asyncio.Queue(), Mock(lines=[], paused=False), self.brain.wheels, self.think, self.note, [], "")
        self.brain.listen(voice)
        lookup = Call("1", "search_web", {}, time.monotonic(), result={"answer": "Tomorrow"})
        voice.news.append(lookup)
        voice.hear("How are you?", time.monotonic(), False)
        voice.look_again()
        self.assertEqual(voice.news, [lookup])
        self.assertEqual(voice.asked[1], [])
        voice.end()

    async def test_stop_during_work_also_retires_the_intention(self):
        voice = Conversation(asyncio.Queue(), Mock(lines=[], paused=False), self.brain.wheels, self.think, self.note, [], "")
        self.brain.listen(voice)
        await self.start_job()
        voice.hear_partial("Stop!", True)
        self.brain.wheels.halt.assert_called_once()
        self.assertEqual(self.brain.active(), [])
        self.assertFalse(self.brain.pending)

    async def test_reporting_followup_preserves_the_worker_and_exact_words(self):
        await self.start_job()
        worker = self.brain.worker
        self.brain.hearing("Only tell me about red objects.", False, 2)
        self.brain.update(2, "report", 1, "red things", "")
        self.brain.answered(2)
        self.plan.put_nowait(FINISHED)
        await worker
        task = self.brain.tasks[0]
        self.assertEqual(task.instructions[-1], "Only tell me about red objects.")
        self.assertEqual(task.steps, 1)
        self.brain.wheels.halt.assert_not_called()

    async def test_interruption_requeues_result_once_and_stop_clears_it(self):
        voice = Conversation(asyncio.Queue(), Mock(lines=[], paused=False), self.brain.wheels, self.think, self.note, [], "")
        self.brain.listen(voice)
        lookup = Call("1", "search_web", {}, 1, result={"answer": "Tomorrow"})
        line = Mock(over=True, text="It will rain tomorrow.")
        line.sounded.return_value = "It will—"
        self.brain.delivering.append(([lookup], [line]))
        self.brain.deliver()
        self.brain.deliver()
        self.assertEqual(voice.news, [lookup])
        voice.stop()
        self.assertFalse(voice.news)
