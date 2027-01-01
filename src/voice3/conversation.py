"""The conversation: one log of what was heard, said and done, and one model call at a time.

Everything that happens arrives as an event: words from the ears, a tool that
ended, a model call that ended. After each event, and ten times a second
anyway, the conversation looks at the clock and the log. If it holds something the model has not seen, the model is
asked, with the whole log, what to say and do now. That one rule is the whole
engine: a question asked during a trip, a tool's result, a timer and a second
request are all just something new in the log. So is a tool the model has just
started: as in any agent loop it is asked again after its tools, and it often
keeps the rest of its answer for then. A tool it has seen running is nothing
new until it ends, so the model rests until then or until someone speaks.

What was asked for and took a tool to do is kept in a list, in the person's own
words, until the model lets it go. When nothing is under way and the list is
not empty ("I'll go to the living room next", and no tool to go there), the
model is shown the list and asked once more: carry on, or say it is done.

The log holds only what happened. Of a reply it keeps the words that came out
of the loudspeaker, so the model is never told it said something nobody heard.
A long log is slower to answer from, so in a quiet moment the older half of one
is put away: the model writes notes on it, and they stand in its place.

Three things are decided here without the model, because they cannot wait for
it: "stop" halts everything at once, the mouth pauses while the person talks,
and "mm-hmm" while the robot talks does not pause it. What an "mm-hmm" or a
"yes" means is still the model's to say: it is asked, and the mouth talks on.
"""

from __future__ import annotations

import asyncio
import json
import time
from contextlib import suppress
from dataclasses import dataclass, field
from itertools import takewhile
from datetime import datetime

from lib.log import setup_logging
from voice3 import alerts, tools, words
from voice3.mouth import ALARM, REPORT, Line

log = setup_logging("robot-voice")

TICK_SECS = 0.1             # how often the clock is looked at when nothing happens
QUICK_SECS = 3.0            # a tool just started is given this long to end before the model is asked about it
PERSON_QUIET_SECS = 3.0     # the ears heard half a sentence and then nothing for this long: the person is not talking
WAIT_SECS = 10.0            # the longest the mouth holds its words for the person, or for an answer to them
PICTURES_KEPT = 2           # older pictures are taken out of what the model is sent: they are big. Their captions stay
SHOWN_REPLIES = 3           # a picture the model asked to see again is in view for this many replies
LONG_LOG = 40_000           # letters. A log longer than this has its older half put away as notes on it
OWN_TOOLS = ("say_nothing", "end_session", "resume_speech")    # they change the conversation itself, and are done as they are called

RUNNING = "Started. It goes on by itself, and you will be told when it finishes."
LEAVING_SECS = 3.0          # after its goodbye it listens this long, and stays if the person goes on talking
STAYED = {"ok": False, "reason": "the person went on talking, so the conversation carries on"}
RUNNING_SAID = "Started, and the person has heard: “{}” It goes on by itself, and you will be told when it finishes."
STARTED = "[{}] {} started."
FINISHED = "[{}] {} finished: {}"
QUEUED = 'Already queued for playback, continues automatically. Do not repeat: "{}"'
WAITING = 'You stopped speaking there to listen. Not yet said aloud: "{}"'
TIMER = "[{}] A timer you set has gone off: {}"
LIMIT = "You have reached the limit of what you may do for this request, and can start nothing more for it. Say in a few words where things stand."
STILL_OPEN = (
    "You were asked:\n{}\nNothing is under way now. If something is left that you can do, do it now: call its tool. "
    "If not, call say_nothing: all of it is done, or you have said what you could not do, or the person no longer wants it."
)
EARLIER = "Earlier in this conversation, as you noted it down:\n{}"
TODOS = "Your to-do list:\n{}"
RIGHT_NOW = "Right now:\n{}"
TODOS_PUT_AWAY = "That job is over, so its to-do list is put away. It ended like this: {}"
PICTURE_STORED = " [Stored. Retrieve this picture with show_pictures({})]"
STOPPED = {"ok": False, "error": "stopped while it was under way: the person said stop"}
DEAF = {"ok": False, "error": "you could not hear the person for a moment, so everything was stopped"}
ENDED = {"ok": False, "error": "the conversation ended"}


@dataclass(eq=False)
class Message:
    """Words the model is shown as they are."""

    role: str                   # "user" for what the mic heard, "developer" for what the robot tells its model
    text: str
    views: list | None = None   # a picture that goes with it


@dataclass(eq=False)
class Call:
    """One tool call the model made."""

    call_id: str
    name: str
    arguments: dict
    heard_at: float
    line: Line | None = None            # the few words said as it starts
    task: asyncio.Task | None = None
    result: dict | None = None
    started_at: float = field(default_factory=time.monotonic)
    ended_at: float | None = None
    views: list | None = None           # the picture it took
    shown_running: bool = False         # the model has seen it still running, so its result is told in a line of its own


@dataclass(eq=False)
class Reply:
    """What one model call said and did. Heard out through words of the person's, it is two: one each side of them."""

    heard_at: float             # when the words it answers were heard. The wheels obey a stop by it
    lines: list[Line] = field(default_factory=list)     # everything it said, in order: its sentences and its tools' few words
    calls: list[Call] = field(default_factory=list)
    thoughts: list[dict] = field(default_factory=list)  # what it thought first, sealed, to hand back to the model


def clock(at: float) -> str:
    """A moment on the monotonic clock as the time of day."""
    return f"{datetime.fromtimestamp(time.time() - time.monotonic() + at):%H:%M:%S}"


async def opening(timers: list[dict]) -> Message:
    """What the model is told as a session starts: the day, its notes, where it can go, and its timers."""
    text = f"You have just been woken. It is {datetime.now():%A %-d %B %Y, %H:%M}."
    if notes := tools.read_notes():
        text += "\nYour notes from earlier conversations:\n" + "\n".join(f"- {note}" for note in notes)
    if places := tools.where_am_i(await tools.snapshot()).get("places_on_map"):
        text += "\nThe places you can drive to: " + ", ".join(place["name"] for place in places) + "."
    if timers:
        text += "\nThe timers you have set:\n"
        text += "\n".join(f"- {datetime.fromtimestamp(timer['rings_at']):%H:%M:%S}: {timer['note']}" for timer in timers)
    return Message("developer", text)


class Conversation:
    def __init__(self, events: asyncio.Queue, mouth, wheels, think, note, log: list, prompt: str) -> None:
        self.brain = None
        self.connected = True
        self.events = events
        self.mouth = mouth
        self.wheels = wheels
        self.think = think      # think(model_input, tool_choice) yields the model's sentences and calls
        self.think_job = think  # the same, asked when nobody has just spoken. The service puts a more careful model here
        self.note = note        # note(kind, **details) puts a line on the timeline
        self.log = log          # Messages and Replies, in the order they happened. It outlives the session
        self.prompt = prompt
        self.max_steps = 60     # the most model calls one request may take
        self.max_minutes = 7.0  # and the longest it may go on, counted from when it was heard or its last trip ended
        self.search = None      # search(query) looks something up on the web
        self.summarise = None   # summarise(model_input) writes notes on a part of the log
        self.timers: list[dict] = []    # each a note and when it rings. They outlive the session, so the list is the service's
        self.pictures: dict[int, list] = {}     # the pictures taken, by ID#, for the model to see again
        self.todos: list[dict] = []     # the model's list of what it has to do, and what it found. It outlives the session too
        self.direction = None   # where the person's voice comes from

        self.asking: asyncio.Task | None = None     # the model call under way
        self.reply: Reply | None = None             # what that call has said and done so far
        # What the model has not seen yet. Either is a reason to ask it.
        self.unseen_at: float | None = None         # when the newest words it has not seen were heard
        self.news: list[Call] = []                  # tools that started or ended since it was last asked
        self.asked = (None, [])                     # those two as the call under way found them, to put back if it is dropped
        self.spent: set[float] = set()              # the requests that reached their limit
        self.running: list[Call] = []
        self.in_flight: dict[float, str] = {}       # what was asked and took a tool to do, by when it was heard, until the model lets it go
        self.checking = False                       # the call under way asks whether those are done
        # The person and the mouth.
        self.person_since: float | None = None      # the person is in the middle of saying something, since then
        self.person_heard = 0.0                     # when the ears last sent words of it
        self.waited_out = False                     # they went on longer than the mouth waits: nothing is held until they finish
        self.answering: float | None = None         # words heard then have no answer yet: its first words take the mouth
        self.waiting_since: float | None = None     # the mouth is holding its words for that answer
        self.long = False                           # the log has grown long
        self.folding: asyncio.Task | None = None    # notes on its older half are being written
        self.failures = 0                           # model calls that failed in a row
        self.error: str | None = None
        self.ending: Call | None = None             # the model ended the session with this call
        self.leaving_at = 0.0                       # and it is over then, unless the person goes on talking

    async def run(self) -> None:
        try:
            while True:
                with suppress(TimeoutError):
                    self.take(await asyncio.wait_for(self.events.get(), TICK_SECS))
                self.look_again()
        finally:
            self.end()

    def take(self, event: tuple) -> None:
        match event:
            case ("partial", text, _, quiet):
                self.note("partial", text=text, quiet=quiet)
                self.hear_partial(text, quiet)
            case ("commit", text, heard_at, quiet):
                self.note("commit", text=text, quiet=quiet)
                self.hear(text, heard_at, quiet)
            case ("api_error", reason):
                self.note("api_error", provider="ElevenLabs hearing", reason=reason)
            case ("ready",):
                self.connected = True
            case ("deaf",):
                if self.brain:
                    if self.connected and self.brain.occupied():
                        self.wheels.halt(time.monotonic())
                        self.brain.suspend("paused")
                        self.brain.pending.append((None, "Tell the person once that work paused because hearing cut out. Wait for explicit resume."))
                    self.connected = False
                    self.person_since = self.waiting_since = None
                elif self.running:
                    self.stop(DEAF)
            case ("tool_ended", call, result):
                if call in self.running:    # a stop may have ended it first
                    self.finish(call, result)
            case ("reply_ended", reply, failed):
                if self.asking and reply is self.reply:     # it may have been dropped just as it ended
                    self.reply_ended(reply, failed)
            case ("folded", cut, notes):
                self.folding = None
                if notes:
                    self.note("folded", notes=notes)
                    self.log[1:cut] = [Message("developer", EARLIER.format(notes))]

    # Hearing

    def hear_partial(self, text: str, quiet: bool) -> None:
        """The person is part-way through saying something."""
        if words.is_stop(text):
            self.stop()
        elif quiet or self.waited_out or self.mouth.lines and words.is_acknowledgement(text):
            return
        self.person_since = self.person_since or time.monotonic()
        self.person_heard = time.monotonic()
        if self.brain:
            self.brain.hearing(text, quiet)
        self.drop_unbegun_reply()   # it would answer half of what they are saying
        self.settle()

    def hear(self, text: str, heard_at: float, quiet: bool) -> None:
        """The person finished saying something."""
        self.person_since = None
        self.waited_out = False
        if words.is_stop(text):
            self.stop()
            if not words.is_only_stop(text):
                # "Stop, and go to the kitchen instead." What was asked for with the stop comes after it,
                # so it may move the wheels again. The model reads the whole sentence and decides.
                heard_at = time.monotonic()
        elif words.is_broken_off(text):     # "S-", "Um.": nothing was said, so there is nothing to answer
            self.note("broken_off", text=text)
            self.settle()
            return
        if self.ending and not quiet:   # a goodbye is not the end when the person goes on talking
            self.note("stayed")
            self.ending.result = STAYED
            self.ending = None
        self.log.append(Message("user", f"[{clock(heard_at)}{', quiet' if quiet else ''}] {text}"))
        # "Mm-hmm" while the robot talks does not stop the mouth. With more of the answer still to come, going on
        # is the reply to it and the model is not asked: asked after the answer, it mostly tells it again.
        if self.brain and self.brain.monitor and not words.is_only_stop(text):
            self.brain.monitor.hear(heard_at, text, quiet)
        nodded = bool(self.mouth.lines) and words.is_acknowledgement(text)
        if not nodded:
            self.answering = heard_at
            if not quiet:
                self.waiting_since = time.monotonic()
        if not (nodded and any(line.began_at is None for line in self.mouth.lines)):
            self.unseen_at = heard_at
            if self.brain:
                self.brain.hearing(text, quiet, heard_at)
        if not self.waiting_since:
            self.log_the_rest_after()
        self.drop_unbegun_reply()
        self.settle()

    def log_the_rest_after(self) -> None:
        """Words were heard and the mouth talks on: what it has not begun to say goes behind them in the log.

        Left ahead of them, a "Mm-hmm" early in a long answer reads as a yes to the question the answer ends on.
        """
        to_come = [line for line in self.mouth.lines if line.began_at is None]
        for reply in [entry for entry in self.log if isinstance(entry, Reply)]:
            tools_words = [call.line for call in reply.calls]   # they stay with their calls
            if rest := [line for line in reply.lines if line in to_come and line not in tools_words]:
                begun = Reply(reply.heard_at, [line for line in reply.lines if line not in rest], reply.calls, reply.thoughts)
                place = self.log.index(reply)
                self.log[place:place + 1] = [begun] if begun.lines or begun.calls else []
                reply.lines, reply.calls, reply.thoughts = rest, [], []     # the same reply, so a model call still under way adds to it here
                self.log.append(reply)

    def stop(self, result: dict = STOPPED) -> None:
        """The person said stop. The wheels halt, the mouth falls silent, and what was being thought and done is dropped."""
        self.note("stop")
        if self.brain:
            self.brain.suspend("cancelled")
            self.news.clear()
        self.wheels.halt(time.monotonic())
        self.mouth.cut()
        self.in_flight.clear()
        if self.asking:
            self.asking.cancel()
            self.asking = None
            if not self.reply.lines and not self.reply.calls:
                self.log.remove(self.reply)
        for call in list(self.running):
            call.task.cancel()
            self.finish(call, dict(result))

    def settle(self) -> None:
        """Hold the mouth while the person talks or waits for their answer. Otherwise let it talk."""
        hold = bool(self.person_since or self.waiting_since) and not self.ending
        if self.brain:
            self.brain.settle()
        if self.mouth.lines and self.mouth.lines[0].priority == ALARM:
            hold = bool(self.person_since)
        if hold and not self.mouth.paused:
            self.mouth.pause()
        if not hold and self.mouth.paused:
            self.mouth.resume()

    def gone(self) -> bool:
        """The model ended the session, its goodbye has sounded, and the person let it go."""
        return bool(self.ending) and time.monotonic() > self.leaving_at

    # Asking the model

    def announce(self, text):
        """Speak an already worded cue at its deadline, even while the model is busy."""
        now = time.monotonic()
        self.note("timer_due", text=text)
        line = self.mouth.say(text, now, priority=ALARM)
        self.log.append(Reply(now, lines=[line]))
        self.settle()

    def look_again(self) -> None:
        """Let go of waits that have run out, ring the timers, and ask the model if there is something it has not seen."""
        now = time.monotonic()
        if self.person_since and now - self.person_since > WAIT_SECS:
            self.person_since, self.waited_out = None, True
        if self.person_since and now - self.person_heard > PERSON_QUIET_SECS:
            self.person_since = None
        if self.waiting_since and now - self.waiting_since > WAIT_SECS:
            self.waiting_since = None
        self.settle()
        if self.ending:     # a timer due now is left to ring once the session is over, and wake the robot again
            if self.asking or self.mouth.lines or self.person_since:
                self.leaving_at = now + LEAVING_SECS
            return
        for timer in [timer for timer in self.timers if timer["rings_at"] <= time.time()]:
            if self.brain and timer.get("kind") == "task":
                if not self.connected:
                    continue
                self.timers.remove(timer)
                self.brain.update(timer["source"], "start", None, timer["note"], "", scheduled=True)
                continue
            self.timers.remove(timer)
            if self.brain:
                self.announce(timer["note"])
                continue
            self.log.append(Message("developer", TIMER.format(clock(now), timer["note"])))
            self.unseen_at = self.unseen_at or now
        # It is asked once the mouth has said what it had, so all of that shows as said: asked sooner, it says
        # the rest again in new words. Words that take the mouth have stopped it, and so are answered at once.
        if self.asking or self.person_since:
            return
        # A new question and a finished job can arrive together. Give Luna
        # both once, so it cannot answer the job here and again from news.
        if self.brain:
            for result in self.news:
                if result.name == "task_result":
                    self.news.remove(result)
                    self.ask(self.unseen_at or result.heard_at, priority=result)
                    return
        if self.mouth.lines and not self.mouth.paused:
            return
        if self.unseen_at:
            self.ask(self.unseen_at)
        elif self.brain and self.brain.monitor and (result := self.brain.monitor.next_result()):
            self.ask(result.heard_at, priority=result)
        # A tool just started gets a moment to end first: after that it shows as still running.
        elif self.news and (self.brain or all(call.shown_running or now - call.started_at > QUICK_SECS for call in self.running)):
            self.ask(max(call.heard_at for call in self.news))
        elif self.in_flight and not self.news and not self.running:
            self.ask(max(self.in_flight), STILL_OPEN.format("\n".join(self.in_flight.values())))
        elif self.long and not self.folding and not self.news and not self.running:
            self.long = False
            self.fold()

    def ask(self, heard_at: float, check: str = "", priority: Call | None = None) -> None:
        """Start a model call for the request heard at `heard_at`. Past the request's limit, it may only say where things stand.

        `check` is put to it after the log, for this call only: whether what is in flight is done.
        """
        steps = sum(isinstance(entry, Reply) and entry.heard_at == heard_at for entry in self.log)
        # The minutes a trip takes are the wheels' and not the model's, so the request's clock starts again when one ends.
        since = max([heard_at] + [call.ended_at for entry in self.log if isinstance(entry, Reply) and entry.heard_at == heard_at
                                  for call in entry.calls if call.name == "navigate_to" and call.ended_at])
        # Asked only because its tools are under way, it is told so in the newest line, where it looks for what
        # is new. Left to find that in the calls' outputs, it sometimes stopped or repeated what it had just begun.
        if not self.unseen_at:
            for call in self.news:
                if call in self.running and not call.shown_running:
                    self.log.append(Message("developer", STARTED.format(clock(call.started_at), call.name)))
        tool_choice = "auto"
        if steps >= self.max_steps or time.monotonic() - since >= self.max_minutes * 60:
            self.spent.add(heard_at)
            self.in_flight.pop(heard_at, None)
            self.log.append(Message("developer", LIMIT))
            tool_choice = "none"
        # A new question gets its own turn. A completed lookup still needs an answer afterwards.
        if priority:
            self.asked = (self.unseen_at, [priority])
            self.unseen_at = None
        elif self.brain and self.unseen_at:
            self.asked = (self.unseen_at, [])
            self.unseen_at = None
        else:
            self.asked = (self.unseen_at, self.news)
            self.unseen_at, self.news = None, []
        model_input = self.render()
        if self.brain and self.asked[1]:
            if self.asked[1][0].name == "recovery":
                tool_choice = "none"
            if (self.asked[1][0].result or {}).get("report_type") == "milestone":
                model_input.append({"role": "developer", "content": "Report the milestone briefly. Work continues. Answer any new question too."})
            elif self.asked[0]:
                model_input.append({"role": "developer", "content": "Report the finished job briefly first, then answer the latest words in this same reply."})
            elif self.asked[1][0].name == "task_result":
                model_input.append({"role": "developer", "content": "Only report what remains of this job. Other answers in the playback queue continue automatically. If nothing remains, call say_nothing."})
            results = [{call.name: call.result} for call in self.asked[1]]
            model_input.append({"role": "developer", "content": "Address only the unheard part of these results unless already answered or cancelled: " + json.dumps(results)})
        letters = [value for item in model_input if item.get("type") != "reasoning" for value in item.values() if isinstance(value, str)]
        self.long = sum(map(len, letters)) > LONG_LOG
        self.checking = bool(check) and tool_choice == "auto"
        if self.checking:
            model_input.append({"role": "developer", "content": check})
        self.reply = Reply(heard_at)
        self.log.append(self.reply)
        self.note("ask", step=steps + 1, tool_choice=tool_choice)
        self.asking = asyncio.create_task(self.answer(self.reply, model_input, tool_choice))

    async def answer(self, reply: Reply, model_input: list[dict], tool_choice: str) -> None:
        """One model call: its sentences go to the mouth and its tools start as they arrive."""
        failed = False
        said = None     # the few words the next tool call starts with: they arrive ahead of it
        wrote = False   # the reply has words of its own, and so its tools' few words are left unsaid
        try:
            # The robot's state goes after the log and is not kept in it: the next call is given a new one.
            around = await tools.snapshot()
            if state := around and tools.right_now(around):
                before_check = len(model_input) - self.checking
                model_input.insert(before_check, {"role": "developer", "content": RIGHT_NOW.format(state)})
            if self.brain:
                model_input.append({"role": "developer", "content": "Body and active tasks: " + json.dumps(self.brain.state())})
            think = self.think if self.asked[0] else self.think_job
            async for piece in think(model_input, tool_choice):
                match piece:
                    case ("thought", thought):
                        reply.thoughts.append(thought)
                    case ("sentence", text):
                        wrote = True
                        reply.lines.append(self.say(reply, text))
                    case ("say", text) if not wrote:
                        said = self.say(reply, text)
                        reply.lines.append(said)
                    case ("call", name, arguments, call_id):
                        self.start(reply, Call(call_id, name, arguments, reply.heard_at, said))
                        said = None
        except Exception as error:
            self.note("api_error", provider="OpenAI conversation", reason=alerts.reason(error))
            log.exception("the model call failed")
            failed = True
        self.events.put_nowait(("reply_ended", reply, failed))

    def reply_ended(self, reply: Reply, failed: bool) -> None:
        self.asking = None
        # Asked about its tools, it had nothing to add: that leaves no trace. Left in the log, a row of these
        # teaches it to stay silent when a tool ends. Leaving a person's words alone is a decision, and is kept.
        nothing_to_add = not self.asked[0] and all(call.name == "say_nothing" for call in reply.calls)
        if not reply.lines and (not reply.calls or nothing_to_add):
            self.log.remove(reply)
        if failed:
            self.failures += 1
            self.note("fault", error="the model call failed")
            for entry in self.log:      # a thought the provider will not take back would fail every call from here on
                if isinstance(entry, Reply):
                    entry.thoughts.clear()
            if self.failures < 2:
                self.put_back()     # and so it is asked again, and sees what the broken call did say and start
                return
        if self.brain:
            if self.brain.monitor:
                self.brain.monitor.replied(reply, self.asked)
            if self.asked[0]:
                self.brain.answered(self.asked[0])
            if self.asked[1] and reply.lines:
                self.brain.delivering.append((self.asked[1], list(reply.lines)))
        self.error = "The model is not answering." if failed else None
        self.failures = 0
        # What was asked stays in flight until the model, asked whether it is done, starts nothing more. Going
        # quiet is not that: "not for me" to the television would be the end of the job, and so would a reply
        # that only talks of the next step.
        if self.checking and all(call.name in OWN_TOOLS for call in reply.calls):
            self.note("done", requests=[*self.in_flight.values()])
            self.in_flight.clear()
            if self.todos:      # in place: the list is the voice service's
                self.log.append(Message("developer", TODOS_PUT_AWAY.format(json.dumps(self.todos))))
                self.todos.clear()
        # It has answered the news that these tools ended, so from here on each shows its result where its call is.
        # Left showing as running for good, a row of old trips reads as wheels still turning.
        for call in self.asked[1]:
            if call not in self.running and call not in self.news:
                call.shown_running = False
        # It has no words for the person who stopped it, and looks nothing up to answer with: what it was saying
        # carries on. Only after "hang on", or its own goodbye, is what it had not said dropped.
        # The few words for a tool still under way are said all the same if none of them has sounded: the person
        # who went on talking as it started has not been told of it.
        if self.answering == reply.heard_at and all(call.name in OWN_TOOLS or (self.brain and call.name == "task") for call in reply.calls):
            if any(call.name == "end_session" or call.arguments.get("reason") == "asked_to_wait" for call in reply.calls):
                self.mouth.cut(keep=[call.line for call in self.running if call.line and call.line.began_at is None])
            self.answering = self.waiting_since = None

    def drop_unbegun_reply(self) -> None:
        """Take back the model call under way, if it has said and done nothing yet."""
        if self.asking and not self.reply.lines and not self.reply.calls:
            self.asking.cancel()
            self.asking = None
            self.log.remove(self.reply)
            self.put_back()

    def put_back(self) -> None:
        """What the dropped call was to see is unseen again."""
        unseen_at, news = self.asked
        self.unseen_at = self.unseen_at or unseen_at
        self.news = [call for call in news if call.name != "recovery"] + self.news

    # Saying and doing

    def say(self, reply: Reply, text: str) -> Line:
        if self.answering == reply.heard_at:    # the first words of an answer take the place of whatever was being said
            self.mouth.cut(keep=[line for line in self.mouth.lines if line.priority == ALARM])
            self.answering = self.waiting_since = None
            self.settle()
        self.note("sentence", text=text)
        if self.brain and self.asked[1] and self.asked[1][0].name == "task_result":
            return self.mouth.say(text, reply.heard_at, priority=REPORT)
        return self.mouth.say(text, reply.heard_at)

    def start(self, reply: Reply, call: Call) -> None:
        reply.calls.append(call)
        self.note("tool", name=call.name, arguments=call.arguments)
        if call.name in OWN_TOOLS:
            call.result = {"ok": True}
            if call.name == "resume_speech" and self.brain.monitor:
                self.brain.monitor.hold = False
            if call.name == "end_session":
                if self.brain:
                    self.brain.suspend("paused")
                    self.wheels.halt(time.monotonic())
                self.ending, self.leaving_at = call, time.monotonic() + LEAVING_SECS
            return
        if self.brain and call.name == "schedule_task":
            self.timers.append(dict(kind="task", source=time.monotonic(), note=call.arguments["request"],
                                    rings_at=time.time() + call.arguments["seconds"]))
            call.result = {"ok": True}
            return
        if self.brain and call.name == "task":
            call.result = self.brain.update(call.heard_at, **call.arguments)
            if not call.result["ok"]:
                self.news.append(call)
            return
        if not self.brain and call.heard_at not in self.in_flight:
            # What was asked is what was heard since the model last answered: the person's words, or else a timer.
            heard = list(takewhile(lambda entry: isinstance(entry, Message), reversed(self.log[:self.log.index(reply)])))
            asked = [entry.text for entry in heard if entry.role == "user"] or [entry.text for entry in heard[:1]]
            self.in_flight[call.heard_at] = "\n".join(reversed(asked))
            self.note("in_flight", request=self.in_flight[call.heard_at])
        if self.brain and self.brain.face and call.name == "set_expression":
            self.brain.face.showing(call.arguments["name"], call.arguments["seconds"], asked=True)
        call.task = asyncio.create_task(self.work(call))
        self.running.append(call)
        if not self.brain:
            self.news.append(call)

    async def work(self, call: Call) -> None:
        try:
            result = await tools.run(self, call.heard_at, call.name, call.arguments)
        except Exception:   # a tool is the robot's hardware and the network: whatever broke, the model is told it failed
            log.exception("tool %s failed", call.name)
            result = {"ok": False, "error": "the tool failed"}
        self.events.put_nowait(("tool_ended", call, result))

    def finish(self, call: Call, result: dict) -> None:
        """A tool is over, and its result is something the model has not seen.

        The result goes where the call is in the log. If the model has already been shown the call still
        running, the result is first told in a line of its own, at the end of the log where news is looked for.
        """
        self.running.remove(call)
        views = result.pop("views", None)
        if result.pop("own_doing", False):  # ended by the model's own newer call: it knows, so there is nothing to tell it
            call.shown_running = False
        call.result, call.ended_at = result, time.monotonic()
        self.note("tool_result", name=call.name, result=result)
        if call.line and call.name != "set_expression":     # an expression is over at once, and its words are the answer
            self.mouth.drop(call.line)  # words for its start, not yet begun, would now come after its end
        if call.shown_running:
            self.log.append(Message("developer", FINISHED.format(clock(call.ended_at), call.name, json.dumps(result)), views))
        else:
            call.views = views
        if self.brain and result.get("ok") and call.name in ("set_expression", "move_eyes"):
            return
        if call.heard_at not in self.spent:
            self.news.append(call)

    # What the model is sent

    def render(self) -> list[dict]:
        """The prompt, the to-do list while there is one, then the log."""
        model_input = [{"role": "developer", "content": self.prompt}]
        if self.todos:
            todos = "\n".join(
                f"{todo['id']}. {todo['task']} ({todo['status']})" + "".join(f"\n   - {finding}" for finding in todo["findings"])
                for todo in self.todos
            )
            model_input.append({"role": "developer", "content": TODOS.format(todos)})
        return model_input + self.shown(self.log)

    def shown(self, entries: list) -> list[dict]:
        """Entries of the log as model input. Of each reply, only the words that came out of the loudspeaker."""
        model_input = []
        pictures = []   # where in the input each picture is
        for position, entry in enumerate(entries):
            if isinstance(entry, Message):
                model_input.append({"role": entry.role, "content": entry.text})
                if entry.views:
                    pictures.append(len(model_input))
                    model_input.append({"role": "user", "content": entry.views})
                continue
            model_input += entry.thoughts
            tools_words = [call.line for call in entry.calls]    # they are shown with their calls
            if said := " ".join(filter(None, (line.sounded() for line in entry.lines if line not in tools_words))):
                model_input.append({"role": "assistant", "content": said})
            for call in entry.calls:
                arguments = call.arguments
                said = call.line.sounded() if call.line else ""
                if "say" in arguments:
                    arguments = {**arguments, "say": said}
                call.shown_running = call.shown_running or call.result is None
                model_input.append({"type": "function_call", "call_id": call.call_id, "name": call.name, "arguments": json.dumps(arguments)})
                output = json.dumps(call.result)
                if call.shown_running:
                    # Told that its few words were heard, it does not say them again in new ones when it is asked next.
                    output = RUNNING_SAID.format(said) if said else RUNNING
                model_input.append({"type": "function_call_output", "call_id": call.call_id, "output": output})
                if call.name == "show_pictures":    # after a few replies only their ID#s are left, in the call
                    if call.views and sum(isinstance(later, Reply) for later in entries[position + 1:]) < SHOWN_REPLIES:
                        model_input.append({"role": "user", "content": call.views})
                elif call.views:
                    pictures.append(len(model_input))
                    model_input.append({"role": "user", "content": call.views})
            # Words still in the mouth are not in the log. The model is told of them only for as long as they are there.
            if unsaid := " ".join(filter(None, (line.unsaid().strip() for line in entry.lines))):
                playback = QUEUED if self.brain and not self.mouth.paused else WAITING
                model_input.append({"role": "developer", "content": playback.format(unsaid)})
        for place in pictures[:-PICTURES_KEPT]:
            views = model_input[place]["content"]
            picture_id = next(picture_id for picture_id, stored in self.pictures.items() if stored is views)
            model_input[place] = {"role": "user", "content": views[0]["text"] + PICTURE_STORED.format(picture_id)}
        return model_input

    # A long log

    def fold(self) -> None:
        """Have notes written on the older half of the log, up to where the person next spoke. The opening stays."""
        halfway = len(self.log) // 2
        cuts = [place for place, entry in enumerate(self.log) if place >= halfway and isinstance(entry, Message) and entry.role == "user"]
        if cuts:
            self.note("fold", entries=cuts[0] - 1)
            self.folding = asyncio.create_task(self.write_notes(cuts[0], self.shown(self.log[1:cuts[0]])))

    async def write_notes(self, cut: int, earlier: list[dict]) -> None:
        notes = None
        try:
            notes = await self.summarise(earlier)
        except Exception as error:   # the log stays as it is, and it is tried again after the next reply
            self.note("api_error", provider="OpenAI summary", reason=alerts.reason(error))
            log.exception("the notes on the older half of the log were not written")
        self.events.put_nowait(("folded", cut, notes))

    # What the service asks

    def working(self) -> bool:
        """Keep speaker tracking from taking over the head during a job."""
        if self.brain:
            return self.brain.occupied()
        return bool(self.in_flight)

    def busy(self) -> bool:
        """Something is being heard, thought or said, or the model is about to be asked."""
        return bool(self.asking or self.mouth.lines or self.person_since or self.unseen_at or self.news or self.in_flight and not self.running)

    def end(self) -> None:
        """The session is over. Whatever was still running is ended, and the log says so."""
        if self.asking:
            self.asking.cancel()
            if not self.reply.lines and not self.reply.calls:
                self.log.remove(self.reply)
        if self.folding:
            self.folding.cancel()
        for call in list(self.running):
            call.task.cancel()
            self.finish(call, dict(ENDED))
        self.asking = self.unseen_at = self.person_since = None     # nothing is left waiting to be asked
        self.news = []
