"""Build speaker-side text splits without copying source dialogues into Git."""

import csv
import hashlib
import re
from pathlib import Path

import numpy as np
from scipy.sparse.csgraph import connected_components
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.model_selection import StratifiedGroupKFold

from .detector import MASK, normalize

FILES = {
    "scam-dialogue_train.csv": "cda5d42d15fd341208a25466d9ea279de905a640bd153f67b5c29743520f96f8",
    "scam-dialogue_test.csv": "17a9e52e90d893541d76dbb4588cb75b1a66ef2474ef2619d56feff5b8d5aec0",
    "India_Cyber_Scam_Hinglish_Dataset.csv": "4140227408ac907c2b9d4c3ae40a211a7ef482f5c857a6f376b3a8ec55c59547",
}


def source(path):
    if not path.exists():
        from huggingface_hub import hf_hub_download

        repo, rev = (
            ("436-4/scam-dialogue", "9039a44e64a40744af9e3d857cb8335c6b64f498")
            if path.name.startswith("scam")
            else (
                "ysangam/Indian_Cyber_Scam_PhoneCall_Hinglish_Dataset",
                "8e80dd576610feede6a4c456f95fbd6b8ac13c2c",
            )
        )
        hf_hub_download(
            repo, path.name, repo_type="dataset", revision=rev, local_dir=path.parent
        )
    if hashlib.sha256(path.read_bytes()).hexdigest() != FILES[path.name]:
        raise ValueError("Unexpected source revision")
    with path.open(encoding="utf-8-sig") as stream:
        for row in csv.DictReader(stream):
            if "dialogue" in row:
                turns = re.findall(
                    r"(?i)\bcaller:\s*(.*?)(?=\b(?:receiver|caller):|$)",
                    row["dialogue"],
                    re.DOTALL,
                )
            else:
                turns = [row["text"]]
            clean = tuple(
                MASK.sub("•••", normalize(t))[:500] for t in turns if normalize(t)
            )
            if clean:
                yield clean, int(row["label"])


def split(root):
    rows = []
    for filename in FILES:
        lang = "en" if filename.startswith("scam") else "hinglish"
        for turns, label in source(Path(root) / filename):
            rows.append((lang, turns, label, "test" in filename))
    unique = {}
    for lang, turns, y, test in rows:
        key = (lang, turns)
        if key in unique and unique[key][0] != y:
            raise ValueError("Conflicting duplicate labels")
        unique[key] = (y, test or unique.get(key, (None, False))[1])
    data = [(lang, t, y, held) for (lang, t), (y, held) in unique.items()]
    x = TfidfVectorizer(
        analyzer="char", ngram_range=(4, 4), dtype=np.float32
    ).fit_transform([" ".join(t) for _, t, _, _ in data])
    graph = x @ x.T
    graph.data[graph.data < 0.86] = 0
    graph.eliminate_zeros()
    _, groups = connected_components(graph, directed=False)
    held = {groups[i] for i, r in enumerate(data) if r[3]}
    idx = np.arange(len(data))
    en_test = [i for i in idx if data[i][3]]
    remaining = np.array([i for i in idx if groups[i] not in held])
    hi = np.array([i for i in remaining if data[i][0] == "hinglish"])

    def divide(ids, n):
        labels = [data[i][0] + str(data[i][2]) for i in ids]
        tr, te = next(
            StratifiedGroupKFold(n, shuffle=True, random_state=42).split(
                ids, labels, groups[ids]
            )
        )
        return ids[tr], ids[te]

    _, hi_test = divide(hi, 5)
    held.update(groups[hi_test])
    train, dev = divide(np.array([i for i in remaining if groups[i] not in held]), 5)
    sets = {"train": train, "dev": dev, "en": en_test, "hinglish": hi_test}
    for name, ids in sets.items():
        for other, js in sets.items():
            if name != other and set(groups[ids]) & set(groups[js]):
                raise ValueError("Cross-split template leakage")
    return {k: [data[i][:3] for i in v] for k, v in sets.items()}
