"""Zero-dependency deterministic subword & token vector encoder."""

from __future__ import annotations

import hashlib
import math
import re

_DIMENSIONS = 256
_TOKEN_PATTERN = re.compile(r"[A-Za-z0-9_\-\.]{2,}")


class TFIDFVectorEncoder:
    """Zero-dependency, deterministic subword & token vector encoder.

    Computes bounded, L2-normalized vectors using feature hashing over
    word tokens and character n-grams. The dot product between two encoded
    vectors equals their cosine similarity.
    """

    def __init__(self, dimensions: int = _DIMENSIONS) -> None:
        self.dimensions = dimensions

    def encode(self, text: str) -> list[float]:
        """Encode text into an L2-normalized vector."""
        if not text or not text.strip():
            return [0.0] * self.dimensions

        clean_text = text.lower().strip()
        tokens = _TOKEN_PATTERN.findall(clean_text)

        # Character n-grams (3 to 5 chars) for subword / IOC matching
        ngrams: list[str] = []
        for token in tokens:
            ngrams.append(f"w_{token}")
            if len(token) >= 3:
                for n in (3, 4, 5):
                    for i in range(len(token) - n + 1):
                        ngrams.append(f"ng_{token[i:i+n]}")

        if not ngrams:
            return [0.0] * self.dimensions

        vector = [0.0] * self.dimensions
        for feature in ngrams:
            digest = hashlib.sha256(feature.encode("utf-8")).digest()
            bucket = int.from_bytes(digest[:4], "big") % self.dimensions
            # Sign hash for unbiased hashing trick
            sign = 1.0 if (digest[4] & 1) else -1.0
            vector[bucket] += sign

        # L2-normalize vector
        norm = math.sqrt(sum(x * x for x in vector))
        if norm > 1e-9:
            vector = [x / norm for x in vector]
        return vector


def cosine_similarity(v1: list[float], v2: list[float]) -> float:
    """Calculate cosine similarity between two normalized vectors."""
    if len(v1) != len(v2) or not v1:
        return 0.0
    return sum(a * b for a, b in zip(v1, v2, strict=False))


__all__ = ["TFIDFVectorEncoder", "cosine_similarity"]
