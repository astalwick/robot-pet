"""Turns the controller's buttons into commands for Bloop's eyes, see docs/eyes.md.

Tapping a face button shows a random expression from its group. Holding it plays a reaction instead.
Options goes back to neutral.
"""

import random

HOLD_SECONDS = 0.25

# The PS5 controller's names for a, b, y and x are cross, circle, triangle and square.
EXPRESSIONS = {
    "a": ["happy", "excited", "laughing", "loving", "playful", "proud"],
    "b": ["angry", "annoyed", "suspicious", "bored"],
    "y": ["curious", "listening", "thinking", "confused", "surprised"],
    "x": ["sad", "scared", "embarrassed", "pleading", "sleepy"],
}
REACTIONS = {"a": "yes", "b": "no", "y": "celebrate", "x": "dizzy"}


class ExpressionButtons:
    def __init__(self) -> None:
        self.held_button = None
        self.held_since = 0.0
        self.reaction_played = False
        self.start_was_pressed = False
        self.last_expression = {}  # per button, so it never picks the same one twice in a row

    def update(self, state, now: float) -> str | None:
        """Call this on every loop. Returns a command when there is one to send."""
        start_just_pressed = state.start and not self.start_was_pressed  # start is Options on the PS5 controller
        self.start_was_pressed = state.start
        if start_just_pressed:
            return "neutral"

        if self.held_button is None:
            for button in EXPRESSIONS:
                if getattr(state, button):
                    self.held_button = button
                    self.held_since = now
                    self.reaction_played = False
                    break
            return None

        button = self.held_button
        if getattr(state, button):
            if self.reaction_played or now - self.held_since < HOLD_SECONDS:
                return None
            self.reaction_played = True
            return REACTIONS[button]

        self.held_button = None
        if self.reaction_played:
            return None
        choices = [name for name in EXPRESSIONS[button] if name != self.last_expression.get(button)]
        self.last_expression[button] = random.choice(choices)
        return self.last_expression[button]
