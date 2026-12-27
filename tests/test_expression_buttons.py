import re
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from control.expression_buttons import EXPRESSIONS, REACTIONS, ExpressionButtons
from drivers.controller import ControllerState

FIRMWARE = (ROOT / "firmware/eyes/src/expressions.cpp").read_text()


class ExpressionButtonsTest(unittest.TestCase):
    def setUp(self):
        self.buttons = ExpressionButtons()
        self.now = 0.0

    def press(self, button, seconds):
        """Holds a button, lets go, and returns every command that came out."""
        commands = []
        for _ in range(round(seconds / 0.05)):
            commands.append(self.buttons.update(ControllerState(**{button: True}), self.now))
            self.now += 0.05
        commands.append(self.buttons.update(ControllerState(), self.now))
        self.now += 0.05
        return [command for command in commands if command]

    def test_a_tap_shows_one_expression_from_the_buttons_group(self):
        for button, group in EXPRESSIONS.items():
            commands = self.press(button, 0.1)
            self.assertEqual(len(commands), 1)
            self.assertIn(commands[0], group)

    def test_holding_plays_the_reaction_once_and_changes_nothing_on_release(self):
        for button, reaction in REACTIONS.items():
            self.assertEqual(self.press(button, 2), [reaction])

    def test_tapping_reaches_the_whole_group_and_never_repeats(self):
        shown = [self.press("b", 0.1)[0] for _ in range(200)]
        self.assertEqual(set(shown), set(EXPRESSIONS["b"]))
        for before, after in zip(shown, shown[1:]):
            self.assertNotEqual(before, after)

    def test_options_goes_back_to_neutral_once_per_press(self):
        self.assertEqual(self.press("start", 1), ["neutral"])
        self.assertEqual(self.press("start", 0.1), ["neutral"])

    def test_a_second_button_waits_for_the_first(self):
        self.buttons.update(ControllerState(a=True), 0.0)
        self.assertIsNone(self.buttons.update(ControllerState(a=True, b=True), 0.1))
        self.assertIn(self.buttons.update(ControllerState(b=True), 0.15), EXPRESSIONS["a"])
        self.buttons.update(ControllerState(b=True), 0.2)
        self.assertIn(self.buttons.update(ControllerState(), 0.3), EXPRESSIONS["b"])

    def test_the_buttons_cover_everything_the_eyes_can_do(self):
        expressions = re.findall(r'^  \{"(\w+)",$', FIRMWARE, re.MULTILINE)
        reactions = re.findall(r'^  \{"(\w+)", [\d.]+\},$', FIRMWARE, re.MULTILINE)
        on_buttons = [name for group in EXPRESSIONS.values() for name in group]
        self.assertEqual(sorted(on_buttons + ["neutral"]), sorted(expressions))
        self.assertEqual(sorted(REACTIONS.values()), sorted(reactions))


if __name__ == "__main__":
    unittest.main()
