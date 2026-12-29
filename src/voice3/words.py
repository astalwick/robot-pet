"""Everything that judges words. Pure functions over text, nothing else.

Two things are judged here, because they must act before any model call: a
stop, and a sound that only says "I'm listening". Everything else the person
says goes to the model.
"""

from __future__ import annotations

import re

# A phrase matches only when it is a whole clause of what was said, give or take
# the filler words below. "Stop" halts, and so do "Whoa, stop!" and "Stop! You'll
# hit the chair."; "can you stop by the kitchen" does not.
STOP_PHRASES = {
    "stop", "stop moving", "stop it", "stop there", "stop here", "halt", "freeze", "don't move",
    "arrête", "arrête-toi", "arrêtez", "stoppe", "halte", "ne bouge pas", "ne bouge plus",
}
FILLER_WORDS = {
    "bloop", "hey", "ok", "okay", "no", "please", "now", "right", "just",
    "non", "s'il", "te", "plaît", "plait", "maintenant",
}
CLAUSE_END = re.compile(r"[.,!?;]+")

# What people say to show they are following, without wanting the floor.
ACKNOWLEDGEMENTS = {
    "mm-hmm", "mm-hm", "mm hmm", "mmhmm", "mhm", "mm", "uh-huh", "uh huh",
    "ok", "okay", "yeah", "yep", "yup", "yes", "right", "i see", "got it",
    "oui", "ouais", "d'accord", "je vois",
}
ONE_ACKNOWLEDGEMENT = "|".join(ACKNOWLEDGEMENTS)


def normalize(text: str) -> list[str]:
    """Lower-case words with straight apostrophes and the punctuation at their ends removed."""
    words = [word.rstrip(".,!?;:…-—") for word in text.lower().replace("’", "'").split()]
    return [word for word in words if word]


def phrase(text: str) -> str:
    """The words that matter, ready to look up in the stop phrases."""
    return " ".join(word for word in normalize(text) if word not in FILLER_WORDS)


def stops(text: str) -> list[bool]:
    """What was said, clause by clause: is each a stop phrase, or stop words said over and over?"""
    clauses = filter(None, map(phrase, CLAUSE_END.split(text)))
    return [clause in STOP_PHRASES or all(word in STOP_PHRASES for word in clause.split()) for clause in clauses]


def is_stop(text: str) -> bool:
    """Is a stop among what was said? Whatever else was said with it, the wheels do not wait for it."""
    return any(stops(text))


def is_only_stop(text: str) -> bool:
    """A stop and nothing else: "Stop.", "Okay, stop, stop!". There is no request here to act on."""
    return is_stop(text) and all(stops(text))


def is_acknowledgement(text: str) -> bool:
    """Nothing but acknowledgements, one or several: "Okay, yeah."."""
    return bool(re.fullmatch(f"({ONE_ACKNOWLEDGEMENT})( ({ONE_ACKNOWLEDGEMENT}))*", " ".join(normalize(text))))
