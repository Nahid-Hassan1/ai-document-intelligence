"""Text embeddings for semantic search. Switch with EMBEDDING_PROVIDER:
gemini (default, free tier) | hash (offline, deterministic; tests and demos without a key).
All providers return EMBEDDING_DIM-length, L2-normalised vectors.
"""
from __future__ import annotations

import hashlib
import math
import re
from abc import ABC, abstractmethod

from ..config import EMBEDDING_DIM, app_settings, llm_settings


class Embedder(ABC):
    name = "base"

    @abstractmethod
    def embed(self, texts: list[str], *, query: bool = False) -> list[list[float]]: ...


def _normalise(v: list[float]) -> list[float]:
    n = math.sqrt(sum(x * x for x in v)) or 1.0
    return [x / n for x in v]


class HashEmbedder(Embedder):
    """Feature-hashing of words and character trigrams. No semantics beyond word overlap,
    but deterministic and dependency-free, so the search pipeline is testable offline."""

    name = "hash"

    def embed(self, texts, *, query=False):
        out = []
        for t in texts:
            v = [0.0] * EMBEDDING_DIM
            words = re.findall(r"\w+", t.lower())
            feats = words + [w[i:i + 3] for w in words for i in range(max(1, len(w) - 2))]
            for f in feats:
                h = int.from_bytes(hashlib.blake2b(f.encode(), digest_size=8).digest(), "little")
                v[h % EMBEDDING_DIM] += 1.0 if (h >> 63) else -1.0
            out.append(_normalise(v))
        return out


class GeminiEmbedder(Embedder):
    name = "gemini"

    def __init__(self):
        key = llm_settings().gemini_api_key
        if not key:
            raise RuntimeError("GEMINI_API_KEY is not set (needed for semantic search embeddings).")
        from google import genai

        self._client = genai.Client(api_key=key)
        self._model = app_settings().gemini_embedding_model

    def embed(self, texts, *, query=False):
        from google.genai import types

        resp = self._client.models.embed_content(
            model=self._model, contents=texts,
            config=types.EmbedContentConfig(
                task_type="RETRIEVAL_QUERY" if query else "RETRIEVAL_DOCUMENT",
                output_dimensionality=EMBEDDING_DIM,
            ),
        )
        # Vectors with reduced dimensionality must be re-normalised for cosine distance.
        return [_normalise(list(e.values)) for e in resp.embeddings]


_cached: Embedder | None = None


def get_embedder() -> Embedder:
    global _cached
    name = app_settings().embedding_provider
    if _cached is None or _cached.name != name:
        _cached = GeminiEmbedder() if name == "gemini" else HashEmbedder()
    return _cached


def invoice_search_text(inv) -> str:
    """The text that represents an invoice in semantic search.

    Only words that carry meaning: what was bought, from whom, for whom. Invoice numbers, dates
    and amounts are left to keyword search and filters. Measured on real Gemini embeddings: with
    them included, a search for "furniture" ranked a medical-supplies invoice above two invoices
    for office chairs, because the numbers made every invoice look alike.
    """
    items = "; ".join(li.description for li in inv.line_items if li.description)
    parts = [f"Purchased items: {items}" if items else "",
             f"Supplier: {inv.supplier_name}" if inv.supplier_name else "",
             f"Customer: {inv.customer_name}" if inv.customer_name else ""]
    return ". ".join(p for p in parts if p) or "Invoice"
