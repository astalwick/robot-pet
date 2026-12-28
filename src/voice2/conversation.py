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

CONTEXT_ENTRIES = 40   # how much of the record a new request is told

# Follows a stop or a quiet, so that the model doesn't stop again and lose what is asked next.
DONE = "[done]"
BEING_DONE = "The person asked: “{}” Another request is doing that right now. Don't start it again."
HANDLED = "The person said: “{}” That has a request of its own, which answers it. Don't answer it as well."
MORE_TO_DO = (
    " The to-do list has more on it, and it is yours to carry on with, whoever asked for it. Unless what happened "
    "changes the plan, update the list and begin the next task in this same reply."
)
ABOUT_TO_SAY = "You are saying this now, or are about to: “{}”"
TIMER = "A timer you set has gone off. Its note: “{}”"
TIMER_WENT_OFF = "[a timer you set went off, with the note “{}”. It has a request of its own, which answers it]"

CATCH_UP = (
    "While you were working, this happened. Anything asked here is being handled by its own request: "
    "use it only to decide what you say."
)


@dataclass(eq=False)
class Request:
    """One thing the person asked for, and the work and speech that came of it."""

    heard_at: float
    text: str
    place: int = 0                  # where its words are in the record
    piece: int = 0                  # its speech comes in pieces: each model call after the first starts a new one,
                                    # and so does a hosted search finishing part-way through a call
    speaks_from: float = 0          # pieces before this one are left unsaid
    seen: int = 0                   # how much of the record its chain has been told
    begun: bool = False             # the model has said something for it or called a tool
    steps: int = 0                  # how many rounds of tools it has used
    is_job: bool = False            # the model called start_job, so it thinks before every step from then on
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
        self.todos: list[dict] = []                         # what is still to be done, in order. Every model call is shown it
        self.timers: list[dict] = []                        # each a note and when it rings. The service's own list, kept past the session
        self.requests: list[Request] = []                   # oldest first: one conversation is one session
        self.news: list[tuple[Request, str]] = []           # work that ended while the person was speaking

    async def run(self) -> None:
        """The one loop. Every handler below is a plain function: none of them can wait."""
        while True:
            event, *details = await self.events.get()
            log.info("%s %s", event, details)
            match event:
                case "partial":
                    self.on_partial(*details)
                case "commit":
                    self.on_commit(*details)
                case "lost_input":
                    self.person_done()
                case "work_ended":
                    self.on_work_ended(*details)
                case "timer":
                    self.on_timer(*details)

    def on_partial(self, text: str, heard_at: float, loud: bool) -> None:
        """The person is part-way through saying something. The robot stops talking for them."""
        sounding = self.speaker.playing and self.speaker.sounding
        if sounding and not (loud and words.talks_over(text) or words.is_stop(text) or words.is_quiet(text)):
            return      # an "mm-hmm" or a quiet sound changes nothing: the robot talks on
        self.speaker.person_started()
        if words.is_quiet(text):
            self.quiet()
        elif words.is_stop(text):   # at once, though it may yet turn into "stop talking"
            self.halt(heard_at)
        elif self.speaker.playing:
            self.cut_off()

    def on_commit(self, text: str, heard_at: float, loud: bool) -> None:
        """The words are final. Anything but a stop or a quiet begins a request on a chain of its own.

        If nothing has come of the person's last words yet, they were still talking: these words join that request.
        """
        sounding = self.speaker.playing and self.speaker.sounding
        if sounding and not (loud or words.is_stop(text) or words.is_quiet(text)):
            return      # most likely the robot's own voice
        self.speaker.person_started()   # words can arrive as a commit alone
        if words.is_stop(text):
            self.halt(heard_at)
            self.record += [f"Person: {text}", DONE]
        elif words.is_quiet(text):
            self.quiet()
            self.record += [f"Person: {text}", DONE]
        else:
            if self.speaker.playing and words.talks_over(text):
                self.cut_off()
            request = self.requests[-1] if self.requests else None
            # A timer's request is not the person's words, so nothing joins it.
            if request and not request.begun and not request.task.done() and self.record[request.place].startswith("Person: "):
                request.task.cancel()
                request.text += " " + text
                request.heard_at = heard_at
                self.record[request.place] = f"Person: {request.text}"
            else:
                request = Request(heard_at, text, place=len(self.record))
                self.record.append(f"Person: {text}")
                self.requests.append(request)
            request.task = asyncio.create_task(self.think(request, self.input_for(request)))
            request.seen = len(self.record)     # its own words are not news to it
        self.person_done()

    def on_timer(self, note: str, rang_at: float) -> None:
        """A timer the model set has gone off. Nobody asked for anything just now, so the news begins a request of its own."""
        request = Request(rang_at, TIMER.format(note), place=len(self.record))
        model_input = self.input_for(request)
        model_input[-1]["role"] = "system"      # it is news, not something the person said
        request.task = asyncio.create_task(self.think(request, model_input))
        self.record.append(TIMER_WENT_OFF.format(note))
        request.seen = len(self.record)
        self.requests.append(request)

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

    async def report(self, request: Request, earlier: asyncio.Task, outcome: str) -> None:
        """Take news back to the chain that started the work. The model decides whether to say anything."""
        await asyncio.wait([earlier])
        news = f"Your work ended: {outcome}. Tell the person in a few words. If they asked not to be told, call stay_quiet instead."
        if any(todo["status"] == "pending" for todo in self.todos):
            news += MORE_TO_DO
        await self.think(request, self.catch_up(request) + [{"role": "system", "content": news}])

    def input_for(self, request: Request) -> list[dict]:
        """What a new chain is told: the conversation so far, and the new words.

        What the person said and what they heard are given as real turns. As one block of notes, an old
        "Be quiet" read like a standing order, and the model often kept quiet when asked something later.
        What is still being done is a note: as a turn nobody had answered, "Move forward" was done again
        by whatever was asked during the move. A trip has had its answer, so it stays a turn, and the record
        says that it's under way: as a note, it made the model keep quiet when asked something else.

        The record holds a line for each sentence said, and sentences said back to back are given as one
        message, marked as the answer. As a message each, they read like several messages in reply to one
        request, and the model copied that: it wrote its answer twice.
        """
        being_done = [other.place for other in self.requests if other is not request and not other.task.done()]
        model_input = []
        for place, entry in list(enumerate(self.record))[-CONTEXT_ENTRIES:]:
            if place == request.place:
                continue    # its own words come last
            if place in being_done and entry.startswith("Person: "):
                model_input.append({"role": "system", "content": BEING_DONE.format(entry.removeprefix("Person: "))})
            elif entry.startswith("Person: "):
                model_input.append({"role": "user", "content": entry.removeprefix("Person: ")})
            elif entry.startswith("You: ") and not entry.endswith("[cut off]"):
                if model_input and model_input[-1]["role"] == "assistant":
                    model_input[-1]["content"] += " " + entry.removeprefix("You: ")
                else:
                    model_input.append({"role": "assistant", "content": entry.removeprefix("You: "), "phase": "final_answer"})
            else:
                model_input.append({"role": "system", "content": entry})
        model_input += [{"role": "system", "content": note} for note in self.about_to_say(request)]
        return model_input + [{"role": "user", "content": request.text}]

    def about_to_say(self, request: Request) -> list[str]:
        """What other requests are saying or have ready to say. The record only has it once the person has heard it."""
        lines = [self.speaker.playing] if self.speaker.playing else []
        return [ABOUT_TO_SAY.format(line.text) for line in lines + self.speaker.lines if line.request is not request]

    def catch_up(self, request: Request) -> list[dict]:
        """Called before every model call after a request's first: what its chain missed, as context.

        A chain that has caught up starts a new piece of speech, which may be said even if
        the person talked over or quieted the last one. A request heard before a stop stays silent.
        """
        others = [other.place for other in self.requests if other is not request]
        missed = []
        for place, entry in list(enumerate(self.record))[request.seen:]:
            handled = place in others and entry.startswith("Person: ")
            missed.append(HANDLED.format(entry.removeprefix("Person: ")) if handled else entry)
        missed += self.about_to_say(request)
        request.seen = len(self.record)
        request.piece += 1
        if request.speaks_from == math.inf and request.heard_at > self.wheels.stopped_at:
            request.speaks_from = request.piece     # a quiet lasts until the model has heard about it
        if not missed:
            return []
        return [{"role": "system", "content": CATCH_UP + "\n" + "\n".join(missed)}]

    def person_done(self) -> None:
        """The person's turn is over, whether or not their words arrived, so the speaker may talk again."""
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
        """A stop word always halts: the wheels stop, nothing more is said, and what was still to be done is dropped."""
        self.wheels.halt(heard_at)
        self.todos = []
        self.quiet()

    def goodbye(self, request: Request) -> None:
        """The person is leaving. The wheels stop, and nothing asked before is said but the goodbye itself."""
        self.wheels.halt(request.heard_at)
        for other in self.requests:
            if other is not request:
                self.speaker.hush(other, math.inf)
                other.task.cancel()
