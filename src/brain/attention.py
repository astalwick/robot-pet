"""Jev looks at a change in context. A judgment never operates a motor or drops someone's words."""

import time

import httpx

from voice3 import alerts

MODEL = "jev-1.16.0"
URL = "https://api.typesafe.ai/v1/systemone"


async def judge(client, key, note, state, questions):
    start = time.monotonic()
    try:
        response = await client.post(URL, headers={"Authorization": f"Bearer {key}"},
                                     json={"model": MODEL, "state": state, "questions": questions}, timeout=2)
        response.raise_for_status()
        data = response.json()
        answers = {name: (item["choice"], item["probabilities"][item["choice"]]) for name, item in data["answers"].items()}
        if not questions.keys() <= answers.keys():
            raise ValueError("incomplete judgment")
        note("judgment", state=state, answers=answers, seconds=time.monotonic() - start,
             output_tokens=data["usage"].get("output_tokens"), tokens=data["usage"]["input_tokens"])
        return answers
    except (httpx.HTTPError, ValueError, KeyError, TypeError) as error:
        note("judgment_failed", reason=alerts.reason(error))
        return {}
