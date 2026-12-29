"""Everything that judges words. Pure functions over text, nothing else.

Two things are judged here, because they must act before any model call: a
stop, and a sound that only says "I'm listening". Everything else the person
says goes to the model.
"""

from __future__ import annotations

import re

# A phrase matches only when it is the whole of what was said, give or take
# the filler words below. "Stop" halts; "can you stop by the kitchen" does not.
STOP_PHRASES = {
    "stop", "stop moving", "stop it", "halt", "freeze", "don't move",
    "arrête", "arrête-toi", "arrêtez", "stoppe", "halte", "ne bouge pas", "ne bouge plus",
}
FILLER_WORDS = {
    "bloop", "hey", "ok", "okay", "please", "now", "right", "just",
    "s'il", "te", "plaît", "plait", "maintenant",
}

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


def is_stop(text: str) -> bool:
    """A stop phrase, or stop words said over and over: "stop stop stop"."""
    said = phrase(text)
    return said in STOP_PHRASES or bool(said) and all(word in STOP_PHRASES for word in said.split())


def is_acknowledgement(text: str) -> bool:
    """Nothing but acknowledgements, one or several: "Okay, yeah."."""
    return bool(re.fullmatch(f"({ONE_ACKNOWLEDGEMENT})( ({ONE_ACKNOWLEDGEMENT}))*", " ".join(normalize(text))))
