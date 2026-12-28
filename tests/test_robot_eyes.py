import json
import os
import socket
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from robot_eyes import Eyes, answer, rest, serve
from telemetry.socket_client import publish_message, send_voice_command


class FakePort:
    """An ESP32 that has just restarted: it prints some text first, and doesn't hear the first command."""

    port = os.devnull  # a path that exists, so it counts as plugged in

    def __init__(self):
        self.state = {"ok": True, "expression": "neutral", "talking": False, "awake": True}
        self.commands = []
        self.lines = [b"ESP-ROM:esp32s3\r\n"]
        self.unplugged = False

    def reset_input_buffer(self):
        if self.commands:
            self.lines.clear()

    def write(self, data):
        if self.unplugged:
            raise OSError("unplugged")
        command = data.decode().strip()
        self.commands.append(command)
        if len(self.commands) == 1:
            return
        if command in ("happy", "sad", "neutral"):
            self.state["expression"] = command
        elif command.startswith("talking"):
            self.state["talking"] = command == "talking on"
        elif command in ("sleep", "wake"):
            self.state["awake"] = command == "wake"
        elif command != "status":
            self.lines.append(b'{"ok": false, "error": "unknown command"}\n')
            return
        self.lines.append(json.dumps(self.state).encode() + b"\n")

    def readline(self):
        return self.lines.pop(0) if self.lines else b""

    def close(self):
        pass


def nothing_plugged_in():
    raise FileNotFoundError("not plugged in")


class RobotEyesTest(unittest.TestCase):
    def setUp(self):
        self.port = FakePort()
        self.eyes = Eyes(open_port=lambda: self.port)

    def test_passes_a_command_on_and_returns_the_reply(self):
        reply = self.eyes.send("happy")
        self.assertEqual(reply, {"ok": True, "expression": "happy", "talking": False, "awake": True})

    def test_an_unknown_command_is_an_error_and_keeps_the_connection(self):
        self.assertEqual(self.eyes.send("hapy"), {"ok": False, "error": "unknown command"})
        self.assertTrue(self.eyes.send("happy")["ok"])

    def test_says_so_when_nothing_is_plugged_in(self):
        self.eyes.open_port = nothing_plugged_in
        self.assertEqual(self.eyes.send("happy"), {"ok": False, "error": "eyes not connected"})

    def test_restores_the_face_when_the_eyes_come_back(self):
        for command in ("sad", "talking on", "sleep"):
            self.eyes.send(command)
        self.port.unplugged = True
        self.assertFalse(self.eyes.send("status")["ok"])

        self.port = FakePort()
        self.eyes.connect()
        self.assertEqual(self.port.state, {"ok": True, "expression": "sad", "talking": True, "awake": False})

    def test_notices_the_eyes_were_unplugged_while_idle(self):
        self.eyes.send("sad")
        self.port.port = "/dev/no-such-port"
        self.port = FakePort()
        self.eyes.connect()
        self.assertEqual(self.port.state["expression"], "sad")

    def test_rejects_anything_but_one_command(self):
        for line in (b"", b"happy\n", b"[]\n", b"{}\n", b'{"cmd": 5}\n', b'{"cmd": "happy\\nsad"}\n'):
            self.assertFalse(answer(self.eyes, line)["ok"], line)
        self.assertEqual(self.port.commands, [])

    def test_an_expression_given_some_seconds_goes_back_to_neutral_when_they_are_up(self):
        with mock.patch("robot_eyes.time.monotonic", return_value=100.0) as clock:
            self.assertEqual(answer(self.eyes, b'{"cmd": "happy", "for_seconds": 20}')["expression"], "happy")
            answer(self.eyes, b'{"cmd": "talking on"}')     # not an expression, so the seconds still count
            clock.return_value = 119.0
            rest(self.eyes)
            self.assertEqual(self.port.state["expression"], "happy")
            clock.return_value = 120.0
            rest(self.eyes)
            self.assertEqual(self.port.state["expression"], "neutral")

    def test_a_later_expression_without_seconds_stays(self):
        with mock.patch("robot_eyes.time.monotonic", return_value=100.0) as clock:
            answer(self.eyes, b'{"cmd": "happy", "for_seconds": 20}')
            answer(self.eyes, b'{"cmd": "sad", "for_seconds": null}')
            clock.return_value = 500.0
            rest(self.eyes)
        self.assertEqual(self.port.state["expression"], "sad")
        self.assertFalse(answer(self.eyes, b'{"cmd": "happy", "for_seconds": "long"}')["ok"])

    def test_answers_over_the_socket(self):
        with tempfile.TemporaryDirectory() as folder:
            path = folder + "/eyes.sock"
            server = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)  # the thread keeps using it
            server.bind(path)
            server.listen()
            threading.Thread(target=serve, args=(self.eyes, server), daemon=True).start()
            self.assertEqual(send_voice_command(path, {"cmd": "happy"})["expression"], "happy")
            self.assertFalse(send_voice_command(path, {"cmd": "nope"})["ok"])
            self.assertTrue(publish_message(path, {"cmd": "sad"}))  # hangs up without waiting
            self.assertEqual(send_voice_command(path, {"cmd": "status"})["expression"], "sad")


if __name__ == "__main__":
    unittest.main()
