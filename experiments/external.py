"""Reproduce full live windows from three Dynamic-SUPERB speech tasks."""

import hashlib
import io
import os
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
from time import perf_counter

import numpy as np
import pyarrow.parquet as pq
from huggingface_hub import hf_hub_download

SOURCES = {
    "Promo": (
        "f6f02dc5072eb226178be7dae5f5549205bc77e8",
        "707ab464cde74c3a4e76f5302878b9082d44b685902eaaca1c8491dca355fdb0",
    ),
    "Robocall": (
        "f740dc767f7f9b607cac72f799bdeddf4663d170",
        "4ea992be984c42a7315f7347c687d4b03614c1852ca7f645efe3432a8e6f24fc",
    ),
    "CallHome": (
        "3a219bc81a5885d316d073129b8605a3d6ba895d",
        "fecadbb5fbced08153048a78f9d4d4a5abb653c789bef341e2c8b74f3ff022ab",
    ),
}
FILE = "data/test-00000-of-00001.parquet"


def recordings(root):
    seen = set()
    for name, (rev, digest) in SOURCES.items():
        dataset = "FraudRobocallRecognition_" + name
        path = Path(root) / dataset / FILE
        if not path.exists():
            hf_hub_download(
                "DynamicSuperb/" + dataset,
                FILE,
                revision=rev,
                repo_type="dataset",
                local_dir=path.parent.parent,
            )
        if hashlib.sha256(path.read_bytes()).hexdigest() != digest:
            raise ValueError("Source changed")
        for idx, row in enumerate(
            pq.read_table(path, columns=["audio", "label"]).to_pylist()
        ):
            data = row["audio"]["bytes"]
            key = hashlib.sha256(data).digest()
            if key in seen or row["label"] not in {"yes", "no"}:
                raise ValueError("Repeated clip or invalid label")
            seen.add(key)
            yield (
                None if name == "Promo" else idx % 3 == 0,
                int(row["label"] == "yes"),
                idx,
                data,
            )


def decode(item):
    from faster_whisper.audio import decode_audio

    from sentinel.detector import MASK
    from sentinel.server import transcribe

    dev, label, idx, data = item
    audio = decode_audio(io.BytesIO(data), sampling_rate=16000)
    events = []
    for start in range(0, len(audio) - 47999, 48000):
        pcm = (
            (np.clip(audio[start : start + 48000], -1, 1) * 32767)
            .astype("<i2")
            .tobytes()
        )
        clock = perf_counter()
        text, _, features = transcribe(pcm, "en")
        events.append(
            (
                start // 16000 + 3,
                MASK.sub("•••", text.strip())[:500],
                features,
                perf_counter() - clock,
            )
        )
    return dev, label, idx, events


def replay(root, workers):
    items = sorted(recordings(root), key=lambda item: (not item[0], item[2]))
    with ProcessPoolExecutor(max_workers=workers) as pool:
        yield from pool.map(decode, items)


def summarize(rows):
    """One decision per recording. Count misses separately from delay."""
    from math import sqrt

    tn = fp = fn = tp = 0
    delays = []
    for label, second in rows:
        if label:
            if second is None:
                fn += 1
            else:
                tp += 1
                delays.append(second)
        elif second is not None:
            fp += 1
        else:
            tn += 1

    def rate(k, n):
        if not n:
            return None
        p = k / n
        z = 1.95996398454
        mid = p + z * z / (2 * n)
        delta = z * sqrt((p * (1 - p) + z * z / (4 * n)) / n)
        return [
            round(v, 4)
            for v in (
                p,
                max(0, (mid - delta) / (1 + z * z / n)),
                min(1, (mid + delta) / (1 + z * z / n)),
            )
        ]

    return {
        "tp": tp,
        "fn": fn,
        "fp": fp,
        "tn": tn,
        "recall_95wilson": rate(tp, tp + fn),
        "fpr_95wilson": rate(fp, fp + tn),
        "f1": round(2 * tp / (2 * tp + fn + fp), 4) if tp + fn else None,
        "median_first_alert_audio_seconds_detected": float(np.median(delays))
        if delays
        else None,
        "positive_alerts_by_12s": sum(t <= 12 for t in delays),
    }


def evaluate(groups, checkpoint):
    from sentinel.detector import Detector
    from sentinel.temporal import load

    model = load(checkpoint)
    report = {}
    for name, rows in groups.items():
        if not rows:
            raise ValueError("Empty split")
        modes = ["rules", "rules_context", "gru", "gru_context"]
        outcomes = {mode: [] for mode in modes}
        times = []
        empty = 0
        for _, label, _, events in rows:
            detectors = {
                m: Detector(
                    model if m.startswith("gru") else None,
                    phone_context=m.endswith("context"),
                )
                for m in modes
            }
            first = dict.fromkeys(modes)
            for second, text, features, elapsed in events:
                times.append(elapsed)
                if not text:
                    empty += 1
                    continue
                for key, d in detectors.items():
                    result = d.update(text, second, features)
                    if result["score"] >= 50 and first[key] is None:
                        first[key] = second
            for key in modes:
                outcomes[key].append((label, first[key]))
        report[name] = {
            "calls": len(rows),
            "windows": len(times),
            "empty": empty,
            "asr_s_p50_p95": np.percentile(times, [50, 95]).round(3).tolist(),
            "asr_over_3s": sum(x > 3 for x in times),
            **{k: summarize(r) for k, r in outcomes.items()},
        }
    return report


def distinct_holdout(groups):
    """Post-hoc sensitivity check with a fixed near-template cutoff."""
    from sklearn.feature_extraction.text import TfidfVectorizer

    dev, test = groups["development"], groups["holdout"]
    text = [" ".join(t for _, t, _, _ in row[3]) for row in dev + test]
    x = TfidfVectorizer(analyzer="char", ngram_range=(4, 4)).fit_transform(text)
    similarities = (x[len(dev) :] @ x[: len(dev)].T).toarray()
    return [
        row for row, sims in zip(test, similarities, strict=True) if sims.max() < 0.86
    ]


def main():
    import argparse
    import json

    parser = argparse.ArgumentParser()
    parser.add_argument("--root", default=".local-data/external")
    parser.add_argument("--workers", type=int, default=1)
    parser.add_argument("--output", type=Path, default=Path("phase7.json"))
    args = parser.parse_args()
    if os.getenv("WHISPER_MODEL", "base") != "base":
        parser.error("Use multilingual Whisper base")
    groups = {"development": [], "holdout": [], "promo": []}
    for row in replay(args.root, args.workers):
        groups[
            "promo" if row[0] is None else "development" if row[0] else "holdout"
        ].append(row)
    groups["distinct"] = distinct_holdout(groups)
    report = evaluate(groups, "models/temporal.npz")
    args.output.write_text(json.dumps(report, indent=2) + "\n")


if __name__ == "__main__":
    main()
