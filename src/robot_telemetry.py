#!/usr/bin/env python3
"""Local telemetry hub for the SSH robot dashboard."""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import signal
import shutil
import subprocess
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

from lib.log import setup_logging
from telemetry.messages import decode_json_line, encode_json_line
from telemetry.paths import DEFAULT_MOTOR_BATTERY_CACHE, DEFAULT_PUBLISH_SOCKET, DEFAULT_SUBSCRIBE_SOCKET


DEFAULT_RATE_HZ = 5.0
DEFAULT_STALE_TIMEOUT = 1.0
WRITER_CLOSE_TIMEOUT = 1.0
# A subscriber that stops reading fills its socket buffer; don't let its
# drain() stall the broadcast loop (and every other subscriber) forever.
BROADCAST_DRAIN_TIMEOUT = 1.0
# One voice source_update line (timeline events + level samples) can exceed
# asyncio's default 64 KiB readline limit.
PUBLISH_LINE_LIMIT = 1024 * 1024
# vcgencmd forks twice per sample; sampling every broadcast tick (5 Hz) is
# pointless churn, so SoC health is refreshed at 1 Hz.
SYSTEM_HEALTH_INTERVAL = 1.0

log = setup_logging("robot-telemetry")


def read_text(path: str) -> str | None:
    try:
        return Path(path).read_text()
    except OSError:
        return None


def run_command(command: list[str]) -> str | None:
    try:
        result = subprocess.run(command, check=False, capture_output=True, text=True, timeout=0.2)
    except (OSError, subprocess.TimeoutExpired):
        return None
    if result.returncode != 0:
        return None
    return result.stdout.strip()


def parse_meminfo(text: str) -> tuple[int | None, int | None]:
    values: dict[str, int] = {}
    for line in text.splitlines():
        parts = line.split()
        if len(parts) >= 2 and parts[0].endswith(":"):
            values[parts[0][:-1]] = int(parts[1])

    total_kb = values.get("MemTotal")
    available_kb = values.get("MemAvailable")
    if total_kb is None or available_kb is None:
        return None, None
    return (total_kb - available_kb) // 1024, total_kb // 1024


def parse_soc_temp(value: str | None) -> float | None:
    if value is None:
        return None
    value = value.strip()
    if value.startswith("temp="):
        value = value.removeprefix("temp=").removesuffix("'C")
        return float(value)
    return int(value) / 1000.0


def sample_pi_health(
    read_file: Callable[[str], str | None] = read_text,
    disk_usage: Callable[[str], Any] = shutil.disk_usage,
    command_runner: Callable[[list[str]], str | None] = run_command,
) -> dict[str, Any]:
    uptime = read_file("/proc/uptime")
    load = read_file("/proc/loadavg")
    meminfo = read_file("/proc/meminfo")
    disk = disk_usage("/")

    used_mb, total_mb = parse_meminfo(meminfo or "")
    temp_output = command_runner(["vcgencmd", "measure_temp"])
    if temp_output is None:
        temp_output = read_file("/sys/class/thermal/thermal_zone0/temp")

    throttled = command_runner(["vcgencmd", "get_throttled"])
    if throttled is not None and "=" in throttled:
        throttled = throttled.split("=", 1)[1]

    return {
        "uptime_seconds": int(float(uptime.split()[0])) if uptime else None,
        "load_1m": float(load.split()[0]) if load else None,
        "memory_used_mb": used_mb,
        "memory_total_mb": total_mb,
        "disk_used_percent": round((disk.used / disk.total) * 100, 1),
        "soc_temp_c": parse_soc_temp(temp_output),
        "throttled_flags": throttled,
        "power_bank_charge": None,
    }


class TelemetryHub:
    def __init__(
        self,
        publish_socket: str = DEFAULT_PUBLISH_SOCKET,
        subscribe_socket: str = DEFAULT_SUBSCRIBE_SOCKET,
        rate_hz: float = DEFAULT_RATE_HZ,
        stale_timeout: float = DEFAULT_STALE_TIMEOUT,
        sampler: Callable[[], dict[str, Any]] = sample_pi_health,
        motor_battery_cache_path: str = DEFAULT_MOTOR_BATTERY_CACHE,
    ):
        self.publish_socket = publish_socket
        self.subscribe_socket = subscribe_socket
        self.interval = 1.0 / rate_hz
        self.stale_timeout = stale_timeout
        self.sampler = sampler
        self.motor_battery_cache_path = motor_battery_cache_path
        self.latest: dict[str, dict[str, Any]] = {}
        self.system_last_seen: float | None = None
        self.system_health: dict[str, Any] = {}
        self.subscribers: set[asyncio.StreamWriter] = set()
        self._servers: list[asyncio.AbstractServer] = []
        self._broadcast_task: asyncio.Task | None = None

    async def run(self):
        await self.start()
        try:
            stop_event = asyncio.Event()
            loop = asyncio.get_running_loop()
            loop.add_signal_handler(signal.SIGTERM, stop_event.set)
            loop.add_signal_handler(signal.SIGINT, stop_event.set)
            await stop_event.wait()
        finally:
            await self.stop()

    async def start(self):
        self._prepare_socket(self.publish_socket)
        self._prepare_socket(self.subscribe_socket)
        pub_server = await asyncio.start_unix_server(
            self._handle_publisher, path=self.publish_socket, limit=PUBLISH_LINE_LIMIT
        )
        sub_server = await asyncio.start_unix_server(self._handle_subscriber, path=self.subscribe_socket)
        self._servers = [pub_server, sub_server]
        self._broadcast_task = asyncio.create_task(self._broadcast_loop())
        log.info("telemetry hub listening on %s and %s", self.publish_socket, self.subscribe_socket)

    async def stop(self):
        if self._broadcast_task is not None:
            self._broadcast_task.cancel()
            try:
                await self._broadcast_task
            except asyncio.CancelledError:
                pass
        for server in self._servers:
            server.close()
            await server.wait_closed()
        subscribers = list(self.subscribers)
        self.subscribers.clear()
        for writer in subscribers:
            await close_writer(writer)
        for socket_path in (self.publish_socket, self.subscribe_socket):
            try:
                os.unlink(socket_path)
            except FileNotFoundError:
                pass

    async def _handle_publisher(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter):
        try:
            while line := await reader.readline():
                message = decode_json_line(line)
                source = message.get("source")
                if message.get("type") == "source_update" and source:
                    if source == "voice" and "timeline" not in message:
                        previous = self.latest.get(source)
                        if previous and "timeline" in previous["data"]:
                            message = {**message, "timeline": previous["data"]["timeline"]}
                    self.latest[source] = {"last_seen": time.time(), "data": message}
        except Exception as exc:
            log.warning("publisher update failed: %s", exc)
        finally:
            await close_writer(writer)

    async def _handle_subscriber(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter):
        self.subscribers.add(writer)
        try:
            writer.write(encode_json_line(self.build_snapshot()))
            await writer.drain()
            await reader.read()
        except OSError:
            pass
        finally:
            self.subscribers.discard(writer)
            await close_writer(writer)

    async def _broadcast_loop(self):
        next_health_sample = 0.0
        while True:
            started = time.monotonic()
            if started >= next_health_sample:
                self._sample_system_health()
                next_health_sample = started + SYSTEM_HEALTH_INTERVAL
            await self.broadcast(self.build_snapshot())
            elapsed = time.monotonic() - started
            await asyncio.sleep(max(0.0, self.interval - elapsed))

    async def broadcast(self, snapshot: dict[str, Any]):
        dead: list[asyncio.StreamWriter] = []
        encoded = encode_json_line(snapshot)
        for writer in list(self.subscribers):
            try:
                writer.write(encoded)
                await asyncio.wait_for(writer.drain(), timeout=BROADCAST_DRAIN_TIMEOUT)
            except asyncio.TimeoutError:
                log.warning("dropping telemetry subscriber that stopped reading")
                dead.append(writer)
            except (ConnectionError, OSError):
                dead.append(writer)
        for writer in dead:
            self.subscribers.discard(writer)
            writer.close()

    def build_snapshot(self) -> dict[str, Any]:
        now = time.time()
        gamepad_status = self.latest.get("gamepad")
        gamepad_status_data = gamepad_status["data"] if gamepad_status else None
        gamepad = self.latest.get("gamepad_teleop")
        gamepad_data = gamepad["data"] if gamepad else {}
        motion = self.latest.get("robot_motion")
        motion_data = motion["data"] if motion else {}
        vision = self.latest.get("vision")
        vision_data = vision["data"] if vision else None
        voice = self.latest.get("voice")
        voice_data = voice["data"] if voice else None
        sensors = self.latest.get("sensors")
        sensors_data = sensors["data"] if sensors else None
        motor_rail = self.latest.get("motor_rail")
        motor_rail_data = motor_rail["data"] if motor_rail else None
        pi_battery = self.latest.get("pi_battery")
        pi_battery_data = pi_battery["data"] if pi_battery else None
        lidar = self.latest.get("lidar")
        lidar_data = lidar["data"] if lidar else None
        nav = self.latest.get("nav")
        nav_data = nav["data"] if nav else None
        head = self.latest.get("head")
        head_data = head["data"] if head else None

        motion_source = self._source_status(motion, now)
        gamepad_source = self._source_status(gamepad, now)
        motor_battery = motor_battery_value(
            motion_data,
            gamepad_data,
            motion_source,
            gamepad_source,
            self.motor_battery_cache_path,
        )

        return {
            "type": "snapshot",
            "time": now,
            "sources": {
                "gamepad": self._source_status(gamepad_status, now),
                "gamepad_teleop": gamepad_source,
                "robot_motion": motion_source,
                "vision": self._source_status(vision, now),
                "voice": self._source_status(voice, now),
                "sensors": self._source_status(sensors, now),
                "motor_rail": self._source_status(motor_rail, now),
                "pi_battery": self._source_status(pi_battery, now),
                "lidar": self._source_status(lidar, now),
                "nav": self._source_status(nav, now),
                "head": self._source_status(head, now),
                "system": self._system_status(now),
            },
            "controller": gamepad_data.get("controller"),
            "gamepad": gamepad_status_data,
            "wheels": _prefer_motion(motion_data, gamepad_data, "wheels"),
            "motor_battery": motor_battery,
            "link_loop": _prefer_motion(motion_data, gamepad_data, "link_loop"),
            "drive_tuning": gamepad_data.get("drive_tuning"),
            "drive_status": _prefer_motion(motion_data, gamepad_data, "drive_status"),
            "odometry": motion_data.get("odometry"),
            "vision": vision_data,
            "voice": voice_data,
            "sensors": sensors_data,
            "motor_rail": motor_rail_data,
            "pi_battery": pi_battery_data,
            "lidar": lidar_data,
            "nav": nav_data,
            "head": head_data,
            "pi": self.system_health,
        }

    def _source_status(self, source: dict[str, Any] | None, now: float) -> dict[str, Any]:
        last_seen = source["last_seen"] if source else None
        return {
            "last_seen": last_seen,
            "stale": last_seen is None or (now - last_seen) > self.stale_timeout,
        }

    def _system_status(self, now: float) -> dict[str, Any]:
        return {
            "last_seen": self.system_last_seen,
            "stale": self.system_last_seen is None or (now - self.system_last_seen) > self.stale_timeout,
        }

    def _sample_system_health(self):
        try:
            self.system_health = self.sampler()
            self.system_last_seen = time.time()
        except Exception as exc:
            log.warning("system health sample failed: %s", exc)

    def _prepare_socket(self, socket_path: str):
        Path(socket_path).parent.mkdir(parents=True, exist_ok=True)
        try:
            os.unlink(socket_path)
        except FileNotFoundError:
            pass


def _prefer_motion(motion_data: dict[str, Any], gamepad_data: dict[str, Any], field: str) -> Any:
    """Motion owns this field once it publishes; fall back to gamepad before then."""
    value = motion_data.get(field)
    return value if value is not None else gamepad_data.get(field)


def motor_battery_value(
    motion_data: dict[str, Any],
    gamepad_data: dict[str, Any],
    motion_source: dict[str, Any],
    gamepad_source: dict[str, Any],
    cache_path: str,
) -> Any:
    motion_battery = motion_data.get("motor_battery")
    if battery_has_voltage(motion_battery):
        if motion_source.get("stale") is False:
            return motion_battery
        return stale_motor_battery(motion_battery, "robot_motion_stale")

    # Once robot_motion exists, it owns this field. If it has no voltage because
    # the rail is off, use the cache written when the rail was turned off.
    if motion_source.get("last_seen") is not None or motion_source.get("stale") is False:
        cached = read_cached_motor_battery(cache_path)
        return cached if cached is not None else motion_battery

    gamepad_battery = gamepad_data.get("motor_battery")
    if battery_has_voltage(gamepad_battery):
        if gamepad_source.get("stale") is False:
            return gamepad_battery
        return stale_motor_battery(gamepad_battery, "gamepad_teleop_stale")

    cached = read_cached_motor_battery(cache_path)
    return cached if cached is not None else gamepad_battery


def battery_has_voltage(value: Any) -> bool:
    return isinstance(value, dict) and value.get("pack_voltage") is not None


def stale_motor_battery(value: dict[str, Any], reason: str, cached_at: float | None = None) -> dict[str, Any]:
    battery = dict(value)
    battery["stale"] = True
    battery["stale_reason"] = reason
    if cached_at is not None:
        battery["cached_at"] = cached_at
    return battery


def read_cached_motor_battery(path: str) -> dict[str, Any] | None:
    try:
        payload = json.loads(Path(path).read_text())
    except (OSError, json.JSONDecodeError, TypeError):
        return None
    battery = payload.get("motor_battery") if isinstance(payload, dict) else None
    if not battery_has_voltage(battery):
        return None
    return stale_motor_battery(
        battery,
        str(payload.get("reason") or "cached"),
        cached_at=payload.get("cached_at"),
    )


async def close_writer(writer: asyncio.StreamWriter) -> None:
    writer.close()
    try:
        await asyncio.wait_for(writer.wait_closed(), timeout=WRITER_CLOSE_TIMEOUT)
    except (asyncio.TimeoutError, OSError):
        pass


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Robot telemetry hub.")
    parser.add_argument("--publish-socket", default=DEFAULT_PUBLISH_SOCKET)
    parser.add_argument("--subscribe-socket", default=DEFAULT_SUBSCRIBE_SOCKET)
    parser.add_argument("--rate-hz", type=float, default=DEFAULT_RATE_HZ)
    parser.add_argument("--stale-timeout", type=float, default=DEFAULT_STALE_TIMEOUT)
    parser.add_argument("--motor-battery-cache", default=DEFAULT_MOTOR_BATTERY_CACHE)
    return parser


def main():
    args = build_parser().parse_args()
    hub = TelemetryHub(
        publish_socket=args.publish_socket,
        subscribe_socket=args.subscribe_socket,
        rate_hz=args.rate_hz,
        stale_timeout=args.stale_timeout,
        motor_battery_cache_path=args.motor_battery_cache,
    )
    asyncio.run(hub.run())


if __name__ == "__main__":
    main()
