"""Train on annotated conversational prefixes with grouped, out-of-fold evaluation."""

import argparse
import json
from functools import lru_cache
from pathlib import Path

import joblib
import numpy as np
from scipy.sparse import csr_matrix, hstack
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import (
    average_precision_score,
    brier_score_loss,
    confusion_matrix,
    precision_recall_fscore_support,
    roc_auc_score,
)
from sklearn.model_selection import StratifiedGroupKFold
from sklearn.preprocessing import StandardScaler

from .detector import Detector, normalize


@lru_cache(maxsize=1)
def encoder():
    from sentence_transformers import SentenceTransformer

    return SentenceTransformer("sentence-transformers/paraphrase-xlm-r-multilingual-v1")


def features(model, texts, audio, fit=False):
    if model["transformer"]:
        x = csr_matrix(encoder().encode(texts, normalize_embeddings=True))
    else:
        v = model["vectorizer"]
        x = v.fit_transform(texts) if fit else v.transform(texts)
    if model["fusion"]:
        a = np.asarray(audio, dtype=float)
        if a.shape != (len(texts), 5) or not np.isfinite(a).all():
            raise ValueError("Fusion requires five finite acoustic features per window")
        scaler = model["scaler"]
        x = hstack([x, scaler.fit_transform(a) if fit else scaler.transform(a)])
    return x


def predict(model, text, audio):
    return float(
        model["classifier"].predict_proba(features(model, [text], [audio]))[0, 1]
    )


def train(rows, fusion=False, transformer=False):
    model = {
        "transformer": transformer,
        "fusion": fusion,
        "scaler": StandardScaler(),
        "vectorizer": TfidfVectorizer(
            analyzer="char_wb",
            ngram_range=(2, 5),
            sublinear_tf=True,
            max_features=40000,
        ),
        "classifier": LogisticRegression(class_weight="balanced", max_iter=500),
    }
    x = features(
        model, [r["context"] for r in rows], [r.get("audio") for r in rows], True
    )
    model["classifier"].fit(x, [r["label"] for r in rows])
    return model


def prepare(rows):
    groups, seen, prepared = {}, {}, []
    for r in sorted(rows, key=lambda row: (row["call"], row["time"])):
        call, group, t = r["call"], r["group"], r["time"]
        if not group or not call or groups.setdefault(call, group) != group:
            raise ValueError("Each call requires one stable speaker/script group")
        if r["label"] not in (0, 1) or t < 0 or not np.isfinite(t):
            raise ValueError("Invalid prefix label or timestamp")
        if call not in seen:
            seen[call] = Detector()
        detector = seen[call]
        if detector.history and t <= detector.history[-1][0]:
            raise ValueError("Duplicate timestamp")
        if not normalize(r["text"]):
            raise ValueError("Empty transcript")
        event = detector.update(r["text"], t)
        context = " ".join(
            text for second, text, _ in detector.history if t - second <= 18
        )
        prepared.append(dict(r, context=context, rule=event["score"]))
    return prepared


def report(rows, predictions, threshold):
    y = np.array([r["label"] for r in rows])
    predicted = predictions >= threshold
    p, r, f, _ = precision_recall_fscore_support(
        y, predicted, average="binary", zero_division=0
    )
    delays, first = [], {}
    for row, detected in zip(rows, predicted):
        if row["label"]:
            start = first.setdefault(row["call"], row["time"])
            if detected and start is not None:
                delays.append(row["time"] - start)
                first[row["call"]] = None
    result = {
        "precision": float(p),
        "recall": float(r),
        "f1": float(f),
        "confusion": confusion_matrix(y, predicted, labels=[0, 1]).tolist(),
        "missed_calls": len(first) - len(delays),
        "median_detected_delay_s": float(np.median(delays)) if delays else None,
    }
    if len(set(y)) == 2:
        result.update(
            roc_auc=float(roc_auc_score(y, predictions)),
            average_precision=float(average_precision_score(y, predictions)),
        )
    return result


def evaluate(rows, folds, **options):
    y = [r["label"] for r in rows]
    groups = [r["group"] for r in rows]
    split = StratifiedGroupKFold(n_splits=folds, shuffle=True, random_state=42)
    scores = np.zeros(len(rows))
    for fit, test in split.split(rows, y, groups):
        if len({y[i] for i in fit}) != 2 or not len(test):
            raise ValueError("Need more independent groups of both labels")
        model = train([rows[i] for i in fit], **options)
        for i in test:
            scores[i] = predict(model, rows[i]["context"], rows[i].get("audio"))
    rules = np.array([row["rule"] for row in rows])
    return {
        "windows": len(rows),
        "groups": len(set(groups)),
        "rules": report(rows, rules, 50),
        "model": report(rows, scores, 0.75),
        "brier": float(brier_score_loss(y, scores)),
        "combined": report(
            rows, np.maximum(rules, np.where(scores >= 0.75, 55, 0)), 50
        ),
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("input", type=Path)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--folds", type=int, default=5)
    parser.add_argument("--fusion", action="store_true")
    parser.add_argument("--transformer", action="store_true")
    args = parser.parse_args()
    data = prepare(
        [json.loads(s) for s in args.input.read_text().splitlines() if s.strip()]
    )
    settings = {"fusion": args.fusion, "transformer": args.transformer}
    print(json.dumps(evaluate(data, args.folds, **settings), indent=2))
    if args.output:
        joblib.dump(train(data, **settings), args.output)
