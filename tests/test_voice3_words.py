import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(__file__))
sys.path.insert(0, os.path.join(ROOT, "src"))

from voice3.words import is_acknowledgement, is_stop


class WordsTest(unittest.TestCase):
    def test_a_stop_phrase_give_or_take_fillers(self):
        for text in ("Stop.", "Okay, Bloop, stop!", "Stop, stop, stop.", "Stop-", "Please don’t move.",
                     "Arrête!", "Arrête-toi, s'il te plaît.", "Ne bouge plus."):
            self.assertTrue(is_stop(text), text)

    def test_stop_inside_a_longer_sentence_is_not_a_stop(self):
        for text in ("Can you stop by the kitchen?", "Stop talking.", "Don't stop.", "Okay.", "", "..."):
            self.assertFalse(is_stop(text), text)

    def test_acknowledgements_one_or_several(self):
        for text in ("Mm-hmm.", "Okay", "Yeah.", "Right.", "Uh-huh.", "I see.", "Okay, yeah.", "Right, I see, okay.",
                     "Oui.", "D'accord.", "D’accord, oui."):
            self.assertTrue(is_acknowledgement(text), text)

    def test_more_than_an_acknowledgement(self):
        for text in ("Okay, go to the kitchen.", "Why?", "I see a cat.", "Yeah, but why?", "Stop.", "Wait.", "", "..."):
            self.assertFalse(is_acknowledgement(text), text)


if __name__ == "__main__":
    unittest.main()
