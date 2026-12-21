"""Post-hoc diagnostic of the live confirmation policy on existing test splits."""

import json
import sys

import numpy as np
import torch
from scipy.special import expit

from sentinel.benchmark import metrics, scores
from sentinel.corpus import split
from sentinel.detector import Detector
from sentinel.temporal import embed, load


def check(sets, vectors, checkpoint):
    net, slope, bias, limit = load(checkpoint)
    report = {}
    for key in ("en", "hinglish"):
        rows = sets[key]
        x = [
            torch.from_numpy(np.stack([vectors[t] for t in turns]))
            for _, turns, _ in rows
        ]
        sequences = []
        for (_, turns, _), logits in zip(rows, scores(net, x)):
            d = Detector()
            hits = expit(logits.astype(float) * slope + bias) >= limit
            risk = []
            for i, t in enumerate(turns):
                r = d.update(t, 3 * (i + 1))
                confirmed = i > 0 and hits[i - 1] and hits[i] and bool(r["evidence"])
                risk.append(max(r["score"], 55 if confirmed else 0) / 100)
            sequences.append(risk)
        result = metrics([r[2] for r in rows], sequences, 0.5)
        result.pop("final_brier")
        report[key] = result
    return report


if __name__ == "__main__":
    sets = split(".local-data")
    turns = sorted(
        {t for k in ("en", "hinglish") for _, seq, _ in sets[k] for t in seq}
    )
    vectors = dict(zip(turns, embed(turns), strict=True))
    print(json.dumps(check(sets, vectors, sys.argv[1]), indent=2))
