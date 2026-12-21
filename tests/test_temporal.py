import importlib.util
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import numpy as np


@unittest.skipUnless(
    importlib.util.find_spec("torch"), "requires temporal dependencies"
)
class SequenceTests(unittest.TestCase):
    def test_stream_matches_causal_batch_and_resets(self):
        import torch

        from sentinel.temporal import Stream, Temporal, load

        torch.manual_seed(7)
        net = Temporal().eval()
        x = torch.randn(3, 384)
        expected = torch.sigmoid(net(x.unsqueeze(0))[0]).detach().numpy()
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "temporal.npz"
            np.savez(
                path,
                calibration=[1.0, 0.0, 0.9],
                **{k: v.numpy() for k, v in net.state_dict().items()},
            )
            bundle = load(path)
        a, b = Stream(bundle), Stream(bundle)
        with patch(
            "sentinel.temporal.embed", side_effect=lambda ts: x[[int(ts[0])]].numpy()
        ):
            actual = [a.update(str(i), 3 * i) for i in range(3)]
            np.testing.assert_allclose(actual, expected, atol=1e-6)
            self.assertAlmostEqual(b.update("0", 6), expected[0], places=6)
            self.assertAlmostEqual(a.update("0", 30), expected[0], places=6)

    def test_threshold_ties_and_misses(self):
        from sentinel.benchmark import metrics, select_threshold

        cut = select_threshold([0, 0, 1], [0.7, 0.7, 0.8])
        report = metrics([0, 0, 1, 1], [[0.7], [0.1, 0.7], [0.2, 0.9], [0.6]], cut)
        self.assertEqual(report["tn_fp_fn_tp"], [2, 0, 1, 1])
        self.assertEqual(report["median_first_turn_detected"], 2)

    def test_high_risk_rule_cannot_be_suppressed(self):
        from sentinel.detector import Detector
        from sentinel.temporal import Temporal

        with patch("sentinel.temporal.Stream.update", return_value=0.01):
            result = Detector((Temporal(), 1.0, 0.0, 0.8)).update(
                "Please share your password", 3
            )
        self.assertEqual(result["level"], "high")

    def test_devanagari_clears_learned_state(self):
        from sentinel.detector import Detector
        from sentinel.temporal import Temporal

        d = Detector((Temporal(), 1.0, 0.0, 0.8))
        with patch("sentinel.temporal.Stream.update", return_value=0.99) as update:
            self.assertLess(d.update("Hello", 3)["score"], 50)
            self.assertLess(d.update("नमस्कार", 6)["score"], 50)
            self.assertIsNone(d.stream)
            update.assert_called_once()

    def test_confirmation_requires_evidence_and_recency(self):
        from sentinel.detector import Detector
        from sentinel.temporal import Temporal

        d = Detector((Temporal(), 1.0, 0.0, 0.8))
        with patch("sentinel.temporal.Stream.update", return_value=0.99):
            for t in (3, 6):
                self.assertLess(d.update("Hello", t)["score"], 50)
            self.assertLess(d.update("bank", 18)["score"], 50)
            self.assertEqual(d.update("bank", 21)["score"], 55)
            d.update("नमस्कार", 24)
            self.assertLess(d.update("bank", 27)["score"], 50)
