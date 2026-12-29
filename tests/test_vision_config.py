import os
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(__file__))
sys.path.insert(0, os.path.join(ROOT, "src"))

from config.vision import (
    MAX_DETECTION_MAX_WIDTH,
    MAX_DETECTION_RATE_HZ,
    MIN_DETECTION_MAX_WIDTH,
    MIN_DETECTION_RATE_HZ,
    VisionConfig,
    VisionConfigError,
    load_vision_config,
    save_vision_config,
)


class VisionConfigTest(unittest.TestCase):
    def test_missing_file_uses_defaults(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            config = load_vision_config(os.path.join(tmpdir, "missing.json"))

        self.assertEqual(config, VisionConfig())

    def test_save_and_load_round_trip(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            path = os.path.join(tmpdir, "vision.json")
            save_vision_config(
                VisionConfig(
                    enabled=False,
                    detection_rate_hz=4.0,
                    conversation_rate_hz=8.0,
                    detection_max_width=480,
                ),
                path,
            )

            config = load_vision_config(path)

        self.assertFalse(config.enabled)
        self.assertEqual(config.detection_rate_hz, 4.0)
        self.assertEqual(config.conversation_rate_hz, 8.0)
        self.assertEqual(config.detection_max_width, 480)

    def test_malformed_file_raises_clear_config_error(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            path = os.path.join(tmpdir, "vision.json")
            with open(path, "w") as file_obj:
                file_obj.write("{not json")

            with self.assertRaisesRegex(VisionConfigError, "Invalid vision config"):
                load_vision_config(path)

    def test_non_object_file_raises_clear_config_error(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            path = os.path.join(tmpdir, "vision.json")
            with open(path, "w") as file_obj:
                file_obj.write("[]")

            with self.assertRaisesRegex(VisionConfigError, "expected a JSON object"):
                load_vision_config(path)

    def test_detection_rate_is_clamped(self):
        too_low = VisionConfig.from_dict({"detection_rate_hz": 0.0, "conversation_rate_hz": 0.0})
        too_high = VisionConfig.from_dict({"detection_rate_hz": 100.0, "conversation_rate_hz": 100.0})

        self.assertEqual(too_low.detection_rate_hz, MIN_DETECTION_RATE_HZ)
        self.assertEqual(too_high.detection_rate_hz, MAX_DETECTION_RATE_HZ)
        self.assertEqual(too_low.conversation_rate_hz, MIN_DETECTION_RATE_HZ)
        self.assertEqual(too_high.conversation_rate_hz, MAX_DETECTION_RATE_HZ)

    def test_detector_tuning_values_are_clamped(self):
        too_low = VisionConfig.from_dict(
            {
                "detection_max_width": 1,
            }
        )
        too_high = VisionConfig.from_dict(
            {
                "detection_max_width": 9999,
            }
        )

        self.assertEqual(too_low.detection_max_width, MIN_DETECTION_MAX_WIDTH)
        self.assertEqual(too_high.detection_max_width, MAX_DETECTION_MAX_WIDTH)

    def test_enabled_is_parsed_as_bool(self):
        truthy = VisionConfig.from_dict({"enabled": 1})
        falsy = VisionConfig.from_dict({"enabled": 0})
        explicit_false = VisionConfig.from_dict({"enabled": False})

        self.assertTrue(truthy.enabled)
        self.assertFalse(falsy.enabled)
        self.assertFalse(explicit_false.enabled)


if __name__ == "__main__":
    unittest.main()
