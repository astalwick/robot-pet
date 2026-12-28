#!/usr/bin/env python3
"""ROS lidar status node: watches the apt rplidar driver for the dashboard, and
turns the lidar on while something wants the wheels.

The driver (robot-lidar.service) only speaks ROS, so this node listens to
/scan and the driver's /diagnostics, asks for its lifecycle state (active means
the lidar is on), and twice a second sends a lidar_update to the hub, alongside
whether the lidar and nav services are running.

It also reads the hub. The lidar is wanted while robot-battery says something
wants the wheels (the gamepad is in use, or a voice move or a nav trip asked in
the last minute) and the RoboClaw answers robot-motion, which shows the rail
and the wall switch are on. The head moving powers the rail too, but not the
lidar. When the lidar becomes wanted it is activated at once, and a few seconds after
it stops being wanted it is deactivated. Only the edges matter, so the
dashboard's manual on/off holds until the next change.

The A1's motor spins from the moment the driver opens its serial port (on
configure), and only a deactivate stops it. So a driver that starts while the
lidar is not wanted (a redeploy, a reboot, the lidar plugged back in) is turned
on and straight back off, once.

A driver that restarts while the lidar is wanted has to be turned on again. ROS can
keep answering for the old driver for a few seconds, long enough to miss a
quick restart, so the restart is read from systemd: robot-lidar has a new
process id.
"""

import argparse
import os
import subprocess
import threading
import time
from collections import deque

import rclpy
from diagnostic_msgs.msg import DiagnosticArray
from lifecycle_msgs.msg import Transition
from lifecycle_msgs.srv import ChangeState, GetState
from rclpy.executors import ExternalShutdownException
from rclpy.node import Node
from rclpy.qos import qos_profile_sensor_data
from sensor_msgs.msg import LaserScan

from control.safety_gate import scan_sectors
from lib.log import setup_logging
from telemetry.messages import lidar_update
from telemetry.paths import DEFAULT_PUBLISH_SOCKET, DEFAULT_SUBSCRIBE_SOCKET
from telemetry.socket_client import publish_message, subscribe

log = setup_logging("robot-lidar-status")

# The udev rule symlinks the A1 here when it is plugged in.
LIDAR_DEVICE = "/dev/rplidar"

# robot-battery already keeps wanting the wheels for a minute after they were last
# used; this keeps a bouncing board from spinning the lidar up and down with it.
UNWANTED_DEBOUNCE_SECONDS = 3.0


def lidar_is_wanted(snapshot: dict) -> bool:
    """Something wants the wheels, and the motor board answers."""
    sources = snapshot.get("sources") or {}
    if (sources.get("motor_rail") or {}).get("stale") is not False:
        return False
    if (sources.get("robot_motion") or {}).get("stale") is not False:
        return False
    wheels_wanted = (snapshot.get("motor_rail") or {}).get("wheels_wanted") is True
    return wheels_wanted and (snapshot.get("drive_status") or {}).get("roboclaw_ready") is True


class LidarStatusNode(Node):
    def __init__(self, telemetry_socket: str, subscribe_socket: str) -> None:
        super().__init__("robot_lidar_status")
        self.telemetry_socket = telemetry_socket
        self.subscribe_socket = subscribe_socket
        # receive times of the last few scans, for the scan rate
        self.scan_times: deque[float] = deque(maxlen=20)
        self.points: int | None = None
        self.valid_points: int | None = None
        self.last_scan: LaserScan | None = None
        self.diagnostics: list[dict] = []
        self.diagnostics_time: float | None = None
        self.lidar_active = False
        # the driver's lifecycle state ("unconfigured", "inactive", "active"), or None
        self.driver_state: str | None = None
        # written by the hub thread, read by the timer
        self.wanted = False
        # what the timer last acted on; None until the first tick
        self.wanted_seen: bool | None = None
        self.unwanted_since: float | None = None
        self.driver_ready = False
        # robot-lidar's process id; a new one means the driver restarted
        self.driver_pid: str | None = None
        # a just-started driver is being turned on only to be turned off
        self.spinning_down = False
        self.state_client = self.create_client(GetState, "/rplidar_node/get_state")
        self.change_state_client = self.create_client(ChangeState, "/rplidar_node/change_state")
        self.create_subscription(LaserScan, "/scan", self.on_scan, qos_profile_sensor_data)
        self.create_subscription(DiagnosticArray, "/diagnostics", self.on_diagnostics, 10)
        self.create_timer(0.5, self.publish_status)
        # Lets the hub thread have the lidar switched at once, not at the next half second.
        self.wanted_changed = self.create_guard_condition(self.follow_wanted)
        threading.Thread(target=self.watch_hub, daemon=True).start()

    def watch_hub(self) -> None:
        for snapshot in subscribe(self.subscribe_socket):
            wanted = lidar_is_wanted(snapshot)
            if wanted != self.wanted:
                self.wanted = wanted
                self.wanted_changed.trigger()

    def on_scan(self, scan: LaserScan) -> None:
        self.scan_times.append(time.monotonic())
        self.last_scan = scan
        self.points = len(scan.ranges)
        self.valid_points = sum(1 for distance in scan.ranges if scan.range_min <= distance <= scan.range_max)

    def on_diagnostics(self, array: DiagnosticArray) -> None:
        # twist_mux publishes on /diagnostics too; keep only the driver's own.
        lidar_statuses = [status for status in array.status if status.name.startswith("rplidar_node")]
        if not lidar_statuses:
            return
        self.diagnostics = [
            {
                "name": status.name,
                "level": ord(status.level),
                "message": status.message,
                "values": {pair.key: pair.value for pair in status.values},
            }
            for status in lidar_statuses
        ]
        self.diagnostics_time = time.monotonic()

    def on_driver_state(self, future) -> None:
        self.driver_state = future.result().current_state.label
        self.lidar_active = self.driver_state == "active"

    def follow_wanted(self) -> None:
        # a driver still configuring cannot be turned on yet
        if not self.state_client.service_is_ready() or self.driver_state not in ("inactive", "active"):
            self.driver_ready = False
            return
        # A driver that just (re)started comes up inactive, so apply what is wanted once.
        driver_appeared = not self.driver_ready
        self.driver_ready = True
        wanted = self.wanted
        now = time.monotonic()
        if wanted:
            self.unwanted_since = None
            self.spinning_down = False
            if driver_appeared or self.wanted_seen is not True:
                self.set_lidar(True)
        elif driver_appeared:
            log.info("lidar driver started with nothing wanting the wheels: turning it on and off to stop the motor")
            self.spinning_down = True
            self.set_lidar(True)
        elif self.spinning_down and self.lidar_active:
            self.spinning_down = False
            self.set_lidar(False)
        elif self.wanted_seen is True:
            self.unwanted_since = now
        elif self.unwanted_since is not None and now - self.unwanted_since >= UNWANTED_DEBOUNCE_SECONDS:
            self.unwanted_since = None
            self.set_lidar(False)
        self.wanted_seen = wanted

    def set_lidar(self, on: bool) -> None:
        if self.lidar_active == on:
            return
        log.info("turning lidar %s", "on" if on else "off")
        request = ChangeState.Request()
        request.transition.id = Transition.TRANSITION_ACTIVATE if on else Transition.TRANSITION_DEACTIVATE
        self.change_state_client.call_async(request).add_done_callback(self.on_lidar_changed)
        # Taken as done until the driver next says. Left as it was, a wake that lands
        # just after the lidar is turned off would look already done, and be skipped.
        self.lidar_active = on

    def on_lidar_changed(self, future) -> None:
        if not future.result().success:
            log.warning("lidar lifecycle transition refused")

    def publish_status(self) -> None:
        # What we knew was about the old driver; follow_wanted() waits for the new one to answer.
        driver_pid = service_pid("robot-lidar.service")
        if driver_pid is not None and driver_pid != self.driver_pid:
            self.driver_pid = driver_pid
            self.driver_state = None
            self.lidar_active = False
        self.follow_wanted()
        # The answer lands in on_driver_state, in time for the next update.
        if self.state_client.service_is_ready():
            self.state_client.call_async(GetState.Request()).add_done_callback(self.on_driver_state)
        else:
            self.driver_state = None
            self.lidar_active = False
        now = time.monotonic()
        scan = self.last_scan
        scan_hz = None
        if len(self.scan_times) >= 2:
            scan_hz = (len(self.scan_times) - 1) / (self.scan_times[-1] - self.scan_times[0])
        message = lidar_update(
            device_present=os.path.exists(LIDAR_DEVICE),
            service_active=service_active("robot-lidar.service"),
            lidar_active=self.lidar_active,
            nav_active=service_active("robot-nav.service"),
            scan_hz=scan_hz,
            scan_age_seconds=now - self.scan_times[-1] if self.scan_times else None,
            points=self.points,
            valid_points=self.valid_points,
            diagnostics=self.diagnostics,
            diagnostics_age_seconds=now - self.diagnostics_time if self.diagnostics_time is not None else None,
            nearest_meters=scan and scan_sectors(scan.ranges, scan.angle_min, scan.angle_increment, scan.range_min, scan.range_max),
        )
        publish_message(self.telemetry_socket, message)


def service_active(unit: str) -> bool:
    try:
        result = subprocess.run(["systemctl", "is-active", unit], capture_output=True, text=True, timeout=2)
    except (OSError, subprocess.TimeoutExpired) as exc:
        log.warning("systemctl is-active %s failed: %s", unit, exc)
        return False
    return result.stdout.strip() == "active"


def service_pid(unit: str) -> str | None:
    """The unit's main process id ("0" while it is down), or None when systemd did not say."""
    try:
        result = subprocess.run(["systemctl", "show", "--property=MainPID", "--value", unit], capture_output=True, text=True, timeout=2)
    except (OSError, subprocess.TimeoutExpired) as exc:
        log.warning("systemctl show %s failed: %s", unit, exc)
        return None
    return result.stdout.strip()


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Robot lidar status ROS node.")
    parser.add_argument("--telemetry-socket", default=DEFAULT_PUBLISH_SOCKET)
    parser.add_argument("--telemetry-subscribe-socket", default=DEFAULT_SUBSCRIBE_SOCKET)
    return parser


def main() -> None:
    args = build_parser().parse_args()
    rclpy.init()
    node = LidarStatusNode(args.telemetry_socket, args.telemetry_subscribe_socket)
    log.info("lidar status node starting")
    try:
        rclpy.spin(node)
    except (KeyboardInterrupt, ExternalShutdownException):
        pass
    finally:
        node.destroy_node()
        rclpy.try_shutdown()
    log.info("lidar status node stopped")


if __name__ == "__main__":
    main()
