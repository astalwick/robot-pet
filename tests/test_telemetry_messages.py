import os
import socket
import sys
import tempfile
import threading
import unittest
from types import SimpleNamespace

ROOT = os.path.dirname(os.path.dirname(__file__))
sys.path.insert(0, os.path.join(ROOT, "src"))

from telemetry.messages import (
    controller_message,
    decode_json_line,
    drive_status_message,
    encode_json_line,
    gamepad_update,
    lidar_status,
    lidar_update,
    link_loop_message,
    motor_battery_message,
    motor_battery_percent_estimate,
    motor_rail_update,
    nav_update,
    pi_battery_message,
    pi_battery_status,
    pi_battery_update,
    odometry_message,
    robot_motion_update,
    stale_label,
    sensors_update,
    vision_update,
    voice_update,
    wheel_message,
)
from telemetry.socket_client import publish_message, read_telemetry_snapshot, send_voice_command


class TelemetryMessagesTest(unittest.TestCase):
    def test_json_line_round_trip_preserves_none(self):
        message = {"type": "source_update", "value": None}

        decoded = decode_json_line(encode_json_line(message))

        self.assertEqual(decoded, message)

    def test_motor_battery_message_includes_cell_voltage(self):
        self.assertEqual(motor_battery_message(11.7)["cell_voltage"], 3.9)

    def test_motor_battery_percent_estimate_uses_3s_lipo_curve(self):
        self.assertEqual(motor_battery_percent_estimate(None), None)
        self.assertEqual(motor_battery_percent_estimate(12.6), 100)
        self.assertEqual(motor_battery_percent_estimate(11.7), 60)
        self.assertEqual(motor_battery_percent_estimate(11.1), 20)
        self.assertEqual(motor_battery_percent_estimate(10.8), 10)

    def test_motor_battery_message_includes_estimate_metadata(self):
        message = motor_battery_message(11.7)

        self.assertEqual(message["chemistry"], "lipo")
        self.assertEqual(message["cell_count"], 3)
        self.assertEqual(message["capacity_mah"], 2200)
        self.assertEqual(message["percent_estimate"], 60)

    def test_lidar_status_reports_the_worst_problem_first(self):
        fault = [{"name": "rplidar", "level": 2, "message": "Hardware unresponsive", "values": {}}]
        warning = [{"name": "rplidar", "level": 1, "message": "slow", "values": {}}]
        self.assertEqual(lidar_status(False, False, False, None, []), "unplugged")
        self.assertEqual(lidar_status(True, False, False, None, fault), "driver_stopped")
        self.assertEqual(lidar_status(True, True, False, None, fault), "off")
        self.assertEqual(lidar_status(True, True, True, 0.1, fault), "fault")
        self.assertEqual(lidar_status(True, True, True, None, warning), "no_scans")
        self.assertEqual(lidar_status(True, True, True, 10.0, []), "no_scans")
        self.assertEqual(lidar_status(True, True, True, 0.1, warning), "warning")
        self.assertEqual(lidar_status(True, True, True, 0.1, []), "ok")

    def test_lidar_update_drops_numbers_once_the_lidar_is_off(self):
        fault = [{"name": "rplidar", "level": 2, "message": "Hardware unresponsive", "values": {}}]
        message = lidar_update(True, True, False, False, 7.4, 55.0, 1450, 961, fault, 55.0, [1.0] * 12, now=12.0)

        self.assertEqual(message["source"], "lidar")
        self.assertEqual(message["time"], 12.0)
        self.assertEqual(message["status"], "off")
        self.assertEqual(message["diagnostics"], [])
        self.assertIsNone(message["scan_hz"])
        self.assertIsNone(message["points"])
        self.assertIsNone(message["valid_points"])
        self.assertIsNone(message["nearest_meters"])
        self.assertEqual(message["scan_age_seconds"], 55.0)

    def test_lidar_update_carries_scan_fields(self):
        message = lidar_update(True, True, True, True, 7.2, 0.1, 360, 290, [], 0.5)

        self.assertEqual(message["status"], "ok")
        self.assertTrue(message["lidar_active"])
        self.assertTrue(message["nav_active"])
        self.assertEqual(message["scan_hz"], 7.2)
        self.assertEqual(message["points"], 360)
        self.assertEqual(message["valid_points"], 290)

    def test_nav_update_carries_mode_map_and_pose(self):
        places = {"kitchen": {"map": "main", "x": 1.0, "y": 2.0, "yaw": 0.0}}
        goal = {"target": "kitchen", "x": 1.0, "y": 2.0, "state": "navigating", "remaining_m": 3.2}
        message = nav_update("localize", "main", ["main", "upstairs"], True, "switching map", {"x": 1.0, "y": 2.0, "yaw": 0.5}, None, places, True, goal, now=12.0)

        self.assertEqual(message["type"], "source_update")
        self.assertEqual(message["source"], "nav")
        self.assertEqual(message["time"], 12.0)
        self.assertEqual(message["mode"], "localize")
        self.assertEqual(message["map"], "main")
        self.assertEqual(message["maps"], ["main", "upstairs"])
        self.assertTrue(message["localized"])
        self.assertEqual(message["activity"], "switching map")
        self.assertEqual(message["places"], places)
        self.assertTrue(message["motor_power_requested"])
        self.assertEqual(message["goal"], goal)
        self.assertEqual(message["barriers"], {})
        self.assertIsNone(message["search"])

        barriers = {"main": [{"x1": 0.0, "y1": 1.0, "x2": 2.0, "y2": 1.0}]}
        check = {"agree": 0.8, "through": 0.02, "opinion": 0.9, "passes": True}
        search = {"seconds": 0.4, "best": {"map": "main", "agree": 0.9}, "winner": True, "rival": None}
        message = nav_update("localize", "main", ["main"], True, None, None, None, {}, False, barriers=barriers, search=search, state="checking", check=check, recording="by the couch", handled="pushed")
        self.assertEqual(message["barriers"], barriers)
        self.assertEqual(message["search"], search)
        self.assertEqual(message["state"], "checking")
        self.assertEqual(message["check"], check)
        self.assertEqual(message["recording"], "by the couch")
        self.assertEqual(message["handled"], "pushed")

    def test_pi_battery_status_bands(self):
        self.assertEqual(pi_battery_status(None), "unknown")
        self.assertEqual(pi_battery_status(13.4), "ok")
        self.assertEqual(pi_battery_status(13.3), "low")
        self.assertEqual(pi_battery_status(13.0), "critical")

    def test_pi_battery_update_carries_ups_fields(self):
        reading = SimpleNamespace(
            battery_mv=16022,
            battery_ma=-350,
            battery_percent=73,
            remaining_mah=3463,
            runtime_min=585,
            charge_time_min=None,
            cells_mv=(4005, 4003, 4008, 4008),
            vbus_mv=0,
            vbus_ma=0,
            vbus_mw=0,
            charging=False,
            fast_charging=False,
            vbus_present=False,
            charge_stage="standby",
            bq4050_ok=True,
            ip2368_ok=False,
        )

        message = pi_battery_update(pi_battery_message(reading), now=1000.0)

        self.assertEqual(message["type"], "source_update")
        self.assertEqual(message["source"], "pi_battery")
        self.assertEqual(message["time"], 1000.0)
        self.assertEqual(message["pack_voltage"], 16.022)
        self.assertEqual(message["current_amps"], -0.35)
        self.assertEqual(message["percent"], 73)
        self.assertEqual(message["runtime_minutes"], 585)
        self.assertIsNone(message["charge_time_minutes"])
        self.assertEqual(message["cell_voltages"][0], 4.005)
        self.assertEqual(message["power_state"], "discharging")
        self.assertEqual(message["status"], "ok")
        self.assertEqual(message["warning_voltage"], 13.3)
        self.assertEqual(message["shutdown_voltage"], 13.0)
        self.assertFalse(message["shutdown_pending"])

    def test_motor_rail_update_carries_cutoff_state(self):
        message = motor_rail_update("low_battery_cutoff", 24, 10.4, "low_battery_cutoff", 10.5, 10.8, now=1000.0)

        self.assertEqual(message["type"], "source_update")
        self.assertEqual(message["source"], "motor_rail")
        self.assertEqual(message["time"], 1000.0)
        self.assertEqual(message["state"], "low_battery_cutoff")
        self.assertEqual(message["mosfet_gpio"], 24)
        self.assertEqual(message["last_pack_voltage"], 10.4)

    def test_stale_label(self):
        self.assertEqual(stale_label(False), "live")
        self.assertEqual(stale_label(True), "stale")
        self.assertEqual(stale_label(True, connected=False), "disconnected")

    def test_controller_message_maps_buttons(self):
        state = SimpleNamespace(
            left_stick_x=0.1,
            left_stick_y=-0.2,
            right_stick_x=0.3,
            right_stick_y=-0.4,
            left_trigger=0.5,
            right_trigger=0.6,
            dpad_x=1,
            dpad_y=-1,
            a=True,
            b=False,
            x=True,
            y=False,
            lb=True,
            rb=False,
            back=False,
            start=True,
            guide=False,
            left_stick_click=True,
            right_stick_click=False,
        )

        message = controller_message(state)

        self.assertTrue(message["buttons"]["a"])
        self.assertTrue(message["buttons"]["left_stick"])
        self.assertEqual(message["right_trigger"], 0.6)

    def test_gamepad_update_carries_connection_state(self):
        message = gamepad_update(connected=True, in_use=True, state="driving", now=1000.0)

        self.assertEqual(message["type"], "source_update")
        self.assertEqual(message["source"], "gamepad")
        self.assertEqual(message["time"], 1000.0)
        self.assertTrue(message["connected"])
        self.assertTrue(message["in_use"])
        self.assertEqual(message["state"], "driving")

    def test_wheel_message_calculates_errors(self):
        message = wheel_message(0.4, 0.2, 100, 50, 90, 55, 1000, 1000, 1.2, 1.1)

        self.assertEqual(message["left_error_qpps"], 10)
        self.assertEqual(message["right_error_qpps"], -5)
        self.assertEqual(message["left_max_qpps"], 1000)

    def test_link_loop_message_includes_health_metrics(self):
        message = link_loop_message(0.8, 2, 0.4, 8.5, 20.0)

        self.assertEqual(message["read_success_rate"], 0.8)
        self.assertEqual(message["consecutive_read_failures"], 2)
        self.assertEqual(message["last_good_read_age_seconds"], 0.4)
        self.assertEqual(message["telemetry_latency_ms"], 8.5)
        self.assertEqual(message["command_loop_hz"], 20.0)

    def test_sensors_update_carries_readings(self):
        message = sensors_update(
            enabled=True,
            status="polling",
            readings=[
                {
                    "name": "cliff_left",
                    "kind": "vl53l0x",
                    "channel": 0,
                    "distance_mm": 120,
                    "ok": True,
                }
            ],
            poll_rate_hz=10.0,
            now=2000.0,
        )

        self.assertEqual(message["source"], "sensors")
        self.assertEqual(message["readings"][0]["distance_mm"], 120)

    def test_vision_update_carries_faces_and_metadata(self):
        message = vision_update(
            enabled=True,
            status="detecting",
            faces=[{"x": 0.1, "y": 0.2, "width": 0.3, "height": 0.4}],
            image_width=1280,
            image_height=720,
            detection_rate_hz=2.0,
            last_detection_time=1234.5,
            now=2000.0,
        )

        self.assertEqual(message["type"], "source_update")
        self.assertEqual(message["source"], "vision")
        self.assertEqual(message["time"], 2000.0)
        self.assertTrue(message["enabled"])
        self.assertEqual(message["status"], "detecting")
        self.assertEqual(message["faces"][0]["width"], 0.3)
        self.assertEqual(message["image_width"], 1280)
        self.assertEqual(message["image_height"], 720)
        self.assertEqual(message["detection_rate_hz"], 2.0)
        self.assertEqual(message["last_detection_time"], 1234.5)
        self.assertIsNone(message["error"])

    def test_vision_update_carries_error_when_provided(self):
        message = vision_update(
            enabled=True,
            status="error",
            faces=[],
            image_width=None,
            image_height=None,
            detection_rate_hz=2.0,
            last_detection_time=None,
            error="bad config",
            now=1.0,
        )

        self.assertEqual(message["status"], "error")
        self.assertEqual(message["faces"], [])
        self.assertEqual(message["error"], "bad config")

    def test_voice_update_carries_status_and_audio_config(self):
        message = voice_update(
            enabled=True,
            status="listening",
            input_device="hw:0,0",
            output_device="plughw:0,0",
            sample_rate=16000,
            capture_channels=6,
            capture_channel_index=1,
            input_gain=1.2,
            output_gain=0.8,
            assistant_speaking=False,
            partial_transcript="what is",
            last_committed_transcript="what is your name",
            last_assistant_text="I am Bloop.",
            last_error=None,
            barge_in_event_count=2,
            barge_in_last_event="commit: explicit_interrupt",
            now=2000.0,
        )

        self.assertEqual(message["type"], "source_update")
        self.assertEqual(message["source"], "voice")
        self.assertEqual(message["time"], 2000.0)
        self.assertTrue(message["enabled"])
        self.assertEqual(message["status"], "listening")
        self.assertEqual(message["input_device"], "hw:0,0")
        self.assertEqual(message["output_device"], "plughw:0,0")
        self.assertEqual(message["sample_rate"], 16000)
        self.assertEqual(message["capture_channels"], 6)
        self.assertEqual(message["capture_channel_index"], 1)
        self.assertEqual(message["input_gain"], 1.2)
        self.assertEqual(message["output_gain"], 0.8)
        self.assertFalse(message["assistant_speaking"])
        self.assertEqual(message["partial_transcript"], "what is")
        self.assertEqual(message["last_committed_transcript"], "what is your name")
        self.assertEqual(message["last_assistant_text"], "I am Bloop.")
        self.assertIsNone(message["last_error"])
        self.assertEqual(message["barge_in_event_count"], 2)
        self.assertEqual(message["barge_in_last_event"], "commit: explicit_interrupt")

    def test_voice_update_names_the_engine_and_voice1_is_the_default(self):
        audio = dict(input_device="hw:0,0", output_device="plughw:0,0", sample_rate=16000, capture_channels=6, capture_channel_index=1)
        self.assertEqual(voice_update(enabled=True, status="listening", **audio)["engine"], "voice1")
        self.assertEqual(voice_update(enabled=True, status="listening", engine="voice2", **audio)["engine"], "voice2")

    def test_voice_update_omits_doa_when_absent_and_carries_it_when_present(self):
        without_doa = voice_update(
            enabled=True,
            status="listening",
            input_device="hw:0,0",
            output_device="plughw:0,0",
            sample_rate=16000,
            capture_channels=6,
            capture_channel_index=1,
        )
        self.assertNotIn("doa", without_doa)

        with_doa = voice_update(
            enabled=True,
            status="listening",
            input_device="hw:0,0",
            output_device="plughw:0,0",
            sample_rate=16000,
            capture_channels=6,
            capture_channel_index=1,
            doa={"connected": True, "relative_degrees": 90, "age_seconds": 0.3, "fresh": True},
        )
        self.assertEqual(with_doa["doa"]["relative_degrees"], 90)
        self.assertTrue(with_doa["doa"]["fresh"])

    def test_voice_update_omits_scribe_fields_when_absent_and_carries_them_when_present(self):
        without_scribe = voice_update(
            enabled=True,
            status="listening",
            input_device="hw:0,0",
            output_device="plughw:0,0",
            sample_rate=16000,
            capture_channels=6,
            capture_channel_index=1,
        )
        self.assertNotIn("scribe_state", without_scribe)
        self.assertNotIn("scribe_open_count", without_scribe)
        self.assertNotIn("scribe_last_error", without_scribe)
        self.assertNotIn("false_starts", without_scribe)

        with_scribe = voice_update(
            enabled=True,
            status="listening",
            input_device="hw:0,0",
            output_device="plughw:0,0",
            sample_rate=16000,
            capture_channels=6,
            capture_channel_index=1,
            scribe_state="uploading",
            scribe_open_count=3,
            scribe_last_error="boom",
            false_starts=2,
        )
        self.assertEqual(with_scribe["scribe_state"], "uploading")
        self.assertEqual(with_scribe["scribe_open_count"], 3)
        self.assertEqual(with_scribe["scribe_last_error"], "boom")
        self.assertEqual(with_scribe["false_starts"], 2)

    def test_robot_motion_update_uses_its_own_source(self):
        message = robot_motion_update(
            wheels={"left_target_qpps": 100},
            motor_battery={"pack_voltage": 11.7},
            link_loop={"command_loop_hz": 20.0},
            drive_status={"motion_power_requested": True},
            now=2000.0,
        )

        self.assertEqual(message["type"], "source_update")
        self.assertEqual(message["source"], "robot_motion")
        self.assertEqual(message["time"], 2000.0)
        self.assertEqual(message["wheels"], {"left_target_qpps": 100})
        self.assertEqual(message["motor_battery"], {"pack_voltage": 11.7})
        self.assertEqual(message["link_loop"], {"command_loop_hz": 20.0})
        self.assertEqual(message["drive_status"], {"motion_power_requested": True})
        self.assertNotIn("drive_tuning", message)

    def test_robot_motion_update_carries_odometry(self):
        message = robot_motion_update(
            wheels={},
            motor_battery={},
            odometry=odometry_message(left_distance_m=1.23, right_distance_m=1.21),
        )

        self.assertEqual(
            message["odometry"],
            {"left_distance_m": 1.23, "right_distance_m": 1.21, "x": None, "y": None, "theta": None},
        )

    def test_drive_status_message_includes_command_and_publish_health(self):
        message = drive_status_message("driving", None, True, True, 0, 0.2, 1, False, motion_power_requested=True)

        self.assertEqual(message["state"], "driving")
        self.assertIsNone(message["stop_reason"])
        self.assertTrue(message["controller_reader_alive"])
        self.assertTrue(message["motor_command_ok"])
        self.assertEqual(message["consecutive_motor_command_failures"], 0)
        self.assertEqual(message["last_motor_command_ack_age_seconds"], 0.2)
        self.assertEqual(message["telemetry_publish_failures"], 1)
        self.assertFalse(message["last_telemetry_publish_ok"])
        self.assertTrue(message["motion_power_requested"])


class SocketClientTest(unittest.TestCase):
    def test_read_telemetry_snapshot_reads_initial_snapshot(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            socket_path = os.path.join(tmpdir, "sub.sock")
            server = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
            server.bind(socket_path)
            server.listen(1)
            snapshot = {"type": "snapshot", "motor_battery": {"status": "ok"}}

            def accept_once():
                conn, _addr = server.accept()
                with conn:
                    conn.sendall(encode_json_line(snapshot))
                server.close()

            thread = threading.Thread(target=accept_once)
            thread.start()

            result = read_telemetry_snapshot(socket_path)
            thread.join(timeout=1.0)

            self.assertEqual(result, snapshot)

    def test_publish_message_sends_one_json_line(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            socket_path = os.path.join(tmpdir, "pub.sock")
            server = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
            server.bind(socket_path)
            server.listen(1)
            received = []

            def accept_once():
                conn, _addr = server.accept()
                with conn:
                    received.append(conn.recv(1024))
                server.close()

            thread = threading.Thread(target=accept_once)
            thread.start()

            self.assertTrue(publish_message(socket_path, {"type": "test"}))
            thread.join(timeout=1.0)

            self.assertEqual(decode_json_line(received[0]), {"type": "test"})

    def test_publish_message_returns_false_when_unavailable(self):
        self.assertFalse(publish_message("/tmp/robot-pet-missing.sock", {"type": "test"}, timeout=0.01))

    def test_send_voice_command_reads_ack_line(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            socket_path = os.path.join(tmpdir, "cmd.sock")
            server = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
            server.bind(socket_path)
            server.listen(1)
            received = []
            ack = {"ok": True, "accepted": True, "reason": None}

            def accept_once():
                conn, _addr = server.accept()
                with conn:
                    file_obj = conn.makefile("rb")
                    line = file_obj.readline()
                    received.append(line)
                    conn.sendall(encode_json_line(ack))
                server.close()

            thread = threading.Thread(target=accept_once)
            thread.start()

            response = send_voice_command(socket_path, {"cmd": "talk_now"})
            thread.join(timeout=1.0)

            self.assertEqual(decode_json_line(received[0]), {"cmd": "talk_now"})
            self.assertEqual(response, ack)


if __name__ == "__main__":
    unittest.main()
