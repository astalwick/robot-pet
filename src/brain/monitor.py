"""Judge the outcome of work independently of the model doing it."""

import copy
import time
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from voice3.conversation import Call, Message

if TYPE_CHECKING:
    from brain.mind import Intention

QUESTIONS = {
    "owed": {
        "type": "choice",
        "instructions": "Is THIS request still open? Consider later words in context, corrections, and actual playback in heard and also_heard. A promise or an excuse about missing capabilities doesn't fulfill a request.",
        "criteria": {"open": "Still outstanding", "done": "Satisfied", "withdrawn": "Cancelled or put on hold",
                     "superseded": "Replaced by another instruction", "none": "Aside, noise or no obligation"},
    },
    "progress": {
        "type": "choice",
        "instructions": "How is fulfillment going now? Acceptance is not arrival. Eyes express but cannot inspect.",
        "criteria": {"advancing": "Productive activity", "wait": "Legitimate wait or nothing due",
                     "neglected": "Dropped without capable action", "stuck": "Blocked or repeating",
                     "impossible": "Evidence shows it cannot be done"},
    },
    "work": {
        "type": "choice",
        "instructions": "Does the request itself explicitly ask Bloop to use its body? Read the conversation and all commitments. One job can cover several messages, including an earlier request confirmed later. Link work already accounted for, even if incomplete. Add an omitted follow-up only to the matching active job. Respect prerequisites like waiting for confirmation. Never reinstate a cancelled or replaced instruction. Only a job can use the camera, move the head, dance or drive. Eyes and expressions are decorative. Looking is physical even when stationary, even if the goal is to answer or tell a story. A claim of inability does not count as trying. No travel without permission.",
        "criteria": {"start": "Distinct outstanding physical request unrelated to any existing or recent commitment",
                     "replan": "Working job is stuck and needs another approach",
                     "leave": "Neither. Includes conversation, timers, lookup, ambiguous, withdrawn, satisfied or progressing"},
    },
    "speech": {
        "type": "choice",
        "instructions": "What should be said separately at the next opening? Use only evidence already available. Respect quiet, other people's talk and what was heard. If an inspection is missing let the body inspect first, never give an excuse. Do not preempt a pending result.",
        "criteria": {"quiet": "No intervention, already heard, needs work, waiting normally or uncertain",
                     "answer": "Recover an undelivered result or a dropped question answerable now without tools",
                     "clarify": "Need a specific missing instruction before proceeding",
                     "delay": "Person has waited unusually long without visible progress on ongoing work",
                     "explain": "A real obstacle or tool failure needs explaining now"},
    },
}


@dataclass
class Request:
    at: float
    words: str
    quiet: bool
    job: "Intention | None" = None
    lines: list = field(default_factory=list)
    elsewhere: list = field(default_factory=list)
    calls: list = field(default_factory=list)
    checked: dict | None = None
    checking: bool = False
    due: float = 0
    checks: int = 0
    spoke: bool = False
    updated: bool = False
    start_pending: bool = False
    replanned: bool = False
    reconsider: bool = False
    speech: str = ""

    def owns(self, call):
        if call.name == "task_result":
            return self.job and call.result["number"] == self.job.number
        return call.heard_at == self.at


class Monitor:
    """One open question per request, including requests the speaker never delegated."""

    def __init__(self, brain, judge, observe_only=False):
        self.brain = brain
        self.judge = judge
        self.observe_only = observe_only
        self.note = brain.note
        self.open = {}
        self.latest = None
        self.where = ""
        self.hold = False

    def hear(self, at, words, quiet):
        self.latest = at
        self.open[at] = Request(at, words, quiet, due=time.monotonic() + 4)
        self.hold = False

    def clear(self):
        self.open.clear()
        self.latest = None
        self.hold = False

    def assigned(self, at, action, task):
        # A follow-up updates the original job. Only one check owns its progress.
        source = self.open.get(at)
        if source:
            task.sources.setdefault(at, source.words)
        old = next((item for item in self.open.values() if item.job is task), None)
        if old:
            if action in ("cancel", "pause"):
                del self.open[old.at]
            else:
                old.start_pending = old.reconsider = False
                old.speech = ""
                old.checked = None
                old.due = time.monotonic()
                old.checks = 0
                if action in ("revise", "amend"):
                    old.replanned = old.spoke = old.updated = False
            if at != old.at:
                self.open.pop(at, None)
        elif at in self.open and action not in ("cancel", "pause"):
            self.open[at].job = task

    def replied(self, reply, asked):
        turn, news = asked
        for item in list(self.open.values()):
            if turn:
                related = item.at in self.brain.heard and item.at <= turn
            else:
                related = any(item.owns(call) for call in news)
            if not related:
                # A later reply can settle several old questions in a single breath.
                item.elsewhere = (item.elsewhere + reply.lines)[-6:]
                continue
            item.lines.extend(reply.lines)
            item.calls.extend(reply.calls)
            item.due = time.monotonic()
            if any(call.arguments.get("reason") == "asked_to_wait" for call in reply.calls):
                self.hold = True
                self.open.pop(item.at, None)

    def snapshot(self, item):
        job = item.job
        active = self.brain.active()
        finished = [task for task in self.brain.tasks if task not in active][-3:]
        return dict(request=job.request if job else item.words, quiet=item.quiet, latest=self.latest,
                    commitments=[(task.number, task.status, len(task.instructions), len(task.sources))
                                 for task in active + finished],
                    owner=job.number if job else None,
                    heard=[line.sounded() for line in item.lines if line.over and line.sounded()][-6:],
                    also_heard=[line.sounded() for line in item.elsewhere if line.over and line.sounded()],
                    interrupted=any(line.over and line.sounded() != line.text for line in item.lines),
                    replying=item.at in self.brain.attending,
                    pending_speech=any(not line.over for line in item.lines),
                    job=job.request if job else None,
                    status=job.status if job else None,
                    instructions=list(job.instructions) if job else [],
                    findings=job.report if job else "",
                    recent=copy.deepcopy(job.evidence[-4:]) if job else [],
                    tools=[self.tool_record(call) for call in item.calls[-4:]])

    @staticmethod
    def tool_record(call):
        # Only playback can establish that the tool's proposed "say" was heard.
        arguments = {key: value for key, value in call.arguments.items() if key != "say"}
        return {call.name: {"arguments": arguments, "result": call.result}}

    def conversation(self):
        # Read the same log as Luna. Keep tools with their reply and count only
        # human/robot messages, so a burst of telemetry cannot hide the request.
        messages = []
        for entry in reversed(self.brain.log):
            if isinstance(entry, Message):
                if entry.role == "user":
                    messages.append({"person": entry.text})
            else:
                heard = " ".join(filter(None, (line.sounded() for line in entry.lines)))
                calls = [self.tool_record(call) for call in entry.calls]
                if heard or calls:
                    messages.append({"bloop": heard, "tools": calls})
            if len(messages) == 8:
                break
        return messages[::-1]

    def tick(self):
        """Called on the existing body tick. No model call blocks this loop."""
        voice = self.brain.voice
        if not voice or voice.ending or voice.person_since or self.hold:
            return
        now = time.monotonic()
        for item in list(self.open.values()):
            if item.checking:
                continue
            state = self.snapshot(item)
            if item.checked is not None and state != item.checked:
                if item.start_pending or item.reconsider or item.speech:
                    self.note("monitor_stale", request=item.words, reason="evidence changed")
                item.start_pending = item.reconsider = False
                item.speech = ""
                item.checks = 0
                item.due = now
            if item.start_pending:
                if self.can_start():
                    self.start(item)
                continue
            if now < item.due or state["pending_speech"]:
                continue
            if item.at in self.brain.attending and now < item.at + 4:
                continue
            running = item.job in self.brain.active() or any(c in voice.running for c in item.calls)
            if item.checks >= 2 and not item.speech and not running:
                self.open.pop(item.at)
                continue
            item.checked = state
            item.checking = True
            item.checks += 1
            item.due = now + (4 if item.checks == 1 else 30)
            self.brain.observe(self.check(item, state, now))

    async def check(self, item, state, now):
        try:
            voice = self.brain.voice
            choices = QUESTIONS["work"]["criteria"].copy()
            commitments = []
            for number, *_ in state["commitments"]:
                task = self.brain.tasks[number - 1]
                commitments.append(dict(number=number, goal=task.request, status=task.status,
                                        sources=[task.sources[at] for at in sorted(task.sources)],
                                        instructions=list(task.instructions), findings=task.report,
                                        recent=copy.deepcopy(task.evidence[-4:])))
                if not item.job:
                    choices[f"link_{number}"] = f"Job {number} already covers this request. Do not repeat it."
                    if task.status in ("pending", "working") and item.at > task.heard_at:
                        choices[f"amend_{number}"] = f"Add this explicit missing instruction to job {number} without replacing its goal"
            if item.job:
                del choices["start"]
            elif any(task.heard_at > item.at for task in self.brain.tasks):
                # An intervening assignment invalidates a generic start. Require a
                # fresh decision that these really are two different errands.
                del choices["start"]
                choices["separate"] = "Start a DIFFERENT physical job, unrelated to what was already assigned"
            questions = dict(QUESTIONS, work=dict(QUESTIONS["work"], criteria=choices))
            context = dict(state, age=round(now - item.at, 2), context=self.conversation(),
                           commitments=commitments, body=self.brain.physical, where=self.where,
                           thinking=bool(voice.asking), speaking=bool(voice.mouth.lines),
                           running=[self.tool_record(call) for call in voice.running], todos=copy.deepcopy(voice.todos))
            del context["latest"]
            if any(job["number"] == state["owner"] for job in commitments):
                # The owner is already included in commitments.
                for key in ("recent", "instructions", "findings"):
                    del context[key]
            answers = await self.judge(context, questions)
        finally:
            item.checking = False
        if self.open.get(item.at) is not item or state != self.snapshot(item) or self.hold:
            self.note("monitor_stale", request=item.words)
            return
        if not QUESTIONS.keys() <= answers.keys():
            self.note("monitor_declined", request=item.words, reason="missing judgment")
            return
        owed = answers["owed"][0]
        progress = answers["progress"][0]
        work, certainty = answers["work"]
        speech = answers["speech"][0]
        self.note("monitor_check", request=item.words, work=work, speech=speech, owed=owed,
                  progress=progress, open_requests=len(self.open), age=round(now - item.at, 2))
        job = item.job
        voice = self.brain.voice
        if progress in ("wait", "advancing"):
            item.due = now + 30
        item.speech = ""
        item.reconsider = False
        if owed != "open":
            if work != "leave" or speech != "quiet":
                self.note("monitor_declined", request=item.words, reason=owed)
            if job not in self.brain.active():
                self.open.pop(item.at)
            return
        if self.observe_only or voice.person_since or item.at in self.brain.attending:
            self.note("monitor_declined", request=item.words, reason="shadow" if self.observe_only else "conversation active")
            return
        if work not in choices:
            self.note("monitor_declined", request=item.words, reason="unavailable action")
            return
        if work.startswith(("link_", "amend_")):
            if certainty < .85:
                self.note("monitor_declined", request=item.words, reason="uncertain commitment")
                return
            action, number = work.split("_")
            self.note("monitor_action", action=action, request=item.words, number=int(number))
            self.brain.associate(self.brain.tasks[int(number) - 1], action, item.at, item.words)
            return
        running = any(c in voice.running for c in item.calls)
        if work in ("start", "separate"):
            # An answer can require physical work. Don't ask Luna to explain a missing attempt.
            if job or running:
                self.note("monitor_declined", request=item.words, reason="already assigned")
            elif certainty < .85:
                self.note("monitor_declined", request=item.words, reason="uncertain start")
            elif self.can_start():
                self.start(item)
            else:
                item.start_pending = True
                self.note("monitor_deferred", request=item.words, reason="waiting for free worker or conversation")
            return
        if work == "replan":
            if job and job.status == "working" and not item.replanned:
                item.reconsider = True
                self.note("monitor_deferred", request=item.words, reason="next planning boundary")
            else:
                self.note("monitor_declined", request=item.words, reason="no working job or already reconsidered")

        busy = running or job in self.brain.active()
        if speech == "quiet":
            return
        if item.spoke or (speech == "delay" and item.updated):
            self.note("monitor_declined", request=item.words, reason="already intervened in speech")
        elif speech == "answer" and busy:
            self.note("monitor_declined", request=item.words, reason="result still pending")
        elif speech == "delay" and not busy:
            self.note("monitor_declined", request=item.words, reason="nothing running")
        else:
            item.speech = speech

    def can_start(self):
        return self.brain.free.is_set() and not self.brain.active() and not self.brain.voice.asking

    def start(self, item):
        item.start_pending = False
        voice = self.brain.voice
        if voice.answering == item.at:
            voice.answering = voice.waiting_since = None
            voice.settle()
        self.note("monitor_action", action="start", request=item.words)
        self.brain.update(item.at, "start", None, item.words, "")

    def next_result(self):
        """Choose one result only when conversation has an opening. Never race the ordinary queue."""
        voice = self.brain.voice
        if self.hold or voice.mouth.lines:
            return
        for item in self.open.values():
            if not item.speech or item.checked != self.snapshot(item):
                continue
            if voice.waiting_since and voice.answering != item.at:
                continue
            if item.job and any(task is item.job for task, _ in self.brain.pending):
                continue
            for call in voice.news:
                if item.owns(call):
                    self.note("monitor_action", action="promote", request=item.words)
                    item.spoke = True
                    item.speech = ""
                    voice.news.remove(call)
                    return call
            return self.recovery(item)

    def recovery(self, item):
        directions = {"answer": "Give just the missing answer using the evidence.",
                      "delay": "Give a brief update on the ongoing work without claiming completion.",
                      "explain": "Explain the obstacle and what remains, briefly and truthfully.",
                      "clarify": "Ask one short clarification about what is missing."}
        result = {"request": item.checked["request"], "instructions": item.checked["instructions"],
                  "already_heard": item.checked["heard"] + item.checked["also_heard"],
                  "evidence": item.checked["recent"], "findings": item.checked["findings"],
                  "results": item.checked["tools"], "now": directions[item.speech]}
        self.note("monitor_action", action=item.speech, request=item.words)
        if item.speech == "delay":
            item.updated = True
        else:
            item.spoke = True
        item.speech = ""
        return Call("", "recovery", {}, item.at, result=result)

    def reconsider(self, job):
        item = next((item for item in self.open.values() if item.job is job), None)
        if not item or not item.reconsider or self.hold or item.checked != self.snapshot(item):
            return False
        item.reconsider = False
        item.replanned = True
        self.note("monitor_action", action="replan", number=job.number)
        return True
