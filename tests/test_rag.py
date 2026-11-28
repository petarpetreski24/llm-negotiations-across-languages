import json
import math

import pytest

from negmt.corpus import load_corpus
from negmt.rag import HashingEmbedder, Retriever, RetrieverPool, make_embedder
from tests.conftest import ROOT

CORPORA = ROOT / "configs" / "corpora"


class CountingEmbedder(HashingEmbedder):
    def __init__(self):
        super().__init__(256)
        self.calls = 0

    def embed(self, texts):
        self.calls += len(texts)
        return super().embed(texts)


def test_hashing_embedder_is_stable_and_normalised():
    a, b = HashingEmbedder().embed(["World Bank tranche", "World Bank tranche"])
    assert a == b and math.isclose(sum(x * x for x in a), 1.0)
    assert HashingEmbedder().embed([""])[0] == [0.0] * 1024


@pytest.mark.parametrize("lang, query, expected", [
    ("en", "Will the World Bank pay the second tranche for transmission lines?", "aldoria/07-world-bank"),
    ("ru", "Выплатит ли Всемирный банк второй транш на линии электропередачи?", "aldoria/07-world-bank"),
    ("en", "Who signed the 1929 treaty under colonial administration?", "aldoria/06-treaty-1929"),
])
def test_retrieves_the_relevant_section(lang, query, expected):
    r = Retriever(load_corpus(CORPORA, "aldoria", lang), HashingEmbedder())
    hits = r.retrieve(query, k=3)
    assert len(hits) == 3 and hits[0][0].startswith(expected)
    assert hits[0][1].count(":") >= 1  # "Title: Heading. text"


def test_empty_query_returns_nothing():
    assert Retriever(load_corpus(CORPORA, "veskaria", "en"), HashingEmbedder()).retrieve("  ") == []


def test_chunk_vectors_are_cached_on_disk(tmp_path):
    chunks = load_corpus(CORPORA, "veskaria", "ru")
    emb = CountingEmbedder()
    Retriever(chunks, emb, cache_dir=tmp_path)
    assert emb.calls == len(chunks)
    files = list((tmp_path / "embeddings").glob("*.json"))
    assert len(files) == 1 and json.loads(files[0].read_text(encoding="utf-8"))["ids"] == [c.id for c in chunks]
    Retriever(chunks, emb, cache_dir=tmp_path)
    assert emb.calls == len(chunks)  # second build read the cache


def test_pool_builds_one_retriever_per_role_and_language():
    pool = RetrieverPool(CORPORA, HashingEmbedder())
    assert pool.get("aldoria", "ru") is pool.get("aldoria", "ru")
    assert pool.get("aldoria", "ru") is not pool.get("aldoria", "en")
    assert pool.get("veskaria", "en").chunks[0].id.startswith("veskaria/")


def test_make_embedder():
    assert make_embedder({"kind": "hashing", "dim": 64}).dim == 64
    assert make_embedder({"kind": "sentence_transformers", "model": "BAAI/bge-m3"}).name == "BAAI/bge-m3"
    with pytest.raises(ValueError):
        make_embedder({"kind": "nope"})


def test_embedder_folder_from_environment(monkeypatch):
    monkeypatch.setenv("BGE_M3_PATH", "/weights/BAAI/bge-m3")
    assert make_embedder({"kind": "sentence_transformers", "model": "BAAI/bge-m3", "model_env": "BGE_M3_PATH"}).name == "/weights/BAAI/bge-m3"
    monkeypatch.delenv("BGE_M3_PATH")
    assert make_embedder({"kind": "sentence_transformers", "model": "BAAI/bge-m3", "model_env": "BGE_M3_PATH"}).name == "BAAI/bge-m3"
