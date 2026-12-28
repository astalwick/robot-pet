"""The chain: one request's model calls, from its words to its last tool result.

It streams the model's answer to the speaker a sentence at a time, runs the
function calls the model asks for, and calls the model again with their
results and whatever the request missed meanwhile. It ends when a response
asks for no function call, or chooses to stay quiet or end the session, or when
the request has used up its steps or its time. It keeps nothing of its
own: where the chain picks up next is kept on the request.
"""

from __future__ import annotations

import asyncio
import json
import re
import time
from datetime import datetime
from pathlib import Path

from lib.log import setup_logging
from voice2 import tools
from voice2.usage import record_openai_usage

log = setup_logging("robot-voice2")

PROMPT = (Path(__file__).resolve().parents[2] / "config" / "voice2_system_prompt.md").read_text()
# Takes the place of the person's words. As a question nobody had answered, the next request answered it instead of its own.
FAILED = "[model failed: the person asked “{}” and the answer failed. Nobody is working on it any more.]"
OUT_OF_STEPS = "You have worked on this for as long as you are allowed to, and can start nothing more. Tell the person how far you got."
STALL_SECS = 20.0   # the model sending nothing for this long is a failure; a hosted search can take about 8 s

SENTENCE_END = re.compile(r"[.!?…]+[\"'”’»)]*\s+")
CITATION = re.compile(r"\s*\(\[[^\]]*\]\([^)]*\)\)")    # ([nhl.com](https://...)) after a searched answer
LINK = re.compile(r"\[([^\]]*)\]\([^)]*\)")
MARKUP = re.compile(r"[*#`]+")


async def think(conversation, client, model: str, prose: str, run_tool, usage, max_steps: int, max_minutes: float,
                request, model_input: list[dict]) -> None:
    """Run a request's chain until the model asks for nothing more. A failure is recorded, never spoken.

    run_tool(request, name, arguments) is `tools.run`, for this session.
    """
    model_input = request.unsent + model_input
    request.unsent = []
    started_at = time.monotonic()
    try:
        while True:
            spent = request.steps >= max_steps or time.monotonic() - started_at >= max_minutes * 60
            if spent:   # one last call, without tools
                log.info("out of steps or time after %d steps: %r", request.steps, request.text)
                model_input.append({"role": "system", "content": OUT_OF_STEPS})
            calls = await respond(conversation, client, model, prose, usage, request, model_input, "none" if spent else "auto")
            if not calls:
                return
            results, views = [], []
            for call in calls:
                output = await run_tool(request, call.name, call.arguments)
                views += output.pop("views", [])
                results.append({"type": "function_call_output", "call_id": call.call_id, "output": json.dumps(output)})
            if any(call.name == "end_session" for call in calls):
                return
            if views:   # a tool result is only text, so pictures follow in a turn of their own
                results.append({"role": "user", "content": views})
            if all(call.name == "stay_quiet" for call in calls):
                request.unsent = results    # silence is a whole answer: asked what comes next, the model tends to hang up
                return
            model_input = conversation.catch_up(request) + results
            request.steps += 1
    except Exception:
        log.exception("model failed for %r", request.text)
        conversation.record[request.place] = FAILED.format(request.text)


async def respond(conversation, client, model: str, prose: str, usage, request, model_input: list[dict],
                  tool_choice: str) -> list:
    """One model call. Its text goes to the speaker a sentence at a time. Returns the function calls it asked for."""
    instructions = f"{PROMPT}\n{prose}\n\nIt is {datetime.now():%A %-d %B %Y, %H:%M} in Longueuil, Quebec."
    if notes := tools.read_notes():
        instructions += "\n\nYour notes, which you wrote down in earlier conversations:\n" + "\n".join(notes)
    if conversation.todos:
        instructions += "\n\nThe to-do list right now:\n"
        instructions += "\n".join(f"- {todo['task']} ({todo['status']})" for todo in conversation.todos)
    if conversation.timers:
        instructions += "\n\nThe timers you have set, and when each goes off:\n"
        instructions += "\n".join(f"- {datetime.fromtimestamp(timer['rings_at']):%H:%M:%S}: {timer['note']}" for timer in conversation.timers)
    instructions += f"\n\nYour request: “{request.text}”"
    calls = []
    text = ""
    log.info("model asked for %r", request.text)    # with "model said" and the speaker's lines, where an answer's wait went
    async with asyncio.timeout(STALL_SECS) as deadline:
        stream = await client.responses.create(
            model=model,
            instructions=instructions,
            input=model_input,
            previous_response_id=request.chain_id,
            tools=tools.TOOLS,
            tool_choice=tool_choice,
            reasoning={"effort": "low" if request.is_job else "none"},   # a quick answer matters more in conversation
            stream=True,
        )
        async for event in stream:
            deadline.reschedule(asyncio.get_running_loop().time() + STALL_SECS)
            match event.type:
                case "response.output_text.delta":
                    text += event.delta
                    while end := SENTENCE_END.search(text):
                        say(conversation.speaker, request, text[:end.end()])
                        text = text[end.end():]
                case "response.output_text.done":
                    say(conversation.speaker, request, text)
                    text = ""
                case "response.web_search_call.completed":
                    request.piece += 1  # the answer is new speech, even if the heads-up was talked over
                case "response.output_item.done" if event.item.type == "function_call":
                    request.begun = True
                    calls.append(event.item)
                case "response.completed":
                    log.info("model done for %r", request.text)
                    request.chain_id = event.response.id
                    if usage:
                        record_openai_usage(usage, event.response.usage, model)
                    return calls
    raise RuntimeError("the model stream ended without completing")


def say(speaker, request, text: str) -> None:
    """Hand one sentence to the speaker, without the markup and citations the model sometimes writes."""
    text = MARKUP.sub("", LINK.sub(r"\1", CITATION.sub("", text))).strip()
    if text:
        log.info("model said %r", text)
        request.begun = True
        speaker.say(request, text)
