import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(__file__))
sys.path.insert(0, os.path.join(ROOT, "src"))

from voice3.words import is_acknowledgement, is_broken_off, is_only_stop, is_stop


class WordsTest(unittest.TestCase):
    def test_a_stop_phrase_give_or_take_fillers(self):
        for text in ("Stop.", "Okay, Bloop, stop!", "Stop, stop, stop.", "Stop-", "Please don’t move.",
                     "Arrête!", "Arrête-toi, s'il te plaît.", "Ne bouge plus."):
            self.assertTrue(is_stop(text), text)

    def test_a_stop_among_other_things_said(self):
        for text in ("Whoa, stop!", "Stop! You'll hit the chair.", "Stop, and go to the kitchen instead.",
                     "Wait, stop right there.", "Go forward. No, stop!"):
            self.assertTrue(is_stop(text), text)
            self.assertFalse(is_only_stop(text), text)

    def test_a_stop_and_nothing_else(self):
        for text in ("Stop.", "Okay, Bloop, stop!", "Stop, stop, stop.", "Stop. Stop it!", "No, no, stop.", "No stop.",
                     "Arrête-toi, s'il te plaît."):
            self.assertTrue(is_only_stop(text), text)

    def test_stop_inside_a_clause_is_not_a_stop(self):
        for text in ("Can you stop by the kitchen?", "Stop talking.", "Don't stop.", "Please don't stop until you get there.",
                     "He should stop doing that, honestly.", "Okay.", "", "..."):
            self.assertFalse(is_stop(text), text)
            self.assertFalse(is_only_stop(text), text)

    def test_acknowledgements_one_or_several(self):
        for text in ("Mm-hmm.", "Okay", "Yeah.", "Right.", "Uh-huh.", "I see.", "Okay, yeah.", "Right, I see, okay.",
                     "Oui.", "D'accord.", "D’accord, oui."):
            self.assertTrue(is_acknowledgement(text), text)

    def test_more_than_an_acknowledgement(self):
        for text in ("Okay, go to the kitchen.", "Why?", "I see a cat.", "Yeah, but why?", "Stop.", "Wait.", "", "..."):
            self.assertFalse(is_acknowledgement(text), text)

    def test_words_that_said_nothing_are_broken_off(self):
        for text in ("S-", "Uh- And-", "Um.", "Euh…", "Wh—", "Uh, and..."):
            self.assertTrue(is_broken_off(text), text)

    def test_a_sentence_cut_short_is_not_broken_off(self):
        for text in ("Go to the kit-", "Uh, what?", "Mm-hmm.", "No.", "Yes...", "Go to the...", "Can you...", "He felt..."):
            self.assertFalse(is_broken_off(text), text)


if __name__ == "__main__":
    unittest.main()
