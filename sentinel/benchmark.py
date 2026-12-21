"""Train call-level classifiers, then measure causal prefix alarms on held-out calls."""

import argparse
import json
from pathlib import Path

import numpy as np
import torch
from scipy.special import expit
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import (
    average_precision_score,
    brier_score_loss,
    confusion_matrix,
    f1_score,
    roc_auc_score,
)
from torch.nn.utils.rnn import pad_sequence

from .corpus import split
from .detector import Detector
from .temporal import Temporal, embed


def fit(x, y):
    torch.manual_seed(42)
    net = Temporal()
    opt = torch.optim.AdamW(net.parameters(), lr=0.004)
    for _ in range(12):
        for idx in torch.randperm(len(x)).split(48):
            batch = [x[i] for i in idx]
            logits = net(pad_sequence(batch, batch_first=True))
            # Only final labels exist. Do not assign future intent to earlier turns.
            final = logits[torch.arange(len(batch)), [len(b) - 1 for b in batch]]
            loss = torch.nn.functional.binary_cross_entropy_with_logits(final, y[idx])
            opt.zero_grad()
            loss.backward()
            torch.nn.utils.clip_grad_norm_(net.parameters(), 1.0)
            opt.step()
    return net.eval()


@torch.inference_mode()
def scores(net, x):
    result = []
    for i in range(0, len(x), 64):
        batch = x[i : i + 64]
        out = net(pad_sequence(batch, batch_first=True)).numpy()
        result.extend(row[: len(seq)] for row, seq in zip(out, batch))
    return result


def select_threshold(y, peaks):
    # Permit at most 5% of development negatives to alert at any turn.
    negatives = np.sort(np.asarray(peaks)[np.asarray(y) == 0])[::-1]
    return float(np.nextafter(float(negatives[int(len(negatives) * 0.05)]), np.inf))


def metrics(y, probs, limit):
    peaks = np.array([max(p) for p in probs], dtype=float)
    final = np.array([p[-1] for p in probs])
    hit = peaks >= limit
    tn, fp, fn, tp = confusion_matrix(y, hit, labels=[0, 1]).ravel()
    first = [
        next(i + 1 for i, v in enumerate(seq) if float(v) >= limit)
        for label, seq, h in zip(y, probs, hit)
        if label and h
    ]
    return {
        "tn_fp_fn_tp": list(map(int, [tn, fp, fn, tp])),
        "f1": round(float(f1_score(y, hit)), 4),
        "false_alarm_rate": round(float(fp / (fp + tn)), 4),
        "recall": round(float(tp / (tp + fn)), 4),
        "peak_auc": round(float(roc_auc_score(y, peaks)), 4),
        "peak_ap": round(float(average_precision_score(y, peaks)), 4),
        "median_first_turn_detected": float(np.median(first)) if first else None,
        "final_brier": round(float(brier_score_loss(y, final)), 4),
    }


def run(sets, vectors, output):
    x = {
        k: [
            torch.from_numpy(np.stack([vectors[t] for t in turns]))
            for _, turns, _ in rows
        ]
        for k, rows in sets.items()
    }
    y = {k: np.array([r[2] for r in rows]) for k, rows in sets.items()}
    net = fit(x["train"], torch.tensor(y["train"], dtype=torch.float32))
    dev = scores(net, x["dev"])
    platt = LogisticRegression().fit([[s[-1]] for s in dev], y["dev"])
    slope, bias = float(platt.coef_[0, 0]), float(platt.intercept_[0])

    def temporal(k):
        return [expit(s.astype(float) * slope + bias) for s in scores(net, x[k])]

    limit = select_threshold(y["dev"], [max(s) for s in temporal("dev")])
    np.savez_compressed(
        output,
        calibration=[slope, bias, limit],
        **{k: v.detach().numpy() for k, v in net.state_dict().items()},
    )
    report = {
        "seed": 42,
        "sets": {k: {"n": len(v), "positive": int(v.sum())} for k, v in y.items()},
        "gru_threshold": limit,
    }
    vectorizer = TfidfVectorizer(
        analyzer="char_wb", ngram_range=(3, 5), max_features=18000, sublinear_tf=True
    )
    base = LogisticRegression(max_iter=400).fit(
        vectorizer.fit_transform([" ".join(t) for _, t, _ in sets["train"]]), y["train"]
    )
    mean = LogisticRegression(C=8, max_iter=400).fit(
        np.stack([a.numpy().mean(0) for a in x["train"]]), y["train"]
    )

    def predict(k, kind):
        result = []
        for (_, turns, _), a in zip(sets[k], x[k]):
            if kind == "tfidf":
                z = vectorizer.transform(
                    [" ".join(turns[: j + 1]) for j in range(len(turns))]
                )
                result.append(base.predict_proba(z)[:, 1])
            elif kind == "mean":
                z = np.cumsum(a.numpy(), axis=0) / np.arange(1, len(a) + 1)[:, None]
                result.append(mean.predict_proba(z)[:, 1])
            else:
                d = Detector()
                result.append(
                    [
                        d.update(t, 3 * (j + 1))["score"] / 100
                        for j, t in enumerate(turns)
                    ]
                )
        return result

    for kind in ("tfidf", "mean", "rules", "gru", "combined"):
        cut = {"rules": 0.5, "gru": limit, "combined": 0.5}.get(kind)
        if cut is None:
            cut = select_threshold(y["dev"], [max(p) for p in predict("dev", kind)])
        report[kind] = {"threshold": cut}
        for k in ("en", "hinglish"):
            if kind == "combined":
                seq = [
                    np.maximum(r, np.where(p >= limit, 0.55, 0))
                    for r, p in zip(predict(k, "rules"), temporal(k))
                ]
            else:
                seq = temporal(k) if kind == "gru" else predict(k, kind)
            result = metrics(y[k], seq, cut)
            if kind in ("rules", "combined"):
                result.pop("final_brier")
            report[kind][k] = result
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--data", type=Path, default=Path(".local-data"))
    parser.add_argument("--output", type=Path, default=Path("temporal.npz"))
    args = parser.parse_args()
    sets = split(args.data)
    turns = sorted({t for rows in sets.values() for _, seq, _ in rows for t in seq})
    values = np.vstack([embed(turns[i : i + 768]) for i in range(0, len(turns), 768)])
    print(json.dumps(run(sets, dict(zip(turns, values)), args.output), indent=2))
