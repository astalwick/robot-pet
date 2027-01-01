"""Bloop's work and awareness outlive any one conversation.

There is one body. Each intention keeps its own evidence, even when another
request interrupts it. A question can hold the next action, never the thinking.
Only an actual edit retires a plan. Speech and physical observations can both
give Bloop something to attend to, even with no task running.
"""

import asyncio
import json
import time
from dataclasses import dataclass, field

from voice3 import alerts, tools, words
from voice3.conversation import Call, Message

ASSIGN = tools.tool(
    "task", "Give the body physical work, or change an existing task. Use report to attach a reporting instruction without restarting physical work.",
    say=tools.SAY,
    action={"type": "string", "enum": ["start", "queue", "queue_always", "report", "revise", "cancel", "pause", "resume"]},
    number={"type": ["integer", "null"], "description": "null to start, otherwise the existing task number. For queue give the job to follow."},
    request={"type": "string", "description": "Full current goal including sequence, constraints and reporting instructions. Empty for cancel/pause."},
)
FINISH = tools.tool(
    "finish", "After checking the evidence against the request, return private findings to the conversation. Include every requested observation, linked to the original direction and place, failures and unfinished steps.",
    status={"type": "string", "enum": ["done", "incomplete"]},
    report={"type": "string", "description": "What happened, what you found and what remains. Use the person's language."},
)
BODY = {"navigate_to", "move", "turn", "drive", "move_head", "look", "wait", "create_place"}
TIMER = tools.tool(
    "set_timer", "Schedule a spoken reminder. It will interrupt ordinary speech automatically, even across sessions.",
    seconds={"type": "number", "description": "Seconds until this cue."},
    note={"type": "string", "description": "The exact short sentence Bloop should say aloud when due."},
)
SCHEDULE = tools.tool(
    "schedule_task", "Schedule an explicitly requested delayed physical action. Use set_timer for reminders instead. Cancel by exact request with cancel_timer.",
    seconds={"type": "number", "description": "Delay until starting work."},
    request={"type": "string", "description": "Self-contained task, including requested reporting."},
)
TELL = tools.tool(
    "tell", "Report a requested milestone or important finding now, while continuing the job. Call alone.",
    finding={"type": "string", "description": "What just happened, grounded in the evidence."},
)
RESUME_SPEECH = tools.tool("resume_speech", "Release a previous request to wait quietly when explicitly invited to continue.")
TALK_TOOLS = [tool for tool in tools.TOOLS if tool["name"] not in BODY | {"stop_moving", "set_timer"}] + [ASSIGN, TIMER, SCHEDULE, RESUME_SPEECH]
WAIT = tools.tool(
    "wait", "Hold the current position. If asked for a timed cue, supply it here so the timer speaks it at the end of the hold.",
    seconds={"type": "number", "description": "How long to wait, up to 60 seconds."},
    cue={"type": ["string", "null"], "description": "Exact brief time-up announcement, or null for a silent wait."},
)
WORK_TOOLS = [tool for tool in tools.TOOLS if tool["name"] in (BODY - {"wait"}) | {
    "show_pictures", "where_am_i", "check_distances", "check_health", "check_navigation", "inspect_speaker_direction", "update_todos"
}] + [WAIT, TELL, FINISH]
TALK = """You handle the conversation. Answer the newest question immediately. Use task for physical requests.
Start only when there is no active work. A confirmation of an existing job never starts it again.
Use queue for a distinct errand requiring the first to succeed, queue_always if explicitly independent even on failure.
Give the preceding job number, or null for a job just started in this reply. Keep existing jobs for follow-ups.
Use schedule_task only for explicit delayed work. Set a timer for each requested cue, including intermediate warnings. Its note will be spoken verbatim.
You alone speak. The body supplies private findings. Give the final report only when the task_result arrives,
honoring all reporting instructions. Speak only the missing part if interrupted. Do not volunteer a report twice. A timed cue is spoken automatically. Report only remaining findings.
Preserve the person's goal, don't prescribe how to move. Use task(action=report) whenever they add or change
how or when to tell them findings, even in the next breath. A promise alone does not update the job.
Use revise for a changed physical plan, cancel when called off. Report a block honestly at a natural pause.
Questions about work need answers from the available evidence. Keep doing unrelated work. Handle conversation,
stories, timers, personal lists and web searches yourself. A finished search deserves its answer promptly.
If asked to do work and tell a story, start the task and tell the story in full in the same reply."""
FACE = "Your face reacts by itself to what happens and what you say. Use set_expression only when the person asks you to show something on your face."
WORK = """You control Bloop's body. Pursue the current request only. The conversation is handled separately.
For a return trip use starting_position on the same map. Use the tools to do the work well. Keep track of where the head and body point. Each move, turn and head look
returns a picture. Check the evidence, adapt to failures, and never follow a failed prerequisite as if successful.
A job is finished when everything that was asked for is done, and done well. Before you finish, check your work against what was asked. It is your responsibility to adapt: think it through, and use your tools and your movement to overcome obstacles.
When a job takes several steps, keep a to-do list as the work goes on, updated in the same reply as your next action. Write down what each view showed: older pictures are put away, and your findings stay. Mark a task done only when you have its result, not when you have tried.
One spot shows only part of a room. To search or inspect a place, move through it and look from several spots, behind and around what blocks your view. Saved places are only starting points: navigate_to also takes any point on the map. What you have not seen is still unchecked.
Behind may require turning the body because the head stops at 120 degrees. Track directions relative to the initial pose.
Use tell as each requested milestone happens, before taking the next step. Do not invent findings. Always include the actual visual details even if the conversation has not yet asked for them.
The latest three views follow the evidence. Retrieve earlier views by ID with show_pictures.
Use the pose and position in each caption to avoid repeating a view unnecessarily. Call only independent tools together. Use empty say. No narration. End by calling finish alone with an accurate report.
You are handed the current request and all attempts, including those before revisions. Do not repeat completed work."""


@dataclass(eq=False)
class Intention:
    number: int
    request: str
    heard_at: float
    instructions: list[str] = field(default_factory=list)
    status: str = "pending"
    evidence: list = field(default_factory=list)
    steps: int = 0
    elapsed: float = 0
    requires_success: bool = True
    assigned: tuple = ()
    after: int | None = None
    replan: bool = False
    proposed: list = field(default_factory=list)
    context: list = field(default_factory=list)
    dispatched_at: float = 0
    report: str = ""
    starting_position: dict | None = None
    sources: dict[float, str] = field(default_factory=dict)
    todos: list[dict] = field(default_factory=list)
    last_update: float | None = None

    def seconds_since_update(self):
        if self.last_update is not None:
            return round(time.monotonic() - self.last_update, 1)


class Brain:
    def __init__(self, wheels, think, note):
        self.wheels = wheels
        self.think = think
        self.note = note
        self.jev_client = None
        self.monitor = None
        self.face = None
        self.tasks = []
        self.next_number = 1
        self.pictures = {}
        self.log = []
        self.timers = []
        self.todos = []     # the list of the job under way
        self.direction = None
        self.voice = None
        self.worker = None
        self.pending = []  # (task or None, report), delivered in order at a gap in the conversation
        self.physical = {}
        self.attending = set()  # committed utterances still able to change the plan
        self.free = asyncio.Event()
        self.free.set()
        self.observers = set()
        self.heard = {}
        self.delivering = []
        self.glanced = False
        self.max_steps, self.max_minutes = 60, 7

    def listen(self, voice):
        self.voice = voice
        voice.brain = self
        voice.log, voice.pictures, voice.timers = self.log, self.pictures, self.timers
        self.direction = voice.direction
        self.max_steps, self.max_minutes = voice.max_steps, voice.max_minutes

    def expire_chat(self):
        keep = {task.number for task in self.active()}
        keep.update(task.after for task in self.active())
        keep.update(task.number for task, _ in self.pending if task)
        pictures = {number for job in self.tasks if job.number in keep
                    for step in job.evidence for number in step.get("pictures", [])}
        for number in self.pictures.keys() - pictures:
            del self.pictures[number]
        recent = [job for job in self.tasks if job.number not in keep][-3:]
        self.tasks = [job for job in self.tasks if job.number in keep or job in recent]

    def active(self):
        return [task for task in self.tasks if task.status in ("pending", "working", "paused")]

    def job(self, number):
        return next((job for job in self.tasks if job.number == number), None)

    def ready(self, task):
        if task.status != "pending":
            return False
        prior = self.job(task.after)
        return not prior or prior.status == "done" or prior.status == "incomplete" and not task.requires_success

    def occupied(self):
        return any(task.status == "working" or self.ready(task) for task in self.tasks)

    def next_job(self):
        for task in self.tasks:
            if self.ready(task):
                return task
            if task.status != "pending" or not task.after:
                continue
            prior = self.job(task.after)
            if prior.status == "cancelled":
                task.status = "cancelled"
            elif prior.status == "incomplete":
                self.complete(task, "incomplete", f"Skipped {task.request} because job {prior.number} failed.")
        return None

    def state(self):
        return {"physical": self.physical, "asked_to_wait": bool(self.monitor and self.monitor.hold), "tasks": [
            {"number": task.number, "request": task.request, "instructions": task.instructions, "status": task.status, "recent": task.evidence[-3:]}
            for task in self.active()]}

    def observe(self, coroutine):
        observer = asyncio.create_task(coroutine)
        self.observers.add(observer)
        observer.add_done_callback(self.observers.discard)
        return observer

    def hearing(self, text, quiet, heard_at=None):
        if words.is_only_stop(text):
            return
        self.free.clear()
        if self.monitor:
            self.monitor.dispatch(text, quiet, heard_at)
        self.attending.discard(None)
        self.attending.add(heard_at)
        if heard_at:
            self.heard[heard_at] = text
            self.glanced = False
        elif not self.glanced and "bloop" in text.lower():
            self.glanced = True
            self.observe(self.glance())

    def feel(self, moment):
        if self.face:
            self.face.react(moment)

    async def glance(self):
        self.note("attention", effect="eyes up")
        await asyncio.to_thread(tools.send_voice_command, tools.DEFAULT_EYES_SOCKET, {"cmd": "look 0 -0.4"})
        await asyncio.sleep(1)
        await asyncio.to_thread(tools.send_voice_command, tools.DEFAULT_EYES_SOCKET, {"cmd": "look 0 0"})

    def answered(self, heard_at):
        self.heard = {at: text for at, text in self.heard.items() if at > heard_at}
        self.attending = {at for at in self.attending if at is None or at > heard_at}
        self.settle()

    def settle(self):
        if not self.voice or not self.voice.person_since:
            self.attending.discard(None)
        if not self.attending:
            self.free.set()

    def update(self, heard_at, action, number, request, say, *, scheduled=False):
        source = heard_at
        heard = {} if scheduled else {at: text for at, text in self.heard.items() if at <= heard_at}
        instructions = list(heard.values()) or [request]
        if self.voice and not self.voice.connected and action not in ("cancel", "pause", "report"):
            return {"ok": False, "reason": "Hearing disconnected. Wait for confirmation after reconnecting."}
        if action in ("start", "queue", "queue_always"):
            after = None
            if action != "start":
                after = self.job(number) if number else next(
                    (job for job in self.tasks if source in job.assigned and not job.after), None)
                if not after:
                    return {"ok": False, "reason": "Specify the job to follow."}
            # The same words can start one errand and queue another. Later
            # instructions (especially cancellation) don't claim a start.
            for job in self.tasks:
                if heard_at in job.assigned and job.after == (after.number if after else None):
                    if after and job.request != request:
                        return {"ok": False, "reason": "Already queued. Specify the last job to follow."}
                    self.note("already_assigned", number=job.number)
                    return {"ok": True, "number": job.number, "status": job.status}
            if not after and not scheduled and self.occupied():
                self.note("start_declined", request=request)
                return {"ok": False, "reason": "Work already assigned. Keep it, revise it, or queue a distinct errand.",
                        "tasks": self.state()["tasks"]}
            if after and after not in self.active():
                return {"ok": False, "reason": "The job to follow has ended. Check the result before starting."}
            if after and source in after.assigned:
                after.instructions = [after.request]
                after.replan = True
            elif after:     # words that queue an errand are not also an instruction for the job under way
                for job in self.tasks:
                    if source not in job.assigned and heard.get(source) in job.instructions:
                        job.instructions.remove(heard[source])
                        job.replan = True
            if after or any(source in job.sources for job in self.tasks):
                instructions = [request]
            task = Intention(self.next_number, request, heard_at, instructions, after=after.number if after else None)
            task.requires_success = action != "queue_always"
            task.assigned = tuple(heard) if source in heard and not after else (source,)
            task.sources.update(heard)
            if scheduled and self.occupied():
                task.status = "paused"
                self.pending.append((None, f"Scheduled job {task.number} is due but the body is busy. Ask when to do it: {request}"))
            self.tasks.append(task)
            self.next_number += 1
        else:
            task = next((item for item in self.active() if item.number == number), None)
            if not task:
                return {"ok": False, "reason": "no such active task"}
            if task.status == "paused" and action in ("resume", "revise") and self.occupied():
                return {"ok": False, "reason": "Another job is using the body."}
            if heard:
                instructions = [text for at, text in heard.items() if at not in task.sources]
                task.sources.update(heard)
            if action in ("report", "revise"):
                task.instructions.extend(instructions)
            if action == "report":
                if self.monitor:
                    self.monitor.assigned(source, action, task)
                self.note("report_instruction", number=number, words=instructions)
                return {"ok": True, "number": number, "status": task.status}
            if action in ("cancel", "revise"):
                self.pending = [(job, data) for job, data in self.pending if job is not task]
                if self.voice:
                    self.voice.news = [call for call in self.voice.news
                                       if call.name != "task_result" or call.result["number"] != task.number]
            if task.status == "working":
                self.worker.cancel()
                if self.wheels.busy():
                    self.wheels.halt(time.monotonic())
                    heard_at = time.monotonic()
            task.heard_at = heard_at
            task.status = {"pause": "paused", "cancel": "cancelled"}.get(action, "pending")
            if action == "revise":
                task.evidence.append({"previous_request": task.request})
                task.request = request
        if self.monitor:
            self.monitor.assigned(source, action, task)
        self.note("intention", number=task.number, action=action, request=task.request)
        return {"ok": True, "number": task.number, "status": task.status}

    def associate(self, task, action, at, words):
        """Link earlier words or add a missing instruction without restarting the job."""
        if action == "amend" and at not in task.sources:
            task.instructions.append(words)
            task.replan = True
        self.monitor.assigned(at, action, task)

    def suspend(self, status):
        if self.worker:
            self.worker.cancel()
        for task in reversed(self.active()):
            if status == "paused" and task.after and self.job(task.after).status in ("pending", "paused", "working"):
                continue
            task.status = status
        if self.monitor:
            self.monitor.clear()
        self.attending.clear()
        if status == "cancelled":
            self.timers[:] = [timer for timer in self.timers if timer.get("kind") != "task"]
            self.pending.clear()
            self.delivering.clear()
        self.heard.clear()
        self.free.set()

    def detach(self):
        self.suspend("paused")
        if self.face:
            self.face.showing("neutral", 0)     # the service sets it as a session ends
        for observer in self.observers:
            observer.cancel()
        if self.voice:
            calls = []
            for results, lines in self.delivering:
                if any(not line.over or line.sounded() != line.text for line in lines):
                    for result in results:
                        if result.name == "task_result":
                            result.result["already_heard"] = [line.sounded() for line in lines if line.sounded()]
                            calls.append(result)
            if self.voice.asking:
                calls.extend(self.voice.asked[1])
            calls.extend(self.voice.news)
            self.pending[:0] = [(self.job(call.result["number"]), call.result)
                                for call in calls if call.name == "task_result"]
            self.delivering.clear()
        self.voice = self.direction = self.wheels = self.think = None

    async def run(self):
        try:
            while True:
                if self.worker and self.worker.done():
                    if not self.worker.cancelled():
                        self.worker.result()
                    self.worker = None
                if not self.worker and self.think and (not self.voice or self.voice.connected):
                    task = self.next_job()
                    if task:
                        task.status = "working"
                        task.dispatched_at = time.monotonic()
                        self.worker = asyncio.create_task(self.pursue(task))
                        self.feel(f"Bloop starts on a job: {task.request}")
                if self.monitor:
                    self.monitor.tick()
                if self.face:
                    self.face.tick()
                self.deliver()
                self.observe_body(await tools.snapshot())
                await asyncio.sleep(0.2)
        finally:
            self.detach()
            await asyncio.gather(*self.observers, *([self.worker] if self.worker else []), return_exceptions=True)
            if self.jev_client:
                await self.jev_client.aclose()

    def observe_body(self, around):
        if not around:
            return
        if self.monitor:
            self.monitor.where = tools.right_now(around)
        battery = around.get("motor_battery", {})
        current = {"battery": battery.get("percent_estimate"), "block": around.get("drive_status", {}).get("safety_reason")}
        old, self.physical = self.physical, current
        if self.monitor and old.get("block") != current["block"]:
            self.monitor.block(current["block"])
        if old and old != current:
            change = {"before": old, "now": current}
            self.note("observation", **change)
            if self.voice:
                self.log.append(Message("developer", "Body changed: " + json.dumps(change)))
            charge = current["battery"]
            if charge is not None and charge <= 10 and (old["battery"] or 0) > 10:
                self.note("attention", effect="tell person")
                if self.monitor and self.voice:
                    self.observe(self.monitor.power(change))
                else:
                    self.pending.append((None, "Body change worth mentioning briefly: " + json.dumps(change)))

    def report(self, task, text, kind):
        result = dict(number=task.number, goal=task.request, instructions=list(task.instructions),
                      status=task.status, findings=text, report_type=kind, step=len(task.evidence))
        cues = [step["result"]["announced"] for step in task.evidence
                if isinstance(step.get("result"), dict) and "announced" in step["result"]]
        if cues:
            result["already_announced"] = cues
        self.pending.append((task, result))
        self.feel(f"Bloop's job is {task.status}. {text}")

    def deliver(self):
        voice = self.voice
        if not voice or voice.ending or not voice.connected:
            return
        for calls, lines in list(self.delivering):
            if not all(line.over for line in lines):
                continue
            self.delivering.remove((calls, lines))
            if any(line.sounded() for line in lines):
                for call in calls:
                    if call.name in ("task_result", "recovery") and call.result:
                        if job := self.job(call.result.get("number")):
                            job.last_update = time.monotonic()
            if any(line.sounded() != line.text for line in lines):
                self.note("interrupted_result", names=[call.name for call in calls])
                # A recovery is already the second chance. Keep ordinary results deliverable.
                for call in calls:
                    if call.name == "task_result" and call.result:
                        call.result["already_heard"] = [line.sounded() for line in lines if line.sounded()]
                    if call.name != "recovery":
                        voice.news.append(call)
            else:
                for call in calls:
                    if call.name == "task_result" and call.result:
                        self.log.append(Message("developer", f"Reported job {call.result['number']}: {call.result['findings']}"))
        if not self.pending:
            return
        if voice.busy() or self.monitor and self.monitor.hold:
            index = next((i for i, (task, _) in enumerate(self.pending) if task), None)
            if index is None:
                return
        else:
            index = 0
        task, result = self.pending.pop(index)
        if task is None:
            self.log.append(Message("developer", result))
            voice.unseen_at = time.monotonic()
        else:
            self.note("task_result", **result)
            voice.news.append(Call("", "task_result", {}, time.monotonic(), result=result))

    async def pursue(self, task):
        """One planner follows a request across exchanges. A revision cancels this coroutine, preserving its evidence."""
        started = time.monotonic()
        try:
            await self.plan(task, started)
        finally:
            task.elapsed += time.monotonic() - started

    async def work_context(self, task):
        # Retain the full record on the job. Old images cost nothing until requested again.
        history = []
        for step in task.evidence[:-6]:
            if "action" not in step:
                history.append(step)
                continue
            summary = {key: step[key] for key in ("action", "arguments", "captions") if key in step}
            result = step.get("result")
            if isinstance(result, dict):
                summary.update({key: result[key] for key in ("ok", "error", "announced", "note") if key in result})
                if result.get("goal"):
                    summary["outcome"] = result["goal"]["state"]
            else:
                summary["result"] = result
            history.append(summary)
        request = dict(goal=task.request, instructions=list(task.instructions), earlier=history,
                       evidence=task.evidence[-6:], body=self.physical)
        if around := await tools.snapshot():
            if task.steps == 1:
                here = tools.where_am_i(around)
                if here.get("localized") and here["position"]:
                    task.starting_position = {"map": here["map"], **here["position"]}
            request["where"] = tools.right_now(around)
        request["starting_position"] = task.starting_position
        request["your_to_do_list"] = task.todos
        if task.context:
            request["conversation_at_request"] = task.context
        issue = self.monitor.setback if self.monitor else None
        if issue and issue.job is task and issue.rejected:
            request["reconsider"] = {"failed": issue.failed, "reason": issue.reason, "rejected": issue.rejected,
                                     "instruction": "Choose a different approach or report why you cannot continue."}
        context = [{"role": "developer", "content": WORK}, {"role": "user", "content": json.dumps(request)}]
        photos = [number for item in task.evidence if item.get("action") != "show_pictures"
                  for number in item.get("pictures", [])][-3:]
        if task.evidence and task.evidence[-1].get("action") == "show_pictures":
            photos.extend(task.evidence[-1].get("pictures", []))
        for number in dict.fromkeys(photos):
            context.append({"role": "user", "content": self.pictures[number]})
        return context

    async def plan(self, task, started):
        self.todos = task.todos
        while task.steps < self.max_steps and task.elapsed + time.monotonic() - started < self.max_minutes * 60:
            task.replan = False
            task.steps += 1
            self.note("plan", number=task.number, step=task.steps)
            context = await self.work_context(task)
            for attempt in range(2):
                calls = []
                try:
                    async for piece in self.think(context, "required"):
                        if piece[0] == "call":
                            calls.append(piece[1:3])
                    break
                except Exception as error:
                    self.note("api_error", provider="OpenAI worker", reason=alerts.reason(error))
                    if attempt:
                        last = next((step["action"] for step in reversed(task.evidence)
                                     if isinstance(step.get("result"), dict) and step["result"].get("ok")), None)
                        reason = "Planning failed twice."
                        if last:
                            reason += f" Last accepted action: {last}."
                        self.complete(task, "incomplete", reason)
                        return
            if not self.free.is_set():
                task.proposed = calls
                self.note("held", number=task.number)
                await self.free.wait()
                task.proposed = []
                self.note("released", number=task.number)
            # An added instruction can arrive while Terra is thinking. Keep completed
            # actions, but don't dispatch a plan (even finish) that never saw it.
            if task.replan:
                self.note("plan_outdated", number=task.number)
                continue
            if not calls:
                break
            if len(calls) == 1 and calls[0][0] == "finish":
                self.complete(task, **calls[0][1])
                return
            if self.monitor and self.monitor.setback:
                task.proposed = calls
                try:
                    deadline = started + self.max_minutes * 60 - task.elapsed
                    approved = await self.monitor.approve(task, calls, deadline)
                finally:
                    task.proposed = []
                if task.status != "working":
                    return
                if not approved:
                    continue
            before = time.monotonic()
            try:
                await asyncio.gather(*(self.act(task, name, arguments) for name, arguments in calls if name != "finish"))
            finally:
                if any(name == "navigate_to" for name, _ in calls):
                    task.elapsed -= time.monotonic() - before
        self.complete(task, "incomplete", "I couldn't finish that job.")

    async def act(self, task, name, arguments):
        await self.free.wait()
        self.note("tool", name=name, arguments=arguments, number=task.number)
        item = {"action": name, "arguments": arguments}
        task.evidence.append(item)
        try:
            if name == "tell":
                self.report(task, arguments["finding"], "milestone")
                result = {"ok": True, "queued": True}
            else:
                result = await tools.run(self, task.dispatched_at or task.heard_at, name, arguments)
        except asyncio.CancelledError:
            item["result"] = "interrupted"
            raise
        except Exception as error:
            result = {"ok": False, "error": str(error)}
        views = result.pop("views", [])
        if views:
            if name == "show_pictures":
                item["pictures"] = result["shown"]
            else:
                item["pictures"] = [next(number for number, view in self.pictures.items() if view is views)]
            item["captions"] = [self.pictures[number][0]["text"] for number in item["pictures"]]
        if name == "wait" and result.get("ok") and arguments.get("cue") and self.voice:
            self.voice.announce(arguments["cue"])
            result["announced"] = arguments["cue"]
        item["result"] = result
        if self.monitor and name != "update_todos":     # a slip in the list is no trouble for the body
            self.monitor.outcome(task, item)
        self.note("tool_result", name=name, result=result, number=task.number)

    def complete(self, task, status, report):
        if self.monitor and self.monitor.setback and self.monitor.setback.job is task:
            self.monitor.resolved()
        task.status, task.report = status, report
        self.note("finished", number=task.number, status=status, report=report)
        self.report(task, report, "final")
