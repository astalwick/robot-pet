"""Jev looks at a change in context. A judgment never operates a motor or drops someone's words."""

import time

import httpx

MODEL = "jev-1.16.0"
URL = "https://api.typesafe.ai/v1/systemone"

WORDS = {
    "effect": {
        "type": "choice",
        "instructions": "Bloop hears everyone in a home. What do the newest words ask of Bloop's ongoing physical work?",
        "criteria": {
            "continue": "Leave it alone, including questions about it or unrelated conversation.",
            "change": "New instructions, correction, pause, cancellation or redirection.",
            "uncertain": "More than one plausible interpretation.",
        },
    },
    "response": {
        "type": "choice",
        "instructions": "What response do the newest words invite from Bloop?",
        "criteria": {
            "answer": "A spoken answer, including a repeated question or a request to explain.",
            "ignore": "Speech for another person, a listening noise or an aside. No reply wanted.",
            "act": "An action or change of plan.",
            "uncertain": "Too ambiguous to know.",
        },
    },
}
PARTIAL = {"glance": {
    "type": "choice",
    "instructions": "The person is still speaking. Would a glance now show attention they actually want from Bloop?",
    "criteria": {"yes": "Clearly seeking attention.", "no": "Acknowledgement or other people's talk.", "unsure": "Too early."},
}}
PHYSICAL = {"notice": {
    "type": "choice",
    "instructions": "Bloop is a mobile household robot. Given its current activities, does this new physical change deserve attention?",
    "criteria": {
        "mention": "It affects what the person should know, e.g. a serious loss of mobility or power. Tell them at a natural break.",
        "remember": "Useful context for later, but no reason to volunteer it now.",
    },
}}


async def judge(client, key, note, state, questions):
    start = time.monotonic()
    try:
        response = await client.post(URL, headers={"Authorization": f"Bearer {key}"},
                                     json={"model": MODEL, "state": state, "questions": questions}, timeout=2)
        response.raise_for_status()
        data = response.json()
        answers = {name: (item["choice"], item["probabilities"][item["choice"]]) for name, item in data["answers"].items()}
        note("judgment", state=state, answers=answers, seconds=time.monotonic() - start, tokens=data["usage"]["input_tokens"])
        return answers
    except (httpx.HTTPError, ValueError, KeyError, TypeError) as error:
        note("judgment_failed", reason=type(error).__name__)
        return {}
