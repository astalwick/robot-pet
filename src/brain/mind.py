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

from brain import attention
from voice3 import tools, words
from voice3.conversation import Call, Message

ASSIGN = tools.tool(
    "task", "Give the body physical work, or change an existing task. Use report to attach a reporting instruction without restarting physical work.",
    say=tools.SAY,
    action={"type": "string", "enum": ["start", "report", "revise", "cancel", "pause", "resume"]},
    number={"type": ["integer", "null"], "description": "null for new work, otherwise the existing task number."},
    request={"type": "string", "description": "Full current goal including sequence, constraints and reporting instructions. Empty for cancel/pause."},
)
FINISH = tools.tool(
    "finish", "After checking the evidence against the request, return private findings to the conversation. Include every requested observation, linked to the original direction and place, failures and unfinished steps.",
    status={"type": "string", "enum": ["done", "incomplete"]},
    report={"type": "string", "description": "What happened, what you found and what remains. Use the person's language."},
)
BODY = {"navigate_to", "move", "turn", "drive", "move_head", "look", "wait", "create_place"}
TALK_TOOLS = [tool for tool in tools.TOOLS if tool["name"] not in BODY | {"stop_moving"}] + [ASSIGN]
WORK_TOOLS = [tool for tool in tools.TOOLS if tool["name"] in BODY | {
    "where_am_i", "check_distances", "check_health", "check_navigation", "inspect_speaker_direction"
}] + [FINISH]
TALK = """You handle the conversation. Answer the newest question immediately. Use task for physical requests.
You alone speak. The body supplies private findings. Give the final report only when the task_result arrives,
honoring all reporting instructions. Speak only the missing part if interrupted. Do not volunteer a report twice.
Preserve the person's goal, don't prescribe how to move. Use task(action=report) whenever they add or change
how or when to tell them findings, even in the next breath. A promise alone does not update the job.
Use revise for a changed physical plan, cancel when called off. Report a block honestly at a natural pause.
Questions about work need answers from the available evidence. Keep doing unrelated work. Handle conversation,
stories, timers, personal lists and web searches yourself. A finished search deserves its answer promptly.
If asked to do work and tell a story, start the task and tell the story in full in the same reply."""
WORK = """You control Bloop's body. Pursue the current request only. The conversation is handled separately.
Use the tools to do the work well. Keep track of where the head and body point. Each move, turn and head look
returns a picture. Check the evidence, adapt to failures, and never follow a failed prerequisite as if successful.
Behind may require turning the body because the head stops at 120 degrees. Track directions relative to the initial pose.
Do not invent findings. Always include the actual visual details even if the conversation has not yet asked for them.
All task pictures follow the evidence in order. Call only independent tools together. Use empty say. No narration. End by calling finish alone with an accurate report.
You are handed the current request and all attempts, including those before revisions. Do not repeat completed work."""


@dataclass
class Intention:
    number: int
    request: str
    heard_at: float
    instructions: list[str] = field(default_factory=list)
    status: str = "pending"
    evidence: list = field(default_factory=list)
    steps: int = 0
    since: float = field(default_factory=time.monotonic)
    report: str = ""
    sources: dict[float, str] = field(default_factory=dict)


class Brain:
    def __init__(self, wheels, think, note, judge=None):
        self.wheels = wheels
        self.think = think
        self.note = note
        self.judge = judge
        self.monitor = None
        self.tasks = []
        self.pictures = {}
        self.log = []
        self.timers = []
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

    def active(self):
        return [task for task in self.tasks if task.status in ("pending", "working", "paused")]

    def state(self):
        return {"physical": self.physical, "tasks": [
            {"number": task.number, "request": task.request, "instructions": task.instructions, "status": task.status, "recent": task.evidence[-3:]}
            for task in self.active()]}

    def observe(self, coroutine):
        observer = asyncio.create_task(coroutine)
        self.observers.add(observer)
        observer.add_done_callback(self.observers.discard)

    def hearing(self, text, quiet, heard_at=None):
        if words.is_only_stop(text):
            return
        self.free.clear()
        if heard_at:
            self.heard[heard_at] = text
            self.attending.add(heard_at)
            self.glanced = False
            self.quiet = quiet
        elif not self.glanced and "bloop" in text.lower():
            self.glanced = True
            self.observe(self.glance())

    async def glance(self):
        self.note("attention", effect="eyes up")
        await asyncio.to_thread(tools.send_voice_command, tools.DEFAULT_EYES_SOCKET, {"cmd": "look 0 -0.4"})
        await asyncio.sleep(1)
        await asyncio.to_thread(tools.send_voice_command, tools.DEFAULT_EYES_SOCKET, {"cmd": "look 0 0"})

    async def advice(self, heard_at):
        """One bounded second opinion on the utterance Luna is about to answer."""
        if not self.judge or heard_at not in self.heard:
            return
        tasks = self.active()
        state = {"task": tasks[0].request if tasks else None, "speaking": bool(self.voice.mouth.lines),
                 "stage": "final", "newest": self.heard[heard_at], "quiet": self.quiet}
        try:
            async with asyncio.timeout(0.3):
                answers = await self.judge(state, attention.QUESTIONS)
        except TimeoutError:
            self.note("judgment_failed", reason="deadline")
            return
        if not answers:
            return
        hints = {key: answers[key][0] for key in attention.SELECTED if key in answers}
        self.note("advice", words=state["newest"], hints=hints)
        return ("Fallible second opinion on the latest words. Verify against the conversation. "
                "report means update reporting only with task(action=report). revise suggests physical changes. "
                "background suggests an aside. unclear means check who is addressed. " + json.dumps(hints))

    def answered(self, heard_at):
        self.heard = {at: text for at, text in self.heard.items() if at > heard_at}
        self.attending = {at for at in self.attending if at > heard_at}
        self.settle()

    def settle(self):
        if not self.attending and not (self.voice and self.voice.person_since):
            self.free.set()

    def update(self, heard_at, action, number, request, say):
        source = heard_at
        instructions = [text for at, text in self.heard.items() if at <= heard_at] or [request]
        if action == "start":
            task = Intention(len(self.tasks) + 1, request, heard_at, instructions)
            self.tasks.append(task)
        else:
            task = next((item for item in self.active() if item.number == number), None)
            if not task:
                return {"ok": False, "reason": "no such active task"}
            task.instructions.extend(instructions)
            if action == "report":
                if self.monitor:
                    self.monitor.assigned(source, action, task)
                self.note("report_instruction", number=number, words=instructions)
                return {"ok": True, "number": number, "status": task.status}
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
        if action == "amend":
            task.instructions.append(words)
        self.monitor.assigned(at, action, task)

    def suspend(self, status):
        if self.worker:
            self.worker.cancel()
        for task in self.active():
            task.status = status
        if self.monitor:
            self.monitor.clear()
        self.attending.clear()
        self.pending.clear()
        self.heard.clear()
        self.delivering.clear()
        self.free.set()

    def detach(self):
        self.suspend("paused")
        self.voice = None

    async def run(self):
        try:
            while True:
                if self.worker and self.worker.done():
                    if not self.worker.cancelled():
                        self.worker.result()
                    self.worker = None
                if not self.worker:
                    task = next((task for task in self.tasks if task.status == "pending"), None)
                    if task:
                        task.status = "working"
                        self.worker = asyncio.create_task(self.pursue(task))
                if self.monitor:
                    self.monitor.tick()
                self.deliver()
                self.observe_body(await tools.snapshot())
                await asyncio.sleep(0.2)
        finally:
            self.detach()
            for observer in self.observers:
                observer.cancel()
            await asyncio.gather(*self.observers, *([self.worker] if self.worker else []), return_exceptions=True)

    def observe_body(self, around):
        if not around:
            return
        if self.monitor:
            self.monitor.where = tools.right_now(around)
        battery = around.get("motor_battery", {})
        current = {"battery": battery.get("percent_estimate"), "block": around.get("drive_status", {}).get("safety_reason")}
        old, self.physical = self.physical, current
        if old and old != current:
            change = {"before": old, "now": current}
            self.note("observation", **change)
            self.log.append(Message("developer", "Body changed: " + json.dumps(change)))
            charge = current["battery"]
            if charge is not None and charge <= 10 and (old["battery"] or 0) > 10:
                self.note("attention", effect="tell person")
                self.pending.append((None, "Body change worth mentioning briefly: " + json.dumps(change)))

    def deliver(self):
        voice = self.voice
        if not voice or voice.ending:
            return
        for calls, lines in list(self.delivering):
            if not all(line.over for line in lines):
                continue
            self.delivering.remove((calls, lines))
            if any(line.sounded() != line.text for line in lines):
                self.note("interrupted_result", names=[call.name for call in calls])
                # A recovery is already the second chance. Keep ordinary results deliverable.
                voice.news.extend(call for call in calls if call.name != "recovery")
        if not self.pending or voice.busy():
            return
        task, text = self.pending.pop(0)
        if task is None:
            self.log.append(Message("developer", text))
            voice.unseen_at = time.monotonic()
        else:
            result = {"number": task.number, "goal": task.request, "instructions": task.instructions,
                      "status": task.status, "findings": text}
            self.note("task_result", **result)
            self.log.append(Message("developer", "Private task result: " + json.dumps(result)))
            voice.news.append(Call("", "task_result", {}, time.monotonic(), result=result))

    async def pursue(self, task):
        """One planner follows a request across exchanges. A revision cancels this coroutine, preserving its evidence."""
        reconsider = False
        while task.steps < self.max_steps and time.monotonic() - task.since < self.max_minutes * 60:
            task.steps += 1
            self.note("plan", number=task.number, step=task.steps)
            request = {"goal": task.request, "instructions": list(task.instructions), "evidence": task.evidence, "body": self.physical}
            if reconsider or (self.monitor and self.monitor.reconsider(task)):
                request["reconsider"] = ("Review the previous attempts. What has changed to make another try useful? "
                                         "If nothing has, change approach or finish incomplete. Preserve the goal.")
                reconsider = False
            if around := await tools.snapshot():
                request["where"] = tools.right_now(around)
            context = [{"role": "developer", "content": WORK}, {"role": "user", "content": json.dumps(request)}]
            photos = [number for item in task.evidence for number in item.get("pictures", [])]
            for number in photos:
                context.append({"role": "user", "content": self.pictures[number]})
            calls = []
            try:
                async for piece in self.think(context, "required"):
                    if piece[0] == "call":
                        calls.append(piece[1:3])
            except Exception as error:
                self.note("fault", error=str(error))
                break
            if not self.free.is_set():
                self.note("held", number=task.number)
                await self.free.wait()
            # An added instruction can arrive while Terra is thinking. Keep completed
            # actions, but don't dispatch a plan (even finish) that never saw it.
            if self.monitor and task.instructions != request["instructions"]:
                self.note("plan_outdated", number=task.number)
                continue
            if not calls:
                break
            if len(calls) == 1 and calls[0][0] == "finish":
                self.complete(task, **calls[0][1])
                return
            if self.monitor and self.monitor.reconsider(task):
                reconsider = True
                continue
            await asyncio.gather(*(self.act(task, name, arguments) for name, arguments in calls if name != "finish"))
        self.complete(task, "incomplete", "I couldn't finish that job.")

    async def act(self, task, name, arguments):
        await self.free.wait()
        self.note("tool", name=name, arguments=arguments, number=task.number)
        item = {"action": name, "arguments": arguments}
        task.evidence.append(item)
        try:
            result = await tools.run(self, task.heard_at, name, arguments)
        except asyncio.CancelledError:
            item["result"] = "interrupted"
            raise
        except Exception as error:
            result = {"ok": False, "error": str(error)}
        views = result.pop("views", [])
        if views:
            item["pictures"] = [next(number for number, view in self.pictures.items() if view is views)]
            item["captions"] = [self.pictures[number][0]["text"] for number in item["pictures"]]
        if name == "navigate_to":
            task.since = time.monotonic()
        item["result"] = result
        self.note("tool_result", name=name, result=result, number=task.number)
        self.log.append(Message("developer", f"Task {task.number} private progress: {json.dumps(item)}"))

    def complete(self, task, status, report):
        task.status, task.report = status, report
        self.note("finished", number=task.number, status=status, report=report)
        self.pending.append((task, report))
