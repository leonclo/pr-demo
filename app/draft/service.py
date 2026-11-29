"""A draft, start to finish: read the brief, find what past proposals and the catalog offer, let Claude pick, and
store the result as the subject's parts. Plus how a proposal is sent to the browser."""

import collections
import logging
import re
import time
from dataclasses import asdict, dataclass

from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.draft.curation import Curation, curate
from app.draft.extraction import extract, predicted_categories, subject_prompt
from app.draft.history import EXAMPLES, Neighbor, find_neighbors, highlight_candidates
from app.draft.retrieval import retrieve
from app.firm import FIRM, ITEMS
from app.models import Item, Part, PartItem, Proposal, Subject
from app.search.subjects import SimilarSubject, query_text, subject_content
from app.text import drop_near, normalize_text

log = logging.getLogger(__name__)
REF = re.compile(r"^#(\d+)$")
HIGHLIGHT_REF = re.compile(r"^#L\d+$")
PART_POSITIONS_PER_SUBJECT = 100  # parts.position = the subject's position * this + the part's place within it


def get_or_create_item(session: Session, kind: str, text: str, source: str = "llm") -> Item:
    """The item of this type with this text, new if nobody wrote it before. Items Claude or a user wrote are not
    indexed for search: the catalog stays the firm's own lists."""
    norm = normalize_text(text)
    item = session.scalar(select(Item).where(Item.kind == kind, Item.text_norm == norm))
    if item is None:
        item = Item(kind=kind, text_norm=norm, text=text.strip(), source=source, index_dirty=False)
        session.add(item)
        session.flush()
    return item


def _resolve(session: Session, kind: str, entries: list[str], pool_ids: set[int]) -> list[Item]:
    """'#id' -> a candidate (it must be in this item type's pool); other text -> that item, new if need be, unless
    the item type takes no new items (then it must already be a candidate's text, or it is dropped)."""
    out: dict[int, Item] = {}
    for raw in entries:
        entry = raw.strip()
        if m := REF.match(entry):
            if int(m.group(1)) not in pool_ids:
                log.warning("curation referenced %s outside the %s pool; dropped", entry, kind)
                continue
            item = session.get(Item, int(m.group(1)))
        elif entry and not entry.startswith("#") and ITEMS[kind].new_items:
            item = get_or_create_item(session, kind, entry)
        elif entry and not entry.startswith("#"):
            item = session.scalar(select(Item).where(Item.kind == kind, Item.text_norm == normalize_text(entry),
                                                     Item.id.in_(pool_ids)))
        else:
            continue
        if item is not None:  # a candidate that a later data load removed
            out.setdefault(item.id, item)
    return list(out.values())


def highlight_block(bullets: list[str], pool: list[dict] | None = None) -> list[str]:
    """The firm's opener first (if it has one), then Claude's bullets: "#L<n>" picks resolve to the past bullet,
    unknown picks and repeats of the opener are dropped, and the block stops at the target."""
    h = FIRM.highlights
    past = {f"#{c['id']}": c["text"] for c in pool or []}
    resolved = [past.get(b.strip(), "" if HIGHLIGHT_REF.match(b.strip()) else b.strip()) for b in bullets]
    opener = [h.opener] if h.opener else []
    rest = [b for b in dict.fromkeys(resolved) if b and normalize_text(b) != normalize_text(h.opener)]
    return [*opener, *rest][: h.target]


def pinned_items(session: Session, subject: Subject) -> dict[str, list[Item]]:
    """Per item type with `pinned_from`: the entries of that subject field ("Trane, Carrier; Daikin"), as items.
    What the client named is always included, first."""
    out = {}
    for t in FIRM.items:
        if t.pinned_from:
            names = [x.strip() for x in re.split(r"[,;\n]", (subject.details or {}).get(t.pinned_from) or "")]
            items = (get_or_create_item(session, t.key, n, source="user") for n in names if n)
            out[t.key] = list({it.id: it for it in items}.values())
    return out


def run_draft(session: Session, proposal: Proposal, subject_id: int | None = None) -> Proposal:
    """Draft every subject of the proposal, one after the other, or only the one given."""
    subjects = [s for s in proposal.subjects if subject_id is None or s.id == subject_id]
    if not subjects:
        raise ValueError("subject not found in this proposal")
    totals: collections.Counter = collections.Counter()
    for subject in subjects:
        totals.update(draft_subject(session, proposal, subject))
    proposal.draft = {**(proposal.draft or {}), "timings_s": {k: round(v, 1) for k, v in totals.items()}}
    session.commit()
    log.info("draft %s (%d subject%s): %s", proposal.id, len(subjects), "" if len(subjects) == 1 else "s",
             proposal.draft["timings_s"])
    return load_proposal(session, proposal.id)


def draft_subject(session: Session, proposal: Proposal, subject: Subject) -> dict[str, float]:
    """Extraction, retrieval and curation for one subject; its parts replace that subject's earlier ones. Returns
    the step timings in seconds."""
    t0 = time.perf_counter()
    brief = subject_prompt(subject, proposal)
    extraction = extract(session, subject, proposal)
    t1 = time.perf_counter()
    neighbors = find_neighbors(session, query_text(subject, proposal.client, extraction),
                               predicted_categories(extraction), exclude_proposal_ids={proposal.id})
    pools = retrieve(session, brief, extraction, neighbors, exclude_proposal_ids={proposal.id})
    t2 = time.perf_counter()
    subject.draft = {
        "extraction": extraction,
        "candidates": pools,
        "highlight_candidates": highlight_candidates(neighbors),
        "similar": [asdict(n.subject) for n in neighbors],  # the panel shows the first 5; revise reuses all
    }
    _curate_and_save(session, proposal, subject, brief, neighbors)
    t3 = time.perf_counter()
    timings = {"extract": round(t1 - t0, 1), "retrieve": round(t2 - t1, 1), "curate": round(t3 - t2, 1),
               "total": round(t3 - t0, 1)}
    subject.draft = {**subject.draft, "timings_s": timings}
    session.commit()
    return timings


def subject_parts(proposal: Proposal, subject: Subject) -> list[Part]:
    return [p for p in proposal.parts if p.subject_id == subject.id]


def _current_selection(proposal: Proposal, subject: Subject) -> str:
    """The subject's draft as it stands, the user's edits included, for revision prompts."""
    lines = ["Highlights: " + " | ".join(subject.highlights or [])]
    for part in subject_parts(proposal, subject):
        by_section: dict[str, list[str]] = {}
        for pi in part.items:
            if pi.selected:
                by_section.setdefault(pi.section, []).append(f"#{pi.item_id} {pi.item.text}")
        lines += [f"{section}: " + "; ".join(texts) for section, texts in by_section.items()]
    return "\n".join(lines)


@dataclass
class Curated:
    """One subject's curation before anything is saved: the items Claude's answer resolves to."""

    chosen: dict[str, list[Item]]  # per item type, in order
    highlights: list[str]


def _curate(session: Session, proposal: Proposal, subject: Subject, brief: str, neighbors: list[Neighbor],
            instructions: str | None = None) -> Curated:
    """The picking for one subject, from what its draft retrieved. Saves nothing: new items are added to the
    session only."""
    d = subject.draft
    pools = d["candidates"]
    parts = proposal.parts_requested or list(FIRM.default_parts)
    answer: Curation = curate(brief, d["extraction"], pools, parts, proposal.id, neighbors[:EXAMPLES],
                              d.get("highlight_candidates", []), client_requests=proposal.client_requests,
                              instructions=instructions,
                              current=_current_selection(proposal, subject) if instructions else None)
    pinned = pinned_items(session, subject)
    chosen: dict[str, list[Item]] = {}
    for t in FIRM.items:
        items = _resolve(session, t.key, getattr(answer, t.key), {c["id"] for c in pools.get(t.key, [])})
        if t.key in pinned:
            items = pinned[t.key] + [it for it in items if it.id not in {p.id for p in pinned[t.key]}]
        chosen[t.key] = drop_near(items, t.near_dupes) if t.near_dupes else items
    return Curated(chosen, highlight_block(answer.highlights, d.get("highlight_candidates")))


def _curate_and_save(session: Session, proposal: Proposal, subject: Subject, brief: str, neighbors: list[Neighbor],
                     instructions: str | None = None) -> None:
    """Curation and persistence for one subject. Re-runnable without searching again (revise)."""
    curated = _curate(session, proposal, subject, brief, neighbors, instructions)
    kept = {p.kind: p for p in subject_parts(proposal, subject)}  # what the user set on a part survives
    for old in kept.values():
        proposal.parts.remove(old)
    session.flush()
    subject.highlights = curated.highlights
    for pos, kind in enumerate(proposal.parts_requested or FIRM.default_parts):
        old = kept.get(kind)
        part = Part(kind=kind, subject_id=subject.id, position=subject.position * PART_POSITIONS_PER_SUBJECT + pos,
                    start_date=old.start_date if old else None, end_date=old.end_date if old else None,
                    amount=old.amount if old else None)
        for section in FIRM.sections_for(kind):
            part.items += [PartItem(item_id=it.id, section=section, position=i)
                           for i, it in enumerate(curated.chosen[section])]
        proposal.parts.append(part)
    session.flush()


def _drafted_inputs(session: Session, proposal: Proposal, subject: Subject) -> tuple[str, list[Neighbor]]:
    """What curation needs besides the subject's stored candidates, as its last draft had it: the brief and the
    nearest past subjects."""
    d = subject.draft or {}
    if "candidates" not in d:
        raise ValueError("draft it first")
    neighbors = [Neighbor(SimilarSubject(**s), subject_content(session, s["subject_id"])) for s in d.get("similar", [])]
    return subject_prompt(subject, proposal), neighbors


def try_curation(session: Session, proposal: Proposal, subject: Subject) -> Curated:
    """The subject's curation run once more on what its draft retrieved, saving nothing: how the admin page shows
    what edited prompt text would do (app/admin_edit.py)."""
    return _curate(session, proposal, subject, *_drafted_inputs(session, proposal, subject))


def revise(session: Session, proposal: Proposal, instructions: str, subject_id: int | None = None) -> Proposal:
    """Re-run one subject's curation (the first unless given) with the user's note as a hard constraint, on the
    same candidates and nearest past subjects."""
    subject = next((s for s in proposal.subjects if subject_id is None or s.id == subject_id), None)
    if subject is None:
        raise ValueError("subject not found in this proposal")
    t0 = time.perf_counter()
    d = subject.draft or {}
    _curate_and_save(session, proposal, subject, *_drafted_inputs(session, proposal, subject),
                     instructions=instructions.strip())
    subject.draft = {**subject.draft, "revisions": [*d.get("revisions", []), instructions.strip()],
                     "timings_s": {**d.get("timings_s", {}), "revise": round(time.perf_counter() - t0, 1)}}
    session.commit()
    return load_proposal(session, proposal.id)


def load_proposal(session: Session, proposal_id: int) -> Proposal | None:
    session.expire_all()
    return session.scalar(
        select(Proposal).where(Proposal.id == proposal_id)
        .options(selectinload(Proposal.subjects),
                 selectinload(Proposal.parts).selectinload(Part.items).selectinload(PartItem.item)))


def serialize_subject(s: Subject) -> dict:
    d = s.draft or {}
    picks = (d.get("extraction") or {}).get("categories", [])
    return {"id": s.id, "title": s.title, "summary": s.summary, "details": s.details or {},
            "highlights": list(s.highlights or []),
            # this subject's last draft: whether there is one, and what Claude read into the brief
            "drafted": "candidates" in d,
            "categories": [{**c, "name": FIRM.category_name(c["slug"])} for c in picks],
            "revisions": d.get("revisions", [])}


def serialize(p: Proposal) -> dict:
    drafts = {s.id: s.draft or {} for s in p.subjects}
    parts = []
    for part in p.parts:
        pools = drafts.get(part.subject_id, {}).get("candidates", {})  # each part's suggestions: its own subject's
        provenance = {c["id"]: c["provenance"] for pool in pools.values() for c in pool}
        sections: dict[str, list[dict]] = {s: [] for s in FIRM.sections_for(part.kind)}
        for pi in part.items:
            sections.setdefault(pi.section, []).append({
                "item_id": pi.item_id, "text": pi.item.text, "source": pi.item.source, "selected": pi.selected,
                "provenance": provenance.get(pi.item_id, "")})
        listed = {s: {x["item_id"] for x in entries} for s, entries in sections.items()}
        suggestions = {s: [c for c in pools.get(s, []) if c["id"] not in listed[s]][:40] for s in sections}
        parts.append({"id": part.id, "subject_id": part.subject_id, "kind": part.kind, "sections": sections,
                      "suggestions": suggestions, "start_date": part.start_date, "end_date": part.end_date,
                      "amount": part.amount})
    return {"id": p.id, "status": p.status, "client": p.client, "details": p.details or {},
            "parts_requested": p.parts_requested, "client_requests": p.client_requests,
            "subjects": [serialize_subject(s) for s in p.subjects],
            "timings_s": (p.draft or {}).get("timings_s"), "parts": parts}
