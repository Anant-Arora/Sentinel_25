"""Offline replay through the same 3 s analysis path. No transcript output by default."""

import argparse
import json
import os
import time

import numpy as np
from faster_whisper.audio import decode_audio

from .server import WINDOW, Detector, classifier, transcribe


def replay(path, language=None, annotate=False):
    audio = decode_audio(path, sampling_rate=16000)
    width = WINDOW * 16000
    detector = Detector(
        classifier(),
        phone_context=language == "en" and os.getenv("PHONE_CONTEXT") == "1",
    )
    delays = []
    first = None
    for offset in range(0, len(audio), width):
        block = audio[offset : offset + width]
        data = np.pad(block, (0, width - len(block)))
        start = time.perf_counter()
        text, lang, features = transcribe(
            (np.clip(data, -1, 1) * 32767).astype("<i2").tobytes(), language
        )
        t = min(offset + width, len(audio)) / 16000
        if text:
            event = detector.update(text, t, features)
            if first is None and event["score"] >= 50:
                first = t
            if annotate:
                print(
                    json.dumps(
                        {
                            "time": t,
                            "text": event["text"],
                            "language": lang,
                            "audio": features,
                            "call": None,
                            "group": None,
                            "label": None,
                        },
                        ensure_ascii=False,
                    )
                )
        delays.append(time.perf_counter() - start)
    if not annotate:
        print(
            json.dumps(
                {
                    "duration_s": len(audio) / 16000,
                    "windows": len(delays),
                    "peak": detector.peak,
                    "first_warning_s": first,
                    "p95_compute_s": float(np.percentile(delays, 95)),
                    "real_time_factor": sum(delays) * 16000 / len(audio),
                },
                indent=2,
            )
        )


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("path")
    parser.add_argument("--language", choices=["en", "hi"])
    parser.add_argument("--annotate", action="store_true")
    args = parser.parse_args()
    replay(args.path, args.language, args.annotate)
