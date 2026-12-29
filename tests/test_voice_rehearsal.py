import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

from voice_rehearsal import read_scene


class SceneTests(unittest.TestCase):
    def test_a_scene_is_its_lines_without_the_comments(self):
        scene = Path(self.enterContext(tempfile.TemporaryDirectory())) / "scene.txt"
        scene.write_text("# A trip.\ntrip takes 40\n\nsay Go to the kitchen.\n  wait arrived\n")
        self.assertEqual(read_scene(scene), ["trip takes 40", "say Go to the kitchen.", "wait arrived"])

        scene.write_text("say Hello.\nshout Hello!\n")
        with self.assertRaisesRegex(SystemExit, "shout Hello!"):
            read_scene(scene)


if __name__ == "__main__":
    unittest.main()
