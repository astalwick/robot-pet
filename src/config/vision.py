"""Persistent config for the robot vision service."""

from __future__ import annotations

import json
import os
import tempfile
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any


DEFAULT_CONFIG_PATH = "/home/pi/.config/robot-pet/vision.json"

MIN_DETECTION_RATE_HZ = 0.2
MAX_DETECTION_RATE_HZ = 10.0
MIN_DETECTION_MAX_WIDTH = 160
MAX_DETECTION_MAX_WIDTH = 1280


class VisionConfigError(ValueError):
    """Raised when a vision config file exists but cannot be used."""


def clamp(value: float, minimum: float, maximum: float) -> float:
    return max(minimum, min(maximum, value))


@dataclass(frozen=True)
class VisionConfig:
    enabled: bool = True
    detection_rate_hz: float = 0.5          # pictures a second
    conversation_rate_hz: float = 4.0       # and while the voice service follows a speaker with the head
    detection_max_width: int = 320

    @classmethod
    def from_dict(cls, values: dict[str, Any]) -> "VisionConfig":
        defaults = cls()
        return cls(
            enabled=bool(values.get("enabled", defaults.enabled)),
            detection_rate_hz=clamp(
                float(values.get("detection_rate_hz", defaults.detection_rate_hz)),
                MIN_DETECTION_RATE_HZ,
                MAX_DETECTION_RATE_HZ,
            ),
            conversation_rate_hz=clamp(
                float(values.get("conversation_rate_hz", defaults.conversation_rate_hz)),
                MIN_DETECTION_RATE_HZ,
                MAX_DETECTION_RATE_HZ,
            ),
            detection_max_width=int(
                clamp(
                    float(values.get("detection_max_width", defaults.detection_max_width)),
                    MIN_DETECTION_MAX_WIDTH,
                    MAX_DETECTION_MAX_WIDTH,
                )
            ),
        )

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


VISION_FIELDS = (
    {
        "key": "enabled",
        "label": "Vision enabled",
        "type": "boolean",
        "help": "Run face detection on the camera feed",
    },
    {
        "key": "detection_rate_hz",
        "label": "Detection rate (Hz)",
        "type": "number",
        "help": "0.2 .. 10.0; pictures a second outside a conversation",
        "min": 0.2,
        "max": 10.0,
        "step": 0.1,
    },
    {
        "key": "conversation_rate_hz",
        "label": "Detection rate in a conversation (Hz)",
        "type": "number",
        "help": "0.2 .. 10.0; pictures a second while the head follows whoever is talking",
        "min": 0.2,
        "max": 10.0,
        "step": 0.1,
    },
    {
        "key": "detection_max_width",
        "label": "Detector max width",
        "type": "number",
        "help": "160 .. 1280; current default is 320",
        "min": 160,
        "max": 1280,
        "step": 20,
    },
)


def load_vision_config(path: str = DEFAULT_CONFIG_PATH) -> VisionConfig:
    config_path = Path(path)
    try:
        values = json.loads(config_path.read_text())
    except FileNotFoundError:
        return VisionConfig()
    except json.JSONDecodeError as exc:
        raise VisionConfigError(f"Invalid vision config at {config_path}: {exc}") from exc

    if not isinstance(values, dict):
        raise VisionConfigError(f"Invalid vision config at {config_path}: expected a JSON object")

    try:
        return VisionConfig.from_dict(values)
    except (TypeError, ValueError) as exc:
        raise VisionConfigError(f"Invalid vision config at {config_path}: {exc}") from exc


def save_vision_config(config: VisionConfig, path: str = DEFAULT_CONFIG_PATH):
    config_path = Path(path)
    config_path.parent.mkdir(parents=True, exist_ok=True)
    data = json.dumps(config.to_dict(), indent=2, sort_keys=True) + "\n"

    with tempfile.NamedTemporaryFile(
        "w",
        dir=config_path.parent,
        prefix=f".{config_path.name}.",
        delete=False,
    ) as file_obj:
        file_obj.write(data)
        temp_name = file_obj.name

    os.replace(temp_name, config_path)
