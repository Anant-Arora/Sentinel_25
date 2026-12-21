import unittest
from unittest.mock import patch

import numpy as np
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from sentinel.detector import Detector, acoustics
from sentinel.research import evaluate, prepare, train
from sentinel.server import SIZE, app

ORIGIN = {"origin": "http://testserver"}


class DetectionTests(unittest.TestCase):
    def test_boundaries_and_negation(self):
        for text in [
            "I am shopping",
            "Never share your OTP",
            "OTP mat batao",
            "अपना ओटीपी मत बताओ",
        ]:
            self.assertEqual(Detector().update(text, 3)["score"], 0)

    def test_languages(self):
        for text in ["Share your OTP", "OTP batao", "अपना ओटीपी बताओ", "अभी पैसे भेजो"]:
            self.assertEqual(Detector().update(text, 3)["level"], "high")

    def test_context_and_expiry(self):
        d = Detector()
        self.assertLess(d.update("your OTP", 3)["score"], 50)
        self.assertEqual(d.update("please share", 6)["score"], 95)
        event = d.update("please share", 30)
        self.assertLess(event["score"], 50)
        self.assertEqual(event["peak"], 95)

    def test_privacy(self):
        text = Detector().update("number 123-456 and a@example.com", 3)["text"]
        self.assertNotIn("123", text)
        self.assertNotIn("@", text)

    def test_fusion(self):
        features = acoustics(np.zeros(48000))
        rows = prepare(
            [
                {
                    "call": str(i),
                    "group": str(i),
                    "time": 3,
                    "label": i % 2,
                    "text": "hi there" if i % 2 == 0 else "share otp",
                    "audio": features,
                }
                for i in range(20)
            ]
        )
        for fusion in (True, False):
            result = evaluate(rows, 3, fusion=fusion)
            self.assertEqual(result["windows"], 20)
            event = Detector(train(rows, fusion=fusion)).update("hi", 3, features)
            self.assertLess(event["score"], 50)

    def test_group_leakage(self):
        with self.assertRaises(ValueError):
            prepare(
                [
                    {
                        "call": "a",
                        "group": str(i),
                        "time": i,
                        "label": 1,
                        "text": "hello",
                    }
                    for i in range(2)
                ]
            )


class SocketTests(unittest.TestCase):
    def test_origin_and_consent(self):
        with TestClient(app) as client:
            with (
                self.assertRaises(WebSocketDisconnect),
                client.websocket_connect("/live"),
            ):
                pass
            with client.websocket_connect("/live", headers=ORIGIN) as ws:
                ws.send_json({"room": "a" * 48})
                self.assertEqual(ws.receive()["code"], 1008)

    @patch("sentinel.server.transcribe", return_value=("OTP batao", "hi", [0] * 5))
    def test_private_signaling_and_audio(self, asr):
        with TestClient(app) as client:
            from contextlib import ExitStack

            with ExitStack() as stack:

                def join(key):
                    ws = stack.enter_context(
                        client.websocket_connect("/live", headers=ORIGIN)
                    )
                    ws.send_json({"room": key * 48, "consent": True})
                    return ws

                a, b = join("a"), join("a")
                self.assertEqual(a.receive_json()["type"], "waiting")
                self.assertEqual(b.receive_json()["type"], "waiting")
                self.assertEqual(a.receive_json()["type"], "offer")
                self.assertEqual(join("a").receive()["code"], 4003)
                a.send_json({"type": "relay"})
                for ws in [a, b]:
                    self.assertEqual(ws.receive_json()["type"], "relay")
                a.send_bytes(bytes(1280))
                self.assertEqual(b.receive_bytes(), bytes(1280))
                b.send_bytes(bytes(SIZE))
                self.assertEqual(b.receive_json()["level"], "high")
                b.send_bytes(b"invalid")
                self.assertEqual(b.receive()["code"], 1008)
                self.assertEqual(a.receive()["code"], 4001)
