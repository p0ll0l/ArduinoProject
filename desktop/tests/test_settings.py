import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from settings_service import Settings, load, save


class SettingsTests(unittest.TestCase):
    def test_roundtrip(self):
        with TemporaryDirectory() as folder:
            path = Path(folder) / "nested" / "test.json"
            self.assertIsNone(load(path))
            profile = Settings("Комната", "COM5", 12, 23.5, 65, 20, False)
            save(path, profile)
            self.assertEqual(load(path), profile)
            self.assertEqual(load(path).thresholds()["temperature"].high, 23.5)
            save(path, Settings())
            self.assertEqual(load(path), Settings())

    def test_invalid_values(self):
        for params in ({"humidity": 101}, {"timeout": 0}, {"high": 16},
                       {"low": float("nan")}, {"timeout": 1.2}, {"popups": "нет"}):
            with self.subTest(params=params), self.assertRaises(ValueError):
                Settings(**params)
