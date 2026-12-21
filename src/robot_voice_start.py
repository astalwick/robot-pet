#!/usr/bin/env python3
"""Start the chosen voice engine. This process becomes that engine, so only one ever runs."""

from __future__ import annotations

import os
import sys
from pathlib import Path

from config.voice_engine import read_voice_engine
from lib.log import setup_logging

SCRIPTS = {"voice1": "robot_voice.py", "voice2": "robot_voice2.py"}

log = setup_logging("robot-voice-start")


def main() -> None:
    engine, why = read_voice_engine()
    log.info("starting %s: %s", engine, why)
    os.execv(sys.executable, [sys.executable, str(Path(__file__).with_name(SCRIPTS[engine])), *sys.argv[1:]])


if __name__ == "__main__":
    main()
