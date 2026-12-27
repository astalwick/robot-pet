"""Owns the USB port of the ESP32 that draws Bloop's eyes, so any program can use them.

Send one line of JSON to /run/robot-pet/eyes.sock and get one back:

    {"cmd": "happy"}  ->  {"ok": true, "expression": "happy", "talking": false, "awake": true}

The commands are the ESP32's own, listed in docs/eyes.md. This only passes them on. It doesn't
know their names or decide when to use them, so a new expression needs no change here.
"""

from __future__ import annotations

import argparse
import glob
import json
import os
import signal
import socket
import sys
import termios

from lib.log import setup_logging
from telemetry.messages import encode_json_line
from telemetry.paths import DEFAULT_EYES_SOCKET

EYES_PORT = "/dev/serial/by-id/usb-Espressif*"
REPLY_TIMEOUT_SECONDS = 1.0
STARTUP_TRIES = 5  # opening the port restarts the ESP32, so its first replies may not come
RECONNECT_SECONDS = 1.0
PORT_ERRORS = (OSError, ValueError, termios.error)  # unplugged, no answer, or a garbled one

log = setup_logging("robot-eyes")


def open_eyes_port():
    import serial

    ports = glob.glob(EYES_PORT)
    if not ports:
        raise FileNotFoundError("not plugged in")
    return serial.Serial(ports[0], 115200, timeout=REPLY_TIMEOUT_SECONDS, write_timeout=REPLY_TIMEOUT_SECONDS)


class Eyes:
    """The connection to the ESP32. It remembers the last state, to restore it after a restart."""

    def __init__(self, open_port=open_eyes_port) -> None:
        self.open_port = open_port
        self.port = None
        self.state = None
        self.last_error = None

    def connect(self) -> None:
        """Does nothing if already connected. If it fails, just call it again later."""
        if self.port and os.path.exists(self.port.port):
            return
        if self.port:
            self.disconnect("unplugged")
        try:
            self.port = self.open_port()
            self.wait_until_started()
            if self.state:
                self.ask(self.state["expression"])
                self.ask("talking on" if self.state["talking"] else "talking off")
                self.ask("wake" if self.state["awake"] else "sleep")
            log.info("eyes connected")
            self.last_error = None
        except PORT_ERRORS as error:
            self.disconnect(str(error))

    def disconnect(self, error: str) -> None:
        if error != self.last_error:
            log.warning("eyes not connected: %s", error)
        self.last_error = error
        if self.port:
            self.port.close()
        self.port = None

    def wait_until_started(self) -> None:
        for _ in range(STARTUP_TRIES - 1):
            try:
                self.ask("status")
                return
            except TimeoutError:
                pass
        self.ask("status")

    def ask(self, command: str) -> dict:
        self.port.reset_input_buffer()
        self.port.write(command.encode() + b"\n")
        while line := self.port.readline():
            if line.startswith(b"{"):  # it also prints some text as it starts
                return json.loads(line)
        raise TimeoutError("no answer from the eyes")

    def send(self, command: str) -> dict:
        self.connect()
        if not self.port:
            return {"ok": False, "error": "eyes not connected"}
        try:
            reply = self.ask(command)
        except PORT_ERRORS as error:
            self.disconnect(str(error))
            return {"ok": False, "error": "eyes not connected"}
        if reply["ok"]:
            self.state = reply
        return reply


def answer(eyes: Eyes, line: bytes) -> dict:
    try:
        command = json.loads(line)["cmd"].strip()
    except (ValueError, KeyError, TypeError, AttributeError):
        return {"ok": False, "error": 'expected a line like {"cmd": "happy"}'}
    if "\n" in command:
        return {"ok": False, "error": "one command at a time"}
    return eyes.send(command)


def serve(eyes: Eyes, server: socket.socket) -> None:
    """Answers one program at a time, and looks for the eyes while nobody is asking."""
    server.settimeout(RECONNECT_SECONDS)
    while True:
        eyes.connect()
        try:
            client, _ = server.accept()
        except TimeoutError:
            continue
        with client:
            client.settimeout(1)
            try:
                line = client.makefile("rb").readline()
                client.sendall(encode_json_line(answer(eyes, line)))
            except OSError:
                pass  # it hung up without waiting for the reply, which is fine


def main() -> None:
    parser = argparse.ArgumentParser(description="Passes commands on to Bloop's eyes.")
    parser.add_argument("--socket", default=DEFAULT_EYES_SOCKET)
    args = parser.parse_args()
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))

    if os.path.exists(args.socket):
        os.unlink(args.socket)
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as server:
        server.bind(args.socket)
        os.chmod(args.socket, 0o660)
        server.listen()
        log.info("listening on %s", args.socket)
        serve(Eyes(), server)


if __name__ == "__main__":
    main()
