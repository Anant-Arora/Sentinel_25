"""Frozen multilingual embeddings and a one-directional recurrent classifier."""

from functools import lru_cache

import numpy as np
import torch
from torch import nn

from .detector import normalize

MODEL = "sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2"
REV = "e8f8c211226b894fcb81acc59f3b34ba3efd5f42"


@lru_cache(maxsize=1)
def encoder():
    from huggingface_hub import snapshot_download
    from sentence_transformers import SentenceTransformer

    path = snapshot_download(
        MODEL,
        revision=REV,
        allow_patterns=["*.json", "model.safetensors", "*.model", "*.txt"],
        ignore_patterns=["onnx/*", "openvino/*"],
    )
    return SentenceTransformer(path, device="cpu", local_files_only=True)


def embed(turns):
    return encoder().encode(
        [normalize(t) for t in turns],
        batch_size=48,
        normalize_embeddings=True,
        show_progress_bar=False,
    )


class Temporal(nn.Module):
    def __init__(self):
        super().__init__()
        self.gru = nn.GRU(384, 48, batch_first=True)
        self.output = nn.Linear(48, 1)

    def forward(self, x):
        return self.output(self.gru(x)[0]).squeeze(-1)


class Stream:
    """One instance per listener. Never share recurrent state across rooms."""

    def __init__(self, bundle):
        self.net, self.slope, self.bias, self.threshold = bundle
        self.hidden = None
        self.last = None

    @torch.inference_mode()
    def update(self, text, second):
        if self.last is not None and second - self.last > 18:
            self.hidden = None
        self.last = second
        vector = torch.from_numpy(embed([text])).unsqueeze(0)
        outputs, self.hidden = self.net.gru(vector, self.hidden)
        return float(
            torch.sigmoid(self.net.output(outputs) * self.slope + self.bias).item()
        )


def load(path):
    net = Temporal()
    with np.load(path, allow_pickle=False) as weights:
        net.load_state_dict({k: torch.from_numpy(weights[k]) for k in net.state_dict()})
        return (net.eval(), *map(float, weights["calibration"]))
