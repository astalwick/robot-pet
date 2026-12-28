import os
import sys
import unittest
from types import SimpleNamespace
from unittest.mock import patch

ROOT = os.path.dirname(os.path.dirname(__file__))
sys.path.insert(0, os.path.join(ROOT, "src"))

from drivers.controller import ControllerDriver, ecodes


class FakeDevice:
    def __init__(self, events=(), error=None):
        self.events = events
        self.error = error

    def read_loop(self):
        if self.error is not None:
            raise self.error
        yield from self.events


class FakeDualSensePart:
    """One of the DualSense's input devices, backed by a pipe so select() works on it."""

    def __init__(self, name, events=()):
        self.name = name
        self.uniq = "aa:bb"
        self.events = events
        self.read_end, self.write_end = os.pipe()

    def report(self):
        os.write(self.write_end, b"x")

    def fileno(self):
        return self.read_end

    def read(self):
        os.read(self.read_end, 65536)
        return self.events

    def absinfo(self, _axis):
        return SimpleNamespace(min=0, max=255, resolution=1024)

    def close(self):
        pass


class DualSenseTest(unittest.TestCase):
    def setUp(self):
        name = "DualSense Wireless Controller"
        rb_press = SimpleNamespace(type=ecodes.EV_KEY, code=ecodes.BTN_TR, value=1)
        self.touchpad = FakeDualSensePart(f"{name} Touchpad")
        self.motion_sensors = FakeDualSensePart(f"{name} Motion Sensors")
        self.gamepad = FakeDualSensePart(name, [rb_press])
        parts = {"touchpad": self.touchpad, "motion": self.motion_sensors, "gamepad": self.gamepad}
        for part in parts.values():
            self.addCleanup(os.close, part.read_end)
            self.addCleanup(os.close, part.write_end)
        for name, value in (
            ("list_devices", lambda: list(parts)),
            ("InputDevice", parts.get),
            ("LINK_TIMEOUT_SECONDS", 0.05),
        ):
            patcher = patch(f"drivers.controller.{name}", value)
            patcher.start()
            self.addCleanup(patcher.stop)

    def test_connects_to_the_gamepad_and_reads_its_stick_range(self):
        self.motion_sensors.report()
        driver = ControllerDriver()

        self.assertTrue(driver.connect())

        self.assertIs(driver.device, self.gamepad)
        self.assertIs(driver.motion_sensors, self.motion_sensors)
        driver._handle_axis(driver.AXIS_LEFT_Y, 0)
        self.assertEqual(driver.state.left_stick_y, -1.0)
        driver._handle_axis(driver.AXIS_LEFT_Y, 255)
        self.assertEqual(driver.state.left_stick_y, 1.0)
        driver._handle_axis(driver.AXIS_LEFT_Y, 128)
        self.assertEqual(driver.state.left_stick_y, 0.0)

    def test_does_not_connect_while_the_link_is_silent(self):
        driver = ControllerDriver()

        self.assertFalse(driver.connect())
        self.assertIsNone(driver.device)

    def test_silence_signals_disconnect(self):
        self.motion_sensors.report()
        driver = ControllerDriver()
        driver.connect()
        self.gamepad.report()
        driver._running = True
        disconnected = []
        driver._on_disconnect = lambda: disconnected.append(True)

        driver._read_loop()

        self.assertTrue(driver.state.rb)  # still held when the link dropped
        self.assertEqual(disconnected, [True])
        self.assertIn("nothing from the controller", driver.disconnect_reason)

    def test_powering_off_drops_the_bluetooth_link(self):
        self.motion_sensors.report()
        driver = ControllerDriver()
        driver.connect()

        with patch("drivers.controller.subprocess.run") as run:
            driver.power_off()

        self.assertEqual(run.call_args.args[0], ["bluetoothctl", "disconnect", "aa:bb"])

    def test_a_power_off_that_fails_is_survived(self):
        self.motion_sensors.report()
        driver = ControllerDriver()
        driver.connect()

        with patch("drivers.controller.subprocess.run", side_effect=FileNotFoundError("bluetoothctl")):
            driver.power_off()

    def test_a_controller_being_turned_is_moving_until_a_second_passes_without_it(self):
        def turning_at(degrees_per_second):
            return [SimpleNamespace(type=ecodes.EV_ABS, code=ecodes.ABS_RX, value=int(degrees_per_second * 1024))]

        self.motion_sensors.report()
        driver = ControllerDriver()
        driver.connect()

        driver._note_motion(turning_at(-0.5))  # a gyro reads a little off zero at rest
        driver._note_motion(turning_at(-0.2))
        self.assertFalse(driver.state.moving)

        driver._note_motion(turning_at(4.0))
        self.assertTrue(driver.state.moving)

        driver.gyro_second_ends_at = 0.0  # that second is over
        driver._note_motion(turning_at(4.1))
        self.assertTrue(driver.state.moving)
        driver.gyro_second_ends_at = 0.0
        driver._note_motion(turning_at(4.0))
        self.assertFalse(driver.state.moving)  # a steady reading is not movement


class ControllerDriverTest(unittest.TestCase):
    def test_an_xbox_controller_is_left_to_turn_itself_off(self):
        driver = ControllerDriver()
        driver.device = FakeDevice()

        with patch("drivers.controller.subprocess.run") as run:
            driver.power_off()

        run.assert_not_called()

    def test_reader_normal_exit_signals_disconnect(self):
        driver = ControllerDriver()
        driver.device = FakeDevice()
        driver._running = True
        disconnected = []
        driver._on_disconnect = lambda: disconnected.append(True)

        driver._read_loop()

        self.assertEqual(disconnected, [True])
        self.assertEqual(driver.disconnect_reason, "controller input reader exited")

    def test_autorepeat_event_keeps_button_pressed(self):
        # evdev EV_KEY values: 0 = release, 1 = press, 2 = autorepeat. A repeat
        # on RB (the dead-man) must not read as a release mid-drive.
        driver = ControllerDriver()

        driver._handle_button(driver.BTN_RB, 1)
        self.assertTrue(driver.state.rb)
        driver._handle_button(driver.BTN_RB, 2)
        self.assertTrue(driver.state.rb)
        driver._handle_button(driver.BTN_RB, 0)
        self.assertFalse(driver.state.rb)

    def test_reader_exception_signals_disconnect(self):
        driver = ControllerDriver()
        driver.device = FakeDevice(error=RuntimeError("fake failure"))
        driver._running = True
        disconnected = []
        driver._on_disconnect = lambda: disconnected.append(True)

        driver._read_loop()

        self.assertEqual(disconnected, [True])
        self.assertEqual(driver.disconnect_reason, "controller input reader crashed: fake failure")


if __name__ == "__main__":
    unittest.main()
