"""The app's routes: the firm's profile for the browser, proposals and their subjects and parts, drafting, search
in the catalog and the .xlsx download."""

from datetime import UTC, datetime
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from pydantic import BaseModel, Field, StringConstraints
from sqlalchemy import func, select
from sqlalchemy.orm import Session, selectinload

from app.auth import current_user
from app.config import get_settings
from app.db import get_session
from app.demo.visitors import claim, guard, mine, use_draft
from app.draft.service import get_or_create_item, load_proposal, run_draft, serialize
from app.firm import FIRM, ITEMS, SEARCHABLE
from app.llm import LLMError
from app.models import Item, PartItem, Proposal, Subject

# /api/health lives on the app, open; `guard`: in demo mode a visitor reaches only their own proposals
router = APIRouter(prefix="/api", dependencies=[Depends(current_user), Depends(guard)])
SessionDep = Annotated[Session, Depends(get_session)]
UserDep = Annotated[dict, Depends(current_user)]

# Limits on what a client can send, since most of it ends up in Claude prompts and the demo's daily cap counts calls,
# not their size. Far above any real brief; the form's maxLength matches (LIMITS in web/src/api.ts).
Line = Annotated[str, StringConstraints(max_length=300)]
Note = Annotated[str, StringConstraints(max_length=2000)]
Long = Annotated[str, StringConstraints(max_length=5000)]
MAX_SUBJECTS = 12  # per proposal: each one is drafted with its own Claude calls
SUBJECT_FIELDS = {f.key for f in FIRM.subject.fields}


def _fields(f) -> dict:
    return {"key": f.key, "label": f.label, "hint": f.hint, "rows": f.rows}


@router.get("/profile")
def profile() -> dict:
    """What the browser needs of the firm's profile: what things are called, and which fields and sections exist."""
    demo = get_settings().demo_mode
    return {
        "name": FIRM.name,
        "about": FIRM.about,
        "subject": {"label": FIRM.subject.label, "plural": FIRM.subject.plural, "title_label": FIRM.subject.title_label,
                    "summary_label": FIRM.subject.summary_label, "summary_hint": FIRM.subject.summary_hint,
                    "fields": [_fields(f) for f in FIRM.subject.fields]},
        "client_label": FIRM.client_label,
        # private header fields (contact details) are not collected in the public demo
        "proposal_fields": [_fields(f) for f in FIRM.proposal_fields if not (demo and f.private)],
        "highlights_label": FIRM.highlights.label,
        "items": [{"key": t.key, "label": t.label, "searchable": t.searchable} for t in FIRM.items],
        "parts": [{"kind": p.kind, "label": p.label, "sections": list(p.sections), "priced": p.priced,
                   "fixed": list(p.fixed), "fixed_label": p.fixed_label, "note": p.note} for p in FIRM.parts],
        "parts_label": FIRM.parts_label,
        "default_parts": list(FIRM.default_parts),
    }


@router.get("/me")
def me(user: UserDep) -> dict:
    s = get_settings()
    return {**user, "auth_enabled": s.auth_enabled, "is_admin": s.is_admin(user.get("email")), "demo": s.demo_mode}


@router.get("/status")
def status(session: SessionDep) -> dict:
    """What the firm's data holds: shown on the home page."""
    return {"items": session.scalar(select(func.count()).select_from(Item).where(Item.source == "catalog")),
            "past_subjects": session.scalar(select(func.count()).select_from(Subject).join(Proposal)
                                            .where(Proposal.status == "historical"))}


def _details(given: dict[str, str], allowed: set[str]) -> dict[str, str]:
    if unknown := set(given) - allowed:
        raise HTTPException(422, f"unknown fields: {', '.join(sorted(unknown))}")
    return {k: v.strip() for k, v in given.items() if v and v.strip()}


def _proposal_fields() -> set[str]:
    demo = get_settings().demo_mode
    return {f.key for f in FIRM.proposal_fields if not (demo and f.private)}


class SubjectIn(BaseModel):
    title: Line
    summary: Long
    details: dict[Line, Long] = {}  # the firm's subject fields, by key

    def columns(self) -> dict:
        if not self.title.strip() or not self.summary.strip():
            raise HTTPException(422, f"a {FIRM.subject.label.lower()} needs a title and a summary")
        return {"title": self.title.strip(), "summary": self.summary.strip(),
                "details": _details(self.details, SUBJECT_FIELDS)}


class ProposalIn(BaseModel):
    subjects: Annotated[list[SubjectIn], Field(min_length=1, max_length=MAX_SUBJECTS)]
    client: Line | None = None
    details: dict[Line, Line] = {}  # the firm's header fields, by key
    parts: Annotated[list[Line], Field(max_length=10)] = list(FIRM.default_parts)  # for every subject
    client_requests: Note | None = None  # what the client asked for: hard constraints for every subject's draft


def _get(session: Session, proposal_id: int) -> Proposal:
    p = load_proposal(session, proposal_id)
    if p is None:
        raise HTTPException(404, "proposal not found")
    return p


def _subject(p: Proposal, subject_id: int | None) -> Subject:
    """The subject with this id, or the proposal's first when none is given."""
    subject = next((s for s in p.subjects if subject_id is None or s.id == subject_id), None)
    if subject is None:
        raise HTTPException(404, "not found in this proposal")
    return subject


def _touch(p: Proposal) -> None:
    """Edits to a proposal's subjects and parts count as changes to the proposal (the home page lists by this)."""
    p.updated_at = datetime.now(UTC)


@router.get("/proposals")
def list_proposals(session: SessionDep, user: UserDep, request: Request, scope: str = "mine",
                   limit: int = 200) -> list[dict]:
    """The proposals this user started, most recently changed first (home page); `scope=all`: everyone's (the #/all
    page, linked from the admin page). A demo visitor gets the proposals of their own session, whatever the scope."""
    query = select(Proposal).where(Proposal.status == "draft")
    if get_settings().demo_mode:
        query = query.where(Proposal.id.in_(mine(request)))
    elif scope != "all":
        query = query.where(Proposal.created_by == user["email"])
    rows = session.scalars(query.options(selectinload(Proposal.subjects))
                           .order_by(Proposal.updated_at.desc(), Proposal.id.desc()).limit(limit)).all()
    return [{"id": p.id, "titles": [s.title for s in p.subjects], "client": p.client, "created_by": p.created_by,
             "updated_at": p.updated_at.isoformat()} for p in rows]


@router.post("/proposals")
def create_proposal(body: ProposalIn, session: SessionDep, user: UserDep, request: Request) -> dict:
    if unknown := [k for k in body.parts if FIRM.part(k) is None]:
        raise HTTPException(422, f"unknown parts: {', '.join(unknown)}")
    p = Proposal(client=(body.client or "").strip() or None, details=_details(body.details, _proposal_fields()),
                 client_requests=(body.client_requests or "").strip() or None, created_by=user["email"],
                 parts_requested=body.parts or list(FIRM.default_parts), status="draft", draft={})
    p.subjects += [Subject(position=i, **s.columns()) for i, s in enumerate(body.subjects)]
    session.add(p)
    session.commit()
    if get_settings().demo_mode:
        claim(request, p.id)
    return serialize(_get(session, p.id))


@router.get("/proposals/{proposal_id}")
def get_proposal(proposal_id: int, session: SessionDep) -> dict:
    return serialize(_get(session, proposal_id))


class ProposalUpdate(BaseModel):
    """The header. Client requests are read by Claude at the next draft or revision of each subject."""

    client: Line | None = None
    details: dict[Line, Line] | None = None
    client_requests: Note | None = None


@router.patch("/proposals/{proposal_id}")
def update_proposal(proposal_id: int, body: ProposalUpdate, session: SessionDep) -> dict:
    p = _get(session, proposal_id)
    given = body.model_dump(exclude_unset=True)
    for name in ("client", "client_requests"):
        if name in given:
            setattr(p, name, (given[name] or "").strip() or None)
    if given.get("details") is not None:
        changed = {**(p.details or {}), **{k: v.strip() for k, v in given["details"].items()}}
        if unknown := set(given["details"]) - _proposal_fields():
            raise HTTPException(422, f"unknown fields: {', '.join(sorted(unknown))}")
        p.details = {k: v for k, v in changed.items() if v}
    session.commit()
    return serialize(_get(session, proposal_id))


@router.post("/proposals/{proposal_id}/subjects")
def add_subject(proposal_id: int, body: SubjectIn, session: SessionDep) -> dict:
    """Add a subject to the proposal, after its others (drafted with a separate call)."""
    p = _get(session, proposal_id)
    if len(p.subjects) >= MAX_SUBJECTS:
        raise HTTPException(422, f"a proposal takes up to {MAX_SUBJECTS}")
    p.subjects.append(Subject(position=max((s.position for s in p.subjects), default=-1) + 1, **body.columns()))
    _touch(p)
    session.commit()
    return serialize(_get(session, proposal_id))


class SubjectUpdate(BaseModel):
    """What was entered about the subject, and its highlights. Changing the brief does not re-draft."""

    title: Line | None = None
    summary: Long | None = None
    details: dict[Line, Long] | None = None
    highlights: Annotated[list[Line], Field(max_length=20)] | None = None


@router.patch("/proposals/{proposal_id}/subjects/{subject_id}")
def update_subject(proposal_id: int, subject_id: int, body: SubjectUpdate, session: SessionDep) -> dict:
    p = _get(session, proposal_id)
    subject = _subject(p, subject_id)
    given = body.model_dump(exclude_unset=True)
    for name in ("title", "summary"):
        if name in given:
            if not (given[name] or "").strip():
                raise HTTPException(422, f"the {name} can't be empty")
            setattr(subject, name, given[name].strip())
    if given.get("details") is not None:
        subject.details = _details(given["details"], SUBJECT_FIELDS)
    if given.get("highlights") is not None:
        subject.highlights = [x.strip() for x in given["highlights"] if x.strip()]
    _touch(p)
    session.commit()
    return serialize(_get(session, proposal_id))


@router.delete("/proposals/{proposal_id}/subjects/{subject_id}")
def remove_subject(proposal_id: int, subject_id: int, session: SessionDep) -> dict:
    """Take a subject and its parts out of the proposal (never the last one)."""
    p = _get(session, proposal_id)
    subject = _subject(p, subject_id)
    if len(p.subjects) == 1:
        raise HTTPException(409, "a proposal needs at least one")
    for part in [x for x in p.parts if x.subject_id == subject.id]:
        p.parts.remove(part)
    p.subjects.remove(subject)
    _touch(p)
    session.commit()
    return serialize(_get(session, proposal_id))


@router.post("/proposals/{proposal_id}/draft")
def draft(proposal_id: int, session: SessionDep, request: Request, subject_id: int | None = None) -> dict:
    """Draft every subject of the proposal, or only `subject_id` (the browser drafts one by one to show progress)."""
    p = _get(session, proposal_id)
    if subject_id is not None:
        _subject(p, subject_id)
    use_draft(request, session, 1 if subject_id is not None else len(p.subjects))  # demo: the caps
    try:
        p = run_draft(session, p, subject_id=subject_id)
    except LLMError as e:
        raise HTTPException(502, str(e)) from e
    return serialize(p)


class ReviseIn(BaseModel):
    instructions: Note
    subject_id: int | None = None  # which subject's draft to revise (the first unless given)


@router.post("/proposals/{proposal_id}/revise")
def revise_draft(proposal_id: int, body: ReviseIn, session: SessionDep, request: Request) -> dict:
    """Re-run one subject's picking with the user's note as a hard constraint, without searching again."""
    from app.draft.service import revise

    if not body.instructions.strip():
        raise HTTPException(422, "instructions are empty")
    p = _get(session, proposal_id)
    subject = _subject(p, body.subject_id)
    use_draft(request, session)
    try:
        p = revise(session, p, body.instructions, subject_id=subject.id)
    except ValueError as e:
        raise HTTPException(409, str(e)) from e
    except LLMError as e:
        raise HTTPException(502, str(e)) from e
    return serialize(p)


@router.get("/proposals/{proposal_id}/similar")
def similar(proposal_id: int, session: SessionDep, k: int = 5, subject_id: int | None = None) -> list[dict]:
    """The past subjects most similar to one of the proposal's (the first unless given), each with what its
    proposal had. Uses the set that subject's last draft saw, if any."""
    from dataclasses import asdict

    from app.draft.extraction import predicted_categories
    from app.search.subjects import SimilarSubject, query_text, similar_subjects, subject_content

    p = _get(session, proposal_id)
    subject = _subject(p, subject_id)
    stored = (subject.draft or {}).get("similar")
    if stored is not None:
        found = [SimilarSubject(**s) for s in stored][:k]
    else:
        extraction = (subject.draft or {}).get("extraction")
        found = similar_subjects(query_text(subject, p.client, extraction), k=min(max(k, 1), 20),
                                 exclude_proposal_ids={p.id},
                                 categories=predicted_categories(extraction) if extraction else None)
    return [{**asdict(s), **subject_content(session, s.subject_id)} for s in found]


@router.get("/proposals/{proposal_id}/export.xlsx")
def export_xlsx(proposal_id: int, session: SessionDep) -> Response:
    """The proposal as a spreadsheet download."""
    from urllib.parse import quote

    from app.exporter import filename, proposal_xlsx

    p = _get(session, proposal_id)
    if not p.parts:
        raise HTTPException(409, "nothing to export: draft the proposal first")
    data, name = proposal_xlsx(p), filename(p)
    ascii_name = name.encode("ascii", "ignore").decode() or "proposal.xlsx"
    return Response(data, media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    headers={"Content-Disposition": f'attachment; filename="{ascii_name}"; '
                                                    f"filename*=UTF-8''{quote(name)}"})


class SectionEntry(BaseModel):
    item_id: int
    selected: bool = True


class PartUpdate(BaseModel):
    # the full ordered state of each section given
    sections: dict[Line, Annotated[list[SectionEntry], Field(max_length=60)]] | None = None
    start_date: Line | None = None  # ISO; "" clears
    end_date: Line | None = None
    amount: Annotated[float, Field(ge=0, le=1e12)] | None = None
    clear_amount: bool = False


@router.put("/proposals/{proposal_id}/parts/{part_id}")
def update_part(proposal_id: int, part_id: int, body: PartUpdate, session: SessionDep) -> dict:
    p = _get(session, proposal_id)
    part = next((x for x in p.parts if x.id == part_id), None)
    if part is None:
        raise HTTPException(404, "part not found")
    if body.start_date is not None:
        part.start_date = body.start_date or None
    if body.end_date is not None:
        part.end_date = body.end_date or None
    if body.amount is not None or body.clear_amount:
        part.amount = None if body.clear_amount else body.amount
    for section, entries in (body.sections or {}).items():
        if section not in FIRM.sections_for(part.kind):
            raise HTTPException(422, f"this part has no section {section}")
        wanted = list({e.item_id: e for e in entries}.values())
        kinds = dict(session.execute(select(Item.id, Item.kind).where(Item.id.in_([e.item_id for e in wanted]))).all())
        if any(kinds.get(e.item_id) != section for e in wanted):
            raise HTTPException(422, f"not all of these are {ITEMS[section].plural}")
        part.items = [pi for pi in part.items if pi.section != section]
        session.flush()
        part.items += [PartItem(item_id=e.item_id, section=section, position=pos, selected=e.selected)
                       for pos, e in enumerate(wanted)]
    _touch(p)
    session.commit()
    return serialize(_get(session, proposal_id))


class ItemIn(BaseModel):
    section: Line
    text: Line


@router.post("/items")
def create_item(body: ItemIn, session: SessionDep) -> dict:
    """An item typed by the user, e.g. one the catalog lacks."""
    if body.section not in ITEMS or not body.text.strip():
        raise HTTPException(422, "bad section or empty text")
    item = get_or_create_item(session, body.section, body.text, source="user")
    session.commit()
    return {"id": item.id, "text": item.text, "source": item.source}


@router.get("/catalog/search")
def catalog_search(section: str, q: Annotated[str, Query(max_length=300)],
                   categories: Annotated[str | None, Query(max_length=2000)] = None, k: int = 20) -> list[dict]:
    from app.search.items import search

    if section not in SEARCHABLE:
        raise HTTPException(422, f"section {section} is not searchable")
    hits = search(section, q, categories=categories.split(",") if categories else None, k=min(max(k, 1), 50))
    return [{"id": h.item_id, "text": h.text, "source": h.source} for h in hits]
