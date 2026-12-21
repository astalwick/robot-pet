"""Flash: one line of text in, its PCM out, chunk by chunk as it arrives.

The protocol and voice settings are Voice1's (voice/elevenlabs_io.py). One call
is one line on its own connection. A call that ends with no audio raises, so
the speaker records the line as failed instead of as heard.
"""

from __future__ import annotations

import asyncio
import base64
import json
import ssl
from functools import cache
from urllib.parse import urlencode

import websockets

from lib.log import setup_logging

log = setup_logging("robot-voice2")

ELEVEN_FLASH_MODEL = "eleven_flash_v2_5"
CLOSE_TIMEOUT_SECS = 0.2
STALL_SECS = 15.0   # Flash saying nothing for this long mid-line is a failure, not a pause


@cache
def ssl_context() -> ssl.SSLContext:
    try:
        import certifi
    except ModuleNotFoundError:
        return ssl.create_default_context()
    return ssl.create_default_context(cafile=certifi.where())


async def synthesize(text: str, api_key: str, voice_id: str, usage=None):
    """Yield the line as 16 kHz PCM. Raises if Flash fails, stalls, or sends no audio."""
    query = urlencode({"model_id": ELEVEN_FLASH_MODEL, "output_format": "pcm_16000"})
    url = f"wss://api.elevenlabs.io/v1/text-to-speech/{voice_id}/stream-input?{query}"
    got_audio = False
    async with websockets.connect(url, ssl=ssl_context(), close_timeout=CLOSE_TIMEOUT_SECS) as ws:
        await ws.send(json.dumps({
            "text": " ",
            "voice_settings": {"stability": 0.45, "similarity_boost": 0.85, "use_speaker_boost": False},
            "generation_config": {"chunk_length_schedule": [50, 120, 250, 290]},
            "xi_api_key": api_key,
        }))
        await ws.send(json.dumps({"text": text + " "}))
        await ws.send(json.dumps({"text": ""}))     # the whole line is in: say it now
        if usage is not None:
            usage.tts_characters += len(text)
        while True:
            try:
                async with asyncio.timeout(STALL_SECS):
                    message = json.loads(await ws.recv())
            except websockets.exceptions.ConnectionClosedOK:
                break
            if message.get("error") or message.get("message_type") in ("error", "auth_error", "quota_exceeded", "input_error"):
                log.warning("flash: %s", message)
            if message.get("audio"):
                got_audio = True
                yield base64.b64decode(message["audio"])
            if message.get("isFinal"):
                break
    if not got_audio:
        raise RuntimeError(f"Flash sent no audio for {text!r}")
