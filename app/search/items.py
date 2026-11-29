"""The items index: one point per catalog or past-proposal item of a searchable type, for hybrid search.

Each item is embedded twice: a dense vector of "<type>: <text> (categories: ...)" (short items need their type and
categories to mean anything) and a sparse BM25 vector of its text. A query runs both and fuses the two rankings
(reciprocal rank fusion). Postgres is the source of truth: `reindex` rebuilds the collection from it.
"""

import logging
from collections import defaultdict
from dataclasses import dataclass
from functools import lru_cache

from qdrant_client import QdrantClient
from qdrant_client import models as qm
from sqlalchemy import func, select, update
from sqlalchemy.orm import Session, selectinload

from app.config import get_settings
from app.firm import FIRM, ITEMS, SEARCHABLE
from app.models import Item, ItemCategory, Part, PartItem, Proposal, Subject
from app.search.embeddings import get_embedder, sparse_documents, sparse_query

log = logging.getLogger(__name__)

COLLECTION = f"{get_settings().qdrant_prefix}items"
INDEXED_SOURCES = ("catalog", "history")  # items Claude or a user wrote are not offered to other drafts
BATCH = 64  # embedding batch: memory stays bounded by one batch of items + vectors


@lru_cache
def get_qdrant() -> QdrantClient:
    s = get_settings()
    return QdrantClient(url=s.qdrant_url, api_key=s.qdrant_api_key, timeout=60)


def _indexed():
    return Item.kind.in_(SEARCHABLE) & Item.source.in_(INDEXED_SOURCES)


def history_categories(session: Session, item_ids: list[int]) -> dict[int, set[str]]:
    """item id -> the categories of the past subjects that used it."""
    rows = session.execute(
        select(PartItem.item_id, Subject.categories).distinct()
        .join(Part, Part.id == PartItem.part_id).join(Subject, Subject.id == Part.subject_id)
        .join(Proposal, Proposal.id == Part.proposal_id)
        .where(PartItem.item_id.in_(item_ids), Proposal.status == "historical"))
    out: dict[int, set[str]] = defaultdict(set)
    for item_id, categories in rows:
        out[item_id].update(categories or ())
    return out


def dense_text(item: Item, categories: set[str]) -> str:
    names = sorted(FIRM.category_name(c) for c in categories)
    return f"{ITEMS[item.kind].singular}: {item.text}" + (f" (categories: {', '.join(names)})" if names else "")


def drop() -> None:
    client = get_qdrant()
    if client.collection_exists(COLLECTION):
        client.delete_collection(COLLECTION)


def _collection_model(client: QdrantClient) -> str | None:
    """The embedding model the collection was built with; None if there is no collection."""
    if not client.collection_exists(COLLECTION):
        return None
    points, _ = client.scroll(COLLECTION, limit=1, with_payload=["embedding_model"])
    return points[0].payload.get("embedding_model") if points else "<empty>"


def _create(client: QdrantClient, dim: int) -> None:
    drop()
    client.create_collection(
        COLLECTION,
        vectors_config={"dense": qm.VectorParams(size=dim, distance=qm.Distance.COSINE)},
        sparse_vectors_config={"bm25": qm.SparseVectorParams(modifier=qm.Modifier.IDF)},
    )
    for field in ("kind", "categories"):
        client.create_payload_index(COLLECTION, field, qm.PayloadSchemaType.KEYWORD)


def _index_batches(session: Session, client: QdrantClient) -> int:
    """Embed dirty items one batch at a time, committing after each, so a stopped run resumes where it stopped."""
    emb = get_embedder()
    total = session.scalar(select(func.count()).select_from(Item).where(_indexed(), Item.index_dirty))
    done = 0
    while True:
        chunk = list(session.scalars(
            select(Item).where(_indexed(), Item.index_dirty).order_by(Item.id).limit(BATCH)
            .options(selectinload(Item.category_links).selectinload(ItemCategory.category))))
        if not chunk:
            return done
        used_in = history_categories(session, [it.id for it in chunk])
        catalog = {it.id: {link.category.slug for link in it.category_links} for it in chunk}
        categories = {it.id: catalog[it.id] | used_in[it.id] for it in chunk}
        dense = emb.embed_documents([dense_text(it, categories[it.id]) for it in chunk])
        sparse = sparse_documents([it.text for it in chunk])
        client.upsert(COLLECTION, [
            qm.PointStruct(id=it.id, vector={"dense": d, "bm25": s}, payload={
                "kind": it.kind, "text": it.text, "source": it.source, "categories": sorted(categories[it.id]),
                "catalog_categories": sorted(catalog[it.id]), "embedding_model": emb.name})
            for it, d, s in zip(chunk, dense, sparse, strict=True)
        ])
        for it in chunk:
            it.index_dirty = False
        session.commit()
        session.expunge_all()  # drop the batch's ORM objects
        done += len(chunk)
        log.info("indexed items %d/%d", done, total)


def reindex(session: Session) -> int:
    """Rebuild the collection from Postgres."""
    client = get_qdrant()
    _create(client, get_embedder().dim)
    session.execute(update(Item).where(_indexed()).values(index_dirty=True))
    session.commit()
    return _index_batches(session, client)


def index_dirty(session: Session) -> int:
    """Embed only what changed; a full rebuild when there is no collection or the embedding model changed."""
    client = get_qdrant()
    if not session.scalar(select(Item.id).where(_indexed(), Item.index_dirty).limit(1)) and _collection_model(client):
        return 0  # nothing to embed: the embedding model is not even loaded
    if _collection_model(client) not in (get_embedder().name, "<empty>"):
        return reindex(session)
    return _index_batches(session, client)


# --- search -------------------------------------------------------------------------------------------------------


@dataclass
class Hit:
    item_id: int
    score: float
    text: str
    kind: str
    categories: list[str]
    source: str


QueryVectors = tuple[list[float], qm.SparseVector]


def encode_queries(queries: list[str]) -> list[QueryVectors]:
    """Embed queries once, so they can be reused across item types."""
    dense = get_embedder().embed_queries(queries)
    return [(d, sparse_query(q)) for d, q in zip(dense, queries, strict=True)]


def _request(kind: str, vec: QueryVectors, categories: list[str] | None, k: int, prefetch_k: int) -> qm.QueryRequest:
    """Dense + BM25 with rank fusion, within one item type.

    Category boost: with categories given, each of the two is fetched twice (within the categories, and
    unrestricted), so in-category items appear in more ranked lists and win under fusion, without hiding a strong
    match from elsewhere.
    """
    dense, sparse = vec
    base = [qm.FieldCondition(key="kind", match=qm.MatchValue(value=kind))]
    filters = [qm.Filter(must=base)]
    if categories:
        filters.append(qm.Filter(must=[*base, qm.FieldCondition(key="categories", match=qm.MatchAny(any=categories))]))
    prefetch = [p for f in filters for p in (qm.Prefetch(query=dense, using="dense", filter=f, limit=prefetch_k),
                                             qm.Prefetch(query=sparse, using="bm25", filter=f, limit=prefetch_k))]
    return qm.QueryRequest(prefetch=prefetch, query=qm.FusionQuery(fusion=qm.Fusion.RRF), limit=k, with_payload=True)


def search_many(kind: str, vectors: list[QueryVectors], categories: list[str] | None = None, k: int = 40,
                prefetch_k: int = 100) -> list[list[Hit]]:
    """Several queries against one item type in a single round-trip."""
    requests = [_request(kind, v, categories, k, prefetch_k) for v in vectors]
    return [[Hit(p.id, p.score, p.payload["text"], p.payload["kind"], p.payload["categories"], p.payload["source"])
             for p in r.points] for r in get_qdrant().query_batch_points(COLLECTION, requests=requests)]


def search(kind: str, query: str, categories: list[str] | None = None, k: int = 40) -> list[Hit]:
    return search_many(kind, encode_queries([query]), categories, k)[0]
