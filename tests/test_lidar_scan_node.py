import math
import os
import sys
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(__file__))
sys.path.insert(0, os.path.join(ROOT, "src"))

# The node imports ROS, which is not installed here. Stand-ins are enough:
# these tests only call slot_ranges().
ros_modules = {name: mock.MagicMock() for name in ("rclpy", "rclpy.executors", "rclpy.node", "rclpy.qos", "sensor_msgs", "sensor_msgs.msg")}
sys.modules.update(ros_modules)
from ros_nodes import lidar_scan_node
for name in ros_modules:
    del sys.modules[name]


def slots(raw_ranges: list[float], first_degrees: float = 0.0) -> list[float]:
    """slot_ranges() for a raw scan whose beams share the circle evenly, as the driver's do."""
    return lidar_scan_node.slot_ranges(raw_ranges, math.radians(first_degrees), 2 * math.pi / len(raw_ranges))


class SlotRangesTest(unittest.TestCase):
    def test_every_scan_is_the_same_size(self):
        self.assertEqual(len(slots([1.0] * 790)), 720)
        self.assertEqual(len(slots([1.0] * 814)), 720)

    def test_a_beam_lands_in_the_slot_nearest_its_middle(self):
        # 800 beams of 0.45 degrees: beam 200 covers 90 to 90.45
        raw = [math.inf] * 800
        raw[200] = 1.5
        ranges = slots(raw)
        self.assertEqual(ranges[180], 1.5)
        self.assertEqual(ranges.count(math.inf), 719)

    def test_the_raw_scan_starts_wherever_its_first_reading_was(self):
        raw = [math.inf] * 800
        raw[200] = 1.5
        self.assertEqual(slots(raw, first_degrees=0.4)[181], 1.5)

    def test_a_wall_all_round_leaves_no_empty_slot_but_the_neck(self):
        ranges = slots([2.0] * 800)
        self.assertEqual([slot for slot in range(720) if ranges[slot] == math.inf], [*range(9), 719])

    def test_the_closest_reading_wins_a_shared_slot(self):
        # 1440 beams of a quarter degree: beams 360 and 361 share slot 181
        raw = [math.inf] * 1440
        raw[360] = 2.0
        raw[361] = 0.8
        self.assertEqual(slots(raw)[181], 0.8)

    def test_the_neck_is_dropped(self):
        # the tube fills the beams from 0 to 4.05 degrees, and the last one before 360
        raw = [3.0] * 800
        raw[0:9] = [0.187] * 9
        raw[799] = 0.187
        self.assertEqual(min(slots(raw)), 3.0)


if __name__ == "__main__":
    unittest.main()
