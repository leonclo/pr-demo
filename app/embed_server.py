"""Embedding service: the dense model behind HTTP, so the web process can run without torch in memory.

Run with `uvicorn app.embed_server:app --port 8001` (same image as the app). The web process uses it when
EMBEDDINGS_PROVIDER=remote and EMBEDDINGS_URL points here. EMBEDDINGS_TOKEN, if set, must match on both sides.
This service itself always embeds in-process (it ignores EMBEDDINGS_PROVIDER=remote).
"""

import secrets
from typing import Literal

from fastapi import Depends, FastAPI, Header, HTTPException
from pydantic import BaseModel

from app.config import get_settings

app = FastAPI(title="Embedding service")


def _local():
    from app.search.embeddings import GemmaEmbedder, _load_lock

    global _model
    with _load_lock:
        if _model is None:
            s = get_settings()
            _model = GemmaEmbedder(s.embeddings_model, s.embeddings_dim, s.hf_token)
    return _model


_model = None


def _auth(authorization: str = Header("")) -> None:
    token = get_settings().embeddings_token
    if token and not secrets.compare_digest(authorization, f"Bearer {token}"):
        raise HTTPException(401, "bad token")


class EmbedIn(BaseModel):
    kind: Literal["documents", "queries"]
    texts: list[str]


@app.get("/health")
def health() -> dict:
    return {"ok": True}


@app.get("/info", dependencies=[Depends(_auth)])
def info() -> dict:
    m = _local()
    return {"name": m.name, "dim": m.dim}


@app.post("/embed", dependencies=[Depends(_auth)])
def embed(body: EmbedIn) -> dict:
    if len(body.texts) > 512:
        raise HTTPException(413, "at most 512 texts per call")
    m = _local()
    vecs = m.embed_documents(body.texts) if body.kind == "documents" else m.embed_queries(body.texts)
    return {"vectors": vecs}
