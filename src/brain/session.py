"""The same split session runs in the rehearsal room and on the robot."""

import functools
import os

import httpx

from brain import attention, mind, monitor


def connect(voice, variant):
    if variant == "voice3":
        return None
    worker = functools.partial(voice.think_job, available=mind.WORK_TOOLS)
    brain = mind.Brain(voice.wheels, worker, voice.note)
    brain.log, brain.pictures, brain.timers = voice.log, voice.pictures, voice.timers
    brain.listen(voice)
    voice.think = functools.partial(voice.think, available=mind.TALK_TOOLS)
    voice.think_job = voice.think
    brief(voice)
    if variant in ("monitor", "shadow"):
        key = os.environ["JEV_API_KEY"]
        brain.jev_client = httpx.AsyncClient()
        judge = functools.partial(attention.judge, brain.jev_client, key, voice.note)
        brain.monitor = monitor.Monitor(brain, judge, variant == "shadow")
    return brain


def brief(voice):
    paragraphs = voice.prompt.split("\n\n")
    voice.prompt = "\n\n".join(
        paragraph for paragraph in paragraphs if not paragraph.startswith("When a task takes several steps")
    ) + "\n" + mind.TALK
    voice.brain.max_steps, voice.brain.max_minutes = voice.max_steps, voice.max_minutes
