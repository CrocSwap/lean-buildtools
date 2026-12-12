import unittest,time
from lean_buildtools.gate import deadline,GateTimeout
class NestedBudgetDeadlines(unittest.TestCase):
    def test_inner_cannot_extend_outer(self):
        start=time.monotonic()
        with self.assertRaises(GateTimeout):
            with deadline(.03):
                with deadline(.2):time.sleep(.15)
        self.assertLess(time.monotonic()-start,.1)
    def test_gate_deadline_remains_stricter(self):
        start=time.monotonic()
        with self.assertRaises(GateTimeout):
            with deadline(.2):
                with deadline(.03):time.sleep(.15)
        self.assertLess(time.monotonic()-start,.1)
