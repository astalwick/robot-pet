import asyncio
import os
import sys
import time
import unittest
from unittest.mock import AsyncMock, Mock, patch

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(__file__)), "src"))

from brain.mind import Brain
from voice3.conversation import Call, Conversation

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

    async def test_advice_reaches_conversation_before_reply_and_cannot_release_work(self):
        voice = Conversation(asyncio.Queue(), Mock(lines=[], paused=False), self.brain.wheels, self.think, self.note, [], "")
        self.brain.listen(voice)
        self.brain.judge = AsyncMock(return_value={"commitment": ("report", .92), "reaction": ("still", .95)})
        self.brain.hearing("Tell me at the end.", False, 2)
        advice = await self.brain.advice(2)
        self.assertIn('"commitment": "report"', advice)
        self.assertNotIn("reaction", advice)
        self.assertFalse(self.brain.free.is_set())
        self.brain.answered(2)
        self.assertTrue(self.brain.free.is_set())
        self.assertIsNone(await self.brain.advice(2))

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

    async def test_session_can_end_while_the_brain_remembers_and_notices(self):
        first = Conversation(asyncio.Queue(), Mock(), self.brain.wheels, self.think, self.note, [], "")
        self.brain.listen(first)
        await self.start_job()
        job = self.brain.tasks[0]
        job.evidence.append({"finding": "blue"})
        self.brain.detach()
        with self.assertRaises(asyncio.CancelledError):
            await self.brain.worker
        self.brain.observe_body({"motor_battery": {"percent_estimate": 23}})
        later = Conversation(asyncio.Queue(), Mock(), self.brain.wheels, self.think, self.note, [], "")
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
        voice = Conversation(asyncio.Queue(), Mock(), self.brain.wheels, self.think, self.note, [], "")
        self.brain.listen(voice)
        await self.start_job()
        voice.hear_partial("Stop!", True)
        self.brain.wheels.halt.assert_called_once()
        self.assertEqual(self.brain.active(), [])
        self.assertFalse(self.brain.pending)

    async def test_judge_timeout_leaves_the_words_for_luna(self):
        voice = Conversation(asyncio.Queue(), Mock(lines=[], paused=False), self.brain.wheels, self.think, self.note, [], "")
        self.brain.listen(voice)
        self.brain.judge = AsyncMock(side_effect=TimeoutError)
        voice.hear("Office instead.", 2, False)
        self.assertIsNone(await self.brain.advice(2))
        self.assertIn("Office instead.", voice.log[-1].text)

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
