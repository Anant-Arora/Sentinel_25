import unittest
from sentinel.continuity import Continuity
from sentinel.detector import Detector


class Checks(unittest.TestCase):
    def test_gap(self):
        state = Continuity(3)
        for i, (score, phase) in enumerate([(50,"onset"),(90,"escalated"),(90,"continuing"),(0,"cleared")]):
            self.assertFalse(state.advance(3*i))
            self.assertEqual(state.observe(score, [0,0,.5,0], i)["phase"], phase)
        self.assertTrue(state.advance(18))
        result = state.observe(80,[0,0,1,.03],20)
        self.assertEqual((result["skipped"],result["signal"],result["phase"]), (2,"clipping","onset"))

    def test_reset(self):
        detector = Detector()
        detector.update("hello", 3)
        detector.last_hit = 3
        detector.update("hello", 24)
        self.assertEqual(len(detector.history), 1)
        self.assertIsNone(detector.last_hit)

    def test_latency(self):
        state = Continuity(3)
        for i in range(50):
            state.advance(i*3)
            result = state.observe(0,[0,0,.1,0],i)
        self.assertEqual(result["p95"],47)
