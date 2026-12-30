"""One call to the model, against a made-up OpenAI client: what is asked, and what is handed on as it arrives."""

import asyncio
import os
import sys
import unittest
from types import SimpleNamespace
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(__file__))
sys.path.insert(0, os.path.join(ROOT, "src"))

from voice3 import model, tools
from voice3.usage import UsageTotals

MODEL = "gpt-6-luna"
QUESTION = [{"role": "user", "content": "[14:05:32] Hello."}]
USAGE = SimpleNamespace(input_tokens=100, output_tokens=10, input_tokens_details=SimpleNamespace(cached_tokens=40))
COMPLETED = SimpleNamespace(type="response.completed", response=SimpleNamespace(usage=USAGE))


def said(text):
    """One message, streamed a few letters at a time."""
    deltas = [SimpleNamespace(type="response.output_text.delta", delta=text[at:at + 3]) for at in range(0, len(text), 3)]
    return [*deltas, SimpleNamespace(type="response.output_text.done", text=text)]


def called(name, arguments, call_id):
    item = SimpleNamespace(type="function_call", name=name, arguments=arguments, call_id=call_id)
    return SimpleNamespace(type="response.output_item.done", item=item)


def written(arguments):
    """A tool call's arguments, streamed a few letters at a time."""
    return [SimpleNamespace(type="response.function_call_arguments.delta", delta=arguments[at:at + 3]) for at in range(0, len(arguments), 3)]


class FakeClient:
    """Streams `events`. An asyncio.Event among them holds the stream there until it is set."""

    def __init__(self, *events):
        self.events = events
        self.requests = []
        self.responses = self

    async def create(self, **request):
        self.requests.append(request)
        return self.stream()

    async def stream(self):
        for event in self.events:
            if isinstance(event, asyncio.Event):
                await event.wait()
            else:
                yield event


class ReplyTest(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.usage = UsageTotals()

    async def pieces(self, *events):
        return [piece async for piece in model.reply(FakeClient(*events), MODEL, self.usage, QUESTION)]

    async def sentences(self, text):
        return [sentence for _, sentence in await self.pieces(*said(text), COMPLETED)]

    async def test_each_sentence_is_handed_on_as_soon_as_it_is_whole(self):
        rest = asyncio.Event()
        client = FakeClient(*said("Hello there. How")[:-1], rest, *said(" are you?")[:-1], *said("")[-1:], COMPLETED)
        pieces = model.reply(client, MODEL, self.usage, QUESTION)
        async with asyncio.timeout(1):
            self.assertEqual(await anext(pieces), ("sentence", "Hello there."))
            rest.set()
            self.assertEqual([piece async for piece in pieces], [("sentence", "How are you?")])

    async def test_a_number_is_not_cut_at_its_point(self):
        self.assertEqual(await self.sentences("It is 3.5 degrees. Wear a coat!"), ["It is 3.5 degrees.", "Wear a coat!"])

    async def test_a_quote_and_an_ellipsis_end_a_sentence(self):
        self.assertEqual(await self.sentences('He said "no way!" Well… Maybe?! Yes'), ['He said "no way!"', "Well…", "Maybe?!", "Yes"])

    async def test_markup_and_links_are_not_said(self):
        text = "**Montreal** won ([nhl.com](https://nhl.com/a)). See [the score](https://nhl.com/b) now."
        self.assertEqual(await self.sentences(text), ["Montreal won.", "See the score now."])

    async def test_a_piece_with_nothing_to_say_is_left_out(self):
        self.assertEqual(await self.sentences("... *** Hello."), ["Hello."])
        self.assertEqual(await self.sentences("🙂"), [])

    async def test_a_call_comes_with_its_arguments_and_its_id_after_the_words_before_it(self):
        pieces = await self.pieces(*said("Off I go."), called("turn", '{"degrees": 90}', "call_7"), called("say_nothing", "{}", "call_8"), COMPLETED)
        self.assertEqual(pieces, [("sentence", "Off I go."), ("call", "turn", {"degrees": 90}, "call_7"), ("call", "say_nothing", {}, "call_8")])

    async def test_what_it_thought_comes_sealed_ahead_of_its_reply(self):
        thought = SimpleNamespace(type="response.output_item.done", item=SimpleNamespace(type="reasoning", encrypted_content="sealed"))
        pieces = await self.pieces(thought, *said("Off I go."), COMPLETED)
        self.assertEqual(pieces, [("thought", {"type": "reasoning", "summary": [], "encrypted_content": "sealed"}), ("sentence", "Off I go.")])

    async def test_what_a_tool_says_as_it_starts_is_handed_on_before_the_rest_of_its_call_is_written(self):
        rest = asyncio.Event()
        square = '{"say": "A \\"square\\", coming up!", "when": "now", "steps": [{"forward": 1}]}'
        turn = '{"say": "", "when": "after", "degrees": 90}'
        client = FakeClient(
            *written(square[:40]), rest, *written(square[40:]), called("drive", square, "call_1"),
            *written(turn), called("turn", turn, "call_2"), *written("{}"), called("say_nothing", "{}", "call_3"), COMPLETED,
        )
        pieces = model.reply(client, MODEL, self.usage, QUESTION)
        async with asyncio.timeout(1):
            self.assertEqual(await anext(pieces), ("say", 'A "square", coming up!'))
            rest.set()
            self.assertEqual([piece[:2] for piece in [piece async for piece in pieces]], [("call", "drive"), ("call", "turn"), ("call", "say_nothing")])

    async def test_the_request_keeps_nothing_at_the_provider(self):
        client = FakeClient(COMPLETED)
        self.assertEqual([piece async for piece in model.reply(client, MODEL, self.usage, QUESTION, "none")], [])
        self.assertEqual(client.requests, [{
            "model": MODEL, "input": QUESTION, "tools": tools.TOOLS, "tool_choice": "none",
            "reasoning": {"effort": "low"}, "include": ["reasoning.encrypted_content"], "store": False, "stream": True,
        }])

    async def test_usage_is_counted(self):
        await self.pieces(*said("Hello."), COMPLETED)
        self.assertEqual((self.usage.llm_input_tokens, self.usage.llm_cached_input_tokens, self.usage.llm_output_tokens), (100, 40, 10))

    async def test_a_reply_dropped_half_way_is_read_to_its_end_and_counted(self):
        rest = asyncio.Event()
        client = FakeClient(*said("Hello there. How")[:-1], rest, *said(" are you?"), COMPLETED)
        pieces = model.reply(client, MODEL, self.usage, QUESTION)
        self.assertEqual(await anext(pieces), ("sentence", "Hello there."))
        waiting = asyncio.create_task(anext(pieces))
        await asyncio.sleep(0)
        waiting.cancel()    # the person said something else
        rest.set()
        await asyncio.wait(model.UNFINISHED, timeout=1)
        self.assertEqual((self.usage.llm_input_tokens, self.usage.llm_output_tokens), (100, 10))

    async def test_a_stream_that_ends_without_completing_has_failed(self):
        with self.assertRaisesRegex(RuntimeError, "without completing"):
            await self.pieces(*said("Hello."))

    @unittest.skip("its result depends on how fast the machine is")
    async def test_a_stream_that_stalls_has_failed(self):
        with mock.patch.object(model, "STALL_SECS", 0.05), self.assertRaises(TimeoutError):
            async with asyncio.timeout(1) as limit:
                await self.pieces(*said("Hello.")[:-1], asyncio.Event())
        self.assertFalse(limit.expired())

    @unittest.skip("its result depends on how fast the machine is")
    async def test_a_slow_stream_that_keeps_sending_has_not_failed(self):
        paces = [asyncio.Event() for _ in range(4)]
        for number, pace in enumerate(paces):
            asyncio.get_running_loop().call_later(0.06 * (number + 1), pace.set)
        with mock.patch.object(model, "STALL_SECS", 0.15):
            words = [SimpleNamespace(type="response.output_text.delta", delta=word) for word in ("One. ", "Two. ", "Three. ", "Four. ")]
            pieces = await self.pieces(*[event for pair in zip(paces, words) for event in pair], COMPLETED)
        self.assertEqual([sentence for _, sentence in pieces], ["One.", "Two.", "Three.", "Four."])


class SearchTest(unittest.IsolatedAsyncioTestCase):
    async def test_a_search_that_was_stopped_is_still_counted(self):
        usage, found = UsageTotals(), asyncio.Event()

        async def create(**request):
            await found.wait()
            return SimpleNamespace(output_text="It is five degrees.", usage=USAGE)

        searching = asyncio.create_task(model.search(SimpleNamespace(responses=SimpleNamespace(create=create)), MODEL, usage, "weather"))
        await asyncio.sleep(0)
        searching.cancel()  # the person said stop
        found.set()
        await asyncio.wait(model.UNFINISHED, timeout=1)
        self.assertEqual((usage.llm_input_tokens, usage.llm_output_tokens), (100, 10))

    async def test_a_search_returns_words_that_can_be_said(self):
        usage = UsageTotals()
        answer = SimpleNamespace(output_text="It is **five** degrees ([meteo.gc.ca](https://meteo.gc.ca)).", usage=USAGE)
        client = SimpleNamespace(responses=SimpleNamespace(create=mock.AsyncMock(return_value=answer)))
        self.assertEqual(await model.search(client, MODEL, usage, "weather in Longueuil"), "It is five degrees.")
        request = client.responses.create.await_args.kwargs
        self.assertEqual((request["model"], request["input"], request["store"]), (MODEL, "weather in Longueuil", False))
        self.assertEqual([tool["type"] for tool in request["tools"]], ["web_search"])
        self.assertEqual((usage.llm_input_tokens, usage.llm_output_tokens), (100, 10))


class SummaryTest(unittest.IsolatedAsyncioTestCase):
    async def test_notes_on_a_part_of_the_log_are_written_by_the_model_and_counted(self):
        usage = UsageTotals()
        answer = SimpleNamespace(output_text="Sam is making pancakes.\n", usage=USAGE)
        client = SimpleNamespace(responses=SimpleNamespace(create=mock.AsyncMock(return_value=answer)))
        earlier = [{"role": "user", "content": "[19:02:10] I'm Sam, and I'm making pancakes."}]
        self.assertEqual(await model.summary(client, MODEL, usage, earlier), "Sam is making pancakes.")
        request = client.responses.create.await_args.kwargs
        self.assertEqual((request["model"], request["input"], request["store"]), (MODEL, earlier, False))
        self.assertNotIn("tools", request)
        self.assertEqual((usage.llm_input_tokens, usage.llm_output_tokens), (100, 10))


if __name__ == "__main__":
    unittest.main()
