#!/usr/bin/env python3
"""ROS lidar scan node: turns the driver's /scan_raw into the /scan everyone reads.

The driver only reports the readings the lidar really took, so its scans have
a different number of beams every turn, and slam_toolbox refuses any scan that
is not the size of the first. Here every beam goes into the nearest of 720
half-degree slots. The closest reading wins a shared slot, and a slot nothing
landed in says inf: nothing came back from there.

The neck is a tube 19 cm from the lidar, so it is in every scan. Readings
toward it are dropped. Beside it are two slivers where the neck blocks the
lidar's view of what is behind; nothing comes back from those, so they are
already inf, wherever they fall.
"""

import math

import rclpy
from rclpy.executors import ExternalShutdownException
from rclpy.node import Node
from rclpy.qos import qos_profile_sensor_data
from sensor_msgs.msg import LaserScan

from lib.log import setup_logging

log = setup_logging("robot-lidar-scan")

SLOTS = 720
# Where the neck is, in degrees of the lidar's own frame. The tube itself reads
# at 0.4 to 4.1; the rest is margin.
NECK_FROM_DEGREES = 359.0
NECK_TO_DEGREES = 4.5


def slot_ranges(ranges, angle_min: float, angle_increment: float) -> list[float]:
    """One range per half degree, from a raw scan's beams."""
    slots = [math.inf] * SLOTS
    for index, distance in enumerate(ranges):
        # a raw beam holds a reading from anywhere in its step, so aim for the middle
        degrees = math.degrees(angle_min + (index + 0.5) * angle_increment) % 360.0
        if NECK_TO_DEGREES < degrees < NECK_FROM_DEGREES:
            slot = round(degrees * SLOTS / 360.0) % SLOTS
            slots[slot] = min(slots[slot], distance)
    return slots


class LidarScanNode(Node):
    def __init__(self) -> None:
        super().__init__("robot_lidar_scan")
        self.scan_publisher = self.create_publisher(LaserScan, "/scan", qos_profile_sensor_data)
        self.create_subscription(LaserScan, "/scan_raw", self.on_raw_scan, qos_profile_sensor_data)

    def on_raw_scan(self, raw: LaserScan) -> None:
        scan = LaserScan()
        scan.header = raw.header
        scan.angle_min = 0.0
        scan.angle_max = 2 * math.pi
        scan.angle_increment = 2 * math.pi / SLOTS
        scan.time_increment = raw.scan_time / SLOTS
        scan.scan_time = raw.scan_time
        scan.range_min = raw.range_min
        scan.range_max = raw.range_max
        scan.ranges = slot_ranges(raw.ranges, raw.angle_min, raw.angle_increment)
        self.scan_publisher.publish(scan)


def main() -> None:
    rclpy.init()
    node = LidarScanNode()
    log.info("lidar scan node starting")
    try:
        rclpy.spin(node)
    except (KeyboardInterrupt, ExternalShutdownException):
        pass
    finally:
        node.destroy_node()
        rclpy.try_shutdown()
    log.info("lidar scan node stopped")


if __name__ == "__main__":
    main()
