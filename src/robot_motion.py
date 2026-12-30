#!/usr/bin/env python3
"""Motion service: owns RoboClaw, applies range-sensor safety, executes drive commands."""

from __future__ import annotations

import argparse
import os
import signal
import threading
import time
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from config.drive_tuning import (
    DEFAULT_CONFIG_PATH as DRIVE_TUNING_CONFIG_PATH,
    DEFAULT_QPPS,
    DriveTuningConfigError,
    load_drive_tuning,
)
from config.sensors import (
    DEFAULT_CONFIG_PATH,
    SensorsConfig,
    SensorsConfigError,
    load_sensors_config,
)
from control.commands import MotionCommand, WheelSpeedCommand
from control.differential_drive import DifferentialDriveMixer, body_twist_to_wheel_qpps, clamp, wheel_qpps_to_body_twist
from control.motion_intent import MotionIntentBridge, MotionIntentExecutor
from control.odometry import DiffDriveOdometry, Pose
from control.safety_gate import LIDAR_STALE_SECONDS, Clearances, SafetyState, blocking_reason, cancel_blocked_qpps, evaluate_safety
from drivers.motor import MotorDriver, is_recoverable_roboclaw_error
from lib.log import setup_logging
from robot_model import ENCODER_COUNTS_PER_METER, TRACK_WIDTH_METERS
from telemetry.messages import (
    drive_status_message,
    link_loop_message,
    motor_battery_message,
    odometry_message,
    robot_motion_update,
    wheel_message,
)
from telemetry.paths import (
    DEFAULT_MOTION_INTENT_SOCKET,
    DEFAULT_PUBLISH_SOCKET,
    DEFAULT_SUBSCRIBE_SOCKET,
)
from telemetry.socket_client import publish_message, subscribe


log = setup_logging("robot-motion")

# Idle telemetry reads that fail in a row before we treat the board as gone
# (the wall switch was turned off) and go back to waiting for it.
IDLE_READ_FAILURES_BEFORE_RECONNECT = 5
# The motor board needs a moment to boot once the rail is on. A try that fails
# within this long is tried again at once, and is not yet called a silent board.
BOARD_BOOT_SECONDS = 3.0

DRIVE_COMMAND_STALE_SECONDS = 0.5
# /nav_lock stays up this long after an intent ends or a stop lands, so Nav2
# does not pick the wheels back up the instant the robot says "stop".
NAV_LOCK_HOLD_SECONDS = 2.0

# Encoder-distance move physics. Distance completion is derived from these
# physical facts rather than a single opaque counts-per-meter constant: goBILDA
# ENCODER_COUNTS_PER_METER and the wheel/track constants live in robot_model.py
# (the single source of truth that feeds the future URDF and odometry).
ENCODER_COUNT_BITS = 32
# A move commanding motion must keep gaining encoder travel; if it stalls this
# long the no-progress watchdog stops and fails it.
ENCODER_MOVE_NO_PROGRESS_TIMEOUT_SECONDS = 1.0


@dataclass
class EncoderMove:
    """Live state for an in-flight encoder-distance move."""

    target_counts: float
    left_start: int
    right_start: int
    last_travel: float
    last_progress_at: float


@dataclass(frozen=True)
class DriveCommand:
    """One tick's wheel target plus the normalized wheels the dashboard shows."""

    left_qpps: int
    right_qpps: int
    wheels: dict[str, Any]


@dataclass(frozen=True)
class MotionConfig:
    port: str = "/dev/serial0"
    address: int = 0x80
    baud: int = 38400
    qpps: int = DEFAULT_QPPS
    qpps_slew_limit: float = 5000.0
    speed_scale: float = 0.25
    turbo_scale: float = 0.75
    loop_interval: float = 0.05
    retry_interval: float = 1.0
    intent_wait_timeout: float = 8.0
    telemetry_interval: float = 0.2
    idle_release_delay: float = 0.25
    roboclaw_timeout: float = 0.5
    sensors_config_path: str = DEFAULT_CONFIG_PATH
    telemetry_socket: str = DEFAULT_PUBLISH_SOCKET
    telemetry_subscribe_socket: str = DEFAULT_SUBSCRIBE_SOCKET
    motion_intent_socket: str = DEFAULT_MOTION_INTENT_SOCKET


class MotionRunner:
    def __init__(
        self,
        config: MotionConfig,
        motor_factory: Callable[[], Any] | None = None,
        sleep: Callable[[float], None] = time.sleep,
        clock: Callable[[], float] = time.monotonic,
        telemetry_publisher: Callable[[str, dict[str, Any]], bool] = publish_message,
        intent_bridge_factory: Callable[[], MotionIntentBridge] | None = None,
    ):
        self.config = config
        self.motor_factory = motor_factory or self._motor_factory
        self.sleep = sleep
        self.clock = clock
        self.telemetry_publisher = telemetry_publisher
        self.intent_bridge_factory = intent_bridge_factory or self._intent_bridge_factory

        self.sensors_config = SensorsConfig()
        self._sensors_config_mtime: float | None = None
        self._sensor_readings: list[dict[str, Any]] = []
        self._sensors_live = False
        self._imu_yaw: float | None = None
        self._imu_yaw_time: float | None = None
        # /scan reduced by motion_node.py; the lidar idles with the rail, so age matters.
        self._lidar_clearances: Clearances | None = None
        self._lidar_clearances_time: float | None = None
        # From the hub: the lidar is on its USB port, so its scans are worth waiting for.
        self._lidar_plugged_in = False
        # A voice move forward or back waits for scans until this time, then fails.
        self._lidar_wait_until: float | None = None
        # /barrier_clearance from the nav bridge; it only arrives while the map pose is known.
        self._barrier_clearances: Clearances | None = None
        self._barrier_clearances_time: float | None = None
        self._sensors_lock = threading.Lock()
        # robot-battery's motor rail flag from the hub. While it is on we keep the
        # RoboClaw open so the first stick move drives, and so the lidar (which
        # waits for roboclaw_ready) only spins when the board really has power.
        self._rail_on = False
        # The motor loop let the board go because the rail went off. The wheels were
        # already released, and each further word to a board without power is two
        # seconds of waiting, so it is closed without one.
        self._rail_went_off = False

        self._drive_lock = threading.Lock()
        # /cmd_vel, fed by motion_node.py; DRIVE_COMMAND_STALE_SECONDS is the deadman.
        self._latest_twist: MotionCommand | None = None
        self._latest_twist_at: float | None = None

        self.intent_executor = MotionIntentExecutor()
        self.intent_bridge: MotionIntentBridge | None = None
        self.pending_intent_complete: Callable[[dict[str, Any]], None] | None = None
        self._intent_wait_started_at: float | None = None
        self._intent_snap_stop = False
        self.encoder_move: EncoderMove | None = None
        self.nav_lock_until = 0.0

        # Mixes intent motion commands into wheel speeds using the same loaded
        # tuning as gamepad teleop, so voice/agent moves match teleop speeds.
        self.mixer = DifferentialDriveMixer(
            qpps=config.qpps,
            speed_scale=config.speed_scale,
            turbo_scale=config.turbo_scale,
        )
        self.stop_requested = False
        self.drive_state = "stopped"
        self.stop_reason: str | None = None

        self.last_target = WheelSpeedCommand(0, 0)
        self.last_target_at: float | None = None
        self.target_active = False
        self.read_results: deque[bool] = deque(maxlen=50)
        self.consecutive_read_failures = 0
        self.last_good_read_at: float | None = None
        self.loop_samples: deque[float] = deque(maxlen=25)
        self.consecutive_motor_command_failures = 0
        self.last_motor_command_ack_at: float | None = None
        self.last_motor_command_ok: bool | None = None
        self.telemetry_publish_failures = 0
        self.last_telemetry_publish_ok: bool | None = None
        self._last_safety = SafetyState(blocked=False)
        # the reason last applied to the commanded direction; logged when it changes
        self._last_blocked_by: str | None = None
        # the last time safety held the wheels back: why, and when it last did
        self._last_block: tuple[str, float] | None = None
        self._telemetry_read_slot = 0
        self._last_left_actual: int | None = None
        self._last_right_actual: int | None = None
        self._last_left_current: float | None = None
        self._last_right_current: float | None = None
        self._last_pack_voltage: float | None = None
        # Cumulative wrap-corrected wheel travel for dashboard dead reckoning.
        self._left_distance_m = 0.0
        self._right_distance_m = 0.0
        self._last_left_position: int | None = None
        self._last_right_position: int | None = None
        self._odometry_available = False
        self._last_position_at: float | None = None
        # Dead-reckoned pose (x, y, theta) from the same per-tick wheel deltas.
        self._odometry = DiffDriveOdometry(TRACK_WIDTH_METERS)
        self._odometry_twist = MotionCommand(0.0, 0.0)

    def request_stop(self, *_args) -> None:
        self.stop_requested = True

    def run_forever(self) -> None:
        telemetry_thread = threading.Thread(target=self._telemetry_subscribe_loop, daemon=True)
        telemetry_thread.start()
        self._start_intent_bridge()

        try:
            while not self.stop_requested:
                motor = self._wait_for_roboclaw()
                if self.stop_requested:
                    break
                intent_failure = None
                try:
                    intent_failure = self._run_motor_loop(motor)
                except Exception as exc:
                    if not is_recoverable_roboclaw_error(exc):
                        raise
                    intent_failure = "roboclaw_connection_lost"
                    log.warning("RoboClaw connection lost; reconnecting: %s", exc)
                finally:
                    if self._rail_went_off:
                        motor.close()
                    else:
                        motor.cleanup()
                # Leaving the motor loop invalidates a mid-flight intent's encoder
                # baseline and yaw accumulation. Fail it with the actual cause
                # instead of replaying it from scratch after reconnecting.
                if intent_failure is not None and not self.stop_requested and self.intent_executor.is_active():
                    self.intent_executor.cancel()
                    self._fail_pending_intent(intent_failure)
        finally:
            self._stop_intent_bridge()

    def on_twist_command(self, command: MotionCommand) -> None:
        with self._drive_lock:
            self._latest_twist = command
            self._latest_twist_at = self.clock()

    def _get_twist_command(self) -> MotionCommand | None:
        with self._drive_lock:
            command = self._latest_twist
            seen_at = self._latest_twist_at
        if command is None or seen_at is None:
            return None
        if self.clock() - seen_at > DRIVE_COMMAND_STALE_SECONDS:
            return None
        return command

    def _twist_drive_command(self) -> DriveCommand | None:
        twist = self._get_twist_command()
        if twist is None:
            return None
        target = body_twist_to_wheel_qpps(twist.linear_x, twist.angular_z)
        return DriveCommand(
            left_qpps=target.left_qpps,
            right_qpps=target.right_qpps,
            wheels={
                "left_command": clamp(target.left_qpps / self.config.qpps, -1.0, 1.0),
                "right_command": clamp(target.right_qpps / self.config.qpps, -1.0, 1.0),
            },
        )

    def odometry_state(self) -> tuple[Pose, MotionCommand]:
        """Latest dead-reckoned pose and body twist, for the ROS /odom publisher."""
        return self._odometry.pose, self._odometry_twist

    def on_scan_clearances(self, clearances: Clearances) -> None:
        """Called by motion_node.py with each /scan reduced to forward and rear room."""
        with self._sensors_lock:
            self._lidar_clearances = clearances
            self._lidar_clearances_time = self.clock()

    def on_barrier_clearances(self, clearances: Clearances) -> None:
        """Called by motion_node.py with the nav bridge's room to the nearest barrier."""
        with self._sensors_lock:
            self._barrier_clearances = clearances
            self._barrier_clearances_time = self.clock()

    def _telemetry_subscribe_loop(self) -> None:
        for snapshot in subscribe(self.config.telemetry_subscribe_socket, reconnect_interval=1.0):
            if self.stop_requested:
                return
            self._reload_sensors_config_if_changed()
            sensors = snapshot.get("sensors")
            sources = snapshot.get("sources") or {}
            sensors_source = sources.get("sensors") or {}
            sensors_live = sensors_source.get("stale") is False
            readings = list(sensors.get("readings", [])) if isinstance(sensors, dict) else []
            imu = sensors.get("imu") if isinstance(sensors, dict) else None
            yaw = imu.get("yaw_degrees") if isinstance(imu, dict) and imu.get("ok") else None
            yaw_time = sensors.get("time") if yaw is not None else None
            rail_source = sources.get("motor_rail") or {}
            motor_rail = snapshot.get("motor_rail") or {}
            # "recovering" is the battery service powering the rail to re-read the pack:
            # the board must stay open and read so a fresh (or swapped) battery is seen.
            self._rail_on = rail_source.get("stale") is False and motor_rail.get("state") in ("on", "warning", "recovering")
            lidar_source = sources.get("lidar") or {}
            lidar = snapshot.get("lidar") or {}
            self._lidar_plugged_in = lidar_source.get("stale") is False and lidar.get("device_present") is True
            with self._sensors_lock:
                self._sensor_readings = readings
                self._sensors_live = sensors_live
                self._imu_yaw = yaw
                self._imu_yaw_time = yaw_time

    def _reload_sensors_config_if_changed(self) -> None:
        try:
            mtime = os.path.getmtime(self.config.sensors_config_path)
        except OSError:
            mtime = None
        if mtime == self._sensors_config_mtime:
            return
        self._sensors_config_mtime = mtime
        if mtime is None:
            self.sensors_config = SensorsConfig()
            return
        try:
            self.sensors_config = load_sensors_config(self.config.sensors_config_path)
            log.info(
                "sensors config loaded: safety_enabled=%s cliff_above=%s forward_below=%s",
                self.sensors_config.safety.enabled,
                self.sensors_config.safety.cliff_trip_above_mm,
                self.sensors_config.safety.forward_stop_below_mm,
            )
        except SensorsConfigError as exc:
            log.warning("sensors config invalid, keeping last good config: %s", exc)

    def _start_intent_bridge(self) -> None:
        try:
            bridge = self.intent_bridge_factory()
            bridge.start()
        except OSError as exc:
            log.error("motion intent bridge unavailable (%s): %s", self.config.motion_intent_socket, exc)
            return
        self.intent_bridge = bridge
        log.info("motion intent socket at %s", self.config.motion_intent_socket)

    def _stop_intent_bridge(self) -> None:
        self._fail_pending_intent("shutdown")
        if self.intent_bridge is not None:
            self.intent_bridge.stop()
            self.intent_bridge = None

    def _intent_bridge_factory(self) -> MotionIntentBridge:
        return MotionIntentBridge(self.config.motion_intent_socket, clock=self.clock)

    def _wait_for_roboclaw(self) -> Any:
        # Keep the last stop reason visible while reconnecting. This is the first
        # state that gets published after the motor loop exits.
        self._set_drive_state("waiting_for_roboclaw", self.stop_reason)
        next_telemetry = self.clock()
        rail_on_since = None
        while not self.stop_requested:
            now = self.clock()
            self._service_stop_requests()
            self._service_cancel_requests()
            self._service_intent_requests(now)
            self._fail_intent_if_roboclaw_wait_timed_out(now)
            drive = self._twist_drive_command()
            if now >= next_telemetry:
                self._publish_waiting_telemetry(drive, roboclaw_ready=False)
                next_telemetry = now + self.config.telemetry_interval
            if not self._rail_on:
                # The board has no power, and a try at it blocks for two seconds.
                # Poll at loop rate instead: a request for the rail keeps being
                # published, and the board is tried the moment the rail is on.
                self._set_drive_state("waiting_for_roboclaw", self.stop_reason)
                rail_on_since = None
                self.sleep(self.config.loop_interval)
                continue
            if rail_on_since is None:
                rail_on_since = now
            try:
                motor = self.motor_factory()
            except Exception as exc:
                problem = str(exc)
            else:
                if self._set_wheel_speeds(motor, 0, 0):
                    log.info("RoboClaw ready after %.2f s of trying", self.clock() - rail_on_since)
                    self.intent_executor.reset_active_start(self.clock())
                    self._intent_wait_started_at = None
                    return motor
                motor.cleanup()
                problem = "zero-speed command was not acknowledged"
            if self.clock() - rail_on_since < BOARD_BOOT_SECONDS:
                self.sleep(self.config.loop_interval)
                continue
            # The rail has been on a while and the board still does not answer:
            # the wall switch is off. Say so once.
            if self.drive_state != "roboclaw_silent":
                log.warning("motor board not answering (wall switch off?): %s", problem)
                self._set_drive_state("roboclaw_silent", self.stop_reason)
            self.sleep(self.config.retry_interval)
        return None

    def _run_motor_loop(self, motor: Any) -> str | None:
        self.encoder_move = None
        stop_reason = None
        intent_failure = None
        closed_loop_active = False
        idle_started_at = self.clock()
        idle_released = False
        motor_max_qpps = self._read_motor_max_qpps(motor)
        next_telemetry = self.clock() + self.config.telemetry_interval
        self._reset_slew()
        self._last_pack_voltage = None
        self._telemetry_read_slot = 1
        # A reconnect may hand back a RoboClaw that rebooted and reset its
        # encoder counters, so re-baseline odometry against the fresh counts.
        self._invalidate_odometry_baseline()
        self._rail_went_off = False
        self._set_drive_state("driving")

        while not self.stop_requested:
            cycle_started = self.clock()
            now = cycle_started
            self.loop_samples.append(now)
            stop_serviced = self._service_stop_requests()
            self._service_cancel_requests()
            self._service_intent_requests(now)
            # Encoders every tick so /odom and TF track the robot at loop rate;
            # slam_toolbox interpolates the pose from TF for every lidar scan.
            self._accumulate_odometry(motor)

            drive = self._twist_drive_command()
            if drive is None:
                intent_command = self._tick_intent(now, gamepad_active=False)
                if intent_command is None:
                    # No motion source this tick. Ease ordinary residual wheel speed
                    # down before idling; explicit stops and turn target crossings
                    # set no_slew so the wheels halt immediately.
                    ramped = self._apply_slew(
                        0,
                        0,
                        now,
                        no_slew=stop_serviced or self._intent_snap_stop,
                    )
                    self._intent_snap_stop = False
                    if ramped.left_qpps != 0 or ramped.right_qpps != 0:
                        if not self._set_wheel_speeds(motor, ramped.left_qpps, ramped.right_qpps, now=now):
                            stop_reason = "RoboClaw speed command was not acknowledged"
                            intent_failure = "roboclaw_connection_lost"
                            log.error("%s", stop_reason)
                            break
                        closed_loop_active = True
                        idle_released = False
                        self._sleep_until_next_tick(cycle_started)
                        continue
                    if closed_loop_active:
                        if not self._set_wheel_speeds(motor, 0, 0, now=now):
                            stop_reason = "RoboClaw zero-speed command was not acknowledged"
                            intent_failure = "roboclaw_connection_lost"
                            log.error("%s", stop_reason)
                            break
                        closed_loop_active = False
                        idle_started_at = now
                        idle_released = False
                    elif not idle_released and now - idle_started_at >= self.config.idle_release_delay:
                        self._release_idle(motor)
                        idle_released = True
                    elif idle_released and not self._rail_on:
                        # the rail is off and nothing asks for the wheels: let the board go
                        # (the waiting loop reports roboclaw_ready False straight away)
                        self._rail_went_off = True
                        break
                    elif idle_released and now >= next_telemetry:
                        # Idle with the rail on: keep the board open so the first stick
                        # move drives, and keep reading it so the voltage stays watched
                        # and a board that lost power (wall switch) shows up.
                        self._publish_telemetry({}, WheelSpeedCommand(0, 0), motor, motor_max_qpps, self._last_safety.blocked, self._last_safety.reason)
                        next_telemetry = now + self.config.telemetry_interval
                        if self.consecutive_read_failures >= IDLE_READ_FAILURES_BEFORE_RECONNECT:
                            stop_reason = "RoboClaw stopped answering while idle"
                            intent_failure = "roboclaw_connection_lost"
                            log.warning("%s", stop_reason)
                            break
                    self._sleep_until_next_tick(cycle_started)
                    continue

                drive = self._intent_only_drive_command()
            else:
                gamepad_active = self._gamepad_active_from_wheels(drive.wheels)
                intent_command = self._tick_intent(now, gamepad_active)

            wheels, left_qpps, right_qpps = self._target_from_drive_or_intent(drive, intent_command)

            with self._sensors_lock:
                readings = list(self._sensor_readings)
                sensors_live = self._sensors_live
                clearances = self._lidar_clearances
                clearances_age = now - self._lidar_clearances_time if clearances is not None else None
                barriers = self._barrier_clearances
                barriers_age = now - self._barrier_clearances_time if barriers is not None else None
            safety = evaluate_safety(
                readings,
                self.sensors_config,
                sensors_live=sensors_live,
                clearances=clearances,
                clearances_age=clearances_age,
                barriers=barriers,
                barriers_age=barriers_age,
            )
            # the reason that applies to the direction being commanded, if any
            blocked_by = blocking_reason(left_qpps, right_qpps, safety)
            left_qpps, right_qpps = cancel_blocked_qpps(left_qpps, right_qpps, safety)
            self._last_safety = safety
            if blocked_by != self._last_blocked_by:
                log.info("safety block %s", f"on: {blocked_by}" if blocked_by else f"off: was {self._last_blocked_by}")
                self._last_blocked_by = blocked_by
            if blocked_by is not None:
                self._last_block = (blocked_by, now)

            move_stop = None
            if self.intent_executor.active_move_distance_meters() is not None:
                move_stop = self._encoder_move_should_stop(now, blocked_by)
                if move_stop is not None:
                    left_qpps, right_qpps = 0, 0

            if blocked_by is not None and self.intent_executor.active_tool() == "drive":
                # safety ends a drive: the steps still to come were planned from where this one should have led
                self.intent_executor.cancel()
                self._fail_pending_intent("safety_blocked", {"blocked_by": blocked_by})
                left_qpps, right_qpps = 0, 0

            # Shape acceleration centrally so both gamepad and intent motion ease in
            # and out. A safety-blocked command and a faulted encoder move
            # (lost feedback or a stall) must stop now, not coast, so they bypass the
            # ramp; an explicit stop does the same via stop_serviced. A completed move
            # ramps down normally.
            encoder_fault = move_stop in ("encoder_read_failed", "encoder_no_progress")
            no_slew = (
                stop_serviced
                or self._intent_snap_stop
                or encoder_fault
                or blocked_by is not None
            )
            self._intent_snap_stop = False
            ramped = self._apply_slew(left_qpps, right_qpps, now, no_slew=no_slew)
            left_qpps, right_qpps = ramped.left_qpps, ramped.right_qpps

            target = WheelSpeedCommand(left_qpps=left_qpps, right_qpps=right_qpps)
            target_is_zero = target.left_qpps == 0 and target.right_qpps == 0

            if target_is_zero:
                if closed_loop_active:
                    if not self._set_wheel_speeds(motor, 0, 0, now=now):
                        stop_reason = "RoboClaw zero-speed command was not acknowledged"
                        intent_failure = "roboclaw_connection_lost"
                        log.error("%s", stop_reason)
                        break
                    closed_loop_active = False
                    idle_started_at = now
                    idle_released = False
                elif not idle_released and now - idle_started_at >= self.config.idle_release_delay:
                    self._release_idle(motor)
                    idle_released = True
            else:
                if not self._set_wheel_speeds(motor, target.left_qpps, target.right_qpps, now=now):
                    stop_reason = "RoboClaw speed command was not acknowledged"
                    intent_failure = "roboclaw_connection_lost"
                    log.error("%s", stop_reason)
                    break
                closed_loop_active = True
                idle_released = False

            if now >= next_telemetry:
                self._publish_telemetry(
                    wheels,
                    target,
                    motor,
                    motor_max_qpps,
                    safety_blocked=safety.blocked,
                    safety_reason=safety.reason,
                )
                next_telemetry = now + self.config.telemetry_interval

            self._sleep_until_next_tick(cycle_started)

        if not self._rail_went_off:
            self._set_wheel_speeds(motor, 0, 0, record=False)
        self._reset_slew()
        self._odometry_twist = MotionCommand(0.0, 0.0)
        self._set_drive_state("stopped", stop_reason)
        return intent_failure

    def _gamepad_active_from_wheels(self, wheels: dict[str, Any]) -> bool:
        left = wheels.get("left_command", 0.0) or 0.0
        right = wheels.get("right_command", 0.0) or 0.0
        return left != 0.0 or right != 0.0

    def _intent_only_drive_command(self) -> DriveCommand:
        return DriveCommand(left_qpps=0, right_qpps=0, wheels={"left_command": 0.0, "right_command": 0.0})

    def _target_from_drive_or_intent(
        self,
        drive: DriveCommand,
        intent_command: MotionCommand | None,
    ) -> tuple[dict[str, Any], int, int]:
        if intent_command is None:
            return drive.wheels, drive.left_qpps, drive.right_qpps
        if self.intent_executor.active_tool() == "drive":   # in meters and radians a second, as Nav2's twists are
            target = body_twist_to_wheel_qpps(intent_command.linear_x, intent_command.angular_z)
            wheels = {
                "left_command": clamp(target.left_qpps / self.config.qpps, -1.0, 1.0),
                "right_command": clamp(target.right_qpps / self.config.qpps, -1.0, 1.0),
            }
            return wheels, target.left_qpps, target.right_qpps

        mixed_wheels = self.mixer.mix(intent_command)
        intent_target = self.mixer.to_wheel_speeds(intent_command, turbo=False)
        return (
            {"left_command": mixed_wheels.left, "right_command": mixed_wheels.right},
            intent_target.left_qpps,
            intent_target.right_qpps,
        )

    def _publish_waiting_telemetry(self, drive: DriveCommand | None = None, roboclaw_ready: bool = False) -> None:
        wheels = {"read_ok": False}
        if drive is not None:
            wheels.update(drive.wheels)

        message = robot_motion_update(
            wheels=wheels,
            motor_battery=motor_battery_message(None),
            link_loop=link_loop_message(
                read_success_rate=None,
                consecutive_read_failures=0,
                last_good_read_age_seconds=None,
                telemetry_latency_ms=None,
                command_loop_hz=None,
            ),
            drive_status=self._drive_status_payload(roboclaw_ready=roboclaw_ready),
        )
        self._publish_message(message)

    def _publish_telemetry(
        self,
        wheels: dict[str, Any],
        target: WheelSpeedCommand,
        motor: Any,
        motor_max_qpps: tuple[int | None, int | None],
        safety_blocked: bool,
        safety_reason: str | None,
    ) -> None:
        now = self.clock()
        read_ok = self._read_next_telemetry_value(motor)

        self._record_read_result(read_ok, now)
        link_loop = link_loop_message(
            read_success_rate=self._read_success_rate(),
            consecutive_read_failures=self.consecutive_read_failures,
            last_good_read_age_seconds=now - self.last_good_read_at if self.last_good_read_at is not None else None,
            telemetry_latency_ms=None,
            command_loop_hz=self._command_loop_hz(),
        )
        drive_status = self._drive_status_payload(roboclaw_ready=True)
        drive_status["safety_blocked"] = safety_blocked
        drive_status["safety_reason"] = safety_reason

        message = robot_motion_update(
            wheels=wheel_message(
                left_command=wheels.get("left_command", 0.0),
                right_command=wheels.get("right_command", 0.0),
                left_target_qpps=target.left_qpps,
                right_target_qpps=target.right_qpps,
                left_actual_qpps=self._last_left_actual,
                right_actual_qpps=self._last_right_actual,
                left_max_qpps=motor_max_qpps[0],
                right_max_qpps=motor_max_qpps[1],
                left_current_amps=self._last_left_current,
                right_current_amps=self._last_right_current,
                read_ok=read_ok,
            ),
            motor_battery=motor_battery_message(self._last_pack_voltage),
            link_loop=link_loop,
            drive_status=drive_status,
            odometry=self._odometry_payload(),
        )
        self._publish_message(message)

    def _read_next_telemetry_value(self, motor: Any) -> bool:
        try:
            if self._telemetry_read_slot == 0:
                self._last_left_actual, self._last_right_actual = motor.read_wheel_speeds()
                return self._last_left_actual is not None and self._last_right_actual is not None
            if self._telemetry_read_slot == 1:
                self._last_pack_voltage = motor.get_battery_voltage()
                return self._last_pack_voltage is not None
            currents = motor.get_currents()
            if currents is None:
                return False
            self._last_left_current, self._last_right_current = currents
            return True
        except Exception as exc:
            log.warning("telemetry read failed: %s", exc)
            return False
        finally:
            self._telemetry_read_slot = (self._telemetry_read_slot + 1) % 3

    def _invalidate_odometry_baseline(self) -> None:
        # Forget where the encoders were and stop publishing odometry until a
        # fresh read re-baselines. Cumulative distance is kept so the published
        # total stays continuous. Used both when a read fails and when a new
        # RoboClaw connection starts (a reboot may have reset its counters).
        self._last_left_position = None
        self._last_right_position = None
        self._last_position_at = None
        self._odometry_available = False
        self._odometry_twist = MotionCommand(0.0, 0.0)

    def _accumulate_odometry(self, motor: Any) -> bool:
        left, right = motor.read_wheel_positions()
        now = self.clock()
        if left is None or right is None:
            # Otherwise the next good read would fold all the travel during the
            # gap into a single delta, and the dashboard would dead-reckon that
            # lump onto one yaw as a fake jump.
            self._invalidate_odometry_baseline()
            return False
        # The first good read only sets the baseline; later reads add the
        # wrap-corrected delta so the published distance stays continuous.
        if self._last_left_position is not None:
            left_delta_m = _encoder_delta(left, self._last_left_position) / ENCODER_COUNTS_PER_METER
            right_delta_m = _encoder_delta(right, self._last_right_position) / ENCODER_COUNTS_PER_METER
            self._left_distance_m += left_delta_m
            self._right_distance_m += right_delta_m
            self._odometry.update(left_delta_m, right_delta_m)
            elapsed = now - self._last_position_at
            if elapsed > 0:
                self._odometry_twist = wheel_qpps_to_body_twist(
                    left_delta_m * ENCODER_COUNTS_PER_METER / elapsed,
                    right_delta_m * ENCODER_COUNTS_PER_METER / elapsed,
                )
        self._last_left_position = left
        self._last_right_position = right
        self._last_position_at = now
        self._odometry_available = True
        return True

    def _odometry_payload(self) -> dict[str, Any] | None:
        if not self._odometry_available:
            return None
        pose = self._odometry.pose
        return odometry_message(
            left_distance_m=round(self._left_distance_m, 4),
            right_distance_m=round(self._right_distance_m, 4),
            x=round(pose.x, 4),
            y=round(pose.y, 4),
            theta=round(pose.theta, 5),
        )

    def _drive_status_payload(self, roboclaw_ready: bool | None = None) -> dict[str, Any]:
        return drive_status_message(
            state=self.drive_state,
            stop_reason=self.stop_reason,
            controller_reader_alive=None,
            motor_command_ok=self.last_motor_command_ok,
            consecutive_motor_command_failures=self.consecutive_motor_command_failures,
            last_motor_command_ack_age_seconds=self._last_motor_command_ack_age(self.clock()),
            telemetry_publish_failures=self.telemetry_publish_failures,
            last_telemetry_publish_ok=self.last_telemetry_publish_ok,
            safety_blocked=self._last_safety.blocked,
            safety_reason=self._last_safety.reason,
            safety_reverse_blocked=self._last_safety.reverse_blocked,
            safety_reverse_reason=self._last_safety.reverse_reason,
            motion_power_requested=self._motion_power_requested(),
            roboclaw_ready=roboclaw_ready,
            clearances_mm=self._clearances_mm(),
            last_block=self._last_block and {"reason": self._last_block[0], "age_seconds": round(self.clock() - self._last_block[1], 1)},
        )

    def _clearances_mm(self) -> dict[str, int]:
        with self._sensors_lock:
            lidar = self._lidar_clearances or Clearances(None, None)
            barriers = self._barrier_clearances or Clearances(None, None)
        meters = {
            "lidar_forward": lidar.forward_m, "lidar_rear": lidar.rear_m,
            "barrier_ahead": barriers.forward_m, "barrier_behind": barriers.rear_m,
        }
        return {side: round(clearance * 1000) for side, clearance in meters.items() if clearance is not None}

    def _motion_power_requested(self) -> bool:
        # robot-battery switches the RoboClaw rail on for this flag (or a
        # gamepad in use). A moving /cmd_vel stream has no gamepad, so it
        # asks here; the rail holds a minute after the stream goes quiet.
        if self.intent_executor.is_active() or self.pending_intent_complete is not None:
            return True
        twist = self._get_twist_command()
        return twist is not None and (twist.linear_x != 0.0 or twist.angular_z != 0.0)

    def _fail_intent_if_roboclaw_wait_timed_out(self, now: float) -> None:
        if not self._motion_power_requested():
            self._intent_wait_started_at = None
            return
        if self._intent_wait_started_at is None:
            self._intent_wait_started_at = now
            return
        if now - self._intent_wait_started_at < self.config.intent_wait_timeout:
            return
        log.warning("RoboClaw unavailable after %.1fs; failing motion intent", self.config.intent_wait_timeout)
        self._fail_pending_intent("roboclaw_unavailable")
        self.intent_executor.cancel()
        self._intent_wait_started_at = None

    def _service_intent_requests(self, now: float) -> None:
        if self.intent_bridge is None or self.pending_intent_complete is not None:
            return
        pending = self.intent_bridge.take_pending()
        if pending is None:
            return
        request, complete = pending
        error = self.intent_executor.start(
            request["tool"],
            now,
            direction=request.get("direction"),
            duration_seconds=request.get("duration_seconds"),
            distance_meters=request.get("distance_meters"),
            relative_degrees=request.get("relative_degrees"),
            degrees=request.get("degrees"),
            kind=request.get("kind"),
            steps=request.get("steps"),
        )
        if error is not None:
            complete({"ok": False, "error": error})
            return
        tool = request["tool"]
        log.info("intent %s started: %s", tool, {key: value for key, value in request.items() if key != "tool" and value is not None})
        self._lidar_wait_until = now + self.config.intent_wait_timeout if self.intent_executor.goes_straight() else None

        def complete_and_log(payload: dict[str, Any]) -> None:
            log.info("intent %s %s after %.1fs: %s", tool, "completed" if payload.get("ok") else "failed", self.clock() - now, payload)
            complete(payload)

        self.pending_intent_complete = complete_and_log

    def _service_stop_requests(self) -> bool:
        # A stop arrives out-of-band: it must cancel an intent that is mid-drive, so
        # it runs every loop, even while pending_intent_complete is set. Returns True
        # when a stop fired this tick so the loop can halt the wheels without slewing.
        if self.intent_bridge is None or not self.intent_bridge.take_stop():
            return False
        self.intent_executor.cancel()
        self._fail_pending_intent("stopped")
        self.intent_bridge.discard_pending()
        self._hold_nav_lock()
        return True

    def _service_cancel_requests(self) -> None:
        # A cancel ends the running move so the voice can start the next one. Unlike
        # a stop it refuses nothing later. The bridge drops a waiting move itself.
        if self.intent_bridge is None:
            return
        cancels = self.intent_bridge.take_cancels()
        if not cancels:
            return
        self.intent_executor.cancel()
        self._fail_pending_intent("cancelled")
        for cancelled in cancels:
            cancelled.set()

    def nav_lock_active(self) -> bool:
        """True while a voice/agent intent owns the wheels, and for a moment
        after. motion_node.py publishes this as /nav_lock for twist_mux, which
        then drops Nav2's /cmd_vel_nav; the nav bridge cancels its goal."""
        if self.intent_executor.is_active() or self.pending_intent_complete is not None:
            return True
        return self.clock() < self.nav_lock_until

    def _hold_nav_lock(self) -> None:
        self.nav_lock_until = self.clock() + NAV_LOCK_HOLD_SECONDS

    def _move_is_waiting_for_lidar(self, now: float) -> bool:
        """A voice move or drive that goes forward or back holds still until the lidar's scans arrive.

        The lidar sleeps while nothing wants the wheels, and the move asking for
        them is what wakes it. Turns never wait: the safety gate does not block
        them. Nothing waits for a lidar that is unplugged. Scans lost once the
        move is under way are the safety gate's business, as before.
        """
        if self._lidar_wait_until is None:
            return False
        with self._sensors_lock:
            scan_time = self._lidar_clearances_time
        if not self._lidar_plugged_in or (scan_time is not None and now - scan_time <= LIDAR_STALE_SECONDS):
            self._lidar_wait_until = None
            return False
        if now >= self._lidar_wait_until:
            log.warning("no lidar scans %.1fs after a move was asked for; failing it", self.config.intent_wait_timeout)
            self._lidar_wait_until = None
            self.intent_executor.cancel()
            self._fail_pending_intent("lidar_unavailable")
            return True
        # the move's own clock starts when it does
        self.intent_executor.reset_active_start(now)
        return True

    def _tick_intent(self, now: float, gamepad_active: bool) -> MotionCommand | None:
        if not self.intent_executor.is_active() or self._move_is_waiting_for_lidar(now):
            return None
        with self._sensors_lock:
            yaw = self._imu_yaw if self._sensors_live else None
            yaw_time = self._imu_yaw_time if self._sensors_live else None
        tick = self.intent_executor.tick(
            now,
            gamepad_active,
            yaw_degrees=yaw,
            yaw_sample_time=yaw_time,
        )
        self._intent_snap_stop = tick.snap_stop
        if tick.finished and self.pending_intent_complete is not None:
            complete = self.pending_intent_complete
            self.pending_intent_complete = None
            self.encoder_move = None
            self._hold_nav_lock()
            if tick.result == "completed":
                payload = {"ok": True, "result": "completed"}
            else:
                payload = {"ok": False, "error": tick.result or "unknown"}
            if tick.details:
                payload.update(tick.details)
            complete(payload)
        return tick.command

    def _encoder_move_traveled_m(self, travel_counts: float | None = None) -> float:
        distance = self.intent_executor.active_move_distance_meters()
        if distance is None:
            return 0.0
        if travel_counts is None:
            counts = self.encoder_move.last_travel if self.encoder_move is not None else 0.0
        else:
            counts = travel_counts
        sign = 1.0 if distance >= 0 else -1.0
        return sign * counts / ENCODER_COUNTS_PER_METER

    def _encoder_move_should_stop(self, now: float, blocked_by: str | None) -> str | None:
        """Drive completion/failure for the active encoder-distance move.

        Returns the stop reason when the move has ended this loop (so the caller
        commands zero speed), or None to keep going. Uses this tick's encoder
        positions from _accumulate_odometry (None when that read failed),
        snapshots the start on the first loop, completes at the target travel,
        and fails on read error, a safety block of the move's direction
        (blocked_by is its reason), or a no-progress stall.
        """
        distance = self.intent_executor.active_move_distance_meters()
        left_now, right_now = self._last_left_position, self._last_right_position

        # A move that safety blocks is no longer making progress.
        if blocked_by is not None:
            travel_counts = None
            if self.encoder_move is not None:
                if left_now is not None and right_now is not None:
                    travel_counts = (
                        abs(_encoder_delta(left_now, self.encoder_move.left_start))
                        + abs(_encoder_delta(right_now, self.encoder_move.right_start))
                    ) / 2
            details = {"traveled_m": self._encoder_move_traveled_m(travel_counts), "blocked_by": blocked_by}
            self._end_encoder_move("safety_blocked", details)
            return "safety_blocked"

        if self.encoder_move is None:
            if left_now is None or right_now is None:
                self._end_encoder_move("encoder_read_failed")
                return "encoder_read_failed"
            self.encoder_move = EncoderMove(
                target_counts=abs(distance) * ENCODER_COUNTS_PER_METER,
                left_start=left_now,
                right_start=right_now,
                last_travel=0.0,
                last_progress_at=now,
            )
            return None

        if left_now is None or right_now is None:
            self._end_encoder_move("encoder_read_failed")
            return "encoder_read_failed"

        travel = (
            abs(_encoder_delta(left_now, self.encoder_move.left_start))
            + abs(_encoder_delta(right_now, self.encoder_move.right_start))
        ) / 2
        if travel >= self.encoder_move.target_counts:
            traveled_m = self._encoder_move_traveled_m(travel)
            self._complete_encoder_move({"traveled_m": traveled_m})
            return "completed"

        if travel > self.encoder_move.last_travel:
            self.encoder_move.last_travel = travel
            self.encoder_move.last_progress_at = now
        elif now - self.encoder_move.last_progress_at >= ENCODER_MOVE_NO_PROGRESS_TIMEOUT_SECONDS:
            traveled_m = self._encoder_move_traveled_m(travel)
            self._end_encoder_move("encoder_no_progress", {"traveled_m": traveled_m})
            return "encoder_no_progress"

        return None

    def _complete_encoder_move(self, details: dict | None = None) -> None:
        self.intent_executor.cancel()
        complete = self.pending_intent_complete
        self.pending_intent_complete = None
        self.encoder_move = None
        self._hold_nav_lock()
        if complete is not None:
            payload = {"ok": True, "result": "completed"}
            if details:
                payload.update(details)
            complete(payload)

    def _end_encoder_move(self, reason: str, details: dict | None = None) -> None:
        self.intent_executor.cancel()
        self._fail_pending_intent(reason, details)

    def _fail_pending_intent(self, reason: str, details: dict | None = None) -> None:
        self.encoder_move = None
        if self.pending_intent_complete is None:
            return
        complete = self.pending_intent_complete
        self.pending_intent_complete = None
        self._hold_nav_lock()
        payload = {"ok": False, "error": reason}
        if details:
            payload.update(details)
        complete(payload)

    def _set_drive_state(self, state: str, reason: str | None = None) -> None:
        if state != self.drive_state or reason != self.stop_reason:
            log.info("drive state old=%s new=%s reason=%s", self.drive_state, state, reason or "")
        self.drive_state = state
        self.stop_reason = reason

    def _set_wheel_speeds(
        self,
        motor: Any,
        left_qpps: int,
        right_qpps: int,
        now: float | None = None,
        record: bool = True,
    ) -> bool:
        left_qpps = max(-self.config.qpps, min(self.config.qpps, int(left_qpps)))
        right_qpps = max(-self.config.qpps, min(self.config.qpps, int(right_qpps)))
        ok = motor.set_wheel_speeds(left_qpps, right_qpps)
        if record:
            self._record_motor_command_result(ok, self.clock() if now is None else now)
        return ok

    def _record_motor_command_result(self, ok: bool, now: float) -> None:
        self.last_motor_command_ok = ok
        if ok:
            self.consecutive_motor_command_failures = 0
            self.last_motor_command_ack_at = now
        else:
            self.consecutive_motor_command_failures += 1

    def _last_motor_command_ack_age(self, now: float) -> float | None:
        if self.last_motor_command_ack_at is None:
            return None
        return max(0.0, now - self.last_motor_command_ack_at)

    def _sleep_until_next_tick(self, cycle_started: float) -> None:
        # Sleep only the remainder of the interval so the loop actually runs at
        # the configured rate instead of work-time-plus-interval.
        self.sleep(max(0.0, self.config.loop_interval - (self.clock() - cycle_started)))

    def _release_idle(self, motor: Any) -> None:
        motor.stop()

    def _reset_slew(self) -> None:
        self.last_target = WheelSpeedCommand(0, 0)
        self.last_target_at = None
        self.target_active = False

    def _apply_slew(
        self, left_qpps: int, right_qpps: int, now: float, no_slew: bool = False
    ) -> WheelSpeedCommand:
        """Ramp the wheel target toward (left, right), bounded by qpps_slew_limit.

        This is the single place every motion source — gamepad and voice/agent
        intents alike — has its acceleration shaped, so motion eases in and out
        instead of snapping to a target in one tick. Pass no_slew=True for stops
        that must be instant: an explicit stop command or a safety block.
        """
        # Clamp to the deliverable range before shaping so the stored slew state
        # never decays from a value the motor was never actually sent.
        limit = self.config.qpps
        left_qpps = max(-limit, min(limit, int(left_qpps)))
        right_qpps = max(-limit, min(limit, int(right_qpps)))
        target = WheelSpeedCommand(left_qpps=left_qpps, right_qpps=right_qpps)
        if no_slew:
            self.last_target = target
            self.last_target_at = now
            self.target_active = True
            return target
        # Seed from a standstill on the first ramping tick, crediting one loop of
        # elapsed time so motion can actually begin moving toward the target.
        if not self.target_active:
            self.target_active = True
            self.last_target = WheelSpeedCommand(0, 0)
            self.last_target_at = now - self.config.loop_interval
        elapsed = max(0.0, now - self.last_target_at)
        max_delta = self.config.qpps_slew_limit * elapsed
        ramped = WheelSpeedCommand(
            left_qpps=int(_move_toward(self.last_target.left_qpps, target.left_qpps, max_delta)),
            right_qpps=int(_move_toward(self.last_target.right_qpps, target.right_qpps, max_delta)),
        )
        self.last_target = ramped
        self.last_target_at = now
        return ramped

    def _read_motor_max_qpps(self, motor: Any) -> tuple[int | None, int | None]:
        try:
            return motor.read_max_qpps()
        except Exception as exc:
            log.warning("RoboClaw max QPPS read failed: %s", exc)
            return None, None

    def _record_read_result(self, read_ok: bool, now: float) -> None:
        self.read_results.append(read_ok)
        if read_ok:
            self.consecutive_read_failures = 0
            self.last_good_read_at = now
        else:
            self.consecutive_read_failures += 1

    def _read_success_rate(self) -> float | None:
        if not self.read_results:
            return None
        return sum(1 for result in self.read_results if result) / len(self.read_results)

    def _command_loop_hz(self) -> float | None:
        if len(self.loop_samples) < 2:
            return None
        elapsed = self.loop_samples[-1] - self.loop_samples[0]
        if elapsed <= 0:
            return None
        return (len(self.loop_samples) - 1) / elapsed

    def _publish_message(self, message: dict[str, Any]) -> None:
        try:
            published = self.telemetry_publisher(self.config.telemetry_socket, message)
        except Exception as exc:
            log.warning("telemetry publish failed: %s", exc)
            published = False
        self.last_telemetry_publish_ok = bool(published)
        if not published:
            self.telemetry_publish_failures += 1

    def _motor_factory(self) -> MotorDriver:
        return MotorDriver(
            port=self.config.port,
            address=self.config.address,
            baud=self.config.baud,
            serial_timeout=self.config.roboclaw_timeout,
        )


def _move_toward(current: float, target: float, max_delta: float) -> float:
    if abs(target - current) <= max_delta:
        return target
    return current + max_delta if target > current else current - max_delta


def _encoder_delta(current: float, start: float) -> float:
    delta = current - start
    span = 1 << ENCODER_COUNT_BITS
    max_signed = (1 << (ENCODER_COUNT_BITS - 1)) - 1
    min_signed = -(1 << (ENCODER_COUNT_BITS - 1))
    if delta > max_signed:
        return delta - span
    if delta < min_signed:
        return delta + span
    return delta


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Robot motion service.")
    parser.add_argument("--port", default="/dev/serial0")
    parser.add_argument("--address", type=lambda value: int(value, 0), default=0x80)
    parser.add_argument("--baud", type=int, default=38400)
    parser.add_argument("--qpps", type=int, default=DEFAULT_QPPS)
    parser.add_argument(
        "--drive-tuning-config",
        default=DRIVE_TUNING_CONFIG_PATH,
        help="Drive tuning JSON config path; supplies the wheel slew limit",
    )
    parser.add_argument("--loop-interval", type=float, default=0.05)
    parser.add_argument("--retry-interval", type=float, default=1.0)
    parser.add_argument("--intent-wait-timeout", type=float, default=8.0)
    parser.add_argument("--telemetry-interval", type=float, default=0.2)
    parser.add_argument("--idle-release-delay", type=float, default=0.25)
    parser.add_argument("--roboclaw-timeout", type=float, default=0.5)
    parser.add_argument("--sensors-config", default=DEFAULT_CONFIG_PATH)
    parser.add_argument("--telemetry-socket", default=DEFAULT_PUBLISH_SOCKET)
    parser.add_argument("--telemetry-subscribe-socket", default=DEFAULT_SUBSCRIBE_SOCKET)
    parser.add_argument("--motion-intent-socket", default=DEFAULT_MOTION_INTENT_SOCKET)
    return parser


def build_runner(args: argparse.Namespace, telemetry_publisher: Callable[[str, dict[str, Any]], bool] = publish_message) -> MotionRunner:
    try:
        drive_tuning = load_drive_tuning(args.drive_tuning_config)
    except DriveTuningConfigError as exc:
        log.error("%s", exc)
        raise SystemExit(1) from exc
    return MotionRunner(
        MotionConfig(
            port=args.port,
            address=args.address,
            baud=args.baud,
            qpps=args.qpps,
            qpps_slew_limit=drive_tuning.qpps_slew_limit,
            speed_scale=drive_tuning.speed_scale,
            turbo_scale=drive_tuning.turbo_scale,
            loop_interval=args.loop_interval,
            retry_interval=args.retry_interval,
            intent_wait_timeout=args.intent_wait_timeout,
            telemetry_interval=args.telemetry_interval,
            idle_release_delay=args.idle_release_delay,
            roboclaw_timeout=args.roboclaw_timeout,
            sensors_config_path=args.sensors_config,
            telemetry_socket=args.telemetry_socket,
            telemetry_subscribe_socket=args.telemetry_subscribe_socket,
            motion_intent_socket=args.motion_intent_socket,
        ),
        telemetry_publisher=telemetry_publisher,
    )


def main() -> None:
    runner = build_runner(build_parser().parse_args())
    signal.signal(signal.SIGTERM, runner.request_stop)
    signal.signal(signal.SIGINT, runner.request_stop)
    log.info("motion service starting")
    runner.run_forever()
    log.info("motion service stopped")


if __name__ == "__main__":
    main()
