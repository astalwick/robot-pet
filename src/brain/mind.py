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
from voice3.conversation import Message, Reply

ASSIGN = tools.tool(
    "task", "Give the body physical work, or change an existing task. It proceeds independently and reports its own outcome.",
    say=tools.SAY,
    action={"type": "string", "enum": ["start", "revise", "cancel", "pause", "resume"]},
    number={"type": ["integer", "null"], "description": "null for new work, otherwise the existing task number."},
    request={"type": "string", "description": "Full current goal including sequence, constraints and reporting instructions. Empty for cancel/pause."},
)
FINISH = tools.tool(
    "finish", "After checking the evidence against the request, close this task and give the person one final spoken report.",
    status={"type": "string", "enum": ["done", "incomplete"]},
    report={"type": "string", "description": "What happened, what you found and what remains. Use the person's language."},
)
BODY = {"navigate_to", "move", "turn", "drive", "move_head", "look", "wait", "create_place"}
TALK_TOOLS = [tool for tool in tools.TOOLS if tool["name"] not in BODY | {"stop_moving"}] + [ASSIGN]
WORK_TOOLS = [tool for tool in tools.TOOLS if tool["name"] in BODY | {
    "where_am_i", "check_distances", "check_health", "check_navigation", "inspect_speaker_direction"
}] + [FINISH]
TALK = """You handle the conversation. Answer the newest question immediately. Use task for physical requests.
The body independently plans, executes and reports each task, even while we chat. Do not take its next step or
promise or repeat its report. Revise the existing task when the person changes it, cancel when called off.
Questions about work need answers from the available evidence. Keep doing unrelated work. Handle conversation,
stories, timers, personal lists and web searches yourself. A finished search deserves its answer promptly.
If asked to do work and tell a story, start the task and tell the story in full in the same reply."""
WORK = """You control Bloop's body. Pursue the current request only. The conversation is handled separately.
Use the tools to do the work well. Keep track of where the head and body point. Each move, turn and head look
returns a picture. Check the evidence, adapt to failures, and never follow a failed prerequisite as if successful.
All task pictures follow the evidence in order. Call only independent tools together. Use empty say. No narration. End by calling finish alone with an accurate report.
You are handed the current request and all attempts, including those before revisions. Do not repeat completed work."""


@dataclass
class Intention:
    number: int
    request: str
    heard_at: float
    status: str = "pending"
    evidence: list = field(default_factory=list)
    steps: int = 0
    since: float = field(default_factory=time.monotonic)
    report: str = ""


class Brain:
    def __init__(self, wheels, think, note, judge=None):
        self.wheels = wheels
        self.think = think
        self.note = note
        self.judge = judge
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
            {"number": task.number, "request": task.request, "status": task.status, "recent": task.evidence[-3:]}
            for task in self.active()]}

    def situation(self):
        recent = []
        for entry in self.log[-12:]:
            if isinstance(entry, Reply):
                recent.extend({"Bloop": line.sounded()} for line in entry.lines if line.sounded())
            elif entry.role == "user":
                recent.append({"heard": entry.text})
        return {**self.state(), "recent": recent[-6:], "speaking": bool(self.voice and self.voice.mouth.lines)}

    def observe(self, coroutine):
        observer = asyncio.create_task(coroutine)
        self.observers.add(observer)
        observer.add_done_callback(self.observers.discard)

    def hearing(self, text, quiet, heard_at=None):
        if words.is_stop(text):
            return
        if heard_at:
            self.attending.add(heard_at)
            self.glanced = False
        self.free.clear()
        if self.judge:
            state = {**self.situation(), "newest_words": text, "quiet": quiet}
            self.observe(self.interpret(state, heard_at))

    async def interpret(self, state, heard_at):
        answers = await self.judge(state, attention.WORDS if heard_at else attention.PARTIAL)
        if not heard_at:
            if not self.voice or not self.voice.person_since or self.glanced:
                return
            choice, probability = answers.get("glance", ("", 0))
            if choice == "yes" and probability >= 0.8:
                self.glanced = True
                self.note("attention", effect="eyes up")
                await asyncio.to_thread(tools.send_voice_command, tools.DEFAULT_EYES_SOCKET, {"cmd": "look 0 -0.4"})
                await asyncio.sleep(1)
                await asyncio.to_thread(tools.send_voice_command, tools.DEFAULT_EYES_SOCKET, {"cmd": "look 0 0"})
            return
        if heard_at not in self.attending:
            return
        effect, certainty = answers.get("effect", ("", 0))
        response, probability = answers.get("response", ("", 0))
        if effect == "continue" and certainty >= 0.8 and response in ("answer", "ignore") and probability >= 0.8:
            self.attending.discard(heard_at)
            self.note("attention", effect="release plan", response=response)
            self.settle()

    def answered(self, heard_at):
        self.attending = {at for at in self.attending if at > heard_at}
        self.settle()

    def settle(self):
        if not self.attending and not (self.voice and self.voice.person_since):
            self.free.set()

    def update(self, heard_at, action, number, request, say):
        if action == "start":
            task = Intention(len(self.tasks) + 1, request, heard_at)
            self.tasks.append(task)
        else:
            task = next((item for item in self.active() if item.number == number), None)
            if not task:
                return {"ok": False, "reason": "no such active task"}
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
        self.note("intention", number=task.number, action=action, request=task.request)
        return {"ok": True, "number": task.number, "status": task.status}

    def suspend(self, status):
        if self.worker:
            self.worker.cancel()
        for task in self.active():
            task.status = status
        self.attending.clear()
        self.pending.clear()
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
        battery = around.get("motor_battery", {})
        current = {"battery": battery.get("percent_estimate"), "block": around.get("drive_status", {}).get("safety_reason")}
        old, self.physical = self.physical, current
        if old and old != current:
            change = {"before": old, "now": current}
            self.note("observation", **change)
            self.log.append(Message("developer", "Body changed: " + json.dumps(change)))
            if self.judge:
                self.observe(self.notice({**self.situation(), "change": change}))

    async def notice(self, state):
        answers = await self.judge(state, attention.PHYSICAL)
        if answers.get("notice", ("",))[0] == "mention" and self.physical == state["physical"]:
            self.note("attention", effect="tell person")
            self.pending.append((None, "Body change worth mentioning briefly: " + json.dumps(state["change"])))

    def deliver(self):
        voice = self.voice
        if not self.pending or not voice or voice.ending or voice.busy() or voice.running:
            return
        task, text = self.pending.pop(0)
        if task is None:
            self.log.append(Message("developer", text))
            voice.unseen_at = time.monotonic()
        else:
            self.note("report", number=task.number, text=text)
            self.log.append(Reply(task.heard_at, lines=[voice.mouth.say(text, task.heard_at)]))

    async def pursue(self, task):
        """One planner follows a request across exchanges. A revision cancels this coroutine, preserving its evidence."""
        while task.steps < self.max_steps and time.monotonic() - task.since < self.max_minutes * 60:
            task.steps += 1
            self.note("plan", number=task.number, step=task.steps)
            request = {"goal": task.request, "evidence": task.evidence, "body": self.physical}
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
            if not calls:
                break
            if len(calls) == 1 and calls[0][0] == "finish":
                self.complete(task, **calls[0][1])
                return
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
        self.log.append(Message("developer", f"Task {task.number} evidence (it reports separately): {json.dumps(item)}"))

    def complete(self, task, status, report):
        task.status, task.report = status, report
        self.note("finished", number=task.number, status=status, report=report)
        self.pending.append((task, report))
