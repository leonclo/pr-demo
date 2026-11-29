"""Drafting, step 1: Claude reads the brief. Out come the subject's categories (from the firm's taxonomy, with a
confidence each), its themes, what the client cares about, and a first idea of the highlights. The categories open
the catalog's lists and filter the past proposals; the phrases become search queries (app/draft/retrieval.py)."""

from typing import Literal

from pydantic import BaseModel, Field, create_model
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.firm import FIRM
from app.llm import structured
from app.models import Category, Item, ItemCategory, Proposal, Subject
from app.prompts import render, text

# A predicted category opens its lists (catalog, staples, the similar-subjects filter) only at this confidence;
# below it, only the top category is used. A 0.25 side guess must not pull in another category's items.
MIN_CONFIDENCE = 0.5


def predicted_categories(extraction: dict) -> list[str]:
    picks = extraction.get("categories") or []
    return [c["slug"] for c in picks if c["confidence"] >= MIN_CONFIDENCE] or [c["slug"] for c in picks[:1]]


def _output(slugs: list[str]) -> type[BaseModel]:
    """Claude's structured answer. The field descriptions are the firm's wording (prompts.toml [extraction.fields])."""
    pick = create_model("CategoryPick", slug=(Literal[tuple(slugs)], ...), confidence=(float, Field(description="0-1")))
    describe = text("extraction.fields")
    return create_model(
        "Extraction",
        categories=(list[pick], Field(description=describe["categories"])),
        themes=(list[str], Field(description=describe["themes"])),
        priorities=(list[str], Field(description=describe["priorities"])),
        suggested_highlights=(list[str], Field(description=describe["suggested_highlights"])),
    )


def category_context(session: Session, examples: int = 3) -> tuple[list[str], str]:
    """The taxonomy as Claude sees it: per category, its name and the first catalog items of one item type."""
    kind = text("extraction.settings.examples_type")
    lines, slugs = [], []
    for c in session.scalars(select(Category).order_by(Category.slug)):
        top = session.scalars(select(Item.text).join(ItemCategory, ItemCategory.item_id == Item.id)
                              .where(ItemCategory.category_id == c.id, Item.kind == kind)
                              .order_by(ItemCategory.position).limit(examples)).all()
        lines.append(f"- {c.slug} ({c.name}): " + "; ".join(top))
        slugs.append(c.slug)
    return slugs, "\n".join(lines)


def subject_prompt(subject: Subject, proposal: Proposal) -> str:
    """The brief as sent to Claude: the subject, the client and the firm's fields. Private header fields (contact
    details) never appear."""
    lines = [f"{FIRM.subject.title_label}: {subject.title}"]
    if proposal.client:
        lines.append(f"{FIRM.client_label}: {proposal.client}")
    for f in FIRM.proposal_fields:
        if not f.private and (value := (proposal.details or {}).get(f.key)):
            lines.append(f"{f.prompt or f.label}: {value}")
    for f in FIRM.subject.fields:
        if value := ((subject.details or {}).get(f.key) or "").strip():
            lines.append(f"{f.prompt or f.label}\n{value}" if f.rows > 1 else f"{f.prompt or f.label}: {value}")
    lines.append(f"{FIRM.subject.summary_label}:\n{subject.summary or '(none)'}")
    return "\n".join(lines)


def extract(session: Session, subject: Subject, proposal: Proposal) -> dict:
    slugs, taxonomy = category_context(session)
    user = render("extraction.user", categories=taxonomy, subject=subject_prompt(subject, proposal))
    if (proposal.client_requests or "").strip():
        user += "\n\n" + render("extraction.client_requests", requests=proposal.client_requests.strip())
    out = structured("extract", text("extraction.system"), user, _output(slugs), proposal_id=proposal.id,
                     effort="low")
    return out.model_dump()
