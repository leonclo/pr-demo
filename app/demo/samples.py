"""Sample drafts: the briefs in FIRM_DIR/data/samples.toml, drafted once with the live pipeline (status "sample").
Each visitor gets an editable copy of every sample, so the demo shows finished drafts before anyone spends one.
The same file's [starter] brief pre-fills the home page form, so a visitor can draft live without typing.

A brief is a flat table: `title`, `summary`, `client`, `parts`, and any subject or header field of the firm's
profile by its key.
"""

import copy
import tomllib

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.config import firm_path
from app.draft.service import load_proposal, run_draft
from app.firm import FIRM
from app.models import Part, PartItem, Proposal, Subject

SAMPLE = "sample"


def _briefs() -> dict:
    path = firm_path("data", "samples.toml")
    if not path.is_file():
        return {}
    with open(path, "rb") as f:
        return tomllib.load(f)


def brief(b: dict) -> dict:
    """A brief as the API takes a new proposal."""
    subject_keys = {f.key for f in FIRM.subject.fields}
    header_keys = {f.key for f in FIRM.proposal_fields if not f.private}
    return {"client": b.get("client"), "parts": list(b.get("parts", FIRM.default_parts)),
            "details": {k: v for k, v in b.items() if k in header_keys and v},
            "subjects": [{"title": b["title"], "summary": b["summary"],
                          "details": {k: v for k, v in b.items() if k in subject_keys and v}}]}


def starter() -> dict:
    """The brief the form opens with; empty when the firm has none."""
    b = _briefs().get("starter")
    return brief(b) if b else {}


def draft_samples(session: Session) -> list[str]:
    """Replace the samples with fresh drafts (two Claude calls each). Returns one line per sample."""
    session.execute(delete(Proposal).where(Proposal.status == SAMPLE))
    session.commit()
    out = []
    for b in map(brief, _briefs().get("sample", [])):
        p = Proposal(status=SAMPLE, client=b["client"], details=b["details"], parts_requested=b["parts"], draft={})
        p.subjects += [Subject(position=i, **s) for i, s in enumerate(b["subjects"])]
        session.add(p)
        session.commit()
        p = run_draft(session, load_proposal(session, p.id))
        out.append(f"sample #{p.id} {p.subjects[0].title}: {p.draft.get('timings_s')}")
    return out


def draft_if_missing(session: Session) -> list[str]:
    """First start of a deployment: draft the samples once the past proposals are loaded, if none exist yet."""
    has_samples = session.scalar(select(Proposal.id).where(Proposal.status == SAMPLE).limit(1))
    has_history = session.scalar(select(Proposal.id).where(Proposal.status == "historical").limit(1))
    return [] if has_samples or not has_history else draft_samples(session)


def samples(session: Session) -> list[Proposal]:
    ids = session.scalars(select(Proposal.id).where(Proposal.status == SAMPLE).order_by(Proposal.id)).all()
    return [load_proposal(session, i) for i in ids]


def clone(session: Session, src: Proposal, created_by: str | None = None) -> Proposal:
    """A visitor's own copy of a drafted proposal: its subjects with their drafts (candidates, similar past
    subjects), and their parts with their items."""
    p = Proposal(status="draft", client=src.client, details=copy.deepcopy(src.details or {}),
                 parts_requested=list(src.parts_requested), client_requests=src.client_requests,
                 created_by=created_by, draft={**copy.deepcopy(src.draft or {}), "sample": True})
    subjects = {}
    for s in src.subjects:
        subjects[s.id] = Subject(position=s.position, title=s.title, summary=s.summary,
                                 details=copy.deepcopy(s.details or {}), categories=list(s.categories or []),
                                 highlights=list(s.highlights or []), draft=copy.deepcopy(s.draft or {}))
        p.subjects.append(subjects[s.id])
    session.add(p)
    session.flush()
    for part in src.parts:
        p.parts.append(Part(
            kind=part.kind, position=part.position, subject_id=subjects[part.subject_id].id,
            start_date=part.start_date, end_date=part.end_date, amount=part.amount,
            items=[PartItem(item_id=pi.item_id, section=pi.section, position=pi.position, selected=pi.selected)
                   for pi in part.items]))
    session.flush()
    return p
