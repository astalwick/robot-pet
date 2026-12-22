#!/usr/bin/env python3
"""Fetch the robot's recording of its latest conversations. The robot keeps it in memory and writes nothing.

    python3 scripts/grab_voice_recording.py

Turn on "Record conversations" in the dashboard's Voice2 settings first. A
restart or redeploy wipes the recording, so grab it before either. It is saved
as a WAV and a JSON of what happened when, in data/voice-recordings, which git ignores.
"""

import json
import subprocess
import time
import wave
from pathlib import Path

ROBOT = "pi@robot-pi.local"
SAVE_DIR = Path(__file__).resolve().parent.parent / "data" / "voice-recordings"

ASK_THE_ROBOT = """
import shutil, socket, sys
voice = socket.socket(socket.AF_UNIX)
voice.connect("/run/robot-pet/voice-command.sock")
voice.sendall(b'{"cmd": "grab_recording"}\\n')
shutil.copyfileobj(voice.makefile("rb"), sys.stdout.buffer)
"""


def main() -> None:
    reply = subprocess.run(["ssh", ROBOT, "python3 -"], input=ASK_THE_ROBOT.encode(), stdout=subprocess.PIPE, check=True).stdout
    header, audio = reply.split(b"\n", 1)
    recording = json.loads(header)
    if not recording.get("frames"):
        raise SystemExit(f"Nothing recorded: {recording}")

    SAVE_DIR.mkdir(parents=True, exist_ok=True)
    path = SAVE_DIR / time.strftime("%Y-%m-%d-%H%M%S.wav")
    with wave.open(str(path), "wb") as wav:
        wav.setnchannels(1)
        wav.setsampwidth(2)
        wav.setframerate(recording["sample_rate"])
        wav.writeframes(audio)
    path.with_suffix(".json").write_text(json.dumps(recording, indent=1))
    print(f"{len(audio) / 2 / recording['sample_rate'] / 60:.1f} minutes saved to {path}")


if __name__ == "__main__":
    main()
