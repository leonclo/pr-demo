"""Data in: the firm's files -> Postgres. The search index is then built from Postgres (app/search).

A firm brings two files (FIRM_DIR/data):

    catalog.toml     its database of reusable items: one table per category, one ranked list per item type
                         [k12-schools]
                         scope = ["Test, adjust and balance all air systems", ...]
    history.jsonl    its past proposals, one JSON object per line:
                         {"client": "...", "year": 2024, "details": {...},
                          "subjects": [{"title": "...", "summary": "...", "categories": ["k12-schools"],
                                        "details": {...}, "highlights": ["..."],
                                        "parts": [{"kind": "approach", "sections": {"scope": ["...", ...]}}]}]}

`ingest` replaces the catalog and the past proposals with what the files hold; proposals drafted in the app are left
alone. An item is one row however many lists and past proposals name it (same type, same normalized text), which is
what lets a draft say "used in 41% of past K-12 proposals". `setup` is the every-start entry point: it loads and
indexes only when the files changed, and finishes an indexing run that an earlier start left undone.
"""

import hashlib
import json
import logging
import tomllib

from sqlalchemy import delete, exists, func, select, update
from sqlalchemy.orm import Session

from app.config import firm_path, get_settings
from app.firm import FIRM, SEARCHABLE
from app.models import Category, Ingest, Item, ItemCategory, Part, PartItem, Proposal, Subject
from app.text import normalize_text

log = logging.getLogger(__name__)
FILES = ("profile.toml", "categories.toml", "data/catalog.toml", "data/history.jsonl")


def read_catalog() -> dict[str, dict[str, list[str]]]:
    with open(firm_path("data", "catalog.toml"), "rb") as f:
        return tomllib.load(f)


def read_history() -> list[dict]:
    with open(firm_path("data", "history.jsonl"), encoding="utf-8") as f:
        return [json.loads(line) for line in f if line.strip()]


def fingerprint() -> str:
    """Changes whenever a file that decides the database's or the index's content does."""
    h = hashlib.sha256()
    for name in FILES:
        h.update(name.encode())
        h.update(firm_path(*name.split("/")).read_bytes())
    return h.hexdigest()


def problems(catalog: dict, history: list[dict]) -> list[str]:
    """What is wrong with the data files, in words; empty when they can be loaded."""
    out = []
    for slug, lists in catalog.items():
        if slug not in FIRM.categories:
            out.append(f"catalog.toml: [{slug}] is not a category of categories.toml")
        for key in lists:
            if key not in SEARCHABLE:
                out.append(f"catalog.toml: [{slug}] {key} is not a searchable item type of the profile")
    for n, p in enumerate(history, start=1):
        where = f"history.jsonl line {n}"
        if not isinstance(p.get("year"), int) or not p.get("subjects"):
            out.append(f"{where}: needs a year and at least one subject")
            continue
        for s in p["subjects"]:
            if not s.get("title") or not s.get("categories"):
                out.append(f"{where}: a subject needs a title and categories")
            if unknown := set(s.get("categories", ())) - set(FIRM.categories):
                out.append(f"{where}: unknown categories {sorted(unknown)}")
            for part in s.get("parts", []):
                sections = FIRM.sections_for(part.get("kind", ""))
                if not sections:
                    out.append(f"{where}: unknown part kind {part.get('kind')!r}")
                elif unknown := set(part.get("sections", {})) - set(sections):
                    out.append(f"{where}: part {part['kind']} does not carry {sorted(unknown)}")
    return out


class _Items:
    """One item per (type, normalized text); a new one is added with the source of where it was first seen."""

    def __init__(self, session: Session):
        self.session = session
        self.by_key = {(it.kind, it.text_norm): it for it in session.scalars(select(Item))}

    def get(self, kind: str, text: str, source: str) -> Item:
        key = (kind, normalize_text(text))
        if key not in self.by_key:
            self.by_key[key] = Item(kind=kind, text_norm=key[1], text=text.strip(), source=source)
            self.session.add(self.by_key[key])
        return self.by_key[key]


def ingest(session: Session) -> dict:
    """Replace the catalog and the past proposals with the data files' content. Returns the counts loaded."""
    catalog, history = read_catalog(), read_history()
    if found := problems(catalog, history):
        raise ValueError("the firm's data files can't be loaded:\n  " + "\n  ".join(found[:20]))
    session.execute(delete(Proposal).where(Proposal.status == "historical"))
    session.execute(delete(ItemCategory))
    known = {c.slug: c for c in session.scalars(select(Category))}
    for slug, name in FIRM.categories.items():
        if slug in known:
            known[slug].name = name
        else:
            known[slug] = Category(slug=slug, name=name)
            session.add(known[slug])
    for slug in set(known) - set(FIRM.categories):
        session.delete(known.pop(slug))
    session.flush()

    items = _Items(session)
    links = 0
    for slug, lists in catalog.items():
        for kind, entries in lists.items():
            listed = dict.fromkeys(items.get(kind, e, "catalog") for e in entries)  # a repeat keeps its first rank
            for position, item in enumerate(listed, start=1):
                item.source = "catalog"  # also when a past proposal named it first
                session.add(ItemCategory(item=item, category=known[slug], position=position))
                links += 1
    n_subjects = 0
    for p in history:
        kinds = sorted({part["kind"] for s in p["subjects"] for part in s.get("parts", [])})
        proposal = Proposal(status="historical", client=p.get("client"), details=p.get("details", {}), year=p["year"],
                            parts_requested=kinds)
        session.add(proposal)
        for i, s in enumerate(p["subjects"]):
            subject = Subject(position=i, title=s["title"], summary=s.get("summary"), details=s.get("details", {}),
                              categories=list(s["categories"]), highlights=list(s.get("highlights", [])))
            proposal.subjects.append(subject)
            session.flush()
            for j, part in enumerate(s.get("parts", [])):
                row = Part(subject_id=subject.id, kind=part["kind"], position=i * 100 + j)
                for section, entries in part.get("sections", {}).items():
                    picked = dict.fromkeys(items.get(section, e, "history") for e in entries)
                    row.items += [PartItem(item=it, section=section, position=k) for k, it in enumerate(picked)]
                proposal.parts.append(row)
            n_subjects += 1
    session.flush()
    # items of the old files that nothing names any more
    unused = ~exists().where(PartItem.item_id == Item.id) & ~exists().where(ItemCategory.item_id == Item.id)
    session.execute(delete(Item).where(Item.source.in_(("catalog", "history")), unused))
    session.execute(update(Item).values(index_dirty=True))
    counts = {"categories": len(FIRM.categories), "catalog_items": links, "past_proposals": len(history),
              "past_subjects": n_subjects,
              "items": dict(session.execute(select(Item.kind, func.count()).group_by(Item.kind)).all())}
    session.add(Ingest(fingerprint=fingerprint(), counts=counts))
    session.commit()
    return counts


def index(session: Session) -> tuple[int, int]:
    """Embed what is not in the search index yet: (items, past subjects) embedded in this run."""
    from app.search import items, subjects

    return items.index_dirty(session), subjects.reindex(session, resume=True)


def setup(session: Session) -> str:
    """Every start: load and index the firm's data when its files changed, or finish an index an earlier start left
    part-way (each embedded batch is kept, so a start that ran out of time costs only what was left)."""
    from app.search import items, subjects

    latest = session.scalar(select(Ingest).order_by(Ingest.id.desc()))
    if latest is None or latest.fingerprint != fingerprint():
        items.drop()  # before the database changes: an index must never name items the database no longer has
        subjects.drop()
        if get_settings().demo_mode:  # drafts and samples were made from the old data: the samples are drafted again
            session.execute(delete(Proposal).where(Proposal.status != "historical"))
        counts = ingest(session)
        done = index(session)
        return f"loaded {counts}; indexed {done[0]} items, {done[1]} past subjects"
    done = index(session)
    return (f"data unchanged; finished its index: {done[0]} items, {done[1]} past subjects" if any(done)
            else "data unchanged")
