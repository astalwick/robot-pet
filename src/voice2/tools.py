"""The tools the model can call, and what each one does.

Schemas are adapted from voice/tools.py. A local tool waits until the request's
words are confirmed, so a draft never acts. The hosted web search runs inside
the provider and may run for a draft: its answer goes with the draft if the
draft is dropped.
"""

from __future__ import annotations

import asyncio

from lib.log import setup_logging

log = setup_logging("robot-voice2")

NO_PARAMETERS = {"type": "object", "properties": {}, "required": [], "additionalProperties": False}

TOOLS = [
    {"type": "web_search"},
    {
        "type": "function",
        "name": "stop",
        "description": (
            "Immediately stop the robot's motion. Use this the moment the person says to stop, "
            "halt, or wait. It cancels any move or trip in progress and ends what you are saying."
        ),
        "parameters": NO_PARAMETERS,
        "strict": True,
    },
    {
        "type": "function",
        "name": "stay_quiet",
        "description": "Say nothing this time. Use it when there is nothing the person would want to hear.",
        "parameters": NO_PARAMETERS,
        "strict": True,
    },
    {
        "type": "function",
        "name": "end_session",
        "description": (
            "Stop listening until the person says the wake word again. "
            "Use when the person says goodbye or says they're finished."
        ),
        "parameters": NO_PARAMETERS,
        "strict": True,
    },
]


async def run(conversation, session_over: asyncio.Event, request, name: str, arguments: str) -> dict:
    """Run one function call for a request and return its result for the model."""
    await request.confirmed.wait()
    log.info("tool %s %s for %r", name, arguments, request.text)
    match name:
        case "stop":
            conversation.halt(request.heard_at)
            return {"ok": True, "stopped": True}
        case "stay_quiet":
            return {"ok": True}
        case "end_session":
            session_over.set()
            return {"ok": True, "ended": True}
    log.warning("unknown tool %s %s", name, arguments)
    return {"ok": False, "error": f"unknown tool {name}"}
