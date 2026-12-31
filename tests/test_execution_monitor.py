"""Independent execution, playback, late decisions and lifecycle. No providers."""
import asyncio
import time
import unittest
from unittest.mock import AsyncMock, Mock, patch

from brain.mind import Brain
from brain.monitor import Monitor
from voice3.conversation import Call, Conversation, Reply

ANSWER = dict(owed=("answer", .97), progress=("missing", .95), work=("leave", 1), speech=("answer", .96))
START = dict(ANSWER, owed=("both", .93), work=("start", .98), speech=("quiet", 1))
FAIL = dict(START, progress=("blocked", .99), work=("replan", .97), speech=("explain", .99))
WAIT = dict(START, progress=("wait", .97), work=("leave", 1))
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

    async def test_question_reopened_without_repeating_tools(self):
        item = self.request()
        item.calls.append(Call("a", "move_eyes", {}, item.at, result={"ok": True}))
        await self.check()
        self.voice.look_again()
        self.assertEqual([call.name for call in self.voice.asked[1]], ["recovery"])
        await self.voice.asking
        self.voice.take(await self.voice.events.get())
        self.voice.mouth.say.assert_called_once_with("Sixty-three.", item.at)
        self.assertTrue(item.spoke)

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

    async def test_shadow_and_uncertain_start_never_move(self):
        self.monitor.observe_only = True
        self.judge.return_value = START
        item = self.request("Inspect.")
        await self.check()
        self.monitor.observe_only = False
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
        self.assertFalse(item.reconsider)

    async def test_failed_goal_wakes_speaker_and_rejects_only_unchanged_attempt(self):
        item = self.request("Go to the kitchen.")
        self.brain.update(item.at, "start", None, item.words, "")
        item.job.status = "working"
        item.job.evidence.append({"action": "navigate_to", "arguments": {"place": "kitchen"},
                                  "result": {"ok": True, "goal": {"state": "failed"}}})
        self.judge.return_value = FAIL
        await self.check()
        self.assertEqual(self.monitor.next_result().result["request"], item.words)
        self.assertTrue(self.monitor.reconsider(item.job, [("navigate_to", {"place":"kitchen"})]))
        self.assertFalse(self.monitor.reconsider(item.job, [("navigate_to", {"place":"kitchen"})]))

    async def test_changed_evidence_invalidates_retry_and_announcement(self):
        item = self.request("Go home.")
        self.brain.update(item.at, "start", None, item.words, "")
        item.job.status = "working"
        self.judge.return_value = FAIL
        self.monitor.tick()
        await asyncio.gather(*self.brain.observers)
        item.job.evidence.append({"action":"navigate_to", "arguments":{}, "result":{"ok":True}})
        self.assertFalse(self.monitor.reconsider(item.job, [("navigate_to", {})]))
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
        other = Call("1","task_result",{},item.at-1,result={"number": 2})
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
        self.assertEqual(len(self.monitor.context), 4)

    async def judge_progress(self, state, questions):
        return WAIT if state["job"] else DONE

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

    async def test_later_cancellation_never_restarts_the_previous_request(self):
        self.judge.return_value = START
        self.request("Inspect the hall.")
        latest = self.request("Forget it.")
        self.monitor.open.pop(latest.at)
        await self.check()
        self.assertFalse(self.brain.tasks)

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
