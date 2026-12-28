import os
import sys
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(__file__))
sys.path.insert(0, os.path.join(ROOT, "src"))

# The node imports ROS, which is not installed here. Stand-ins are enough:
# these tests only call lidar_is_wanted().
ros_modules = {
    name: mock.MagicMock()
    for name in (
        "rclpy",
        "rclpy.executors",
        "rclpy.node",
        "rclpy.qos",
        "diagnostic_msgs",
        "diagnostic_msgs.msg",
        "lifecycle_msgs",
        "lifecycle_msgs.msg",
        "lifecycle_msgs.srv",
        "sensor_msgs",
        "sensor_msgs.msg",
    )
}
sys.modules.update(ros_modules)
from ros_nodes.lidar_status_node import lidar_is_wanted
for name in ros_modules:
    del sys.modules[name]


def snapshot(wheels_wanted=True, board_answers=True, rail_stale=False, motion_stale=False):
    return {
        "sources": {"motor_rail": {"stale": rail_stale}, "robot_motion": {"stale": motion_stale}},
        "motor_rail": {"state": "on", "wheels_wanted": wheels_wanted},
        "drive_status": {"roboclaw_ready": board_answers},
    }


class LidarIsWantedTest(unittest.TestCase):
    def test_wanted_when_something_wants_the_wheels_and_the_motor_board_answers(self):
        self.assertTrue(lidar_is_wanted(snapshot()))

    def test_not_wanted_when_the_rail_is_on_only_for_the_head(self):
        self.assertFalse(lidar_is_wanted(snapshot(wheels_wanted=False)))

    def test_not_wanted_while_the_motor_board_is_silent(self):
        # the wall switch is off: the lidar is USB powered and would spin for nothing
        self.assertFalse(lidar_is_wanted(snapshot(board_answers=False)))

    def test_not_wanted_on_old_news(self):
        self.assertFalse(lidar_is_wanted(snapshot(rail_stale=True)))
        self.assertFalse(lidar_is_wanted(snapshot(motion_stale=True)))
        self.assertFalse(lidar_is_wanted({}))


if __name__ == "__main__":
    unittest.main()
