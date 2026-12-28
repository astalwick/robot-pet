import os
import sys
import json
import logging
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(__file__))
sys.path.insert(0, os.path.join(ROOT, "src"))

from robot_battery import BatteryConfig, BatteryRunner, build_parser
from robot_telemetry import DEFAULT_STALE_TIMEOUT

logging.getLogger("robot-battery").disabled = True


class FakeMosfet:
    def __init__(self):
        self.on_count = 0
        self.off_count = 0
        self.closed = False

    def on(self):
        self.on_count += 1

    def off(self):
        self.off_count += 1

    def close(self):
        self.closed = True


def snapshot(
    voltage,
    stale=False,
    gamepad_stale=None,
    gamepad_in_use=False,
    motion_power_requested=False,
    motion_stale=None,
    nav_power_requested=False,
    nav_stale=False,
    head_power_requested=False,
    head_stale=False,
):
    return {
        "sources": {
            "gamepad": {"stale": stale if gamepad_stale is None else gamepad_stale},
            "gamepad_teleop": {"stale": stale},
            "robot_motion": {"stale": stale if motion_stale is None else motion_stale},
            "nav": {"stale": nav_stale},
            "head": {"stale": head_stale},
        },
        "gamepad": {"connected": True, "in_use": gamepad_in_use},
        "controller": {"connected": True},
        "motor_battery": {"pack_voltage": voltage},
        "drive_status": {"motion_power_requested": motion_power_requested},
        "nav": {"motor_power_requested": nav_power_requested},
        "head": {"power_requested": head_power_requested},
    }


class RobotBatteryTest(unittest.TestCase):
    def test_rail_state_is_republished_before_the_hub_calls_it_stale(self):
        # robot-motion keeps the board open only while the hub shows the rail on;
        # a rail that flickers stale once a second made the motor loop flap.
        self.assertLess(BatteryConfig().telemetry_interval, DEFAULT_STALE_TIMEOUT)
        self.assertLess(build_parser().parse_args([]).telemetry_interval, DEFAULT_STALE_TIMEOUT)

    def test_startup_keeps_motor_rail_off(self):
        mosfet = FakeMosfet()
        published = []
        runner = BatteryRunner(
            BatteryConfig(),
            mosfet_factory=lambda *_args, **_kwargs: mosfet,
            telemetry_subscriber=lambda _socket: [],
            telemetry_publisher=lambda _socket, message: published.append(message) or True,
        )

        runner.run_forever()

        self.assertEqual(mosfet.on_count, 0)
        self.assertEqual(published[0]["state"], "off")

    def test_gamepad_in_use_turns_motor_rail_on(self):
        mosfet = FakeMosfet()
        runner = BatteryRunner(
            BatteryConfig(),
            telemetry_subscriber=lambda _socket: [],
            telemetry_publisher=lambda *_args: True,
        )
        runner.mosfet = mosfet

        runner._handle_snapshot(snapshot(None, gamepad_in_use=True))

        self.assertEqual(mosfet.on_count, 1)
        self.assertEqual(runner.state, "on")
        self.assertEqual(runner.reason, "wheels_wanted")

    def test_a_gamepad_that_is_only_connected_leaves_the_motor_rail_off(self):
        mosfet = FakeMosfet()
        runner = BatteryRunner(
            BatteryConfig(),
            telemetry_subscriber=lambda _socket: [],
            telemetry_publisher=lambda *_args: True,
        )
        runner.mosfet = mosfet

        runner._handle_snapshot(snapshot(None))

        self.assertEqual(mosfet.on_count, 0)
        self.assertEqual(runner.state, "off")

    def test_the_rail_and_the_wish_for_wheels_outlast_the_gamepad_by_a_minute(self):
        mosfet = FakeMosfet()
        times = iter([0.0, 59.0, 61.0])
        published = []
        runner = BatteryRunner(
            BatteryConfig(),
            telemetry_subscriber=lambda _socket: [],
            telemetry_publisher=lambda _socket, message: published.append(message) or True,
            clock=lambda: next(times),
        )
        runner.mosfet = mosfet

        runner._handle_snapshot(snapshot(None, gamepad_in_use=True))
        runner._handle_snapshot(snapshot(None))
        self.assertEqual(runner.state, "on")
        self.assertTrue(published[-1]["wheels_wanted"])

        runner._handle_snapshot(snapshot(None))
        self.assertEqual(runner.state, "off")
        self.assertEqual(runner.reason, "idle")
        self.assertFalse(published[-1]["wheels_wanted"])

    def test_turning_motor_rail_off_caches_last_fresh_battery(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            cache_path = os.path.join(tmpdir, "motor-battery.json")
            mosfet = FakeMosfet()
            times = iter([0.0, 61.0])
            runner = BatteryRunner(
                BatteryConfig(motor_battery_cache_path=cache_path),
                telemetry_subscriber=lambda _socket: [],
                telemetry_publisher=lambda *_args: True,
                clock=lambda: next(times),
            )
            runner.mosfet = mosfet
            runner._rail_on("test")
            runner._handle_snapshot(
                {
                    **snapshot(11.7, gamepad_in_use=True),
                    "motor_battery": {
                        "pack_voltage": 11.7,
                        "cell_voltage": 3.9,
                        "status": "ok",
                        "percent_estimate": 60,
                    },
                }
            )

            runner._handle_snapshot(snapshot(None))

            with open(cache_path) as file_obj:
                cached = json.load(file_obj)

        self.assertEqual(cached["reason"], "idle")
        self.assertEqual(cached["motor_battery"]["pack_voltage"], 11.7)
        self.assertEqual(cached["motor_battery"]["percent_estimate"], 60)

    def test_fresh_gamepad_source_turns_motor_rail_on_when_motion_telemetry_is_stale(self):
        mosfet = FakeMosfet()
        runner = BatteryRunner(
            BatteryConfig(),
            telemetry_subscriber=lambda _socket: [],
            telemetry_publisher=lambda *_args: True,
        )
        runner.mosfet = mosfet

        runner._handle_snapshot(snapshot(None, stale=True, gamepad_stale=False, gamepad_in_use=True))

        self.assertEqual(mosfet.off_count, 0)
        self.assertEqual(runner.state, "on")

    def test_motion_power_request_turns_motor_rail_on_without_gamepad(self):
        mosfet = FakeMosfet()
        runner = BatteryRunner(
            BatteryConfig(),
            telemetry_subscriber=lambda _socket: [],
            telemetry_publisher=lambda *_args: True,
        )
        runner.mosfet = mosfet

        runner._handle_snapshot(snapshot(None, motion_power_requested=True))

        self.assertEqual(mosfet.on_count, 1)
        self.assertEqual(runner.state, "on")
        self.assertEqual(runner.reason, "wheels_wanted")

    def test_nav_power_request_turns_motor_rail_on_without_gamepad(self):
        mosfet = FakeMosfet()
        runner = BatteryRunner(
            BatteryConfig(),
            telemetry_subscriber=lambda _socket: [],
            telemetry_publisher=lambda *_args: True,
        )
        runner.mosfet = mosfet

        runner._handle_snapshot(snapshot(None, nav_power_requested=True))

        self.assertEqual(mosfet.on_count, 1)
        self.assertEqual(runner.state, "on")
        self.assertEqual(runner.reason, "wheels_wanted")

    def test_stale_nav_source_does_not_turn_motor_rail_on(self):
        mosfet = FakeMosfet()
        runner = BatteryRunner(
            BatteryConfig(),
            telemetry_subscriber=lambda _socket: [],
            telemetry_publisher=lambda *_args: True,
        )
        runner.mosfet = mosfet

        runner._handle_snapshot(snapshot(None, nav_power_requested=True, nav_stale=True))

        self.assertEqual(mosfet.on_count, 0)
        self.assertEqual(runner.state, "off")

    def test_head_power_request_turns_motor_rail_on_without_gamepad(self):
        mosfet = FakeMosfet()
        runner = BatteryRunner(
            BatteryConfig(),
            telemetry_subscriber=lambda _socket: [],
            telemetry_publisher=lambda *_args: True,
        )
        runner.mosfet = mosfet

        runner._handle_snapshot(snapshot(None, head_power_requested=True, head_stale=True))
        self.assertEqual(runner.state, "off")

        runner._handle_snapshot(snapshot(None, head_power_requested=True))
        self.assertEqual(mosfet.on_count, 1)
        self.assertEqual(runner.state, "on")
        self.assertEqual(runner.reason, "head_wanted")
        self.assertFalse(runner.wheels_wanted)  # so the lidar stays off for a nod

    def test_a_pack_in_cutoff_is_not_powered_up_again_for_the_head(self):
        mosfet = FakeMosfet()
        runner = BatteryRunner(
            BatteryConfig(),
            telemetry_subscriber=lambda _socket: [],
            telemetry_publisher=lambda *_args: True,
        )
        runner.mosfet = mosfet
        runner.state = "low_battery_cutoff"

        runner._handle_snapshot(snapshot(None, head_power_requested=True))

        self.assertEqual(mosfet.on_count, 0)
        self.assertEqual(runner.state, "low_battery_cutoff")

    def test_stale_motion_source_does_not_turn_motor_rail_on(self):
        mosfet = FakeMosfet()
        runner = BatteryRunner(
            BatteryConfig(),
            telemetry_subscriber=lambda _socket: [],
            telemetry_publisher=lambda *_args: True,
            clock=lambda: 0.0,
        )
        runner.mosfet = mosfet

        runner._handle_snapshot(snapshot(None, motion_stale=True, motion_power_requested=True))

        self.assertEqual(mosfet.on_count, 0)
        self.assertEqual(runner.state, "off")

    def test_cached_stale_motor_battery_does_not_trigger_cutoff(self):
        mosfet = FakeMosfet()
        runner = BatteryRunner(
            BatteryConfig(low_voltage_cutoff=10.5),
            telemetry_subscriber=lambda _socket: [],
            telemetry_publisher=lambda *_args: True,
            clock=lambda: 0.0,
        )
        runner.mosfet = mosfet

        runner._handle_snapshot(
            {
                **snapshot(10.0, gamepad_in_use=True),
                "motor_battery": {
                    "pack_voltage": 10.0,
                    "status": "critical",
                    "stale": True,
                    "stale_reason": "idle",
                },
            }
        )

        self.assertEqual(runner.state, "on")
        self.assertIsNone(runner.last_pack_voltage)
        self.assertEqual(mosfet.off_count, 0)

    def test_fresh_gamepad_voltage_does_not_trigger_cutoff(self):
        mosfet = FakeMosfet()
        times = iter([0.0, 1.0, 3.1])
        runner = BatteryRunner(
            BatteryConfig(low_voltage_cutoff=10.5, low_voltage_seconds=2.0),
            telemetry_subscriber=lambda _socket: [],
            telemetry_publisher=lambda *_args: True,
            clock=lambda: next(times),
        )
        runner.mosfet = mosfet
        runner._rail_on("test")

        for _index in range(3):
            runner._handle_snapshot(
                snapshot(10.4, motion_stale=True, gamepad_stale=False, gamepad_in_use=True)
            )

        self.assertNotEqual(runner.state, "low_battery_cutoff")
        self.assertEqual(mosfet.off_count, 0)

    def test_cutoff_probes_rail_when_motion_requested(self):
        mosfet = FakeMosfet()
        runner = BatteryRunner(
            BatteryConfig(),
            telemetry_subscriber=lambda _socket: [],
            telemetry_publisher=lambda *_args: True,
            clock=lambda: 100.0,
        )
        runner.mosfet = mosfet
        runner.state = "low_battery_cutoff"

        runner._handle_snapshot(snapshot(None, gamepad_in_use=True, motion_power_requested=True))

        self.assertEqual(mosfet.on_count, 1)
        self.assertEqual(runner.state, "recovering")

    def test_recovery_restores_rail_when_voltage_healthy(self):
        mosfet = FakeMosfet()
        times = iter([100.0, 101.0])
        runner = BatteryRunner(
            BatteryConfig(low_voltage_cutoff=10.5, warning_voltage=10.8),
            telemetry_subscriber=lambda _socket: [],
            telemetry_publisher=lambda *_args: True,
            clock=lambda: next(times),
        )
        runner.mosfet = mosfet
        runner.state = "low_battery_cutoff"

        runner._handle_snapshot(snapshot(None, gamepad_in_use=True))
        runner._handle_snapshot(snapshot(11.0, gamepad_in_use=True))

        self.assertEqual(runner.state, "on")
        self.assertEqual(mosfet.off_count, 0)

    def test_recovery_stays_cutoff_when_voltage_still_low(self):
        mosfet = FakeMosfet()
        times = iter([100.0, 101.0])
        runner = BatteryRunner(
            BatteryConfig(low_voltage_cutoff=10.5, warning_voltage=10.8),
            telemetry_subscriber=lambda _socket: [],
            telemetry_publisher=lambda *_args: True,
            clock=lambda: next(times),
        )
        runner.mosfet = mosfet
        runner.state = "low_battery_cutoff"

        runner._handle_snapshot(snapshot(None, gamepad_in_use=True))
        runner._handle_snapshot(snapshot(10.6, gamepad_in_use=True))

        self.assertEqual(runner.state, "low_battery_cutoff")
        self.assertEqual(mosfet.off_count, 1)

    def test_recovery_probe_times_out_back_to_cutoff(self):
        mosfet = FakeMosfet()
        times = iter([100.0, 104.0])
        runner = BatteryRunner(
            BatteryConfig(recovery_probe_seconds=3.0),
            telemetry_subscriber=lambda _socket: [],
            telemetry_publisher=lambda *_args: True,
            clock=lambda: next(times),
        )
        runner.mosfet = mosfet
        runner.state = "low_battery_cutoff"

        runner._handle_snapshot(snapshot(None, gamepad_in_use=True))
        runner._handle_snapshot(snapshot(None, gamepad_in_use=True))

        self.assertEqual(runner.state, "low_battery_cutoff")
        self.assertEqual(mosfet.off_count, 1)

    def test_recovery_probe_rate_limited_after_failure(self):
        mosfet = FakeMosfet()
        times = iter([100.0, 101.0, 102.0])
        runner = BatteryRunner(
            BatteryConfig(low_voltage_cutoff=10.5, warning_voltage=10.8, recovery_retry_seconds=30.0),
            telemetry_subscriber=lambda _socket: [],
            telemetry_publisher=lambda *_args: True,
            clock=lambda: next(times),
        )
        runner.mosfet = mosfet
        runner.state = "low_battery_cutoff"

        runner._handle_snapshot(snapshot(None, gamepad_in_use=True))
        runner._handle_snapshot(snapshot(10.6, gamepad_in_use=True))
        runner._handle_snapshot(snapshot(None, gamepad_in_use=True))

        self.assertEqual(runner.state, "low_battery_cutoff")
        self.assertEqual(mosfet.on_count, 1)

    def test_last_critical_voltage_blocks_start(self):
        mosfet = FakeMosfet()
        runner = BatteryRunner(
            BatteryConfig(low_voltage_cutoff=10.5),
            telemetry_subscriber=lambda _socket: [],
            telemetry_publisher=lambda *_args: True,
        )
        runner.mosfet = mosfet
        runner.last_pack_voltage = 10.4

        runner._handle_snapshot(snapshot(None, gamepad_in_use=True))

        self.assertEqual(mosfet.on_count, 0)
        self.assertEqual(runner.state, "low_battery_cutoff")

    def test_readings_from_a_motor_board_running_down_do_not_lock_the_rail(self):
        mosfet = FakeMosfet()
        times = iter([0.0, 61.0, 62.0, 200.0])
        runner = BatteryRunner(
            BatteryConfig(low_voltage_cutoff=10.5),
            telemetry_subscriber=lambda _socket: [],
            telemetry_publisher=lambda *_args: True,
            clock=lambda: next(times),
        )
        runner.mosfet = mosfet
        runner._handle_snapshot(snapshot(None, gamepad_in_use=True))
        runner._handle_snapshot(snapshot(11.7))     # the pack, and then the rail goes off for want of use
        self.assertEqual(runner.state, "off")

        runner._handle_snapshot(snapshot(10.1))     # the board, with its power cut and running down
        runner._handle_snapshot(snapshot(None, head_power_requested=True))

        self.assertEqual(runner.state, "on")
        self.assertEqual(runner.last_pack_voltage, 11.7)
        self.assertEqual(mosfet.on_count, 2)

    def test_fresh_low_voltage_cuts_motor_rail_after_debounce(self):
        mosfet = FakeMosfet()
        times = iter([0.0, 1.0, 3.1])
        runner = BatteryRunner(
            BatteryConfig(low_voltage_cutoff=10.5, low_voltage_seconds=2.0),
            mosfet_factory=lambda *_args, **_kwargs: mosfet,
            telemetry_subscriber=lambda _socket: [],
            telemetry_publisher=lambda *_args: True,
            clock=lambda: next(times),
        )
        runner.mosfet = mosfet
        runner._rail_on("test")

        runner._handle_snapshot(snapshot(10.4, gamepad_in_use=True))
        self.assertEqual(runner.state, "warning")

        runner._handle_snapshot(snapshot(10.4, gamepad_in_use=True))
        self.assertEqual(runner.state, "warning")

        runner._handle_snapshot(snapshot(10.4, gamepad_in_use=True))
        self.assertEqual(runner.state, "low_battery_cutoff")
        self.assertEqual(mosfet.off_count, 1)

    def test_stale_voltage_does_not_cut_motor_rail(self):
        mosfet = FakeMosfet()
        runner = BatteryRunner(
            BatteryConfig(),
            mosfet_factory=lambda *_args, **_kwargs: mosfet,
            telemetry_subscriber=lambda _socket: [],
            telemetry_publisher=lambda *_args: True,
            clock=lambda: 10.0,
        )
        runner.mosfet = mosfet
        runner._rail_on("test")

        runner._handle_snapshot(snapshot(10.0, stale=True, gamepad_stale=False, gamepad_in_use=True))

        self.assertEqual(runner.state, "on")
        self.assertEqual(mosfet.off_count, 0)

    def test_pending_cutoff_survives_stale_telemetry_gap(self):
        # Telemetry flapping stale/fresh while the pack sits below cutoff must
        # not restart the debounce and postpone the cutoff indefinitely.
        mosfet = FakeMosfet()
        times = iter([0.0, 3.0, 3.1])
        runner = BatteryRunner(
            BatteryConfig(low_voltage_cutoff=10.5, low_voltage_seconds=2.0),
            mosfet_factory=lambda *_args, **_kwargs: mosfet,
            telemetry_subscriber=lambda _socket: [],
            telemetry_publisher=lambda *_args: True,
            clock=lambda: next(times),
        )
        runner.mosfet = mosfet
        runner._rail_on("test")

        runner._handle_snapshot(snapshot(10.4, gamepad_in_use=True))
        runner._handle_snapshot(snapshot(10.4, stale=True, gamepad_stale=False, gamepad_in_use=True))
        runner._handle_snapshot(snapshot(10.4, gamepad_in_use=True))

        self.assertEqual(runner.state, "low_battery_cutoff")
        self.assertEqual(mosfet.off_count, 1)

    def test_cutoff_logs_periodic_reminder(self):
        times = iter([30.0, 59.0, 60.0])
        runner = BatteryRunner(
            BatteryConfig(cutoff_log_interval=30.0),
            telemetry_subscriber=lambda _socket: [],
            telemetry_publisher=lambda *_args: True,
            clock=lambda: next(times),
        )
        runner.state = "low_battery_cutoff"
        runner.last_pack_voltage = 10.7

        logger = logging.getLogger("robot-battery")
        disabled = logger.disabled
        logger.disabled = False
        try:
            with self.assertLogs("robot-battery", level="WARNING") as logs:
                runner._handle_snapshot({})
                runner._handle_snapshot({})
                runner._handle_snapshot({})
        finally:
            logger.disabled = disabled

        self.assertEqual(len(logs.output), 2)
        self.assertIn("motor LiPo discharged", logs.output[0])

    def test_motion_power_hold_keeps_rail_on_after_request_clears(self):
        mosfet = FakeMosfet()
        times = iter([0.0, 1.0])
        runner = BatteryRunner(
            BatteryConfig(motion_power_hold_seconds=5.0),
            telemetry_subscriber=lambda _socket: [],
            telemetry_publisher=lambda *_args: True,
            clock=lambda: next(times),
        )
        runner.mosfet = mosfet

        runner._handle_snapshot(snapshot(None, motion_power_requested=True))
        runner._handle_snapshot(snapshot(None, motion_power_requested=False))

        self.assertEqual(runner.state, "on")
        self.assertEqual(mosfet.off_count, 0)

    def test_motion_power_hold_expires_and_turns_rail_off(self):
        mosfet = FakeMosfet()
        times = iter([0.0, 6.0])
        runner = BatteryRunner(
            BatteryConfig(motion_power_hold_seconds=5.0),
            telemetry_subscriber=lambda _socket: [],
            telemetry_publisher=lambda *_args: True,
            clock=lambda: next(times),
        )
        runner.mosfet = mosfet

        runner._handle_snapshot(snapshot(None, motion_power_requested=True))
        runner._handle_snapshot(snapshot(None, motion_power_requested=False))

        self.assertEqual(runner.state, "off")
        self.assertEqual(runner.reason, "idle")
        self.assertEqual(mosfet.off_count, 1)

    def test_low_battery_cutoff_overrides_motion_power_hold(self):
        mosfet = FakeMosfet()
        times = iter([0.0, 1.0, 1.1, 3.2])
        runner = BatteryRunner(
            BatteryConfig(motion_power_hold_seconds=10.0, low_voltage_cutoff=10.5, low_voltage_seconds=2.0),
            telemetry_subscriber=lambda _socket: [],
            telemetry_publisher=lambda *_args: True,
            clock=lambda: next(times),
        )
        runner.mosfet = mosfet

        runner._handle_snapshot(snapshot(None, motion_power_requested=True))
        runner._handle_snapshot(snapshot(10.4, motion_power_requested=True))
        runner._handle_snapshot(snapshot(10.4, motion_power_requested=True))
        runner._handle_snapshot(snapshot(10.4, motion_power_requested=True))

        self.assertEqual(runner.state, "low_battery_cutoff")
        self.assertEqual(mosfet.off_count, 1)

    def test_warning_voltage_does_not_cut_motor_rail(self):
        runner = BatteryRunner(
            BatteryConfig(low_voltage_cutoff=10.5, warning_voltage=10.8),
            telemetry_subscriber=lambda _socket: [],
            telemetry_publisher=lambda *_args: True,
            clock=lambda: 0.0,
        )
        runner._rail_on("test")

        runner._handle_snapshot(snapshot(10.6, gamepad_in_use=True))

        self.assertEqual(runner.state, "warning")
        self.assertEqual(runner.reason, "low_battery_warning")


if __name__ == "__main__":
    unittest.main()
