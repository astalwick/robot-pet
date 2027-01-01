"""Jev chooses Bloop's face as things happen. It is only for show: nothing waits for it, and a failed choice changes nothing."""

import time

from voice3 import tools
from voice3.conversation import Reply

FACE_SECS = 8       # then the face goes back to neutral by itself
REACTION_SECS = 4   # the longest of the expressions that play once
SURE = .6           # a less certain choice is often a poor one, and makes the face restless

QUESTION = {"face": {
    "type": "choice",
    "instructions": "Bloop is a small, warm, expressive pet robot. Which face fits what just happened, in context? React to the moment itself, not to older ones. Keep the present face when it still fits or the moment means nothing to Bloop.",
    "criteria": {
        "no_change": "The present face still fits, or nothing here to react to",
        "neutral": "The present feeling is over",
        "happy": "Is pleased, thanked or praised, or greets someone",
        "excited": "Can't wait, or just found what it was looking for",
        "laughing": "Hears or tells a joke",
        "loving": "Is shown affection",
        "playful": "Teases, or plays a game",
        "curious": "Notices something new, or is given something interesting to find out",
        "listening": "Someone is in the middle of telling it something",
        "thinking": "Is working out an answer",
        "confused": "Didn't understand, or can't tell what is wrong",
        "surprised": "Didn't expect that",
        "scared": "Is in danger, picked up, or close to an edge",
        "sad": "Gets bad news, or fails",
        "angry": "Is cross",
        "annoyed": "Is blocked, or asked the same thing again",
        "suspicious": "Doubts it",
        "sleepy": "Is low on battery, or up late",
        "embarrassed": "Made a mistake",
        "pleading": "Wants something from the person",
        "proud": "Did something well",
        "bored": "Has had nothing to do for a while",
        "yes": "Nods: agrees, or answers yes",
        "no": "Shakes its head: refuses, or answers no",
        "celebrate": "Hops for joy at a real success",
        "dizzy": "Has been spun around or overwhelmed",
    },
}}


class Face:
    def __init__(self, brain, judge):
        self.brain = brain
        self.judge = judge
        self.moment = None      # the newest thing to react to
        self.choosing = None    # the task choosing a face for it
        self.spoken = None      # the last reply the face reacted to
        self.showing("neutral", 0)

    def showing(self, name, seconds, asked=False):
        """Remember the face. One the person asked for is kept until its time is up, and with no time, until Luna sets another."""
        if name in tools.EXPRESSIONS[-4:]:
            seconds = REACTION_SECS
        self.name = name
        self.until = time.monotonic() + (seconds or float("inf"))
        self.asked = asked and name != "neutral"

    def kept(self):
        return self.asked and time.monotonic() < self.until

    def tick(self):
        """React to a reply when it begins to sound, which can be long after it was written."""
        lines = self.brain.voice.mouth.lines if self.brain.voice else []
        if not lines or not lines[0].began_at:
            return
        reply = next((entry for entry in reversed(self.brain.log) if isinstance(entry, Reply) and lines[0] in entry.lines), None)
        if reply and reply is not self.spoken:
            self.spoken = reply
            self.react("Bloop is saying: " + " ".join(line.text for line in reply.lines))

    def react(self, moment):
        if self.kept():
            return
        # One choice in flight. If more happens meanwhile, only the newest moment gets a face.
        self.moment = moment
        if not self.choosing or self.choosing.done():
            self.choosing = self.brain.observe(self.choose())

    async def choose(self):
        while self.moment:
            moment = self.moment
            state = dict(just_happened=moment, present_face=self.name if time.monotonic() < self.until else "neutral",
                         context=self.brain.monitor.conversation(),
                         jobs=[dict(goal=job.request, status=job.status) for job in self.brain.active()])
            answer = await self.judge(state, QUESTION)
            if moment is not self.moment:
                continue
            self.moment = None
            name, confidence = answer.get("face", ("no_change", 0))
            if name == "no_change" or confidence < SURE or self.kept():
                continue
            self.showing(name, FACE_SECS)
            # The camera is in the head, so during a job only the eyes react.
            result = await tools.set_expression(name, FACE_SECS, head=not self.brain.occupied())
            self.brain.note("face", name=name, confidence=confidence, moment=moment, result=result)
