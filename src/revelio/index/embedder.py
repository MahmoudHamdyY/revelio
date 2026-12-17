"""Local embedding providers (fastembed ONNX default + deterministic offline hash fallback)."""

from __future__ import annotations

import hashlib
import os
import re
from abc import ABC, abstractmethod
from collections.abc import Sequence

import numpy as np

from revelio.config import DEFAULT_EMBEDDING_DIM, DEFAULT_EMBEDDING_MODEL

_TOKEN_RE = re.compile(r"[a-z0-9]+")


class Embedder(ABC):
    """Abstract text embedding provider producing L2-normalized float32 vectors."""

    name: str
    dim: int

    @abstractmethod
    def embed(self, texts: Sequence[str]) -> list[np.ndarray]:
        """Return a list of L2-normalized float32 vectors of length `self.dim`."""

    def embed_one(self, text: str) -> np.ndarray:
        return self.embed([text])[0]


class HashEmbedder(Embedder):
    """Zero-dependency deterministic local trigram+token hash embedder.

    Used in unit tests (REVELIO_EMBEDDER=hash) and as an automatic offline fallback
    if the ONNX model cannot be downloaded.
    """

    def __init__(self, dim: int = DEFAULT_EMBEDDING_DIM) -> None:
        self.dim = dim
        self.name = "hash-fallback"

    def embed(self, texts: Sequence[str]) -> list[np.ndarray]:
        vectors: list[np.ndarray] = []
        for text in texts:
            vec = np.zeros(self.dim, dtype=np.float32)
            tokens = _TOKEN_RE.findall(text.lower())
            features: list[str] = []
            for tok in tokens:
                features.append(f"w:{tok}")
                if len(tok) >= 3:
                    for i in range(len(tok) - 2):
                        features.append(f"g:{tok[i : i + 3]}")
            if not features:
                features = ["empty"]
            for feat in features:
                digest = hashlib.blake2b(feat.encode("utf-8"), digest_size=8).digest()
                h = int.from_bytes(digest[:4], "little")
                sign = 1.0 if (digest[4] & 1) == 0 else -1.0
                vec[h % self.dim] += sign
            norm = float(np.linalg.norm(vec))
            if norm > 0:
                vec /= norm
            vectors.append(vec)
        return vectors


class FastEmbedProvider(Embedder):
    """Lazy-loading local ONNX embedder powered by fastembed."""

    def __init__(
        self,
        model_name: str = DEFAULT_EMBEDDING_MODEL,
        dim: int = DEFAULT_EMBEDDING_DIM,
    ) -> None:
        self.model_name = model_name
        self.dim = dim
        self.name = f"fastembed:{model_name}"
        self._model = None
        self._fallback: HashEmbedder | None = None

    def _load(self) -> None:
        if self._model is not None or self._fallback is not None:
            return
        try:
            from fastembed import TextEmbedding

            self._model = TextEmbedding(model_name=self.model_name)
        except Exception:
            self._fallback = HashEmbedder(dim=self.dim)
            self.name = "hash-fallback"

    def embed(self, texts: Sequence[str]) -> list[np.ndarray]:
        self._load()
        if self._fallback is not None:
            return self._fallback.embed(texts)
        assert self._model is not None
        out: list[np.ndarray] = []
        for raw_vec in self._model.embed(list(texts)):
            arr = np.asarray(raw_vec, dtype=np.float32)
            norm = float(np.linalg.norm(arr))
            if norm > 0:
                arr = arr / norm
            out.append(arr)
        return out


def create_embedder(
    model_name: str = DEFAULT_EMBEDDING_MODEL,
    dim: int = DEFAULT_EMBEDDING_DIM,
    provider_override: str | None = None,
) -> Embedder:
    """Create the configured local embedder without eagerly loading ONNX weights."""
    mode = (provider_override or os.environ.get("REVELIO_EMBEDDER", "fastembed")).strip().lower()
    if mode in {"hash", "fallback", "mock"}:
        return HashEmbedder(dim=dim)
    return FastEmbedProvider(model_name=model_name, dim=dim)
