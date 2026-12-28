#!/usr/bin/env python3
"""
Print how much the PS5 controller moves, one line a second.

This is for choosing the number that tells "it is lying somewhere" from "it is in
someone's hands". Run it with the controller on a table, on a sofa as someone sits
down, and held still in a hand, then compare.

    turn   how much its turning speed changed within the second, in degrees a second
    jolt   how much the pull on it changed within the second, in g

Each is the gap between the lowest and highest reading, on whichever axis moved most.
The gyro reads about 1.5 degrees a second while the controller lies still, so the
reading itself says little. How much it changes says more.

It reads alongside gamepad-teleop, so nothing needs stopping. Ctrl+C ends it and
prints what was usual and what was the most.

Usage:
    cd ~/robot-pet
    source .venv/bin/activate
    python scripts/diagnostics/controller-motion.py
"""

import statistics
import sys
import time

from evdev import InputDevice, ecodes, list_devices

GYRO = (ecodes.ABS_RX, ecodes.ABS_RY, ecodes.ABS_RZ)
ACCELEROMETER = (ecodes.ABS_X, ecodes.ABS_Y, ecodes.ABS_Z)


def find_motion_sensors():
    for path in list_devices():
        device = InputDevice(path)
        if device.name.endswith("Motion Sensors"):
            return device
        device.close()
    return None


def main():
    device = find_motion_sensors()
    if not device:
        print("ERROR: Could not find the PS5 controller's motion sensors. Is it connected?")
        sys.exit(1)

    # Linux only reports an axis when it changes, so each second starts from the last reading.
    steps = {axis: device.absinfo(axis).resolution for axis in GYRO + ACCELEROMETER}
    latest = {axis: device.absinfo(axis).value for axis in GYRO + ACCELEROMETER}
    lowest, highest = dict(latest), dict(latest)
    turns, jolts = [], []
    second_ends_at = time.monotonic() + 1

    print(f"Reading {device.path}: {device.name}. Press Ctrl+C to stop.")
    try:
        for event in device.read_loop():
            if event.type == ecodes.EV_ABS:
                latest[event.code] = event.value
                lowest[event.code] = min(lowest[event.code], event.value)
                highest[event.code] = max(highest[event.code], event.value)
            if time.monotonic() >= second_ends_at:
                turns.append(max((highest[axis] - lowest[axis]) / steps[axis] for axis in GYRO))
                jolts.append(max((highest[axis] - lowest[axis]) / steps[axis] for axis in ACCELEROMETER))
                print(f"turn {turns[-1]:7.2f} deg/s   jolt {jolts[-1]:6.3f} g")
                lowest, highest = dict(latest), dict(latest)
                second_ends_at += 1
    except KeyboardInterrupt:
        pass

    if turns:
        print(f"\n{len(turns)} seconds.")
        print(f"turn: usually {statistics.median(turns):.2f}, at most {max(turns):.2f} deg/s")
        print(f"jolt: usually {statistics.median(jolts):.3f}, at most {max(jolts):.3f} g")


if __name__ == "__main__":
    main()
