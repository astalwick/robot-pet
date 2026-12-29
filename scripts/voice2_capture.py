#!/usr/bin/env python3
"""Make Voice2's test speech and capture what the real providers send back.

    speech     synthesize the prompt list with stock ElevenLabs voices into WAVs
    scribe     stream each WAV to Scribe at speech speed and save its messages
    responses  save the Responses event streams Voice2's chain has to handle

Keys come from the environment (ELEVENLABS_API_KEY, OPENAI_API_KEY). The WAVs
stay in a git-ignored folder. The saved message sequences hold no keys and are
marked synthetic, because the speech is not a real person's.
"""

from __future__ import annotations

import argparse
import asyncio
import base64
import json
import os
import ssl
import struct
import time
import urllib.request
import wave
import zlib
from pathlib import Path
from urllib.parse import urlencode

import certifi
import numpy
import websockets

ROOT = Path(__file__).resolve().parent.parent
SPEECH_DIR = ROOT / "data" / "voice2-speech"
FIXTURES_DIR = ROOT / "tests" / "fixtures" / "voice2"
SAMPLE_RATE = 16000
CHUNK_SAMPLES = 1280        # the mic block size sent to Scribe

# Stock ElevenLabs voices. None of them is a robot personality's voice.
PERSON_VOICE = "JBFqnCBsd6RMkjVDRZzb"
ROBOT_VOICE = "21m00Tcm4TlvDq8ikWAM"

ROBOT_LINE = "Sure. The kitchen is just past the hallway, so I'll head there now and let you know what I find when I arrive."
ROBOT_LINE_WITH_STOP = "I'll stop at the door and wait there until you're ready."

# name -> what the person says. A number is a pause in seconds.
PROMPTS = {
    "battery_en": ["What's your battery at?"],
    "battery_fr": ["Tu as combien de batterie ?"],
    "joke_en": ["Tell me a short joke."],
    "joke_fr": ["Raconte-moi une blague."],
    "weather": ["What's the weather in Longueuil today?"],
    "turn_left": ["Turn left."],
    "turn_left_look": ["Turn left and tell me what you see."],
    "kitchen": ["Go to the kitchen."],
    "how_far": ["How far now?"],
    "office_instead": ["Go to the office instead."],
    "forward_one": ["Move forward one metre."],
    "forward_two": ["Move forward two metres."],
    "kitchen_no_office": ["Go to the kitchen...", 1.2, "no, the office."],
    "stop": ["Stop."],
    "stop_stop_stop": ["Stop stop stop."],
    "arrete": ["Arrête !"],
    "arrete_toi": ["Arrête-toi."],
    "stop_talking": ["Stop talking."],
    "tais_toi": ["Tais-toi."],
    "dont_stop": ["Don't stop."],
    "narrete_pas": ["N'arrête pas."],
    "stop_then_kitchen": ["Stop, go to the kitchen instead."],
    "find_red": ["Find something red."],
    "goodbye": ["Goodbye."],
    "au_revoir": ["Au revoir."],
    "mm_hmm": ["Mm-hmm."],
    "actually_wait": ["Actually, wait."],
    "weather_split": ["What's the weather", 1.0, "in Longueuil today?"],
    "moon": ["Tell me about the moon."],    # a long answer, for the rehearsal to talk over
    "rainbow": ["Explain in detail how a rainbow forms."],
    "what_time": ["What time is it?"],
    "hang_on": ["Hang on a second."],
    "how_far_is_it": ["How far is it?"],
    "dont_tell_me": ["Don't tell me when you get there."],
    "temperature_again": ["What was the temperature again?"],
    "be_quiet": ["Be quiet."],
}

# Made from the prompts above: (name, prompt, how).
QUIET_GAIN = 0.1
# The robot's own voice is mixed in at ROBOT_ECHO_GAIN, roughly what is left after the
# ReSpeaker's echo cancellation, or at ROBOT_LOUD_GAIN, as if it barely worked.
ROBOT_ECHO_GAIN = 0.1
ROBOT_LOUD_GAIN = 0.3
PERSON_STARTS_SECS = 1.5
MIXES = [
    ("quiet_battery", "battery_en", "quiet"),
    ("stop_talking_over_robot", "stop_talking", ROBOT_ECHO_GAIN),
    ("battery_over_robot", "battery_en", ROBOT_ECHO_GAIN),
    ("stop_over_robot", "stop", ROBOT_ECHO_GAIN),
    ("stop_talking_over_loud_robot", "stop_talking", ROBOT_LOUD_GAIN),
    ("battery_over_loud_robot", "battery_en", ROBOT_LOUD_GAIN),
    # How faint must the robot be before a short command spoken over it is heard?
    ("stop_talking_over_robot_0.03", "stop_talking", 0.03),
    ("stop_talking_over_robot_0.01", "stop_talking", 0.01),
    ("stop_over_robot_0.03", "stop", 0.03),
    ("stop_over_robot_0.01", "stop", 0.01),
]


def read_wav(path: Path) -> numpy.ndarray:
    with wave.open(str(path)) as wav:
        return numpy.frombuffer(wav.readframes(wav.getnframes()), dtype=numpy.int16)


def write_wav(path: Path, samples: numpy.ndarray) -> None:
    with wave.open(str(path), "wb") as wav:
        wav.setnchannels(1)
        wav.setsampwidth(2)
        wav.setframerate(SAMPLE_RATE)
        wav.writeframes(samples.astype(numpy.int16).tobytes())


def silence(seconds: float) -> numpy.ndarray:
    return numpy.zeros(int(seconds * SAMPLE_RATE), dtype=numpy.int16)


def person_speech_end_secs(name: str) -> float:
    """Where the person's last word ends in a WAV. In a mix, that is in the person's own clip, not the robot's."""
    for mix, prompt, how in MIXES:
        if mix == name:
            return (0.0 if how == "quiet" else PERSON_STARTS_SECS) + speech_end_secs(read_wav(SPEECH_DIR / f"{prompt}.wav"))
    return speech_end_secs(read_wav(SPEECH_DIR / f"{name}.wav"))


def speech_end_secs(samples: numpy.ndarray) -> float:
    """Where the last word ends: the end of the last 20 ms window that isn't near silence."""
    window = SAMPLE_RATE // 50
    loud = [
        index for index in range(0, len(samples) - window, window)
        if numpy.sqrt(numpy.mean(samples[index:index + window].astype(numpy.float64) ** 2)) > 300
    ]
    return (loud[-1] + window) / SAMPLE_RATE if loud else 0.0


def tts(text: str, voice_id: str, model_id: str = "eleven_multilingual_v2") -> numpy.ndarray:
    query = urlencode({"output_format": "pcm_16000"})
    request = urllib.request.Request(
        f"https://api.elevenlabs.io/v1/text-to-speech/{voice_id}?{query}",
        data=json.dumps({"text": text, "model_id": model_id}).encode(),
        headers={"xi-api-key": os.environ["ELEVENLABS_API_KEY"], "content-type": "application/json"},
    )
    with urllib.request.urlopen(request, timeout=60, context=ssl.create_default_context(cafile=certifi.where())) as reply:
        return numpy.frombuffer(reply.read(), dtype=numpy.int16)


def make_speech() -> None:
    SPEECH_DIR.mkdir(parents=True, exist_ok=True)
    for name, parts in PROMPTS.items():
        path = SPEECH_DIR / f"{name}.wav"
        if path.exists():
            continue
        pieces = [silence(part) if isinstance(part, float) else tts(part, PERSON_VOICE) for part in parts]
        write_wav(path, numpy.concatenate(pieces))
        print("made", path.name)

    for name, text in (("robot_line", ROBOT_LINE), ("robot_line_with_stop", ROBOT_LINE_WITH_STOP)):
        path = SPEECH_DIR / f"{name}.wav"
        if not path.exists():
            write_wav(path, tts(text, ROBOT_VOICE))
            print("made", path.name)

    robot = read_wav(SPEECH_DIR / "robot_line.wav")
    for name, prompt, how in MIXES:
        person = read_wav(SPEECH_DIR / f"{prompt}.wav")
        if how == "quiet":
            mixed = person * QUIET_GAIN
        else:
            # The robot's speech as the mic might hear it, with the person starting part-way in.
            mixed = (robot * how).astype(numpy.float64)
            start = int(PERSON_STARTS_SECS * SAMPLE_RATE)
            mixed[start:start + len(person)] += person[: len(mixed) - start]
        write_wav(SPEECH_DIR / f"{name}.wav", numpy.clip(mixed, -32768, 32767))
        print("made", name)


async def capture_scribe(path: Path, vad_silence_secs: float, lead_secs: float) -> dict:
    """Stream one WAV at speech speed, with silence either side, and note when each message came."""
    samples = numpy.concatenate([silence(lead_secs), read_wav(path), silence(2.5)])
    query = urlencode({
        "model_id": "scribe_v2_realtime",
        "audio_format": "pcm_16000",
        "commit_strategy": "vad",
        "vad_silence_threshold_secs": str(vad_silence_secs),
        "vad_threshold": "0.6",
        "min_speech_duration_ms": "200",
        "min_silence_duration_ms": "300",
    })
    messages = []
    async with websockets.connect(
        f"wss://api.elevenlabs.io/v1/speech-to-text/realtime?{query}",
        additional_headers={"xi-api-key": os.environ["ELEVENLABS_API_KEY"]},
        ssl=ssl.create_default_context(cafile=certifi.where()),
    ) as socket:
        started = time.monotonic()

        async def listen():
            async for raw in socket:
                message = json.loads(raw)
                kind = message.get("message_type")
                if kind == "session_started":
                    continue
                messages.append({"at": round(time.monotonic() - started, 3), "message_type": kind, "text": message.get("text", message.get("error", ""))})

        listener = asyncio.create_task(listen())
        for index in range(0, len(samples), CHUNK_SAMPLES):
            chunk = samples[index:index + CHUNK_SAMPLES]
            await socket.send(json.dumps({
                "message_type": "input_audio_chunk",
                "audio_base_64": base64.b64encode(chunk.tobytes()).decode(),
                "commit": False,
                "sample_rate": SAMPLE_RATE,
            }))
            # Pace by the clock, not by sleeps, so a slow send doesn't stretch the speech.
            await asyncio.sleep(max(0.0, started + (index + len(chunk)) / SAMPLE_RATE - time.monotonic()))
        await asyncio.sleep(1.0)
        listener.cancel()

    return {
        "synthetic": True,
        "speech": path.stem,
        "vad_silence_threshold_secs": vad_silence_secs,
        "speech_ends_at": round(lead_secs + person_speech_end_secs(path.stem), 3),
        "messages": messages,
    }


async def capture_all_scribe(vad_silence_secs: float, lead_secs: float, names: list[str]) -> None:
    out = FIXTURES_DIR / "scribe"
    out.mkdir(parents=True, exist_ok=True)
    for path in sorted(SPEECH_DIR.glob("*.wav")):
        if names and path.stem not in names:
            continue
        fixture = await capture_scribe(path, vad_silence_secs, lead_secs)
        suffix = "" if lead_secs == 0.5 else f"_lead{lead_secs:g}"
        (out / f"{path.stem}{suffix}.json").write_text(json.dumps(fixture, indent=1, ensure_ascii=False) + "\n")
        print(path.stem, [(message["at"], message["message_type"][:9], message["text"]) for message in fixture["messages"]])


def red_square_png() -> bytes:
    """A small solid red PNG, made here so the image case needs no file."""
    size = 32
    rows = b"".join(b"\x00" + b"\xff\x00\x00" * size for _ in range(size))

    def chunk(kind: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))

    header = struct.pack(">IIBBBBB", size, size, 8, 2, 0, 0, 0)
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", header) + chunk(b"IDAT", zlib.compress(rows)) + chunk(b"IEND", b"")


MOVE_TOOL = {
    "type": "function",
    "name": "move",
    "description": "Drive the robot forward or backward.",
    "parameters": {
        "type": "object",
        "properties": {
            "direction": {"type": "string", "enum": ["forward", "backward"]},
            "distance_meters": {"type": "number"},
        },
        "required": ["direction", "distance_meters"],
        "additionalProperties": False,
    },
    "strict": True,
}
SEARCH_PROMPT = (
    "You are Bloop, a small robot pet in Longueuil, Quebec, speaking out loud. "
    "Keep replies short. When you need to search the web, first say a few words "
    "like 'Let me check.' so the person isn't left in silence, then search."
)
IMAGE_INPUT = [{
    "role": "user",
    "content": [
        {"type": "input_text", "text": "What colour is this?"},
        {"type": "input_image", "image_url": "data:image/png;base64," + base64.b64encode(red_square_png()).decode()},
    ],
}]

# name -> (instructions, input, tools, model). A model of None uses the configured one.
RESPONSE_CASES = {
    "plain": ("Keep replies to one sentence.", "Tell me a short joke.", [], None),
    "function_call": ("You drive a small robot. Use the move tool when asked to move.", "Move forward one point five metres.", [MOVE_TOOL], None),
    "search_1": (SEARCH_PROMPT, "What's the weather in Longueuil today?", [{"type": "web_search"}], None),
    "search_2": (SEARCH_PROMPT, "Who won the last Stanley Cup?", [{"type": "web_search"}], None),
    "search_3": (SEARCH_PROMPT, "Quel temps fait-il à Longueuil aujourd'hui ?", [{"type": "web_search"}], None),
    "image": ("Keep replies to one sentence.", IMAGE_INPUT, [], None),
    "failure": ("Keep replies to one sentence.", "Hello.", [], "no-such-model"),
}


def sanitize_event(event: dict) -> dict:
    """Keep what the chain reads. Drop the echoed request (instructions, tools) from whole-response events."""
    response = event.get("response")
    if isinstance(response, dict):
        event = {**event, "response": {key: response.get(key) for key in ("id", "status", "error", "output", "usage")}}
    return event


async def capture_responses(model: str) -> None:
    from openai import AsyncOpenAI

    client = AsyncOpenAI(api_key=os.environ["OPENAI_API_KEY"])
    out = FIXTURES_DIR / "responses"
    out.mkdir(parents=True, exist_ok=True)
    for name, (instructions, model_input, tools, case_model) in RESPONSE_CASES.items():
        events = []
        started = time.monotonic()
        try:
            stream = await client.responses.create(
                model=case_model or model,
                instructions=instructions,
                input=model_input,
                tools=tools,
                reasoning={"effort": "none"},
                stream=True,
            )
            async for event in stream:
                events.append({"at": round(time.monotonic() - started, 3), **sanitize_event(event.model_dump(mode="json"))})
        except Exception as exc:
            events.append({"at": round(time.monotonic() - started, 3), "raised": type(exc).__name__, "message": str(exc)[:300]})
        fixture = {"model": case_model or model, "instructions": instructions, "events": events}
        (out / f"{name}.json").write_text(json.dumps(fixture, indent=1, ensure_ascii=False) + "\n")
        print(name, [event.get("type") or event.get("raised") for event in events if "delta" not in (event.get("type") or "")])


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("what", choices=["speech", "scribe", "responses"])
    parser.add_argument("--vad-silence-secs", type=float, default=0.6, help="the robot's configured Scribe silence")
    parser.add_argument("--model", default="gpt-6-luna", help="the robot's configured OpenAI model")
    parser.add_argument("--lead-secs", type=float, default=0.5, help="silence streamed before the speech")
    parser.add_argument("names", nargs="*", help="only these WAVs, by name")
    args = parser.parse_intermixed_args()
    if args.what == "speech":
        make_speech()
    elif args.what == "scribe":
        asyncio.run(capture_all_scribe(args.vad_silence_secs, args.lead_secs, args.names))
    else:
        asyncio.run(capture_responses(args.model))


if __name__ == "__main__":
    main()
