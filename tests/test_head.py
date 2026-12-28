import logging
import os
import sys
import unittest
from types import SimpleNamespace
from unittest.mock import patch

ROOT = os.path.dirname(os.path.dirname(__file__))
sys.path.insert(0, os.path.join(ROOT, "src"))

from drivers.head import COAST, MIDDLE, POSITION, READ, STEPS_PER_DEGREE, TARGET, TORQUE, HeadDriver

logging.getLogger("head").disabled = True


class FakePort:
    """Three servos that remember what they were told, and answer like the real ones."""

    def __init__(self):
        self.positions = {1: MIDDLE, 2: MIDDLE, 3: MIDDLE}
        self.targets = {}
        self.torque_on = set()
        self.silent = set()
        self.unplugged = False
        self.closed = False
        self.packets = 0
        self.reply = b""

    def reset_input_buffer(self):
        self.reply = b""

    def write(self, packet):
        if self.unplugged:
            raise OSError("unplugged")
        self.packets += 1
        servo_id, _length, instruction, address, *values = packet[2:-1]
        if servo_id in self.silent:
            return
        data = b""
        if instruction == READ and address == POSITION:
            data = self.positions[servo_id].to_bytes(2, "big")
        elif address == TARGET:
            self.targets[servo_id] = int.from_bytes(bytes(values[:2]), "big")
        elif address == TORQUE:
            self.torque_on.add(servo_id)
        body = bytes([servo_id, len(data) + 2, 0]) + data
        self.reply = b"\xff\xff" + body + bytes([~sum(body) & 0xFF])

    def read(self, count):
        data, self.reply = self.reply[:count], self.reply[count:]
        return data

    def close(self):
        self.closed = True


def steps(degrees):
    return round(MIDDLE + degrees * STEPS_PER_DEGREE)


class HeadDriverTest(unittest.TestCase):
    def setUp(self):
        self.port = FakePort()
        self.head = HeadDriver()
        self.head.port = self.port

    def test_each_joint_heads_for_its_own_limit(self):
        self.head.steer((1, 1, 1))
        self.assertEqual(self.port.targets, {1: steps(120), 2: steps(25), 3: steps(65)})
        self.head.steer((-1, -1, -1))
        self.assertEqual(self.port.targets, {1: steps(-120), 2: steps(-25), 3: steps(-40)})
        self.assertEqual(self.port.torque_on, {1, 2, 3})

    def test_letting_go_stops_the_joint_just_ahead_of_where_it_is(self):
        self.head.steer((1, 0, -1))
        self.port.positions.update({1: 600, 3: 500})
        self.head.steer((0, 0, 0))
        self.assertEqual(self.port.targets, {1: 600 + COAST, 3: 500 - COAST})

    def test_centering_carries_on_after_the_button_is_released(self):
        self.port.positions = {1: steps(90), 2: steps(-20), 3: steps(50)}
        self.head.steer(("center", "center", "center"))
        self.head.steer((0, 0, 0))
        self.assertEqual(self.port.targets, {1: MIDDLE, 2: MIDDLE, 3: MIDDLE})
        self.assertEqual(self.port.torque_on, {1, 2, 3})

    def test_steering_takes_over_from_centering(self):
        self.head.steer(("center", "center", "center"))
        self.head.steer((1, 0, 0))
        self.assertEqual(self.port.targets, {1: steps(120), 2: MIDDLE, 3: MIDDLE})
        self.port.positions[1] = 600
        self.head.steer((0, 0, 0))
        self.assertEqual(self.port.targets, {1: 600 + COAST, 2: MIDDLE, 3: MIDDLE})

    def test_letting_go_near_a_limit_never_goes_past_it(self):
        self.head.steer((1, 0, 0))
        self.port.positions[1] = steps(119)
        self.head.steer((0, 0, 0))
        self.assertEqual(self.port.targets, {1: steps(120)})

    def test_nothing_is_sent_until_something_changes(self):
        self.head.steer((0, 0, 0))
        self.assertEqual(self.port.packets, 0)
        self.head.steer((1, 0, 0))
        packets = self.port.packets
        self.head.steer((1, 0, 0))
        self.assertEqual(self.port.packets, packets)

    def test_a_missed_stop_is_sent_again_and_other_joints_still_stop(self):
        self.head.steer((1, 0, 1))
        self.port.silent = {1}
        self.head.steer((0, 0, 0))
        self.assertEqual(self.port.targets, {1: steps(120), 3: MIDDLE + COAST})
        self.port.silent = set()
        self.head.steer((0, 0, 0))
        self.assertEqual(self.port.targets, {1: MIDDLE + COAST, 3: MIDDLE + COAST})

    def test_pointing_glides_each_joint_to_its_angle_and_no_further_than_its_limit(self):
        self.assertEqual(self.head.point([30, None, 90]), [30, None, 65])
        self.assertEqual(self.port.targets, {1: steps(30), 3: steps(65)})
        self.assertEqual(self.port.torque_on, {1, 3})

    def test_angles_are_read_in_degrees(self):
        self.port.positions = {1: steps(30), 2: steps(-10), 3: steps(20)}
        for angle, expected in zip(self.head.angles(), (30, -10, 20), strict=True):
            self.assertAlmostEqual(angle, expected, delta=0.2)

    def test_servos_without_power_are_an_error_to_point_or_to_read(self):
        self.port.silent = {1, 2, 3}
        with self.assertRaises(OSError):
            self.head.angles()
        with self.assertRaises(OSError):
            self.head.point([30, 0, 0])

    def test_an_unplugged_adapter_is_closed_and_opened_again(self):
        self.port.unplugged = True
        self.head.steer((1, 0, 0))
        self.assertTrue(self.port.closed)

        new_port = FakePort()
        with patch.dict(sys.modules, serial=SimpleNamespace(Serial=lambda *_args, **_options: new_port)):
            self.head.steer((1, 0, 0))
        self.assertEqual(new_port.targets, {1: steps(120)})


if __name__ == "__main__":
    unittest.main()
