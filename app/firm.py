"""The firm this deployment drafts for (FIRM_DIR), read once at import: a profile change needs a restart.

`profile.toml` declares what a proposal is about (the subject and its fields), the item types the firm reuses from
proposal to proposal, and the parts a proposal can have. `categories.toml` is its taxonomy. Nothing else in the app
names a domain: labels, prompt wording and data all come from the firm's folder (see firms/README.md).
"""

import tomllib
from dataclasses import dataclass
from dataclasses import field as dc_field
from pathlib import Path

from app.config import firm_path

MODES = ("catalog_first", "peers")
NEAR_DUPES = (None, "unordered", "ordered")


@dataclass(frozen=True)
class Field:
    """An extra field of the subject or of the proposal's header, defined by the firm."""

    key: str
    label: str
    hint: str = ""
    rows: int = 1  # more than 1: a text box of this many rows
    prompt: str = ""  # its label when sent to Claude (default: the label)
    private: bool = False  # header fields only (contact details): never sent to Claude, not in the public demo


@dataclass(frozen=True)
class Subject:
    """What a proposal is about: a title and a summary, plus the firm's own fields."""

    label: str
    plural: str
    title_label: str
    summary_label: str
    summary_hint: str = ""
    fields: tuple[Field, ...] = ()


@dataclass(frozen=True)
class Highlights:
    """The free-text bullets that open a subject's draft (win themes, lead audiences, ...)."""

    label: str
    target: int  # bullets in total, the opener included
    description: str  # of the field in Claude's structured output
    opener: str = ""  # a fixed first bullet, if the firm has one


@dataclass(frozen=True)
class ItemType:
    """A kind of short, reusable item: also a section of a proposal part."""

    key: str
    label: str  # the section's heading
    singular: str  # in embedded text: "scope item: Replace rooftop units"
    plural: str  # in prompt sentences
    description: str  # of its field in Claude's structured output
    searchable: bool = False  # has a list in the firm's catalog, indexed for search
    mode: str = "catalog_first"  # catalog_first: the catalog's items lead the candidates; peers: ranked together
    target: int = 8  # items to draft
    pool_size: int = 60  # candidates from past proposals offered beyond the catalog's
    staples: int = 0  # catalog items filed under many categories that are always offered
    near_dupes: str | None = None  # unordered | ordered: one of any near-duplicate pair is enough
    pinned_from: str | None = None  # a subject field whose comma-separated entries are always included, first
    new_items: bool = True  # False: Claude may only pick candidates (references, credentials: nothing made up)


@dataclass(frozen=True)
class PartKind:
    """A part of a proposal that a brief can ask for, carrying some of the item types as its sections."""

    kind: str
    label: str
    sections: tuple[str, ...]
    priced: bool = False  # has run dates and an amount
    fixed: tuple[str, ...] = ()  # lines every part of this kind lists (standard inclusions, deliverables)
    fixed_label: str = "Included"
    note: str | None = None  # shown on the part in the editor


@dataclass(frozen=True)
class Firm:
    name: str
    subject: Subject
    client_label: str
    proposal_fields: tuple[Field, ...]
    highlights: Highlights
    items: tuple[ItemType, ...]
    parts: tuple[PartKind, ...]
    parts_label: str
    default_parts: tuple[str, ...]
    recent_from: int  # past proposals from this year on count as recent (staples, usage labels)
    about: str = ""  # one phrase for the public demo's pages: "a made-up commercial HVAC contractor"
    categories: dict[str, str] = dc_field(default_factory=dict)  # slug -> name

    def item(self, key: str) -> ItemType:
        return next(t for t in self.items if t.key == key)

    def part(self, kind: str) -> PartKind | None:
        return next((p for p in self.parts if p.kind == kind), None)

    def sections_for(self, kind: str) -> tuple[str, ...]:
        part = self.part(kind)
        return part.sections if part else ()

    def category_name(self, slug: str) -> str:
        return self.categories.get(slug, slug)


def _fields(tables: list[dict]) -> tuple[Field, ...]:
    return tuple(Field(**t) for t in tables)


def load(folder: Path) -> Firm:
    """Read and check a firm's folder. Raises ValueError naming what is wrong."""
    with open(folder / "profile.toml", "rb") as f:
        raw = tomllib.load(f)
    with open(folder / "categories.toml", "rb") as f:
        categories = {slug: c["name"] for slug, c in tomllib.load(f).items()}
    spec = dict(raw["subject"])
    subject = Subject(fields=_fields(spec.pop("field", [])), **spec)
    items = tuple(ItemType(**t) for t in raw["item"])
    parts = tuple(PartKind(**{**p, "sections": tuple(p["sections"]), "fixed": tuple(p.get("fixed", ()))})
                  for p in raw["part"])
    firm = Firm(
        name=raw["firm"]["name"], subject=subject, client_label=raw["proposal"]["client_label"],
        proposal_fields=_fields(raw["proposal"].get("field", [])), highlights=Highlights(**raw["highlights"]),
        items=items, parts=parts, parts_label=raw["parts"]["label"], default_parts=tuple(raw["parts"]["default"]),
        recent_from=raw["history"]["recent_from"], about=raw["firm"].get("about", ""), categories=categories)

    problems = []
    keys = [t.key for t in items]
    used = [s for p in parts for s in p.sections]
    if set(used) != set(keys) or len(used) != len(set(used)):
        problems.append("every item type must be a section of exactly one part")
    if unknown := set(firm.default_parts) - {p.kind for p in parts}:
        problems.append(f"default parts {sorted(unknown)} are not declared")
    subject_keys = {f.key for f in subject.fields}
    for t in items:
        # an item type's key is a field of Claude's structured answer, next to `highlights`
        if not t.key.isidentifier() or t.key == "highlights" or t.key.startswith("model_"):
            problems.append(f"item type key {t.key!r} can't be used: pick a plain word")
        if t.mode not in MODES or t.near_dupes not in NEAR_DUPES:
            problems.append(f"item type {t.key}: mode is one of {MODES}, near_dupes one of {NEAR_DUPES[1:]}")
        if t.pinned_from and t.pinned_from not in subject_keys:
            problems.append(f"item type {t.key}: pinned_from names no subject field ({t.pinned_from})")
    if not categories:
        problems.append("categories.toml lists no category")
    if problems:
        raise ValueError(f"{folder.name}/profile.toml: " + "; ".join(problems))
    return firm


FIRM = load(firm_path())
ITEMS = {t.key: t for t in FIRM.items}  # in profile order
SECTIONS = tuple(ITEMS)
SEARCHABLE = tuple(t.key for t in FIRM.items if t.searchable)
