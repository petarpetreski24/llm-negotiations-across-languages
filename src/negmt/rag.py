"""Retrieval over the briefing books: each turn, an agent gets the 3 most relevant sections.

The embedder is pluggable, so the same code runs with any model:
- `SentenceTransformerEmbedder("BAAI/bge-m3")`: the study's multilingual embedder (laptop CPU or FINKI);
- `HashingEmbedder()`: character n-grams hashed into a fixed vector, no model and no download,
  for tests and offline smoke runs (it does not match across languages).

Chunk vectors are computed once per (embedder, corpus) and cached on disk as JSON, keyed by a
hash of the embedder name and the chunk texts, so editing a document recomputes only that corpus.
Retrievers are read-only after construction and safe to share between threads.
"""

from __future__ import annotations

import hashlib
import json
import math
import os
import re
import threading
from pathlib import Path
from typing import Optional, Protocol

from negmt.corpus import Chunk, load_corpus


class Embedder(Protocol):
    name: str

    def embed(self, texts: list[str]) -> list[list[float]]: ...  # unit-length vectors


def _normalise(v: list[float]) -> list[float]:
    n = math.sqrt(sum(x * x for x in v))
    return [x / n for x in v] if n else v


class HashingEmbedder:
    """Bag of character 3-5-grams, hashed into `dim` buckets (stable across processes)."""

    def __init__(self, dim: int = 1024):
        self.dim = dim
        self.name = f"hashing-{dim}"

    def _vector(self, text: str) -> list[float]:
        v = [0.0] * self.dim
        for word in re.findall(r"\w+", text.lower()):
            padded = f" {word} "
            for n in (3, 4, 5):
                for i in range(len(padded) - n + 1):
                    h = int.from_bytes(hashlib.blake2b(padded[i:i + n].encode(), digest_size=4).digest(), "little")
                    v[h % self.dim] += 1.0
        return _normalise(v)

    def embed(self, texts: list[str]) -> list[list[float]]:
        return [self._vector(t) for t in texts]


class SentenceTransformerEmbedder:
    """Any sentence-transformers model; BGE-M3 by default. Loaded lazily, one encode at a time."""

    def __init__(self, model_name: str = "BAAI/bge-m3", device: Optional[str] = None, batch_size: int = 16):
        self.name = model_name
        self.device = device
        self.batch_size = batch_size
        self._model = None
        self._lock = threading.Lock()

    def embed(self, texts: list[str]) -> list[list[float]]:
        with self._lock:
            if self._model is None:
                from sentence_transformers import SentenceTransformer

                self._model = SentenceTransformer(self.name, device=self.device)
            vecs = self._model.encode(texts, batch_size=self.batch_size, normalize_embeddings=True,
                                      show_progress_bar=False)
        return [list(map(float, v)) for v in vecs]


class Retriever:
    def __init__(self, chunks: list[Chunk], embedder: Embedder, cache_dir: str | Path | None = None):
        if not chunks:
            raise ValueError("empty corpus")
        self.chunks = chunks
        self.embedder = embedder
        self.vectors = self._chunk_vectors(cache_dir)

    def _chunk_vectors(self, cache_dir) -> list[list[float]]:
        texts = [c.as_excerpt() for c in self.chunks]
        key = hashlib.sha256(json.dumps([self.embedder.name, texts], ensure_ascii=False).encode()).hexdigest()[:16]
        path = Path(cache_dir) / "embeddings" / f"{key}.json" if cache_dir else None
        if path and path.exists():
            data = json.loads(path.read_text(encoding="utf-8"))
            if data["ids"] == [c.id for c in self.chunks]:
                return data["vectors"]
        vectors = self.embedder.embed(texts)
        if path:
            path.parent.mkdir(parents=True, exist_ok=True)
            tmp = path.with_suffix(f".{threading.get_ident()}.tmp")
            tmp.write_text(json.dumps({"embedder": self.embedder.name, "ids": [c.id for c in self.chunks],
                                       "vectors": vectors}), encoding="utf-8")
            tmp.replace(path)
        return vectors

    def retrieve(self, query: str, k: int = 3) -> list[tuple[str, str]]:
        """[(chunk id, excerpt text)] of the k sections most similar to the query."""
        if not query.strip():
            return []
        q = self.embedder.embed([query])[0]
        scores = [sum(a * b for a, b in zip(q, v)) for v in self.vectors]
        best = sorted(range(len(scores)), key=lambda i: (-scores[i], i))[:k]
        return [(self.chunks[i].id, self.chunks[i].as_excerpt()) for i in best]


def make_embedder(cfg: dict) -> Embedder:
    """From a configs/models.yaml `embedders` entry; `model_env` can name a variable with a local folder."""
    kind = cfg["kind"]
    if kind == "hashing":
        return HashingEmbedder(cfg.get("dim", 1024))
    if kind == "sentence_transformers":
        model = (os.environ.get(cfg["model_env"]) if cfg.get("model_env") else None) or cfg["model"]
        return SentenceTransformerEmbedder(model, device=cfg.get("device"))
    raise ValueError(f"unknown embedder kind {kind!r}")


class RetrieverPool:
    """One retriever per (role, language), built on first use and shared by all runs."""

    def __init__(self, corpora_root: str | Path, embedder: Embedder, cache_dir: str | Path | None = None):
        self.root = Path(corpora_root)
        self.embedder = embedder
        self.cache_dir = cache_dir
        self._pool: dict[tuple[str, str], Retriever] = {}
        self._lock = threading.Lock()

    def get(self, role: str, lang: str) -> Retriever:
        with self._lock:
            if (role, lang) not in self._pool:
                self._pool[(role, lang)] = Retriever(load_corpus(self.root, role, lang), self.embedder, self.cache_dir)
            return self._pool[(role, lang)]
