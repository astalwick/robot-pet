#!/usr/bin/env python3
"""
Log everything the ReSpeaker board says about where sound comes from, ten times a second.

It is for choosing what the voice service should read:
see docs/plans/2026-12-28 - mic direction.md.

The output is CSV. Angles are in degrees as the board counts them, not turned to
the robot's front. A speech energy above 0 means the board hears speech in that
beam. "speaker" is empty while the board hears speech in neither focused beam.

Usage:
    cd ~/robot-pet
    source .venv/bin/activate
    python scripts/diagnostics/respeaker-direction-log.py > front-quiet.csv
    Ctrl-C to stop
"""

import math
import struct
import sys
import time
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO_ROOT / "src"))

from drivers.respeaker import USB_VENDOR_DEVICE_IN, ReSpeakerDoA, ReSpeakerError

LOG_SECS = 0.1      # how often the voice service reads the board
TRY_AGAIN = 64      # the board's status for "not ready, ask again"

# (resource, command, how the values are packed), from respeaker-flex-python-control/xvf_host.py
VERSION = (48, 0, "<3B")
DOA_VALUE = (20, 18, "<2H")                     # degrees, and 1 while the board hears speech
AEC_AZIMUTH_VALUES = (33, 75, "<4f")            # radians: focused beam 1, focused beam 2, free-running, auto-selected
AEC_SPENERGY_VALUES = (33, 80, "<4f")           # speech energy of the same four beams
AUDIO_MGR_SELECTED_AZIMUTHS = (35, 11, "<2f")   # radians: the speaker's bearing (NaN for none), the auto-selected beam's


def read(device, resource, command, packing):
    """One value of the board's: a status byte, then the numbers."""
    while True:
        response = device.ctrl_transfer(USB_VENDOR_DEVICE_IN, 0, 0x80 | command, resource, 1 + struct.calcsize(packing), 1000)
        if response[0] == 0:
            return struct.unpack(packing, bytes(response[1:]))
        if response[0] != TRY_AGAIN:
            sys.exit(f"The board would not give resource {resource} command {command}: status {response[0]}")
        time.sleep(0.01)


def degrees(radians):
    return "" if math.isnan(radians) else f"{math.degrees(radians) % 360:.0f}"


def main():
    try:
        device = ReSpeakerDoA.open().device
    except ReSpeakerError as error:
        sys.exit(str(error))
    print("firmware " + ".".join(str(part) for part in read(device, *VERSION)), file=sys.stderr)

    print("seconds,doa_value,speech,focused_1,focused_2,free_running,auto_selected,"
          "energy_focused_1,energy_focused_2,energy_free_running,energy_auto_selected,speaker,speaker_auto_selected")
    started = time.monotonic()
    try:
        while True:
            angle, speech = read(device, *DOA_VALUE)
            row = [f"{time.monotonic() - started:.2f}", str(angle), str(speech)]
            row += [degrees(beam) for beam in read(device, *AEC_AZIMUTH_VALUES)]
            row += [f"{energy:.3g}" for energy in read(device, *AEC_SPENERGY_VALUES)]
            row += [degrees(bearing) for bearing in read(device, *AUDIO_MGR_SELECTED_AZIMUTHS)]
            print(",".join(row), flush=True)
            time.sleep(LOG_SECS)
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
