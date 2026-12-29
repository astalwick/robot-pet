"""The model: one call to it, handed on as sentences and tool calls while they arrive.

Every call is given the whole conversation and keeps nothing at the provider.
The start of the conversation is the same from one call to the next, so the
provider has it cached, and that keeps a long conversation cheap. It does not
keep it quick: the first words come later the more there is to read, which is
why the conversation puts the older half of a long log away as notes on it.
"""

from __future__ import annotations

import asyncio
import json
import re
from pathlib import Path

from voice3 import tools
from voice3.usage import record_openai_usage

PROMPT = (Path(__file__).resolve().parents[2] / "config" / "voice3_system_prompt.md").read_text()
STALL_SECS = 8      # a stream that sends nothing for this long has failed, and the model is asked again
SEARCH_SECS = 30
SEARCH_PROMPT = "Search the web and answer in one or two short sentences, with the figures that matter. No links."
SEARCH_PLACE = {"type": "approximate", "city": "Longueuil", "region": "Quebec", "country": "CA"}
SUMMARY_SECS = 60
SUMMARY_PROMPT = (
    "This is the earlier part of a conversation between a robot and the people in its house, as the robot's own "
    "log. It may begin with the robot's notes on what came before. Write what the robot needs to remember of all "
    "of it to carry on as if nothing were missing: who is there, what they told it and asked of it, what it said, "
    "did, looked up and found, and what is still to come. Keep names, numbers and the people's own words where "
    "they may be asked for again. Write it in the order it happened, as plain notes to the robot, in at most four "
    "hundred words."
)

SENTENCE_END = re.compile(r"[.!?…]+[\"'”’»)]*\s+")
SAY_FIRST = re.compile(r'\{\s*"say"\s*:\s*("(?:[^"\\]|\\.)*")')    # a tool call's arguments, up to the end of the words it starts with
CITATION = re.compile(r"\s*\(\[[^\]]*\]\([^)]*\)\)")
LINK = re.compile(r"\[([^\]]*)\]\([^)]*\)")
MARKUP = re.compile(r"[*#`]+")


async def reply(client, model: str, usage, model_input: list[dict], tool_choice: str = "auto"):
    """Ask the model once. Yields ("sentence", text) as each sentence is whole, and ("call", name, arguments, call_id).

    A tool's `say` comes first in its arguments. It is yielded as ("say", text) as soon as it is whole, ahead of
    its call: the steps of a long drive take seconds to write, and the person should not wait for them in silence.
    """
    text = ""
    written = ""    # the arguments of the tool call being written, until its `say` has been yielded
    async with asyncio.timeout(STALL_SECS) as stall:
        stream = await client.responses.create(
            model=model,
            input=model_input,
            tools=tools.TOOLS,
            tool_choice=tool_choice,
            reasoning={"effort": "low"},    # the model spends it on acting, and next to none on talk
            store=False,
            stream=True,
        )
        async for event in stream:
            stall.reschedule(asyncio.get_running_loop().time() + STALL_SECS)
            match event.type:
                case "response.output_text.delta":
                    text += event.delta
                    while end := SENTENCE_END.search(text):
                        if sentence := spoken(text[:end.end()]):
                            yield "sentence", sentence
                        text = text[end.end():]
                case "response.output_text.done":
                    if sentence := spoken(text):
                        yield "sentence", sentence
                    text = ""
                case "response.function_call_arguments.delta" if written is not None:
                    written += event.delta
                    if say := SAY_FIRST.match(written):
                        written = None
                        if words := json.loads(say[1]).strip():
                            yield "say", words
                case "response.output_item.done" if event.item.type == "function_call":
                    written = ""
                    yield "call", event.item.name, json.loads(event.item.arguments), event.item.call_id
                case "response.completed":
                    record_openai_usage(usage, event.response.usage, model)
                    return
    raise RuntimeError("the model stream ended without completing")


def spoken(text: str) -> str:
    """A sentence as it can be said: without the markup and links the model sometimes writes. Empty if nothing is left to say."""
    text = MARKUP.sub("", LINK.sub(r"\1", CITATION.sub("", text))).strip()
    return text if any(character.isalnum() for character in text) else ""


async def search(client, model: str, usage, query: str) -> str:
    """Look something up on the web. A call of its own, so that the conversation's calls don't carry the search tool."""
    async with asyncio.timeout(SEARCH_SECS):
        response = await client.responses.create(
            model=model,
            instructions=SEARCH_PROMPT,
            input=query,
            tools=[{"type": "web_search", "user_location": SEARCH_PLACE}],
            reasoning={"effort": "low"},
            store=False,
        )
    record_openai_usage(usage, response.usage, model)
    return spoken(response.output_text)


async def summary(client, model: str, usage, earlier: list[dict]) -> str:
    """Write down what matters of the earlier part of a conversation, to stand in the log in its place."""
    async with asyncio.timeout(SUMMARY_SECS):
        response = await client.responses.create(
            model=model,
            instructions=SUMMARY_PROMPT,
            input=earlier,
            reasoning={"effort": "low"},
            store=False,
        )
    record_openai_usage(usage, response.usage, model)
    return response.output_text.strip()
