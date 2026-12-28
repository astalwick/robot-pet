"""Persistent config for Voice2. Its own file, seeded once from Voice1's.

Voice2 never writes voice.json. The fields are the ones Voice2 uses; Voice1's
barge-in and echo settings have no meaning here and are left behind.
"""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, fields
from pathlib import Path
from typing import Any

from config.voice import (
    DEFAULT_OPENAI_MODEL,
    DEFAULT_SESSION_END_CHIME_PATH,
    DEFAULT_WAKE_CHIME_PATH,
    DEFAULT_WAKE_MODEL_PATH,
    MAX_AUDIO_GAIN,
    MIN_AUDIO_GAIN,
    OPENAI_MODEL_CHOICES,
    VOICE_FIELDS,
    VoiceConfigError,
    clamp,
    load_voice_config,
    optional_string,
    save_voice_config,
)

DEFAULT_CONFIG_PATH = "/home/pi/.config/robot-pet/voice2.json"
VOICE1_CONFIG_PATH = "/home/pi/.config/robot-pet/voice.json"


@dataclass(frozen=True)
class Voice2Config:
    input_device: str = "XVF3800"
    output_device: str = "XVF3800"
    sample_rate: int = 16000
    capture_channels: int = 6
    capture_channel_index: int = 0      # the mic board's most echo-cancelled channel
    output_channels: int = 1
    mic_board_gain: float = 30.0        # on the mic board, before echo cancellation; input_gain comes after it
    input_gain: float = 1.0
    output_gain: float = 1.0
    voice_id: str | None = None
    personality: str = "default"
    openai_model: str = DEFAULT_OPENAI_MODEL
    vad_silence_threshold_secs: float = 0.7
    wake_word_enabled: bool = False
    wake_word_model_path: str = DEFAULT_WAKE_MODEL_PATH
    wake_threshold: float = 0.5
    wake_rms_gate_min: int = 250        # just above a quiet room at mic_board_gain 30
    wake_debounce_secs: float = 2.0
    wake_chime_path: str = DEFAULT_WAKE_CHIME_PATH
    session_end_chime_path: str = DEFAULT_SESSION_END_CHIME_PATH
    session_idle_secs: float = 30.0
    max_steps: int = 60                 # rounds of tool use for one request
    max_minutes: float = 7.0            # of work for one request; the clock starts again when a trip ends
    record_conversations: bool = False
    follow_speaker: bool = True         # in a conversation, the head turns toward whoever is talking

    @classmethod
    def from_dict(cls, values: dict[str, Any]) -> "Voice2Config":
        """Unknown keys are ignored, so Voice1's file seeds this one as it is."""
        defaults = cls()
        config = cls(
            input_device=str(values.get("input_device", defaults.input_device)),
            output_device=str(values.get("output_device", defaults.output_device)),
            sample_rate=int(values.get("sample_rate", defaults.sample_rate)),
            capture_channels=int(values.get("capture_channels", defaults.capture_channels)),
            capture_channel_index=int(values.get("capture_channel_index", defaults.capture_channel_index)),
            output_channels=int(values.get("output_channels", defaults.output_channels)),
            mic_board_gain=float(values.get("mic_board_gain", defaults.mic_board_gain)),
            input_gain=clamp(float(values.get("input_gain", defaults.input_gain)), MIN_AUDIO_GAIN, MAX_AUDIO_GAIN),
            output_gain=clamp(float(values.get("output_gain", defaults.output_gain)), MIN_AUDIO_GAIN, MAX_AUDIO_GAIN),
            voice_id=optional_string(values.get("voice_id", defaults.voice_id)),
            personality=str(values.get("personality", defaults.personality)).strip() or defaults.personality,
            openai_model=str(values.get("openai_model", defaults.openai_model)).strip() or defaults.openai_model,
            vad_silence_threshold_secs=float(
                values.get("vad_silence_threshold_secs", defaults.vad_silence_threshold_secs)
            ),
            wake_word_enabled=bool(values.get("wake_word_enabled", defaults.wake_word_enabled)),
            wake_word_model_path=str(values.get("wake_word_model_path", defaults.wake_word_model_path)),
            wake_threshold=float(values.get("wake_threshold", defaults.wake_threshold)),
            wake_rms_gate_min=int(values.get("wake_rms_gate_min", defaults.wake_rms_gate_min)),
            wake_debounce_secs=float(values.get("wake_debounce_secs", defaults.wake_debounce_secs)),
            wake_chime_path=str(values.get("wake_chime_path", defaults.wake_chime_path)),
            session_end_chime_path=str(values.get("session_end_chime_path", defaults.session_end_chime_path)),
            session_idle_secs=float(values.get("session_idle_secs", defaults.session_idle_secs)),
            max_steps=int(values.get("max_steps", defaults.max_steps)),
            max_minutes=float(values.get("max_minutes", defaults.max_minutes)),
            record_conversations=bool(values.get("record_conversations", defaults.record_conversations)),
            follow_speaker=bool(values.get("follow_speaker", defaults.follow_speaker)),
        )
        config.validate()
        return config

    def validate(self) -> None:
        if self.sample_rate != 16000:
            raise VoiceConfigError("sample_rate must be 16000")
        if self.capture_channels != 6:
            raise VoiceConfigError("capture_channels must be 6")
        if self.capture_channel_index < 0 or self.capture_channel_index >= self.capture_channels:
            raise VoiceConfigError("capture_channel_index must be between 0 and 5")
        if self.output_channels != 1:
            raise VoiceConfigError("output_channels must be 1")
        if not 1.0 <= self.mic_board_gain <= 50.0:
            raise VoiceConfigError("mic_board_gain must be between 1 and 50")
        if self.openai_model not in OPENAI_MODEL_CHOICES:
            raise VoiceConfigError(f"openai_model must be one of: {', '.join(OPENAI_MODEL_CHOICES)}")
        if self.wake_threshold < 0.0 or self.wake_threshold > 1.0:
            raise VoiceConfigError("wake_threshold must be between 0 and 1")
        if self.wake_rms_gate_min < 0:
            raise VoiceConfigError("wake_rms_gate_min must be >= 0")
        if self.wake_debounce_secs < 0.0:
            raise VoiceConfigError("wake_debounce_secs must be >= 0")
        if self.session_idle_secs < 0.0:
            raise VoiceConfigError("session_idle_secs must be >= 0")
        if self.max_steps < 1:
            raise VoiceConfigError("max_steps must be at least 1")
        if self.max_minutes <= 0.0:
            raise VoiceConfigError("max_minutes must be more than 0")

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


# The dashboard's fields for Voice2: Voice1's list, without the settings Voice2 does not have, and its own.
VOICE2_FIELDS = (
    {
        "key": "mic_board_gain",
        "label": "Mic board gain",
        "type": "number",
        "help": "1 .. 50, on the mic board itself, before echo cancellation. If you lower it, lower Wake RMS gate too.",
        "min": 1,
        "max": 50,
        "step": 1,
    },
    *(field for field in VOICE_FIELDS if field["key"] in {f.name for f in fields(Voice2Config)}),
    {
        "key": "max_steps",
        "label": "Max steps",
        "type": "number",
        "help": "How many times one request may act and check before the robot stops and says how far it got.",
        "min": 1,
        "max": 200,
        "step": 1,
    },
    {
        "key": "max_minutes",
        "label": "Max minutes",
        "type": "number",
        "help": "How long one request may work before the robot stops and says how far it got. The clock starts again when a trip ends.",
        "min": 0.5,
        "max": 60,
        "step": 0.5,
    },
    {
        "key": "record_conversations",
        "label": "Record conversations",
        "type": "boolean",
        "help": "Keeps the last 10 minutes of conversation audio in memory, for debugging. A restart wipes it.",
    },
    {
        "key": "follow_speaker",
        "label": "Turn the head to the speaker",
        "type": "boolean",
        "help": "In a conversation the head turns the way the voice came from, then to the face it finds there. A change takes hold at the next conversation.",
    },
)


def seed_voice2_config(path: str = DEFAULT_CONFIG_PATH, voice1_path: str = VOICE1_CONFIG_PATH) -> None:
    """On Voice2's first start, take Voice1's settings, but not its mic channel or wake gate. Voice1's file is only read."""
    if Path(path).exists():
        return
    voice1 = load_voice_config(voice1_path)
    values = voice1.to_dict() | {
        "wake_word_enabled": voice1.enabled and voice1.wake_word_enabled,
        "capture_channel_index": Voice2Config.capture_channel_index,
        "wake_rms_gate_min": Voice2Config.wake_rms_gate_min,
    }
    save_voice2_config(Voice2Config.from_dict(values), path)


def load_voice2_config(path: str = DEFAULT_CONFIG_PATH) -> Voice2Config:
    config_path = Path(path)
    try:
        values = json.loads(config_path.read_text())
    except FileNotFoundError:
        return Voice2Config()
    except json.JSONDecodeError as exc:
        raise VoiceConfigError(f"Invalid voice2 config at {config_path}: {exc}") from exc
    if not isinstance(values, dict):
        raise VoiceConfigError(f"Invalid voice2 config at {config_path}: expected a JSON object")
    try:
        return Voice2Config.from_dict(values)
    except (TypeError, ValueError) as exc:
        if isinstance(exc, VoiceConfigError):
            raise
        raise VoiceConfigError(f"Invalid voice2 config at {config_path}: {exc}") from exc


def save_voice2_config(config: Voice2Config, path: str = DEFAULT_CONFIG_PATH) -> None:
    save_voice_config(config, path)    # the same atomic write; it only needs to_dict()
