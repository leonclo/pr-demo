"""The subjects index: one point per subject of a past proposal, for "similar past proposals".

A past subject is embedded as one text: its title, client, categories, summary, highlights and the first items of
each section. A new subject is embedded in the same shape from its brief and what Claude read into it, so the
nearest points are past subjects that were about the same kind of thing. No private header fields enter the text
or the payload. Postgres is the source of truth: `reindex` rebuilds the collection from it.
"""

import logging
from collections import Counter
from dataclasses import dataclass, field
from functools import lru_cache

from qdrant_client import models as qm
from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.config import get_settings
from app.firm import FIRM
from app.models import Part, PartItem, Proposal, Subject
from app.search.embeddings import get_embedder
from app.search.items import get_qdrant

log = logging.getLogger(__name__)

COLLECTION = f"{get_settings().qdrant_prefix}subjects"
BATCH = 64
SUMMARY_CHARS = 1500
ITEMS_PER_SECTION = 10


def _head(subject: Subject, client: str | None, categories: list[str]) -> list[str]:
    lines = [f"{FIRM.subject.label}: {subject.title}", f"{FIRM.client_label}: {client or 'unknown'}",
             "Categories: " + ", ".join(FIRM.category_name(c) for c in categories)]
    if subject.summary:
        lines.append(f"Summary: {subject.summary[:SUMMARY_CHARS]}")
    return lines


def subject_text(subject: Subject, client: str | None, parts: list[Part]) -> str:
    """A past subject as embedded."""
    sections: dict[str, list[str]] = {}
    for part in parts:
        for pi in sorted(part.items, key=lambda x: x.position):
            sections.setdefault(pi.section, []).append(pi.item.text)
    lines = _head(subject, client, subject.categories)
    if subject.highlights:
        lines.append(f"{FIRM.highlights.label}: {'; '.join(subject.highlights[:6])}")
    lines += [f"{t.label}: {'; '.join(sections[t.key][:ITEMS_PER_SECTION])}" for t in FIRM.items if sections.get(t.key)]
    return "\n".join(lines)


def query_text(subject: Subject, client: str | None, extraction: dict | None) -> str:
    """A new subject in the same shape, from its brief and its extraction (app/draft/extraction.py)."""
    from app.draft.extraction import predicted_categories

    ex = extraction or {}
    lines = _head(subject, client, predicted_categories(ex))  # low-confidence categories would pull in strangers
    if ex.get("suggested_highlights"):
        lines.append(f"{FIRM.highlights.label}: {'; '.join(ex['suggested_highlights'][:6])}")
    themes = [*ex.get("themes", []), *ex.get("priorities", [])]
    if themes:
        lines.append(f"Themes: {'; '.join(themes[:15])}")
    return "\n".join(lines)


def _subject_ids(session: Session) -> list[int]:
    """Past subjects that have parts."""
    return list(session.scalars(
        select(Subject.id).join(Proposal, Proposal.id == Subject.proposal_id)
        .where(Proposal.status == "historical", Subject.id.in_(select(Part.subject_id))).order_by(Subject.id)))


def drop() -> None:
    client = get_qdrant()
    if client.collection_exists(COLLECTION):
        client.delete_collection(COLLECTION)


def _indexed_ids(client) -> set[int] | None:
    """Point ids already in the collection; None if there is no collection."""
    if not client.collection_exists(COLLECTION):
        return None
    ids, offset = set(), None
    while True:
        points, offset = client.scroll(COLLECTION, limit=1000, offset=offset, with_payload=False)
        ids |= {int(p.id) for p in points}
        if offset is None:
            return ids


def _built_with(client) -> str | None:
    points, _ = client.scroll(COLLECTION, limit=1, with_payload=["embedding_model"])
    return points[0].payload.get("embedding_model") if points else None


def _create(client, dim: int) -> None:
    drop()
    client.create_collection(COLLECTION, vectors_config={"dense": qm.VectorParams(size=dim,
                                                                                 distance=qm.Distance.COSINE)})
    for name, kind in (("categories", qm.PayloadSchemaType.KEYWORD), ("proposal_id", qm.PayloadSchemaType.INTEGER),
                       ("year", qm.PayloadSchemaType.INTEGER)):
        client.create_payload_index(COLLECTION, name, kind)


def reindex(session: Session, resume: bool = False) -> int:
    """Rebuild the collection, one batch of subjects in memory at a time. `resume=True` keeps the collection, skips
    subjects already in it and drops points whose subject is gone. Returns the number embedded in this run."""
    client = get_qdrant()
    wanted = _subject_ids(session)
    have = _indexed_ids(client) if resume else None
    if have is not None and have == set(wanted):
        return 0  # nothing to embed: the embedding model is not even loaded
    emb = get_embedder()
    if have is None or (have and _built_with(client) != emb.name):
        _create(client, emb.dim)
        have = set()
    if stale := sorted(have - set(wanted)):
        client.delete(COLLECTION, points_selector=qm.PointIdsList(points=stale))
    todo = [i for i in wanted if i not in have]
    for start in range(0, len(todo), BATCH):
        ids = todo[start: start + BATCH]
        rows = session.execute(select(Subject, Proposal).join(Proposal, Proposal.id == Subject.proposal_id)
                               .where(Subject.id.in_(ids)).order_by(Subject.id)).all()
        parts: dict[int, list[Part]] = {}
        for part in session.scalars(select(Part).where(Part.subject_id.in_(ids)).order_by(Part.position)
                                    .options(selectinload(Part.items).selectinload(PartItem.item))):
            parts.setdefault(part.subject_id, []).append(part)
        vectors = emb.embed_documents([subject_text(s, p.client, parts[s.id]) for s, p in rows])
        client.upsert(COLLECTION, [
            qm.PointStruct(id=s.id, vector={"dense": v}, payload={
                "subject_id": s.id, "proposal_id": p.id, "title": s.title, "client": p.client,
                "categories": s.categories, "year": p.year, "kinds": sorted({x.kind for x in parts[s.id]}),
                "embedding_model": emb.name})
            for (s, p), v in zip(rows, vectors, strict=True)
        ])
        session.expunge_all()
        log.info("indexed past subjects %d/%d", min(start + BATCH, len(todo)), len(todo))
    return len(todo)


# --- search -------------------------------------------------------------------------------------------------------


@dataclass
class SimilarSubject:
    subject_id: int
    proposal_id: int
    title: str
    client: str | None
    year: int | None
    categories: list[str]
    similarity: float  # cosine
    score: float  # similarity + recency adjustment, used for ranking
    kinds: list[str] = field(default_factory=list)

    @property
    def label(self) -> str:
        """How candidates name it: "Harlow Middle School RTUs (Harlow USD, 2024)"."""
        bits = ", ".join(str(x) for x in (self.client, self.year) if x)
        return f"{self.title} ({bits})" if bits else self.title


def recency_adjustment(year: int | None) -> float:
    """Close calls go to recent proposals."""
    s = get_settings()
    if year is None:
        return 0.0
    if year >= s.similar_recent_from:
        return s.similar_recency_bonus
    if year <= s.similar_old_until:
        return -s.similar_recency_bonus
    return 0.0


def similar_subjects(text: str, k: int = 5, exclude_proposal_ids: set[int] | None = None,
                     categories: list[str] | None = None) -> list[SimilarSubject]:
    """The most similar past subjects (cosine + recency). With `categories` (the new subject's), past subjects
    sharing one rank first; if fewer than k do, the rest is filled from all of them."""
    vector = get_embedder().embed_documents([text])[0]
    must_not = None
    if exclude_proposal_ids:
        must_not = [qm.FieldCondition(key="proposal_id", match=qm.MatchAny(any=sorted(exclude_proposal_ids)))]

    def query(must: list | None) -> list[SimilarSubject]:
        flt = qm.Filter(must=must, must_not=must_not) if (must or must_not) else None
        points = get_qdrant().query_points(COLLECTION, query=vector, using="dense", query_filter=flt,
                                           limit=max(30, k * 4), with_payload=True).points
        out = [SimilarSubject(subject_id=p.payload["subject_id"], proposal_id=p.payload["proposal_id"],
                              title=p.payload["title"], client=p.payload["client"], year=p.payload["year"],
                              categories=p.payload["categories"], similarity=p.score,
                              score=p.score + recency_adjustment(p.payload["year"]), kinds=p.payload.get("kinds", []))
               for p in points]
        return sorted(out, key=lambda s: -s.score)

    if not categories:
        return query(None)[:k]
    same = query([qm.FieldCondition(key="categories", match=qm.MatchAny(any=categories))])
    if len(same) >= k:
        return same[:k]
    seen = {s.subject_id for s in same}
    return (same + [s for s in query(None) if s.subject_id not in seen])[:k]


def subject_content(session: Session, subject_id: int) -> dict:
    """What a past subject's proposal had: its highlights, and per part the items of each section."""
    subject = session.get(Subject, subject_id)
    parts = session.scalars(select(Part).where(Part.subject_id == subject_id).order_by(Part.position)
                            .options(selectinload(Part.items).selectinload(PartItem.item))).all()
    out = []
    for part in parts:
        sections: dict[str, list[dict]] = {}
        for pi in sorted(part.items, key=lambda x: x.position):
            sections.setdefault(pi.section, []).append({"id": pi.item.id, "text": pi.item.text,
                                                        "source": pi.item.source})
        kind = FIRM.part(part.kind)
        out.append({"kind": part.kind, "label": kind.label if kind else part.kind, "sections": sections})
    return {"highlights": list(subject.highlights or []) if subject else [], "parts": out}


def subject_map() -> dict:
    """Every past subject as a point on a plane, for the picture of the index: subjects whose vectors are close land
    near each other. Worked out again only when the number of indexed subjects changes."""
    client = get_qdrant()
    return _subject_map(client.count(COLLECTION).count if client.collection_exists(COLLECTION) else 0)


@lru_cache(maxsize=1)
def _subject_map(n: int) -> dict:
    if n < 4:  # nothing to lay out
        return {"points": [], "categories": []}
    import numpy as np
    from sklearn.manifold import TSNE  # a heavy import, wanted only for this picture

    client, points, offset = get_qdrant(), [], None
    while True:
        batch, offset = client.scroll(COLLECTION, with_vectors=["dense"], with_payload=True, limit=500, offset=offset)
        points += batch
        if offset is None:
            break
    xy = TSNE(n_components=2, metric="cosine", init="pca", perplexity=min(30, len(points) - 1),
              random_state=0).fit_transform(np.array([p.vector["dense"] for p in points], dtype=np.float32))
    xy = (xy - xy.min(axis=0)) / np.maximum(np.ptp(xy, axis=0), 1e-9)  # 0..1 on both axes
    counts = Counter(c for p in points for c in p.payload["categories"])
    return {
        "points": [{"x": round(float(x), 4), "y": round(float(y), 4),
                    **{k: p.payload[k] for k in ("title", "client", "year", "categories")}}
                   for p, (x, y) in zip(points, xy, strict=True)],
        "categories": [{"slug": slug, "name": FIRM.category_name(slug), "count": count}
                       for slug, count in counts.most_common()],
    }
