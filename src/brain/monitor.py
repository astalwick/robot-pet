"""Judge the outcome of work independently of the model doing it."""

import asyncio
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

RECHECK = 4

SETBACK = {"response": {
    "type": "choice",
    "instructions": "What would help now? Judge the proposed step against failed attempts, current conditions and what the person already heard. Avoid repeating updates. Ask for help only if the person must intervene.",
    "criteria": {"continue": "Proceed with the proposed step, including a justified retry",
                 "wait": "The condition may resolve shortly. Keep this exact proposal for another check",
                 "replan": "Try a materially different approach instead of repeating an unsuccessful action",
                 "explain": "Explain the setback while allowing this step",
                 "help": "Pause the job and ask the person for specific help"},
}}

# During a long step we can still explain a problem or ask for help. Only a
# completed proposal can be rejected or held for later.
STATUS = {"response": {
    "type": "choice",
    "instructions": "Is there anything new the person needs to hear about this setback? Consider what has already played.",
    "criteria": {"quiet": "No update needed", "explain": "Give a useful update while work continues",
                 "help": "Pause work and request necessary help"},
}}

POWER = {"notice": {
    "type": "choice",
    "instructions": "The charge just crossed into low battery. Does the person need to know?",
    "criteria": {"tell": "Useful new warning", "quiet": "Already known or duplicate warning"},
}}


@dataclass
class Setback:
    job: "Intention"
    reason: str
    since: float
    due: float
    failed: dict | None = None
    decision: str = ""
    rejected: list = field(default_factory=list)
    speech: str = ""
    cleared: asyncio.Event = field(default_factory=asyncio.Event)


DISPATCH = {"dispatch": {
    "type": "choice",
    "instructions": "May the current job take its next step during these words? Judge only the body. A quiet instruction can still matter.",
    "criteria": {"continue": "Clearly unrelated speech or independent question",
                 "hold": "Incomplete or ambiguous, possibly about this job",
                 "change": "Pause, redirect, cancel or new constraint on this job"},
}}


INTENT = {
    "work": {
        "type": "choice",
        "instructions": "Does the request itself explicitly ask Bloop to use its body? Only a job can use the camera, move the head, dance or drive. Eyes and expressions are decorative. Looking is physical even when stationary, even if the goal is to answer or tell a story. A claim of inability does not count as trying. No travel without permission.",
        "criteria": {"start": "Outstanding direct request for physical action or inspection with no job",
                     "leave": "Conversation, timers, lookup, incomplete fragment, ambiguous or awaiting permission"},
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
    failures: int = 0
    context: list = field(default_factory=list)
    start_pending: bool = False
    speech: str = ""

    def owns(self, call):
        if call.name == "task_result":
            return self.job and call.result["number"] == self.job.number
        return call.heard_at == self.at


def choose(answers, *, assigned, running, busy):
    """Pick one intervention. A doubtful physical request may still need clarification."""
    work, certainty = answers.get("work", ("leave", 0))
    match, confidence = answers.get("match", ("separate", 1))
    speech = answers["speech"][0]
    if speech == "clarify":
        return speech
    if not assigned and match != "separate" and confidence >= .85:
        return match
    if not assigned and work == "start":
        if running:
            return "quiet"
        if match != "separate" or min(certainty, confidence) < .85:
            return "clarify"
        return "start"
    if speech == "delay" and not busy or speech == "answer" and busy:
        return "quiet"
    return speech


class Monitor:
    """One open question per request, including requests the speaker never delegated."""

    def __init__(self, brain, judge):
        self.brain = brain
        self.judge = judge
        self.note = brain.note
        self.open = {}
        self.latest = None
        self.where = ""
        self.setback = None
        self.dispatch_input = self.dispatch_task = None
        self.hold = False

    def hear(self, at, words, quiet):
        self.latest = at
        self.open[at] = Request(at, words, quiet, due=time.monotonic() + 4, context=self.conversation())
        self.brain.feel(f"The person said{', quietly' if quiet else ''}: {words}")

    def clear(self):
        self.open.clear()
        self.resolved()
        self.dispatch_input = None
        if self.dispatch_task:
            self.dispatch_task.cancel()
            self.dispatch_task = None
        self.latest = None
        self.hold = False

    def dispatch(self, text, quiet, at):
        job = next((job for job in self.brain.tasks if job.status == "working"), None)
        if not job:
            return
        # One decision in flight. If more speech arrives, only judge the newest version.
        newest = (job, job.request, text, quiet, at)
        if self.dispatch_input == newest:
            return
        self.dispatch_input = newest
        if not self.dispatch_task or self.dispatch_task.done():
            self.dispatch_task = self.brain.observe(self.check_dispatch())

    async def check_dispatch(self):
        while self.dispatch_input:
            current = self.dispatch_input
            job, goal, text, quiet, at = current
            state = dict(words=text, quiet=quiet, partial=at is None, goal=goal, number=job.number,
                         last=job.evidence[-1:], proposed=job.proposed, body=self.brain.physical,
                         context=self.conversation())
            answer = await self.judge(state, DISPATCH)
            if current is not self.dispatch_input:
                continue
            self.dispatch_input = None
            action, confidence = answer.get("dispatch", ("hold", 0))
            if job.status != "working" or job.request != goal:
                return
            self.note("dispatch", number=job.number, action=action, confidence=confidence, partial=at is None)
            if action == "change" and at and not any(at in task.sources for task in self.brain.tasks):
                # Even if Luna only answers, the job must see these words before it acts or finishes.
                job.instructions.append(text)
                job.sources[at] = text
                job.replan = True
            if action == "continue":
                self.brain.attending.discard(at)
                self.brain.settle()

    def assigned(self, at, action, task):
        # A follow-up updates the original job. Only one check owns its progress.
        if self.setback and self.setback.job is task and action in ("pause", "cancel", "revise", "resume"):
            self.resolved()
        source = self.open.get(at)
        if source:
            task.sources.setdefault(at, source.words)
        old = next((item for item in self.open.values() if item.job is task), None)
        if old:
            if action in ("cancel", "pause"):
                del self.open[old.at]
            else:
                old.start_pending = False
                old.speech = ""
                old.checked = None
                old.due = time.monotonic()
                old.checks = 0
            if at != old.at and action not in ("cancel", "pause"):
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
            # An accepted schedule now owns this work. Only its deadline may start it.
            if not item.job and any(call.name == "schedule_task" and call.result.get("ok") for call in reply.calls):
                self.open.pop(item.at, None)
                continue
            item.due = time.monotonic()
            if any(call.arguments.get("reason") == "asked_to_wait" for call in reply.calls):
                self.hold = True
                self.open.pop(item.at, None)

    def snapshot(self, item):
        job = item.job
        active = self.brain.active()
        finished = [task for task in self.brain.tasks if task not in active][-3:]
        return dict(request=job.request if job else item.words, quiet=item.quiet, latest=None if job else self.latest,
                    commitments=[(task.number, task.status, len(task.instructions), len(task.sources))
                                 for task in (active + finished if not job else [job])],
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

    async def power(self, change):
        answer = await self.judge(dict(change=change, context=self.conversation()), POWER)
        if answer.get("notice", ("tell",))[0] == "quiet":
            return
        self.brain.pending.append((None, "Mention the low battery briefly: " + str(change["now"])))

    def resolved(self):
        if self.setback:
            self.setback.cleared.set()
            self.setback = None

    def block(self, reason):
        if not reason:
            self.resolved()
            return
        job = next((job for job in self.brain.tasks if job.status == "working"), None)
        if job and (not self.setback or self.setback.job is not job):
            now = time.monotonic()
            self.setback = Setback(job, reason, now, now + 2)

    def outcome(self, job, step):
        result = step["result"]
        goal = result.get("goal") or {}
        failed = result.get("ok") is False or goal.get("state") == "failed"
        issue = self.setback
        action = step["action"]
        stalled = (action == "check_distances" and self.brain.physical.get("block")
                   and len(job.evidence) >= 2 and job.evidence[-2].get("action") == action)
        if not failed and not stalled:
            recovered = issue and issue.failed and issue.failed["action"] == action
            if recovered or action in ("navigate_to", "move", "drive", "turn"):
                self.resolved()
            return
        now = time.monotonic()
        reason = goal.get("reason") or result.get("error") or self.brain.physical.get("block") or f"{action} failed"
        if not issue or issue.job is not job or issue.failed and issue.reason != reason:
            self.resolved()
            self.setback = Setback(job, reason, now, now)
        self.setback.reason = reason
        issue = self.setback
        issue.failed = step
        issue.due = now

    async def assess(self, issue, proposed=None):
        job = issue.job
        voice = self.brain.voice
        if not issue.decision:
            self.brain.feel(f"Bloop's job hit a problem: {issue.reason}")
        pending = bool(issue.speech or voice.asking or voice.mouth.lines)
        state = dict(update_pending=pending, seconds_since_update=job.seconds_since_update(),
                     reason=issue.reason, seconds=round(time.monotonic() - issue.since, 1),
                     goal=job.request, body=self.brain.physical, attempts=job.evidence[-4:],
                     context=self.conversation(), previous=issue.decision, failed=issue.failed,
                     proposed=proposed, rejected=issue.rejected)
        answer = await self.judge(state, SETBACK if proposed else STATUS)
        if issue is not self.setback or job.status != "working":
            return
        if not proposed and (job.proposed or issue.due != float("inf")):
            return
        issue.due = time.monotonic() + RECHECK
        choice, confidence = answer.get("response", ("unavailable", 0))
        self.note("setback", number=job.number, reason=issue.reason, proposed=proposed, decision=choice, confidence=confidence)
        issue.decision = choice
        if choice == "quiet":
            issue.speech = ""
        elif choice == "explain" and not (pending or voice.asking or voice.mouth.lines):
            issue.speech = "Explain this setback briefly and what remains. Don't claim the job has ended."
        elif choice == "help":
            self.brain.update(time.monotonic(), "pause", job.number, "", "")
            self.brain.pending.append((None, f"Job {job.number} paused because of {issue.reason}. Ask for the specific help needed to continue."))
        return choice

    async def approve(self, job, calls, deadline):
        """Keep Terra's exact proposal while waiting. Only replan on an explicit decision."""
        failures = 0
        while self.setback and self.setback.job is job:
            if job.replan or time.monotonic() >= deadline:
                return False
            issue = self.setback
            choice = await self.assess(issue, calls)
            if job.status != "working" or job.replan:
                return False
            if issue is not self.setback:
                continue
            if choice == "replan":
                issue.rejected = calls
                return False
            failures = failures + 1 if choice == "unavailable" else 0
            if failures == 2:
                self.note("jev_fallback", number=job.number)
            if failures == 2 or choice in ("continue", "explain"):
                issue.rejected = []
                return True
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                return False
            try:
                await asyncio.wait_for(issue.cleared.wait(), min(RECHECK, remaining))
            except TimeoutError:
                pass
        return not job.replan

    def tick(self):
        """Called on the existing body tick. No model call blocks this loop."""
        voice = self.brain.voice
        if not voice or not voice.connected or voice.ending:
            return
        now = time.monotonic()
        issue = self.setback
        if (issue and issue.job.status == "working" and now >= issue.due
                and not (issue.job.proposed or issue.speech or voice.asking or voice.mouth.lines)):
            issue.due = float("inf")
            self.brain.observe(self.assess(issue))
        for item in list(self.open.values()):
            if issue and item.job is issue.job:
                continue
            if item.checking or voice.person_since and not item.job:
                continue
            state = self.snapshot(item)
            if item.checked is not None and state != item.checked:
                if item.start_pending or item.speech:
                    self.note("monitor_stale", request=item.words, reason="evidence changed")
                item.start_pending = False
                item.speech = ""
                item.checks = item.failures = 0
                item.due = now
            if item.start_pending:
                if self.can_start():
                    self.start(item)
                continue
            if now < item.due or state["pending_speech"]:
                continue
            if item.at in self.brain.attending and now < item.at + 4:
                continue
            item.checked = state
            item.checking = True
            self.brain.observe(self.check(item, state, now))

    async def decisions(self, item, state, now):
        voice = self.brain.voice
        context = dict(state, age=round(now - item.at, 2), context=self.conversation(),
                       body=self.brain.physical, where=self.where, thinking=bool(voice.asking),
                       speaking=bool(voice.mouth.lines), running=[self.tool_record(call) for call in voice.running],
                       todos=copy.deepcopy(voice.todos))
        del context["latest"], context["commitments"]
        if item.job:
            context["seconds_since_update"] = item.job.seconds_since_update()
            return await self.judge(context, QUESTIONS)

        # Only this utterance can authorize a new job. Later words can explain
        # how it relates to other work, but cannot turn a fragment into a command.
        intent = dict(request=item.words, quiet=item.quiet, heard=state["heard"], tools=state["tools"])
        checks = [self.judge(context, QUESTIONS), self.judge(intent, INTENT)]
        if state["commitments"]:
            choices = {"separate": "Independent of all these jobs"}
            jobs = []
            for number, *_ in state["commitments"]:
                task = self.brain.job(number)
                jobs.append(dict(number=number, goal=task.request, status=task.status,
                                 sources=[task.sources[at] for at in sorted(task.sources)],
                                 instructions=list(task.instructions), findings=task.report,
                                 recent=copy.deepcopy(task.evidence[-4:])))
                choices[f"link_{number}"] = f"Job {number} already covers this request, even if incomplete"
                if task.status in ("pending", "working") and item.at > task.heard_at:
                    choices[f"amend_{number}"] = f"Add a missing instruction to job {number} without replacing its goal"
            match = {"type": "choice", "criteria": choices,
                     "instructions": "How does THIS request relate to the jobs? A later confirmation may have started the job. Link work already assigned. Amend only for an explicit extra instruction in this request."}
            checks.append(self.judge(dict(context, commitments=jobs), {"match": match}))
        answers = {}
        for result in await asyncio.gather(*checks):
            answers.update(result)
        if state["commitments"] and answers.get("match", ("",))[0] not in choices:
            answers.pop("match", None)
        return answers

    async def check(self, item, state, now):
        try:
            answers = await self.decisions(item, state, now)
        finally:
            item.checking = False
        if self.open.get(item.at) is not item or state != self.snapshot(item):
            self.note("monitor_stale", request=item.words)
            return
        required = set(QUESTIONS)
        if not item.job and answers.get("speech", ("",))[0] != "clarify":
            required.add("work")
            if state["commitments"] and answers.get("work", ("",))[0] == "start":
                required.add("match")
        if not required <= answers.keys():
            item.failures += 1
            item.due = now + (1 if item.failures == 1 else 4 if item.failures == 2 else float("inf"))
            self.note("monitor_declined", request=item.words, reason="missing judgment")
            return
        item.failures = 0
        item.checks += 1
        item.due = now + (4 if item.checks == 1 else 30)
        owed = answers["owed"][0]
        work = answers.get("work", ("leave",))[0]
        match = answers.get("match", ("separate",))[0]
        speech = answers["speech"][0]
        self.note("monitor_check", request=item.words, work=work, match=match, speech=speech, owed=owed,
                  open_requests=len(self.open), age=round(now - item.at, 2))
        job = item.job
        voice = self.brain.voice
        item.speech = ""
        if owed != "open":
            if work != "leave" or speech != "quiet":
                self.note("monitor_declined", request=item.words, reason=owed)
            if job not in self.brain.active():
                self.open.pop(item.at)
            return
        running = any(call in voice.running for call in item.calls)
        action = choose(answers, assigned=bool(job), running=running, busy=running or job in self.brain.active())
        if voice.person_since or item.at in self.brain.attending:
            self.note("monitor_declined", request=item.words, action=action, reason="conversation active")
            return
        if action.startswith(("link_", "amend_")):
            operation, number = action.split("_")
            self.note("monitor_action", action=operation, request=item.words, number=int(number))
            self.brain.associate(self.brain.job(int(number)), operation, item.at, item.words)
        elif action == "start":
            if self.can_start():
                self.start(item)
            else:
                item.start_pending = True
                self.note("monitor_deferred", request=item.words, reason="waiting for free worker or conversation")
        elif action != "quiet":
            item.speech = action
        elif not job and not running and item.checks >= 2:
            # Keep an unresolved request available for new evidence without polling forever.
            item.due = float("inf")

    def can_start(self):
        return not self.hold and self.brain.free.is_set() and not self.brain.occupied() and not self.brain.voice.asking

    def start(self, item):
        item.start_pending = False
        voice = self.brain.voice
        if voice.answering == item.at:
            voice.answering = voice.waiting_since = None
            voice.settle()
        self.note("monitor_action", action="start", request=item.words)
        result = self.brain.update(item.at, "start", None, item.words, "")
        if result["ok"]:
            self.brain.job(result["number"]).context = item.context

    def next_result(self):
        """Choose one result only when conversation has an opening. Never race the ordinary queue."""
        voice = self.brain.voice
        if self.hold or voice.mouth.lines or not voice.connected:
            return
        issue = self.setback
        if issue and issue.speech and not voice.waiting_since:
            result = dict(number=issue.job.number, request=issue.job.request, obstacle=issue.reason, evidence=issue.job.evidence[-3:], now=issue.speech)
            issue.speech = ""
            self.note("monitor_action", action="explain", number=issue.job.number)
            return Call("", "recovery", {}, time.monotonic(), result=result)
        for item in self.open.values():
            if issue and item.job is issue.job:
                continue
            if not item.speech or item.checked != self.snapshot(item):
                continue
            if voice.waiting_since and voice.answering != item.at:
                continue
            if item.job and any(task is item.job for task, _ in self.brain.pending):
                continue
            if item.speech == "clarify":
                return self.recovery(item)
            for call in voice.news:
                if item.owns(call):
                    self.note("monitor_action", action="promote", request=item.words)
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
        if item.job:
            result["number"] = item.job.number
        self.note("monitor_action", action=item.speech, request=item.words)
        item.speech = ""
        return Call("", "recovery", {}, item.at, result=result)
