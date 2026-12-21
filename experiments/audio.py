"""Synthetic, paired diagnostics. No speaker-independent performance claims."""

import json
import time
from pathlib import Path

import numpy as np
from faster_whisper.audio import decode_audio

from sentinel.detector import Detector
from sentinel.research import evaluate, prepare
from sentinel.server import transcribe


def run():
    rows = []
    latencies = []
    missing = 0
    calls = sorted(Path(".local-data/voice").glob("*.wav"))
    if len(calls) != 48:
        raise ValueError("Run experiments/voices.cjs first")
    from sentinel.research import report
    from sentinel.temporal import load

    bundle = load("models/temporal.npz")
    alarm = []
    for path in calls:
        group, label, _voice = path.stem.split("_")
        samples = decode_audio(str(path), sampling_rate=16000)
        if len(samples) > 48000:
            raise ValueError("Speech fixture exceeds three seconds")
        pcm = (
            (np.pad(samples, (0, 48000 - len(samples))) * 32767).astype("<i2").tobytes()
        )
        start = time.perf_counter()
        text, _, audio = transcribe(pcm, "en")
        if not text:
            missing += 1
        # Reproduce the original single-window policy separately from live confirmation.
        d = Detector(bundle)
        event = d.update(text, 3, audio)
        alarm.append(
            max(event["score"], 55 if d.last_hit is not None else 0) if text else 0
        )
        latencies.append(time.perf_counter() - start)
        rows.append(
            {
                "call": path.stem,
                "time": 3,
                "group": group,
                "text": text or "[silence]",
                "audio": audio,
                "label": int(label),
            }
        )
    data = prepare(rows)
    result = {
        "silence": missing,
        "asr_gru_rules": report(data, np.array(alarm), 50),
        "cold_compute_s": latencies[0],
        "warm_p50_p95_s": np.percentile(latencies[1:], [50, 95]).tolist(),
    }
    for fusion in [False, True]:
        metrics = evaluate(data, 4, fusion=fusion)
        result["fusion" if fusion else "text"] = metrics
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    run()
