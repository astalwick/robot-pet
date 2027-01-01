"""Jev's choice of face: when it is asked, what it shows, and when it keeps out of the way. No providers."""
import asyncio
import os
import sys
import time
import unittest
from unittest.mock import AsyncMock, Mock, patch

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(__file__)), "src"))

from brain import face, mind, session
from brain.monitor import Monitor
from voice3.conversation import Call, Conversation, Reply
from voice3.mouth import Line
from voice3.tools import EXPRESSIONS

PROMPT = "Hello.\n\nYour face shows how you feel: set an expression.\n\nGoodbye."


class FaceTest(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.enterContext(patch("voice3.tools.snapshot", AsyncMock(return_value=None)))
        self.show = self.enterContext(patch("voice3.tools.set_expression", AsyncMock(return_value={"ok": True})))
        self.judge = AsyncMock(return_value={"face": ("happy", .7)})
        self.brain = mind.Brain(Mock(), Mock(), Mock())
        self.brain.wheels.busy.return_value = False
        self.brain.monitor = Monitor(self.brain, AsyncMock(return_value={}))
        self.brain.face = face.Face(self.brain, self.judge)
        self.voice = Conversation(asyncio.Queue(), Mock(lines=[], paused=False), self.brain.wheels, Mock(), self.brain.note, [], "")
        self.brain.listen(self.voice)

    async def settle(self):
        await asyncio.gather(*self.brain.observers)

    def moments(self):
        return [call.args[0]["just_happened"] for call in self.judge.await_args_list]

    def test_jev_knows_every_expression(self):
        self.assertEqual(set(face.QUESTION["face"]["criteria"]), {"no_change", *EXPRESSIONS})

    async def test_it_reacts_to_what_the_person_said(self):
        self.voice.hear("Good job, Bloop!", time.monotonic(), False)
        await self.settle()
        self.assertEqual(self.moments(), ["The person said: Good job, Bloop!"])
        self.show.assert_awaited_once_with("happy", face.FACE_SECS, head=True)

    async def test_it_reacts_once_to_a_reply_when_it_begins_to_sound(self):
        line = Line("I found it!", 1)
        self.voice.log.append(Reply(1, [line]))
        self.voice.mouth.lines = [line]
        self.brain.face.tick()
        self.assertFalse(self.brain.observers)
        line.began_at = 2
        self.brain.face.tick()
        self.brain.face.tick()
        await self.settle()
        self.assertEqual(self.moments(), ["Bloop is saying: I found it!"])

    async def test_only_the_eyes_react_during_a_job(self):
        self.brain.update(1, "start", None, "Find the vacuum", "")
        self.brain.report(self.brain.job(1), "The vacuum is here.", "milestone")
        await self.settle()
        self.show.assert_awaited_once_with("happy", face.FACE_SECS, head=False)

    async def test_no_change_doubt_and_failure_leave_the_face_alone(self):
        for answer in ({"face": ("no_change", .9)}, {"face": ("angry", .2)}, {}):
            self.judge.return_value = answer
            self.brain.feel("Something happened")
            await self.settle()
        self.show.assert_not_awaited()

    async def test_only_the_newest_moment_gets_a_face(self):
        answers = asyncio.Queue()

        async def slow(state, questions):
            return await answers.get()

        self.judge.side_effect = slow
        self.brain.feel("first")
        await asyncio.sleep(0)
        self.brain.feel("second")
        answers.put_nowait({"face": ("sad", .9)})
        answers.put_nowait({"face": ("proud", .9)})
        await self.settle()
        self.assertEqual(self.moments(), ["first", "second"])
        self.show.assert_awaited_once_with("proud", face.FACE_SECS, head=True)

    async def test_a_face_the_person_asked_for_is_kept_until_its_time_is_up(self):
        with patch("voice3.tools.run", AsyncMock(return_value={"ok": True})):
            self.voice.start(Reply(1), Call("", "set_expression", dict(say="", name="angry", seconds=20), 1))
            self.brain.feel("The person laughed")
            await self.settle()
            self.judge.assert_not_awaited()
            self.brain.face.until = 0
            self.brain.feel("The person laughed")
            await self.settle()
        self.judge.assert_awaited_once()

    async def test_a_face_asked_for_while_jev_was_choosing_wins(self):
        async def choosing(state, questions):
            self.brain.face.showing("angry", 20, asked=True)
            return {"face": ("happy", .9)}

        self.judge.side_effect = choosing
        self.brain.feel("Something happened")
        await self.settle()
        self.show.assert_not_awaited()

    async def test_luna_is_told_the_face_moves_by_itself(self):
        self.voice.prompt = PROMPT
        session.brief(self.voice)
        self.assertIn(mind.FACE, self.voice.prompt)
        self.assertNotIn("Your face shows", self.voice.prompt)

    async def test_a_failed_choice_is_recorded_but_not_announced(self):
        note = Mock()

        async def judge(client, key, note, state, questions):
            note("judgment_failed", reason="timeout")
            return {}

        with patch.dict(os.environ, JEV_API_KEY="key"), patch("brain.session.attention.judge", judge):
            brain = session.create("monitor", note)
            await brain.face.judge({}, face.QUESTION)
        await brain.jev_client.aclose()
        note.assert_called_once_with("face_judgment_failed", reason="timeout")
