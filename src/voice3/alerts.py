"""Local speech for provider outages. Never send keys, request bodies or transcripts to the dashboard."""

import wave
from pathlib import Path

AUDIO = Path(__file__).resolve().parents[2] / "assets" / "audio" / "alerts"
WORDS = {
    "jev": "I'm having trouble reaching Jev.",
    "fallback": "I'll continue without Jev.",
    "openai": "I'm having trouble with Open A I.",
    "hearing": "My speech recognition isn't working.",
    "voice": "My voice service isn't working.",
    "quota": "Please check my credits.",
    "key": "Please check my API key."
}


def elevenlabs_error(message):
    kind = message.get("message_type") or ""
    return bool(message.get("error")) or kind.endswith("_error") or kind in (
        "error", "quota_exceeded", "rate_limited", "resource_exhausted", "session_time_limit_exceeded"
    )


def reason(error):
    response = getattr(error, "response", None)
    status = getattr(response, "status_code", None) or getattr(error, "status_code", None)
    message = f"{error} {getattr(error, 'code', '')}"
    if response is not None and getattr(response, "is_stream_consumed", False):
        message += str(response.text)
    message = message.lower().replace("_", " ")
    billing = ("quota", "insufficient credit", "out of credit", "billing", "credit balance",
               "insufficient funds", "not enough credit", "insufficient balance")
    if status == 402 or any(word in message for word in billing):
        return "credits or quota exhausted"
    if status in (401, 403) or any(word in message for word in ("auth error", "invalid api key", "unauthorized")):
        return "authentication failed"
    if status == 429 or "rate limit" in message:
        return "rate limited"
    if status:
        return f"HTTP {status}"
    if isinstance(error, TimeoutError) or "timeout" in type(error).__name__.lower():
        return "timeout"
    if isinstance(error, OSError) or "connect" in type(error).__name__.lower():
        return "connection failed"
    return "service error"


def recording(name, problem):
    clips = [name]
    if problem == "credits or quota exhausted":
        clips.append("quota")
    elif problem == "authentication failed":
        clips.append("key")
    pcm = bytearray()
    for clip in clips:
        with wave.open(str(AUDIO / f"{clip}.wav"), "rb") as wav:
            pcm.extend(wav.readframes(wav.getnframes()))
    return " ".join(WORDS[clip] for clip in clips), pcm
