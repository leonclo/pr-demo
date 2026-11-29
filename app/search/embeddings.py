"""Text -> vectors: the dense embedder (in this process, or the embedding service) and the sparse BM25 encoder."""

import logging
import os
import threading
from functools import lru_cache
from pathlib import Path
from typing import Protocol

from qdrant_client import models as qm

from app.config import get_settings

log = logging.getLogger(__name__)

BM25_MODEL = "Qdrant/bm25"


def cpu_limit(cgroup: Path = Path("/sys/fs/cgroup")) -> int | None:
    """CPUs the container may use, from its cgroup quota (v2 `cpu.max`, v1 `cpu.cfs_quota_us`); None if unlimited.

    A container sees every core of its host, and torch starts one thread per core. With far more threads than the
    quota allows they mostly wait on each other (measured on a small cloud container: ~90 s for a batch of 64
    documents that embeds in a few seconds on a laptop)."""
    try:
        if (v2 := cgroup / "cpu.max").exists():
            quota, period = v2.read_text().split()[:2]
        else:
            quota = (cgroup / "cpu" / "cpu.cfs_quota_us").read_text().strip()
            period = (cgroup / "cpu" / "cpu.cfs_period_us").read_text().strip()
        return None if quota in ("max", "-1") else max(1, int(quota) // int(period))
    except (OSError, ValueError):
        return None


class Embedder(Protocol):
    name: str  # stored with every vector; a change forces a full reindex
    dim: int

    def embed_documents(self, texts: list[str]) -> list[list[float]]: ...

    def embed_queries(self, texts: list[str]) -> list[list[float]]: ...


class GemmaEmbedder:
    """google/embeddinggemma-300m via sentence-transformers, Matryoshka-truncated and L2-normalized."""

    def __init__(self, model: str, dim: int, token: str | None):
        import torch
        from sentence_transformers import SentenceTransformer

        quota = cpu_limit()
        if quota and not os.environ.get("OMP_NUM_THREADS") and quota < torch.get_num_threads():
            torch.set_num_threads(quota)
        log.info("embedding on %d CPU threads (%s cores visible, cgroup quota %s)", torch.get_num_threads(),
                 os.cpu_count(), quota or "none")
        self.st = SentenceTransformer(model, truncate_dim=dim, token=token, device="cpu")
        self.dim = dim
        self.name = f"{model}@{dim}"

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        return self.st.encode_document(texts, normalize_embeddings=True, batch_size=64).tolist()

    def embed_queries(self, texts: list[str], long_chars: int = 300) -> list[list[float]]:
        # Long queries (a whole brief) are encoded alone: batched with short ones, every short query gets padded to
        # the long one's length (measured: 22 mixed queries 8.5 s vs 1.6 s split, CPU).
        out: list = [None] * len(texts)
        short = [i for i, t in enumerate(texts) if len(t) <= long_chars]
        groups = [short] + [[i] for i, t in enumerate(texts) if len(t) > long_chars]
        for idx in filter(None, groups):
            vecs = self.st.encode_query([texts[i] for i in idx], normalize_embeddings=True)
            for i, v in zip(idx, vecs, strict=True):
                out[i] = v.tolist()
        return out


class RemoteEmbedder:
    """Dense embeddings from the embedding service (`uvicorn app.embed_server:app`), so the web process needs no
    torch/model in memory. Name and dim come from the service, so vectors stay tagged with the real model."""

    def __init__(self, url: str, token: str | None, client=None):
        import httpx

        self.client = client or httpx.Client(base_url=url.rstrip("/"), timeout=120)
        if token:
            self.client.headers["Authorization"] = f"Bearer {token}"
        info = self.client.get("/info").raise_for_status().json()
        self.name, self.dim = info["name"], info["dim"]

    def _post(self, kind: str, texts: list[str]) -> list[list[float]]:
        return self.client.post("/embed", json={"kind": kind, "texts": texts}).raise_for_status().json()["vectors"]

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        return self._post("documents", texts)

    def embed_queries(self, texts: list[str]) -> list[list[float]]:
        return self._post("queries", texts)


_load_lock = threading.Lock()


@lru_cache
def _make_embedder() -> Embedder:
    s = get_settings()
    if s.embeddings_provider == "gemma":
        return GemmaEmbedder(s.embeddings_model, s.embeddings_dim, s.hf_token)
    if s.embeddings_provider == "remote":
        if not s.embeddings_url:
            raise ValueError("EMBEDDINGS_PROVIDER=remote needs EMBEDDINGS_URL")
        return RemoteEmbedder(s.embeddings_url, s.embeddings_token)
    raise ValueError(f"unknown EMBEDDINGS_PROVIDER {s.embeddings_provider!r}")


def get_embedder() -> Embedder:
    with _load_lock:  # the startup warm-up thread and an early request must not load the model twice
        return _make_embedder()


def warm_up() -> None:
    """Load the dense and BM25 models (the first load takes ~30 s on CPU)."""
    get_embedder().embed_queries(["warm up"])
    sparse_query("warm up")


@lru_cache
def _bm25():
    from fastembed import SparseTextEmbedding

    return SparseTextEmbedding(BM25_MODEL)


def _sparse(e) -> qm.SparseVector:
    return qm.SparseVector(indices=e.indices.tolist(), values=e.values.tolist())


def sparse_documents(texts: list[str]) -> list[qm.SparseVector]:
    return [_sparse(e) for e in _bm25().embed(texts)]


def sparse_query(text: str) -> qm.SparseVector:
    return _sparse(next(iter(_bm25().query_embed(text))))
