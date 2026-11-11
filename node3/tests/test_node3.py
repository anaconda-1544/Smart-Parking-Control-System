import importlib.util
import unittest
from pathlib import Path

spec = importlib.util.spec_from_file_location("node3_main", Path(__file__).resolve().parents[1] / "main.py")
node = importlib.util.module_from_spec(spec)
spec.loader.exec_module(node)

class OccupancyTests(unittest.TestCase):
    def test_below_threshold_is_occupied(self):
        self.assertTrue(node.classify(17, 18))

    def test_above_threshold_is_clear(self):
        self.assertFalse(node.classify(20, 18))

    def test_equal_threshold_is_clear(self):
        self.assertFalse(node.classify(18, 18))

if __name__ == "__main__":
    unittest.main()
