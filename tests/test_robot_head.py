import logging
import os
import socket
import sys
import tempfile
import threading
import unittest

ROOT = os.path.dirname(os.path.dirname(__file__))
sys.path.insert(0, os.path.join(ROOT, "src"))
sys.path.insert(0, os.path.join(ROOT, "tests"))

from drivers.head import COAST, MIDDLE, STEPS_PER_DEGREE, HeadDriver
from robot_head import FOLLOW_SECONDS, GLANCE_SECONDS, HEAD_MOVES, HOLD_SECONDS, LONGEST_HOLD, POWER_SECONDS, STEER_SECONDS, Head, serve
from telemetry.socket_client import send_voice_command
from test_head import FakePort, steps

logging.getLogger("robot-head").disabled = True
logging.getLogger("head").disabled = True


class HeadTest(unittest.TestCase):
    """The real service and the real driver, with three fake servos and a clock the test moves."""

    def setUp(self):
        self.port = FakePort()
        driver = HeadDriver()
        driver.port = self.port
        self.now = 100.0
        self.power_arrives_at = None
        self.servos_waking = False
        self.reports = []
        self.head = Head(driver, publish=self.publish, clock=lambda: self.now, sleep=self.sleep)

    def publish(self, _socket, message):
        self.reports.append(message)
        return True

    def sleep(self, seconds):
        self.now += seconds
        if self.servos_waking and not self.port.silent:     # a moment after they first answered
            self.port.positions = {1: MIDDLE, 2: MIDDLE, 3: MIDDLE}
        if self.power_arrives_at and self.now >= self.power_arrives_at:
            self.port.silent = set()

    def look(self, left, up):
        return self.head.answer(b'{"look": [%d, %d]}' % (left, up))

    def express(self, name):
        return self.head.answer(b'{"cmd": "%s"}' % name.encode())

    def follow(self, left, up):
        return self.head.answer(b'{"follow": [%d, %d]}' % (left, up))

    def steer(self, *directions):
        return self.head.answer(b'{"steer": [%d, %d, %d]}' % directions)

    def aim(self):
        """Where the servos were last told to go, as pan, roll and tilt in whole degrees."""
        return [round((self.port.targets.get(servo, MIDDLE) - MIDDLE) / STEPS_PER_DEGREE) for servo in (1, 2, 3)]

    def arrive(self):
        self.now = max(self.now, self.head.move_ends_at)
        self.port.positions.update(self.port.targets)

    def play(self):
        """Let the head finish what it began, and return each pose it went through."""
        poses = [self.aim()]
        while self.head.leans:
            self.arrive()
            self.head.tick()
            poses.append(self.aim())
        self.arrive()
        return poses

    def test_a_look_points_the_head_and_says_how_long_it_takes(self):
        self.assertEqual(self.look(30, -10), {"ok": True, "left": 30, "up": -10, "roll": 0, "seconds": 0.6})
        self.assertEqual(self.port.targets, {1: steps(-30), 3: steps(-10)})     # the roll had nowhere to go
        self.now += 0.4
        self.assertEqual(self.look(30, -10)["seconds"], 0.2)

    def test_a_look_to_where_the_head_already_points_moves_nothing(self):
        self.look(30, -10)
        self.arrive()
        packets = self.port.packets
        self.assertEqual(self.look(31, -9), {"ok": True, "left": 30, "up": -10, "roll": 0, "seconds": 0.0})
        self.assertEqual(self.port.packets, packets)

    def test_a_look_never_goes_past_a_joint_s_limit(self):
        self.assertEqual(self.look(-200, 90), {"ok": True, "left": -120, "up": 65, "roll": 0, "seconds": 2.1})

    def test_a_third_number_rolls_the_head_and_a_look_without_one_levels_it(self):
        self.assertEqual(self.head.answer(b'{"look": [0, 0, 15]}'), {"ok": True, "left": 0, "up": 0, "roll": 15, "seconds": 0.35})
        self.assertEqual(self.port.targets, {2: steps(15)})
        self.arrive()
        self.assertEqual(self.head.answer(b'{"look": [0, 0, 40]}')["roll"], 25)     # as far as the joint goes
        self.arrive()
        self.assertEqual(self.look(0, 0)["roll"], 0)

    def test_a_look_waits_for_the_servos_to_be_powered_and_asks_for_the_power(self):
        self.port.silent = {1, 2, 3}
        self.power_arrives_at = self.now + 1
        self.assertTrue(self.look(30, 0)["ok"])
        self.assertTrue(self.reports and all(report["power_requested"] for report in self.reports))
        self.assertEqual(self.aim(), [-30, 0, 0])

    def test_servos_that_have_only_just_woken_are_not_believed_until_their_readings_agree(self):
        self.port.silent = {1, 2, 3}
        self.port.positions = {1: 398, 2: 0, 3: 485}    # what the real ones said as they woke, with the head level
        self.power_arrives_at = self.now + 1
        self.servos_waking = True
        self.assertEqual(self.look(30, 0), {"ok": True, "left": 30, "up": 0, "roll": 0, "seconds": 0.6})
        self.assertEqual(self.port.targets, {1: steps(-30)})    # the roll and the tilt had nowhere to go

    def test_without_power_a_look_fails_and_the_power_is_let_go(self):
        self.port.silent = {1, 2, 3}
        started = self.now
        self.assertEqual(self.look(30, 0), {"ok": False, "error": "the head's servos aren't answering"})
        self.assertAlmostEqual(self.now - started, POWER_SECONDS, delta=0.1)
        self.head.report()
        self.assertFalse(self.reports[-1]["power_requested"])

    def test_yes_nods_twice_and_no_shakes_once_each_by_an_amount_that_varies(self):
        nods = set()
        for _ in range(20):
            self.assertEqual(self.express("yes"), {"ok": True})
            down, level, again, back = self.play()
            self.assertEqual((level, back, again), ([0, 0, 0], [0, 0, 0], down))
            self.assertTrue(-16 <= down[2] <= -10 and down[:2] == [0, 0], down)
            nods.add(down[2])
        self.assertGreater(len(nods), 1)

        sides = set()
        for _ in range(20):
            self.express("no")
            one_way, other_way, back = self.play()
            self.assertEqual((other_way, back), ([-one_way[0], 0, 0], [0, 0, 0]))
            self.assertTrue(15 <= abs(one_way[0]) <= 25, one_way)
            sides.add(one_way[0] > 0)
        self.assertEqual(sides, {True, False})

    def test_each_expression_in_the_table_leans_the_head_its_own_way_and_holds_it(self):
        signs = {"cock": (1, None), "hang": (2, -1), "lift": (2, 1)}     # the joint, and which way
        for name, (move, least, most) in HEAD_MOVES.items():
            if move not in signs:
                continue
            with self.subTest(name):
                joint, way = signs[move]
                self.express("neutral")     # from level: a joint with only a few degrees to go would be left alone
                self.play()
                self.express(name)
                [pose] = self.play()
                self.assertTrue(least - 1 <= abs(pose[joint]) <= most + 1, pose)
                self.assertTrue(way is None or pose[joint] * way > 0, pose)
                self.assertEqual([angle for index, angle in enumerate(pose) if index != joint], [0, 0])

    def test_an_expression_leans_from_where_the_head_looks_and_any_other_expression_levels_it_there(self):
        self.look(40, 10)
        self.arrive()
        self.express("sad")
        [(pan, roll, tilt)] = self.play()
        self.assertEqual((pan, roll), (-40, 0))
        self.assertTrue(-10 <= tilt <= -2, tilt)
        self.express("happy")
        self.assertEqual(self.play(), [[-40, 0, 10]])
        self.assertEqual(self.look(40, 10)["seconds"], 0.0)

    def test_an_expression_that_only_wants_the_head_level_asks_for_no_power_when_it_is(self):
        for moved_first in (False, True):
            with self.subTest(moved_first=moved_first):
                if moved_first:
                    self.look(40, 10)
                    self.arrive()
                packets = self.port.packets
                look_until = self.head.look_until
                self.assertEqual(self.express("happy"), {"ok": True})
                self.assertEqual((self.port.packets, self.head.look_until), (packets, look_until))
                self.assertEqual(self.head.busy(), moved_first)     # only the look has the head, if there was one

    def test_the_gamepad_wins_and_what_was_under_way_is_dropped(self):
        self.express("yes")
        self.assertEqual(self.steer(1, 0, 0), {"ok": True})
        self.assertEqual(self.head.leans, [])
        self.assertEqual(self.port.targets[1], steps(120))
        self.assertEqual(self.look(30, 0), {"ok": False, "error": "the gamepad is moving the head"})
        self.assertEqual(self.express("sad"), {"ok": False, "error": "the gamepad is moving the head"})

    def test_after_the_gamepad_the_head_stays_where_it_was_left_until_something_moves_it(self):
        self.steer(1, 0, 0)
        self.port.positions[1] = steps(50)
        self.steer(0, 0, 0)
        self.port.positions[1] = steps(50) + COAST
        packets = self.port.packets
        self.express("happy")       # the head has no part in this one
        self.assertEqual(self.port.packets, packets)
        self.assertEqual(self.head.answer(b'{"look": [null, 20]}')["left"], -53)    # it reads where it was left
        self.assertEqual(self.aim(), [53, 0, 20])
        self.arrive()
        self.express("sad")
        [(pan, _roll, tilt)] = self.play()
        self.assertEqual(pan, 53)
        self.assertLess(tilt, 20)
        self.assertEqual(self.look(0, 0)["left"], 0)
        self.assertEqual(self.aim()[0], 0)      # the tilt may have too little left to go to move for

    def test_a_gamepad_that_goes_quiet_mid_move_stops_the_joint_and_frees_the_head(self):
        self.steer(1, 0, 0)
        self.port.positions[1] = steps(20)
        self.now += STEER_SECONDS / 2
        self.steer(1, 0, 0)     # still held
        self.now += STEER_SECONDS / 2
        self.head.tick()
        self.assertEqual(self.port.targets[1], steps(120))
        self.now += STEER_SECONDS
        self.head.tick()
        self.assertEqual(self.port.targets[1], steps(20) + COAST)
        self.assertTrue(self.look(0, 0)["ok"])

    def test_a_stop_the_servos_missed_is_sent_again(self):
        self.steer(1, 0, 0)
        self.port.silent = {1}
        self.steer(0, 0, 0)
        self.port.silent = set()
        self.head.tick()
        self.assertEqual(self.port.targets[1], MIDDLE + COAST)

    def test_a_look_or_an_expression_can_say_how_long_its_pose_is_held(self):
        self.head.answer(b'{"look": [30, 0], "for_seconds": 5}')
        self.arrive()
        self.now += 4
        self.head.tick()
        self.assertEqual(self.aim(), [-30, 0, 0])
        self.now += 1
        self.head.tick()
        self.assertEqual(self.aim(), [0, 0, 0])

        self.arrive()
        self.head.answer(b'{"look": [30, 0]}')
        self.arrive()
        self.now += HOLD_SECONDS - 1
        self.head.answer(b'{"look": [30, 0], "for_seconds": 5}')        # where it points already, and held from now
        self.head.answer(b'{"cmd": "happy", "for_seconds": 1}')         # the head has no part in this one
        self.now += 4
        self.head.tick()
        self.assertEqual(self.aim(), [-30, 0, 0])
        self.now += 1
        self.head.tick()
        self.assertEqual(self.aim(), [0, 0, 0])

        self.arrive()
        self.head.answer(b'{"cmd": "sad", "for_seconds": 100000}')     # never longer than the longest hold
        self.arrive()
        self.now += LONGEST_HOLD - 1
        self.head.tick()
        self.assertNotEqual(self.aim(), [0, 0, 0])
        self.now += 1
        self.head.tick()
        self.assertEqual(self.aim(), [0, 0, 0])

    def test_a_pose_is_held_for_a_while_then_the_head_goes_level_and_lets_the_power_go(self):
        self.look(30, 0)
        self.arrive()
        self.express("sad")
        self.arrive()
        self.now += HOLD_SECONDS - 1
        self.head.tick()
        self.assertTrue(self.reports[-1]["power_requested"])
        self.assertNotEqual(self.aim(), [0, 0, 0])

        self.now += 1
        self.head.tick()
        self.assertEqual(self.aim(), [0, 0, 0])
        self.head.report()
        self.assertTrue(self.reports[-1]["power_requested"])    # until it is there
        self.assertTrue(self.reports[-1]["moving"])
        self.arrive()
        self.head.tick()
        self.head.report()
        self.assertEqual((self.reports[-1]["power_requested"], self.reports[-1]["pointing"]), (False, [0, 0, 0]))
        self.assertFalse(self.reports[-1]["moving"])

        packets = self.port.packets
        self.assertEqual(self.look(0, 0), {"ok": True, "left": 0, "up": 0, "roll": 0, "seconds": 0.0})    # no power needed
        self.assertEqual(self.port.packets, packets)
        self.assertFalse(self.head.busy())

    def test_the_head_follows_a_direction_and_keeps_its_power_while_it_does(self):
        self.assertEqual(self.follow(40, 20), {"ok": True, "left": 40, "up": 20, "seconds": 0.77, "following": True})
        self.arrive()
        self.assertEqual(self.follow(42, 21), {"ok": True, "left": 40, "up": 20, "seconds": 0.0, "following": True})   # too little to move for
        self.assertEqual(self.follow(10, 20)["left"], 10)
        self.assertEqual(self.aim(), [-10, 0, 20])
        self.arrive()
        self.now += FOLLOW_SECONDS - 1
        self.head.tick()
        self.head.report()
        self.assertTrue(self.reports[-1]["power_requested"])

    def test_following_something_past_a_joints_limit_goes_to_the_limit_and_rests_there(self):
        self.assertEqual(self.follow(-170, 80)["left"], -120)
        self.arrive()
        self.assertEqual(self.follow(-170, 80), {"ok": True, "left": -120, "up": 65, "seconds": 0.0, "following": True})

    def test_a_look_wins_over_following_for_a_few_seconds_then_the_head_follows_again(self):
        self.follow(40, 20)
        self.arrive()
        self.look(-60, 0)
        self.assertEqual(self.aim(), [60, 0, 0])
        self.assertEqual(self.follow(30, 20), {"ok": True, "left": -60, "up": 0, "seconds": 1.77, "following": False})  # noted, and the look stays
        self.port.positions.update(self.port.targets)
        self.now += GLANCE_SECONDS - 1
        self.follow(30, 20)
        self.head.tick()
        self.assertEqual(self.aim(), [60, 0, 0])
        self.now += 1
        self.head.tick()
        self.assertEqual(self.aim(), [-30, 0, 20])

        self.arrive()
        self.head.answer(b'{"look": [0, 0], "for_seconds": 20}')    # a look that says how long is held that long
        self.arrive()
        self.now += 19
        self.follow(30, 20)
        self.head.tick()
        self.assertEqual(self.aim(), [0, 0, 0])
        self.now += 1
        self.head.tick()
        self.assertEqual(self.aim(), [-30, 0, 20])

    def test_a_look_keeps_the_head_for_as_long_as_whoever_follows_says_to_keep_it(self):
        self.follow(40, 20)
        self.arrive()
        self.look(-60, 0)
        self.port.positions.update(self.port.targets)
        for _second in range(30):   # far longer than a glance
            self.now += 1
            self.head.answer(b'{"follow": [30, 20], "keep_look": true}')
            self.head.tick()
        self.assertEqual(self.aim(), [60, 0, 0])
        self.now += GLANCE_SECONDS - 1
        self.follow(30, 20)         # no longer kept, so it lasts one glance more
        self.head.tick()
        self.assertEqual(self.aim(), [60, 0, 0])
        self.now += 1
        self.head.tick()
        self.assertEqual(self.aim(), [-30, 0, 20])

    def test_an_expression_leans_the_head_and_it_goes_on_following_under_the_lean(self):
        self.follow(40, 20)
        self.arrive()
        self.express("sad")
        pan, roll, tilt = self.aim()
        self.assertEqual((pan, roll), (-40, 0))
        self.assertLess(tilt, 20)
        self.arrive()
        self.assertFalse(self.follow(-10, 30)["following"])     # the one it follows has moved, and the head goes there still hanging
        self.assertEqual(self.aim()[:2], [10, 0])
        self.assertAlmostEqual(self.aim()[2], tilt + 10, delta=1)   # each is rounded to a whole degree
        self.arrive()
        self.express("happy")   # no lean in this one
        self.assertEqual(self.aim(), [10, 0, 30])

    def test_a_nod_goes_on_around_what_the_head_follows(self):
        self.follow(40, 20)
        self.arrive()
        self.express("yes")
        down, level, again, back = self.play()
        self.assertEqual((level, back, again), ([-40, 0, 20], [-40, 0, 20], down))
        self.assertEqual(down[:2], [-40, 0])
        self.assertLess(down[2], 20)

    def test_a_look_with_no_direction_only_rolls_the_head_and_it_goes_on_following(self):
        self.follow(40, 20)
        self.arrive()
        rolled = self.head.answer(b'{"look": [null, null, 15]}')
        self.assertEqual(rolled, {"ok": True, "left": 40, "up": 20, "roll": 15, "seconds": 0.35})
        self.arrive()
        self.follow(0, 20)
        self.assertEqual(self.aim(), [0, 15, 20])
        self.arrive()
        self.now += GLANCE_SECONDS - 2
        self.follow(0, 20)
        self.now += 1
        self.head.tick()
        self.assertEqual(self.aim(), [0, 0, 20])    # the roll's time is up

    def test_following_ends_when_it_is_told_to_or_whoever_asked_goes_quiet(self):
        self.follow(40, 20)
        self.arrive()
        self.assertEqual(self.head.answer(b'{"follow": null}'), {"ok": True})
        self.head.tick()
        self.assertEqual(self.aim(), [0, 0, 0])
        self.arrive()
        self.head.tick()
        self.head.report()
        self.assertFalse(self.reports[-1]["power_requested"])

        self.follow(40, 20)
        self.arrive()
        self.head.answer(b'{"look": [-60, 0], "for_seconds": 20}')
        self.arrive()
        self.now += FOLLOW_SECONDS
        self.head.tick()
        self.assertEqual(self.aim(), [60, 0, 0])    # the look still has its time
        self.now += 20
        self.head.tick()
        self.assertEqual(self.aim(), [0, 0, 0])     # and with nothing to follow, the head goes level

        self.arrive()
        self.follow(40, 20)
        self.arrive()
        self.now += FOLLOW_SECONDS
        self.head.tick()
        self.assertEqual(self.aim(), [0, 0, 0])

    def test_the_gamepad_wins_over_following_and_the_next_word_of_it_takes_the_head_back(self):
        self.follow(40, 20)
        self.arrive()
        self.steer(1, 0, 0)
        self.assertEqual(self.follow(40, 20), {"ok": False, "error": "the gamepad is moving the head"})
        self.steer(0, 0, 0)
        self.port.positions[1] = self.port.targets[1] = MIDDLE + round(90 * STEPS_PER_DEGREE)
        self.assertEqual(self.follow(40, 20)["left"], 40)
        self.assertEqual(self.aim(), [-40, 0, 20])

    def test_without_power_following_fails_and_is_given_up(self):
        self.port.silent = {1, 2, 3}
        self.assertEqual(self.follow(40, 20), {"ok": False, "error": "the head's servos aren't answering"})
        self.head.report()
        self.assertFalse(self.reports[-1]["power_requested"])

    def test_servos_that_stop_answering_mid_gesture_end_it_and_the_next_look_starts_afresh(self):
        self.express("yes")
        self.port.silent = {1, 2, 3}
        self.arrive()
        self.head.tick()
        self.assertEqual((self.head.leans, self.head.pointing, self.head.busy()), ([], None, False))
        self.port.silent = set()
        self.assertTrue(self.look(0, 0)["ok"])
        self.assertEqual(self.aim(), [0, 0, 0])

    def test_a_line_that_makes_no_sense_is_refused(self):
        for line in (b"", b"nonsense\n", b'{"look": [1]}\n', b'{"look": "left"}\n', b"[1, 2]\n", b"{}\n"):
            with self.subTest(line):
                self.assertIn("expected a line like", self.head.answer(line)["error"])

    def test_the_socket_answers_each_program_in_turn(self):
        self.head.clock = lambda: 100.0
        with tempfile.TemporaryDirectory() as folder:
            path = folder + "/head.sock"
            server = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)  # the thread keeps using it
            server.bind(path)
            server.listen()
            threading.Thread(target=serve, args=(self.head, server), daemon=True).start()
            self.assertEqual(send_voice_command(path, {"look": [30, -10]})["left"], 30)
            self.assertEqual(send_voice_command(path, {"cmd": "curious"}), {"ok": True})
            self.assertFalse(send_voice_command(path, {"nope": 1})["ok"])


if __name__ == "__main__":
    unittest.main()
