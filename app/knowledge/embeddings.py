"""
Local zero-cost vector embedding provider for LISETH 7.0.
Uses numpy float32 L2-normalized feature-hashing over word unigrams, word bigrams,
and character 3-5 n-grams (captures Spanish/English morphological similarity,
prefixes, stems, and identifiers without PyTorch or paid APIs).
Explicitly identifies itself as `local-hash-ngram-v1` (not a transformer model).
"""
from __future__ import annotations

import hashlib
import math
import re
import unicodedata
from abc import ABC, abstractmethod
from collections import Counter
from typing import Dict, List

import numpy as np

TOKEN_RE = re.compile(r"[a-z0-9_]+")
STOPWORDS = {
    "de", "la", "que", "el", "en", "y", "a", "los", "del", "se", "las", "por", "un", "para",
    "con", "no", "una", "su", "al", "lo", "como", "mas", "pero", "sus", "le", "ya", "o",
    "the", "and", "of", "to", "in", "for", "on", "is", "with", "at", "by", "an", "be", "this",
    "esta", "este", "son", "fue", "es", "ha", "han", "sobre", "entre", "sin", "nos",
}


def normalize_text(text: str) -> str:
    nfkd = unicodedata.normalize("NFKD", (text or "").lower())
    return "".join(c for c in nfkd if not unicodedata.combining(c))


def tokenize(text: str) -> List[str]:
    return [t for t in TOKEN_RE.findall(normalize_text(text)) if len(t) >= 2 and t not in STOPWORDS]


class EmbeddingProvider(ABC):
    """Pluggable interface so local neural or API embeddings can replace baseline seamlessly."""

    model_id: str = "abstract"
    dim: int = 256

    @abstractmethod
    def embed(self, text: str) -> np.ndarray:
        raise NotImplementedError

    def embed_batch(self, texts: List[str]) -> List[np.ndarray]:
        return [self.embed(t) for t in texts]

    @staticmethod
    def to_blob(vec: np.ndarray) -> bytes:
        return np.asarray(vec, dtype=np.float32).tobytes()

    @staticmethod
    def from_blob(blob: bytes) -> np.ndarray:
        return np.frombuffer(blob, dtype=np.float32)

    @staticmethod
    def cosine_similarity(a: np.ndarray, b: np.ndarray) -> float:
        na = float(np.linalg.norm(a))
        nb = float(np.linalg.norm(b))
        if na == 0.0 or nb == 0.0:
            return 0.0
        return float(np.dot(a, b) / (na * nb))


class LocalHashSemanticEmbedder(EmbeddingProvider):
    """Deterministic, reproducible, local-only numpy feature-hashing embedder ($0 cost)."""

    def __init__(self, dim: int = 1024):
        self.dim = int(dim)
        self.model_id = "local-hash-ngram-v2-1024"
        self._bucket_cache: Dict[str, tuple[int, float]] = {}

    def _bucket(self, feature: str) -> tuple[int, float]:
        cached = self._bucket_cache.get(feature)
        if cached is not None:
            return cached
        digest = hashlib.blake2b(feature.encode("utf-8"), digest_size=8).digest()
        val = int.from_bytes(digest, "little")
        idx = val % self.dim
        sign = 1.0 if ((val >> 32) & 1) == 0 else -1.0
        if len(self._bucket_cache) < 20000:
            self._bucket_cache[feature] = (idx, sign)
        return idx, sign

    def embed(self, text: str) -> np.ndarray:
        vec = np.zeros(self.dim, dtype=np.float32)
        tokens = tokenize(text)
        if not tokens:
            return vec
        counts: Counter[str] = Counter()
        for tok in tokens:
            counts[f"w:{tok}"] += 1.0
            # Character 3-grams and 4-grams capture Spanish/English stems & typos
            padded = f"<{tok}>"
            for n in (3, 4):
                if len(padded) >= n:
                    for i in range(len(padded) - n + 1):
                        counts[f"c{n}:{padded[i:i+n]}"] += 0.45
        for i in range(len(tokens) - 1):
            counts[f"b:{tokens[i]}_{tokens[i+1]}"] += 0.65

        for feat, tf in counts.items():
            idx, sign = self._bucket(feat)
            vec[idx] += sign * (1.0 + math.log(tf))

        norm = float(np.linalg.norm(vec))
        if norm > 0.0:
            vec /= norm
        return vec
