"""The same split session runs in the rehearsal room and on the robot."""

import functools
import os

import httpx

from brain import attention, face, mind, monitor


def create(variant, note):
    if variant == "voice3":
        return None
    brain = mind.Brain(None, None, note)
    if variant == "monitor":
        key = os.environ["JEV_API_KEY"]
        brain.jev_client = httpx.AsyncClient()
        judge = functools.partial(attention.judge, brain.jev_client, key, note)
        brain.monitor = monitor.Monitor(brain, judge)
        # Under its own names, a face Jev could not choose is recorded but never announced.
        brain.face = face.Face(brain, functools.partial(
            attention.judge, brain.jev_client, key, lambda kind, **details: note(f"face_{kind}", **details)))
    return brain


def attach(brain, voice):
    brain.think = functools.partial(voice.think_job, available=mind.WORK_TOOLS)
    brain.wheels = voice.wheels
    brain.log, brain.pictures, brain.timers = voice.log, voice.pictures, voice.timers
    brain.listen(voice)
    voice.think = functools.partial(voice.think, available=mind.TALK_TOOLS)
    voice.think_job = voice.think
    brief(voice)


def brief(voice):
    paragraphs = [paragraph for paragraph in voice.prompt.split("\n\n") if not paragraph.startswith("When a task takes several steps")]
    if voice.brain.face:
        paragraphs = [mind.FACE if paragraph.startswith("Your face shows") else paragraph for paragraph in paragraphs]
    voice.prompt = "\n\n".join(paragraphs) + "\n" + mind.TALK
    voice.brain.max_steps, voice.brain.max_minutes = voice.max_steps, voice.max_minutes
