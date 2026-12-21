"""The conversation: one loop that hears the person and never waits for the robot.

The conversation is continuous. Requests are independent. Speech is
interruptible. Work produces new information. The model decides what to do
with it.

Every request gets its own chain of model calls and runs to its end. The loop
only starts things, ends speech, and halts the wheels. Anything slow runs in a
task of its own and comes back as an event. What the person says and hears
goes into one record, in the order it happened, and every chain is told what
it missed before it speaks again.
"""

from __future__ import annotations

import asyncio
import math
from dataclasses import dataclass, field

from lib.log import setup_logging
from voice2 import words

log = setup_logging("robot-voice2")

DRAFTS = True          # start thinking on words that have not been confirmed yet
SETTLE_SECS = 0.3      # a partial unchanged for this long is acted on
CONTEXT_ENTRIES = 40   # how much of the record a new request is told

CATCH_UP = (
    "While you were working, this happened. Anything asked here is being handled by its own request: "
    "use it only to decide what you say."
)


@dataclass(eq=False)
class Request:
    """One thing the person asked for, and the work and speech that came of it."""

    heard_at: float
    text: str
    confirmed: asyncio.Event = field(default_factory=asyncio.Event, repr=False)  # set when the words are final
    piece: int = 0                  # its speech comes in pieces: each model call after the first starts a new one,
                                    # and so does a hosted search finishing part-way through a call
    speaks_from: float = 0          # pieces before this one are left unsaid
    seen: int = 0                   # how much of the record its chain has been told
    chain_id: str | None = None     # where its next model call picks up
    unsent: list[dict] = field(default_factory=list)    # tool results that call still has to be given
    task: asyncio.Task | None = field(default=None, repr=False)  # its chain, thinking


class Conversation:
    def __init__(self, events: asyncio.Queue, speaker, wheels, think) -> None:
        self.events = events
        self.speaker = speaker
        self.wheels = wheels
        self.think = think      # think(request, model_input) runs the request's chain until the model is done
        self.record = speaker.record    # one record of the room: the person's words are written here, the robot's in the speaker
        self.requests: list[Request] = []                   # confirmed, oldest first: one conversation is one session
        self.news: list[tuple[Request, str]] = []           # work that ended while the person was speaking
        self.draft: Request | None = None                   # started on words that are not final yet
        self.settling: asyncio.TimerHandle | None = None    # fires when a partial stops changing

    async def run(self) -> None:
        """The one loop. Every handler below is a plain function: none of them can wait."""
        while True:
            event, *details = await self.events.get()
            log.info("%s %s", event, details)
            match event:
                case "partial":
                    self.on_partial(*details)
                case "settled":
                    self.on_settled(*details)
                case "commit":
                    self.on_commit(*details)
                case "lost_input":
                    self.on_lost_input()
                case "work_ended":
                    self.on_work_ended(*details)

    def on_partial(self, text: str, heard_at: float) -> None:
        """The person is part-way through saying something. The robot stops talking for them."""
        self.speaker.person_started()
        if words.is_quiet(text):
            self.quiet()
        elif words.is_stop(text):   # at once, though it may yet turn into "stop talking"
            self.halt(heard_at)
        elif self.speaker.playing and words.talks_over(text):
            self.cut_off()
        if self.draft and not words.same_words(self.draft.text, text):
            self.drop_draft()
        if self.settling:
            self.settling.cancel()
        self.settling = asyncio.get_running_loop().call_later(
            SETTLE_SECS, self.events.put_nowait, ("settled", text, heard_at)
        )

    def on_settled(self, text: str, heard_at: float) -> None:
        """The partial has stopped changing. Act on it without waiting for the commit."""
        if not self.speaker.person_speaking:
            return      # the commit got here first
        if DRAFTS and not self.draft and not words.is_stop(text) and not words.is_quiet(text):
            self.draft = self.start(text, heard_at)

    def on_commit(self, text: str, heard_at: float) -> None:
        """The words are final."""
        self.speaker.person_started()   # words can arrive as a commit alone
        if self.draft and not words.same_words(self.draft.text, text):
            self.drop_draft()
        if words.is_stop(text):
            self.halt(heard_at)
            self.record.append(f"Person: {text}")
        elif words.is_quiet(text):
            self.quiet()
            self.record.append(f"Person: {text}")
        else:
            if self.speaker.playing and words.talks_over(text):
                self.cut_off()
            request = self.draft or self.start(text, heard_at)
            self.draft = None
            if request.seen == len(self.record):    # nothing happened since it started, and its own words are not news to it
                request.seen += 1
            self.record.append(f"Person: {text}")
            self.requests.append(request)
            request.confirmed.set()
        self.person_done()

    def on_lost_input(self) -> None:
        """The words never arrived."""
        if self.draft:
            self.drop_draft()
        self.person_done()

    def on_work_ended(self, request: Request, outcome: str, by_person: bool) -> None:
        """Work that ended by itself goes back to its chain. Work the person ended is only recorded."""
        self.record.append(f"[{outcome}, for “{request.text}”]")
        if not by_person:
            self.news.append((request, outcome))
            if not self.speaker.person_speaking:
                self.pass_on_news()

    def pass_on_news(self) -> None:
        """News waits until the person has finished speaking, so the model hears what they said first."""
        for request, outcome in self.news:
            request.task = asyncio.create_task(self.report(request, request.task, outcome))
        self.news.clear()

    def start(self, text: str, heard_at: float) -> Request:
        """Begin a request on a chain of its own. Nothing said later cancels it."""
        request = Request(heard_at, text, seen=len(self.record))
        request.task = asyncio.create_task(self.think(request, self.input_for(request)))
        return request

    async def report(self, request: Request, earlier: asyncio.Task, outcome: str) -> None:
        """Take news back to the chain that started the work. The model decides whether to say anything."""
        await asyncio.wait([earlier])
        news = f"Your work ended: {outcome}. Tell the person briefly if they would want to know. Otherwise call stay_quiet."
        await self.think(request, self.catch_up(request) + [{"role": "system", "content": news}])

    def input_for(self, request: Request) -> list[dict]:
        """What a new chain is told: the conversation so far, what is still under way, and the new words."""
        context = "The conversation so far, oldest first:\n" + ("\n".join(self.record[-CONTEXT_ENTRIES:]) or "Nothing yet.")
        under_way = [f"“{earlier.text}”" for earlier in self.requests if not earlier.task.done() or self.wheels.working_for is earlier]
        if under_way:
            context += "\nStill under way: " + ", ".join(under_way)
        return [{"role": "system", "content": context}, {"role": "user", "content": request.text}]

    def catch_up(self, request: Request) -> list[dict]:
        """Called before every model call after a request's first: what its chain missed, as context.

        A chain that has caught up starts a new piece of speech, which may be said even if
        the person talked over or quieted the last one. A request heard before a stop stays silent.
        """
        missed = self.record[request.seen:]
        request.seen = len(self.record)
        request.piece += 1
        if request.speaks_from == math.inf and request.heard_at > self.wheels.stopped_at:
            request.speaks_from = request.piece     # a quiet lasts until the model has heard about it
        if not missed:
            return []
        return [{"role": "system", "content": CATCH_UP + "\n" + "\n".join(missed)}]

    def drop_draft(self) -> None:
        """The person said something else. A draft has spoken and moved nothing, so it simply goes."""
        self.draft.task.cancel()
        self.speaker.hush(self.draft, math.inf)
        self.draft = None

    def person_done(self) -> None:
        """The person's turn is over, so the speaker may talk again."""
        if self.settling:
            self.settling.cancel()
        self.speaker.person_speaking = False
        self.pass_on_news()
        self.speaker.play_next()

    def cut_off(self) -> None:
        """Talking over the robot ends the piece of speech it is in. News that comes later may still be said."""
        line = self.speaker.playing
        self.speaker.hush(line.request, line.piece + 1)

    def quiet(self) -> None:
        """End everything being said, and everything chains already under way have yet to say.

        Their work carries on. A chain that comes back with news is told about the quiet,
        and the model decides whether to speak.
        """
        for request in self.requests:
            self.speaker.hush(request, math.inf)

    def halt(self, heard_at: float) -> None:
        """A stop word always halts: the wheels stop and nothing more is said."""
        self.wheels.halt(heard_at)
        self.quiet()
