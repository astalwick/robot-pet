"""Which voice engine robot-voice.service runs: one word in one file.

A missing or invalid selector means Voice1.
"""

from __future__ import annotations

from pathlib import Path

DEFAULT_SELECTOR_PATH = "/home/pi/.config/robot-pet/voice-engine"
VOICE_ENGINES = ("voice1", "voice2")


def read_voice_engine(path: str = DEFAULT_SELECTOR_PATH) -> tuple[str, str]:
    """The engine to start, and why."""
    try:
        engine = Path(path).read_text(errors="replace").strip()
    except OSError as exc:
        return "voice1", f"no selector: {exc}"
    if engine not in VOICE_ENGINES:
        return "voice1", f"{path} says {engine[:40]!r}, which is not an engine"
    return engine, f"{path} says so"


def save_voice_engine(engine: str, path: str = DEFAULT_SELECTOR_PATH) -> None:
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    Path(path).write_text(engine + "\n")
