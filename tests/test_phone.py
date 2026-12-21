import unittest
from importlib.util import find_spec
from unittest.mock import patch

from sentinel.detector import Detector


class PhoneTests(unittest.TestCase):
    def test_context_across_windows(self):
        d = Detector(phone_context=True)
        self.assertLess(d.update("your subscription", 3)["score"], 50)
        d.update("Please press", 6)
        result = d.update("1 to continue", 9)
        self.assertEqual(result["level"], "caution")
        self.assertIn("Response prompt", result["evidence"])
        self.assertNotIn("1", result["text"])
        self.assertLess(d.update("Please press one", 30)["score"], 50)

    def test_opt_out_and_single_cues(self):
        for t in (
            "Press one",
            "Your account is ready",
            "Press one to unsubscribe from this offer",
            "Never press one for a refund",
            "My account number",
        ):
            self.assertLess(Detector(phone_context=True).update(t, 3)["score"], 50)

    def test_full_alert_preserved(self):
        self.assertEqual(
            Detector(phone_context=True).update("Share your OTP", 3)["score"], 95
        )
        self.assertLess(Detector().update("account compromised", 3)["score"], 50)

    @unittest.skipUnless(find_spec("torch"), "requires temporal dependencies")
    def test_vague_requests_cannot_confirm_alone(self):
        from sentinel.temporal import Temporal

        d = Detector((Temporal(), 1.0, 0.0, 0.8), phone_context=True)
        with patch("sentinel.temporal.Stream.update", return_value=0.99):
            d.update("tell me", 3)
            self.assertLess(d.update("now", 6)["score"], 50)
            self.assertEqual(d.update("press one", 9)["score"], 55)

    @unittest.skipUnless(find_spec("pyarrow"), "requires validation dependencies")
    def test_recording_metrics(self):
        from experiments.external import summarize

        r = summarize([(1, 6), (1, None), (0, None), (0, 12)])
        self.assertEqual(r["recall_95wilson"][0], 0.5)
        self.assertEqual(r["fpr_95wilson"][0], 0.5)
        self.assertEqual(r["median_first_alert_audio_seconds_detected"], 6)
        self.assertIsNone(summarize([(0, None)])["recall_95wilson"])

    def test_optional_preload(self):
        import os

        from fastapi.testclient import TestClient

        from sentinel.server import app

        with (
            patch.dict(os.environ, {"WARM_MODELS": "1", "PHONE_CONTEXT": "1"}),
            patch("sentinel.server.warm_models") as warm,
            TestClient(app) as client,
        ):
            self.assertTrue(client.get("/api/config").json()["phone_context"])
            warm.assert_called_once()

    @unittest.skipUnless(find_spec("pyarrow"), "requires validation dependencies")
    def test_similar_templates_excluded_only_in_sensitivity_check(self):
        from experiments.external import distinct_holdout

        a = (True, 1, 0, [(3, "your account was compromised", [], 0.0)])
        b = (False, 1, 2, [(3, "your account was compromised", [], 0.0)])
        c = (False, 0, 3, [(3, "we can meet on Sunday", [], 0.0)])
        groups = {"development": [a], "holdout": [b, c]}
        self.assertEqual(distinct_holdout(groups), [c])
        self.assertEqual(len(groups["holdout"]), 2)
