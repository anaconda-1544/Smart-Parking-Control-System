import importlib.util
import unittest
from pathlib import Path

spec = importlib.util.spec_from_file_location("node4_main", Path(__file__).resolve().parents[1] / "main.py")
node = importlib.util.module_from_spec(spec)
spec.loader.exec_module(node)

class PlateTests(unittest.TestCase):
    def test_empty_plate_is_invalid(self):
        self.assertFalse(node.valid_plate("   "))

    def test_plate_is_accepted(self):
        self.assertTrue(node.valid_plate("123가4567"))

    def test_long_plate_is_invalid(self):
        self.assertFalse(node.valid_plate("x" * 21))

if __name__ == "__main__":
    unittest.main()
