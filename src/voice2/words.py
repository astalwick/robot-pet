"""Everything that judges words. Pure functions over text, nothing else.

Only words that must act before any model call are judged here: a stop and a
quiet. Everything else the person says goes to the model.
"""

from __future__ import annotations

# A phrase matches only when it is the whole of what was said, give or take
# the filler words below. "Stop" halts; "can you stop by the kitchen" does not.
STOP_PHRASES = {
    "stop", "stop moving", "stop it", "halt", "freeze", "don't move",
    "arrête", "arrête-toi", "arrêtez", "stoppe", "halte", "ne bouge pas", "ne bouge plus",
}
QUIET_PHRASES = {
    "quiet", "be quiet", "stop talking", "stop speaking", "shut up", "hush",
    "silence", "chut", "tais-toi", "arrête de parler",
}
FILLER_WORDS = {
    "bloop", "hey", "ok", "okay", "please", "now", "right", "just",
    "s'il", "te", "plaît", "plait", "maintenant",
}

# How many words cut the robot off. This is a hearing policy, to be set from
# recordings on the real robot, not a language rule: whether what the person
# said matters is the model's call, once it has the words.
TALK_OVER_WORDS = 1


def normalize(text: str) -> list[str]:
    """Lower-case words with the punctuation at their ends removed."""
    words = [word.rstrip(".,!?;:…") for word in text.lower().split()]
    return [word for word in words if word]


def phrase(text: str) -> str:
    """The words that matter, ready to look up in the phrase tables."""
    return " ".join(word for word in normalize(text) if word not in FILLER_WORDS)


def is_stop(text: str) -> bool:
    """A stop phrase, or stop words said over and over: "stop stop stop"."""
    said = phrase(text)
    return said in STOP_PHRASES or bool(said) and all(word in STOP_PHRASES for word in said.split())


def is_quiet(text: str) -> bool:
    return phrase(text) in QUIET_PHRASES


def may_become_quiet(text: str) -> bool:
    """True for a stop phrase that also begins a quiet phrase: "stop" may yet be "stop talking"."""
    start = phrase(text) + " "
    return any(quiet.startswith(start) for quiet in QUIET_PHRASES)


def same_words(draft: str, commit: str) -> bool:
    """A draft is confirmed only when the commit says exactly the same words."""
    return normalize(draft) == normalize(commit)


def talks_over(text: str) -> bool:
    return len(normalize(text)) >= TALK_OVER_WORDS
