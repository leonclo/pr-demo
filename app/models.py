"""The schema. Postgres is the source of truth; the search index (Qdrant) is rebuilt from it.

    categories ─┐
                ├─ item_categories ── items ── part_items ── parts ── subjects ── proposals
                │   (the firm's catalog)        (a proposal's content, past or drafted)

A proposal is about one or more subjects; each subject has the parts the brief asked for; each part has sections,
one per item type it carries, holding ordered items. Past proposals (status "historical") are loaded from the firm's
data files and are what drafts learn from; drafts are made in the app. What the words mean for a given firm
(a subject is a project, a site, a workshop ...) is the profile's business, not the schema's.
"""

from datetime import datetime
from typing import Any

from sqlalchemy import Boolean, DateTime, Float, ForeignKey, Integer, String, Text, UniqueConstraint, func
from sqlalchemy.dialects.postgresql import ARRAY, JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db import Base

# where an item was first seen: the firm's catalog, a past proposal, Claude's own wording, or typed by a user
SOURCES = ("catalog", "history", "llm", "user")


class Category(Base):
    __tablename__ = "categories"
    id: Mapped[int] = mapped_column(primary_key=True)
    slug: Mapped[str] = mapped_column(String(80), unique=True)
    name: Mapped[str] = mapped_column(String(200))


class Item(Base):
    """A short reusable text of one item type. One row per (kind, normalized text), however often it is used."""

    __tablename__ = "items"
    __table_args__ = (UniqueConstraint("kind", "text_norm"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    kind: Mapped[str] = mapped_column(String(32), index=True)  # an item type's key (profile.toml)
    text_norm: Mapped[str] = mapped_column(Text)
    text: Mapped[str] = mapped_column(Text)
    source: Mapped[str] = mapped_column(String(16))  # see SOURCES
    first_seen: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    # set when the item or its categories change; cleared once it is embedded (indexing resumes where it stopped)
    index_dirty: Mapped[bool] = mapped_column(Boolean, default=True, index=True)

    category_links: Mapped[list["ItemCategory"]] = relationship(back_populates="item", cascade="all, delete-orphan")


class ItemCategory(Base):
    """The catalog: an item is listed under a category, at a rank (1 = the top of the firm's list)."""

    __tablename__ = "item_categories"
    item_id: Mapped[int] = mapped_column(ForeignKey("items.id", ondelete="CASCADE"), primary_key=True)
    category_id: Mapped[int] = mapped_column(ForeignKey("categories.id", ondelete="CASCADE"), primary_key=True)
    position: Mapped[int] = mapped_column(Integer)

    item: Mapped[Item] = relationship(back_populates="category_links")
    category: Mapped[Category] = relationship()


class Proposal(Base):
    __tablename__ = "proposals"
    id: Mapped[int] = mapped_column(primary_key=True)
    status: Mapped[str] = mapped_column(String(16), default="draft", index=True)  # historical | draft | sample
    client: Mapped[str | None] = mapped_column(Text)
    # the firm's header fields (profile.toml [[proposal.field]]). Private ones (contact details) are stored and
    # exported, never embedded or sent to Claude.
    details: Mapped[dict] = mapped_column(JSONB, default=dict, server_default="{}")
    year: Mapped[int | None] = mapped_column(Integer, index=True)  # past proposals: when it was made
    parts_requested: Mapped[list[str]] = mapped_column(ARRAY(String), default=list)
    # what the client asked for, as pasted: hard constraints for every subject's draft
    client_requests: Mapped[str | None] = mapped_column(Text)
    draft: Mapped[dict] = mapped_column(JSONB, default=dict, server_default="{}")  # timings of the last draft call
    created_by: Mapped[str | None] = mapped_column(String(320), index=True)  # the home page lists a user's own
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(),
                                                 onupdate=func.now())

    subjects: Mapped[list["Subject"]] = relationship(back_populates="proposal", order_by="Subject.position",
                                                     cascade="all, delete-orphan")
    parts: Mapped[list["Part"]] = relationship(back_populates="proposal", order_by="Part.position",
                                               cascade="all, delete-orphan")


class Subject(Base):
    __tablename__ = "subjects"
    id: Mapped[int] = mapped_column(primary_key=True)
    proposal_id: Mapped[int] = mapped_column(ForeignKey("proposals.id", ondelete="CASCADE"), index=True)
    position: Mapped[int] = mapped_column(Integer, default=0)
    title: Mapped[str] = mapped_column(Text)
    summary: Mapped[str | None] = mapped_column(Text)
    details: Mapped[dict] = mapped_column(JSONB, default=dict, server_default="{}")  # the firm's subject fields
    categories: Mapped[list[str]] = mapped_column(ARRAY(String), default=list)  # past subjects: given in the data
    highlights: Mapped[list[str]] = mapped_column(ARRAY(Text), default=list)
    # drafts: what the last draft run read and retrieved (extraction, candidates, similar past subjects, revision
    # notes); feeds the suggestions and "revise", which re-runs the picking without searching again
    draft: Mapped[dict] = mapped_column(JSONB, default=dict, server_default="{}")

    proposal: Mapped[Proposal] = relationship(back_populates="subjects")


class Part(Base):
    __tablename__ = "parts"
    id: Mapped[int] = mapped_column(primary_key=True)
    proposal_id: Mapped[int] = mapped_column(ForeignKey("proposals.id", ondelete="CASCADE"), index=True)
    subject_id: Mapped[int] = mapped_column(ForeignKey("subjects.id", ondelete="CASCADE"), index=True)
    kind: Mapped[str] = mapped_column(String(32))  # a part kind's key (profile.toml)
    position: Mapped[int] = mapped_column(Integer, default=0)
    start_date: Mapped[str | None] = mapped_column(Text)  # ISO dates, as entered
    end_date: Mapped[str | None] = mapped_column(Text)
    amount: Mapped[float | None] = mapped_column(Float)

    proposal: Mapped[Proposal] = relationship(back_populates="parts")
    items: Mapped[list["PartItem"]] = relationship(order_by="PartItem.position", cascade="all, delete-orphan")


class PartItem(Base):
    __tablename__ = "part_items"
    part_id: Mapped[int] = mapped_column(ForeignKey("parts.id", ondelete="CASCADE"), primary_key=True)
    item_id: Mapped[int] = mapped_column(ForeignKey("items.id", ondelete="CASCADE"), primary_key=True, index=True)
    section: Mapped[str] = mapped_column(String(32))  # the item type's key
    position: Mapped[int] = mapped_column(Integer, default=0)
    selected: Mapped[bool] = mapped_column(Boolean, default=True)  # unticked items stay listed, unexported

    item: Mapped[Item] = relationship()


class Ingest(Base):
    """One load of the firm's data files (app/ingest.py). The newest row's fingerprint says which files the
    database holds, so a start with unchanged files loads nothing."""

    __tablename__ = "ingests"
    id: Mapped[int] = mapped_column(primary_key=True)
    at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    fingerprint: Mapped[str] = mapped_column(String(64))
    counts: Mapped[dict] = mapped_column(JSONB, default=dict)


class Override(Base):
    """A value changed on the admin page (app/overrides.py): a setting or a piece of prompt text that takes the place
    of its default from the firm's files or an environment variable. Rows are never updated: the newest row of a key
    is its value (NULL = back to the default) and the older rows are its history."""

    __tablename__ = "overrides"
    id: Mapped[int] = mapped_column(primary_key=True)
    key: Mapped[str] = mapped_column(String(128), index=True)  # dotted path, e.g. prompts.curation.system
    value: Mapped[Any] = mapped_column(JSONB(none_as_null=True), nullable=True)
    edited_by: Mapped[str | None] = mapped_column(String(320))
    edited_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class LLMCall(Base):
    """Every Claude call, failures included: what the admin page's spend figures and the demo's daily cap count."""

    __tablename__ = "llm_calls"
    id: Mapped[int] = mapped_column(primary_key=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    purpose: Mapped[str] = mapped_column(String(32))  # extract | curate
    proposal_id: Mapped[int | None] = mapped_column(Integer, index=True)
    model: Mapped[str] = mapped_column(String(64))
    served_by: Mapped[str | None] = mapped_column(String(64))  # differs from model if a fallback ran
    prompt_hash: Mapped[str] = mapped_column(String(64))
    input_tokens: Mapped[int | None] = mapped_column(Integer)
    output_tokens: Mapped[int | None] = mapped_column(Integer)
    cache_read_tokens: Mapped[int | None] = mapped_column(Integer)
    latency_ms: Mapped[int] = mapped_column(Integer)
    stop_reason: Mapped[str | None] = mapped_column(String(32))
    request_id: Mapped[str | None] = mapped_column(String(64))
    error: Mapped[str | None] = mapped_column(Text)
